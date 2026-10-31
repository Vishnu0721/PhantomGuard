"""Cached data access for the dashboard. Reads pipeline outputs only (never hidden labels)."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.adjustment_proposals import AdjustmentProposalStore  # noqa: E402
from src.audit_service import AuditStore  # noqa: E402
from src.auth import IdentityStore  # noqa: E402
from src.case_service import CaseStore  # noqa: E402
from src.config import Paths, load_config, resolve  # noqa: E402
from src.cspi_store import CspiStore  # noqa: E402
from src.dual_count import DualCountStore  # noqa: E402
from src.escalation import EscalationStore  # noqa: E402
from src.loss_review import LossReviewStore  # noqa: E402
from src.opportunity_decisions import OpportunityDecisionStore  # noqa: E402
from src.utils import read_json  # noqa: E402


@st.cache_resource
def get_config() -> dict:
    return load_config()


def get_paths() -> Paths:
    return Paths.from_config(get_config())


@st.cache_resource
def get_audit_store() -> AuditStore:
    return AuditStore(resolve(get_config()["app"]["audit_db"]))


@st.cache_resource
def get_cspi_store() -> CspiStore:
    """CSPI review status — same audit SQLite file, separate table (ops only)."""
    return CspiStore(resolve(get_config()["app"]["audit_db"]))


@st.cache_resource
def get_opportunity_store() -> OpportunityDecisionStore:
    """Soft Sales Opportunities decisions — same SQLite file as audits, separate table."""
    return OpportunityDecisionStore(resolve(get_config()["app"]["audit_db"]))


def get_identity_store() -> IdentityStore:
    """Auth DB is separate from inspection audits (Phase 0).

    Not cached: Streamlit's cache_resource can keep an old IdentityStore class
    across auth.py reloads (missing register/reset methods until full restart).
    Construction is cheap (path + SQLite open per call).
    """
    cfg = get_config()
    app = cfg.get("app") or {}
    auth_path = app.get("auth_db") or str(Path(app["audit_db"]).with_name("auth.db"))
    ops = cfg.get("ops") or {}
    return IdentityStore(
        resolve(auth_path),
        session_hours=int(ops.get("session_hours", 8)),
        max_failures=int(ops.get("login_max_failures", 5)),
        lockout_minutes=int(ops.get("login_lockout_minutes", 15)),
    )


@st.cache_resource
def get_case_store() -> CaseStore:
    """Cases live beside audits (new tables only — never rewrite audit history)."""
    cfg = get_config()
    ops = cfg.get("ops") or {}
    return CaseStore(
        resolve(cfg["app"]["audit_db"]),
        sla_hours=float(ops.get("sla_hours", 24)),
    )


@st.cache_resource
def get_loss_review_store() -> LossReviewStore:
    """Append-only LP decisions — never mutates inspection audit rows."""
    return LossReviewStore(resolve(get_config()["app"]["audit_db"]))


@st.cache_resource
def get_dual_count_store() -> DualCountStore:
    return DualCountStore(resolve(get_config()["app"]["audit_db"]))


@st.cache_resource
def get_adjustment_store() -> AdjustmentProposalStore:
    paths = get_paths()
    return AdjustmentProposalStore(
        resolve(get_config()["app"]["audit_db"]),
        erp_sink=paths.reports / "erp_stub_log.jsonl",
    )


@st.cache_resource
def get_escalation_store() -> EscalationStore:
    return EscalationStore(resolve(get_config()["app"]["audit_db"]))


@st.cache_resource
def get_vru_store():
    """VRU clearance certificates — same audit SQLite, separate table (ops only)."""
    from src.vru import ClearanceCertificateStore

    return ClearanceCertificateStore(resolve(get_config()["app"]["audit_db"]))


@st.cache_resource
def get_manager_message_store():
    """Wave D peer-message drafts — same audit SQLite, separate table."""
    from src.manager_messages import ManagerMessageStore

    return ManagerMessageStore(resolve(get_config()["app"]["audit_db"]))


def _mtime(path: Path) -> float:
    return path.stat().st_mtime if path.exists() else 0.0


@st.cache_data(show_spinner=False)
def _load_meta(path: str, mtime: float) -> dict:
    return read_json(Path(path), default={}) or {}


def load_meta() -> dict:
    p = get_paths().metadata
    return _load_meta(str(p), _mtime(p))


@st.cache_resource(show_spinner="Loading alerts...")
def _load_alerts_resource(path: str, mtime: float) -> pd.DataFrame:
    """Load + quarantine-tag once per file mtime.

    Uses cache_resource (not cache_data): cache_data deep-copies ~260k×55 on every
    page navigation, which made the app feel stuck between pages.
    Callers must treat the frame as read-only (or .copy() before mutating).
    """
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"])
    for c in (
        "store_id",
        "sku_id",
        "product_name",
        "category",
        "velocity_band",
        "store_name",
        "city",
        "state",
        "format",
        "brand",
        "subcategory",
        "pack_size",
        "possible_cause_label",
    ):
        if c in df.columns:
            df[c] = df[c].astype(str).replace({"nan": ""})
    from src.quarantine import tag_alert_lanes

    return tag_alert_lanes(df)


def load_alerts() -> pd.DataFrame:
    p = get_paths().processed / "alerts.parquet"
    if not p.exists():
        return pd.DataFrame()
    return _load_alerts_resource(str(p), _mtime(p))


@st.cache_resource(show_spinner=False)
def _alert_sidebar_index(path: str, mtime: float) -> pd.DataFrame:
    """Lightweight date/store index for the sidebar."""
    df = pd.read_parquet(path, columns=["date", "store_id"])
    df["date"] = pd.to_datetime(df["date"])
    df["store_id"] = df["store_id"].astype(str)
    return df


def load_alert_sidebar_index() -> pd.DataFrame:
    """Date + store_id only — dashboard sidebar must not materialize full alerts."""
    p = get_paths().processed / "alerts.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["date", "store_id"])
    return _alert_sidebar_index(str(p), _mtime(p))


@st.cache_data(show_spinner=False)
def _load_supply(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_parquet(path)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    for c in ("sku_id", "product_name", "category"):
        if c in df.columns:
            df[c] = df[c].astype(str).replace({"nan": ""})
    return df


def load_supply() -> pd.DataFrame:
    """Chain-wide items kept off the shelf-check list. Empty until a pipeline writes the file."""
    p = get_paths().processed / "supply_alerts.parquet"
    if not p.exists():
        return pd.DataFrame()
    return _load_supply(str(p), _mtime(p))


@st.cache_data(show_spinner=False)
def _cspi_members(path: str, mtime: float, day: str, sku_id: str, max_peer: float) -> pd.DataFrame:
    """Quiet candidate stores for one SKU-day (CSPI members). Read-only panel query."""
    q = f"""
    SELECT date, CAST(store_id AS VARCHAR) AS store_id, CAST(sku_id AS VARCHAR) AS sku_id,
           store_name, on_hand, units_sold, peer_ratio_7, promo_flag, stock_unchanged_days, zero_streak
    FROM read_parquet('{path}')
    WHERE CAST(date AS DATE) = CAST(? AS DATE)
      AND CAST(sku_id AS VARCHAR) = ?
      AND candidate = true
      AND peer_ratio_7 IS NOT NULL
      AND peer_ratio_7 < ?
    ORDER BY store_id
    """
    try:
        df = duckdb.execute(q, [day, str(sku_id), float(max_peer)]).df()
    except Exception:
        # Older panels may lack some columns — fall back to minimal select
        q2 = f"""
        SELECT date, CAST(store_id AS VARCHAR) AS store_id, CAST(sku_id AS VARCHAR) AS sku_id,
               peer_ratio_7
        FROM read_parquet('{path}')
        WHERE CAST(date AS DATE) = CAST(? AS DATE)
          AND CAST(sku_id AS VARCHAR) = ?
          AND candidate = true
          AND peer_ratio_7 IS NOT NULL
          AND peer_ratio_7 < ?
        ORDER BY store_id
        """
        df = duckdb.execute(q2, [day, str(sku_id), float(max_peer)]).df()
    if len(df):
        df["date"] = pd.to_datetime(df["date"])
    return df


def load_cspi_members(day, sku_id: str, max_peer: float = 0.4) -> pd.DataFrame:
    p = get_paths().scored_panel
    if not p.exists():
        return pd.DataFrame()
    day_s = pd.Timestamp(day).strftime("%Y-%m-%d")
    return _cspi_members(str(p).replace("\\", "/"), _mtime(p), day_s, str(sku_id), float(max_peer))


def pipeline_ready() -> bool:
    paths = get_paths()
    return paths.metadata.exists() and (paths.processed / "alerts.parquet").exists() and paths.scored_panel.exists()


def load_data_freshness(business_date) -> dict:
    """Panel / alerts file mtimes + selected business date (Phase A2)."""
    from src.ops_loop import data_freshness

    paths = get_paths()
    return data_freshness(
        business_date=business_date,
        panel_path=paths.scored_panel,
        alerts_path=paths.processed / "alerts.parquet",
    )


@st.cache_data(show_spinner=False)
def _series(path: str, mtime: float, store_id: str, sku_id: str) -> pd.DataFrame:
    q = f"SELECT * FROM read_parquet('{path}') WHERE CAST(store_id AS VARCHAR) = ? AND CAST(sku_id AS VARCHAR) = ? ORDER BY date"
    df = duckdb.execute(q, [store_id, sku_id]).df()
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_series(store_id: str, sku_id: str) -> pd.DataFrame:
    p = get_paths().scored_panel
    return _series(str(p).replace("\\", "/"), _mtime(p), str(store_id), str(sku_id))


@st.cache_data(show_spinner=False)
def _peers(path: str, mtime: float, sku_id: str) -> pd.DataFrame:
    q = (
        f"SELECT date, CAST(store_id AS VARCHAR) AS store_id, units_sold, expected_units FROM read_parquet('{path}') "
        f"WHERE CAST(sku_id AS VARCHAR) = ? ORDER BY date"
    )
    df = duckdb.execute(q, [sku_id]).df()
    df["date"] = pd.to_datetime(df["date"])
    return df


def load_peers(sku_id: str) -> pd.DataFrame:
    p = get_paths().scored_panel
    return _peers(str(p).replace("\\", "/"), _mtime(p), str(sku_id))


@st.cache_data(show_spinner=False)
def _sku_index(path: str, mtime: float) -> pd.DataFrame:
    cols = set(duckdb.execute(f"SELECT * FROM read_parquet('{path}') LIMIT 0").df().columns)
    opt = [c for c in ("store_name", "city", "state", "brand", "pack_size") if c in cols]
    extra = "".join(f", CAST({c} AS VARCHAR) AS {c}" for c in opt)
    q = (
        f"SELECT DISTINCT CAST(store_id AS VARCHAR) AS store_id, CAST(sku_id AS VARCHAR) AS sku_id, "
        f"CAST(product_name AS VARCHAR) AS product_name, CAST(category AS VARCHAR) AS category{extra} "
        f"FROM read_parquet('{path}') ORDER BY store_id, sku_id"
    )
    return duckdb.execute(q).df()


@st.cache_data(show_spinner=False)
def load_store_master() -> pd.DataFrame:
    """Store master with city and state when the dataset supplies them."""
    from src.data_loader import load_table

    try:
        df = load_table(get_config(), "stores")
    except Exception:
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()
    df["store_id"] = df["store_id"].astype(str)
    for c in ("store_name", "city", "state", "format"):
        if c in df.columns:
            df[c] = df[c].astype(str).replace({"nan": ""})
    return df.drop_duplicates("store_id")


@st.cache_data(show_spinner=False)
def product_master() -> pd.DataFrame:
    """Item master as supplied (barcode, MRP, ...) - empty when the dataset has no products file."""
    from src.data_loader import load_table

    try:
        df = load_table(get_config(), "products")
    except Exception:
        return pd.DataFrame()
    if df is None:
        return pd.DataFrame()
    df["sku_id"] = df["sku_id"].astype(str)
    return df.drop_duplicates("sku_id").set_index("sku_id")


def sku_index() -> pd.DataFrame:
    p = get_paths().scored_panel
    return _sku_index(str(p).replace("\\", "/"), _mtime(p))


def load_report_csv(name: str) -> pd.DataFrame:
    p = get_paths().reports / name
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    return df


@st.cache_data(show_spinner="Loading sales opportunities...")
def _sales_opportunities(
    path: str,
    mtime: float,
    day_iso: str,
    lookback_days: int,
    store_id: str | None,
    limit: int,
) -> pd.DataFrame:
    """Underperformers for one as-of day over a trailing window (DuckDB — no full-panel load)."""
    from src.sales_opportunities import (
        MIN_EXPECTED_WINDOW,
        MISSING_SHARE,
        UNDERPERFORM_RATIO,
        WEAK_DEMAND_EXPECTED,
    )

    day = pd.Timestamp(day_iso)
    start = (day - pd.Timedelta(days=int(lookback_days))).strftime("%Y-%m-%d")
    end = day.strftime("%Y-%m-%d")
    store_filter = "AND CAST(store_id AS VARCHAR) = ?" if store_id else ""
    params: list = [path, start, end]
    if store_id:
        params.append(str(store_id))
    params.extend([end, end, end])  # on_hand / base_rate / velocity as-of day

    # Observed expected/actual only on days with sales_observed — missing sales stay missing.
    # CTE name must not be `window` (DuckDB reserved).
    q = f"""
    WITH win AS (
      SELECT
        CAST(store_id AS VARCHAR) AS store_id,
        CAST(sku_id AS VARCHAR) AS sku_id,
        CAST(product_name AS VARCHAR) AS product_name,
        CAST(category AS VARCHAR) AS category,
        CAST(brand AS VARCHAR) AS brand,
        date,
        sales_observed,
        units_sold,
        expected_units,
        on_hand,
        base_rate,
        CAST(velocity_band AS VARCHAR) AS velocity_band,
        peer_ratio_7,
        closure_flag
      FROM read_parquet(?)
      WHERE date > ? AND date <= ?
        AND COALESCE(closure_flag, FALSE) = FALSE
        {store_filter}
    ),
    agg AS (
      SELECT
        store_id, sku_id,
        any_value(product_name) AS product_name,
        any_value(category) AS category,
        any_value(brand) AS brand,
        SUM(CASE WHEN sales_observed THEN units_sold ELSE 0 END) AS actual_units,
        SUM(CASE WHEN sales_observed THEN expected_units ELSE 0 END) AS expected_units,
        COUNT(*) AS n_days,
        SUM(CASE WHEN sales_observed THEN 1 ELSE 0 END) AS n_observed,
        SUM(CASE WHEN NOT sales_observed THEN 1 ELSE 0 END) AS n_missing,
        MAX(CASE WHEN date = ? THEN on_hand END) AS on_hand_asof,
        MAX(CASE WHEN date = ? THEN base_rate END) AS base_rate,
        MAX(CASE WHEN date = ? THEN velocity_band END) AS velocity_band,
        AVG(peer_ratio_7) AS peer_ratio_7
      FROM win
      GROUP BY store_id, sku_id
    )
    SELECT *
    FROM agg
    WHERE on_hand_asof IS NOT NULL AND on_hand_asof >= 1
      AND (
        (n_days > 0 AND n_missing >= n_days * {MISSING_SHARE})
        OR (expected_units >= {MIN_EXPECTED_WINDOW} AND actual_units < {UNDERPERFORM_RATIO} * expected_units)
        OR (expected_units < {WEAK_DEMAND_EXPECTED} AND expected_units > 0 AND actual_units <= expected_units)
      )
    ORDER BY (expected_units - actual_units) DESC
    LIMIT {int(limit)}
    """
    df = duckdb.execute(q, params).df()
    if len(df):
        df["as_of_date"] = day
        df["lookback_days"] = int(lookback_days)
    return df


def load_sales_opportunities(
    day,
    lookback_days: int = 7,
    store_id: str | None = None,
    limit: int = 80,
) -> pd.DataFrame:
    """Trailing-window underperformers for Sales Opportunities (read-only)."""
    p = get_paths().scored_panel
    if not p.exists():
        return pd.DataFrame()
    day_iso = pd.Timestamp(day).strftime("%Y-%m-%d")
    return _sales_opportunities(
        str(p).replace("\\", "/"),
        _mtime(p),
        day_iso,
        int(lookback_days),
        None if not store_id or store_id == "All stores" else str(store_id),
        int(limit),
    )


@st.cache_data(show_spinner="Loading post-check panel window...")
def _post_check_metrics(
    path: str,
    mtime: float,
    pairs_key: str,
    window_days: int,
) -> pd.DataFrame:
    """Aggregate panel sales after each audit alert_date (DuckDB — no full-panel load).

    pairs_key is a stable JSON list of {store_id, sku_id, alert_date}.
    Observed units/expected only on sales_observed days — missing sales stay missing.
    """
    import json

    from src.outcome_verify import POST_CHECK_DAYS

    pairs = json.loads(pairs_key)
    if not pairs:
        return pd.DataFrame()
    window_days = int(window_days or POST_CHECK_DAYS)
    keys = pd.DataFrame(pairs)
    keys["store_id"] = keys["store_id"].astype(str)
    keys["sku_id"] = keys["sku_id"].astype(str)
    keys["alert_date"] = pd.to_datetime(keys["alert_date"]).dt.strftime("%Y-%m-%d")
    keys = keys.drop_duplicates(["store_id", "sku_id", "alert_date"])

    min_d = (pd.to_datetime(keys["alert_date"]).min() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    max_d = (pd.to_datetime(keys["alert_date"]).max() + pd.Timedelta(days=window_days)).strftime("%Y-%m-%d")
    store_ids = sorted(keys["store_id"].unique().tolist())
    sku_ids = sorted(keys["sku_id"].unique().tolist())
    # Bound the panel scan; IN-lists keep this off a full-panel load.
    store_ph = ", ".join(["?"] * len(store_ids))
    sku_ph = ", ".join(["?"] * len(sku_ids))
    q = f"""
    SELECT
      CAST(store_id AS VARCHAR) AS store_id,
      CAST(sku_id AS VARCHAR) AS sku_id,
      date,
      sales_observed,
      units_sold,
      expected_units,
      on_hand,
      closure_flag
    FROM read_parquet(?)
    WHERE date >= ? AND date <= ?
      AND CAST(store_id AS VARCHAR) IN ({store_ph})
      AND CAST(sku_id AS VARCHAR) IN ({sku_ph})
      AND COALESCE(closure_flag, FALSE) = FALSE
    """
    panel = duckdb.execute(q, [path, min_d, max_d, *store_ids, *sku_ids]).df()
    if panel.empty:
        out = keys.copy()
        out["actual_units"] = 0.0
        out["expected_units"] = 0.0
        out["n_days"] = 0
        out["n_observed"] = 0
        out["n_missing"] = 0
        out["on_hand_end"] = np.nan
        out["window_days"] = window_days
        return out

    panel["date"] = pd.to_datetime(panel["date"])
    rows = []
    for r in keys.itertuples(index=False):
        start = pd.Timestamp(r.alert_date) + pd.Timedelta(days=1)
        end = pd.Timestamp(r.alert_date) + pd.Timedelta(days=window_days)
        sub = panel[
            (panel["store_id"] == r.store_id)
            & (panel["sku_id"] == r.sku_id)
            & (panel["date"] >= start)
            & (panel["date"] <= end)
        ]
        n_days = int(len(sub))
        if n_days == 0:
            rows.append(
                {
                    "store_id": r.store_id,
                    "sku_id": r.sku_id,
                    "alert_date": r.alert_date,
                    "actual_units": 0.0,
                    "expected_units": 0.0,
                    "n_days": 0,
                    "n_observed": 0,
                    "n_missing": 0,
                    "on_hand_end": np.nan,
                    "window_days": window_days,
                }
            )
            continue
        obs = sub["sales_observed"].fillna(False).astype(bool)
        n_observed = int(obs.sum())
        n_missing = int((~obs).sum())
        actual = float(sub.loc[obs, "units_sold"].fillna(0).sum()) if n_observed else 0.0
        expected = float(sub.loc[obs, "expected_units"].fillna(0).sum()) if n_observed else 0.0
        # on_hand on last day in window (system stock — not proof of shelf availability)
        last = sub.sort_values("date").iloc[-1]
        on_end = last["on_hand"] if pd.notna(last.get("on_hand")) else np.nan
        rows.append(
            {
                "store_id": r.store_id,
                "sku_id": r.sku_id,
                "alert_date": r.alert_date,
                "actual_units": actual,
                "expected_units": expected,
                "n_days": n_days,
                "n_observed": n_observed,
                "n_missing": n_missing,
                "on_hand_end": float(on_end) if on_end == on_end else np.nan,
                "window_days": window_days,
            }
        )
    return pd.DataFrame(rows)


def load_post_check_metrics(audits: pd.DataFrame, window_days: int | None = None) -> pd.DataFrame:
    """Post-audit panel aggregates for outcome verify (Phase C)."""
    import json

    from src.outcome_verify import POST_CHECK_DAYS

    p = get_paths().scored_panel
    if not p.exists() or audits is None or len(audits) == 0:
        return pd.DataFrame()
    need = audits[["store_id", "sku_id", "alert_date"]].drop_duplicates()
    pairs = [
        {
            "store_id": str(r.store_id),
            "sku_id": str(r.sku_id),
            "alert_date": pd.Timestamp(r.alert_date).strftime("%Y-%m-%d"),
        }
        for r in need.itertuples(index=False)
    ]
    pairs_key = json.dumps(sorted(pairs, key=lambda x: (x["alert_date"], x["store_id"], x["sku_id"])))
    return _post_check_metrics(
        str(p).replace("\\", "/"),
        _mtime(p),
        pairs_key,
        int(window_days or POST_CHECK_DAYS),
    )


def load_public_dev_score() -> dict:
    """Official evaluate.py public-dev metrics for Model Evaluation.

    Prefer a live `reports/official_score_dev.json` from score_dev_window.py.
    Fall back to the committed snapshot in docs/public_dev_score.json (same numbers,
    marked as snapshot) so the dashboard still shows real values after a fresh clone
    without inventing metrics.
    """
    import json

    live = get_paths().reports / "official_score_dev.json"
    full = get_paths().reports / "official_score_dev_full.json"
    if live.exists():
        try:
            data = json.loads(live.read_text(encoding="utf-8"))
            data["_source"] = "live"
            data["_path"] = str(live)
            data.setdefault("baseline_dev_p20_approx", 0.4)
            # P1 shortlist metrics live on the full bundle extras
            if full.exists():
                try:
                    extras = (json.loads(full.read_text(encoding="utf-8")) or {}).get("extras") or {}
                    if extras.get("shortlist_precision"):
                        data["shortlist_precision"] = extras["shortlist_precision"]
                    if extras.get("experiment_id"):
                        data["experiment_id"] = extras["experiment_id"]
                except Exception as exc:
                    import logging

                    logging.getLogger(__name__).debug("optional score extras skipped: %s", exc)
            return data
        except Exception as exc:
            import logging

            logging.getLogger(__name__).warning("live official_score_dev.json unreadable: %s", exc)
    snap = ROOT / "docs" / "public_dev_score.json"
    if snap.exists():
        try:
            data = json.loads(snap.read_text(encoding="utf-8"))
            data["_source"] = "snapshot"
            data["_path"] = str(snap)
            return data
        except Exception as exc:
            import logging

            logging.getLogger(__name__).warning("docs/public_dev_score.json unreadable: %s", exc)
    return {}


def load_eval_freshness() -> dict:
    """Panel + public-dev score file ages for Model Evaluation (Phase E1 — not drift)."""
    from src.ops_loop import eval_freshness

    paths = get_paths()
    score = load_public_dev_score()
    return eval_freshness(
        panel_path=paths.scored_panel,
        score_path=score.get("_path"),
        score_source=score.get("_source"),
    )
