"""Daily Priority Queue — full-width list; click opens in-page Overview (no side panel).

Q0–Q6: table-only mode vs detail mode on this page only. Other dashboard pages untouched.
Honest metrics only (no invented sales spike / multi-day physical series).
"""

from __future__ import annotations

import html

import pandas as pd
import streamlit as st
from components.access import (
    filter_stores_frame,
    get_authorized_store_ids,
    render_no_store_access_gate,
    require_authentication,
    require_page,
)
from components.data import (
    get_audit_store,
    get_case_store,
    get_config,
    get_cspi_store,
    load_alerts,
    load_meta,
    load_series,
    load_supply,
    pipeline_ready,
    product_master,
)
from components.picklist import picklist_html
from components.ui import (
    cause_label,
    checklist_box,
    compare_meter,
    evidence_block,
    footnote,
    kpi_cards,
    money,
    next_step_card,
    no_data_message,
    overview_header,
    recent_check_chip_html,
    risk_badge,
    section,
    setup_page,
    split_reasons,
    status_chip_html,
    store_labels,
    why_card,
)

from src.adaptive_inspection import adaptive_enabled, attach_recommendations
from src.alert_clarity import evidence_label, next_action, short_reason
from src.alert_status import RECENT_CHECK_DAYS, attach_queue_status, recent_check
from src.case_service import STATUS_IN_PROGRESS
from src.count_budget import (
    build_store_day_plan,
    count_budget_cfg,
    count_budget_enabled,
    plan_to_dataframe,
    planned_vs_done,
)
from src.cspi import build_cspi_candidates, cspi_enabled
from src.cspi_store import STATUS_CLOSED, STATUS_OPEN
from src.ops_loop import alert_key
from src.outcome_verify import RECURRENCE_DAYS, recurrence_set
from src.quarantine import LANE_ACTIONABLE, LANE_QUARANTINE, actionable_alerts
from src.shrink_review import latest_count_snapshot

# Session keys must NOT match any widget key (Streamlit forbids assigning widget keys).
_PQ_OV_STORE = "pq_ov_store_id"
_PQ_OV_SKU = "pq_ov_sku_id"


def _clear_detail() -> None:
    st.session_state.pop(_PQ_OV_STORE, None)
    st.session_state.pop(_PQ_OV_SKU, None)
    # Legacy keys from earlier build (avoid sticky collisions).
    st.session_state.pop("pq_detail_store", None)
    st.session_state.pop("pq_detail_sku", None)
    # Bump dataframe widget key so a sticky row selection cannot instantly re-open detail.
    st.session_state["pq_table_epoch"] = int(st.session_state.get("pq_table_epoch", 0)) + 1


def _open_detail(store_id: str, sku_id: str) -> None:
    st.session_state[_PQ_OV_STORE] = str(store_id)
    st.session_state[_PQ_OV_SKU] = str(sku_id)
    st.session_state["pg_store"] = str(store_id)
    st.session_state["pg_sku"] = str(sku_id)


def _detail_active() -> bool:
    return bool(st.session_state.get(_PQ_OV_STORE) and st.session_state.get(_PQ_OV_SKU))


def _resolve_detail_row(frame: pd.DataFrame) -> pd.Series | None:
    """Find the open detail row in today's alerts. Clear state if missing (stable)."""
    sid = st.session_state.get(_PQ_OV_STORE)
    sku = st.session_state.get(_PQ_OV_SKU)
    if not sid or not sku or frame is None or frame.empty:
        _clear_detail()
        return None
    m = frame[(frame["store_id"].astype(str) == str(sid)) & (frame["sku_id"].astype(str) == str(sku))]
    if m.empty:
        _clear_detail()
        return None
    return m.iloc[0]


