"""Provision / reset Store Manager passwords.

Prefer self-register + Forgot password (OTP) for new accounts.

  py -3.11 scripts/set_floor_passwords.py --password "<strong-password>" --config configs/real.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.auth import ADMIN, STORE_MANAGER, IdentityStore  # noqa: E402
from src.config import load_config, resolve  # noqa: E402

DEFAULTS = [
    {
        "email": "store.manager@phantomguard.dev",
        "name": "Store Manager",
        "role": STORE_MANAGER,
        # Subset of official stores for a focused floor pilot
        "stores": ["STR-06EU", "STR-0UF9", "STR-1DFN", "STR-32ZZ", "STR-A0J9"],
    },
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--password",
        required=True,
        help="Required. No default password is embedded in the tool.",
    )
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
    if not str(args.password).strip() or str(args.password).strip() in {"1234", "password", "admin"}:
        raise SystemExit("Refusing weak/empty --password. Choose a strong unique password.")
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
    actor_role = "bootstrap" if store.count_users() == 0 else ADMIN
    for spec in DEFAULTS:
        email = spec["email"]
        existing = None
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(auth_path)) as con:
            con.row_factory = sqlite3.Row
            row = con.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if row:
                existing = row["id"]
        if existing:
            store.set_password(
                existing,
                args.password,
                actor_user_id=None,
                actor_role=actor_role,
            )
            print(f"Updated password for {email} ({spec['role']})")
        else:
            uid = store.create_user(
                email=email,
                password=args.password,
                display_name=spec["name"],
                role=spec["role"],
                store_ids=list(spec["stores"]),
                actor_user_id=None,
                actor_role=actor_role,
            )
            print(f"Created {email} id={uid} ({spec['role']})")
    # Soft-retire any legacy LP accounts still in the DB (cannot sign in).
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(auth_path)) as con:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT u.id, u.email FROM users u JOIN user_roles r ON u.id = r.user_id WHERE r.role_code = 'lp_manager'"
        ).fetchall()
        for r in rows:
            print(f"NOTE: legacy LP account {r['email']} cannot sign in — reassign role in Admin.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
