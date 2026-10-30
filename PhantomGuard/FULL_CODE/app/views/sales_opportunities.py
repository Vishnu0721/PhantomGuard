"""Sales Opportunities — full-width list; click opens in-page Overview (no side panel).

Same navigation pattern as Priority Queue. Domain stays demand / merch underperformance:
honest Sold / Expected / Stock / Gap only. Soft manager decisions preserved.
Does not invent phantom variance / sales-spike metrics or change ranking.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from components.access import filter_stores_frame, require_authentication, require_page
from components.data import (
    get_audit_store,
    get_opportunity_store,
    load_alerts,
    load_meta,
    load_post_check_metrics,
    load_sales_opportunities,
    load_series,
    pipeline_ready,
)
from components.ui import (checklist_box, compare_meter, evidence_block, footnote, kpi_cards, kpi_strip,
                           no_data_message, overview_header, section, setup_page, store_labels,
                           verify_label_chip_html)
from src.opportunity_decisions import DECISIONS
from src.outcome_verify import POST_CHECK_DAYS, enrich_audit_outcomes, recurrence_set
from src.sales_opportunities import DIAGNOSES, enrich_opportunities, gap_score

# Session keys must NOT match any widget key (Streamlit forbids assigning widget keys).
_SO_OV_STORE = "so_ov_store_id"
_SO_OV_SKU = "so_ov_sku_id"


def _clear_detail() -> None:
    st.session_state.pop(_SO_OV_STORE, None)
    st.session_state.pop(_SO_OV_SKU, None)
    st.session_state.pop("so_ov_lookback", None)
    st.session_state["so_table_epoch"] = int(st.session_state.get("so_table_epoch", 0)) + 1


def _open_detail(store_id: str, sku_id: str, *, lookback: int) -> None:
    st.session_state[_SO_OV_STORE] = str(store_id)
    st.session_state[_SO_OV_SKU] = str(sku_id)
    st.session_state["so_ov_lookback"] = int(lookback)
    st.session_state["pg_store"] = str(store_id)
    st.session_state["pg_sku"] = str(sku_id)


def _detail_active() -> bool:
    return bool(st.session_state.get(_SO_OV_STORE) and st.session_state.get(_SO_OV_SKU))


def _resolve_detail_row(frame: pd.DataFrame) -> pd.Series | None:
    """Find open detail in current underperformer set. Clear if missing (stable)."""
    sid = st.session_state.get(_SO_OV_STORE)
    sku = st.session_state.get(_SO_OV_SKU)
    if not sid or not sku or frame is None or frame.empty:
        _clear_detail()
        return None
    m = frame[(frame["store_id"].astype(str) == str(sid)) & (frame["sku_id"].astype(str) == str(sku))]
    if m.empty:
        _clear_detail()
        return None
    return m.iloc[0]


def _meta_bit(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    s = str(v).strip()
    return "" if not s or s.lower() in ("nan", "none") else s


def _fmt_units(v) -> str:
    try:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return "n/a"
        return f"{float(v):.0f}"
    except (TypeError, ValueError):
        return "n/a"


def _render_post_check(a: pd.Series, *, audits: pd.DataFrame, alerts: pd.DataFrame, day: pd.Timestamp) -> None:
    """Optional post-check chip — same logic as before, detail-mode only."""
    if a.get("latest_audit"):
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
    elif str(a.get("decision") or "") == "Accepted":
        st.caption(f"Record a shelf check to unlock the {POST_CHECK_DAYS}d post-check signal.")


def _render_decision_form(a: pd.Series, *, day: pd.Timestamp, lookback: int, dec_store) -> None:
    """Soft approval only — never moves stock or changes ranking."""
    section("Manager decision", "soft approval only — does not move stock or change price")
    cur_dec = str(a.get("decision") or "Undecided")
    if cur_dec != "Undecided":
        who = str(a.get("decision_by") or "").strip()
        st.caption(f"Current: **{cur_dec}**" + (f" · {who}" if who else ""))
    default_idx = list(DECISIONS).index(cur_dec) if cur_dec in DECISIONS else 0
    # Widget keys use store×sku so they never collide with so_ov_* session keys.
    decision = st.radio(
        "Decision",
        DECISIONS,
        index=default_idx,
        horizontal=True,
        key=f"so_dec_radio_{a['store_id']}_{a['sku_id']}",
        label_visibility="collapsed",
    )
    mgr = st.text_input("Manager name", key="so_manager", max_chars=80, placeholder="Your name")
    note = st.text_input(
        "Note (optional)",
        key=f"so_note_{a['store_id']}_{a['sku_id']}",
        max_chars=160,
        placeholder="Why accept / defer / reject",
    )
    if st.button("Save decision", type="primary", width="stretch", key="so_ov_btn_save_dec"):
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


def _render_mini_history(store_id: str, sku_id: str, *, day: pd.Timestamp, days: int = 14) -> None:
    """Compact recent panel window — real series only."""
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
    a: pd.Series,
    *,
    day: pd.Timestamp,
    lookback: int,
    names: dict,
    audits: pd.DataFrame,
    alerts: pd.DataFrame,
    dec_store,
) -> None:
    """Interactive Overview — action bar, sold/expected meter, quick decision, mini history."""
    nav_l, nav_r = st.columns([1.2, 3])
    with nav_l:
        if st.button("← Back to list", key="so_ov_back", width="stretch"):
            _clear_detail()
            st.rerun()
    with nav_r:
        st.caption("Soft ops signal only — not the phantom Top‑20 and not P(theft).")

    store_label = str(names.get(a["store_id"], a["store_id"])).split(",")[0]
    chips = [f'<span class="pg-chip brand">{html.escape(str(a["sku_id"]))}</span>']
    cat = _meta_bit(a.get("category"))
    brand = _meta_bit(a.get("brand"))
    if cat:
        chips.append(f'<span class="pg-chip">Category: {html.escape(cat)}</span>')
    chips.append(f'<span class="pg-chip">{html.escape(store_label)}</span>')
    if brand:
        chips.append(f'<span class="pg-chip">{html.escape(brand)}</span>')

    hyp = str(a.get("hypothesis_short") or a.get("diagnosis") or "—")
    cur_dec = str(a.get("decision") or "Undecided")
    # Status chips are display-only (not fake buttons). Decision is interactive below.
    right_chips = [f'<span class="pg-chip brand">{html.escape(hyp)}</span>',
                   f'<span class="pg-chip">{html.escape(cur_dec)}</span>']

    with st.container(key="so_ov_header"):
        overview_header(
            title=str(a["product_name"]),
            chips_html=f'<div class="pg-chips">{"".join(chips)}</div>',
            meta_html=(f'<div class="pg-item-meta">{html.escape(str(lookback))}d lookback · '
                       f'gap {_fmt_units(a.get("gap"))}</div>'),
            right_html=f'<div class="pg-chips">{"".join(right_chips)}</div>',
        )

    t1, t2, t3 = st.columns([1.2, 1.2, 1.6])
    if t1.button("Record check", type="primary", width="stretch", key="so_ov_btn_record"):
        st.session_state["pg_inspect_store"] = str(a["store_id"])
        st.switch_page("views/physical_inspection.py")
    if t2.button("View full history", width="stretch", key="so_ov_btn_history"):
        st.switch_page("views/sku_investigation.py")
    if t3.button("Open Shrink / Loss Review", width="stretch", key="so_ov_btn_shrink"):
        st.switch_page("views/shrink_review.py")

    tab_ov, tab_dec, tab_hist = st.tabs(["Overview", "Decision", "Daily history"])

    with tab_ov:
        section("Key evidence", f"panel figures · {lookback}d ending {day:%d %b %Y}")
        sold = a.get("actual_units")
        exp = a.get("expected_units")
        stock = a.get("on_hand_asof")
        gap = a.get("gap")
        kpi_cards([
            ("Sold", _fmt_units(sold), "actual units in window"),
            ("Expected", _fmt_units(exp), "panel demand estimate"),
            ("Stock", _fmt_units(stock), "system on-hand as of date"),
            ("Gap", _fmt_units(gap), "expected − sold (sort key)",
             pd.notna(gap) and float(gap) > 0),
        ])

        compare_meter(
            title="Sold vs expected (lookback window)",
            left_label="Sold",
            left_value=sold,
            right_label="Expected",
            right_value=exp,
            caption="Bar = sold ÷ expected from the panel. Hypothesis only until a shelf check.",
        )

        section("Full evidence", "hypothesis only — unconfirmed until checked")
        ev_filt = st.radio(
            "Evidence filter",
            ["All", "Evidence", "Notes"],
            horizontal=True,
            key="so_ov_ev_filt",
            label_visibility="collapsed",
        )
        evidence = _meta_bit(a.get("evidence"))
        note = _meta_bit(a.get("hypothesis_note"))
        code = _meta_bit(a.get("diagnosis_code"))
        ev_rows = []
        if ev_filt in ("All", "Evidence") and evidence:
            ev_rows.append(
                f'<div class="pg-why"><span class="pg-tag">Evidence</span>'
                f'<span>{html.escape(evidence)}</span></div>'
            )
        if ev_filt in ("All", "Notes") and note:
            ev_rows.append(
                f'<div class="pg-why"><span class="pg-tag warn">Note</span>'
                f'<span>{html.escape(note)}</span></div>'
            )
        if ev_filt == "All" and code:
            label = DIAGNOSES.get(code, {}).get("label", code)
            ev_rows.append(
                f'<div class="pg-why"><span class="pg-tag">{html.escape(code)}</span>'
                f'<span>{html.escape(label)}</span></div>'
            )
        if ev_rows:
            evidence_block("".join(ev_rows))
        else:
            st.info("No evidence text in this filter.")

        st.markdown(
            f'<div class="pg-action"><div class="lab">Do next</div>'
            f'<p class="body">{html.escape(str(a.get("recommended_action") or "—"))}</p></div>',
            unsafe_allow_html=True,
        )
        _render_post_check(a, audits=audits, alerts=alerts, day=day)

        # Quick soft decision on Overview (same store as Decision tab — soft only).
        section("Quick decision", "Accept / Defer / Reject — does not move stock")
        q_default = list(DECISIONS).index(cur_dec) if cur_dec in DECISIONS else 0
        q_dec = st.radio(
            "Quick decision",
            DECISIONS,
            index=q_default,
            horizontal=True,
            key=f"so_quick_dec_{a['store_id']}_{a['sku_id']}",
            label_visibility="collapsed",
        )
        q1, q2 = st.columns([2, 1])
        with q1:
            st.caption(f"Current saved: **{cur_dec}** · full notes on the Decision tab")
        with q2:
            if st.button("Save", type="primary", width="stretch", key="so_ov_quick_save"):
                rid = dec_store.record(
                    as_of_date=day.strftime("%Y-%m-%d"),
                    store_id=str(a["store_id"]),
                    sku_id=str(a["sku_id"]),
                    decision=q_dec,
                    diagnosis_code=str(a.get("diagnosis_code") or ""),
                    diagnosis_label=str(a.get("diagnosis") or ""),
                    lookback_days=int(lookback),
                    manager=st.session_state.get("so_manager") or "",
                    notes="",
                )
                st.success(f"Saved #{rid}: **{q_dec}**")
                st.rerun()

        checklist_box(
            "Manager checklist",
            [
                ("Confirm shelf / facing", "Availability before demand/merch conclusions"),
                ("Review promo / placement if shelf OK", "Demand / merch hypothesis only"),
                ("Save Accept / Defer / Reject", "Soft decision — never auto-writes stock"),
            ],
            key_prefix=f"so_chk_{a['store_id']}_{a['sku_id']}",
        )

    with tab_dec:
        _render_decision_form(a, day=day, lookback=lookback, dec_store=dec_store)

    with tab_hist:
        section("Recent panel days", "sold / expected / stock from scored panel")
        hist_days = st.radio(
            "Window", [7, 14, 28],
            index=0 if lookback == 7 else (1 if lookback == 14 else 2),
            horizontal=True,
            key="so_ov_hist_days",
            format_func=lambda d: f"{d}d",
        )
        _render_mini_history(str(a["store_id"]), str(a["sku_id"]), day=day, days=int(hist_days))
        if st.button("Open full sales chart", type="primary", key="so_ov_tab_hist_go", width="stretch"):
            st.switch_page("views/sku_investigation.py")


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
user = require_authentication()
require_page(user, "sales_opportunities")

if not pipeline_ready():
    setup_page("Sales Opportunities")
    no_data_message()
    st.stop()

meta, alerts = load_meta(), load_alerts()
alerts = filter_stores_frame(alerts, user)
if alerts.empty:
    setup_page("Sales Opportunities")
    st.warning("No stores assigned to your account.")
    st.stop()
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
names = store_labels(alerts)
store_opts = ["All stores"] + sorted(alerts["store_id"].unique(), key=lambda s: names.get(s, s))
dec_store = get_opportunity_store()

detail_mode = _detail_active()
setup_page(
    "Sales Opportunities",
    ("Opportunity overview — Back to list returns to underperformers."
     if detail_mode else
     "Sales lagging expected demand — select a row for Overview."),
    meta,
    day,
)

# List-mode filters. Detail freezes lookback from session so the row cannot be
# ejected by an accidental filter change (same stability idea as Priority Queue).
if not detail_mode:
    with st.container(key="so_filters"):
        c1, c2, c3, c4 = st.columns([1.3, 0.9, 0.9, 1.3], vertical_alignment="bottom")
        if st.session_state.get("so_store") not in store_opts:
            st.session_state.pop("so_store", None)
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
else:
    store = st.session_state.get("so_store", "All stores")
    if store not in store_opts:
        store = "All stores"
    lookback = int(st.session_state.get("so_ov_lookback")
                   or st.session_state.get("so_lookback")
                   or 7)
    limit = int(st.session_state.get("so_limit") or 80)
    dec_filter = []

raw = load_sales_opportunities(
    day,
    lookback_days=int(lookback),
    store_id=None if store == "All stores" else str(store),
    limit=int(limit),
)
if raw.empty:
    if detail_mode:
        _clear_detail()
        st.warning("No underperformers for these filters anymore. Returning to the list.")
        st.rerun()
    st.info(f"No underperformers for {day:%d %b %Y} · try another store or longer lookback.")
    footnote(meta, "Panel expected vs actual only — does not change ranking or models.")
    st.stop()

audits = get_audit_store().all()
if len(audits) and "store_id" in audits.columns:
    audits = filter_stores_frame(audits, user)
opp = enrich_opportunities(raw, audits if len(audits) else None)
if len(opp) and "store_id" in opp.columns:
    opp = filter_stores_frame(opp, user)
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

# ---- Detail mode (in-page Overview) ----
if detail_mode:
    row = _resolve_detail_row(opp)
    if row is None:
        st.warning("That store × SKU is not in the current underperformer set. Showing the list.")
        st.rerun()
    _render_detail(
        row,
        day=day,
        lookback=int(lookback),
        names=names,
        audits=audits,
        alerts=alerts,
        dec_store=dec_store,
    )
    footnote(meta, "Soft decisions only. Does not retrain models or change the hybrid ranking.")
    st.stop()

# ---- Table mode (full width, no side panel) ----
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

with st.container(key="so_list"):
    section("Underperformers", "select a row → Overview (sold / expected / stock / gap)")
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
            key=f"so_queue_table_{int(st.session_state.get('so_table_epoch', 0))}",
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

sel = event.selection.rows if event and getattr(event, "selection", None) else []
if sel and (view.empty or sel[0] >= len(view)):
    sel = []
if sel:
    chosen = view.iloc[sel[0]]
    _open_detail(chosen["store_id"], chosen["sku_id"], lookback=int(lookback))
    st.rerun()

st.caption(
    "Loss follow-up after a counted inspection also appears on **Shrink / Loss Review** "
    "(system − physical). This page stays for demand / merch / data underperformance."
)
if st.button("Open Shrink / Loss Review", key="so_to_shrink"):
    st.switch_page("views/shrink_review.py")

footnote(meta, "Select a row to open Overview on this page (no side panel). "
               "Soft decisions only. Does not retrain models or change the hybrid ranking.")