def _render_mini_history(store_id: str, sku_id: str, *, day: pd.Timestamp, days: int = 14) -> None:
    """Compact recent panel window — real series only, no invented points."""
    try:
        series = load_series(str(store_id), str(sku_id))
    except Exception:
        series = pd.DataFrame()
    if series is None or series.empty:
        st.info("No panel series for this store × SKU.")
        return
    end = pd.Timestamp(day)
    start = end - pd.Timedelta(days=max(days - 1, 0))
    win = series[(series["date"] >= start) & (series["date"] <= end)].copy()
    if win.empty:
        st.info(f"No panel rows in the last {days}d ending {end:%d %b %Y}.")
        return
    keep = [c for c in ("date", "units_sold", "expected_units", "on_hand") if c in win.columns]
    show = win[keep].sort_values("date", ascending=False)
    st.caption(f"Last {len(show)} panel days · ending {end:%d %b %Y} (not a forecast).")
    st.dataframe(
        show.rename(
            columns={
                "date": "Date",
                "units_sold": "Sold",
                "expected_units": "Expected",
                "on_hand": "Stock",
            }
        ),
        hide_index=True,
        width="stretch",
        height=int(min(360, 42 + 28 * len(show))),
        column_config={
            "Date": st.column_config.DateColumn(format="YYYY-MM-DD"),
            "Sold": st.column_config.NumberColumn(format="%.0f"),
            "Expected": st.column_config.NumberColumn(format="%.1f"),
            "Stock": st.column_config.NumberColumn(format="%.0f"),
        },
    )


