-- PhantomGuard SQLite schemas (created automatically at runtime; kept here for review).
-- Do not commit .db files. Paths come from configs/*.yaml (app.audit_db / app.auth_db).

-- =============================================================================
-- Operational audit DB (app.audit_db) — inspection history is append-only
-- =============================================================================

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
    follow_up_needed INTEGER NOT NULL DEFAULT 0,
    inspector_user_id TEXT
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

-- Shelf-check cases (src/case_service.py) — derived from daily queue; never rewrites audits
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    status TEXT NOT NULL,
    assignee_user_id TEXT,
    assignee_name TEXT,
    opened_at TEXT NOT NULL,
    first_check_at TEXT,
    closed_at TEXT,
    sla_due_at TEXT,
    source TEXT NOT NULL DEFAULT 'queue',
    alert_rank INTEGER,
    risk_score REAL,
    product_name TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (alert_date, store_id, sku_id)
);
CREATE INDEX IF NOT EXISTS ix_cases_store_date ON cases(store_id, alert_date);
CREATE INDEX IF NOT EXISTS ix_cases_status ON cases(status);
CREATE INDEX IF NOT EXISTS ix_cases_assignee ON cases(assignee_user_id);

CREATE TABLE IF NOT EXISTS case_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL REFERENCES cases(id),
    created_at TEXT NOT NULL,
    actor_user_id TEXT,
    actor_role TEXT,
    action TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT,
    note TEXT
);
CREATE INDEX IF NOT EXISTS ix_case_events_case ON case_events(case_id);

-- LP loss investigation reviews (src/loss_review.py) — append-only; never mutates audits
CREATE TABLE IF NOT EXISTS loss_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    audit_id INTEGER NOT NULL,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    reviewer_user_id TEXT NOT NULL,
    reviewer_role TEXT NOT NULL,
    reviewer_name TEXT,
    prior_inspector_user_id TEXT,
    prior_inspector_name TEXT
);
CREATE INDEX IF NOT EXISTS ix_loss_reviews_audit ON loss_reviews(audit_id);
CREATE INDEX IF NOT EXISTS ix_loss_reviews_store ON loss_reviews(store_id, alert_date);

-- Phase 2 WP2.1 dual-count gates
CREATE TABLE IF NOT EXISTS dual_count_gates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    first_audit_id INTEGER NOT NULL,
    first_user_id TEXT NOT NULL,
    first_user_name TEXT,
    gap_rupees REAL NOT NULL,
    threshold_rupees REAL NOT NULL,
    status TEXT NOT NULL,
    second_audit_id INTEGER,
    second_user_id TEXT,
    second_user_name TEXT,
    approver_user_id TEXT,
    approver_role TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    note TEXT
);

-- Phase 2 WP2.2 adjustment proposals
CREATE TABLE IF NOT EXISTS adjustment_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    audit_id INTEGER,
    alert_date TEXT NOT NULL,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    system_on_hand REAL,
    proposed_on_hand REAL NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_by_user_id TEXT NOT NULL,
    requested_by_name TEXT,
    approved_by_user_id TEXT,
    approved_by_role TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    decision_note TEXT
);

-- Phase 2 WP2.3 recurrence escalations
CREATE TABLE IF NOT EXISTS escalation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    store_id TEXT NOT NULL,
    sku_id TEXT NOT NULL,
    trigger TEXT NOT NULL,
    n_confirmed INTEGER NOT NULL,
    window_days INTEGER NOT NULL,
    template TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_by_user_id TEXT,
    acknowledged_by_role TEXT,
    acknowledged_at TEXT,
    acknowledge_note TEXT
);

-- =============================================================================
-- Identity DB (app.auth_db) — separate file from inspection audits (src/auth.py)
-- =============================================================================

CREATE TABLE IF NOT EXISTS roles (
    code TEXT PRIMARY KEY,
    label TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    deactivated_at TEXT,
    created_by TEXT
);
CREATE TABLE IF NOT EXISTS user_roles (
    user_id TEXT NOT NULL REFERENCES users(id),
    role_code TEXT NOT NULL REFERENCES roles(code),
    PRIMARY KEY (user_id, role_code)
);
CREATE TABLE IF NOT EXISTS user_store_access (
    user_id TEXT NOT NULL REFERENCES users(id),
    store_id TEXT NOT NULL,
    PRIMARY KEY (user_id, store_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL COLLATE NOCASE,
    attempted_at TEXT NOT NULL,
    success INTEGER NOT NULL,
    ip_hint TEXT
);
CREATE TABLE IF NOT EXISTS auth_audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor_user_id TEXT,
    actor_role TEXT,
    action TEXT NOT NULL,
    target_user_id TEXT,
    store_id TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS otp_challenges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL COLLATE NOCASE,
    role_intent TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_login_email_time ON login_attempts(email, attempted_at);
CREATE INDEX IF NOT EXISTS ix_sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS ix_auth_audit_time ON auth_audit_logs(created_at);
CREATE INDEX IF NOT EXISTS ix_otp_email_time ON otp_challenges(email, created_at);
