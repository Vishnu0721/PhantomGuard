from __future__ import annotations

import html

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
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
    get_paths,
    load_alerts,
    load_meta,
    load_store_master,
    load_supply,
    pipeline_ready,
)
from components.ui import (
    COLORS,
    footnote,
    kpi,
    kpi_strip,
    money,
    no_data_message,
    pct,
    section,
    setup_page,
    store_labels,
)

from src.ops_metrics import summarize_ops_value
from src.outcome_verify import RECURRENCE_DAYS, find_recurrences
from src.quarantine import actionable_alerts, quarantine_summary

user = require_authentication()
require_page(user, "executive_overview")

if not pipeline_ready():
    setup_page("Executive Overview")
    no_data_message()
    st.stop()

render_no_store_access_gate(user, page_title="Executive Overview")

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
alerts = filter_stores_frame(alerts, user)
if alerts.empty:
    setup_page("Executive Overview")
    st.info("No alerts in your assigned stores for the available data window.")
    st.stop()
cur, rev = cfg["revenue"]["currency"], cfg["revenue"]
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page("Executive Overview", "What needs attention today across your stores.", meta, day)
today = alerts[alerts["date"] == day]
store_db = get_audit_store()
audit = store_db.summary()
recurs = find_recurrences(store_db.all(), alerts, within_days=RECURRENCE_DAYS, as_of=day)
names = store_labels(alerts)
k = int(meta["top_k"])

# WP0.3/0.4 — sync cases for scoped **actionable** stores + SLA strip (WP1.1 quarantine out)
scope = get_authorized_store_ids(user)
case_store = get_case_store()
floor_today = actionable_alerts(today)
case_store.sync_from_alerts(floor_today, day=day, store_ids=None if scope is None else list(scope))
sla = case_store.sla_summary(day, store_ids=None if scope is None else list(scope))
qsum = quarantine_summary(today)
med = sla.get("median_hours_to_check")
med_txt = f"{med:.1f} h" if med is not None else "n/a"
st.caption(
    f"Cases today: **{sla.get('n_cases', 0)}** · open {sla.get('n_open', 0)} · "
    f"overdue (>{sla.get('sla_hours', 24):.0f}h SLA): **{sla.get('n_overdue', 0)}** · "
    f"median time-to-check: {med_txt} · "
    f"quarantine held out: **{qsum.get('n_quarantine', 0)}**"
)

hours = len(floor_today) * rev["inspection_minutes"] / 60
kpi_strip(
    [
        (
            "Shelf checks today",
            f"{len(floor_today):,}",
            f"actionable · {qsum.get('n_quarantine', 0)} quarantined · up to {k} each",
        ),
        (
            f"At risk · {rev['forward_horizon_days']} days",
            money(floor_today["recoverable_next_h"].sum(), cur)
            if len(floor_today) and "recoverable_next_h" in floor_today.columns
            else money(0, cur),
            f"estimate on actionable alerts · {rev['recovery_rate']:.0%} recovery assumed · not confirmed hits",
        ),
        (
            "Urgent checks (rank score 70+)",
            f"{int((floor_today['risk_score'] >= 70).sum()) if len(floor_today) else 0:,}",
            f"rank scale 0–100, not a probability · ~{hours:.1f} h shelf time",
        ),
        (
            "Recurred after confirmed",
            f"{len(recurs):,}",
            f"top-20 again within {RECURRENCE_DAYS}d of a confirmed phantom · not a new detector"
            if len(recurs)
            else f"no top-20 return within {RECURRENCE_DAYS}d after confirmed phantoms · audit P "
            + (pct(audit["audit_precision"]) if audit["audit_precision"] is not None else "—"),
        ),
    ]
)