def _render_detail(
    a: pd.Series,
    *,
    cur: str,
    names: dict,
    all_audits: pd.DataFrame,
    day: pd.Timestamp,
    user: dict,
) -> None:
    """Interactive Overview — mockup-style header + 2-col body (honest fields only)."""
    top_l, top_r = st.columns([3.2, 1])
    with top_r:
        if st.button("← Back to queue", key="pq_ov_back", width="stretch"):
            _clear_detail()
            st.rerun()

    cases = get_case_store()
    crow = cases.get(pd.Timestamp(day).strftime("%Y-%m-%d"), a["store_id"], a["sku_id"])
    case_meta = ""
    if crow:
        case_meta = f" · Case #{crow['id']} · {crow['status']} · {crow.get('assignee_name') or 'unassigned'}"

    snap = latest_count_snapshot(
        all_audits,
        store_id=str(a["store_id"]),
        sku_id=str(a["sku_id"]),
        system_on_hand=a.get("on_hand"),
    )
    store_label = str(names.get(a["store_id"], a["store_id"])).split(",")[0]
    cat = a.get("category")
    chips = [f'<span class="pg-chip brand">{html.escape(str(a["sku_id"]))}</span>']
    if cat is not None and str(cat) not in ("", "nan"):
        chips.append(f'<span class="pg-chip">{html.escape(str(cat))}</span>')
    chips.append(f'<span class="pg-chip">{html.escape(store_label)}</span>')

    with st.container(key="pq_ov_header"):
        overview_header(
            title=str(a["product_name"]),
            chips_html=f'<div class="pg-chips">{"".join(chips)}</div>',
            meta_html=(f'<div class="pg-item-meta">Queue #{int(a["rank"])}{html.escape(case_meta)}</div>'),
            right_html=(
                f'<div class="pg-chips">{risk_badge(a["risk_score"])}{status_chip_html(str(a["status"]))}</div>'
            ),
        )

    # Single action row: primary + case + history
    n_actions = 4 if crow else 2
    cols = st.columns([1.15] + [1.0] * (n_actions - 1))
    if cols[0].button("Record check", type="primary", width="stretch", key="pq_ov_btn_record"):
        st.session_state["pg_inspect_store"] = str(a["store_id"])
        st.switch_page("views/physical_inspection.py")
    ci = 1
    if crow:
        if cols[ci].button("Assign to me", width="stretch", key="pq_case_assign"):
            cases.assign(
                int(crow["id"]),
                assignee_user_id=user["id"],
                assignee_name=user.get("display_name") or user.get("email") or "user",
                actor_user_id=user["id"],
                actor_role=user["role"],
            )
            st.rerun()
        ci += 1
        if cols[ci].button("Mark in progress", width="stretch", key="pq_case_prog"):
            cases.transition(
                int(crow["id"]),
                STATUS_IN_PROGRESS,
                actor_user_id=user["id"],
                actor_role=user["role"],
                mark_first_check=False,
            )
            st.rerun()
        ci += 1
    if cols[ci].button("View full history", width="stretch", key="pq_ov_btn_history"):
        st.switch_page("views/sku_investigation.py")

    tab_ov, tab_hist, tab_shrink = st.tabs(["Overview", "Daily history", "Shrink / count"])

    with tab_ov:
        stock = a.get("on_hand")
        if snap["available"]:
            var = snap.get("variance")
            phys = (
                f"{snap['physical_count']:.0f}",
                f"last check {snap.get('alert_date') or '—'} · {snap.get('status_label') or ''}",
            )
            var_card = (
                f"{var:+.0f}" if var is not None else "—",
                "system − counted · + = shortage gap",
                var is not None and var > 0,
            )
        else:
            phys = ("Not counted", "Record a check")
            var_card = ("—", "Needs a count", False)
        try:
            streak = int(float(a["zero_streak"])) if pd.notna(a.get("zero_streak")) else 0
        except (TypeError, ValueError):
            streak = 0
        exp = a.get("expected_units_in_streak")
        exp_note = f"About {float(exp):,.0f} units expected" if pd.notna(exp) else "silence length"
        kpi_cards(
            [
                ("System stock", f"{int(stock)}" if pd.notna(stock) else "n/a", "Units on hand"),
                ("Physical count", phys[0], phys[1]),
                ("Variance", var_card[0], var_card[1], var_card[2]),
                ("No sale", f"{streak} days", exp_note, True),
            ]
        )

        left, right = st.columns([1.35, 1.0], gap="medium")
        with left:
            # Compact "why" — top reasons only; expander shows *remaining* codes (no duplicate).
            all_reasons = split_reasons(a.get("reasons"))
            all_caveats = split_reasons(a.get("caveats"))
            top_reasons = all_reasons[:3]
            extra_reasons = all_reasons[3:]
            if top_reasons:
                primary_html = "".join(
                    f'<div class="pg-why"><span class="pg-tag">{html.escape(t)}</span>'
                    f"<span>{html.escape(b)}</span></div>"
                    for t, b in top_reasons
                )
                why_card("Why this was flagged", primary_html)
            else:
                why_card(
                    "Why this was flagged",
                    '<div class="pg-why"><span>No reason codes on this alert.</span></div>',
                )
            n_more = len(extra_reasons) + len(all_caveats)
            if n_more or bool(a.get("recurred")) or str(a.get("recent_check") or ""):
                with st.expander(f"More evidence ({n_more})" if n_more else "More evidence", expanded=False):
                    ev_filt = st.radio(
                        "Evidence filter",
                        ["All", "Supporting", "Caveats"],
                        horizontal=True,
                        key="pq_ov_ev_filt",
                        label_visibility="collapsed",
                    )

                    def _rows(pairs, *, warn: bool = False) -> str:
                        tag = "pg-tag warn" if warn else "pg-tag"
                        return "".join(
                            f'<div class="pg-why"><span class="{tag}">{html.escape(t)}</span>'
                            f"<span>{html.escape(b)}</span></div>"
                            for t, b in pairs
                        )

                    if ev_filt == "Supporting":
                        ev_html = _rows(extra_reasons)
                    elif ev_filt == "Caveats":
                        ev_html = _rows(all_caveats, warn=True)
                    else:
                        ev_html = _rows(extra_reasons) + _rows(all_caveats, warn=True)
                    if ev_html:
                        evidence_block(ev_html)
                    else:
                        st.caption("No additional codes in this filter.")
                    if bool(a.get("recurred")):
                        st.caption(f"Also recurred within {RECURRENCE_DAYS}d after a prior check.")
                    rc = str(a.get("recent_check") or "")
                    if rc:
                        st.markdown(recent_check_chip_html(rc), unsafe_allow_html=True)
            if snap["available"] and snap.get("physical_count") is not None and pd.notna(stock):
                compare_meter(
                    title="Counted vs system stock",
                    left_label="Physical",
                    left_value=snap["physical_count"],
                    right_label="System",
                    right_value=stock,
                    caption="Bar = physical ÷ system. Not a theft verdict.",
                )
            elif pd.notna(exp) and float(exp) > 0:
                compare_meter(
                    title="Sales in silence window",
                    left_label="Sold in streak",
                    left_value=0,
                    right_label="Expected in streak",
                    right_value=float(exp),
                    caption=f"No recorded sales for {streak}d while ~{float(exp):,.0f} expected.",
                )

        with right:
            cause = a.get("cause") or a.get("possible_cause_label") or ""
            adapt = a.get("recommendation_label") or "High priority"
            meta_bits = [str(adapt)]
            if cause:
                meta_bits.append(f"Likely cause: {cause} (unconfirmed)")
            next_step_card(
                title=str(a.get("next_action") or "Check shelf and backroom"),
                meta=". ".join(meta_bits),
                risk_line=(f"At risk (estimate): {money(a.get('recoverable_next_h'), cur)} · not confirmed savings"),
            )
            if a.get("recommendation_reason"):
                st.caption(
                    f"Adaptive (advisory): {a.get('recommendation_reason')} (does not remove this row from Top-20)."
                )
            checklist_box(
                "Manager checklist",
                [
                    ("Confirm shelf and nearby displays", "Physical presence check"),
                    ("Record inspection outcome", "Opens Physical Inspection when ready"),
                    ("Note follow-up if still unclear", "Keeps the row actionable"),
                ],
                key_prefix=f"pq_chk_{a['store_id']}_{a['sku_id']}",
            )

    with tab_hist:
        section("Recent panel days", "sold / expected / stock from scored panel")
        hist_days = st.radio(
            "Window", [7, 14, 28], index=1, horizontal=True, key="pq_ov_hist_days", format_func=lambda d: f"{d}d"
        )
        _render_mini_history(str(a["store_id"]), str(a["sku_id"]), day=day, days=int(hist_days))
        if st.button("Open full sales chart", type="primary", key="pq_ov_tab_hist_go", width="stretch"):
            st.switch_page("views/sku_investigation.py")

    with tab_shrink:
        section("Count gap", "only when a physical count was recorded")
        if snap["available"] and snap.get("variance") is not None:
            kpi_cards(
                [
                    ("System", f"{snap.get('system_on_hand')}", "POS / system on-hand"),
                    ("Physical", f"{snap.get('physical_count'):.0f}", f"count date {snap.get('alert_date') or '—'}"),
                    ("Variance", f"{snap['variance']:+.0f}", snap.get("status_label") or "—", snap["variance"] > 0),
                    ("Source", str(snap.get("count_source") or "count"), "from inspection only"),
                ]
            )
            st.caption("Positive variance = system shows more than counted — not automatic theft ID.")
        else:
            st.info("No physical count yet for this store × SKU. Record a check to create a gap row.")
        if st.button("Record check", type="primary", key="pq_ov_tab_shrink_rec", width="stretch"):
            st.session_state["pg_inspect_store"] = str(a["store_id"])
            st.switch_page("views/physical_inspection.py")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
