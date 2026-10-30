"""WP3.3 — Minimal REST API for case list + submit count (handheld later).

Stdlib only (no FastAPI dependency). Token-gated with PHANTOMGUARD_OPS_API_TOKEN.

  set PHANTOMGUARD_OPS_API_TOKEN=dev-token
  py -3.11 scripts/ops_api.py --port 8787

Endpoints:
  GET  /health
  GET  /v1/cases?day=YYYY-MM-DD&store_id=S1
  POST /v1/counts   JSON body: alert_date, store_id, sku_id, outcome, units_found?, ...
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.audit_service import AuditStore  # noqa: E402
from src.case_service import CaseStore  # noqa: E402
from src.config import Paths, env, load_config, resolve  # noqa: E402
from src.ops_monitor import load_ops_health  # noqa: E402


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def make_handler(cfg: dict, token: str):
    paths = Paths.from_config(cfg)
    ops = cfg.get("ops") or {}
    cases = CaseStore(resolve(cfg["app"]["audit_db"]), sla_hours=float(ops.get("sla_hours", 24)))
    audits = AuditStore(resolve(cfg["app"]["audit_db"]))

    class Handler(BaseHTTPRequestHandler):
        server_version = "PhantomGuardOpsAPI/0.1"

        def log_message(self, fmt: str, *args) -> None:  # quieter default
            sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

        def _unauthorized(self) -> bool:
            auth = self.headers.get("Authorization", "")
            expected = f"Bearer {token}"
            if not token or auth != expected:
                _json_response(self, 401, {"error": "unauthorized"})
                return True
            return False

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                hp = paths.reports / "ops_health.json"
                health = load_ops_health(hp) if hp.exists() else {"ok": False, "error": "no ops_health.json"}
                _json_response(self, 200 if health.get("ok") else 503, health)
                return
            if self._unauthorized():
                return
            if parsed.path == "/v1/cases":
                qs = parse_qs(parsed.query)
                day = (qs.get("day") or [None])[0]
                if not day:
                    _json_response(self, 400, {"error": "day=YYYY-MM-DD required"})
                    return
                store_id = (qs.get("store_id") or [None])[0]
                store_ids = [store_id] if store_id else None
                df = cases.list_for_day(day, store_ids=store_ids)
                rows = df.to_dict(orient="records") if len(df) else []
                _json_response(self, 200, {"day": day, "n": len(rows), "cases": rows})
                return
            _json_response(self, 404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self._unauthorized():
                return
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                _json_response(self, 400, {"error": "invalid json"})
                return
            if parsed.path == "/v1/counts":
                required = ("alert_date", "store_id", "sku_id", "outcome", "inspector_user_id", "inspector")
                missing = [k for k in required if not payload.get(k)]
                if missing:
                    _json_response(self, 400, {"error": f"missing fields: {missing}"})
                    return
                try:
                    audits.record(
                        alert_date=str(payload["alert_date"])[:10],
                        store_id=str(payload["store_id"]),
                        sku_id=str(payload["sku_id"]),
                        outcome=str(payload["outcome"]),
                        alert_rank=payload.get("alert_rank"),
                        risk_score=payload.get("risk_score"),
                        units_found=payload.get("units_found"),
                        corrected_on_hand=payload.get("corrected_on_hand"),
                        inspector=str(payload["inspector"]),
                        notes=payload.get("notes") or "",
                        inspector_user_id=str(payload["inspector_user_id"]),
                        action_taken=payload.get("action_taken"),
                    )
                except Exception as exc:
                    _json_response(self, 400, {"error": str(exc)[:300]})
                    return
                _json_response(self, 201, {"ok": True})
                return
            _json_response(self, 404, {"error": "not found"})

    return Handler


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()
    token = (env("PHANTOMGUARD_OPS_API_TOKEN") or "").strip()
    if not token:
        print("Set PHANTOMGUARD_OPS_API_TOKEN before starting the ops API.", file=sys.stderr)
        return 2
    cfg = load_config(args.config)
    handler = make_handler(cfg, token)
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"PhantomGuard ops API on http://{args.host}:{args.port}  (token required)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
