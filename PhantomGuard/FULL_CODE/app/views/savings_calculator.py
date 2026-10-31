from __future__ import annotations

import html

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from components.access import filter_stores_frame, render_no_store_access_gate, require_authentication, require_page
from components.data import get_audit_store, get_config, load_alerts, load_meta, load_post_check_metrics, pipeline_ready
from components.ui import COLORS, footnote, kpi, money, no_data_message, section, setup_page

from src.outcome_verify import (
    POST_CHECK_DAYS,
    RECURRENCE_DAYS,
    enrich_audit_outcomes,
    find_recurrences,
    summarize_post_check_signals,
)
from src.revenue_estimation import summarize_verified_impact

user = require_authentication()
require_page(user, "savings_calculator")

if not pipeline_ready():
    setup_page("Savings Calculator")
    no_data_message()
    st.stop()

render_no_store_access_gate(user, page_title="Savings Calculator")

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
alerts = filter_stores_frame(alerts, user)
cur, rev = cfg["revenue"]["currency"], cfg["revenue"]
k = int(meta["top_k"])
setup_page(
    "Savings Calculator",
    "What could we save (planning estimate), and what have we actually verified from shelf counts?",
    meta,
)

tab_plan, tab_verified = st.tabs(["1. Planning estimate", "2. Verified impact"])

# ---- shared presets (planning tab only) -----------------------------------------------------------
BRIEF = {
    "pairs": 20000,
    "stores": 25,
    "rate": 3.0,
    "ep_len": 21.0,
    "caught_len": 21.0,
    "recall": 60.0,
    "det_day": 4.0,
    "units": 1.5,
    "price": 250.0,
    "margin": 25.0,
    "minutes": 2.0,
    "wage": 150.0,
}
SRC_BRIEF = {key: "brief placeholder" for key in BRIEF}
BRIEF_LABEL = "Brief example (placeholders)"

summary = meta.get("data_summary") or {}
series = int(summary.get("series") or BRIEF["pairs"])
n_stores = int(summary.get("stores") or BRIEF["stores"])
test = alerts[alerts["split"] == "test"] if "split" in alerts.columns else alerts
units = float(test["base_rate"].mean()) if len(test) and "base_rate" in test.columns else BRIEF["units"]
if len(test) and units > 0 and "unit_price" in test.columns:
    price = float((test["base_rate"] * test["unit_price"]).mean() / units)
else:
    price = BRIEF["price"]

run_preset = {
    "pairs": series,
    "stores": n_stores,
    "rate": BRIEF["rate"],
    "ep_len": BRIEF["ep_len"],
    "caught_len": BRIEF["caught_len"],
    "recall": BRIEF["recall"],
    "det_day": BRIEF["det_day"],
    "units": round(units, 2),
    "price": round(price, 0),
    "margin": BRIEF["margin"],
    "minutes": float(rev["inspection_minutes"]),
    "wage": float(rev["staff_cost_per_hour"]),
}
src_run = {
    "pairs": "this run · SKU–store series",
    "stores": "this run · store master",
    "rate": "brief assumption (~3%)",
    "ep_len": "brief assumption",
    "caught_len": "brief assumption",
    "recall": "brief assumption",
    "det_day": "brief assumption",
    "units": "this run · flagged items",
    "price": "this run · flagged items",
    "margin": "assumption",
    "minutes": "config",
    "wage": "config",
}
RUN_LABEL = "From this pipeline run"

ev = meta.get("evaluation", {})
prim = meta["primary_detector"]
res = ev.get("results", {}).get(prim, {}) if ev.get("available") else {}
measured, src_measured, measured_label = None, {}, ""
if res.get("episode_length_mean_days") is not None:
    tag = "measured on synthetic data" if meta.get("synthetic") else "measured on labelled evaluation"
    test_days = max((pd.Timestamp(meta["splits"]["test_end"]) - pd.Timestamp(meta["splits"]["val_end"])).days, 1)
    measured = {
        **run_preset,
        "rate": round(100 * res["positive_rows"] / (series * test_days), 2),
        "ep_len": round(res["episode_length_mean_days"], 1),
        "caught_len": round(res["detected_episode_length_mean_days"], 1),
        "recall": round(100 * res["event_recall"], 1),
        "det_day": round(res["detection_day_mean"], 1),
    }
    src_measured = {
        **src_run,
        "rate": tag,
        "ep_len": tag,
        "caught_len": tag,
        "recall": f"{tag} ({prim})",
        "det_day": f"{tag} ({prim})",
    }
    measured_label = (
        "Measured on this dataset (synthetic)" if meta.get("synthetic") else "Measured on labelled evaluation"
    )

