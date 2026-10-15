"""Shared styling and small UI helpers (wIoT-style light theme with a dark variant)."""
from __future__ import annotations

import html
import math
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# wIoT portal palette (https://my.wiot.app/)
COLORS = {"blue": "#2563EB", "sky": "#93C5FD", "teal": "#0EA5E9", "amber": "#CA8A04", "red": "#B91C1C",
          "green": "#10B981", "slate": "#94A3B8", "violet": "#4F46E5", "navy": "#1D4ED8"}
DETECTOR_COLORS = {"rule": COLORS["slate"], "statistical": COLORS["teal"], "supervised": COLORS["violet"],
                   "hybrid": COLORS["blue"], "random": "#CBD5E1"}
ASSETS = Path(__file__).resolve().parent.parent / "assets"
LOGO_PNG = ASSETS / "logo.png"
LOGO_SVG = " ".join((ASSETS / "logo.svg").read_text(encoding="utf-8").split()) if (ASSETS / "logo.svg").exists() else ""

SEQ_BLUE = ["#EFF6FF", "#93C5FD", "#2563EB"]
SEQ_RISK = ["#DBEAFE", "#F59E0B", "#B91C1C"]

PALETTES = {
    "light": {"surface": "#FFFFFF", "muted": "#F1F5F9", "border": "#E2E8F0", "text": "#0F172A",
              "text_muted": "#475569", "subtle": "#94A3B8", "brand": "#2563EB", "brand_soft": "#EFF6FF",
              "brand_soft_strong": "#DBEAFE", "warn_soft": "#FEF9C3", "warn": "#A16207",
              "danger_soft": "#FEE2E2", "danger": "#B91C1C", "ok_soft": "#D1FAE5", "ok": "#047857",
              "shadow": "0 1px 2px #0b18300d"},
    "dark": {"surface": "#111827", "muted": "#1F2937", "border": "#273244", "text": "#E5E7EB",
             "text_muted": "#9CA3AF", "subtle": "#6B7280", "brand": "#60A5FA", "brand_soft": "#172554",
             "brand_soft_strong": "#1E3A8A", "warn_soft": "#422006", "warn": "#FACC15",
             "danger_soft": "#450A0A", "danger": "#F87171", "ok_soft": "#064E3B", "ok": "#34D399",
             "shadow": "none"},
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], .stMarkdown, p, label, input, textarea,
button, [data-testid="stMetricValue"] {font-family: "Inter", ui-sans-serif, system-ui, sans-serif;}
h1, h2, h3, h4 {font-family: "Plus Jakarta Sans", "Inter", sans-serif !important; letter-spacing: -0.01em;}
.block-container {padding-top: 2.2rem; padding-bottom: 2rem; max-width: 1640px;}
[data-testid="stSidebar"] {border-right: 1px solid {border};}
[data-testid="stHeader"] {background: transparent;}
div[class*="st-key-card"] {background:{surface}; border:1px solid {border}; border-radius:12px;
                           box-shadow:{shadow}; padding:14px 16px 10px 16px;}
div[class*="st-key-filters"] {background:{surface}; border:1px solid {border}; border-radius:12px;
                              box-shadow:{shadow}; padding:10px 16px 2px 16px;}
[data-testid="stSidebar"] [data-testid="stDateInput"] label p {font-weight:600;}
.pg-brand {display:flex; align-items:center; gap:10px; margin: 2px 0 14px 0;}
.pg-logo {width:34px; height:34px; flex:0 0 34px; display:flex; align-items:center; justify-content:center;}
.pg-logo svg {width:34px; height:34px; display:block;}
.pg-brand .n {font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800; font-size:1.05rem; color:{text};}
.pg-brand .s {color:{subtle}; font-size:.74rem;}
.pg-side {color:{text_muted}; font-size:.78rem; line-height:1.6;}
.pg-side b {color:{text};}

/* page header */
.pg-head {display:flex; justify-content:space-between; align-items:flex-end; gap:16px; flex-wrap:wrap;
          padding-bottom: 14px; margin-bottom: 18px; border-bottom: 1px solid {border};}
.pg-eyebrow {color:{brand}; font-size:.72rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase;}
.pg-title {font-family:"Plus Jakarta Sans","Inter",sans-serif; color:{text}; font-size:1.65rem; font-weight:800;
           line-height:1.2; margin:2px 0 2px 0;}
.pg-sub {color:{text_muted}; font-size:.9rem;}
.pg-chips {display:flex; gap:8px; flex-wrap:wrap;}
.pg-chip {display:inline-flex; align-items:center; gap:6px; padding:4px 12px; border-radius:9999px;
          font-size:.78rem; font-weight:600; border:1px solid {border}; background:{surface}; color:{text_muted};}
