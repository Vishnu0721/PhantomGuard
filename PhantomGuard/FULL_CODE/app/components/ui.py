"""Shared styling and small UI helpers.

Default look matches the PhantomGuard mockup: deep-navy sidebar, soft-grey canvas,
white cards, brand blue accents. Content still follows Streamlit light/dark settings.
"""

from __future__ import annotations

import base64
import html
import math
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# Mockup palette — navy rail + brand blue; detector bars match Model Evaluation mock.
COLORS = {
    "blue": "#2563EB",
    "sky": "#93C5FD",
    "teal": "#0EA5E9",
    "amber": "#CA8A04",
    "red": "#B91C1C",
    "green": "#10B981",
    "slate": "#94A3B8",
    "violet": "#7C3AED",
    "navy": "#0B1B33",
}
DETECTOR_COLORS = {
    "rule": "#94A3B8",
    "statistical": "#38BDF8",
    "supervised": "#22C55E",
    "hybrid": "#7C3AED",
    "random": "#CBD5E1",
}
ASSETS = Path(__file__).resolve().parent.parent / "assets"
LOGO_PNG = ASSETS / "logo.png"
LOGO_SVG = " ".join((ASSETS / "logo.svg").read_text(encoding="utf-8").split()) if (ASSETS / "logo.svg").exists() else ""


@st.cache_data(show_spinner=False)
def _logo_mark_html_cached(mtime: float) -> str:
    """Sidebar brand mark — prefer PNG (transparent); fall back to inline SVG."""
    if LOGO_PNG.exists():
        b64 = base64.b64encode(LOGO_PNG.read_bytes()).decode("ascii")
        return f'<img src="data:image/png;base64,{b64}" alt="PhantomGuard" width="36" height="36"/>'
    return LOGO_SVG or "PG"


def logo_mark_html() -> str:
    mtime = LOGO_PNG.stat().st_mtime if LOGO_PNG.exists() else 0.0
    return _logo_mark_html_cached(mtime)


SEQ_BLUE = ["#EFF6FF", "#93C5FD", "#2563EB"]
SEQ_RISK = ["#DBEAFE", "#F59E0B", "#B91C1C"]

# Sidebar is always navy (mockup), even when the main canvas is light.
SIDEBAR = {
    "side_bg": "#0B1B33",
    "side_muted_bg": "#132844",
    "side_border": "#1E3A5F",
    "side_text": "#E8EEF7",
    "side_muted": "#94A3B8",
    "side_active": "#2563EB",
    "side_hover": "#132844",
}

PALETTES = {
    # Soft pale-blue canvas + white cards (Model Evaluation reference look).
    "light": {
        "surface": "#FFFFFF",
        "muted": "#F1F5F9",
        "border": "#E2E8F0",
        "text": "#0F172A",
        "text_muted": "#334155",
        "subtle": "#64748B",
        "brand": "#2563EB",
        "brand_soft": "#EFF6FF",
        "brand_soft_strong": "#BFDBFE",
        "warn_soft": "#FEF9C3",
        "warn": "#A16207",
        "danger_soft": "#FEE2E2",
        "danger": "#B91C1C",
        "ok_soft": "#D1FAE5",
        "ok": "#047857",
        "canvas": "#F0F5FA",
        "shadow": "0 1px 2px #0b183012, 0 4px 12px #0b18300a",
        **SIDEBAR,
    },
    "dark": {
        "surface": "#111827",
        "muted": "#1F2937",
        "border": "#273244",
        "text": "#E5E7EB",
        "text_muted": "#9CA3AF",
        "subtle": "#6B7280",
        "brand": "#60A5FA",
        "brand_soft": "#172554",
        "brand_soft_strong": "#1E3A8A",
        "warn_soft": "#422006",
        "warn": "#FACC15",
        "danger_soft": "#450A0A",
        "danger": "#F87171",
        "ok_soft": "#064E3B",
        "ok": "#34D399",
        "canvas": "#0B1220",
        "shadow": "none",
        **SIDEBAR,
    },
}