presets = {RUN_LABEL: (run_preset, src_run), BRIEF_LABEL: (BRIEF, SRC_BRIEF)}
if measured:
    presets = {measured_label: (measured, src_measured), **presets}
SLIDE = BRIEF


def _load_preset() -> None:
    choice = st.session_state.get("sv_preset")
    if choice not in presets:
        choice = st.session_state.get("sv_preset_last", next(iter(presets)))
        st.session_state["sv_preset"] = choice
    st.session_state["sv_preset_last"] = choice
    for key, val in presets[choice][0].items():
        st.session_state[f"sv_{key}"] = val


def compute(x: dict, recall_pct: float | None = None) -> dict:
    r = (x["recall"] if recall_pct is None else recall_pct) / 100
    phantom_days = x["pairs"] * 365 * x["rate"] / 100
    episodes = phantom_days / x["ep_len"]
    caught = episodes * r
    saved_days = caught * max(x["caught_len"] - x["det_day"], 0.0)
    gross = saved_days * x["units"] * x["price"] * x["margin"] / 100
    checks = x["stores"] * k * 365
    cost = checks * x["minutes"] / 60 * x["wage"]
    return {
        "phantom_days": phantom_days,
        "episodes": episodes,
        "caught": caught,
        "saved_days": saved_days,
        "gross": gross,
        "checks": checks,
        "cost": cost,
        "net": gross - cost,
    }


FIELDS = [
    ("Chain", [("Product-store pairs", "pairs", 1000, "%d", 0, None), ("Stores", "stores", 1, "%d", 1, None)]),
    (
        "Phantom pattern",
        [
            ("Phantom share of days (%)", "rate", 0.1, "%.2f", 0.0, 100.0),
            ("Average episode length (days)", "ep_len", 0.5, "%.1f", 1.0, None),
        ],
    ),
    (
        "Detector",
        [
            ("Episodes caught (%)", "recall", 1.0, "%.1f", 0.0, 100.0),
            ("Flagged on day", "det_day", 0.5, "%.1f", 1.0, None),
            ("Length of caught episodes (days)", "caught_len", 0.5, "%.1f", 1.0, None),
        ],
    ),
    (
        "Item value",
        [
            ("Units sold per day", "units", 0.1, "%.2f", 0.0, None),
            ("Selling price (\u20b9)", "price", 10.0, "%.0f", 0.0, None),
            ("Gross margin (%)", "margin", 1.0, "%.0f", 0.0, 100.0),
        ],
    ),
    (
        "Checking effort",
        [
            ("Minutes per check", "minutes", 0.5, "%.1f", 0.0, None),
            ("Staff cost per hour (\u20b9)", "wage", 10.0, "%.0f", 0.0, None),
        ],
    ),
]


