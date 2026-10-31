"""WP3.5 — Write a signed export pack (manifest + SHA-256) for audit.

py -3.11 scripts/export_signed_pack.py --config configs/real.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.config import Paths, load_config  # noqa: E402
from src.signed_export import verify_manifest, write_signed_pack  # noqa: E402
from src.utils import read_json  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--verify", action="store_true", help="Verify an existing pack instead of writing")
    args = ap.parse_args()
    cfg = load_config(args.config)
    paths = Paths.from_config(cfg)
    out_dir = paths.reports / "signed_pack"
    if args.verify:
        result = verify_manifest(out_dir / "manifest.json", root=ROOT)
        print(result)
        return 0 if result.get("ok") else 1

    meta = read_json(paths.metadata, default={}) or {}
    candidates = [
        paths.processed / "alerts.parquet",
        paths.reports / "official_score_dev.json",
        ROOT / "docs" / "public_dev_score.json",
        ROOT / "submission" / "R1_predictions.csv",
        paths.reports / "ops_health.json",
    ]
    # Prefer submission path from config if present.
    sub = cfg.get("submission") or {}
    if sub.get("path"):
        from src.config import resolve

        candidates.insert(0, resolve(sub["path"]))

    written = write_signed_pack(
        out_dir=out_dir,
        root=ROOT,
        files=[p for p in candidates if p and Path(p).exists()],
        model_version=str(meta.get("model_version") or ""),
        extra={"config": cfg.get("_path"), "dataset": (cfg.get("dataset") or {}).get("name")},
    )
    print(f"Wrote {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
