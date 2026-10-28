from __future__ import annotations

import html

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from components.data import get_config, load_alerts, load_meta, pipeline_ready
from components.ui import COLORS, footnote, kpi, money, no_data_message, section, setup_page

if not pipeline_ready():
    setup_page("Savings Calculator")
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur, rev = cfg["revenue"]["currency"], cfg["revenue"]
k = int(meta["top_k"])
setup_page(
    "Savings Calculator",
    "Annual estimate of margin protected when phantoms are found early across the chain’s stores. "
    "Every figure comes from the assumptions on the left — not from another marketplace or platform.",
    meta,
)
st.caption(
    "Demand differs by store (see SKU Investigation). This page scales that pattern to a full year and "
    "subtracts the cost of the daily checks. It is not a Flipkart-style product recommender."
)

# ---- presets -------------------------------------------------------------------------------------------
SLIDE = {"pairs": 20000, "stores": 25, "rate": 3.0, "ep_len": 21.0, "caught_len": 21.0, "recall": 60.0,
         "det_day": 4.0, "units": 1.5, "price": 250.0, "margin": 25.0, "minutes": 2.0, "wage": 150.0}
SRC_SLIDE = {key: "slide 7 placeholder" for key in SLIDE}

measured, src_measured = None, {}
ev = meta.get("evaluation", {})
prim = meta["primary_detector"]
res = ev.get("results", {}).get(prim, {}) if ev.get("available") else {}
if res.get("episode_length_mean_days") is not None:
    tag = "measured on synthetic data" if meta.get("synthetic") else "measured on hidden-label test"
    series = meta["data_summary"]["series"]
    test_days = (pd.Timestamp(meta["splits"]["test_end"]) - pd.Timestamp(meta["splits"]["val_end"])).days
    test = alerts[alerts["split"] == "test"]
    units = float(test["base_rate"].mean()) if len(test) else SLIDE["units"]
    price = float((test["base_rate"] * test["unit_price"]).mean() / units) if len(test) and units > 0 else SLIDE["price"]
    measured = {
        "pairs": SLIDE["pairs"], "stores": SLIDE["stores"],
        "rate": round(100 * res["positive_rows"] / (series * test_days), 2),
        "ep_len": round(res["episode_length_mean_days"], 1),
        "caught_len": round(res["detected_episode_length_mean_days"], 1),
        "recall": round(100 * res["event_recall"], 1),
        "det_day": round(res["detection_day_mean"], 1),
        "units": round(units, 2), "price": round(price, 0),
        "margin": SLIDE["margin"], "minutes": float(rev["inspection_minutes"]), "wage": float(rev["staff_cost_per_hour"]),
    }
    src_measured = {"pairs": "problem statement (800 x 25)", "stores": "problem statement",
                    "rate": tag, "ep_len": tag, "caught_len": tag, "recall": f"{tag} ({prim})",
                    "det_day": f"{tag} ({prim})", "units": "typical flagged item (data)",
                    "price": "typical flagged item (data)", "margin": "assumption",
                    "minutes": "config assumption", "wage": "config assumption"}

SLIDE_LABEL = "Slide 7 example (placeholders)"
presets = {SLIDE_LABEL: (SLIDE, SRC_SLIDE)}
if measured:
    label = "Measured on this dataset (synthetic)" if meta.get("synthetic") else "Measured on this dataset"
    presets = {label: (measured, src_measured), **presets}


def _load_preset() -> None:
    choice = st.session_state.get("sv_preset")
    if choice not in presets:                       # segmented control was clicked off: keep the last preset
        choice = st.session_state.get("sv_preset_last", next(iter(presets)))
        st.session_state["sv_preset"] = choice
    st.session_state["sv_preset_last"] = choice
    for key, val in presets[choice][0].items():
        st.session_state[f"sv_{key}"] = val


if st.session_state.get("sv_preset") not in presets:
    st.session_state["sv_preset"] = next(iter(presets))
    _load_preset()
base, sources = presets[st.session_state["sv_preset"]]
edited = {key for key in SLIDE if float(st.session_state.get(f"sv_{key}", base[key])) != float(base[key])}

# ---- preset bar ----------------------------------------------------------------------------------------
with st.container(key="filters"):
    c1, c2, c3 = st.columns([3.2, 1.6, 0.8], vertical_alignment="center")
    c1.segmented_control("Starting values", list(presets), key="sv_preset", on_change=_load_preset)
    if edited:
        c2.markdown(f'<span class="pg-chip warn">{len(edited)} value{"s" if len(edited) > 1 else ""} edited</span>',
                    unsafe_allow_html=True)
    else:
        c2.markdown('<span class="pg-chip brand">Using preset values</span>', unsafe_allow_html=True)
    c3.button("Reset", icon=":material/restart_alt:", on_click=_load_preset, disabled=not edited, width="stretch")