user = require_authentication()
require_page(user, "priority_queue")

if not pipeline_ready():
    setup_page("Daily Priority Queue")
    no_data_message()
    st.stop()

render_no_store_access_gate(user, page_title="Daily Priority Queue")

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
alerts = filter_stores_frame(alerts, user)
cur = cfg["revenue"]["currency"]
if alerts.empty:
    setup_page("Daily Priority Queue")
    st.info("No alerts in your assigned stores for the available data window.")
    st.stop()
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))

today = alerts[alerts["date"] == day].copy()
if today.empty:
    setup_page("Daily Priority Queue", f"Today’s top {meta['top_k']} shelf checks.", meta, day)
    st.info("No alerts for this date. Pick another business date in the sidebar.")
    st.stop()

# WP0.3 — upsert cases for today's scoped **actionable** queue (WP1.1: quarantine excluded)
_scope = get_authorized_store_ids(user)
_cases = get_case_store()
_floor = actionable_alerts(today)
_cases.sync_from_alerts(_floor, day=day, store_ids=None if _scope is None else list(_scope))
_sla = _cases.sla_summary(day, store_ids=None if _scope is None else list(_scope))
if _sla.get("n_overdue", 0):
    st.warning(f"{_sla['n_overdue']} case(s) overdue vs {_sla.get('sla_hours', 24):.0f}h SLA.")

