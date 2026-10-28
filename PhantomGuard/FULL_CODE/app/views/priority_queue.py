from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from components.data import (get_audit_store, get_config, load_alerts, load_meta, load_supply, pipeline_ready,
                            product_master)
from components.picklist import picklist_html
from components.ui import (alert_key_html, cause_label, footnote, kpi, money, no_data_message, reasons_html,
                           recent_check_chip_html, risk_badge, section, setup_page, status_chip_html,
                           store_labels)
from src.alert_clarity import evidence_label, next_action, short_reason
from src.alert_status import RECENT_CHECK_DAYS, attach_queue_status, recent_check
from src.ops_loop import alert_key
from src.outcome_verify import RECURRENCE_DAYS, recurrence_set

if not pipeline_ready():
    setup_page("Daily Priority Queue")
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur = cfg["revenue"]["currency"]
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page("Daily Priority Queue",
           f"Today’s top {meta['top_k']} shelf checks — pick a row for detail.",
           meta, day)
today = alerts[alerts["date"] == day].copy()
if today.empty:
    st.info("No alerts for this date. Pick another business date in the sidebar.")
    st.stop()

names = store_labels(alerts)
today["store_label"] = today["store_id"].map(names)
today["cause"] = today.apply(cause_label, axis=1)
today["short_reason"] = today.apply(short_reason, axis=1)
today["next_action"] = today.apply(next_action, axis=1)
today["evidence"] = today.apply(evidence_label, axis=1)

all_audits = get_audit_store().all()
today = attach_queue_status(today, all_audits, day)
today["alert_key"] = [alert_key(day, r.store_id, r.sku_id) for r in today.itertuples(index=False)]
today["recent_check"] = [
    (recent_check(all_audits, r.store_id, r.sku_id, day) or {}).get("label", "")
    for r in today.itertuples(index=False)
]
recur_keys = recurrence_set(all_audits, alerts, within_days=RECURRENCE_DAYS, as_of=day)
today["recurred"] = [
    (str(r.store_id), str(r.sku_id)) in recur_keys for r in today.itertuples(index=False)
]

with st.container(key="filters"):
    f1, f2, f3, f4 = st.columns([1.5, 1.6, 1.15, 1.5], vertical_alignment="bottom")
    store_opts = ["All stores"] + sorted(today["store_id"].unique(), key=lambda s: names.get(s, s))
    if st.session_state.get("pq_store") not in store_opts:
        st.session_state.pop("pq_store", None)
    store = f1.selectbox("Store", store_opts, key="pq_store",
                         format_func=lambda s: s if s == "All stores" else names.get(s, s))
    cat_sel = f2.multiselect("Category", sorted(today["category"].unique()), placeholder="All categories")
    min_risk = f3.slider("Minimum rank score", 0, 100, 0, 5)
    search = f4.text_input("Search", placeholder="Product, brand or SKU")

q = today
if store != "All stores":
    q = q[q["store_id"] == store]
if cat_sel:
    q = q[q["category"].isin(cat_sel)]
q = q[q["risk_score"] >= min_risk]
if search.strip():
    s = search.strip().lower()
    hay = q["sku_id"].str.lower() + " " + q["product_name"].str.lower()
    q = q[hay.str.contains(s, regex=False)]
q = q.sort_values(["store_label", "rank"]).reset_index(drop=True)

n_follow = int((q["status"] == "Follow-up").sum())
n_closed = int((q["status"] == "Closed").sum())
n_inspected = int((q["status"] == "Inspected").sum())
n_done = n_follow + n_closed + n_inspected
n_recent = int((q["recent_check"].astype(str).str.len() > 0).sum())

st.write("")
c = st.columns(4)
kpi(c[0], "Checks listed", f"{len(q):,}", "store" if store != "All stores" else f"{q['store_id'].nunique()} stores")
kpi(c[1], "Revenue at risk", money(q["recoverable_next_h"].sum(), cur), "next 7 days · estimate on alerts")
kpi(c[2], "Rank score 70+", f"{int((q['risk_score'] >= 70).sum())}", "ordering only · not a probability")
kpi(c[3], "Done / follow-up", f"{n_done} / {len(q)}",
    f"closed {n_closed} · follow-up {n_follow} · inspected {n_inspected}"
    + (f" · {n_recent} recently checked ({RECENT_CHECK_DAYS}d)" if n_recent else ""))
st.write("")

table_col, detail_col = st.columns([3, 1], gap="medium")
with table_col, st.container(key="card_queue"):
    section("Shelf-check list", "select a row for evidence")
    if q.empty:
        st.info("No rows match these filters.")
        event = None
    else:
        q = q.copy()
        q["store_short"] = q["store_label"].astype(str).str.split(",").str[0]
        # Lean table: status lives in the detail chip only (no Status filter / column).
        cols = {"rank": "#", "product_name": "Product", "store_short": "Store", "short_reason": "Why",
                "next_action": "Do next", "risk_score": "Score"}
        if store != "All stores":
            cols.pop("store_short")
        view = q[list(cols)].rename(columns=cols)
        event = st.dataframe(
            view, hide_index=True, width="stretch", height=560, on_select="rerun", selection_mode="single-row",
            column_config={
                "#": st.column_config.NumberColumn(width=36),
                "Product": st.column_config.TextColumn(width=180),
                "Store": st.column_config.TextColumn(width=110),
                "Why": st.column_config.TextColumn(width=130),
                "Do next": st.column_config.TextColumn(width=140),
                "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f", width=90),
            })

