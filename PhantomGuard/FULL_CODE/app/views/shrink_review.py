"""Shrink / Loss Review — system stock vs manager counts (audit-only).

Does not invent daily physical inventory. Theft is never auto-claimed.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components.access import (can_review_loss, filter_stores_frame, require_authentication, require_page,
                               require_store_access)
from components.data import get_audit_store, get_config, get_loss_review_store, load_alerts, load_meta, pipeline_ready
from components.ui import footnote, kpi_cards, money, no_data_message, section, setup_page, store_labels
from src.loss_review import DECISION_LABELS, DECISIONS, SelfApprovalError
from src.shrink_review import DISCLAIMER, STATUS_LABELS, build_shrink_review, shrink_summary

user = require_authentication()
require_page(user, "shrink_review")

if not pipeline_ready():
    setup_page("Shrink / Loss Review")
    no_data_message()
    st.stop()

meta, alerts = load_meta(), load_alerts()
alerts = filter_stores_frame(alerts, user)
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max())) if len(alerts) else None
setup_page(
    "Shrink / Loss Review",
    "System stock vs physical counts from inspections — not automatic theft ID.",
    meta,
    day,
)

audits = get_audit_store().all()
if len(audits) and "store_id" in audits.columns:
    audits = filter_stores_frame(audits, user)
review = build_shrink_review(audits if len(audits) else None, alerts)
summary = shrink_summary(review)
cur = get_config()["revenue"]["currency"]
names = store_labels(alerts)

st.caption(DISCLAIMER)

kpi_cards([
    ("Discrepancies", f"{summary['n_discrepancies']}", "system stock > counted"),
    ("Confirmed shortages", f"{summary['n_confirmed_shortages']}", "investigate · empty/damage + gap"),
    ("Under review", f"{summary['n_under_review']}", "follow-up or mid-check"),
    ("Resolved", f"{summary['n_resolved']}", "closed after action"),
])

if not summary["available"] or review.empty:
    st.info(
        "No counted inspections yet. Open **Physical Inspection**, save an outcome, and enter "
        "shelf or corrected stock — then shortages appear here."
    )
    b1, b2, _ = st.columns([1, 1, 2])
    if b1.button("Open Physical Inspection", type="primary"):
        st.switch_page("views/physical_inspection.py")
    if b2.button("Sales Opportunities"):
        st.switch_page("views/sales_opportunities.py")
    footnote(meta, "Keep Sales Opportunities for demand/merch underperformance; this page is count gaps only.")
    st.stop()

with st.container(key="shrink_filters"):
    f1, f2, f3 = st.columns([1.4, 1.2, 1.2])
    store_opts = ["All stores"] + sorted(review["store_id"].unique(), key=lambda s: names.get(s, s))
    store = f1.selectbox(
        "Store", store_opts, key="shrink_store",
        format_func=lambda s: "All stores" if s == "All stores" else names.get(s, s),
    )
    status_opts = ["All statuses"] + [STATUS_LABELS[k] for k in (
        "investigate", "under_review", "resolved", "ok",
    ) if (review["status"] == k).any()]
    status_f = f2.selectbox("Status", status_opts, key="shrink_status")
    only_gap = f3.checkbox("Only system > counted", value=True, key="shrink_gap_only")

q = review.copy()
if store != "All stores":
    q = q[q["store_id"] == store]
if status_f != "All statuses":
    inv = {v: k for k, v in STATUS_LABELS.items()}
    q = q[q["status"] == inv.get(status_f, status_f)]
if only_gap:
    q = q[pd.to_numeric(q["variance"], errors="coerce") > 0]
q = q.reset_index(drop=True)

st.write("")
with st.container(key="card_shrink_table"):
    section("Count gaps", "expected = system on_hand · physical = inspection count")
    if q.empty:
        st.info("No rows match these filters.")
    else:
        show = q.copy()
        show["store"] = show["store_id"].map(lambda s: names.get(s, s))
        show["variance_fmt"] = show["variance"].map(lambda v: f"{v:+.0f}" if pd.notna(v) else "—")
        cols = {
            "alert_date": "Date",
            "store": "Store",
            "sku_id": "SKU",
            "product_name": "Product",
            "system_on_hand": "Expected (system)",
            "physical_count": "Physical",
            "variance_fmt": "Variance",
            "status_label": "Status",
            "cause_hint": "Cause hint",
            "outcome": "Outcome",
        }
        use = [c for c in cols if c in show.columns]
        # Height scales with rows so a single gap doesn't leave a huge empty pane.
        table_h = int(min(520, max(120, 38 + 36 * len(show) + 8)))
        st.caption(f"{len(show)} counted inspection{'s' if len(show) != 1 else ''} with a variance.")
        st.dataframe(
            show[use].rename(columns=cols),
            hide_index=True,
            width="stretch",
            height=table_h,
            column_config={
                "Expected (system)": st.column_config.NumberColumn(format="%.0f"),
                "Physical": st.column_config.NumberColumn(format="%.0f"),
                "Cause hint": st.column_config.TextColumn(
                    help="Unconfirmed heuristic from the alert — not a theft verdict.",
                ),
                "Outcome": st.column_config.TextColumn(width="medium"),
            },
        )
        gap_sum = pd.to_numeric(q["gap_rupees"], errors="coerce").fillna(0).sum()
        if gap_sum > 0:
            st.caption(
                f"Sum of positive gaps (priced): {money(gap_sum, cur)} — illustrative only, "
                f"not in annual savings KPI."
            )

# LP Manager: append-only review decisions (never rewrite inspection history).
if can_review_loss(user) and not q.empty and "audit_id" in q.columns:
    st.write("")
    with st.container(key="card_loss_review"):
        section("Loss investigation review", "approve / reject with a reason · original inspection stays intact")
        options = {
            f"#{int(r.audit_id)} · {r.store_id} · {r.sku_id} · {r.status_label}": int(r.audit_id)
            for r in q.itertuples(index=False)
            if pd.notna(getattr(r, "audit_id", None))
        }
        if options:
            pick = st.selectbox("Inspection to review", list(options.keys()), key="loss_rev_pick")
            decision = st.selectbox(
                "Decision", list(DECISIONS),
                format_func=lambda d: DECISION_LABELS.get(d, d), key="loss_rev_dec",
            )
            reason = st.text_area("Reason / notes", max_chars=1000, key="loss_rev_reason",
                                  placeholder="Required auditable reason")
            if st.button("Record review decision", type="primary", key="loss_rev_save"):
                aid = options[pick]
                row = q[q["audit_id"] == aid].iloc[0]
                require_store_access(user, str(row["store_id"]))
                # Pull prior inspector identity from the audit log (append-only source).
                audits_full = get_audit_store().all()
                prior = audits_full[audits_full["id"] == aid] if len(audits_full) else audits_full
                prior_uid = None
                prior_name = None
                if len(prior):
                    prior_uid = prior.iloc[0].get("inspector_user_id")
                    prior_name = prior.iloc[0].get("inspector")
                    if pd.isna(prior_uid):
                        prior_uid = None
                try:
                    rid = get_loss_review_store().record(
                        audit_id=int(aid),
                        alert_date=str(row.get("alert_date", ""))[:10],
                        store_id=str(row["store_id"]),
                        sku_id=str(row["sku_id"]),
                        decision=decision,
                        reason=reason or "",
                        reviewer_user_id=user["id"],
                        reviewer_role=user["role"],
                        reviewer_name=user.get("display_name") or user.get("email") or "",
                        prior_inspector_user_id=str(prior_uid) if prior_uid else None,
                        prior_inspector_name=str(prior_name) if prior_name else None,
                    )
                    st.success(f"Review #{rid} recorded. Inspection history was not modified.")
                except SelfApprovalError as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(str(exc))

st.write("")
d1, d2, d3 = st.columns(3)
if d1.button("Record a check", type="primary", width="stretch"):
    st.switch_page("views/physical_inspection.py")
if d2.button("Daily Priority Queue", width="stretch"):
    st.switch_page("views/priority_queue.py")
if d3.button("Sales Opportunities", width="stretch"):
    st.switch_page("views/sales_opportunities.py")

footnote(
    meta,
    "Variance = system − counted. theft_claim is always false here; LP confirms separately. "
    + DISCLAIMER,
)
