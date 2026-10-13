"""Shared styling and small UI helpers (dark theme)."""
from __future__ import annotations

import math

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# wIoT portal palette (https://my.wiot.app/)
COLORS = {"blue": "#2563EB", "sky": "#93C5FD", "teal": "#0EA5E9", "amber": "#CA8A04", "red": "#B91C1C",
          "green": "#10B981", "slate": "#94A3B8", "violet": "#4F46E5", "navy": "#1D4ED8"}
DETECTOR_COLORS = {"rule": COLORS["slate"], "statistical": COLORS["teal"], "supervised": COLORS["violet"],
                   "hybrid": COLORS["blue"]}
SEQ_BLUE = ["#EFF6FF", "#93C5FD", "#2563EB"]
SEQ_RISK = ["#DBEAFE", "#F59E0B", "#B91C1C"]

PALETTES = {
    "light": {"surface": "#FFFFFF", "muted": "#F1F5F9", "border": "#E2E8F0", "text": "#0F172A",
              "text_muted": "#475569", "subtle": "#94A3B8", "brand": "#2563EB", "brand_soft": "#EFF6FF",
              "brand_soft_strong": "#DBEAFE", "warn_soft": "#FEF9C3", "warn": "#CA8A04",
              "shadow": "0 1px 2px #0b18300d", "shadow_md": "0 10px 24px #0b183014"},
    "dark": {"surface": "#111827", "muted": "#1F2937", "border": "#273244", "text": "#E5E7EB",
             "text_muted": "#9CA3AF", "subtle": "#6B7280", "brand": "#60A5FA", "brand_soft": "#172554",
             "brand_soft_strong": "#1E3A8A", "warn_soft": "#422006", "warn": "#FACC15",
             "shadow": "none", "shadow_md": "none"},
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], .stMarkdown, p, label, input, textarea,
button, [data-testid="stMetricValue"] {font-family: "Inter", ui-sans-serif, system-ui, sans-serif;}
h1, h2, h3, h4 {font-family: "Plus Jakarta Sans", "Inter", sans-serif !important; letter-spacing: -0.01em;}
h1 {color: {text} !important; font-weight: 800 !important;}
.block-container {padding-top: 1.6rem; padding-bottom: 2rem; max-width: 1480px;}
[data-testid="stSidebar"] {border-right: 1px solid {border};}
[data-testid="stHeader"] {background: transparent;}
.pg-card {background: {surface}; border: 1px solid {border}; border-radius: 12px; box-shadow: {shadow};
          padding: 16px; height: 100%; transition: box-shadow .16s ease, border-color .16s ease;}
.pg-card:hover {box-shadow: {shadow_md}; border-color: {brand_soft_strong};}
.pg-card .label {color: {text_muted}; font-size: 0.78rem; font-weight: 600; letter-spacing: .02em;}
.pg-card .value {color: {text}; font-family: "Plus Jakarta Sans", "Inter", sans-serif; font-size: 1.7rem;
                 font-weight: 800; margin-top: 4px;}
.pg-card .sub {color: {subtle}; font-size: 0.80rem; margin-top: 2px;}
.pg-card .dot {display:inline-block; width:8px; height:8px; border-radius:50%; background:{brand}; margin-right:6px;}
.pg-banner {background: {warn_soft}; border: 1px solid {warn}55; color: {text}; border-radius: 12px;
            padding: 10px 14px; font-size: 0.86rem; margin-bottom: 14px;}
.pg-banner b {color: {warn};}
.pg-reason {background: {brand_soft}; border: 1px solid {brand_soft_strong}; border-left: 3px solid {brand};
            padding: 8px 12px; margin: 6px 0; border-radius: 8px; font-size: 0.9rem; color: {text};}
.pg-caveat {background: {warn_soft}; border: 1px solid {warn}44; border-left: 3px solid {warn};
            padding: 8px 12px; margin: 6px 0; border-radius: 8px; font-size: 0.9rem; color: {text};}
.pg-badge {display:inline-block; padding: 2px 10px; border-radius: 9999px; font-weight: 600; font-size: 0.8rem;}
[data-testid="stMetric"] {background: {surface}; border: 1px solid {border}; border-radius: 12px;
            padding: 12px 16px; box-shadow: {shadow};}
[data-testid="stMetricLabel"] {color: {text_muted};}
[data-testid="stMetricValue"] {font-family: "Plus Jakarta Sans", "Inter", sans-serif; font-weight: 800;}
[data-testid="stPlotlyChart"], [data-testid="stDataFrame"] {background: {surface}; border: 1px solid {border};
            border-radius: 12px; padding: 6px; box-shadow: {shadow};}
</style>
"""


def theme_type() -> str:
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def setup_page(title: str) -> None:
    pal = PALETTES[theme_type()]
    css = CSS
    for key, val in pal.items():
        css = css.replace("{" + key + "}", val)
    st.markdown(css, unsafe_allow_html=True)
    st.title(title)
    _plotly_theme()


def _plotly_theme() -> None:
    # Transparent backgrounds; Streamlit's chart theme supplies light/dark text and grid colours.
    tpl = go.layout.Template()
    tpl.layout.paper_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.plot_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.margin = dict(l=10, r=10, t=40, b=10)
    tpl.layout.colorway = [COLORS["blue"], COLORS["sky"], COLORS["amber"], COLORS["violet"], COLORS["red"],
                           COLORS["green"], COLORS["slate"]]
    pio.templates["phantomguard"] = tpl
    pio.templates.default = "plotly+phantomguard"


def synthetic_banner(meta: dict) -> None:
    if meta.get("synthetic"):
        st.markdown('<div class="pg-banner"><b>SYNTHETIC DATA</b> - generated locally for development. '
                    'All figures are synthetic benchmarks, not official challenge or real-world results.</div>',
                    unsafe_allow_html=True)


def kpi(col, label: str, value: str, sub: str = "") -> None:
    col.markdown(f'<div class="pg-card"><div class="label">{label}</div><div class="value">{value}</div>'
                 f'<div class="sub">{sub}</div></div>', unsafe_allow_html=True)


def money(x, currency: str = "INR") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    sym = "\u20b9" if currency == "INR" else currency + " "
    ax = abs(x)
    if currency == "INR" and ax >= 1e7:
        return f"{sym}{x / 1e7:.2f} Cr"
    if currency == "INR" and ax >= 1e5:
        return f"{sym}{x / 1e5:.2f} L"
    return f"{sym}{x:,.0f}"


def risk_color(r: float) -> str:
    if r >= 70:
        return COLORS["red"]
    if r >= 40:
        return COLORS["amber"]
    return COLORS["slate"]


def risk_badge(r: float) -> str:
    c = risk_color(r)
    return f'<span class="pg-badge" style="background:{c}22;color:{c};border:1px solid {c}66">{r:.0f}</span>'


def pct(x, nd: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{100 * x:.{nd}f}%"


def no_data_message() -> None:
    st.warning("No pipeline outputs found. Run:\n\n"
               "```\npython scripts/generate_synthetic.py\npython scripts/run_pipeline.py\n```")
