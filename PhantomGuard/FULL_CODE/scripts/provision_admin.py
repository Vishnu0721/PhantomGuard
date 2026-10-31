"""Provision the first Administrator into the identity DB (no public registration).

Usage (from FULL_CODE):
  $env:PHANTOMGUARD_ADMIN_EMAIL="admin@company.com"
  $env:PHANTOMGUARD_ADMIN_PASSWORD="your-long-password"
  py -3.11 scripts/provision_admin.py

Does not touch inspection audits or ML outputs.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.auth import ADMIN, IdentityStore, bootstrap_admin_if_empty  # noqa: E402
from src.config import env, load_config, resolve  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision PhantomGuard administrator")
    parser.add_argument("--email", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument("--name", default="Administrator")
    parser.add_argument("--config", default=None)
    args = parser.parse_args()
    cfg = load_config(args.config)
    app = cfg.get("app") or {}
    auth_path = resolve(app.get("auth_db") or str(Path(app["audit_db"]).with_name("auth.db")))
    ops = cfg.get("ops") or {}
    store = IdentityStore(
        auth_path,
        session_hours=int(ops.get("session_hours", 8)),
        max_failures=int(ops.get("login_max_failures", 5)),
        lockout_minutes=int(ops.get("login_lockout_minutes", 15)),
    )
    email = (args.email or env("PHANTOMGUARD_ADMIN_EMAIL") or "").strip().lower()
    password = args.password or env("PHANTOMGUARD_ADMIN_PASSWORD") or ""
    if not email or not password:
        print("Set --email/--password or PHANTOMGUARD_ADMIN_EMAIL / PHANTOMGUARD_ADMIN_PASSWORD.", file=sys.stderr)
        return 2
    if email.endswith(".local") or email in {"you@company.com", "admin@phantomguard.local"}:
        print("Use a real work email (not a placeholder like you@company.com).", file=sys.stderr)
        return 2
    if store.count_users() > 0:
        print(f"Auth DB already has users ({auth_path}). Refusing to bootstrap.")
        print("Use the User Administration page to create more accounts.")
        return 1
    uid = bootstrap_admin_if_empty(store, email=email, password=password, display_name=args.name)
    print(f"Created {ADMIN} {email} → {uid}")
    print(f"Auth DB: {auth_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