# Phase 5 — innovation metrics (CSPI / adaptive / VRU / count budget / EGI) — read-only; P@20 untouched
with st.expander("Innovation metrics (CSPI · Adaptive · VRU · Count budget · EGI)", expanded=False):
    try:
        from src.innovation_metrics import load_locked_p20, measure_innovation_day

        vru_sum = None
        try:
            from components.data import get_vru_store
            from src.vru import vru_enabled as _vru_on

            if _vru_on(cfg):
                # Day-scoped so cert rate matches confirmed audits that day.
                vru_sum = get_vru_store().summary(alert_date=day.strftime("%Y-%m-%d"))
        except Exception:
            vru_sum = None

        cb_sum = None
        try:
            from src.count_budget import build_store_day_plan, count_budget_cfg, count_budget_enabled, planned_vs_done

            if count_budget_enabled(cfg) and len(alerts):
                day_alerts = alerts[pd.to_datetime(alerts["date"]) == pd.Timestamp(day).normalize()]
                if len(day_alerts):
                    # Overview: first store by id — detailed slider lives on Priority Queue
                    sid = sorted(day_alerts["store_id"].astype(str).unique())[0]
                    cb = count_budget_cfg(cfg)
                    plan = build_store_day_plan(
                        day_alerts,
                        store_id=sid,
                        day=day,
                        budget_minutes=float(cb.get("default_budget_minutes", 60)),
                        audits=store_db.all(),
                        cfg=cfg,
                    )
                    pvd = planned_vs_done(plan, store_db.all())
                    cb_sum = {
                        "n_planned": pvd.get("n_planned"),
                        "n_planned_and_done": pvd.get("n_planned_and_done"),
                        "coverage": pvd.get("coverage"),
                        "count_now_coverage": plan.get("count_now_coverage"),
                        "count_now_done_coverage": pvd.get("count_now_done_coverage"),
                        "minutes_used": plan.get("minutes_used"),
                        "budget_minutes": plan.get("budget_minutes"),
                        "sample_store_id": sid,
                    }
        except Exception:
            cb_sum = None

        egi_sum = None
        try:
            from src.egi import egi_enabled as _egi_on
            from src.egi.metrics import measure_egi_batch

            if _egi_on(cfg) and len(alerts):
                day_alerts = alerts[pd.to_datetime(alerts["date"]) == pd.Timestamp(day).normalize()]
                egi_sum = measure_egi_batch(
                    day_alerts.head(40) if len(day_alerts) else day_alerts,
                    cfg=cfg,
                    audits=store_db.all(),
                    limit=40,
                    official_p20=load_locked_p20(get_paths().reports),
                )
        except Exception:
            egi_sum = None

        im = measure_innovation_day(
            day=day,
            alerts=alerts,
            supply=load_supply(),
            audits=store_db.all(),
            cfg=cfg,
            official_p20=load_locked_p20(get_paths().reports),
            vru_summary=vru_sum,
            count_budget_summary=cb_sum,
            egi_summary=egi_sum,
        )
        cspi_m = im.get("cspi") or {}
        ad_m = im.get("adaptive") or {}
        vru_m = im.get("vru") or {}
        cb_m = im.get("count_budget") or {}
        egi_m = im.get("egi") or {}
        i1, i2, i3, i4 = st.columns(4)
        kpi(i1, "CSPI cases", f"{cspi_m.get('n_cases', 0)}", f"coverage {cspi_m.get('coverage_of_multi_store_quiet')}")
        kpi(i2, "Inspect now", f"{ad_m.get('n_inspect_now', 0)}", f"of {ad_m.get('n_alerts', 0)} alerts (advisory)")
        kpi(
            i3,
            "Defer / suppress",
            f"{ad_m.get('n_defer', 0)} / {ad_m.get('n_suppress_repeat', 0)}",
            "adaptive recommendations",
        )
        kpi(i4, "Locked P@20", pct(im.get("official_p20_locked")), "official evaluate — not modified by innovations")
        if vru_m.get("enabled"):
            v1, v2, v3 = st.columns(3)
            by = vru_m.get("by_status") or {}
            kpi(v1, "VRU certificates", f"{vru_m.get('n_certificates', 0)}", "ops clearance store")
            kpi(
                v2,
                "Issued / consumed",
                f"{by.get('issued', 0)} / {by.get('consumed', 0)}",
                "replenishment unlock gated",
            )
            kpi(
                v3,
                "Confirmed→cert (day)",
                f"{vru_m.get('n_confirmed_audits_day', 0)} · rate {vru_m.get('cert_rate_vs_confirmed')}",
                "ops funnel — not P@20",
            )
        if cb_m.get("enabled"):
            b1, b2, b3 = st.columns(3)
            kpi(
                b1,
                "Count budget planned",
                f"{cb_m.get('n_planned', 0)}",
                f"{cb_m.get('minutes_used')}m / {cb_m.get('budget_minutes')}m",
            )
            kpi(
                b2,
                "Planned vs done",
                f"{cb_m.get('n_planned_and_done', 0)} / {cb_m.get('n_planned', 0)}",
                f"coverage {cb_m.get('coverage')}",
            )
            kpi(
                b3,
                "Count-now plan/done",
                f"{cb_m.get('count_now_coverage')} / {cb_m.get('count_now_done_coverage')}",
                "sample store on Overview · full slider on Priority Queue",
            )
        if egi_m.get("enabled"):
            e1, e2, e3 = st.columns(3)
            kpi(
                e1,
                "EGI scored",
                f"{egi_m.get('n_scored', 0)}",
                "sample alert keys · SKU Investigation panel",
            )
            kpi(
                e2,
                "Citation valid",
                f"{egi_m.get('citation_valid_rate')}",
                "hypotheses must cite pack evidence",
            )
            kpi(
                e3,
                "Ledger honesty",
                f"{egi_m.get('insufficient_ledger_rate')}",
                f"LLM {'on' if egi_m.get('llm_enabled') else 'off'} · no fake GRN",
            )
        sq = im.get("suppress_quality") or {}
        if sq.get("available"):
            st.caption(
                f"Suppress quality: later confirm-like rate "
                f"{sq.get('later_confirm_rate')} on {sq.get('n_suppress_keys')} keys — {sq.get('note')}"
            )
        st.caption("Run `py -3.11 scripts/measure_innovations.py` to snapshot reports/innovation_metrics.json.")
    except Exception as exc:
        st.caption(f"Innovation metrics unavailable: {exc}")

