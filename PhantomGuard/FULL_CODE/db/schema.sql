-- PhantomGuard SQLite schemas (created automatically at runtime; kept here for review).
-- Do not commit .db files. Paths come from configs/*.yaml (app.audit_db).

-- Physical shelf-check audit log (src/audit_service.py)
CREATE TABLE IF NOT EXISTS audits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    alert_rank INTEGER,
    risk_score REAL,
    detector TEXT,
    model_version TEXT,
    outcome TEXT NOT NULL,
    units_found INTEGER,
    corrected_on_hand INTEGER,
    inspector TEXT,
    notes TEXT,
    is_synthetic INTEGER NOT NULL DEFAULT 0,
    action_taken TEXT,
    follow_up_needed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_audits_key ON audits(alert_date, store_id, sku_id);

-- Sales Opportunities manager decisions (src/opportunity_decisions.py) — soft approval only
CREATE TABLE IF NOT EXISTS opportunity_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    diagnosis_code TEXT,
    diagnosis_label TEXT,
    lookback_days INTEGER,
    manager TEXT,
    notes TEXT
);
CREATE INDEX IF NOT EXISTS ix_opp_dec_key ON opportunity_decisions(as_of_date, store_id, sku_id);
CREATE INDEX IF NOT EXISTS ix_opp_dec_sku ON opportunity_decisions(store_id, sku_id);

-- Optional local sign-in accounts (src/auth.py); not used by the default dashboard flow
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    iterations INTEGER NOT NULL,
    role TEXT NOT NULL,
    display_name TEXT NOT NULL
);