with tab_plan:
    st.caption(
        "This tab is a **what-if calculator**. Every rupee comes from the assumptions on the left — "
        "not from confirmed shelf counts. Catch rate and recovery are editable hypotheses."
    )
    if st.session_state.get("sv_preset") not in presets:
        st.session_state["sv_preset"] = next(iter(presets))
        _load_preset()
    base, sources = presets[st.session_state["sv_preset"]]
    edited = {key for key in SLIDE if float(st.session_state.get(f"sv_{key}", base[key])) != float(base[key])}

    with st.container(key="filters"):
        c1, c2, c3 = st.columns([3.2, 1.6, 0.8], vertical_alignment="center")
        c1.segmented_control("Starting values", list(presets), key="sv_preset", on_change=_load_preset)
        if edited:
            c2.markdown(
                f'<span class="pg-chip warn">{len(edited)} value{"s" if len(edited) > 1 else ""} edited</span>',
                unsafe_allow_html=True,
            )
        else:
            c2.markdown('<span class="pg-chip brand">Using preset values</span>', unsafe_allow_html=True)
        c3.button("Reset", icon=":material/restart_alt:", on_click=_load_preset, disabled=not edited, width="stretch")

    left, right = st.columns([1, 1.6], gap="medium")
    with left, st.container(key="card_inputs"):
        section("Assumptions", "edit any value · all results below update from these")
        for gi, (group, fields) in enumerate(FIELDS):
            st.markdown(f'<div class="pg-group{" first" if gi == 0 else ""}">{group}</div>', unsafe_allow_html=True)
            for label, key, step, fmt, minv, maxv in fields:
                a, b = st.columns([1.5, 1], vertical_alignment="center")
                src = f"edited (preset {base[key]:g})" if key in edited else sources.get(key, "")
                a.markdown(
                    f'<div class="pg-field"><div class="l">{html.escape(label)}</div>'
                    f'<div class="s{" edited" if key in edited else ""}">{html.escape(src)}</div></div>',
                    unsafe_allow_html=True,
                )
                b.number_input(
                    label,
                    key=f"sv_{key}",
                    step=step,
                    format=fmt,
                    min_value=minv,
                    max_value=maxv,
                    label_visibility="collapsed",
                )

    v = {key: float(st.session_state[f"sv_{key}"]) for key in SLIDE}
    out = compute(v)
    ret = out["gross"] / out["cost"] if out["cost"] > 0 else None
    gross_per_pct = out["gross"] / v["recall"] if v["recall"] > 0 else 0.0
    breakeven = out["cost"] / gross_per_pct if gross_per_pct > 0 else None
    peak = max(abs(out["gross"]), abs(out["net"]), abs(out["cost"]), 1.0)
    scale, unit = (1e7, " Cr") if peak >= 1e7 else (1e5, " L") if peak >= 1e5 else (1.0, "")
    axis_money = dict(tickprefix="\u20b9", ticksuffix=unit, separatethousands=True)

    with right:
        c = st.columns(4)
        kpi(c[0], "Phantom days / year", f"{out['phantom_days']:,.0f}", f"{out['episodes']:,.0f} episodes · assumed")
        kpi(
            c[1],
            "Caught early (assumed)",
            f"{out['caught']:,.0f}",
            f"{v['recall']:.0f}% of episodes, day {v['det_day']:.1f}",
        )
        kpi(
            c[2],
            "Estimated margin protected",
            money(out["gross"], cur),
            f"{out['saved_days']:,.0f} sales-days · not verified",
        )
        kpi(
            c[3],
            "Potential net benefit",
            money(out["net"], cur),
            f"after {money(out['cost'], cur)} checking cost · estimate only",
            accent_ok=True,
        )
        st.write("")
        with st.container(key="card_bridge"):
            section("Where the estimated margin goes", "assumption arithmetic only")
            fig = go.Figure(
                go.Waterfall(
                    orientation="v",
                    measure=["absolute", "relative", "total"],
                    x=["Est. margin protected", "Checking cost", "Potential net"],
                    y=[out["gross"] / scale, -out["cost"] / scale, out["net"] / scale],
                    text=[money(out["gross"], cur), money(-out["cost"], cur), money(out["net"], cur)],
                    textposition="outside",
                    connector={"line": {"color": "#CBD5E1", "width": 1}},
                    increasing={"marker": {"color": COLORS["blue"]}},
                    decreasing={"marker": {"color": COLORS["amber"]}},
                    totals={"marker": {"color": COLORS["green"] if out["net"] >= 0 else COLORS["red"]}},
                    hovertemplate="%{x}<br>%{text}<extra></extra>",
                )
            )
            fig.update_layout(
                height=300,
                showlegend=False,
                margin=dict(t=28, b=8, l=8, r=8),
                yaxis=axis_money,
                xaxis=dict(tickfont=dict(size=12)),
            )
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption(
                f"Of {money(out['gross'], cur)} **estimated** margin protected, checking takes "
                f"**{money(out['cost'], cur)}** and **{money(out['net'], cur)}** remains as potential net benefit."
            )
        st.write("")
        with st.container(key="card_sens"):
            be_text = (
                f"break-even at {breakeven:.0f}% caught"
                if breakeven is not None and breakeven <= 100
                else "no break-even below 100%"
                if breakeven is not None
                else ""
            )
            section("If catch rate changes", be_text)
            grid = np.arange(0, 101, 5)
            nets = [compute(v, g)["net"] for g in grid]
            f2 = go.Figure()
            f2.add_scatter(
                x=grid,
                y=[n / scale for n in nets],
                mode="lines",
                line=dict(color=COLORS["blue"], width=2.5),
                name="Potential net",
                fill="tozeroy",
                fillcolor="rgba(37,99,235,0.08)",
                text=[money(n, cur) for n in nets],
                hovertemplate="%{x}% caught<br>%{text}<extra></extra>",
            )
            f2.add_scatter(
                x=[v["recall"]],
                y=[out["net"] / scale],
                mode="markers",
                marker=dict(size=13, color=COLORS["blue"], line=dict(width=2, color="white")),
                name="Current input",
                text=[money(out["net"], cur)],
                hovertemplate="current: %{x:.1f}% caught<br>%{text}<extra></extra>",
            )
            f2.add_vline(x=v["recall"], line_dash="dot", line_color=COLORS["blue"], opacity=0.5)
            f2.add_hline(y=0, line_color="#CBD5E1")
            f2.update_layout(
                height=280,
                xaxis=dict(title="Episodes caught (%)", ticksuffix="%", range=[0, 100]),
                yaxis=axis_money,
                showlegend=False,
                margin=dict(t=28, b=4),
            )
            st.plotly_chart(f2, width="stretch", config={"displayModeBar": False})

    st.write("")
    with st.container(key="card_math"):
        section("Formula (planning)", "every step uses the assumptions above")
        rows = [
            ("Phantom days a year", f"{v['pairs']:,.0f} pairs × 365 × {v['rate']:.2f}%", f"{out['phantom_days']:,.0f}"),
            ("Episodes", f"phantom days ÷ {v['ep_len']:.1f} days", f"{out['episodes']:,.0f}"),
            ("Caught early", f"episodes × {v['recall']:.1f}%", f"{out['caught']:,.0f}"),
            (
                "Sales-days saved",
                f"caught × ({v['caught_len']:.1f} − {v['det_day']:.1f}) days",
                f"{out['saved_days']:,.0f}",
            ),
            (
                "Est. margin protected",
                f"sales-days × {v['units']:.2f} units × \u20b9{v['price']:,.0f} × {v['margin']:.0f}%",
                money(out["gross"], cur),
            ),
            (
                "Checking cost",
                f"{v['stores']:,.0f} stores × {k} checks × 365 × {v['minutes']:.1f} min × \u20b9{v['wage']:,.0f}/h",
                money(out["cost"], cur),
            ),
            ("Potential net benefit", "est. margin − checking cost", money(out["net"], cur)),
        ]
        body = "".join(
            f'<tr class="{"total" if i == len(rows) else ""}"><td class="n">{i}</td>'
            f'<td><b>{html.escape(a)}</b></td><td class="f">{html.escape(b)}</td>'
            f'<td class="v">{html.escape(c_)}</td></tr>'
            for i, (a, b, c_) in enumerate(rows, 1)
        )
        st.markdown(f'<table class="pg-calc">{body}</table>', unsafe_allow_html=True)
        st.caption(
            "Verified shelf-count gaps appear only on tab **2. Verified impact**. "
            "They are never added into this planning total."
        )