# Phase 4 — ops value from saved inspections (honest empty state if none).
ops = summarize_ops_value(store_db.all(), alerts=alerts)
with st.expander("Operational value (from shelf checks)", expanded=False):
    if not ops.get("available"):
        st.caption(ops.get("reason", "No audits yet."))
    else:
        o1, o2, o3, o4 = st.columns(4)
        kpi(o1, "Inspections", f"{ops['n_audits']:,}", "latest per alert key")
        kpi(o2, "Confirmed phantoms", f"{ops['confirmed']:,}", f"false alarms {ops['false_alarm']}")
        prec = ops.get("audit_precision")
        kpi(
            o3,
            "Audit precision",
            pct(prec) if prec is not None else "—",
            f"actionable {ops['actionable']} · could not {ops['could_not_inspect']}",
        )
        lat = ops.get("time_to_check") or {}
        kpi(
            o4,
            "Time to check",
            f"{lat['median_days']:.1f}d" if lat.get("median_days") is not None else "—",
            f"median · p90 {lat.get('p90_days', '—')}d" if lat else "alert date → inspection",
        )
        hint = ops.get("hint_calibration") or {}
        if hint.get("available") and hint.get("by_cause"):
            section("Hint calibration ledger", "WP1.2 · soft rates · never auto-suppresses alerts")
            rows = []
            for r in hint["by_cause"]:
                insuf = r.get("status") == "insufficient"
                conf = r.get("confirmed_rate")
                fa = r.get("false_alarm_rate")
                rows.append(
                    {
                        "Hint": r.get("cause_hint"),
                        "N": r.get("n"),
                        "Evidence": r.get("evidence_label") or r.get("status"),
                        "Confirmed rate": "insufficient evidence"
                        if insuf
                        else (f"{100 * conf:.0f}%" if conf is not None else "—"),
                        "False-alarm rate": "—" if insuf else (f"{100 * fa:.0f}%" if fa is not None else "—"),
                    }
                )
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption(hint.get("note", ""))
        st.caption(ops.get("note", ""))