CSS = """
<style>
@font-face {font-family:"Inter"; font-style:normal; font-weight:100 900; font-display:swap;
  src:url("/app/static/inter-latin.woff2") format("woff2");}
@font-face {font-family:"Plus Jakarta Sans"; font-style:normal; font-weight:200 800; font-display:swap;
  src:url("/app/static/plus-jakarta-sans-latin.woff2") format("woff2");}
html, body, [data-testid="stAppViewContainer"], [data-testid="stSidebar"], .stMarkdown, p, label, input, textarea,
button, [data-testid="stMetricValue"], [data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"] {
  font-family:"Inter", "Segoe UI", sans-serif; font-variant-numeric:tabular-nums;}
[data-testid="stIconMaterial"], [data-testid="stIconMaterial"] * {font-family:"Material Symbols Rounded" !important;
  font-variant-numeric:normal;}
h1, h2, h3, h4, .pg-title, .pg-sec .t, .pg-card .value, .pg-brand .n {
  font-family:"Plus Jakarta Sans", "Inter", sans-serif !important; letter-spacing:-0.02em;}
/* Desktop: use nearly full viewport width; tighten on small screens */
.block-container {padding-top:1.15rem; padding-bottom:1.4rem; max-width:100% !important;
                  padding-left:clamp(0.85rem, 1.6vw, 2rem); padding-right:clamp(0.85rem, 1.6vw, 2rem);}
[data-testid="stHorizontalBlock"] {align-items:stretch;}
/* Even gutters when separate KPI cards sit in Streamlit columns */
[data-testid="stHorizontalBlock"]:has(.pg-card) {gap:12px !important;}
[data-testid="stHorizontalBlock"]:has(.pg-card) > [data-testid="stColumn"] > div,
[data-testid="stHorizontalBlock"]:has(.pg-card) > [data-testid="column"] > div {height:100%;}
@media (max-width: 900px) {
  .pg-kpis {grid-template-columns:1fr 1fr !important;}
  .pg-kpi:nth-child(odd) {border-left:none !important;}
  .pg-kpi:nth-child(n+3) {border-top:1px solid {border} !important;}
  .pg-kv {grid-template-columns:1fr 1fr !important;}
}
@media (max-width: 640px) {
  .block-container {padding-left:0.75rem !important; padding-right:0.75rem !important;}
  .pg-kpis {grid-template-columns:1fr !important;}
  .pg-kpi {border-left:none !important; border-top:1px solid {border} !important;}
  .pg-kpi:first-child {border-top:none !important;}
  .pg-kv {grid-template-columns:1fr !important;}
  .pg-title {font-size:1.25rem !important;}
}
/* Soft-grey canvas (mockup); cards stay white via surface tokens */
[data-testid="stAppViewContainer"] > .main,
[data-testid="stAppViewContainer"] {background:{canvas};}
[data-testid="stHeader"] {background: transparent;}
/* Cards fill the column so left/right panels share one white surface on the grey canvas */
[data-testid="stHorizontalBlock"] {align-items:stretch;}
[data-testid="column"] > div:has(div[class*="st-key-card"]) {height:100%;}
div[class*="st-key-card"] {background:{surface} !important; border:1px solid {border}; border-radius:12px;
                           box-shadow:{shadow}; padding:16px 18px 16px 18px; height:100%;
                           box-sizing:border-box; overflow:visible;}
div[class*="st-key-filters"] {background:{surface}; border:1px solid {border}; border-radius:12px;
                              box-shadow:{shadow}; padding:10px 16px 2px 16px;}
/* Detail / right panes: same white cards as left; brand accent for hierarchy */
div[class*="st-key-card_detail"], div[class*="st-key-card_form"], div[class*="st-key-so_detail"],
div[class*="st-key-card_peers"], div[class*="st-key-card_alert"] {
  border-left:3px solid {brand} !important;
}
div[class*="st-key-so_detail"] {padding:18px 18px 16px 18px !important;}
div[class*="st-key-so_detail"] [data-testid="stVerticalBlock"] {gap:0.65rem !important;}
div[class*="st-key-so_detail"] .stButton > button {margin-top:2px;}
div[class*="st-key-so_list"] {padding:14px 14px 12px 14px !important;}
/* Overview headers: no side accent (keeps title/chips/KPIs on one left edge) */
div[class*="st-key-so_ov_header"], div[class*="st-key-pq_ov_header"] {
  border-left:none !important; background:transparent !important; box-shadow:none !important;
  padding:0 !important; margin:0 0 4px 0 !important;
}

/* Forms / radios / inputs inside cards — same surface, no grey-canvas bleed */
div[class*="st-key-card"] [data-testid="stForm"] {background:transparent !important; border:none !important;
                                                   padding:0 !important;}
div[class*="st-key-card"] [data-testid="stVerticalBlock"] {gap:0.55rem;}
div[class*="st-key-card"] [data-testid="stWidgetLabel"] p,
div[class*="st-key-card"] label p {color:{text} !important; font-weight:600;}
div[class*="st-key-card"] [role="radiogroup"] {gap:6px !important;}
div[class*="st-key-card"] [role="radiogroup"] > label {
  background:{muted}; border:1px solid {border}; border-radius:10px; padding:8px 12px !important;
  margin:0 !important; transition:border-color .15s ease, background .15s ease;}
div[class*="st-key-card"] [role="radiogroup"] > label:hover {border-color:{brand_soft_strong}; background:{brand_soft};}
div[class*="st-key-card"] [data-testid="stCheckbox"] {
  background:{muted}; border:1px solid {border}; border-radius:10px; padding:8px 12px;}
div[class*="st-key-card"] [data-baseweb="select"] > div,
div[class*="st-key-card"] [data-testid="stNumberInput"] input,
div[class*="st-key-card"] [data-testid="stTextArea"] textarea {
  background:{surface} !important; border-color:{border} !important; color:{text} !important;}
div[class*="st-key-card"] [data-testid="stNumberInput"] {
  background:{muted}; border:1px solid {border}; border-radius:10px; padding:6px 8px 8px;}
div[class*="st-key-card"] .stButton > button[kind="primary"],
div[class*="st-key-card"] [data-testid="stFormSubmitButton"] button {
  margin-top:6px; border-radius:10px; font-weight:700;}

/* Deep-navy sidebar — always, matching mockup */
section[data-testid="stSidebar"],
section[data-testid="stSidebar"] > div,
[data-testid="stSidebarContent"],
[data-testid="stSidebarUserContent"] {background:{side_bg} !important; color:{side_text};}
[data-testid="stSidebar"] {border-right: 1px solid {side_border};}
[data-testid="stSidebar"] [data-testid="stDateInput"] label p {font-weight:600; color:{side_text};}
[data-testid="stSidebar"] hr {border-color:{side_border} !important; opacity:.7;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"],
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] * {color:{side_muted} !important;}
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {color:{side_muted} !important;}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {
  color:{side_text} !important; border-radius:10px; margin:2px 0; transition: background .15s ease;}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {
  background:{side_hover} !important; color:#fff !important;}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"],
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-selected="true"] {
  background:{side_active} !important; color:#fff !important; font-weight:600;}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"] {
  color:inherit !important;}
.pg-brand {display:flex; align-items:center; gap:10px; margin: 2px 0 14px 0;}
.pg-logo {width:36px; height:36px; flex:0 0 36px; display:flex; align-items:center; justify-content:center;}
.pg-logo img, .pg-logo svg {width:36px; height:36px; display:block;}
.pg-brand .n {font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800; font-size:1.05rem; color:#fff;}
.pg-brand .s {color:{side_muted}; font-size:.74rem;}
.pg-side {color:{side_muted}; font-size:.78rem; line-height:1.6;}
.pg-side b {color:#fff;}

/* page header */
.pg-head {display:flex; justify-content:space-between; align-items:flex-end; gap:16px; flex-wrap:wrap;
          padding-bottom:10px; margin-bottom:12px; border-bottom:1px solid {border};}
.pg-eyebrow {color:{brand}; font-size:.68rem; font-weight:700; letter-spacing:.12em; text-transform:uppercase;}
.pg-title {color:{text}; font-size:1.5rem; font-weight:800; line-height:1.15; margin:1px 0 2px 0;}
.pg-sub {color:{text_muted}; font-size:.875rem; line-height:1.35;}
.pg-chips {display:flex; gap:8px; flex-wrap:wrap; margin:0 0 12px 0; align-items:center;}
.pg-chip {display:inline-flex; align-items:center; gap:6px; padding:4px 12px; border-radius:9999px;
          font-size:.78rem; font-weight:600; border:1px solid {border}; background:{surface}; color:{text_muted};
          line-height:1.25; white-space:nowrap;}
.pg-chip.brand {background:{brand_soft}; border-color:{brand_soft_strong}; color:{brand};}
.pg-chip.warn {background:{warn_soft}; border-color:{warn}40; color:{warn};}
.pg-chip.ok {background:{ok_soft}; border-color:{ok}40; color:{ok};}
/* In-page Overview header — one flex row so badges don't float in a Streamlit column */
.pg-ov-head {display:flex; justify-content:space-between; align-items:flex-start; gap:16px;
             width:100%; margin:0 0 14px 0; box-sizing:border-box;}
.pg-ov-head .left {flex:1 1 auto; min-width:0;}
.pg-ov-head .right {flex:0 0 auto; display:flex; flex-direction:column; align-items:flex-end; gap:8px;
                    max-width:42%;}
.pg-ov-head .right .pg-chips {justify-content:flex-end; margin:0;}
.pg-ov-head .pg-item-title {margin:0; line-height:1.25;}
.pg-ov-head .pg-chips {margin:8px 0 0 0;}
.pg-ov-head .pg-item-meta {margin-top:8px;}
/* Equal evidence cards (avoids uneven Streamlit column gutters) */
.pg-kpi-grid {display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:12px;
              margin:0 0 14px 0; width:100%; box-sizing:border-box;}
.pg-kpi-grid > .pg-card {margin:0; min-width:0;}
@media (max-width: 980px) {
  .pg-kpi-grid {grid-template-columns:1fr 1fr;}
  .pg-ov-head {flex-direction:column; align-items:stretch;}
  .pg-ov-head .right {max-width:100%; align-items:flex-start;}
  .pg-ov-head .right .pg-chips {justify-content:flex-start;}
}
@media (max-width: 640px) {
  .pg-kpi-grid {grid-template-columns:1fr;}
}
/* Tabs: keep panel content flush with page left edge */
div[data-testid="stTabs"] [data-baseweb="tab-panel"] {padding-left:0 !important; padding-right:0 !important;}
div[data-testid="stTabs"] {margin-top:2px;}
/* Evidence block inside Overview — same width as KPI grid */
.pg-ev-block {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
              padding:12px 14px; margin:0 0 14px 0; width:100%; box-sizing:border-box;}
.pg-ev-block .pg-why:first-child {padding-top:0;}
.pg-ev-block .pg-why:last-child {padding-bottom:0;}
/* Interactive Overview: action strip + honest compare meter */
.pg-toolbar {display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 12px 0;
             padding:10px 12px; background:{surface}; border:1px solid {border}; border-radius:12px;
             box-shadow:{shadow}; box-sizing:border-box; width:100%;}
.pg-toolbar .hint {color:{subtle}; font-size:.75rem; margin-left:auto; line-height:1.3;}
.pg-meter {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
           padding:12px 14px; margin:0 0 14px 0; width:100%; box-sizing:border-box;}
.pg-meter .lab {color:{subtle}; font-size:.68rem; font-weight:700; letter-spacing:.08em;
                text-transform:uppercase; margin:0 0 8px 0;}
.pg-meter .row {display:flex; justify-content:space-between; gap:12px; font-size:.82rem; color:{text_muted};
                margin:0 0 6px 0;}
.pg-meter .row b {color:{text}; font-variant-numeric:tabular-nums;}
.pg-meter .track {height:10px; border-radius:9999px; background:{muted}; overflow:hidden; border:1px solid {border};}
.pg-meter .fill {height:100%; border-radius:9999px; background:{brand}; min-width:0;}
.pg-meter .fill.warn {background:{warn};}
.pg-meter .cap {color:{subtle}; font-size:.72rem; margin:8px 0 0 0; line-height:1.35;}
.pg-checklist {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
               padding:10px 14px 6px; margin:0 0 14px 0; width:100%; box-sizing:border-box;}
.pg-checklist .lab {color:{brand}; font-size:.68rem; font-weight:700; letter-spacing:.1em;
                    text-transform:uppercase; margin:0 0 4px 0;}
/* Detail workspace — mockup-style composition (Priority Queue / Sales Opportunities) */
.pg-why-card {background:{surface}; border:1px solid {border}; border-radius:14px; box-shadow:{shadow};
              padding:14px 16px; margin:0; width:100%; box-sizing:border-box;}
.pg-why-card .lab {color:{subtle}; font-size:.68rem; font-weight:700; letter-spacing:.1em;
                   text-transform:uppercase; margin:0 0 10px 0;}
.pg-why-card .pg-why {margin:0 0 8px 0;}
.pg-next-card {background:{brand_soft}; border:1px solid {brand_soft_strong}; border-radius:14px;
               padding:14px 16px; margin:0 0 12px 0; width:100%; box-sizing:border-box;}
.pg-next-card .lab {color:{brand}; font-size:.68rem; font-weight:700; letter-spacing:.1em;
                    text-transform:uppercase; margin:0 0 6px 0;}
.pg-next-card .title {color:{text}; font-size:1.02rem; font-weight:700; line-height:1.35; margin:0 0 6px 0;}
.pg-next-card .meta {color:{text_muted}; font-size:.84rem; line-height:1.45; margin:0;}
.pg-toolbar-bar {display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin:0 0 12px 0;}

.pg-key {font-family:ui-monospace,"Cascadia Mono",Consolas,monospace; font-size:.78rem; color:{text_muted};
         background:{muted}; border:1px solid {border}; border-radius:8px; padding:4px 8px; display:inline-block;
         overflow-wrap:anywhere;}
/* Close-the-loop strip (Phase A) */
.pg-loop {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
          padding:12px 14px 10px; margin:0 0 14px 0;}
.pg-loop .lab {color:{brand}; font-size:.68rem; font-weight:700; letter-spacing:.1em; text-transform:uppercase;
               margin:0 0 8px 0;}
.pg-loop .hint {color:{subtle}; font-size:.72rem; margin:6px 0 0 0; line-height:1.35;}
.pg-loop-steps {display:grid; grid-template-columns:repeat(5, minmax(0, 1fr)); gap:8px;}
.pg-loop-step {background:{muted}; border:1px solid {border}; border-radius:10px; padding:8px 10px; min-width:0;}
.pg-loop-step .n {display:block; color:{text}; font-size:.78rem; font-weight:700; line-height:1.25;}
.pg-loop-step .b {display:block; color:{text_muted}; font-size:.68rem; line-height:1.3; margin-top:2px;}
.pg-loop-step.active {background:{brand_soft}; border-color:{brand}; box-shadow:inset 0 0 0 1px {brand}33;}
.pg-loop-step.active .n {color:{brand};}
.pg-loop-step.upcoming {opacity:.85;}
.pg-loop-step.upcoming .n {color:{text_muted};}
.pg-loop.compact .pg-loop-step .b {display:none;}
.pg-loop.compact .hint {display:none;}
@media (max-width: 900px) {
  .pg-loop-steps {grid-template-columns:1fr 1fr !important;}
}
@media (max-width: 640px) {
  .pg-loop-steps {grid-template-columns:1fr !important;}
}
.pg-action {background:{brand_soft}; border:1px solid {brand_soft_strong}; border-radius:12px;
            padding:12px 16px; margin:0 0 12px 0; text-align:left;}
.pg-action .lab {color:{brand}; font-size:.68rem; font-weight:700; letter-spacing:.1em;
                 text-transform:uppercase; margin:0 0 4px 0; text-align:left;}
.pg-action .body {color:{text}; font-size:.92rem; line-height:1.45; margin:0; font-weight:600; text-align:left;}
.pg-brief {display:grid; grid-template-columns:1fr 1fr 1fr; gap:10px; margin:0 0 10px 0;}
.pg-brief .cell {background:{muted}; border:1px solid {border}; border-radius:10px; padding:10px 12px;}
.pg-brief .cell span {display:block; color:{subtle}; font-size:.68rem; font-weight:700;
                      letter-spacing:.06em; text-transform:uppercase; margin-bottom:4px;}
.pg-brief .cell b {color:{text}; font-size:.86rem; font-weight:600; line-height:1.35;}
@media (max-width: 900px) {
  .pg-brief {grid-template-columns:1fr !important;}
}

/* section titles inside cards */
.pg-sec {display:flex; flex-direction:column; align-items:flex-start; gap:1px; min-height:38px; margin:0 0 8px 0;}
.pg-sec .t {color:{text}; font-weight:700; font-size:.95rem; line-height:1.25;}
.pg-sec .c {color:{subtle}; font-size:.75rem; line-height:1.3;}

/* KPI cards */
.pg-card {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
          padding:12px 14px 12px 14px; height:100%; min-height:104px; box-sizing:border-box;
          display:flex; flex-direction:column;}
.pg-card .label {color:{text_muted}; font-size:.7rem; font-weight:600; text-transform:uppercase;
                 letter-spacing:.06em; line-height:1.25; min-height:2.5em;}
.pg-card .value {color:{text}; font-size:1.55rem; font-weight:800; line-height:1.1; font-variant-numeric:tabular-nums;}
.pg-card .sub {color:{subtle}; font-size:.75rem; line-height:1.3; margin-top:auto; padding-top:6px; min-height:2.6em;}
.pg-card.accent {border-top:3px solid {brand};}
.pg-card.accent-ok {border-top:3px solid {ok}; background:linear-gradient(180deg, {ok_soft} 0%, {surface} 42%);}
.pg-kpis {display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); background:{surface};
          border:1px solid {border}; border-radius:12px; box-shadow:{shadow}; margin:0 0 14px 0; overflow:hidden;}
.pg-kpi {padding:14px 16px 12px; min-width:0; border-left:1px solid {border};}
.pg-kpi:first-child {border-left:none;}
.pg-kpi.accent {box-shadow:inset 3px 0 0 {brand};}
.pg-kpi .label {color:{text_muted}; font-size:.7rem; font-weight:600; text-transform:uppercase;
                letter-spacing:.06em; line-height:1.25; min-height:2.4em;}
.pg-kpi .value {color:{text}; font-family:"Plus Jakarta Sans","Inter",sans-serif; font-size:1.7rem;
                font-weight:800; line-height:1.05; font-variant-numeric:tabular-nums; margin-top:2px;}
.pg-kpi .sub {color:{subtle}; font-size:.75rem; line-height:1.3; margin-top:6px; min-height:2.4em;}
@media (max-width: 980px) {
  .pg-kpis {grid-template-columns:1fr 1fr;}
  .pg-kpi:nth-child(odd) {border-left:none;}
  .pg-kpi:nth-child(n+3) {border-top:1px solid {border};}
}

/* reasons: tag and sentence on one row so the list lines up with the rank order */
.pg-why {display:flex; flex-direction:row; align-items:flex-start; gap:10px; padding:9px 0;
         border-bottom:1px dashed {border}; font-size:.86rem; color:{text}; line-height:1.45;}
.pg-why:last-child {border-bottom:none;}
.pg-why > span:last-child {flex:1; min-width:0;}
.pg-tag {flex:0 0 auto; max-width:11.5rem; padding:2px 8px; border-radius:6px; font-size:.68rem; font-weight:700;
         letter-spacing:.03em; text-transform:uppercase; background:{brand_soft}; color:{brand};
         border:1px solid {brand_soft_strong}; line-height:1.35; overflow-wrap:anywhere;}
.pg-tag.warn {background:{warn_soft}; color:{warn}; border-color:{warn}40;}
.pg-item-title {font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800; font-size:1.05rem;
                color:{text}; line-height:1.25; margin:0;}
.pg-item-meta {color:{text_muted}; font-size:.82rem; margin-top:2px; line-height:1.35;}
.pg-kv {display:grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap:8px; margin:12px 0;}
.pg-kv div {background:{muted}; border:1px solid {border}; border-radius:8px; padding:8px 10px; min-width:0;}
.pg-so-block.hint {color:{subtle}; font-size:.78rem; line-height:1.45; margin:6px 0 0 0;}
.pg-det-row {display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:12px; margin:0 0 14px 0;}
.pg-det {background:{surface}; border:1px solid {border}; border-radius:12px; box-shadow:{shadow};
         padding:14px 16px; border-top:3px solid {brand};}
.pg-det .n {font-size:.78rem; font-weight:700; color:{text_muted}; text-transform:capitalize;}
.pg-det .v {font-size:1.55rem; font-weight:800; color:{text}; margin-top:4px; line-height:1.1;}
.pg-det .s {font-size:.72rem; color:{subtle}; margin-top:4px;}
@media (max-width: 900px) { .pg-det-row {grid-template-columns:1fr 1fr !important;} }
.pg-kv span {display:block; color:{subtle}; font-size:.70rem; font-weight:600; text-transform:uppercase;
             overflow-wrap:anywhere;}
.pg-kv b {display:block; color:{text}; font-size:.98rem; overflow-wrap:anywhere;}
.pg-badge {display:inline-block; padding:2px 10px; border-radius:9999px; font-weight:700; font-size:.78rem;}
.pg-mini {width:100%; border-collapse:collapse; font-size:.84rem; font-variant-numeric:tabular-nums;}
.pg-mini th {text-align:left; color:{subtle}; font-size:.7rem; font-weight:600; letter-spacing:.04em;
             text-transform:uppercase; padding:4px 8px 8px 0; border-bottom:1px solid {border};}
.pg-mini td {padding:8px 8px 8px 0; border-bottom:1px solid {border}; color:{text};}
.pg-mini th.n, .pg-mini td.n {text-align:right; white-space:nowrap; padding-right:0;}
.pg-mini tr:last-child td {border-bottom:none;}
/* Keep tall store tables from stretching the row beside a shorter chart */
.pg-scroll {max-height:280px; overflow:auto; padding-right:4px; scrollbar-gutter:stable;}
.pg-scroll::-webkit-scrollbar {width:8px;}
.pg-scroll::-webkit-scrollbar-thumb {background:{border}; border-radius:8px;}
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
.pg-calc tr.total td {border-bottom:none; background:{ok_soft}; color:{ok}; font-weight:700;}
.pg-calc tr.total td.f {color:{ok};}

/* motion: cards rise in once when mounted, lift slightly on hover */
@keyframes pgRise {from {opacity:0; transform:translateY(8px);} to {opacity:1; transform:none;}}
div[class*="st-key-card"], .pg-card, .pg-head {animation: pgRise .4s ease-out both;}
div[class*="st-key-filters"] {animation: none;}
div[class*="st-key-filters"] [data-testid="stHorizontalBlock"] {align-items: flex-end;}
div[class*="st-key-filters"] [data-testid="stSelectbox"] {margin-bottom: 0;}
[data-testid="column"]:nth-child(2) .pg-card {animation-delay:.05s;}
[data-testid="column"]:nth-child(3) .pg-card {animation-delay:.1s;}
[data-testid="column"]:nth-child(4) .pg-card {animation-delay:.15s;}
div[class*="st-key-card_trend"], div[class*="st-key-card_category"] {animation-delay:.08s;}
div[class*="st-key-card_stores"], div[class*="st-key-card_causes"] {animation-delay:.14s;}
div[class*="st-key-card"], .pg-card {transition: box-shadow .2s ease, border-color .2s ease;}
div[class*="st-key-card"]:hover, .pg-card:hover {border-color:{brand_soft_strong}; box-shadow:0 8px 22px #0b183014;}
@media (prefers-reduced-motion: reduce) {
  div[class*="st-key-card"], div[class*="st-key-filters"], .pg-card, .pg-head {animation:none; transition:none;}
}
[data-testid="stAppDeployButton"] {display:none;}

/* Sidebar: 68px icon rail → expands on hover (mockup colours stay navy). */
@media (min-width: 768px) {
  section[data-testid="stSidebar"] {position:fixed !important; top:0; left:0; bottom:0; height:100vh !important;
      width:68px !important; min-width:68px !important; max-width:68px !important; transform:none !important;
      margin-left:0 !important; z-index:999990; overflow:hidden; background:{side_bg} !important;
      transition: width .24s cubic-bezier(.4,0,.2,1), min-width .24s cubic-bezier(.4,0,.2,1),
                  max-width .24s cubic-bezier(.4,0,.2,1);}
  section[data-testid="stSidebar"]:hover, section[data-testid="stSidebar"]:has(input:focus),
  body:has([data-baseweb="calendar"]) section[data-testid="stSidebar"] {
      width:264px !important; min-width:264px !important; max-width:264px !important;}
  /* An open menu must not move the page, or the menu closes and opens again. */
  body:has([data-baseweb="popover"]) section[data-testid="stSidebar"],
  body:has([data-baseweb="popover"]) section[data-testid="stSidebar"]:hover {
      width:68px !important; min-width:68px !important; max-width:68px !important; transition:none !important;}
  body:has([data-baseweb="popover"]) section[data-testid="stMain"] {
      padding-left:68px !important; transition:none !important;}
  section[data-testid="stSidebar"] > div:last-child,
  [data-testid="stSidebarCollapseButton"], [data-testid="stExpandSidebarButton"],
  [data-testid="stSidebarHeader"] {display:none !important;}
  section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {overflow-x:hidden; padding:0 !important;
      background:{side_bg} !important;}
  section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
      padding:18px 14px 40px 7px; width:264px; background:{side_bg} !important;}
  section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] > div {padding:0 !important;}
  section[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {white-space:nowrap; min-height:38px;
      display:flex; align-items:center; border-radius:10px; padding-left:9px;}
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
  section[data-testid="stMain"] {padding-left:68px; transition: padding-left .24s cubic-bezier(.4,0,.2,1);
      background:{canvas};}
  body:has(section[data-testid="stSidebar"]:hover) section[data-testid="stMain"],
  body:has(section[data-testid="stSidebar"] input:focus) section[data-testid="stMain"],
  body:has([data-baseweb="calendar"]) section[data-testid="stMain"] {padding-left:264px;}
  .block-container {padding-left:clamp(0.85rem, 1.6vw, 2rem); padding-right:clamp(0.85rem, 1.6vw, 2rem);}
}
</style>
"""