names = store_labels(alerts)
today["store_label"] = today["store_id"].map(names)
today["cause"] = today.apply(cause_label, axis=1)
today["short_reason"] = today.apply(short_reason, axis=1)
today["next_action"] = today.apply(next_action, axis=1)
today["evidence"] = today.apply(evidence_label, axis=1)

all_audits = get_audit_store().all()
# WP3.1 — holdout arms on today's list (analytics only; never withholds urgent/confirmed).
from src.holdout import tag_holdout_arms

_ops = cfg.get("ops") or {}
from src.audit_service import CONFIRMED as _CONFIRMED_OUTCOMES

_confirmed: set[tuple[str, str]] = set()
if len(all_audits) and "outcome" in all_audits.columns:
    _conf = all_audits[all_audits["outcome"].isin(_CONFIRMED_OUTCOMES)]
    if len(_conf):
        _confirmed = set(zip(_conf["store_id"].astype(str), _conf["sku_id"].astype(str), strict=False))
today = tag_holdout_arms(
    today,
    holdout_share=float(_ops.get("holdout_share", 0.10)),
    urgent_rank_max=int(_ops.get("holdout_urgent_rank_max", 5)),
    confirmed_keys=_confirmed,
)
# Confidence lanes still assigned for filters/columns — no P4 caption on the floor list.
from src.confidence_lanes import assign_confidence_lanes

_lane_n = int((_ops.get("confidence_lanes") or {}).get("count_now_ranks", 5))
today = assign_confidence_lanes(today, count_now_ranks=_lane_n)
today = attach_queue_status(today, all_audits, day)
# Phase 2 — advisory inspect/defer/suppress (never drops rows / never changes ranking export)
if adaptive_enabled(cfg):
    ad = (cfg.get("innovations") or {}).get("adaptive_inspection") or {}
    cspi_open: set[str] = set()
    cspi_close_by_sku: dict[str, str] = {}
    if cspi_enabled(cfg):
        try:
            supply_day = load_supply()
            cspi_cfg = (cfg.get("innovations") or {}).get("cspi") or {}
            cand = build_cspi_candidates(
                supply_day,
                day=day,
                min_stores=int(cspi_cfg.get("min_stores", 3)),
                max_peer_ratio=float(cspi_cfg.get("max_peer_ratio", 0.4)),
            )
            cspi_db = get_cspi_store()
            day_s = day.strftime("%Y-%m-%d")
            st_map = cspi_db.statuses_for_date(day_s)
            for r in cand.to_dict("records") if len(cand) else []:
                cid = str(r["cspi_id"])
                if st_map.get(cid, STATUS_OPEN) != STATUS_CLOSED:
                    cspi_open.add(str(r["sku_id"]))
            # Phase 3 — closed CSPI reasons for SKUs (even if not in today's supply table)
            for sku, pol in cspi_db.sku_policy_for_date(day_s).items():
                if pol.get("status") == STATUS_CLOSED and pol.get("close_reason"):
                    cspi_close_by_sku[sku] = str(pol["close_reason"])
        except Exception:
            cspi_open = set()
            cspi_close_by_sku = {}
    today = attach_recommendations(
        today,
        audits=all_audits,
        as_of=day,
        cspi_open_skus=cspi_open,
        cspi_close_by_sku=cspi_close_by_sku,
        count_now_ranks=int(ad.get("count_now_ranks", _lane_n)),
        suppress_min_checks=int(ad.get("suppress_min_checks", 3)),
        suppress_window_days=int(ad.get("suppress_window_days", 14)),
        high_value_rupees=float(ad.get("high_value_rupees", 2000)),
    )