left, right = st.columns([1.45, 1], gap="medium")
with left, st.container(key="card_trend"):
    # Window is relative to the business date in the sidebar (not "today on the wall clock").
    window = alerts[(alerts["date"] <= day) & (alerts["date"] > day - pd.Timedelta(days=60))]
    daily = (
        window.groupby("date")
        .agg(urgent=("risk_score", lambda s: int((s >= 70).sum())), value=("recoverable_next_h", "sum"))
        .reset_index()
    )
    d0 = pd.Timestamp(daily["date"].min()) if len(daily) else day
    d1 = pd.Timestamp(daily["date"].max()) if len(daily) else day

    def _dlabel(ts: pd.Timestamp, with_year: bool = False) -> str:
        return f"{ts.day} {ts.strftime('%b %Y' if with_year else '%b')}"

    section(
        "Urgent checks per day", f"Rank score 70+ · {_dlabel(d0)} – {_dlabel(d1, with_year=True)} (vs business date)"
    )
    fig = go.Figure()
    fig.add_bar(
        x=daily["date"],
        y=daily["urgent"],
        name="Urgent checks",
        marker_color=COLORS["sky"],
        marker_line_width=0,
        hovertemplate="%{x|%d %b %Y}<br>Urgent checks: <b>%{y}</b><extra></extra>",
    )
    fig.update_layout(
        height=258,
        bargap=0.28,
        hovermode="x unified",
        showlegend=False,
        margin=dict(l=4, r=8, t=8, b=0),
        yaxis=dict(
            title="Urgent checks",
            rangemode="tozero",
            tickfont=dict(size=11),
            showgrid=True,
            gridcolor="#E2E8F0",
            zeroline=False,
            title_font=dict(size=11),
        ),
        xaxis=dict(tickfont=dict(size=11), showgrid=False),
    )
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    if len(daily):
        last7 = daily.tail(7)["value"].mean()
        st.caption(
            f"Estimated at-risk value (7-day average ending {_dlabel(d1)}): "
            f"**{money(last7, cur)}** · assumptions only — not confirmed recovery."
        )

with right, st.container(key="card_stores"):
    section("Stores today", "Grouped by state · estimated value at risk")
    if today.empty:
        st.info("No alerts for this date.")
    else:
        by_store = (
            today.groupby("store_id")
            .agg(
                alerts=("sku_id", "size"),
                value=("recoverable_next_h", "sum"),
                high=("risk_score", lambda s: int((s >= 70).sum())),
            )
            .reset_index()
        )
        master = load_store_master()
        if len(master) and "state" in master.columns:
            by_store = by_store.merge(master[["store_id", "state"]], on="store_id", how="left")
        else:
            by_store["state"] = ""
        by_store["Store"] = by_store["store_id"].map(names)
        by_store["state"] = by_store["state"].fillna("").replace("", "State not in master")
        by_store = by_store.sort_values(["state", "value"], ascending=[True, False])
        body_parts = []
        for state, g in by_store.groupby("state", sort=False):
            body_parts.append(
                f"<tr><td colspan='3' style='padding-top:10px;font-weight:700;color:#64748B;"
                f"text-transform:uppercase;font-size:.72rem;letter-spacing:.04em'>"
                f"{html.escape(str(state))}</td></tr>"
            )
            for r in g.itertuples(index=False):
                short = str(r.Store).split(" · ")[0]
                body_parts.append(
                    f"<tr><td>{html.escape(short)}</td><td class='n'>{int(r.high)}</td>"
                    f"<td class='n'>{money(r.value, cur)}</td></tr>"
                )
        st.markdown(
            "<div class='pg-scroll'><table class='pg-mini'><thead><tr><th>Store</th>"
            f"<th class='n'>Urgent</th><th class='n'>At risk</th></tr></thead>"
            f"<tbody>{''.join(body_parts)}</tbody></table></div>",
            unsafe_allow_html=True,
        )
        st.caption(f"{len(today)} checks · {len(by_store)} stores · open Daily Priority Queue to work the list")