.pg-chip.brand {background:{brand_soft}; border-color:{brand_soft_strong}; color:{brand};}
.pg-chip.warn {background:{warn_soft}; border-color:{warn}40; color:{warn};}

/* section titles inside cards */
.pg-sec {display:flex; justify-content:space-between; align-items:baseline; margin: 2px 0 6px 0;}
.pg-sec .t {color:{text}; font-weight:700; font-size:.98rem; font-family:"Plus Jakarta Sans","Inter",sans-serif;}
.pg-sec .c {color:{subtle}; font-size:.78rem;}

/* KPI cards */
.pg-card {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
          padding:14px 16px; height:100%;}
.pg-card .label {color:{text_muted}; font-size:.76rem; font-weight:600; text-transform:uppercase; letter-spacing:.04em;}
.pg-card .value {color:{text}; font-family:"Plus Jakarta Sans","Inter",sans-serif; font-size:1.6rem;
                 font-weight:800; margin-top:4px; line-height:1.15;}
.pg-card .sub {color:{subtle}; font-size:.78rem; margin-top:4px;}
.pg-card.accent {border-top:3px solid {brand};}

/* reasons */
.pg-why {display:flex; flex-direction:column; gap:3px; align-items:flex-start; padding:8px 0;
         border-bottom:1px dashed {border}; font-size:.86rem; color:{text}; line-height:1.45;}
.pg-why:last-child {border-bottom:none;}
.pg-tag {padding:1px 8px; border-radius:6px; font-size:.68rem; font-weight:700; letter-spacing:.03em;
         text-transform:uppercase; background:{brand_soft}; color:{brand}; border:1px solid {brand_soft_strong};}
.pg-tag.warn {background:{warn_soft}; color:{warn}; border-color:{warn}40;}
.pg-item-title {font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800; font-size:1.05rem; color:{text};}
.pg-item-meta {color:{text_muted}; font-size:.82rem; margin-top:2px;}
.pg-kv {display:grid; grid-template-columns: repeat(3, 1fr); gap:8px; margin:12px 0;}
.pg-kv div {background:{muted}; border-radius:8px; padding:8px 10px;}
.pg-kv span {display:block; color:{subtle}; font-size:.70rem; font-weight:600; text-transform:uppercase;}
.pg-kv b {color:{text}; font-size:.98rem;}
.pg-badge {display:inline-block; padding:2px 10px; border-radius:9999px; font-weight:700; font-size:.78rem;}
.pg-foot {color:{subtle}; font-size:.75rem; margin-top:22px; padding-top:10px; border-top:1px solid {border};}

[data-testid="stMetric"] {background:{surface}; border:1px solid {border}; border-radius:12px; padding:10px 14px;
                          box-shadow:{shadow};}
[data-testid="stMetricLabel"] {color:{text_muted};}
[data-testid="stMetricValue"] {font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800;}

/* assumption rows (label + source on the left, input on the right) */
.pg-group {color:{brand}; font-size:.7rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase;
           margin:10px 0 0 0; padding-top:8px; border-top:1px solid {border};}
.pg-group.first {border-top:none; padding-top:0; margin-top:2px;}
.pg-field .l {color:{text}; font-size:.86rem; font-weight:600; line-height:1.25;}
.pg-field .s {color:{subtle}; font-size:.72rem; margin-top:1px;}
.pg-field .s.edited {color:{warn}; font-weight:600;}
div[class*="st-key-card_inputs"] [data-testid="stVerticalBlock"] {gap:.3rem;}
div[class*="st-key-card_inputs"] [data-testid="stNumberInput"] input {text-align:right; font-weight:600;}
.pg-calc {width:100%; border-collapse:collapse; font-size:.85rem;}
.pg-calc td {padding:8px 10px; border-bottom:1px solid {border}; color:{text}; vertical-align:middle;}
.pg-calc td.n {width:28px; color:{subtle}; font-weight:700;}
.pg-calc td.f {color:{text_muted}; font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size:.8rem;}
.pg-calc td.v {text-align:right; font-weight:700; white-space:nowrap;}
.pg-calc tr.total td {border-bottom:none; background:{brand_soft}; color:{brand};}
.pg-calc tr.total td.f {color:{brand};}