with tab_verified:
    st.caption(
        "Only Physical Inspection rows with a **saved shelf or corrected count** contribute to ₹. "
        "Missing counts are skipped (never treated as zero). Post-check sales signals below are separate — "
        "not annualised and not mixed into the planning estimate."
    )
    audits = get_audit_store().latest_per_alert()
    verified = summarize_verified_impact(audits, alerts)
    if not verified.get("available"):
        with st.container(key="card_verified_empty"):
            section("No verified ₹ yet", verified.get("reason", ""))
            c1, c2, c3 = st.columns(3)
            kpi(c1, "Audits on file", f"{verified.get('n_audits', 0)}")
            kpi(
                c2,
                "Confirmed outcomes",
                f"{verified.get('n_confirmed_outcome', 0)}",
                "empty shelf / damaged — still need a count for ₹",
            )
            kpi(c3, "Follow-up open", f"{verified.get('follow_up_needed', 0)}")
            st.info(
                "Open **Physical Inspection**, choose an outcome, enter units on shelf (or corrected stock), "
                "and save. Then return here."
            )
    else:
        with st.container(key="card_verified"):
            section("Verified gap from counted inspections", "system stock − counted units × price")
            c1, c2, c3, c4 = st.columns(4)
            kpi(c1, "Items with a count", f"{verified['n_with_count']}", f"of {verified['n_audits']} latest audits")
            kpi(
                c2,
                "Confirmed gap ₹",
                money(verified["confirmed_gap_total"], cur),
                "sum of priced gaps · not annual",
                accent=True,
            )
            kpi(c3, "Confirmed outcomes", f"{verified['n_confirmed_outcome']}", "phantom / damaged labels in log")
            kpi(c4, "Follow-up still open", f"{verified['follow_up_needed']}")
            frame = pd.DataFrame(verified["rows"])
            show = [
                c
                for c in (
                    "alert_date",
                    "store_id",
                    "sku_id",
                    "product_name",
                    "outcome",
                    "action_taken",
                    "follow_up_needed",
                    "confirmed_gap",
                )
                if c in frame.columns
            ]
            st.dataframe(
                frame[show].rename(columns={"confirmed_gap": "Gap ₹", "follow_up_needed": "Follow-up"}),
                hide_index=True,
                width="stretch",
                column_config={"Gap ₹": st.column_config.NumberColumn(format="\u20b9%.0f")},
            )
            st.caption(verified["note"])

    # Phase C4 — post-check sales signals (units only; never invented ₹ recovery).
    st.write("")
    with st.container(key="card_post_check"):
        section(
            "Post-check sales signals",
            f"{POST_CHECK_DAYS}d after each audit · observed sales vs expected · not recovered ₹",
        )
        all_audits = get_audit_store().all()
        if all_audits is None or len(all_audits) == 0:
            st.info("No inspections yet — save a Physical Inspection to unlock post-check signals.")
        else:
            latest = get_audit_store().latest_per_alert()
            post = load_post_check_metrics(latest, window_days=POST_CHECK_DAYS)
            recur_frame = find_recurrences(all_audits, alerts, within_days=RECURRENCE_DAYS)
            recur_keys = (
                set(zip(recur_frame["store_id"], recur_frame["sku_id"], strict=False)) if len(recur_frame) else set()
            )
            enriched = enrich_audit_outcomes(latest, post, recurred_keys=recur_keys)
            signals = summarize_post_check_signals(enriched)
            c1, c2, c3, c4 = st.columns(4)
            kpi(c1, "Sales recovering?", f"{signals['n_recovering']}", "soft · ≥70% of expected on observed days")
            kpi(c2, "Still quiet", f"{signals['n_quiet']}", "soft · <50% of expected")
            kpi(c3, "Insufficient data", f"{signals['n_insufficient']}", "missing sales or tiny expected")
            kpi(
                c4,
                "Recheck due",
                f"{signals['n_recheck']}",
                f"follow-up flag or top-20 recurrence within {RECURRENCE_DAYS}d",
            )
            show = [
                c
                for c in (
                    "alert_date",
                    "store_id",
                    "sku_id",
                    "outcome",
                    "label",
                    "actual_units",
                    "expected_units",
                    "n_observed",
                    "n_missing",
                    "on_hand_end",
                    "evidence",
                )
                if c in enriched.columns
            ]
            st.dataframe(
                enriched[show].rename(
                    columns={
                        "label": "Signal",
                        "actual_units": "Sold (obs)",
                        "expected_units": "Expected (obs)",
                        "n_observed": "Obs days",
                        "n_missing": "Missing days",
                        "on_hand_end": "Stock end",
                        "evidence": "Evidence",
                    }
                ),
                hide_index=True,
                width="stretch",
                height=280,
            )
            if len(recur_frame):
                st.caption(
                    f"Recurrence list ({len(recur_frame)}): confirmed phantom then back on top-20 within "
                    f"{RECURRENCE_DAYS} days — count only, not a new detector."
                )
                st.dataframe(recur_frame, hide_index=True, width="stretch", height=160)
            st.caption(signals["note"])

footnote(
    meta,
    "Planning tab: estimates of margin on sales that might be lost, not recovered revenue. "
    "Verified tab: priced gaps from inspections with counts only, plus soft post-check sales signals. "
    "Checking cost in planning assumes every daily check slot is used.",
)
