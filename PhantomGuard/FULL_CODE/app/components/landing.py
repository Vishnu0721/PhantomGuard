"""Public PhantomGuard landing — WIOT-inspired light SaaS layout; Sign in top-right."""
from __future__ import annotations

import streamlit as st

from components.ui import inject_css, logo_mark_html


def _landing_css() -> None:
    st.markdown(
        """
<style>
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none !important;}
[data-testid="stHeader"] {background:transparent !important;}
[data-testid="stAppViewContainer"] > .main,
[data-testid="stAppViewContainer"] {
  background:#F8FAFC !important;
}
.block-container {
  max-width:1120px !important;
  padding-top:0.6rem !important;
  padding-bottom:3rem !important;
}

/* —— Top nav (WIOT-like) —— */
.pg-nav {
  display:flex; align-items:center; justify-content:space-between; gap:16px;
  padding:10px 2px 8px; background:transparent;
}
.pg-nav-brand {display:flex; align-items:center; gap:10px;}
.pg-nav-brand .n {
  font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800;
  font-size:1.15rem; letter-spacing:-0.02em; color:#0B1B33;
}
.pg-nav-links {display:flex; gap:4px; flex-wrap:wrap; align-items:center; justify-content:center; flex:1;}
.pg-nav-links a {
  color:#475569; text-decoration:none; font-size:0.92rem; font-weight:600;
  padding:8px 14px; border-radius:999px; transition:background .15s, color .15s;
}
.pg-nav-links a:hover {background:#EFF6FF; color:#1D4ED8;}
.pg-pill {
  display:inline-flex; align-items:center; gap:6px;
  border-radius:999px; padding:6px 12px; font-size:0.78rem; font-weight:700;
  border:1px solid #BBF7D0; background:#ECFDF5; color:#047857;
}
.pg-pill.warn {border-color:#FDE68A; background:#FFFBEB; color:#B45309;}
.pg-pill .dot {width:7px; height:7px; border-radius:50%; background:currentColor;}

/* —— Hero —— */
.pg-hero {
  display:grid; grid-template-columns:1.15fr 0.9fr; gap:32px; align-items:center;
  padding:28px 4px 36px;
}
.pg-kicker {
  display:inline-block; font-size:0.75rem; font-weight:800; letter-spacing:0.06em;
  text-transform:uppercase; color:#2563EB; margin-bottom:10px;
}
.pg-hero h1 {
  font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800;
  font-size:clamp(2rem, 3.6vw, 2.9rem); line-height:1.12; letter-spacing:-0.03em;
  margin:0 0 14px 0; color:#0B1B33;
}
.pg-hero p.lead {
  color:#64748B; font-size:1.05rem; line-height:1.55; max-width:42ch; margin:0 0 22px 0;
}
.pg-points {display:flex; gap:16px; flex-wrap:wrap; margin-top:18px;}
.pg-points span {
  color:#047857; font-size:0.88rem; font-weight:700;
  display:inline-flex; align-items:center; gap:6px;
}
.pg-points span::before {
  content:""; width:8px; height:8px; border-radius:50%; background:#10B981; display:inline-block;
}

/* Live status card */
.pg-panel {
  background:#fff; border:1px solid #E2E8F0; border-radius:20px; padding:18px;
  box-shadow:0 12px 40px #0b183014; transition:transform .18s ease, box-shadow .18s ease;
}
.pg-panel:hover {transform:translateY(-3px); box-shadow:0 18px 48px #0b18301e;}
.pg-panel .title {
  font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800;
  color:#0B1B33; font-size:0.95rem; margin:0 0 12px 0;
}
.pg-stat {
  display:flex; justify-content:space-between; gap:12px; align-items:center;
  padding:12px 12px; border-radius:12px; background:#F8FAFC; border:1px solid #E2E8F0;
  margin-bottom:8px; transition:border-color .15s, background .15s;
}
.pg-stat:hover {border-color:#BFDBFE; background:#EFF6FF;}
.pg-stat .k {color:#64748B; font-size:0.84rem; font-weight:600;}
.pg-stat .v {color:#0B1B33; font-weight:800; font-size:0.84rem;}
.pg-dot {width:8px; height:8px; border-radius:50%; background:#10B981; display:inline-block; margin-right:8px;}
.pg-dot.warn {background:#F59E0B;}

/* Sections */
.pg-section {
  background:#fff; border:1px solid #E2E8F0; border-radius:18px;
  box-shadow:0 8px 28px #0b18300c; padding:28px 26px; margin:16px 0;
}
.pg-section .eyebrow {
  color:#2563EB; font-size:0.72rem; font-weight:800; letter-spacing:0.08em; text-transform:uppercase;
}
.pg-section h2 {
  font-family:"Plus Jakarta Sans","Inter",sans-serif; font-weight:800;
  font-size:1.4rem; letter-spacing:-0.02em; color:#0B1B33; margin:6px 0 8px 0;
}
.pg-section .sub {color:#64748B; margin:0 0 18px 0; max-width:62ch;}
.pg-grid {display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px;}
.pg-card-soft {
  border:1px solid #E2E8F0; background:#F8FAFC; border-radius:14px; padding:16px;
  transition:transform .15s, border-color .15s, box-shadow .15s;
}
.pg-card-soft:hover {transform:translateY(-2px); border-color:#BFDBFE; box-shadow:0 8px 20px #2563eb12;}
.pg-card-soft h3 {margin:0 0 6px 0; color:#0B1B33; font-size:1rem;}
.pg-card-soft p {margin:0; color:#475569; font-size:0.9rem; line-height:1.45;}
.pg-steps {display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px;}
.pg-step {
  border-left:3px solid #2563EB; background:#EFF6FF; border-radius:12px; padding:14px;
  transition:transform .15s, background .15s;
}
.pg-step:hover {transform:translateY(-2px); background:#DBEAFE;}
.pg-step .n {color:#2563EB; font-weight:800; font-size:0.75rem; letter-spacing:0.04em;}
.pg-step h3 {margin:6px 0 4px; color:#0B1B33; font-size:0.95rem;}
.pg-step p {margin:0; color:#475569; font-size:0.85rem; line-height:1.4;}
.pg-foot {color:#94A3B8; font-size:0.8rem; text-align:center; padding:18px 8px 8px;}

div[class*="st-key-pg_cta_row"] .stButton > button {
  border-radius:10px !important; font-weight:700 !important; min-height:2.6rem;
}
div[class*="st-key-pg_nav_actions"] .stButton > button {
  border-radius:999px !important; font-weight:700 !important;
}

@media (max-width:900px) {
  .pg-hero, .pg-grid, .pg-steps {grid-template-columns:1fr;}
  .pg-nav {flex-wrap:wrap;}
  .pg-nav-links {justify-content:flex-start; order:3; width:100%;}
}
</style>
        """,
        unsafe_allow_html=True,
    )


