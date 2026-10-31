"""PhantomGuard dashboard entry point.

streamlit run app/dashboard.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

# FULL_CODE (src.*) and app/ (components.*) must both resolve for multipage runs.
_APP_DIR = Path(__file__).resolve().parent
_CODE_ROOT = _APP_DIR.parent
for _p in (_CODE_ROOT, _APP_DIR):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)

from components.ui import LOGO_PNG, inject_css, logo_mark_html  # noqa: E402

st.set_page_config(
    page_title="PhantomGuard",
    layout="wide",
    initial_sidebar_state="expanded",
    page_icon=str(LOGO_PNG) if LOGO_PNG.exists() else ":material/inventory_2:",
)

from components.access import ensure_bootstrap_admin, require_authentication, role_label, sign_out  # noqa: E402
from components.data import (  # noqa: E402
    load_alert_sidebar_index,
    load_data_freshness,
    load_meta,
    pipeline_ready,
)

from src.auth import PAGE_PERMISSION, has_permission  # noqa: E402

# Auth wall before any business page.
_bootstrap = ensure_bootstrap_admin()
user = require_authentication(bootstrap_hint=_bootstrap)

pages = [
    st.Page("views/executive_overview.py", title="Executive Overview", icon=":material/dashboard:", default=True),
    st.Page("views/priority_queue.py", title="Daily Priority Queue", icon=":material/format_list_numbered:"),
    st.Page("views/chain_investigations.py", title="Chain Investigations", icon=":material/hub:"),
    st.Page("views/sku_investigation.py", title="SKU Investigation", icon=":material/query_stats:"),
    st.Page("views/physical_inspection.py", title="Physical Inspection", icon=":material/fact_check:"),
    st.Page("views/sales_opportunities.py", title="Sales Opportunities", icon=":material/trending_down:"),
    st.Page("views/model_evaluation.py", title="Model Evaluation", icon=":material/insights:"),
    st.Page("views/savings_calculator.py", title="Savings Calculator", icon=":material/calculate:"),
    st.Page("views/admin_users.py", title="User Administration", icon=":material/manage_accounts:"),
]

# Hide pages the role cannot open (UI only — each page also calls require_page).
_visible = []
for p in pages:
    title_to_key = {
        "Executive Overview": "executive_overview",
        "Daily Priority Queue": "priority_queue",
        "Chain Investigations": "chain_investigations",
        "SKU Investigation": "sku_investigation",
        "Physical Inspection": "physical_inspection",
        "Sales Opportunities": "sales_opportunities",
        "Model Evaluation": "model_evaluation",
        "Savings Calculator": "savings_calculator",
        "User Administration": "admin_users",
    }
    page_key = title_to_key.get(p.title, "")
    perm = PAGE_PERMISSION.get(page_key)
    if perm and has_permission(user.get("role", ""), perm):
        _visible.append(p)
if not _visible:
    _visible = pages[:1]

nav = st.navigation(_visible, position="hidden")

with st.sidebar:
    inject_css()
    st.markdown(
        f'<div class="pg-brand"><div class="pg-logo">{logo_mark_html()}</div>'
        f'<div><div class="n">PhantomGuard</div>'
        f'<div class="s">Smarter Stores. Less Losses.</div></div></div>',
        unsafe_allow_html=True,
    )
    for p in _visible:
        st.page_link(p)
    st.divider()
    st.caption(f"**{user.get('display_name') or user.get('email')}**")
    st.caption(f"{role_label(user)}")
    if st.button("Sign out", key="pg_sign_out", width="stretch"):
        sign_out()
        st.rerun()
    st.divider()
    if pipeline_ready():
        meta = load_meta()
        # PERF: sidebar used to load full alerts.parquet (~260k rows × 55 cols) on every
        # page change. Use a cached date/store index only.
        from components.access import filter_stores_frame

        idx = filter_stores_frame(load_alert_sidebar_index(), user)
        dates = sorted(idx["date"].dt.date.unique()) if len(idx) else []
        if dates:
            if "pg_date" not in st.session_state or st.session_state["pg_date"] not in dates:
                st.session_state["pg_date"] = dates[-1]
            st.date_input("Business date", key="pg_date", min_value=dates[0], max_value=dates[-1], format="DD/MM/YYYY")
        n_stores = int(idx["store_id"].nunique()) if len(idx) else 0
        data_kind = "Synthetic dataset" if meta.get("synthetic") else "Supplied dataset"
        fresh = load_data_freshness(st.session_state.get("pg_date", dates[-1] if dates else None))
        health_note = ""
        try:
            from components.data import get_paths

            from src.utils import read_json

            hp = get_paths().reports / "ops_health.json"
            if hp.exists():
                h = read_json(hp, default={}) or {}
                if h.get("stale"):
                    health_note = "<br><span style='color:#B91C1C'>Scores may be stale — run nightly ops.</span>"
                elif h.get("ok"):
                    health_note = f"<br>Ops health · {h.get('generated_at', '')[:16]}"
        except Exception as exc:
            import logging

            logging.getLogger(__name__).debug("ops_health sidebar note skipped: %s", exc)
        st.markdown(
            f'<div class="pg-side">{data_kind} &middot; {n_stores} stores<br>'
            f"Detector <b>{meta.get('primary_detector', '?')}</b> &middot; "
            f"top {meta.get('top_k', 20)} per store<br>"
            f"Model {meta.get('model_version', '?')}<br>"
            f'<span class="pg-rail-hide">Data · {fresh["summary"]}</span>'
            f"{health_note}</div>",
            unsafe_allow_html=True,
        )
    st.divider()
    st.caption("Theme: **⋮** menu → Settings.")

nav.run()
