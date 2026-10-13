from __future__ import annotations

import hmac

import pandas as pd
import streamlit as st

from components.data import get_audit_store, get_paths, load_alerts, load_meta, pipeline_ready
from components.ui import no_data_message, pct, setup_page, synthetic_banner
from src.audit_service import OUTCOMES
from src.config import env

setup_page("Physical Inspection")
if not pipeline_ready():
    no_data_message()
    st.stop()

pin = env("PHANTOMGUARD_INSPECTOR_PIN")
if pin and not st.session_state.get("pg_pin_ok"):
    entered = st.text_input("Inspector PIN", type="password")
    if entered and hmac.compare_digest(entered, pin):
        st.session_state["pg_pin_ok"] = True
        st.rerun()
    st.caption("A simple demo gate configured via PHANTOMGUARD_INSPECTOR_PIN - not production authentication.")
    st.stop()

meta, alerts = load_meta(), load_alerts()
store_db = get_audit_store()
synthetic_banner(meta)
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
today = alerts[alerts["date"] == day]
if today.empty:
    st.info("No alerts for this date.")
    st.stop()

stores = sorted(today["store_id"].unique())
default_store = st.session_state.get("pg_inspect_store", st.session_state.get("pg_store"))
c1, c2 = st.columns([1, 3])
store = c1.selectbox("Store", stores, index=stores.index(default_store) if default_store in stores else 0)
inspector = c2.text_input("Inspector name", key="pg_inspector", max_chars=80)
queue = today[today["store_id"] == store].sort_values("rank")

done = store_db.latest_per_alert()
done = done[(done["alert_date"] == day.strftime("%Y-%m-%d")) & (done["store_id"] == store)] if len(done) else done
done_skus = set(done["sku_id"]) if len(done) else set()
st.progress(len(done_skus & set(queue["sku_id"])) / max(len(queue), 1),
            text=f"{len(done_skus & set(queue['sku_id']))} of {len(queue)} checks recorded for {store} on {day:%d %b %Y}")

labels = [f"#{int(r['rank'])}  {r['sku_id']} - {r['product_name']}  (risk {r['risk_score']:.0f})"
          + ("  [done]" if r["sku_id"] in done_skus else "") for _, r in queue.iterrows()]
default_sku = st.session_state.get("pg_sku")
skus = queue["sku_id"].tolist()
sel = st.selectbox("Alert to inspect", range(len(labels)), format_func=lambda i: labels[i],
                   index=skus.index(default_sku) if default_sku in skus else 0)
a = queue.iloc[sel]

left, right = st.columns([1, 1.2])
with left:
    st.markdown(f"**{a['product_name']}** (`{a['sku_id']}`), {a['category']}")
    st.markdown(f"System shows **{int(a['on_hand'])} units**; no sales for **{int(a['zero_streak'])} days**.")
    st.markdown("**Check:** shelf location, backroom, display / promo locations, damaged or expired stock.")
    for r in str(a["reasons"]).split(" | ")[:4]:
        st.markdown(f'<div class="pg-reason">{r}</div>', unsafe_allow_html=True)
    st.caption(f"Possible cause (unconfirmed): {a['possible_cause']}")
with right:
    with st.form("inspection", clear_on_submit=True):
        outcome = st.radio("Outcome", OUTCOMES, index=None)
        cc1, cc2 = st.columns(2)
        units_found = cc1.number_input("Sellable units found on shelf", min_value=0, step=1, value=None)
        corrected = cc2.number_input("Corrected stock count (optional)", min_value=0, step=1, value=None)
        notes = st.text_area("Notes", max_chars=1000)
        submitted = st.form_submit_button("Save inspection", type="primary")
    if submitted:
        if outcome is None:
            st.error("Choose an outcome.")
        else:
            rid = store_db.record(alert_date=day.strftime("%Y-%m-%d"), store_id=store, sku_id=a["sku_id"],
                                  outcome=outcome, alert_rank=int(a["rank"]), risk_score=float(a["risk_score"]),
                                  detector=str(a["detector"]), model_version=str(a.get("model_version", "")),
                                  units_found=None if units_found is None else int(units_found),
                                  corrected_on_hand=None if corrected is None else int(corrected),
                                  inspector=inspector, notes=notes, is_synthetic=bool(meta.get("synthetic")))
            st.success(f"Saved inspection #{rid}.")
            st.rerun()

st.divider()
summary = store_db.summary()
s1, s2, s3, s4 = st.columns(4)
s1.metric("Inspections recorded", summary["audits"])
s2.metric("Inspected (excl. could not inspect)", summary["inspected"])
s3.metric("Confirmed phantoms", summary["confirmed"])
s4.metric("Audit precision", pct(summary["audit_precision"]) if summary["audit_precision"] is not None else "n/a")
st.caption("Audit precision = confirmed (empty shelf or only damaged/expired stock) / inspected.")

log = store_db.all()
if len(log):
    st.dataframe(log.drop(columns=["is_synthetic"]), hide_index=True, width="stretch", height=260)
    if st.button("Export audit labels for a reviewed retraining run"):
        path = store_db.export_training_labels(get_paths().outputs / "audit_labels_for_review.csv")
        st.success(f"Written to {path}. Models are never retrained automatically; review this file and "
                   f"set dataset.labels.training_labels_path to use it in a controlled run.")
