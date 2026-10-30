"""Daily Priority Queue — full-width list; click opens in-page Overview (no side panel).

Q0–Q6: table-only mode vs detail mode on this page only. Other dashboard pages untouched.
Honest metrics only (no invented sales spike / multi-day physical series).
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from components.access import (filter_stores_frame, get_authorized_store_ids, require_authentication,
                               require_page)
from components.data import (get_audit_store, get_case_store, get_config, load_alerts, load_meta, load_series,
                            load_supply, pipeline_ready, product_master)
from components.picklist import picklist_html
from components.ui import (alert_key_html, cause_label, checklist_box, compare_meter, evidence_block, footnote,
                           kpi_cards, money, no_data_message, overview_header, reasons_html,
                           recent_check_chip_html, risk_badge, section, setup_page, status_chip_html,
                           store_labels)
from src.alert_clarity import evidence_label, next_action, short_reason
from src.alert_status import RECENT_CHECK_DAYS, attach_queue_status, recent_check
from src.case_service import STATUS_ASSIGNED, STATUS_IN_PROGRESS
from src.ops_loop import alert_key
from src.outcome_verify import RECURRENCE_DAYS, recurrence_set
from src.quarantine import LANE_ACTIONABLE, LANE_QUARANTINE, actionable_alerts, quarantine_summary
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
        show.rename(columns={
            "date": "Date", "units_sold": "Sold", "expected_units": "Expected", "on_hand": "Stock",
        }),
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
    a: pd.Series, *, cur: str, names: dict, all_audits: pd.DataFrame, day: pd.Timestamp, user: dict,
) -> None:
    """Interactive Overview — action bar, meters, evidence filter, mini history (honest fields only)."""
    nav_l, nav_r = st.columns([1.2, 3])
    with nav_l:
        if st.button("← Back to Queue", key="pq_ov_back", width="stretch"):
            _clear_detail()
            st.rerun()
    with nav_r:
        st.caption("Rank score orders the list — not P(theft). Status comes from inspections.")

    # WP0.3 — case ownership
    cases = get_case_store()
    crow = cases.get(pd.Timestamp(day).strftime("%Y-%m-%d"), a["store_id"], a["sku_id"])
    if crow:
        ca1, ca2, ca3 = st.columns([1.4, 1.2, 1.4])
        ca1.caption(f"Case #{crow['id']} · **{crow['status']}**"
                    + (f" · {crow.get('assignee_name') or 'unassigned'}" ))
        if ca2.button("Assign to me", key="pq_case_assign", width="stretch"):
            cases.assign(
                int(crow["id"]),
                assignee_user_id=user["id"],
                assignee_name=user.get("display_name") or user.get("email") or "user",
                actor_user_id=user["id"],
                actor_role=user["role"],
            )
            st.rerun()
        if ca3.button("Mark in progress", key="pq_case_prog", width="stretch"):
            cases.transition(
                int(crow["id"]), STATUS_IN_PROGRESS,
                actor_user_id=user["id"], actor_role=user["role"], mark_first_check=False,
            )
            st.rerun()

    snap = latest_count_snapshot(
        all_audits, store_id=str(a["store_id"]), sku_id=str(a["sku_id"]), system_on_hand=a.get("on_hand"),
    )
    store_label = str(names.get(a["store_id"], a["store_id"])).split(",")[0]
    cat = a.get("category")
    pack = a.get("pack_size")
    chips = [f'<span class="pg-chip brand">{html.escape(str(a["sku_id"]))}</span>']
    if cat is not None and str(cat) not in ("", "nan"):
        chips.append(f'<span class="pg-chip">Category: {html.escape(str(cat))}</span>')
    chips.append(f'<span class="pg-chip">{html.escape(store_label)}</span>')
    if pack is not None and str(pack) not in ("", "nan"):
        chips.append(f'<span class="pg-chip">{html.escape(str(pack))}</span>')

    with st.container(key="pq_ov_header"):
        overview_header(
            title=str(a["product_name"]),
            chips_html=f'<div class="pg-chips">{"".join(chips)}</div>',
            meta_html=(f'<div class="pg-item-meta">Queue #{int(a["rank"])}</div>'
                       f'{alert_key_html(a["alert_key"])}'),
            right_html=(f'<div class="pg-chips">{risk_badge(a["risk_score"])}'
                        f'{status_chip_html(str(a["status"]))}</div>'),
        )

    # Real CTAs (not decorative chips) — always above tabs.
    t1, t2, t3 = st.columns([1.2, 1.2, 1.6])
    if t1.button("Record check", type="primary", width="stretch", key="pq_ov_btn_record"):
        st.session_state["pg_inspect_store"] = str(a["store_id"])
        st.switch_page("views/physical_inspection.py")
    if t2.button("View full history", width="stretch", key="pq_ov_btn_history"):
        st.switch_page("views/sku_investigation.py")
    t3.markdown(
        f'<div class="pg-toolbar"><span class="hint">At risk (estimate): '
        f'{html.escape(money(a.get("recoverable_next_h"), cur))} — not confirmed savings</span></div>',
        unsafe_allow_html=True,
    )

    tab_ov, tab_hist, tab_shrink = st.tabs(["Overview", "Daily history", "Shrink / count"])

    with tab_ov:
        section("Key evidence", "system figures + inspection count when available")
        stock = a.get("on_hand")
        if snap["available"]:
            var = snap.get("variance")
            phys = (f"{snap['physical_count']:.0f}",
                    f"last check {snap.get('alert_date') or '—'} · {snap.get('status_label') or ''}")
            var_card = (f"{var:+.0f}" if var is not None else "—",
                        "system − counted · + = shortage gap",
                        var is not None and var > 0)
        else:
            phys = ("Not counted", "Record a check to capture")
            var_card = ("—", "Needs a shelf / corrected count", False)
        try:
            streak = int(float(a["zero_streak"])) if pd.notna(a.get("zero_streak")) else 0
        except (TypeError, ValueError):
            streak = 0
        exp = a.get("expected_units_in_streak")
        exp_note = f"~{float(exp):,.0f} units expected in streak" if pd.notna(exp) else "silence length"
        kpi_cards([
            ("System stock", f"{int(stock)}" if pd.notna(stock) else "n/a", "POS / system on-hand"),
            ("Physical count", phys[0], phys[1]),
            ("Variance", var_card[0], var_card[1], var_card[2]),
            ("No sale", f"{streak}d", exp_note, True),
        ])

        if snap["available"] and snap.get("physical_count") is not None and pd.notna(stock):
            compare_meter(
                title="Counted vs system stock",
                left_label="Physical",
                left_value=snap["physical_count"],
                right_label="System",
                right_value=stock,
                caption="Bar = physical ÷ system. Short bars mean counted less than POS — not a theft verdict.",
            )
        elif pd.notna(exp) and float(exp) > 0:
            compare_meter(
                title="Sales in silence window",
                left_label="Sold in streak",
                left_value=0,
                right_label="Expected in streak",
                right_value=float(exp),
                caption=f"No recorded sales for {streak}d while ~{float(exp):,.0f} units were expected.",
            )

        section("Full evidence", "filter codes · unconfirmed until a shelf check")
        ev_filt = st.radio(
            "Evidence filter",
            ["All", "Supporting", "Caveats"],
            horizontal=True,
            key="pq_ov_ev_filt",
            label_visibility="collapsed",
        )
        if ev_filt == "Supporting":
            ev_html = reasons_html(a.get("reasons"), "", clip=None)
        elif ev_filt == "Caveats":
            ev_html = reasons_html("", a.get("caveats"), clip=None)
        else:
            ev_html = reasons_html(a.get("reasons"), a.get("caveats"), clip=None)
        if ev_html:
            evidence_block(ev_html)
        else:
            st.info("No reason codes in this filter.")
        if bool(a.get("recurred")):
            st.caption(f"Also recurred within {RECURRENCE_DAYS}d after a prior check.")
        rc = str(a.get("recent_check") or "")
        if rc:
            st.markdown(recent_check_chip_html(rc), unsafe_allow_html=True)

        st.markdown(
            f'<div class="pg-action"><div class="lab">Do next</div>'
            f'<p class="body">{html.escape(str(a["next_action"]))}</p></div>',
            unsafe_allow_html=True,
        )
        cause = a.get("cause") or a.get("possible_cause_label") or ""
        if cause:
            st.caption(f"Cause hint: {cause} (unconfirmed) · Evidence chip: {a.get('evidence', '')}")

        checklist_box(
            "Manager checklist",
            [
                ("Confirm shelf / nearby displays", "Physical presence check"),
                ("Record inspection outcome", "Opens Physical Inspection when ready"),
                ("Note follow-up if still unclear", "Keeps the row actionable without closing early"),
            ],
            key_prefix=f"pq_chk_{a['store_id']}_{a['sku_id']}",
        )

    with tab_hist:
        section("Recent panel days", "sold / expected / stock from scored panel")
        hist_days = st.radio("Window", [7, 14, 28], index=1, horizontal=True, key="pq_ov_hist_days",
                             format_func=lambda d: f"{d}d")
        _render_mini_history(str(a["store_id"]), str(a["sku_id"]), day=day, days=int(hist_days))
        if st.button("Open full sales chart", type="primary", key="pq_ov_tab_hist_go", width="stretch"):
            st.switch_page("views/sku_investigation.py")

    with tab_shrink:
        section("Count gap", "only when a physical count was recorded")
        if snap["available"] and snap.get("variance") is not None:
            kpi_cards([
                ("System", f"{snap.get('system_on_hand')}", "POS / system on-hand"),
                ("Physical", f"{snap.get('physical_count'):.0f}", f"count date {snap.get('alert_date') or '—'}"),
                ("Variance", f"{snap['variance']:+.0f}", snap.get("status_label") or "—",
                 snap["variance"] > 0),
                ("Source", str(snap.get("count_source") or "count"), "from inspection only"),
            ])
            st.caption("Positive variance = system shows more than counted — not automatic theft ID.")
        else:
            st.info("No physical count yet for this store × SKU. Record a check to create a gap row.")
        b1, b2 = st.columns(2)
        if b1.button("Record check", type="primary", key="pq_ov_tab_shrink_rec", width="stretch"):
            st.session_state["pg_inspect_store"] = str(a["store_id"])
            st.switch_page("views/physical_inspection.py")
        if b2.button("Open Shrink / Loss Review", key="pq_ov_tab_shrink_go", width="stretch"):
            st.switch_page("views/shrink_review.py")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
user = require_authentication()
require_page(user, "priority_queue")

if not pipeline_ready():
    setup_page("Daily Priority Queue")
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
alerts = filter_stores_frame(alerts, user)
cur = cfg["revenue"]["currency"]
if alerts.empty:
    setup_page("Daily Priority Queue")
    st.warning("No stores assigned to your account.")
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
_qsum = quarantine_summary(today)
if _sla.get("n_overdue", 0):
    st.warning(f"{_sla['n_overdue']} case(s) overdue vs {_sla.get('sla_hours', 24):.0f}h SLA.")
if _qsum.get("n_quarantine", 0):
    st.caption(
        f"Data-quality quarantine: **{_qsum['n_quarantine']}** of {_qsum['n_total']} "
        "alerts held out of floor cases (caveats / non-shelf signals)."
    )

names = store_labels(alerts)
today["store_label"] = today["store_id"].map(names)
today["cause"] = today.apply(cause_label, axis=1)
today["short_reason"] = today.apply(short_reason, axis=1)
today["next_action"] = today.apply(next_action, axis=1)
today["evidence"] = today.apply(evidence_label, axis=1)

all_audits = get_audit_store().all()
# WP3.1 — holdout arms on today's list (analytics only; never withholds urgent/confirmed).
from src.holdout import holdout_summary, tag_holdout_arms
_ops = cfg.get("ops") or {}
from src.audit_service import CONFIRMED as _CONFIRMED_OUTCOMES
_confirmed: set[tuple[str, str]] = set()
if len(all_audits) and "outcome" in all_audits.columns:
    _conf = all_audits[all_audits["outcome"].isin(_CONFIRMED_OUTCOMES)]
    if len(_conf):
        _confirmed = set(zip(_conf["store_id"].astype(str), _conf["sku_id"].astype(str)))
today = tag_holdout_arms(
    today,
    holdout_share=float(_ops.get("holdout_share", 0.10)),
    urgent_rank_max=int(_ops.get("holdout_urgent_rank_max", 5)),
    confirmed_keys=_confirmed,
)
_hsum = holdout_summary(today)
if _hsum.get("available") and _hsum.get("control", 0):
    st.caption(
        f"Lift holdout (WP3.1): **{_hsum['control']}** control / **{_hsum['treatment']}** treatment "
        f"(**{_hsum['excluded']}** excluded urgent/confirmed — always actioned)."
    )
# P4 / E3 — confidence lanes (rank policy; not a calibrated probability).
from src.confidence_lanes import assign_confidence_lanes, lane_summary
_lane_n = int((_ops.get("confidence_lanes") or {}).get("count_now_ranks", 5))
today = assign_confidence_lanes(today, count_now_ranks=_lane_n)
_lsum = lane_summary(today)
if _lsum.get("available"):
    st.caption(
        f"Confidence lanes (P4): **{_lsum['count_now']}** count now · "
        f"**{_lsum['verify']}** verify · **{_lsum['quarantine']}** quarantine "
        "(rank policy — not P(empty))."
    )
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
    footnote(meta, "Overview uses system stock + optional inspection counts only. "
                   "Rank score is ordering, not a probability.")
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
    store = f1.selectbox("Store", store_opts, key="pq_store",
                         format_func=lambda s: s if s == "All stores" else names.get(s, s))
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
kpi_cards([
    ("Checks listed", f"{len(q):,}",
     "store" if store != "All stores" else f"{q['store_id'].nunique()} stores"),
    ("Revenue at risk", money(q["recoverable_next_h"].sum(), cur), "next 7 days · estimate on alerts"),
    ("Rank score 70+", f"{int((q['risk_score'] >= 70).sum())}", "ordering only · not a probability"),
    ("Done / follow-up", f"{n_done} / {len(q)}",
     f"closed {n_closed} · follow-up {n_follow} · inspected {n_inspected}"
     + (f" · {n_recent} recently checked ({RECENT_CHECK_DAYS}d)" if n_recent else "")),
])
st.write("")

with st.container(key="card_queue"):
    section("Shelf-check list", "select a row → Overview (system / physical / why flagged)")
    if q.empty:
        st.info("No rows match these filters.")
        event = None
    else:
        q = q.copy()
        q["store_short"] = q["store_label"].astype(str).str.split(",").str[0]
        cols = {"rank": "#", "product_name": "Product", "store_short": "Store", "short_reason": "Why",
                "next_action": "Do next", "risk_score": "Score"}
        if store != "All stores":
            cols.pop("store_short")
        view = q[list(cols)].rename(columns=cols)
        event = st.dataframe(
            view, hide_index=True, width="stretch", height=560, on_select="rerun", selection_mode="single-row",
            key=f"pq_queue_table_{int(st.session_state.get('pq_table_epoch', 0))}",
            column_config={
                "#": st.column_config.NumberColumn(width=36),
                "Product": st.column_config.TextColumn(width=220),
                "Store": st.column_config.TextColumn(width=130),
                "Why": st.column_config.TextColumn(width=150),
                "Do next": st.column_config.TextColumn(width=160),
                "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f", width=100),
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

footnote(meta, "Select a row to open Overview on this page (no side panel). "
               "Rank score is ordering (0–100), not a probability. "
               f"Recent-check notes use a {RECENT_CHECK_DAYS}-day lookback and never drop the row.")
