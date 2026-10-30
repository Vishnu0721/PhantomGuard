"""Create a provisioned PhantomGuard user (admin-only CLI).

Example:
  py -3.11 scripts/create_user.py --email bv793123@gmail.com --role administrator --name "Bharath"
  py -3.11 scripts/create_user.py --email mgr@store.com --role store_manager --stores S001,S002
"""
from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.auth import ADMIN, LP_MANAGER, ROLE_LABELS, ROLES, STORE_MANAGER, IdentityStore  # noqa: E402
from src.config import load_config, resolve  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Create a PhantomGuard user account")
    p.add_argument("--email", required=True)
    p.add_argument("--role", required=True, choices=list(ROLES))
    p.add_argument("--name", default="")
    p.add_argument("--stores", default="", help="Comma-separated store IDs (required for non-admin)")
    p.add_argument("--password", default="", help="Optional seed password hash (login uses OTP)")
    p.add_argument("--config", default=None)
    args = p.parse_args()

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
    email = args.email.strip().lower()
    if email.endswith(".local") or email in {"you@company.com", "admin@phantomguard.local"}:
        print("Use a real work email address (not a placeholder).", file=sys.stderr)
        return 2
    stores = [s.strip() for s in args.stores.split(",") if s.strip()]
    if args.role != ADMIN and not stores:
        print("Non-admin roles need --stores (comma-separated).", file=sys.stderr)
        return 2
    password = args.password or secrets.token_urlsafe(18)
    name = args.name.strip() or email.split("@")[0]
    # Actor: bootstrap if empty DB, else require that an admin already exists and use bootstrap actor
    # only when creating additional users from CLI (ops admin machine).
    actor_role = "bootstrap" if store.count_users() == 0 else ADMIN
    try:
        uid = store.create_user(
            email=email,
            password=password,
            display_name=name,
            role=args.role,
            store_ids=[] if args.role == ADMIN else stores,
            actor_role=actor_role,
        )
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Created {ROLE_LABELS.get(args.role)} {email} → {uid}")
    print(f"Auth DB: {auth_path}")
    print("Sign in with email OTP (role must match).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
