"""CSPI — Cross-Store Phantom Intelligence (Phase 1). Display / ops only."""

from __future__ import annotations

import html

import pandas as pd
import streamlit as st
from components.access import require_authentication, require_page
from components.data import (
    get_config,
    get_cspi_store,
    load_cspi_members,
    load_meta,
    load_supply,
    pipeline_ready,
)
from components.ui import footnote, kpi_cards, no_data_message, section, setup_page

from src.cspi import (
    HYP_NOTE,
    build_cspi_candidates,
    cspi_enabled,
    enrich_hypotheses,
    summarize_cspi_day,
)
from src.cspi_store import (
    CLOSE_OTHER,
    CLOSE_REASON_LABELS,
    CLOSE_REASONS,
    STATUS_CLOSED,
    STATUS_OPEN,
    STATUS_REVIEWED,
)
from src.ranking import CHAIN_PEER_MAX

user = require_authentication()
require_page(user, "chain_investigations")

if not pipeline_ready():
    setup_page("Chain Investigations")
    no_data_message()
    st.stop()

cfg = get_config()
meta = load_meta()
if not cspi_enabled(cfg):
    setup_page("Chain Investigations")
    st.info("CSPI is disabled in config (`innovations.cspi.enabled`).")
    st.stop()

cspi_cfg = (cfg.get("innovations") or {}).get("cspi") or {}
min_stores = int(cspi_cfg.get("min_stores", 3))
max_peer = float(cspi_cfg.get("max_peer_ratio", CHAIN_PEER_MAX))

supply = load_supply()
if supply.empty:
    setup_page("Chain Investigations", "Cross-store phantom patterns", meta)
    st.warning("No `supply_alerts.parquet` yet. Run the pipeline once to build chain-supply rows.")
    st.stop()

day = pd.Timestamp(st.session_state.get("pg_date", supply["date"].max()))
setup_page(
    "Chain Investigations",
    "One chain-level case when the same SKU is quiet across many stores — not five separate shelf tickets.",
    meta,
    day,
)

st.caption("Display / ops only — does **not** change Top-20 ranking or official Precision@20. " + HYP_NOTE)

candidates = build_cspi_candidates(
    supply,
    day=day,
    min_stores=min_stores,
    max_peer_ratio=max_peer,
)
# Enrich hypotheses using member panel slices (cached per SKU)
member_map: dict[str, pd.DataFrame] = {}
for sku in candidates["sku_id"].astype(str).tolist() if len(candidates) else []:
    member_map[sku] = load_cspi_members(day, sku, max_peer=max_peer)
candidates = enrich_hypotheses(candidates, member_map)

store = get_cspi_store()
# Ensure open rows exist for today's candidates (idempotent)
for r in candidates.to_dict("records") if len(candidates) else []:
    store.upsert_open(
        cspi_id=str(r["cspi_id"]),
        alert_date=pd.Timestamp(r["date"]).strftime("%Y-%m-%d"),
        sku_id=str(r["sku_id"]),
        product_name=str(r.get("product_name") or ""),
        n_stores=int(r.get("n_stores") or 0),
        peer_ratio_7=float(r["peer_ratio_7"]) if pd.notna(r.get("peer_ratio_7")) else None,
        hypotheses=str(r.get("hypotheses") or ""),
    )
status_map = store.statuses_for_date(day.strftime("%Y-%m-%d"))
if len(candidates):
    candidates = candidates.copy()
    candidates["status"] = candidates["cspi_id"].map(lambda i: status_map.get(str(i), STATUS_OPEN))

summary = summarize_cspi_day(candidates)
kpi_cards(
    [
        ("Chain cases today", f"{summary.get('n_cases', 0)}", f"≥{min_stores} stores · peer < {max_peer}"),
        (
            "Median stores / case",
            f"{summary.get('median_stores', 0):.0f}" if summary.get("available") else "—",
            "quiet candidates sharing the SKU",
        ),
        ("Affects submission?", "No", "innovations.cspi.affects_submission = false"),
    ]
)

section("Today's chain candidates", "select a row to review stores and mark HQ status")
if candidates.empty:
    st.info("No CSPI candidates for this business date (try another date in the sidebar).")
    footnote(meta, "CSPI uses supply_alerts + peer silence only.")
    st.stop()