def compute(x: dict, recall_pct: float | None = None) -> dict:
    r = (x["recall"] if recall_pct is None else recall_pct) / 100
    phantom_days = x["pairs"] * 365 * x["rate"] / 100
    episodes = phantom_days / x["ep_len"]
    caught = episodes * r
    saved_days = caught * max(x["caught_len"] - x["det_day"], 0.0)
    gross = saved_days * x["units"] * x["price"] * x["margin"] / 100
    checks = x["stores"] * k * 365
    cost = checks * x["minutes"] / 60 * x["wage"]
    return {"phantom_days": phantom_days, "episodes": episodes, "caught": caught, "saved_days": saved_days,
            "gross": gross, "checks": checks, "cost": cost, "net": gross - cost}


FIELDS = [
    ("Chain", [("Product-store pairs", "pairs", 1000, "%d", 0, None),
               ("Stores", "stores", 1, "%d", 1, None)]),
    ("Phantom pattern", [("Phantom share of days (%)", "rate", 0.1, "%.2f", 0.0, 100.0),
                         ("Average episode length (days)", "ep_len", 0.5, "%.1f", 1.0, None)]),
    ("Detector", [("Episodes caught (%)", "recall", 1.0, "%.1f", 0.0, 100.0),
                  ("Flagged on day", "det_day", 0.5, "%.1f", 1.0, None),
                  ("Length of caught episodes (days)", "caught_len", 0.5, "%.1f", 1.0, None)]),
    ("Item value", [("Units sold per day", "units", 0.1, "%.2f", 0.0, None),
                    ("Selling price (\u20b9)", "price", 10.0, "%.0f", 0.0, None),
                    ("Gross margin (%)", "margin", 1.0, "%.0f", 0.0, 100.0)]),
    ("Checking effort", [("Minutes per check", "minutes", 0.5, "%.1f", 0.0, None),
                         ("Staff cost per hour (\u20b9)", "wage", 10.0, "%.0f", 0.0, None)]),
]

left, right = st.columns([1, 1.6], gap="medium")
with left, st.container(key="card_inputs"):
    section("Assumptions", "edit any value")
    for gi, (group, fields) in enumerate(FIELDS):
        st.markdown(f'<div class="pg-group{" first" if gi == 0 else ""}">{group}</div>', unsafe_allow_html=True)
        for label, key, step, fmt, minv, maxv in fields:
            a, b = st.columns([1.5, 1], vertical_alignment="center")
            src = f"edited (preset {base[key]:g})" if key in edited else sources.get(key, "")
            a.markdown(f'<div class="pg-field"><div class="l">{html.escape(label)}</div>'
                       f'<div class="s{" edited" if key in edited else ""}">{html.escape(src)}</div></div>',
                       unsafe_allow_html=True)
            b.number_input(label, key=f"sv_{key}", step=step, format=fmt, min_value=minv, max_value=maxv,
                           label_visibility="collapsed")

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
    kpi(c[0], "Phantom days a year", f"{out['phantom_days']:,.0f}", f"{out['episodes']:,.0f} episodes")
    kpi(c[1], "Caught early", f"{out['caught']:,.0f}", f"{v['recall']:.0f}% of episodes, day {v['det_day']:.1f}")
    kpi(c[2], "Margin protected", money(out["gross"], cur), f"{out['saved_days']:,.0f} sales-days saved")
    kpi(c[3], "Net saving a year", money(out["net"], cur),
        f"after {money(out['cost'], cur)} checking" + (f"<br>{ret:.1f}× the checking cost" if ret else ""), accent=True)
    st.write("")
    with st.container(key="card_bridge"):
        section("Where the margin goes", "Money flow across the chain — not a marketplace chart")
        gross = max(float(out["gross"]), 1.0)
        spent = max(float(out["cost"]), 0.0)
        to_cost = min(spent, gross)
        to_net = max(gross - to_cost, 0.0)
        # Sankey: one rupee pool splits into checking cost vs net saving. No Play button.
        fig = go.Figure(go.Sankey(
            arrangement="snap",
            node=dict(
                pad=18, thickness=16,
                label=["Margin on sales saved", "Checking cost", "Net saving kept"],
                color=[COLORS["blue"], COLORS["amber"],
                       COLORS["green"] if out["net"] >= 0 else COLORS["red"]],
                hovertemplate="%{label}<extra></extra>",
            ),
            link=dict(
                source=[0, 0], target=[1, 2],
                value=[max(to_cost / scale, 1e-9), max(to_net / scale, 1e-9)],
                color=["rgba(202,138,4,0.35)", "rgba(16,185,129,0.35)"],
                customdata=[money(to_cost, cur), money(out["net"], cur)],
                hovertemplate="%{customdata} · %{target.label}<extra></extra>",
            ),
        ))
        fig.update_layout(height=300, margin=dict(t=12, b=12, l=8, r=8))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        st.caption(
            f"Of {money(out['gross'], cur)} margin protected, checking takes "
            f"**{money(out['cost'], cur)}** and **{money(out['net'], cur)}** remains as net saving. "
            f"The arithmetic is the same as before — only the picture changed."
        )
    st.write("")
    with st.container(key="card_sens"):
        be_text = (f"break-even at {breakeven:.0f}% caught" if breakeven is not None and breakeven <= 100
                   else "no break-even below 100%" if breakeven is not None else "")
        section("If the detector catches fewer or more episodes", be_text)
        grid = np.arange(0, 101, 5)
        nets = [compute(v, g)["net"] for g in grid]
        f2 = go.Figure()
        f2.add_scatter(x=grid, y=[n / scale for n in nets], mode="lines", line=dict(color=COLORS["blue"], width=2.5),
                       name="Net saving", fill="tozeroy", fillcolor="rgba(37,99,235,0.08)",
                       text=[money(n, cur) for n in nets], hovertemplate="%{x}% caught<br>%{text}<extra></extra>")
        marks = [40, 60, 80]
        f2.add_scatter(x=marks, y=[compute(v, m)["net"] / scale for m in marks], mode="markers+text",
                       text=[money(compute(v, m)["net"], cur) for m in marks],
                       textposition=["top center", "bottom center", "top center"],
                       marker=dict(size=9, color=COLORS["sky"]), name="40 / 60 / 80%", hoverinfo="skip")
        f2.add_scatter(x=[v["recall"]], y=[out["net"] / scale], mode="markers", marker=dict(size=13, color=COLORS["blue"],
                       line=dict(width=2, color="white")), name="Current input", text=[money(out["net"], cur)],
                       hovertemplate="current: %{x:.1f}% caught<br>%{text}<extra></extra>")
        f2.add_vline(x=v["recall"], line_dash="dot", line_color=COLORS["blue"], opacity=0.5)
        f2.add_hline(y=0, line_color="#CBD5E1")
        f2.update_layout(height=290, xaxis=dict(title="Episodes caught (%)", ticksuffix="%", range=[0, 100]),
                         yaxis=axis_money, showlegend=False, margin=dict(t=28, b=4))
        st.plotly_chart(f2, width="stretch", config={"displayModeBar": False})

