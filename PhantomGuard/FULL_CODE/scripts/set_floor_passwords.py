"""Provision / reset Store Manager + LP Manager pilot passwords (temporary until OTP).

  py -3.11 scripts/set_floor_passwords.py --password 1234 --config configs/real.yaml
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.auth import ADMIN, LP_MANAGER, STORE_MANAGER, IdentityStore  # noqa: E402
from src.config import load_config, resolve  # noqa: E402


DEFAULTS = [
    {
        "email": "store.manager@phantomguard.dev",
        "name": "Store Manager",
        "role": STORE_MANAGER,
        # Subset of official stores for a focused floor pilot
        "stores": ["STR-06EU", "STR-0UF9", "STR-1DFN", "STR-32ZZ", "STR-A0J9"],
    },
    {
        "email": "lp.manager@phantomguard.dev",
        "name": "Loss Prevention Manager",
        "role": LP_MANAGER,
        "stores": [
            "STR-06EU", "STR-0UF9", "STR-0XRP", "STR-1DFN", "STR-32ZZ",
            "STR-5J19", "STR-7TC6", "STR-A0J9", "STR-BFPW", "STR-C6U5",
            "STR-D7PR", "STR-ENID", "STR-FYR2", "STR-GT91", "STR-H5GD",
            "STR-H7AO", "STR-I2FU", "STR-II7N", "STR-JM18", "STR-QN4Q",
        ],
    },
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--password", default="1234")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()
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
        # find by email via sqlite
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(auth_path)) as con:
            con.row_factory = sqlite3.Row
            row = con.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if row:
                existing = row["id"]
        if existing:
            store.set_password(
                existing, args.password, actor_user_id=None, actor_role=actor_role,
            )
            print(f"Updated password for {email} ({spec['role']})")
        else:
            uid = store.create_user(
                email=email,
                password=args.password,
                display_name=spec["name"],
                role=spec["role"],
                store_ids=spec["stores"],
                actor_role=actor_role,
            )
            print(f"Created {email} → {uid} role={spec['role']} stores={len(spec['stores'])}")
    print(f"Auth DB: {auth_path}")
    print("Sign in: select Store Manager or Loss Prevention Manager → email → password.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
