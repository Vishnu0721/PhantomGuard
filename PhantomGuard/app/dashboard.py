"""PhantomGuard dashboard entry point.

    streamlit run app/dashboard.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

st.set_page_config(page_title="PhantomGuard", page_icon=":material/inventory_2:", layout="wide")

from components.data import load_alerts, load_meta, pipeline_ready  # noqa: E402

pages = [
    st.Page("views/executive_overview.py", title="Executive Overview", icon=":material/dashboard:", default=True),
    st.Page("views/priority_queue.py", title="Daily Priority Queue", icon=":material/format_list_numbered:"),
    st.Page("views/sku_investigation.py", title="SKU Investigation", icon=":material/query_stats:"),
    st.Page("views/physical_inspection.py", title="Physical Inspection", icon=":material/fact_check:"),
    st.Page("views/model_evaluation.py", title="Model Evaluation", icon=":material/insights:"),
]
nav = st.navigation(pages)

with st.sidebar:
    st.markdown("### PhantomGuard")
    st.caption("Phantom stock-out detection: ranks the 20 items per store most worth a shelf check today.")
    if pipeline_ready():
        meta = load_meta()
        alerts = load_alerts()
        dates = sorted(alerts["date"].dt.date.unique())
        if dates:
            if "pg_date" not in st.session_state or st.session_state["pg_date"] not in dates:
                st.session_state["pg_date"] = dates[-1]
            st.date_input("Business date", key="pg_date", min_value=dates[0], max_value=dates[-1])
        st.caption(f"Model `{meta.get('model_version', '?')}` - detector **{meta.get('primary_detector', '?')}**")
        if meta.get("synthetic"):
            st.caption(":orange[Synthetic development data]")
    st.divider()
    st.caption("Dark mode: open the **⋮** menu (top right) → **Settings** → choose **Dark**. "
               "Choose **Custom Theme** to return to the light wIoT-style theme.")

nav.run()
