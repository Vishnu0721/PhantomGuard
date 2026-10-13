from __future__ import annotations

import pandas as pd
import streamlit as st

from components.data import get_audit_store, get_config, load_alerts, load_meta, pipeline_ready
from components.ui import money, no_data_message, setup_page, synthetic_banner

setup_page("Daily Priority Queue")
if not pipeline_ready():
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur = cfg["revenue"]["currency"]
synthetic_banner(meta)
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
today = alerts[alerts["date"] == day].copy()
st.caption(f"{day:%A, %d %b %Y} - up to {meta['top_k']} shelf checks per store, ranked by risk, then estimated "
           f"value missed, then SKU id. Risk is a 0-100 ranking score, not a calibrated probability.")

if today.empty:
    st.info("No alerts for this date. Pick another business date in the sidebar.")
    st.stop()

f1, f2, f3, f4 = st.columns([1.2, 1.6, 1, 1.4])
stores = sorted(today["store_id"].unique())
store = f1.selectbox("Store", ["All stores"] + stores)
cats = sorted(today["category"].astype(str).unique())
cat_sel = f2.multiselect("Category", cats)
min_risk = f3.slider("Min risk", 0, 100, 0, 5)
search = f4.text_input("Search SKU / product")

q = today
if store != "All stores":
    q = q[q["store_id"] == store]
if cat_sel:
    q = q[q["category"].astype(str).isin(cat_sel)]
q = q[q["risk_score"] >= min_risk]
if search.strip():
    s = search.strip().lower()
    q = q[q["sku_id"].str.lower().str.contains(s, regex=False) |
          q["product_name"].astype(str).str.lower().str.contains(s, regex=False)]

audits = get_audit_store().latest_per_alert()
if len(audits):
    audits = audits[audits["alert_date"] == day.strftime("%Y-%m-%d")][["store_id", "sku_id", "outcome"]]
    q = q.merge(audits, on=["store_id", "sku_id"], how="left")
else:
    q = q.assign(outcome=None)
q["status"] = q["outcome"].fillna("Not inspected")

c1, c2, c3, c4 = st.columns(4)
c1.metric("Alerts shown", f"{len(q):,}")
c2.metric("Revenue at risk (est.)", money(q["recoverable_next_h"].sum(), cur))
c3.metric("High risk (>= 70)", int((q["risk_score"] >= 70).sum()))
c4.metric("Inspected", int((q["status"] != "Not inspected").sum()))

view = q.sort_values(["store_id", "rank"])[[
    "store_id", "rank", "sku_id", "product_name", "category", "risk_score", "zero_streak", "on_hand",
    "expected_units_in_streak", "value_missed_to_date", "recoverable_next_h", "velocity_band",
    "possible_cause_code", "status", "reasons", "caveats"]].rename(columns={
        "store_id": "Store", "rank": "Rank", "sku_id": "SKU", "product_name": "Product", "category": "Category",
        "risk_score": "Risk", "zero_streak": "Days no sale", "on_hand": "System stock",
        "expected_units_in_streak": "Units expected", "value_missed_to_date": f"Missed ({cur}, est.)",
        "recoverable_next_h": f"At risk 7d ({cur}, est.)", "velocity_band": "Speed",
        "possible_cause_code": "Possible cause", "status": "Status", "reasons": "Why flagged",
        "caveats": "Caveats"})

event = st.dataframe(
    view, hide_index=True, width="stretch", height=520, on_select="rerun", selection_mode="single-row",
    column_config={
        "Risk": st.column_config.ProgressColumn("Risk", min_value=0, max_value=100, format="%.0f"),
        "Units expected": st.column_config.NumberColumn(format="%.1f"),
        f"Missed ({cur}, est.)": st.column_config.NumberColumn(format="%.0f"),
        f"At risk 7d ({cur}, est.)": st.column_config.NumberColumn(format="%.0f"),
        "System stock": st.column_config.NumberColumn(format="%d"),
        "Why flagged": st.column_config.TextColumn(width="large"),
        "Caveats": st.column_config.TextColumn(width="medium"),
    })

sel = event.selection.rows if event and event.selection else []
b1, b2, _ = st.columns([1, 1, 3])
if sel:
    row = view.iloc[sel[0]]
    st.session_state["pg_store"] = row["Store"]
    st.session_state["pg_sku"] = row["SKU"]
    if b1.button(f"Investigate {row['SKU']}", type="primary"):
        st.switch_page("views/sku_investigation.py")
    if b2.button("Record inspection"):
        st.session_state["pg_inspect_store"] = row["Store"]
        st.switch_page("views/physical_inspection.py")
else:
    b1.caption("Select a row to investigate or record an inspection.")

export_cols = ["date", "store_id", "rank", "sku_id", "product_name", "category", "risk_score", "zero_streak",
               "on_hand", "expected_units_in_streak", "value_missed_to_date", "recoverable_next_h",
               "possible_cause", "reasons", "caveats"]
csv = q.sort_values(["store_id", "rank"])[export_cols].to_csv(index=False).encode("utf-8")
st.download_button("Download pick list (CSV)", csv, file_name=f"phantomguard_{day:%Y%m%d}.csv", mime="text/csv")
