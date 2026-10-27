"""Home. Explains the product and holds the sign-in. No shelf check is recorded here."""
from __future__ import annotations

import html

import pandas as pd
import plotly.express as px
import streamlit as st

from components.data import get_auth_store, load_alerts, load_meta, pipeline_ready
from components.session import can_record, current_user, role_label, sign_out
from components.ui import COLORS, LOGO_SVG, footnote, kpi_strip, landing_shell, section, store_labels
from src.auth import INSPECTOR

landing_shell()
auth = get_auth_store()
user = current_user()

st.markdown(
    f'<div class="pg-brand pg-top"><div class="pg-logo">{LOGO_SVG or "PG"}</div>'
    '<div><div class="n">PhantomGuard</div><div class="s">Shelf availability</div></div></div>',
    unsafe_allow_html=True)

left, right = st.columns([1.45, 1], gap="large")
with left:
    st.markdown(
        '<div class="pg-head pg-hero"><div>'
        '<div class="pg-eyebrow">Phantom stock-out detection</div>'
        '<div class="pg-title">The system can show stock while the shelf is empty.</div>'
        '<div class="pg-sub">Nothing sells, and nothing is reordered, because the stock record looks fine. '
        'Each morning PhantomGuard ranks the checks worth making. It does not decide the cause, and it does '
        'not write stock off.</div>'
        '<div class="pg-chips" style="margin-top:14px">'
        '<span class="pg-chip brand">Up to 20 checks</span>'
        '<span class="pg-chip">Rank score, not a probability</span>'
        '<span class="pg-chip">No stock write-off</span>'
        '</div></div></div>',
        unsafe_allow_html=True)
with right, st.container(key="card_login"):
    section("Sign in", "On this machine")
    if auth.notice:
        st.error(auth.notice)
    elif user:
        st.markdown(f"Signed in as **{html.escape(user['display_name'])}** · {html.escape(role_label(user))}.")
        st.caption("A reviewer can read every page. A floor inspector can also save a shelf count.")
        nxt = "views/priority_queue.py" if can_record(user) else "views/executive_overview.py"
        label = "Open today's checks" if can_record(user) else "Open the overview"
        if st.button(label, type="primary", width="stretch"):
            st.switch_page(nxt)
        if st.button("Sign out", width="stretch"):
            sign_out()
            st.rerun()
    else:
        with st.form("sign_in", border=False):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
        if submitted:
            found = auth.authenticate(username, password)
            if found is None:
                st.error("Those credentials were not recognised.")
            else:
                st.session_state["pg_user"] = found
                nxt = "views/priority_queue.py" if found["role"] == INSPECTOR else "views/executive_overview.py"
                st.switch_page(nxt)
        if auth.demo_logins:
            rows = "".join(
                f'<div class="pg-demo"><b>{html.escape(item["display_name"])}</b>'
                f'<span><code>{html.escape(item["username"])}</code> · '
                f'<code>{html.escape(item["password"])}</code></span></div>'
                for item in auth.demo_logins)
            st.markdown(f'<div class="pg-demos">{rows}</div>', unsafe_allow_html=True)
            st.caption("Synthetic demo accounts. Not production access.")
        elif not auth.notice:
            st.caption("Set the reviewer and inspector passwords in .env, then restart the app.")

st.write("")
section("From a silent shelf to a check", "Four stops, in this order")
steps = [
    ("1", "Daily list", "Up to 20 checks per store, ordered by rank score. The score is a 0–100 ordering, not a probability."),
    ("2", "One item", "Sales, expected demand and recorded stock on one chart. Recorded stock does not prove the item is on the shelf."),
    ("3", "Shelf count", "A floor inspector records what was found. A confirmed gap is for that item only."),
    ("4", "Annual estimate", "The savings page keeps its formula visible. A confirmed gap is not added to it."),
]
cols = st.columns(4)
for col, (n, title, body) in zip(cols, steps):
    col.markdown(
        f'<div class="pg-card"><div class="label">Step {html.escape(n)}</div>'
        f'<div class="value" style="font-size:1.05rem">{html.escape(title)}</div>'
        f'<div class="sub">{html.escape(body)}</div></div>',
        unsafe_allow_html=True)

st.write("")
section("What the list will not do")
limits = [
    ("Possible, not confirmed", "A cause hint is a pattern in the data. The shelf check decides the cause."),
    ("One supply issue", "An item quiet in other stores is listed once. It is not a check in every store."),
    ("No stock write-off", "Saving a count records what was found. The app does not change on-hand stock."),
]
boxes = st.columns(3)
for col, (title, body) in zip(boxes, limits):
    with col.container(border=True):
        st.markdown(f"**{title}**")
        st.caption(body)

st.write("")
if pipeline_ready():
    meta, alerts = load_meta(), load_alerts()
    day = pd.Timestamp(alerts["date"].max()) if len(alerts) else None
    today = alerts[alerts["date"] == day] if day is not None else alerts
    with st.container(key="card_today"):
        section("Latest list", day.strftime("%d %b %Y") if day is not None else "")
        kpi_strip([
            ("Shelf checks", f"{len(today):,}", f"{today['store_id'].nunique() if len(today) else 0} stores"),
            ("Detector", str(meta.get("primary_detector", "—")), f"top {meta.get('top_k', 20)} per store"),
            ("Rank score", "0–100", "an ordering, not a probability"),
            ("Data", "Synthetic" if meta.get("synthetic") else "Supplied", str(meta.get("model_version", ""))),
        ])
        if len(today):
            names = store_labels(today)
            by_store = (today.groupby("store_id").size().rename("checks").reset_index()
                        .sort_values("checks", ascending=False))
            by_store["Store"] = by_store["store_id"].map(names)
            fig = px.bar(by_store, x="Store", y="checks", text="checks",
                         color_discrete_sequence=[COLORS["blue"]], labels={"checks": "Checks"})
            fig.update_traces(textposition="outside", cliponaxis=False, marker_line_width=0)
            fig.update_layout(height=260, margin=dict(t=16, b=4), xaxis_title=None, yaxis_title=None,
                              yaxis=dict(visible=False))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
else:
    st.info("The shelf-check list is not built yet. From this folder run `python scripts/run_pipeline.py`, "
            "then reload Home.")

footnote(load_meta() if pipeline_ready() else None,
         "Sign-in is a local gate with two roles. It is not production authentication, and it does not change "
         "on-hand stock.")
