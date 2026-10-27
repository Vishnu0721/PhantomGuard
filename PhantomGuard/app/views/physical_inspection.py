from __future__ import annotations

import hmac
import html

import pandas as pd
import streamlit as st

from components.data import get_audit_store, get_config, get_paths, load_alerts, load_meta, pipeline_ready
from components.ui import (cause_label, footnote, kpi, money, no_data_message, pct, reasons_html, risk_badge,
                           section, setup_page, store_labels)
from src.audit_service import OUTCOMES, confirmed_gap_rupees
from src.config import env

meta = load_meta() if pipeline_ready() else {}
alerts = load_alerts() if pipeline_ready() else pd.DataFrame()
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max())) if len(alerts) else None
setup_page("Physical Inspection", "Record what was found on the shelf. Outcomes feed audit precision.", meta, day)
if not pipeline_ready():
    no_data_message()
    st.stop()

pin = env("PHANTOMGUARD_INSPECTOR_PIN")
if pin and not st.session_state.get("pg_pin_ok"):
    entered = st.text_input("Inspector PIN", type="password")
    if entered and hmac.compare_digest(entered, pin):
        st.session_state["pg_pin_ok"] = True
        st.rerun()
    st.caption("Simple demo gate set via PHANTOMGUARD_INSPECTOR_PIN - not production authentication.")
    st.stop()

store_db = get_audit_store()
today = alerts[alerts["date"] == day]
if today.empty:
    st.info("No alerts for this date.")
    st.stop()
names = store_labels(alerts)

with st.container(key="filters"):
    stores = sorted(today["store_id"].unique(), key=lambda s: names.get(s, s))
    default_store = st.session_state.get("pg_inspect_store", st.session_state.get("pg_store"))
    c1, c2, c3 = st.columns([1.3, 2.4, 1.3])
    store = c1.selectbox("Store", stores, index=stores.index(default_store) if default_store in stores else 0,
                         format_func=lambda s: names.get(s, s))
    queue = today[today["store_id"] == store].sort_values("rank")
    done = store_db.latest_per_alert()
    done = done[(done["alert_date"] == day.strftime("%Y-%m-%d")) & (done["store_id"] == store)] if len(done) else done
    done_skus = set(done["sku_id"]) if len(done) else set()
    skus = queue["sku_id"].tolist()
    label_of = {r["sku_id"]: f"#{int(r['rank'])}  {r['product_name']}" + ("  ✓" if r["sku_id"] in done_skus else "")
                for _, r in queue.iterrows()}
    default_sku = st.session_state.get("pg_sku")
    sku = c2.selectbox("Item to check", skus, index=skus.index(default_sku) if default_sku in skus else 0,
                       format_func=lambda k: label_of[k])
    inspector = c3.text_input("Inspector", key="pg_inspector", max_chars=80, placeholder="Your name")
n_done = len(done_skus & set(skus))
st.progress(n_done / max(len(queue), 1), text=f"{n_done} of {len(queue)} checks recorded at "
                                               f"{names.get(store, store)}")
a = queue[queue["sku_id"] == sku].iloc[0]

left, right = st.columns([1, 1.1], gap="medium")
with left, st.container(key="card_alert"):
    meta_line = " · ".join(x for x in (a.get("brand", ""), a.get("pack_size", ""), a["sku_id"], a["category"]) if x)
    st.markdown(f'{risk_badge(a["risk_score"])}'
                f'<div class="pg-item-title" style="margin-top:8px">{html.escape(a["product_name"])}</div>'
                f'<div class="pg-item-meta">{html.escape(meta_line)}</div>'
                f'<div class="pg-kv" style="grid-template-columns:1fr 1fr"><div><span>System stock</span>'
                f'<b>{int(a["on_hand"])}</b></div>'
                f'<div><span>Days no sale</span><b>{int(a["zero_streak"])}</b></div></div>'
                f'<div class="pg-item-meta">Possible cause: <b>{html.escape(cause_label(a))}</b> (unconfirmed)</div>',
                unsafe_allow_html=True)
    section("Where to look")
    st.markdown('<div class="pg-item-meta" style="margin-bottom:10px">Shelf location · backroom · promo / end-cap '
                'displays · damaged or expired stock</div>', unsafe_allow_html=True)
    section("Why it was flagged")
    st.markdown(reasons_html(a["reasons"]), unsafe_allow_html=True)
with right, st.container(key="card_form"):
    section("Inspection result")
    with st.form("inspection", clear_on_submit=True, border=False):
        outcome = st.radio("Outcome", OUTCOMES, index=None, label_visibility="collapsed")
        cc1, cc2 = st.columns(2)
        units_found = cc1.number_input("Sellable units on shelf", min_value=0, step=1, value=None)
        corrected = cc2.number_input("Corrected stock count", min_value=0, step=1, value=None,
                                     help="Optional physical count of all units in the store")
        notes = st.text_area("Notes", max_chars=1000, height=80)
        submitted = st.form_submit_button("Save inspection", type="primary", width="stretch")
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

st.write("")
summary = store_db.summary()
s = st.columns(4)
kpi(s[0], "Inspections recorded", f"{summary['audits']}")
kpi(s[1], "Inspected", f"{summary['inspected']}", "excludes 'could not inspect'")
kpi(s[2], "Confirmed phantoms", f"{summary['confirmed']}", "empty shelf or only damaged stock")
kpi(s[3], "Audit precision", pct(summary["audit_precision"]) if summary["audit_precision"] is not None else "—",
    "confirmed / inspected", accent=True)
gaps = []
used_corrected = False
latest = store_db.latest_per_alert()
if len(latest) and "unit_price" in today.columns:
    counted = latest[latest["alert_date"] == day.strftime("%Y-%m-%d")]
    counted = counted.merge(today[["store_id", "sku_id", "on_hand", "unit_price"]], on=["store_id", "sku_id"],
                            how="inner")
    for row in counted.itertuples(index=False):
        gap = confirmed_gap_rupees(row.on_hand, row.unit_price, row.units_found, row.corrected_on_hand)
        if gap is None:
            continue
        gaps.append(gap)
        used_corrected = used_corrected or pd.notna(row.corrected_on_hand)
cur = get_config()["revenue"]["currency"]
if gaps:
    basis = "the corrected stock count when it was entered, otherwise the shelf count" if used_corrected \
        else "the shelf count"
    st.caption(f"Confirmed gap from counts saved for this date: {money(sum(gaps), cur)} across {len(gaps)} items, "
               f"using {basis}. Each gap is (system stock − counted units) × price for that item. "
               f"It is not added to the annual savings estimate.")
else:
    st.caption("No shelf count has been saved for this date, so there is no confirmed gap. "
               "A count is (system stock − counted units) × price for that item only, and it is not added "
               "to the annual savings estimate.")

log = store_db.all()
if len(log):
    st.write("")
    with st.container(key="card_log"):
        section("Inspection log")
        log = log.drop(columns=["is_synthetic"], errors="ignore")
        if "store_id" in log.columns:
            log.insert(log.columns.get_loc("store_id") + 1, "store", log["store_id"].map(names))
        st.dataframe(log, hide_index=True, width="stretch", height=240)
        if st.button("Export audit labels for a reviewed retraining run", icon=":material/upload_file:"):
            path = store_db.export_training_labels(get_paths().outputs / "audit_labels_for_review.csv")
            st.success(f"Written to {path}. Models are never retrained automatically; review this file and set "
                       f"dataset.labels.training_labels_path to use it in a controlled run.")

footnote(meta)