with st.expander("Today’s mix — categories and possible-cause hints", expanded=False):
    a, b = st.columns(2, gap="medium")
    with a, st.container(key="card_category"):
        section("Categories today", "From the product master in this dataset")
        if not today.empty:
            cat = (
                today.groupby("category")
                .agg(alerts=("sku_id", "size"), value=("recoverable_next_h", "sum"))
                .reset_index()
                .sort_values("alerts")
            )
            fig = px.bar(
                cat,
                x="alerts",
                y="category",
                orientation="h",
                text="alerts",
                color_discrete_sequence=[COLORS["blue"]],
                labels={"alerts": "Checks", "category": "", "value": "At risk (₹)"},
                hover_data={"value": ":,.0f"},
            )
            fig.update_traces(textposition="outside", cliponaxis=False, marker_line_width=0, width=0.62)
            fig.update_layout(
                height=268,
                margin=dict(l=4, r=28, t=4, b=4),
                xaxis=dict(showgrid=False, visible=False, range=[0, float(cat["alerts"].max()) * 1.4]),
                yaxis=dict(tickfont=dict(size=12)),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption("Counts follow the category field on each flagged product in today's list.")
    with b, st.container(key="card_causes"):
        section("Possible causes today", "Hints only — a shelf check confirms the cause")
        if not today.empty:
            col = "possible_cause_label" if "possible_cause_label" in today.columns else "possible_cause_code"
            cause = today[col].value_counts().rename_axis("cause").reset_index(name="alerts")
            total = int(cause["alerts"].sum())
            cause["share"] = cause["alerts"] / total
            cause["legend"] = cause.apply(
                lambda r: f"{r['cause']}  ·  {int(r['alerts'])} ({100 * r['share']:.0f}%)", axis=1
            )
            fig = px.pie(
                cause,
                names="legend",
                values="alerts",
                hole=0.66,
                color_discrete_sequence=[
                    COLORS["blue"],
                    COLORS["sky"],
                    COLORS["amber"],
                    COLORS["violet"],
                    COLORS["slate"],
                    COLORS["teal"],
                ],
            )
            fig.update_traces(
                textinfo="none",
                sort=True,
                marker=dict(line=dict(width=2, color="rgba(255,255,255,0.9)")),
                hovertemplate="%{label}<extra></extra>",
                domain=dict(x=[0, 0.48]),
            )
            fig.update_layout(
                height=268,
                margin=dict(l=0, r=0, t=4, b=4),
                legend=dict(orientation="v", x=0.52, y=0.5, yanchor="middle", font=dict(size=12)),
                annotations=[
                    dict(
                        text=f"<b>{total}</b><br>checks",
                        showarrow=False,
                        font=dict(size=16),
                        x=0.24,
                        y=0.5,
                        xref="paper",
                        yref="paper",
                        xanchor="center",
                    )
                ],
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption("A hint is not a confirmed cause until someone checks the shelf.")
            hint = (meta.get("evaluation") or {}).get("cause_hint_check_SYNTHETIC") or {}
            rec = hint.get("receiving_error_hint_rate_on_true_receiving_errors")
            shrink = hint.get("receiving_error_hint_rate_on_true_shrinkage")
            if meta.get("synthetic") and rec is not None and shrink is not None:
                st.caption(
                    f"Synthetic receiving-hint check: matched {rec:.0%} of true receiving errors "
                    f"and {shrink:.0%} of true theft/shrinkage."
                )

ev = meta.get("evaluation", {})
if ev.get("available"):
    res, prim = ev["results"], meta["primary_detector"]
    st.write("")
    with st.container(key="card_bench"):
        label = "Synthetic benchmark" if meta.get("synthetic") else "Labelled evaluation"
        section(f"Detection quality · {label}", f"{prim} vs the zero-sales rule, test period")
        k = meta["top_k"]
        rnd = res.get("random", {})
        cols = st.columns(4)
        kpi(
            cols[0],
            f"Precision@{k}",
            pct(res[prim]["precision_at_k_per_prediction_count"]),
            f"ceiling {pct(res[prim].get('precision_at_k_ceiling'))}",
        )
        kpi(
            cols[1],
            f"Rule Precision@{k}",
            pct(res["rule"]["precision_at_k_per_prediction_count"]),
            "fixed run of zero-sales days",
        )
        rnd_p = rnd.get("precision_at_k_per_prediction_count")
        kpi(cols[2], f"Random Precision@{k}", pct(rnd_p) if rnd_p is not None else "—", "among shelf-check candidates")

        def _delay_days(det: str) -> str:
            v = (res.get(det) or {}).get("detection_delay_median_days")
            try:
                if v is None or pd.isna(v):
                    return "—"
                return f"{float(v):.0f} days"
            except (TypeError, ValueError):
                return "—"

        kpi(cols[3], "Median delay", _delay_days(prim), f"rule {_delay_days('rule')}")
        st.caption(
            "Random is the expected precision of picking shelf-check candidates at random. "
            "The ceiling is the best this list can reach. See Model Evaluation for the public-dev score."
        )
        ab = ev.get("cross_store_ablation") or {}
        if ab.get("available"):
            st.caption(
                f"Cross-store evidence, statistical detector: Precision@{k} "
                f"{pct(ab['with_cross_store_precision_at_k'])} with it, "
                f"{pct(ab['without_cross_store_precision_at_k'])} without it. {ab['finding']}"
            )

footnote(
    meta,
    "Revenue values are estimates from expected demand and configured assumptions, not measured or "
    "recovered revenue. Recorded stock does not prove shelf availability; the rank score is an "
    "ordering, not a probability.",
)