/* motion: cards rise in once when mounted, lift slightly on hover */
@keyframes pgRise {from {opacity:0; transform:translateY(8px);} to {opacity:1; transform:none;}}
div[class*="st-key-card"], div[class*="st-key-filters"], .pg-card, .pg-head {animation: pgRise .38s ease-out both;}
div[class*="st-key-card"], .pg-card {transition: box-shadow .2s ease, border-color .2s ease, transform .2s ease;}
div[class*="st-key-card"]:hover, .pg-card:hover {border-color:{brand_soft_strong}; box-shadow:0 6px 20px #0b18301a;}
.pg-card:hover {transform: translateY(-2px);}
@media (prefers-reduced-motion: reduce) {
  div[class*="st-key-card"], div[class*="st-key-filters"], .pg-card, .pg-head {animation:none; transition:none;}
}
[data-testid="stAppDeployButton"] {display:none;}

/* sidebar: a 68px icon rail that opens on hover and pushes the page aside, so nothing is hidden behind it */
@media (min-width: 768px) {
  section[data-testid="stSidebar"] {position:fixed !important; top:0; left:0; bottom:0; height:100vh !important;
      width:68px !important; min-width:68px !important; max-width:68px !important; transform:none !important;
      margin-left:0 !important; z-index:999990; overflow:hidden; background:{surface};
      transition: width .24s cubic-bezier(.4,0,.2,1), min-width .24s cubic-bezier(.4,0,.2,1),
                  max-width .24s cubic-bezier(.4,0,.2,1);}
  section[data-testid="stSidebar"]:hover, section[data-testid="stSidebar"]:has(input:focus),
  body:has([data-baseweb="calendar"]) section[data-testid="stSidebar"] {
      width:264px !important; min-width:264px !important; max-width:264px !important;}
  section[data-testid="stSidebar"] > div:last-child,
  [data-testid="stSidebarCollapseButton"], [data-testid="stExpandSidebarButton"],
  [data-testid="stSidebarHeader"] {display:none !important;}
  section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {overflow-x:hidden; padding:0 !important;}
  section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding:18px 14px 40px 7px; width:264px;}
  section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] > div {padding:0 !important;}
  section[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {white-space:nowrap; padding-left:9px;}
  .pg-brand {white-space:nowrap;}
  .pg-rail-hide, .pg-brand > div:last-child,
  section[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] > span:last-child,
  section[data-testid="stSidebar"] hr, section[data-testid="stSidebar"] [data-testid="stDateInput"],
  section[data-testid="stSidebar"] [data-testid="stCaptionContainer"], .pg-side {
      opacity:0; transition: opacity .12s ease;}
  section[data-testid="stSidebar"]:hover :is(.pg-rail-hide, .pg-brand > div:last-child, hr, .pg-side,
      [data-testid="stPageLink-NavLink"] > span:last-child, [data-testid="stDateInput"], [data-testid="stCaptionContainer"]),
  section[data-testid="stSidebar"]:has(input:focus) :is(.pg-brand > div:last-child, [data-testid="stDateInput"], .pg-side,
      hr, [data-testid="stPageLink-NavLink"] > span:last-child, [data-testid="stCaptionContainer"]),
  body:has([data-baseweb="calendar"]) section[data-testid="stSidebar"] [data-testid="stDateInput"] {
      opacity:1; transition: opacity .18s ease .08s;}
  section[data-testid="stMain"] {padding-left:68px; transition: padding-left .24s cubic-bezier(.4,0,.2,1);}
  body:has(section[data-testid="stSidebar"]:hover) section[data-testid="stMain"],
  body:has(section[data-testid="stSidebar"] input:focus) section[data-testid="stMain"],
  body:has([data-baseweb="calendar"]) section[data-testid="stMain"] {padding-left:264px;}
  .block-container {padding-left:2.5rem; padding-right:2.5rem;}
}
</style>
"""

REASON_TITLES = {
    "ZERO_STREAK": "No sales", "UNUSUAL_SILENCE": "Unusual silence", "PEERS_SELLING": "Selling elsewhere",
    "STOCK_FROZEN": "Stock not moving", "DELIVERY_THEN_SILENCE": "Stopped after delivery",
    "PROMO_NO_SALES": "Promo, no sales", "HOLIDAY_NO_SALES": "Holiday, no sales", "SLOW_MOVER": "Slow seller",
    "PEERS_ALSO_LOW": "Weak at all stores", "DECLINING_DEMAND": "Demand declining",
    "STORE_WIDE_ZEROS": "Store-wide zeros",
}
CAUSE_LABELS = {
    "receiving_error": "Delivery / receiving error", "theft_or_damage": "Theft or damage",
    "chain_wide": "Chain-wide supply issue", "slow_mover_noise": "Slow seller - verify",
    "store_disruption": "Store-wide disruption", "unclear": "Unclear - full check",
}


def theme_type() -> str:
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def inject_css() -> None:
    css = CSS
    for key, val in PALETTES[theme_type()].items():
        css = css.replace("{" + key + "}", val)
    st.markdown(css, unsafe_allow_html=True)


def setup_page(title: str, subtitle: str = "", meta: dict | None = None, day=None) -> None:
    inject_css()
    st.markdown(f'<div class="pg-head"><div><div class="pg-eyebrow">PhantomGuard</div>'
                f'<div class="pg-title">{html.escape(title)}</div>'
                f'<div class="pg-sub">{html.escape(subtitle)}</div></div></div>', unsafe_allow_html=True)
    _plotly_theme()


def section(title: str, caption: str = "") -> None:
    st.markdown(f'<div class="pg-sec"><span class="t">{html.escape(title)}</span>'
                f'<span class="c">{html.escape(caption)}</span></div>', unsafe_allow_html=True)


def footnote(meta: dict | None, *notes: str) -> None:
    parts = list(notes)
    if meta and meta.get("synthetic"):
        parts.insert(0, "Synthetic development data: all figures are synthetic benchmarks, not real-world or "
                        "official challenge results.")
    if parts:
        st.markdown(f'<div class="pg-foot">{" ".join(html.escape(p) for p in parts)}</div>', unsafe_allow_html=True)


def _plotly_theme() -> None:
    # Transparent backgrounds; Streamlit's chart theme supplies light/dark text and grid colours.
    tpl = go.layout.Template()
    tpl.layout.paper_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.plot_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.font = dict(family="Inter, sans-serif", size=12)
    tpl.layout.margin = dict(l=8, r=8, t=16, b=8)
    tpl.layout.legend = dict(orientation="h", y=1.08, x=0, title_text="")
    tpl.layout.colorway = [COLORS["blue"], COLORS["sky"], COLORS["amber"], COLORS["violet"], COLORS["red"],
                           COLORS["green"], COLORS["slate"]]
    pio.templates["phantomguard"] = tpl
    pio.templates.default = "plotly+phantomguard"


def kpi(col, label: str, value: str, sub: str = "", accent: bool = False) -> None:
    col.markdown(f'<div class="pg-card{" accent" if accent else ""}"><div class="label">{label}</div>'
                 f'<div class="value">{value}</div><div class="sub">{sub}</div></div>', unsafe_allow_html=True)


def store_labels(df: pd.DataFrame) -> dict[str, str]:
    """store_id -> 'Indiranagar, Bengaluru' (falls back to the id when names are not supplied)."""
    if df.empty:
        return {}
    cols = [c for c in ("store_id", "store_name", "city") if c in df.columns]
    u = df[cols].drop_duplicates("store_id")
    out = {}
    for r in u.itertuples(index=False):
        d = r._asdict()
        name = str(d.get("store_name") or d["store_id"])
        city = d.get("city")
        out[str(d["store_id"])] = f"{name}, {city}" if city and str(city) != "nan" and name != d["store_id"] else name
    return out


def split_reasons(text) -> list[tuple[str, str]]:
    out = []
    for part in str(text or "").split(" | "):
        if not part or part == "nan":
            continue
        code, _, body = part.partition(": ")
        out.append((REASON_TITLES.get(code, code.replace("_", " ").title()), body or part))
    return out


def reasons_html(reasons, caveats="") -> str:
    rows = [f'<div class="pg-why"><span class="pg-tag">{html.escape(t)}</span><span>{html.escape(b)}</span></div>'
            for t, b in split_reasons(reasons)]
    rows += [f'<div class="pg-why"><span class="pg-tag warn">{html.escape(t)}</span><span>{html.escape(b)}</span></div>'
             for t, b in split_reasons(caveats)]
    return "".join(rows)


def cause_label(row) -> str:
    lab = row.get("possible_cause_label") if hasattr(row, "get") else None
    if isinstance(lab, str) and lab:
        return lab
    return CAUSE_LABELS.get(str(row.get("possible_cause_code", "")), "Unclear - full check")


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
    return f'<span class="pg-badge" style="background:{c}1f;color:{c};border:1px solid {c}55">Risk {r:.0f}</span>'


def pct(x, nd: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{100 * x:.{nd}f}%"


def no_data_message() -> None:
    st.warning("No pipeline outputs found. Run:\n\n"
               "```\npython scripts/generate_synthetic.py\npython scripts/run_pipeline.py\n```")