today["alert_key"] = [alert_key(day, r.store_id, r.sku_id) for r in today.itertuples(index=False)]
today["recent_check"] = [
    (recent_check(all_audits, r.store_id, r.sku_id, day) or {}).get("label", "") for r in today.itertuples(index=False)
]
recur_keys = recurrence_set(all_audits, alerts, within_days=RECURRENCE_DAYS, as_of=day)
today["recurred"] = [(str(r.store_id), str(r.sku_id)) in recur_keys for r in today.itertuples(index=False)]

# Drop legacy detail keys that collided with button widgets (StreamlitValueAssignmentNotAllowedError).
if "pq_detail_sku" in st.session_state or "pq_detail_store" in st.session_state:
    st.session_state.pop("pq_detail_sku", None)
    st.session_state.pop("pq_detail_store", None)

# ---- Detail mode (in-page Overview) ----
if _detail_active():
    setup_page(
        "Daily Priority Queue",
        "Alert overview — Back to Queue returns to the full list.",
        meta,
        day,
    )
    row = _resolve_detail_row(today)
    if row is None:
        st.warning("That check is not on today’s list anymore. Showing the queue.")
        st.rerun()
    _render_detail(row, cur=cur, names=names, all_audits=all_audits, day=day, user=user)
    footnote(
        meta, "Overview uses system stock + optional inspection counts only. Rank score is ordering, not a probability."
    )
    st.stop()

# ---- Table mode (full width, no side panel) ----
setup_page(
    "Daily Priority Queue",
    f"Today’s top {meta['top_k']} shelf checks — select a row for Overview.",
    meta,
    day,
)

with st.container(key="filters"):
    f1, f2, f3, f4, f5 = st.columns([1.35, 1.35, 1.0, 1.15, 1.35], vertical_alignment="bottom")
    store_opts = ["All stores"] + sorted(today["store_id"].unique(), key=lambda s: names.get(s, s))
    if st.session_state.get("pq_store") not in store_opts:
        st.session_state.pop("pq_store", None)
    store = f1.selectbox(
        "Store", store_opts, key="pq_store", format_func=lambda s: s if s == "All stores" else names.get(s, s)
    )
    cat_sel = f2.multiselect("Category", sorted(today["category"].unique()), placeholder="All categories")
    lane = f3.selectbox(
        "Lane",
        ["Actionable", "Quarantine", "All"],
        key="pq_lane",
        help="Quarantine = data-quality / non-shelf signals — not floor cases by default.",
    )
    min_risk = f4.slider("Minimum rank score", 0, 100, 0, 5)
    search = f5.text_input("Search", placeholder="Product, brand or SKU")

q = today
if store != "All stores":
    q = q[q["store_id"] == store]
if cat_sel:
    q = q[q["category"].isin(cat_sel)]
if "lane" in q.columns:
    if lane == "Actionable":
        q = q[q["lane"] == LANE_ACTIONABLE]
    elif lane == "Quarantine":
        q = q[q["lane"] == LANE_QUARANTINE]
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
kpi_cards(
    [
        ("Checks listed", f"{len(q):,}", "store" if store != "All stores" else f"{q['store_id'].nunique()} stores"),
        ("Revenue at risk", money(q["recoverable_next_h"].sum(), cur), "next 7 days · estimate on alerts"),
        ("Rank score 70+", f"{int((q['risk_score'] >= 70).sum())}", "ordering only · not a probability"),
        (
            "Done / follow-up",
            f"{n_done} / {len(q)}",
            f"closed {n_closed} · follow-up {n_follow} · inspected {n_inspected}"
            + (f" · {n_recent} recently checked ({RECENT_CHECK_DAYS}d)" if n_recent else ""),
        ),
    ]
)
st.write("")