view = candidates[
    ["cspi_id", "sku_id", "product_name", "category", "n_stores", "peer_ratio_7", "hypotheses", "status", "score"]
].copy()
view = view.rename(
    columns={
        "cspi_id": "Case",
        "sku_id": "SKU",
        "product_name": "Product",
        "category": "Category",
        "n_stores": "Stores",
        "peer_ratio_7": "Peer ratio",
        "hypotheses": "Hypotheses",
        "status": "Status",
        "score": "Score",
    }
)
event = st.dataframe(
    view,
    hide_index=True,
    width="stretch",
    height=360,
    on_select="rerun",
    selection_mode="single-row",
    key="cspi_table",
    column_config={
        "Peer ratio": st.column_config.NumberColumn(format="%.2f"),
        "Score": st.column_config.NumberColumn(format="%.2f"),
    },
)
sel = event.selection.rows if event and getattr(event, "selection", None) else []
if not sel:
    st.caption("Select a case row to open the investigation panel.")
    footnote(meta, "CSPI Phase 1 — chain board only.")
    st.stop()

chosen = candidates.iloc[sel[0]]
cspi_id = str(chosen["cspi_id"])
sku = str(chosen["sku_id"])
members = member_map.get(sku, load_cspi_members(day, sku, max_peer=max_peer))

st.markdown(
    f'<div class="pg-brief" style="grid-template-columns:1fr 1fr 1fr;margin-top:12px">'
    f'<div class="cell"><span>Case</span><b>{html.escape(cspi_id)}</b></div>'
    f'<div class="cell"><span>SKU</span><b>{html.escape(sku)}</b></div>'
    f'<div class="cell"><span>Hypotheses</span><b>{html.escape(str(chosen.get("hypotheses") or ""))}</b></div>'
    f"</div>",
    unsafe_allow_html=True,
)
st.caption(HYP_NOTE)
try:
    from src.integrations.erp_stub import lookup_supply_chain_context

    erp = lookup_supply_chain_context(
        sku_id=sku,
        store_ids=members["store_id"].astype(str).tolist() if len(members) else [],
    )
    st.caption(f"Phase 6 ERP stub: {erp.get('note')}")
except Exception as exc:
    import logging

    logging.getLogger(__name__).debug("ERP stub caption skipped: %s", exc)

section("Stores involved", "quiet candidates that day — not a theft list")
if members.empty:
    st.info("No member stores resolved from the scored panel for this SKU-day.")
else:
    show = members.copy()
    rename = {
        "store_id": "Store",
        "store_name": "Name",
        "on_hand": "System stock",
        "units_sold": "Units sold",
        "peer_ratio_7": "Peer ratio",
        "promo_flag": "Promo",
        "stock_unchanged_days": "Stock frozen (d)",
        "zero_streak": "Zero streak",
    }
    cols = [c for c in rename if c in show.columns]
    st.dataframe(show[cols].rename(columns=rename), hide_index=True, width="stretch", height=280)

section("HQ actions", "Phase 3 close reasons feed adaptive advice — still advisory / no Top-20 rewrite")
cur_status = status_map.get(cspi_id, STATUS_OPEN)
cur_row = store.get(cspi_id) or {}
close_reason = st.selectbox(
    "Close reason (when closing)",
    options=list(CLOSE_REASONS),
    index=list(CLOSE_REASONS).index(cur_row.get("close_reason") or CLOSE_OTHER)
    if (cur_row.get("close_reason") or CLOSE_OTHER) in CLOSE_REASONS
    else 0,
    format_func=lambda r: CLOSE_REASON_LABELS.get(r, r),
    help="Promo/sync → suppress local repeats; local shrink → re-enable inspect-now (except Top-5 always).",
)
c1, c2, c3 = st.columns(3)
with c1:
    if st.button("Mark reviewed", type="primary", width="stretch", disabled=cur_status == STATUS_REVIEWED):
        store.set_status(cspi_id, STATUS_REVIEWED, updated_by=str(user.get("email") or ""))
        st.rerun()
with c2:
    if st.button("Close case", width="stretch", disabled=cur_status == STATUS_CLOSED):
        store.set_status(
            cspi_id,
            STATUS_CLOSED,
            updated_by=str(user.get("email") or ""),
            close_reason=close_reason,
        )
        st.rerun()
with c3:
    if st.button("Re-open", width="stretch", disabled=cur_status == STATUS_OPEN):
        store.set_status(cspi_id, STATUS_OPEN, updated_by=str(user.get("email") or ""))
        st.rerun()
if cur_status == STATUS_CLOSED and cur_row.get("close_reason"):
    st.caption(f"Closed as: {CLOSE_REASON_LABELS.get(cur_row['close_reason'], cur_row['close_reason'])}")

b1, b2 = st.columns(2)
if b1.button("Open SKU Investigation", width="stretch"):
    st.session_state["pg_sku"] = sku
    st.switch_page("views/sku_investigation.py")
if b2.button("Open Priority Queue", width="stretch"):
    st.switch_page("views/priority_queue.py")

footnote(meta, "CSPI Phase 1–3 — chain board + adaptive wiring (ops). Ranking / P@20 unchanged.")
