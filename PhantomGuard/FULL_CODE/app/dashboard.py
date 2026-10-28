"""PhantomGuard dashboard entry point.

    streamlit run app/dashboard.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from components.ui import LOGO_PNG, inject_css, logo_mark_html  # noqa: E402

st.set_page_config(page_title="PhantomGuard", layout="wide", initial_sidebar_state="expanded",
                   page_icon=str(LOGO_PNG) if LOGO_PNG.exists() else ":material/inventory_2:")

from components.data import load_alerts, load_data_freshness, load_meta, pipeline_ready  # noqa: E402

pages = [
    st.Page("views/executive_overview.py", title="Executive Overview", icon=":material/dashboard:", default=True),
    st.Page("views/priority_queue.py", title="Daily Priority Queue", icon=":material/format_list_numbered:"),
    st.Page("views/sku_investigation.py", title="SKU Investigation", icon=":material/query_stats:"),
    st.Page("views/physical_inspection.py", title="Physical Inspection", icon=":material/fact_check:"),
    st.Page("views/sales_opportunities.py", title="Sales Opportunities", icon=":material/trending_down:"),
    st.Page("views/model_evaluation.py", title="Model Evaluation", icon=":material/insights:"),
    st.Page("views/savings_calculator.py", title="Savings Calculator", icon=":material/calculate:"),
]
nav = st.navigation(pages, position="hidden")

with st.sidebar:
    inject_css()
    st.markdown(
        f'<div class="pg-brand"><div class="pg-logo">{logo_mark_html()}</div>'
        f'<div><div class="n">PhantomGuard</div>'
        f'<div class="s">Smarter Stores. Less Losses.</div></div></div>',
        unsafe_allow_html=True,
    )
    for p in pages:
        st.page_link(p)
    st.divider()
    if pipeline_ready():
        meta = load_meta()
        alerts = load_alerts()
        dates = sorted(alerts["date"].dt.date.unique())
        if dates:
            if "pg_date" not in st.session_state or st.session_state["pg_date"] not in dates:
                st.session_state["pg_date"] = dates[-1]
            st.date_input("Business date", key="pg_date", min_value=dates[0], max_value=dates[-1],
                          format="DD/MM/YYYY")
        n_stores = alerts["store_id"].nunique()
        data_kind = "Synthetic dataset" if meta.get("synthetic") else "Supplied dataset"
        fresh = load_data_freshness(st.session_state.get("pg_date", dates[-1] if dates else None))
        st.markdown(f'<div class="pg-side">{data_kind} &middot; {n_stores} stores<br>'
                    f'Detector <b>{meta.get("primary_detector", "?")}</b> &middot; '
                    f'top {meta.get("top_k", 20)} per store<br>'
                    f'Model {meta.get("model_version", "?")}<br>'
                    f'<span class="pg-rail-hide">Data · {fresh["summary"]}</span></div>',
                    unsafe_allow_html=True)
    st.divider()
    st.caption("Theme: **⋮** menu → Settings.")

nav.run()