def render_landing(*, smtp_ready: bool = False, mail_label: str | None = None) -> None:
    inject_css()
    _landing_css()

    label = mail_label or ("Mail ready" if smtp_ready else "Mail setup needed")
    pill_class = "pg-pill" if smtp_ready else "pg-pill warn"

    st.markdown(
        f"""
<div class="pg-nav">
  <div class="pg-nav-brand">
    <div class="pg-logo">{logo_mark_html()}</div>
    <div class="n">PhantomGuard</div>
  </div>
  <div class="pg-nav-links">
    <a href="#home">Home</a>
    <a href="#about">About</a>
    <a href="#product">Product</a>
    <a href="#security">Security</a>
    <a href="#start">Quick start</a>
  </div>
  <div class="{pill_class}"><span class="dot"></span>{label}</div>
</div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(key="pg_nav_actions"):
        _, mid, right = st.columns([4.2, 1.1, 1.15])
        with mid:
            st.caption("")
        with right:
            if st.button("Sign in", type="primary", width="stretch", key="pg_landing_signin_top"):
                st.session_state["pg_show_login"] = True
                st.rerun()

    st.markdown(
        """
<div class="pg-hero" id="home" style="grid-template-columns:1fr;">
  <div>
    <div class="pg-kicker">Retail inventory intelligence</div>
    <h1>Catch phantom stock-outs before they cost the aisle.</h1>
    <p class="lead">
      PhantomGuard ranks the next shelf checks for each store, explains why an item was flagged,
      and records inspections without silently rewriting inventory history.
    </p>
  </div>
</div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(key="pg_cta_row"):
        c1, c2, _ = st.columns([1.35, 1.15, 2.2])
        with c1:
            if st.button("Sign in to workspace →", type="primary", width="stretch", key="pg_landing_cta"):
                st.session_state["pg_show_login"] = True
                st.rerun()
        with c2:
            if st.button("View product tour", width="stretch", key="pg_landing_tour"):
                st.session_state["pg_landing_jump"] = "product"
                st.info("Scroll to **Product** below — queue → inspect → review.")

    st.markdown(
        """
<div class="pg-points">
  <span>Secure</span><span>Store-scoped</span><span>Human-in-the-loop</span>
</div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown(
        """
<div class="pg-section" id="about">
  <div class="eyebrow">About</div>
  <h2>Built for store ops and loss prevention</h2>
  <p class="sub">A trustworthy shortlist for a fixed labor budget — not another opaque model scoreboard.</p>
  <div class="pg-grid">
    <div class="pg-card-soft"><h3>What it solves</h3><p>System stock stays positive while the shelf is empty, misplaced, or damaged. PhantomGuard prioritizes those gaps each day.</p></div>
    <div class="pg-card-soft"><h3>What it never does</h3><p>No auto write-off, no automatic theft claim, no silent rewrite of inspection history, and no retrain from a click.</p></div>
  </div>
</div>
<div class="pg-section" id="product">
  <div class="eyebrow">How it works</div>
  <h2>From signal to shelf check</h2>
  <p class="sub">One operator path from overnight scores to a counted, reviewable outcome.</p>
  <div class="pg-steps">
    <div class="pg-step"><div class="n">01</div><h3>Prioritize</h3><p>Top-K actionable alerts per store-day; weak data signals stay quarantined.</p></div>
    <div class="pg-step"><div class="n">02</div><h3>Explain</h3><p>Short reasons and next actions managers can use on the floor.</p></div>
    <div class="pg-step"><div class="n">03</div><h3>Inspect</h3><p>Record outcome and counts — attributed to the signed-in user.</p></div>
    <div class="pg-step"><div class="n">04</div><h3>Govern</h3><p>Dual-count, adjustment proposals, and LP escalation stay human-approved.</p></div>
  </div>
</div>
<div class="pg-section" id="security">
  <div class="eyebrow">Security</div>
  <h2>Roles and secrets stay server-side</h2>
  <p class="sub">The browser never assigns permissions. Email OTP confirms identity; the identity DB assigns the role.</p>
  <div class="pg-grid">
    <div class="pg-card-soft"><h3>Email OTP</h3><p>Work email + one-time code. Role menu confirms intent only.</p></div>
    <div class="pg-card-soft"><h3>Store scope</h3><p>Managers and LP only see authorized stores on every query.</p></div>
    <div class="pg-card-soft"><h3>Append-only audits</h3><p>Inspections and reviews are new events — history is not silently overwritten.</p></div>
    <div class="pg-card-soft"><h3>Scoring firewall</h3><p>Login and floor actions never rewrite official predictions.</p></div>
  </div>
</div>
<div class="pg-section" id="start">
  <div class="eyebrow">Quick start</div>
  <h2>From provisioned access to a live queue</h2>
  <p class="sub">Administrator creates your account → you sign in with OTP → work your store’s actionable list.</p>
  <div class="pg-steps">
    <div class="pg-step"><div class="n">01</div><h3>Get provisioned</h3><p>Real work email + role + store access.</p></div>
    <div class="pg-step"><div class="n">02</div><h3>Sign in</h3><p>Choose role, request code, verify from inbox.</p></div>
    <div class="pg-step"><div class="n">03</div><h3>Open the queue</h3><p>Actionable lane first; quarantine stays out of floor cases.</p></div>
    <div class="pg-step"><div class="n">04</div><h3>Close the loop</h3><p>Inspect, dual-count when required, let LP review escalations.</p></div>
  </div>
</div>
<div class="pg-foot">PhantomGuard · inventory investigation · human approval required for consequential actions</div>
        """,
        unsafe_allow_html=True,
    )