# Count Budget Optimizer — advisory labor plan (never rewrites Top-20)
if count_budget_enabled(cfg) and not today.empty:
    cb = count_budget_cfg(cfg)
    with st.expander("Count budget plan (advisory)", expanded=False):
        store_opts_cb = sorted(today["store_id"].unique(), key=lambda s: names.get(s, s))
        default_cb = store if store != "All stores" and store in store_opts_cb else store_opts_cb[0]
        cba, cbb = st.columns([1.4, 2.0])
        plan_store = cba.selectbox(
            "Plan store",
            store_opts_cb,
            index=store_opts_cb.index(default_cb),
            format_func=lambda s: names.get(s, s),
            key="pq_count_budget_store",
        )
        budget_m = cbb.slider(
            "Budget (minutes)",
            min_value=int(cb.get("min_budget_minutes", 15)),
            max_value=int(cb.get("max_budget_minutes", 180)),
            value=int(cb.get("default_budget_minutes", 60)),
            step=5,
            key="pq_count_budget_minutes",
            help="Fixed minutes/SKU + travel pad — not a walking-route optimizer (no aisle coords).",
        )
        plan = build_store_day_plan(
            today,
            store_id=str(plan_store),
            day=day,
            budget_minutes=float(budget_m),
            audits=all_audits,
            cfg=cfg,
        )
        pvd = planned_vs_done(plan, all_audits)
        kpi_cards(
            [
                (
                    "In plan",
                    f"{plan['n_included']} / {plan['n_candidates']}",
                    f"{plan['minutes_used']:.0f}m used of {plan['budget_minutes']:.0f}m",
                ),
                (
                    "Count-now in plan",
                    f"{plan['n_count_now_included']}",
                    f"coverage {plan.get('count_now_coverage')} · Top-{plan['count_now_ranks']}",
                ),
                (
                    "Planned vs done",
                    f"{pvd.get('n_planned_and_done', 0)} / {pvd.get('n_planned', 0)}",
                    f"coverage {pvd.get('coverage')} · same-day audits",
                ),
                (
                    "Overrun",
                    f"{plan['minutes_overrun']:.1f}m",
                    "only when must-include Top-N exceeds budget",
                ),
            ]
        )
        st.caption(plan.get("honesty_note", ""))
        plan_df = plan_to_dataframe(plan)
        if len(plan_df):
            show_plan = plan_df[
                [
                    c
                    for c in (
                        "plan_order",
                        "included",
                        "rank",
                        "sku_id",
                        "product_name",
                        "risk_score",
                        "value_rupees",
                        "minutes",
                        "priority_score",
                        "is_count_now",
                        "reason",
                    )
                    if c in plan_df.columns
                ]
            ].sort_values(["included", "plan_order"], ascending=[False, True], na_position="last")
            st.dataframe(show_plan, hide_index=True, width="stretch", height=280)
            st.download_button(
                "Export plan CSV",
                show_plan.to_csv(index=False).encode("utf-8"),
                file_name=f"phantomguard_count_budget_{day:%Y%m%d}_{plan_store}.csv",
                mime="text/csv",
                icon=":material/download:",
                help="Advisory only — does not change official Top-20 submission.",
            )