st.write("")
with st.container(key="card_math"):
    section("How it is calculated", "every step uses the assumptions above")
    rows = [
        ("Phantom days a year", f"{v['pairs']:,.0f} pairs × 365 × {v['rate']:.2f}%", f"{out['phantom_days']:,.0f}"),
        ("Episodes", f"phantom days ÷ {v['ep_len']:.1f} days", f"{out['episodes']:,.0f}"),
        ("Caught early", f"episodes × {v['recall']:.1f}%", f"{out['caught']:,.0f}"),
        ("Sales-days saved", f"caught × ({v['caught_len']:.1f} − {v['det_day']:.1f}) days", f"{out['saved_days']:,.0f}"),
        ("Margin on sales saved", f"sales-days × {v['units']:.2f} units × \u20b9{v['price']:,.0f} × {v['margin']:.0f}%",
         money(out["gross"], cur)),
        ("Checking cost", f"{v['stores']:,.0f} stores × {k} checks × 365 × {v['minutes']:.1f} min × \u20b9{v['wage']:,.0f}/h",
         money(out["cost"], cur)),
        ("Net saving", "margin − checking cost", money(out["net"], cur)),
    ]
    body = "".join(f'<tr class="{"total" if i == len(rows) else ""}"><td class="n">{i}</td>'
                   f'<td><b>{html.escape(a)}</b></td><td class="f">{html.escape(b)}</td>'
                   f'<td class="v">{html.escape(c_)}</td></tr>' for i, (a, b, c_) in enumerate(rows, 1))
    st.markdown(f'<table class="pg-calc">{body}</table>', unsafe_allow_html=True)
    if measured and st.session_state["sv_preset"] != SLIDE_LABEL:
        st.caption(f"With the measured inputs, sales-days saved per year match the benchmark's measured phantom days "
                   f"after the first flag ({res['phantom_days_after_first_flag']:,} in the {test_days}-day test "
                   f"period on {series:,} pairs), scaled to the chain size and a full year.")
    st.caption("A confirmed gap from a shelf count is shown on Physical Inspection for that item only. "
               "It is not added to this annual estimate.")

footnote(meta, "Checking cost assumes every one of the daily check slots is used. Savings are estimates of margin "
               "on sales that would otherwise be lost, not recovered or verified revenue. Measured inputs come "
               "from the synthetic benchmark and are not real-world results.")
