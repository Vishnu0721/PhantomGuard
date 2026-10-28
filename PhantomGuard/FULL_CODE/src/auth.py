"""Local sign-in for the dashboard. Two roles, stored beside the audit log.

A reviewer can read every page. A floor inspector can also save a shelf count.
This is a local gate for the app on this machine, not production authentication.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

REVIEWER = "reviewer"
INSPECTOR = "inspector"
ROLES = (REVIEWER, INSPECTOR)
ROLE_LABELS = {REVIEWER: "Reviewer", INSPECTOR: "Floor inspector"}

# Used only when the dataset is synthetic and no password was set in the environment.
DEMO_PASSWORD = {REVIEWER: "review-demo", INSPECTOR: "inspect-demo"}
DEMO_NAME = {REVIEWER: "Reviewer", INSPECTOR: "Floor inspector"}
DEFAULT_USERNAME = {REVIEWER: "reviewer", INSPECTOR: "inspector"}

MIN_PASSWORD = 8
DEFAULT_ITERATIONS = 200_000
MAX_ITERATIONS = 1_000_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    iterations INTEGER NOT NULL,
    role TEXT NOT NULL,
    display_name TEXT NOT NULL
);
"""


def hash_password(password: str, iterations: int = DEFAULT_ITERATIONS, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    return salt.hex(), digest.hex()


def verify_password(password: str, salt_hex: str, password_hash: str, iterations: int) -> bool:
    iters = max(1, min(int(iterations), MAX_ITERATIONS))
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), iters)
    return hmac.compare_digest(digest.hex(), password_hash)


def planned_accounts(cfg: dict, environ: dict[str, str] | None = None) -> tuple[list[dict], str | None]:
    """Accounts to ensure. An environment password replaces the synthetic demo password.

    Returns (accounts, error). An error means nothing should be written.
    """
    environ = environ or {}
    allow_demo = bool(cfg.get("dataset", {}).get("is_synthetic"))
    accounts = []
    for role in ROLES:
        key = role.upper()
        username = (environ.get(f"PHANTOMGUARD_{key}_USER") or DEFAULT_USERNAME[role]).strip().lower()
        if not username or any(ch.isspace() for ch in username):
            return [], f"The {ROLE_LABELS[role].lower()} username is empty or contains a space."
        password = environ.get(f"PHANTOMGUARD_{key}_PASSWORD") or ""
        managed = bool(password)
        if managed and len(password) < MIN_PASSWORD:
            return [], (f"PHANTOMGUARD_{key}_PASSWORD must be at least {MIN_PASSWORD} characters, "
                        "or left empty on the synthetic dataset.")
        if not managed:
            if not allow_demo:
                continue
            password = DEMO_PASSWORD[role]
        accounts.append({
            "username": username, "password": password, "role": role,
            "display_name": DEMO_NAME[role], "managed": managed,
        })
    names = [a["username"] for a in accounts]
    if len(names) != len(set(names)):
        return [], "The reviewer and inspector usernames are the same. Give them different names."
    return accounts, None


class AuthStore:
    def __init__(self, db_path: str | Path, iterations: int = DEFAULT_ITERATIONS):
        self.db_path = Path(db_path)
        self.iterations = int(iterations)
        self.demo_logins: list[dict] = []
        self.notice: str | None = None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conn()) as con:
            con.executescript(SCHEMA)
            con.commit()

    def _conn(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    def get(self, username: str) -> sqlite3.Row | None:
        with closing(self._conn()) as con:
            return con.execute("SELECT * FROM users WHERE username = ?", (username.strip().lower(),)).fetchone()

    def authenticate(self, username: str, password: str) -> dict | None:
        row = self.get(username)
        if row is None or row["role"] not in ROLES:
            return None
        if not verify_password(password, row["salt"], row["password_hash"], row["iterations"]):
            return None
        return {"username": row["username"], "role": row["role"], "display_name": row["display_name"]}

    def sync(self, accounts: list[dict]) -> None:
        """Insert missing accounts. An environment password is updated when it changes.

        A synthetic demo password is inserted only when that username is absent, so a
        password already stored is not reset on the next app start.
        """
        hints = []
        with closing(self._conn()) as con:
            for spec in accounts:
                row = con.execute("SELECT * FROM users WHERE username = ?", (spec["username"],)).fetchone()
                if row is not None and row["role"] != spec["role"]:
                    raise ValueError(f"{spec['username']} is already registered as {row['role']}.")
                if row is None:
                    salt, digest = hash_password(spec["password"], self.iterations)
                    con.execute(
                        "INSERT INTO users (username, password_hash, salt, iterations, role, display_name) "
                        "VALUES (?,?,?,?,?,?)",
                        (spec["username"], digest, salt, self.iterations, spec["role"], spec["display_name"]))
                elif spec["managed"] and not verify_password(spec["password"], row["salt"], row["password_hash"],
                                                              row["iterations"]):
                    salt, digest = hash_password(spec["password"], self.iterations)
                    con.execute(
                        "UPDATE users SET password_hash = ?, salt = ?, iterations = ?, display_name = ? "
                        "WHERE username = ?",
                        (digest, salt, self.iterations, spec["display_name"], spec["username"]))
                if not spec["managed"]:
                    current = con.execute("SELECT * FROM users WHERE username = ?", (spec["username"],)).fetchone()
                    if current and verify_password(spec["password"], current["salt"], current["password_hash"],
                                                    current["iterations"]):
                        hints.append({"role": spec["role"], "username": spec["username"],
                                      "password": spec["password"], "display_name": spec["display_name"]})
            con.commit()
        self.demo_logins = hints