with st.container(key="card_queue"):
    section("Shelf-check list", "select a row → Overview (system / physical / why flagged)")
    if q.empty:
        st.info("No rows match these filters.")
        event = None
    else:
        q = q.copy()
        q["store_short"] = q["store_label"].astype(str).str.split(",").str[0]
        cols = {
            "rank": "#",
            "product_name": "Product",
            "store_short": "Store",
            "short_reason": "Why",
            "next_action": "Do next",
            "risk_score": "Score",
        }
        if "recommendation_label" in q.columns:
            cols["recommendation_label"] = "Adaptive"
    if store != "All stores":
        cols.pop("store_short", None)
    view = q[[c for c in cols if c in q.columns]].rename(columns=cols)
    event = st.dataframe(
        view,
        hide_index=True,
        width="stretch",
        height=560,
        on_select="rerun",
        selection_mode="single-row",
        key=f"pq_queue_table_{int(st.session_state.get('pq_table_epoch', 0))}",
        column_config={
            "#": st.column_config.NumberColumn(width=36),
            "Product": st.column_config.TextColumn(width=200),
            "Store": st.column_config.TextColumn(width=120),
            "Why": st.column_config.TextColumn(width=130),
            "Do next": st.column_config.TextColumn(width=140),
            "Adaptive": st.column_config.TextColumn(width=160),
            "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f", width=90),
        },
    )

sel = event.selection.rows if event and getattr(event, "selection", None) else []
if sel and (q.empty or sel[0] >= len(q)):
    sel = []
if sel:
    chosen = q.iloc[sel[0]]
    _open_detail(chosen["store_id"], chosen["sku_id"])
    st.rerun()

if not q.empty:
    d1, d2, _ = st.columns([1, 1, 2.2])
    pm = product_master()
    barcodes = pm["barcode"].astype(str).to_dict() if "barcode" in pm.columns else {}
    scope = names.get(store, store) if store != "All stores" else "all stores"
    d1.download_button(
        f"Printable list · {scope}",
        picklist_html(q, day, names, barcodes, bool(meta.get("synthetic"))),
        file_name=f"phantomguard_checklist_{day:%Y%m%d}_{store if store != 'All stores' else 'all'}.html",
        mime="text/html",
        icon=":material/print:",
        width="stretch",
        help="Opens in a browser; print it (Ctrl+P) - one page per store.",
    )
    export_cols = [
        "alert_key",
        "date",
        "store_id",
        "store_name",
        "city",
        "rank",
        "sku_id",
        "product_name",
        "brand",
        "pack_size",
        "category",
        "risk_score",
        "zero_streak",
        "on_hand",
        "expected_units_in_streak",
        "value_missed_to_date",
        "recoverable_next_h",
        "cause",
        "short_reason",
        "next_action",
        "evidence",
        "status",
        "done_by",
        "recent_check",
        "reasons",
        "caveats",
    ]
    export_cols = [c for c in export_cols if c in q.columns]
    d2.download_button(
        "Pick list (CSV)",
        q[export_cols].to_csv(index=False).encode("utf-8"),
        file_name=f"phantomguard_picklist_{day:%Y%m%d}.csv",
        mime="text/csv",
        icon=":material/download:",
        width="stretch",
    )

supply = load_supply()
if len(supply) and "date" in supply.columns:
    day_supply = supply[supply["date"] == day].sort_values("score", ascending=False)
    if len(day_supply):
        st.write("")
        with st.container(key="card_supply"):
            section("Not a shelf check", "quiet in other stores — one supply item, not a check in every store")
            show = day_supply.rename(
                columns={
                    "product_name": "Product",
                    "category": "Category",
                    "n_stores": "Stores",
                    "peer_ratio_7": "Peer sales ratio",
                    "score": "Rank score",
                }
            )
            st.dataframe(
                show[["Product", "Category", "Stores", "Peer sales ratio", "Rank score"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "Stores": st.column_config.NumberColumn(format="%d"),
                    "Peer sales ratio": st.column_config.NumberColumn(format="%.2f"),
                    "Rank score": st.column_config.NumberColumn(format="%.0f"),
                },
            )

footnote(
    meta,
    "Select a row to open Overview on this page (no side panel). "
    "Rank score is ordering (0–100), not a probability. "
    f"Recent-check notes use a {RECENT_CHECK_DAYS}-day lookback and never drop the row.",
)
