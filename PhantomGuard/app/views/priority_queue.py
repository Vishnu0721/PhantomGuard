from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from components.data import (get_audit_store, get_config, load_alerts, load_meta, load_supply, pipeline_ready,
                            product_master)
from components.picklist import picklist_html
from components.ui import (cause_label, footnote, kpi, money, no_data_message, reasons_html, risk_badge, section,
                           setup_page, store_labels)

if not pipeline_ready():
    setup_page("Daily Priority Queue")
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur = cfg["revenue"]["currency"]
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page("Daily Priority Queue",
           f"Up to {meta['top_k']} products per store, ordered by rank score (highest first). "
           f"Pick a row to see why it was flagged.",
           meta, day)
today = alerts[alerts["date"] == day].copy()
if today.empty:
    st.info("No alerts for this date. Pick another business date in the sidebar.")
    st.stop()

names = store_labels(alerts)
today["store_label"] = today["store_id"].map(names)
today["cause"] = today.apply(cause_label, axis=1)

with st.container(key="filters"):
    f1, f2, f3, f4 = st.columns([1.5, 1.6, 1.15, 1.5], vertical_alignment="bottom")
    store_opts = ["All stores"] + sorted(today["store_id"].unique(), key=lambda s: names.get(s, s))
    if st.session_state.get("pq_store") not in store_opts:
        st.session_state.pop("pq_store", None)
    store = f1.selectbox("Store", store_opts, key="pq_store",
                         format_func=lambda s: s if s == "All stores" else names.get(s, s))
    cat_sel = f2.multiselect("Category", sorted(today["category"].unique()), placeholder="All categories")
    min_risk = f3.slider("Minimum rank score", 0, 100, 0, 5)
    search = f4.text_input("Search", placeholder="Product, brand or SKU code")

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

audits = get_audit_store().latest_per_alert()
if len(audits):
    audits = audits[audits["alert_date"] == day.strftime("%Y-%m-%d")][["store_id", "sku_id", "outcome"]]
    q = q.merge(audits, on=["store_id", "sku_id"], how="left")
else:
    q = q.assign(outcome=None)
q["status"] = q["outcome"].fillna("To check").str.split(" - | \\(| /", regex=True).str[0]
q = q.sort_values(["store_label", "rank"]).reset_index(drop=True)

st.write("")
c = st.columns(4)
kpi(c[0], "Checks listed", f"{len(q):,}", "store" if store != "All stores" else f"{q['store_id'].nunique()} stores")
kpi(c[1], "Revenue at risk", money(q["recoverable_next_h"].sum(), cur), "next 7 days, estimate")
kpi(c[2], "Rank score 70+", f"{int((q['risk_score'] >= 70).sum())}", "top of the ordering")
kpi(c[3], "Checked", f"{int((q['status'] != 'To check').sum())} / {len(q)}", "inspections recorded")
st.write("")

table_col, detail_col = st.columns([3, 1], gap="medium")
with table_col, st.container(key="card_queue"):
    section("Shelf-check list", "select a row for details")
    q["store_short"] = q["store_label"].str.split(",").str[0]
    cols = {"rank": "#", "product_name": "Product", "store_short": "Store", "risk_score": "Rank score",
            "zero_streak": "No sale (d)", "on_hand": "Stock", "recoverable_next_h": "At risk",
            "cause": "Possible cause", "status": "Status"}
    if store != "All stores":
        cols.pop("store_short")
    view = q[list(cols)].rename(columns=cols)
    event = st.dataframe(
        view, hide_index=True, width="stretch", height=560, on_select="rerun", selection_mode="single-row",
        column_config={
            "#": st.column_config.NumberColumn(width=32),
            "Product": st.column_config.TextColumn(width=168),
            "Store": st.column_config.TextColumn(width=96),
            "Rank score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f", width=84),
            "No sale (d)": st.column_config.NumberColumn(width=64),
            "Stock": st.column_config.NumberColumn(format="%d", width=52),
            "At risk": st.column_config.NumberColumn(format="\u20b9%.0f", width=70),
            "Possible cause": st.column_config.TextColumn(width=128),
            "Status": st.column_config.TextColumn(width=78),
        })

sel = event.selection.rows if event and event.selection else []
with detail_col, st.container(key="card_detail"):
    if not sel:
        section("Alert details")
        st.caption("Select a row in the list to see why the item was flagged and what to check.")
        if len(q):
            st.caption(f"Top item: **{q.iloc[0]['product_name']}** at {q.iloc[0]['store_label']}.")
    else:
        a = q.iloc[sel[0]]
        st.session_state["pg_store"], st.session_state["pg_sku"] = a["store_id"], a["sku_id"]
        meta_line = " · ".join(x for x in (a.get("brand", ""), a.get("pack_size", ""), a["sku_id"]) if x)
        st.markdown(
            f'{risk_badge(a["risk_score"])}'
            f'<div class="pg-item-title" style="margin-top:8px">{html.escape(a["product_name"])}</div>'
            f'<div class="pg-item-meta">{html.escape(meta_line)}</div>'
            f'<div class="pg-item-meta">{html.escape(a["store_label"])} · rank #{int(a["rank"])}</div>'
            f'<div class="pg-kv"><div><span>System stock</span><b>{int(a["on_hand"])}</b></div>'
            f'<div><span>Days no sale</span><b>{int(a["zero_streak"])}</b></div>'
            f'<div><span>At risk 7d</span><b>{money(a["recoverable_next_h"], cur)}</b></div></div>',
            unsafe_allow_html=True)
        section("Why this row is on the list", "Plain reasons, in the same order as the score")
        st.markdown(reasons_html(a["reasons"], a["caveats"]), unsafe_allow_html=True)
        st.markdown(f'<div class="pg-item-meta" style="margin-top:8px">Possible cause: <b>{html.escape(a["cause"])}'
                    f'</b> (unconfirmed)</div>', unsafe_allow_html=True)
        st.write("")
        b1, b2 = st.columns(2)
        if b1.button("Investigate", type="primary", width="stretch"):
            st.switch_page("views/sku_investigation.py")
        if b2.button("Record check", width="stretch"):
            st.session_state["pg_inspect_store"] = a["store_id"]
            st.switch_page("views/physical_inspection.py")

d1, d2, _ = st.columns([1, 1, 2.2])
pm = product_master()
barcodes = pm["barcode"].astype(str).to_dict() if "barcode" in pm.columns else {}
scope = names.get(store, store) if store != "All stores" else "all stores"
d1.download_button(f"Printable list · {scope}", picklist_html(q, day, names, barcodes, bool(meta.get("synthetic"))),
                   file_name=f"phantomguard_checklist_{day:%Y%m%d}_{store if store != 'All stores' else 'all'}.html",
                   mime="text/html", icon=":material/print:", width="stretch",
                   help="Opens in a browser; print it (Ctrl+P) - one page per store.")
export_cols = ["date", "store_id", "store_name", "city", "rank", "sku_id", "product_name", "brand", "pack_size",
               "category", "risk_score", "zero_streak", "on_hand", "expected_units_in_streak",
               "value_missed_to_date", "recoverable_next_h", "cause", "reasons", "caveats"]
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

footnote(meta, "Order: rank score, then estimated value missed, then SKU code. The rank score is a 0-100 "
               "ordering, not a calibrated probability. Values are estimates.")