REASON_TITLES = {
    "ZERO_STREAK": "No sales",
    "UNUSUAL_SILENCE": "Unusual silence",
    "PEERS_SELLING": "Selling elsewhere",
    "STOCK_FROZEN": "Stock not moving",
    "DELIVERY_THEN_SILENCE": "Stopped after delivery",
    "PROMO_NO_SALES": "Promo, no sales",
    "HOLIDAY_NO_SALES": "Holiday, no sales",
    "SLOW_MOVER": "Slow seller",
    "PEERS_ALSO_LOW": "Weak at all stores",
    "DECLINING_DEMAND": "Demand declining",
    "STORE_WIDE_ZEROS": "Store-wide zeros",
    "STORE_CLOSED_PAD": "Store quiet (pad)",
}
CAUSE_LABELS = {
    "receiving_error": "Delivery / receiving error",
    "theft_or_damage": "Theft or damage",
    "chain_wide": "Chain-wide supply issue",
    "slow_mover_noise": "Slow seller - verify",
    "store_disruption": "Store-wide disruption",
    "unclear": "Unclear - full check",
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
    st.markdown(
        f'<div class="pg-head"><div><div class="pg-eyebrow">PhantomGuard</div>'
        f'<div class="pg-title">{html.escape(title)}</div>'
        f'<div class="pg-sub">{html.escape(subtitle)}</div></div></div>',
        unsafe_allow_html=True,
    )
    _plotly_theme()


def section(title: str, caption: str = "") -> None:
    st.markdown(
        f'<div class="pg-sec"><span class="t">{html.escape(title)}</span>'
        f'<span class="c">{html.escape(caption)}</span></div>',
        unsafe_allow_html=True,
    )


def freshness_chips(info: dict) -> None:
    """Business date + panel file mtime chips (Phase A2)."""
    if not info:
        return
    chips = [
        f'<span class="pg-chip brand">{html.escape(info.get("chip_business", ""))}</span>',
        f'<span class="pg-chip">{html.escape(info.get("chip_panel", ""))}</span>',
    ]
    age = info.get("age_hours")
    if age is not None:
        if age < 36:
            chips.append(f'<span class="pg-chip ok">File age ~{age:.0f} h</span>')
        else:
            chips.append(f'<span class="pg-chip warn">File age ~{age / 24:.1f} d</span>')
    st.markdown(f'<div class="pg-chips">{"".join(chips)}</div>', unsafe_allow_html=True)


def close_the_loop(
    current: str | list[str] | tuple[str, ...] | None,
    *,
    note: str = "",
    compact: bool = False,
    in_expander: bool = False,
) -> None:
    """5-step ops strip. Overview uses compact/expander; Inspection keeps the full strip."""
    from src.ops_loop import loop_step_states

    steps = loop_step_states(current)
    cells = []
    for s in steps:
        klass = "pg-loop-step"
        if s["active"]:
            klass += " active"
        elif s["upcoming"]:
            klass += " upcoming"
        cells.append(
            f'<div class="{klass}"><span class="n">{html.escape(str(s["title"]))}</span>'
            f'<span class="b">{html.escape(str(s["blurb"]))}</span></div>'
        )
    hint = note.strip()
    wrap = "pg-loop compact" if compact else "pg-loop"
    body = (
        f'<div class="{wrap}"><div class="lab">Close the loop</div>'
        f'<div class="pg-loop-steps">{"".join(cells)}</div>'
        + (f'<p class="hint">{html.escape(hint)}</p>' if hint and not compact else "")
        + "</div>"
    )
    if in_expander:
        with st.expander("Close the loop — where you are", expanded=False):
            st.markdown(body, unsafe_allow_html=True)
            if hint:
                st.caption(hint)
    else:
        st.markdown(body, unsafe_allow_html=True)


def alert_key_html(key: str, *, label: str = "Alert key") -> str:
    return (
        f'<div class="pg-item-meta" style="margin-top:8px">{html.escape(label)}: '
        f'<span class="pg-key">{html.escape(key)}</span></div>'
    )


def recent_check_chip_html(label: str) -> str:
    """Soft duplicate note — does not remove the alert from the list."""
    if not label:
        return ""
    return f'<div style="margin-top:8px"><span class="pg-chip warn">{html.escape(label)}</span></div>'


def status_chip_html(status: str) -> str:
    if not status:
        return ""
    klass = "pg-chip"
    if status == "Closed":
        klass += " ok"
    elif status == "Follow-up":
        klass += " warn"
    elif status == "Inspected":
        klass += " brand"
    return f'<span class="{klass}">{html.escape(status)}</span>'


def verify_label_chip_html(label: str) -> str:
    """Phase C soft outcome label — never reads as confirmed recovery."""
    if not label:
        return ""
    klass = "pg-chip"
    if label.startswith("Sales recovering"):
        klass += " ok"
    elif label in ("Still quiet", "Recheck due"):
        klass += " warn"
    return f'<span class="{klass}">{html.escape(label)}</span>'


def footnote(meta: dict | None, *notes: str) -> None:
    parts = list(notes)
    if meta and meta.get("synthetic"):
        parts.insert(
            0,
            "Synthetic development data: all figures are synthetic benchmarks, not real-world or "
            "official challenge results.",
        )
    if parts:
        st.markdown(f'<div class="pg-foot">{" ".join(html.escape(p) for p in parts)}</div>', unsafe_allow_html=True)


def _plotly_theme() -> None:
    # Transparent backgrounds; Streamlit's chart theme supplies light/dark text and grid colours.
    tpl = go.layout.Template()
    tpl.layout.paper_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.plot_bgcolor = "rgba(0,0,0,0)"
    tpl.layout.font = dict(family="Inter, Segoe UI, sans-serif", size=12, color="#475569")
    tpl.layout.margin = dict(l=8, r=12, t=8, b=4)
    tpl.layout.legend = dict(orientation="h", y=1.08, x=0, title_text="")
    tpl.layout.colorway = [
        COLORS["blue"],
        COLORS["sky"],
        COLORS["amber"],
        COLORS["violet"],
        COLORS["red"],
        COLORS["green"],
        COLORS["slate"],
    ]
    pio.templates["phantomguard"] = tpl
    pio.templates.default = "plotly+phantomguard"


def kpi_strip(items: list[tuple[str, str, str]]) -> None:
    """One joined summary bar. items are (label, value, note). The first cell carries the accent."""
    cells = []
    for i, (label, value, sub) in enumerate(items):
        cells.append(
            f'<div class="pg-kpi{" accent" if i == 0 else ""}"><div class="label">{html.escape(label)}</div>'
            f'<div class="value">{html.escape(value)}</div><div class="sub">{html.escape(sub)}</div></div>'
        )
    st.markdown(f'<div class="pg-kpis">{"".join(cells)}</div>', unsafe_allow_html=True)


def kpi(col, label: str, value: str, sub: str = "", accent: bool = False, accent_ok: bool = False) -> None:
    klass = " accent-ok" if accent_ok else (" accent" if accent else "")
    col.markdown(
        f'<div class="pg-card{klass}"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{html.escape(value)}</div>'
        f'<div class="sub">{html.escape(sub)}</div></div>',
        unsafe_allow_html=True,
    )


def overview_header(*, title: str, chips_html: str = "", meta_html: str = "", right_html: str = "") -> None:
    """Single-row Overview header — title/chips left, status badges right (aligned)."""
    st.markdown(
        f'<div class="pg-ov-head">'
        f'<div class="left">'
        f'<div class="pg-item-title">{html.escape(title)}</div>'
        f"{chips_html}"
        f"{meta_html}"
        f"</div>"
        f'<div class="right">{right_html}</div>'
        f"</div>",
        unsafe_allow_html=True,
    )


def kpi_cards(items: list[tuple]) -> None:
    """Equal-width evidence cards. Each item: (label, value, sub) or
    (label, value, sub, accent) or (label, value, sub, accent, accent_ok)."""
    cards = []
    for it in items:
        label, value, sub = it[0], it[1], it[2]
        accent = bool(it[3]) if len(it) > 3 else False
        accent_ok = bool(it[4]) if len(it) > 4 else False
        klass = " accent-ok" if accent_ok else (" accent" if accent else "")
        cards.append(
            f'<div class="pg-card{klass}"><div class="label">{html.escape(str(label))}</div>'
            f'<div class="value">{html.escape(str(value))}</div>'
            f'<div class="sub">{html.escape(str(sub))}</div></div>'
        )
    st.markdown(f'<div class="pg-kpi-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def evidence_block(html_body: str) -> None:
    """Full-width evidence card aligned with the KPI grid."""
    if not html_body:
        return
    st.markdown(f'<div class="pg-ev-block">{html_body}</div>', unsafe_allow_html=True)


def compare_meter(
    *,
    title: str,
    left_label: str,
    left_value: float | int | None,
    right_label: str,
    right_value: float | int | None,
    caption: str = "",
    warn_when_left_low: bool = True,
) -> None:
    """Honest bar comparing two panel figures (e.g. sold vs expected). No invented metrics."""
    try:
        lv = float(left_value) if left_value is not None and pd.notna(left_value) else None
    except (TypeError, ValueError):
        lv = None
    try:
        rv = float(right_value) if right_value is not None and pd.notna(right_value) else None
    except (TypeError, ValueError):
        rv = None
    if lv is None or rv is None or rv <= 0:
        return
    pct = max(0.0, min(100.0, 100.0 * lv / rv))
    fill_cls = "fill warn" if (warn_when_left_low and pct < 50) else "fill"
    cap_html = f'<p class="cap">{html.escape(caption)}</p>' if caption else ""
    st.markdown(
        f'<div class="pg-meter"><div class="lab">{html.escape(title)}</div>'
        f'<div class="row"><span>{html.escape(left_label)} <b>{lv:.0f}</b></span>'
        f"<span>{html.escape(right_label)} <b>{rv:.0f}</b></span></div>"
        f'<div class="track"><div class="{fill_cls}" style="width:{pct:.1f}%"></div></div>'
        f"{cap_html}</div>",
        unsafe_allow_html=True,
    )


def checklist_box(title: str, items: list[tuple[str, str]], *, key_prefix: str) -> None:
    """Session-local manager checklist (ops aid only — does not write audits or change ranking)."""
    st.markdown(
        f'<div class="pg-checklist"><div class="lab">{html.escape(title)}</div></div>',
        unsafe_allow_html=True,
    )
    done = 0
    for i, (label, help_txt) in enumerate(items):
        k = f"{key_prefix}_{i}"
        if st.checkbox(label, key=k, help=help_txt or None):
            done += 1
    st.caption(f"{done} of {len(items)} marked · saved on this device only")


def why_card(title: str, rows_html: str) -> None:
    """Left-column 'Why flagged' card used by detail Overview layouts."""
    if not rows_html:
        return
    st.markdown(
        f'<div class="pg-why-card"><div class="lab">{html.escape(title)}</div>{rows_html}</div>',
        unsafe_allow_html=True,
    )


def next_step_card(*, title: str, meta: str = "", risk_line: str = "") -> None:
    """Right-column recommended next step (advisory)."""
    meta_html = f'<p class="meta">{html.escape(meta)}</p>' if meta else ""
    risk_html = f'<p class="meta" style="margin-top:8px">{html.escape(risk_line)}</p>' if risk_line else ""
    st.markdown(
        f'<div class="pg-next-card"><div class="lab">Recommended next step</div>'
        f'<p class="title">{html.escape(title)}</p>{meta_html}{risk_html}</div>',
        unsafe_allow_html=True,
    )


def store_labels(df: pd.DataFrame) -> dict[str, str]:
    """store_id -> 'Benz Circle, Vijayawada · Andhra Pradesh' (falls back to the id when names are missing)."""
    if df.empty:
        return {}
    u = df[[c for c in ("store_id", "store_name", "city", "state") if c in df.columns]].drop_duplicates("store_id")
    if "state" not in u.columns:
        try:
            from components.data import load_store_master

            master = load_store_master()
            if len(master) and "state" in master.columns:
                u = u.merge(master[["store_id", "state"]], on="store_id", how="left")
        except Exception as exc:
            import logging

            logging.getLogger(__name__).debug("store master state join skipped: %s", exc)
    out = {}
    for r in u.itertuples(index=False):
        d = r._asdict()
        sid = str(d["store_id"])
        name = str(d.get("store_name") or sid)
        city = d.get("city")
        state = d.get("state")
        city_ok = city is not None and str(city) not in ("", "nan")
        state_ok = state is not None and str(state) not in ("", "nan")
        if city_ok and name != sid:
            label = f"{name}, {city}"
        else:
            label = name
        if state_ok:
            label = f"{label} · {state}"
        out[sid] = label
    return out


def split_reasons(text) -> list[tuple[str, str]]:
    out = []
    for part in str(text or "").split(" | "):
        if not part or part == "nan":
            continue
        code, _, body = part.partition(": ")
        out.append((REASON_TITLES.get(code, code.replace("_", " ").title()), body or part))
    return out


def _clip_reason_body(body: str, limit: int = 96) -> str:
    b = (body or "").strip()
    return (b[: limit - 1] + "…") if len(b) > limit else b


def reasons_html(reasons, caveats="", *, clip: int | None = 96) -> str:
    """Tag + short body. Default clips long text; pass clip=None for full evidence on Overview."""

    def _body(b: str) -> str:
        if clip is None:
            return (b or "").strip()
        return _clip_reason_body(b, clip)

    rows = [
        f'<div class="pg-why"><span class="pg-tag">{html.escape(t)}</span><span>{html.escape(_body(b))}</span></div>'
        for t, b in split_reasons(reasons)
    ]
    rows += [
        f'<div class="pg-why"><span class="pg-tag warn">{html.escape(t)}</span>'
        f"<span>{html.escape(_body(b))}</span></div>"
        for t, b in split_reasons(caveats)
    ]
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
    return f'<span class="pg-badge" style="background:{c}1f;color:{c};border:1px solid {c}55">Rank score {r:.0f}</span>'


def pct(x, nd: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{100 * x:.{nd}f}%"


def no_data_message() -> None:
    st.warning(
        "No pipeline outputs found. Run:\n\n"
        "```\npython scripts/generate_synthetic.py\npython scripts/run_pipeline.py\n```"
    )
