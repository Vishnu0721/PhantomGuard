"""Sales Opportunities — adjacent ops value, not a second phantom detector.

Lists store×SKU where actual sales lag expected demand (panel fields only).
Diagnoses are hypotheses; manager decisions are soft approvals (Phase D).
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from components.data import (
    get_audit_store,
    get_opportunity_store,
    load_alerts,
    load_meta,
    load_post_check_metrics,
    load_sales_opportunities,
    pipeline_ready,
)
from components.ui import (footnote, kpi_strip, no_data_message, section, setup_page, store_labels,
                           verify_label_chip_html)
from src.opportunity_decisions import DECISIONS
from src.outcome_verify import POST_CHECK_DAYS, enrich_audit_outcomes, recurrence_set
from src.sales_opportunities import DIAGNOSES, enrich_opportunities, gap_score

if not pipeline_ready():
    setup_page("Sales Opportunities")
    no_data_message()
    st.stop()

meta, alerts = load_meta(), load_alerts()
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page(
    "Sales Opportunities",
    "Sales lagging expected demand — soft decisions only, not the phantom top-20.",
    meta,
    day,
)

names = store_labels(alerts)
store_opts = ["All stores"] + sorted(alerts["store_id"].unique(), key=lambda s: names.get(s, s))
dec_store = get_opportunity_store()

with st.container(key="so_filters"):
    c1, c2, c3, c4 = st.columns([1.3, 0.9, 0.9, 1.3])
    store = c1.selectbox(
        "Store",
        store_opts,
        format_func=lambda s: "All stores" if s == "All stores" else names.get(s, s),
        key="so_store",
    )
    lookback = c2.selectbox("Lookback (days)", [7, 14, 28], index=0, key="so_lookback")
    limit = c3.selectbox("Max rows", [40, 80, 120], index=1, key="so_limit")
    dec_filter = c4.multiselect(
        "Decision",
        options=["Undecided", *DECISIONS],
        default=[],
        placeholder="All decisions",
        key="so_dec_filter",
    )

raw = load_sales_opportunities(
    day,
    lookback_days=int(lookback),
    store_id=None if store == "All stores" else str(store),
    limit=int(limit),
)
if raw.empty:
    st.info(f"No underperformers for {day:%d %b %Y} · try another store or longer lookback.")
    footnote(meta, "Panel expected vs actual only — does not change ranking or models.")
    st.stop()

audits = get_audit_store().all()
opp = enrich_opportunities(raw, audits if len(audits) else None)
opp["gap"] = opp.apply(gap_score, axis=1)
opp = opp.sort_values("gap", ascending=False).reset_index(drop=True)
opp["store_label"] = opp["store_id"].map(lambda s: names.get(s, s))
opp["hypothesis_short"] = opp["diagnosis_code"].map(
    lambda c: DIAGNOSES.get(c, {}).get("short", c)
)

latest_map: dict[tuple[str, str], str] = {}
if len(audits):
    a = audits.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    if "id" in a.columns:
        a = a.sort_values("id")
    for r in a.itertuples(index=False):
        latest_map[(str(r.store_id), str(r.sku_id))] = str(getattr(r, "outcome", "") or "")
opp["latest_audit"] = [
    latest_map.get((str(r.store_id), str(r.sku_id)), "") for r in opp.itertuples(index=False)
]
opp["audit_logged"] = opp["latest_audit"].map(lambda x: "Yes" if x else "No")

dec_today = dec_store.latest_for_as_of(day)
dec_map: dict[tuple[str, str], dict] = {}
if len(dec_today):
    for r in dec_today.itertuples(index=False):
        dec_map[(str(r.store_id), str(r.sku_id))] = {
            "decision": str(r.decision),
            "manager": getattr(r, "manager", None),
        }
opp["decision"] = [
    dec_map.get((str(r.store_id), str(r.sku_id)), {}).get("decision", "Undecided")
    for r in opp.itertuples(index=False)
]
opp["decision_by"] = [
    dec_map.get((str(r.store_id), str(r.sku_id)), {}).get("manager") or ""
    for r in opp.itertuples(index=False)
]

by_code = opp["diagnosis_code"].value_counts()
dec_sum = dec_store.summary(day)
kpi_strip([
    ("Underperformers", f"{len(opp):,}", f"{lookback}d ending {day:%d %b}"),
    ("Shelf checks", f"{int(by_code.get('shelf_availability', 0)):,}", "stock > 0 · sales ≪ expected"),
    ("Accepted", f"{dec_sum['accepted']:,}",
     f"deferred {dec_sum['deferred']} · rejected {dec_sum['rejected']}"),
    ("Inspection logged", f"{int((opp['audit_logged'] == 'Yes').sum()):,}", "any prior shelf check"),
])

with st.expander("Diagnosis rules (not a model)", expanded=False):
    for code, d in DIAGNOSES.items():
        st.caption(f"**{d['short']}** → {d['action']}")

code_filter = st.multiselect(
    "Hypothesis",
    options=sorted(opp["diagnosis_code"].unique()),
    default=sorted(opp["diagnosis_code"].unique()),
    format_func=lambda c: DIAGNOSES.get(c, {}).get("short", c),
    key="so_diag_filter",
)
view = opp[opp["diagnosis_code"].isin(code_filter)].reset_index(drop=True) if code_filter else opp.iloc[0:0]
if dec_filter and len(view):
    view = view[view["decision"].isin(dec_filter)].reset_index(drop=True)

list_col, detail_col = st.columns([1.6, 1], gap="large")
with list_col, st.container(key="so_list"):
    section("Underperformers", "sorted by gap · pick a row")
    if view.empty:
        st.info("No rows match the filters.")
        event = None
    else:
        show = view.assign(
            Product=view["product_name"],
            Store=view["store_label"].astype(str).str.split(",").str[0],
            Sold=view["actual_units"].round(0).astype(int),
            Exp=view["expected_units"].round(0).astype(int),
            Stock=view["on_hand_asof"].round(0).astype(int),
            Gap=view["gap"].round(0).astype(int),
            Why=view["hypothesis_short"],
            Decision=view["decision"],
        )[["Product", "Store", "Sold", "Exp", "Stock", "Gap", "Why", "Decision"]]
        event = st.dataframe(
            show,
            hide_index=True,
            width="stretch",
            height=560,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "Product": st.column_config.TextColumn(width="medium"),
                "Store": st.column_config.TextColumn(width="small"),
                "Sold": st.column_config.NumberColumn(width="small"),
                "Exp": st.column_config.NumberColumn(width="small"),
                "Stock": st.column_config.NumberColumn(width="small"),
                "Gap": st.column_config.NumberColumn(width="small"),
                "Why": st.column_config.TextColumn(width="small"),
                "Decision": st.column_config.TextColumn(width="small"),
            },
        )

sel = event.selection.rows if event and event.selection else []
if sel and (view.empty or sel[0] >= len(view)):
    sel = []


def _meta_bit(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip()
    return "" if not s or s.lower() in ("nan", "none") else s


with detail_col, st.container(key="so_detail"):
    if view.empty or not sel:
        section("Opportunity detail")
        st.caption("Select a row from the table.")
        if len(view):
            top = view.iloc[0]
            st.caption(f"Largest gap: {top['product_name']} — {top['recommended_action']}")
    else:
        a = view.iloc[sel[0]]
        st.session_state["pg_store"], st.session_state["pg_sku"] = a["store_id"], a["sku_id"]
        store_short = str(a["store_label"]).split(",")[0]
        meta_bits = [x for x in (_meta_bit(a.get("brand")), _meta_bit(a["sku_id"]),
                                 _meta_bit(a.get("category"))) if x]
        st.markdown(
            f'<div class="pg-item-title">{html.escape(str(a["product_name"]))}</div>'
            f'<div class="pg-item-meta">{html.escape(" · ".join(meta_bits))}</div>'
            f'<div class="pg-item-meta">{html.escape(store_short)}</div>'
            f'<div class="pg-kv" style="grid-template-columns:1fr 1fr 1fr;margin-top:14px">'
            f'<div><span>Sold</span><b>{a["actual_units"]:.0f}</b></div>'
            f'<div><span>Expected</span><b>{a["expected_units"]:.0f}</b></div>'
            f'<div><span>Stock</span><b>{a["on_hand_asof"]:.0f}</b></div></div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="pg-action" style="margin-top:14px">'
            f'<div class="lab">{html.escape(str(a["hypothesis_short"]))}</div>'
            f'<p class="body">{html.escape(str(a["recommended_action"]))}</p></div>'
            f'<p class="pg-so-block hint">{html.escape(str(a["evidence"]))}</p>'
            f'<p class="pg-so-block hint">{html.escape(str(a["hypothesis_note"]))}</p>',
            unsafe_allow_html=True,
        )

        section("Manager decision")
        st.caption("Soft approval only — does not move stock or change price.")
        cur_dec = str(a.get("decision") or "Undecided")
        if cur_dec != "Undecided":
            who = str(a.get("decision_by") or "").strip()
            st.caption(f"Current: **{cur_dec}**" + (f" · {who}" if who else ""))
        default_idx = list(DECISIONS).index(cur_dec) if cur_dec in DECISIONS else 0
        decision = st.radio(
            "Decision",
            DECISIONS,
            index=default_idx,
            horizontal=True,
            key=f"so_dec_{a['store_id']}_{a['sku_id']}",
            label_visibility="collapsed",
        )
        mgr = st.text_input("Manager name", key="so_manager", max_chars=80, placeholder="Your name")
        note = st.text_input(
            "Note (optional)",
            key=f"so_note_{a['store_id']}_{a['sku_id']}",
            max_chars=160,
            placeholder="Why accept / defer / reject",
        )
        if st.button("Save decision", type="primary", width="stretch", key="so_save_dec"):
            rid = dec_store.record(
                as_of_date=day.strftime("%Y-%m-%d"),
                store_id=str(a["store_id"]),
                sku_id=str(a["sku_id"]),
                decision=decision,
                diagnosis_code=str(a.get("diagnosis_code") or ""),
                diagnosis_label=str(a.get("diagnosis") or ""),
                lookback_days=int(lookback),
                manager=mgr,
                notes=note,
            )
            st.success(f"Saved #{rid}: **{decision}**")
            st.rerun()

        if a["latest_audit"]:
            st.caption(f"Last inspection: {a['latest_audit']}")

        sku_audits = (
            audits[
                (audits["store_id"].astype(str) == str(a["store_id"]))
                & (audits["sku_id"].astype(str) == str(a["sku_id"]))
            ]
            if len(audits) else audits
        )
        if len(sku_audits):
            latest_a = sku_audits.sort_values("id").iloc[-1]
            one = pd.DataFrame([latest_a.to_dict()])
            post = load_post_check_metrics(one, window_days=POST_CHECK_DAYS)
            recur_keys = recurrence_set(audits, alerts, as_of=day)
            enriched = enrich_audit_outcomes(one, post, recurred_keys=recur_keys)
            ev = enriched.iloc[0]
            st.markdown(verify_label_chip_html(str(ev.get("label", ""))), unsafe_allow_html=True)
            st.caption(str(ev.get("evidence", "")))
        elif cur_dec == "Accepted":
            st.caption(f"Record a shelf check to unlock the {POST_CHECK_DAYS}d post-check signal.")

        b1, b2 = st.columns(2, gap="small")
        if b1.button("Investigate SKU", width="stretch", key="so_go_sku"):
            st.switch_page("views/sku_investigation.py")
        if b2.button("Shelf check", type="primary", width="stretch", key="so_go_inspect"):
            st.session_state["pg_store"] = a["store_id"]
            st.session_state["pg_sku"] = a["sku_id"]
            st.session_state["pg_inspect_store"] = a["store_id"]
            st.switch_page("views/physical_inspection.py")

footnote(meta, "Soft decisions only. Does not retrain models or change the hybrid ranking.")