sel = event.selection.rows if event and event.selection else []
# Guard stale selection after filter changes (Streamlit can keep an out-of-range index).
if sel and (q.empty or sel[0] >= len(q)):
    sel = []
with detail_col, st.container(key="card_detail"):
    if not sel:
        section("Alert details")
        st.caption("Select a row." if not q.empty else "Adjust filters to see checks.")
    else:
        a = q.iloc[sel[0]]
        st.session_state["pg_store"], st.session_state["pg_sku"] = a["store_id"], a["sku_id"]
        meta_line = " · ".join(x for x in (a.get("brand", ""), a.get("pack_size", ""), a["sku_id"]) if x)
        done_by = a.get("done_by")
        done_line = ""
        if isinstance(done_by, str) and done_by.strip():
            done_line = f'<div class="pg-item-meta">Done by: <b>{html.escape(done_by.strip())}</b></div>'
        recur_chip = (
            recent_check_chip_html(f"Recurred within {RECURRENCE_DAYS}d")
            if bool(a.get("recurred")) else ""
        )
        st.markdown(
            f'{risk_badge(a["risk_score"])} {status_chip_html(str(a["status"]))}'
            f'<div class="pg-item-title" style="margin-top:8px">{html.escape(a["product_name"])}</div>'
            f'<div class="pg-item-meta">{html.escape(meta_line)}</div>'
            f'<div class="pg-item-meta">{html.escape(str(a["store_label"]).split(",")[0])} · #{int(a["rank"])}</div>'
            f'{alert_key_html(a["alert_key"])}{done_line}'
            f'{recent_check_chip_html(str(a.get("recent_check") or ""))}{recur_chip}'
            f'<div class="pg-kv"><div><span>Stock</span><b>{int(a["on_hand"])}</b></div>'
            f'<div><span>No sale</span><b>{int(a["zero_streak"])}d</b></div>'
            f'<div><span>At risk</span><b>{money(a["recoverable_next_h"], cur)}</b></div></div>',
            unsafe_allow_html=True)
        st.markdown(
            f'<div class="pg-action" style="margin-top:10px"><div class="lab">Do next</div>'
            f'<p class="body">{html.escape(a["next_action"])}</p></div>',
            unsafe_allow_html=True)
        with st.expander("Evidence", expanded=False):
            st.markdown(reasons_html(a["reasons"], a["caveats"]), unsafe_allow_html=True)
            st.caption(f"Cause hint: {a['cause']} (unconfirmed) · {a['evidence']}")
        b1, b2 = st.columns(2)
        if b1.button("Investigate", type="primary", width="stretch"):
            st.switch_page("views/sku_investigation.py")
        if b2.button("Record check", width="stretch"):
            st.session_state["pg_inspect_store"] = a["store_id"]
            st.switch_page("views/physical_inspection.py")

if not q.empty:
    d1, d2, _ = st.columns([1, 1, 2.2])
    pm = product_master()
    barcodes = pm["barcode"].astype(str).to_dict() if "barcode" in pm.columns else {}
    scope = names.get(store, store) if store != "All stores" else "all stores"
    d1.download_button(f"Printable list · {scope}", picklist_html(q, day, names, barcodes, bool(meta.get("synthetic"))),
                       file_name=f"phantomguard_checklist_{day:%Y%m%d}_{store if store != 'All stores' else 'all'}.html",
                       mime="text/html", icon=":material/print:", width="stretch",
                       help="Opens in a browser; print it (Ctrl+P) - one page per store.")
    export_cols = ["alert_key", "date", "store_id", "store_name", "city", "rank", "sku_id", "product_name", "brand",
                   "pack_size", "category", "risk_score", "zero_streak", "on_hand", "expected_units_in_streak",
                   "value_missed_to_date", "recoverable_next_h", "cause", "short_reason", "next_action", "evidence",
                   "status", "done_by", "recent_check", "reasons", "caveats"]
    export_cols = [c for c in export_cols if c in q.columns]
    d2.download_button("Pick list (CSV)", q[export_cols].to_csv(index=False).encode("utf-8"),
                       file_name=f"phantomguard_picklist_{day:%Y%m%d}.csv", mime="text/csv", icon=":material/download:",
                       width="stretch")

supply = load_supply()
if len(supply) and "date" in supply.columns:
    day_supply = supply[supply["date"] == day].sort_values("score", ascending=False)
    if len(day_supply):
        st.write("")
        with st.container(key="card_supply"):
            section("Not a shelf check", "quiet in other stores — one supply item, not a check in every store")
            show = day_supply.rename(columns={"product_name": "Product", "category": "Category",
                                              "n_stores": "Stores", "peer_ratio_7": "Peer sales ratio",
                                              "score": "Rank score"})
            st.dataframe(show[["Product", "Category", "Stores", "Peer sales ratio", "Rank score"]],
                         hide_index=True, width="stretch",
                         column_config={
                             "Stores": st.column_config.NumberColumn(format="%d"),
                             "Peer sales ratio": st.column_config.NumberColumn(format="%.2f"),
                             "Rank score": st.column_config.NumberColumn(format="%.0f"),
                         })

footnote(meta, "Rank score is ordering (0–100), not a probability. ₹ at risk are estimates. "
               f"Recent-check notes use a {RECENT_CHECK_DAYS}-day lookback and never drop the row.")
