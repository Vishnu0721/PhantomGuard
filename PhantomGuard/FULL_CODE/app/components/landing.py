"""Public PhantomGuard landing — full-width responsive SaaS layout (product blue theme).

Structure follows the challenge-style reference (hero + visual, four detectors, savings, footer)
but keeps PhantomGuard identity: navy/blue, honest ops copy, Sign in CTAs (not purple demo marketing).
"""

from __future__ import annotations

import streamlit as st

from components.ui import inject_css, logo_mark_html


def _landing_css() -> None:
    st.markdown(
        """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap');

[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"] {display:none !important;}
[data-testid="stHeader"] {background:transparent !important;}
[data-testid="stAppViewContainer"] > .main,
[data-testid="stAppViewContainer"] {
  background:#F1F5F9 !important;
}
/* Full-bleed desktop: edge padding only — no narrow centered “card” page */
.block-container {
  max-width:100% !important;
  width:100% !important;
  padding-top:0.35rem !important;
  padding-bottom:2.5rem !important;
  padding-left:clamp(1rem, 3.5vw, 3.5rem) !important;
  padding-right:clamp(1rem, 3.5vw, 3.5rem) !important;
}

.pg-shell {width:100%;}

/* —— Motion (presence, not noise) —— */
@keyframes pg-fade-up {
  from {opacity:0; transform:translateY(14px);}
  to {opacity:1; transform:translateY(0);}
}
@keyframes pg-float {
  0%,100% {transform:translateY(0);}
  50% {transform:translateY(-6px);}
}
@keyframes pg-pulse-soft {
  0%,100% {box-shadow:0 16px 48px #0b183014, 0 0 0 0 #2563eb33;}
  50% {box-shadow:0 20px 52px #0b18301a, 0 0 0 6px #2563eb00;}
}
@keyframes pg-ghost-glow {
  0%,100% {border-color:#93C5FD; background:#EFF6FF;}
  50% {border-color:#60A5FA; background:#DBEAFE;}
}
@keyframes pg-dot {
  0%,100% {opacity:1;}
  50% {opacity:0.45;}
}
@media (prefers-reduced-motion: reduce) {
  .pg-anim, .pg-viz, .pg-sku.ghost, .pg-pill .dot, .pg-det, .pg-save {
    animation:none !important; transition:none !important;
  }
}

/* —— Nav —— */
.pg-nav {
  display:flex; align-items:center; justify-content:space-between; gap:16px;
  padding:14px 0 10px; width:100%;
  animation:pg-fade-up .45s ease both;
}
.pg-nav-brand {display:flex; align-items:center; gap:10px; flex-shrink:0;}
.pg-nav-brand .n {
  font-family:"Plus Jakarta Sans",sans-serif; font-weight:800;
  font-size:1.2rem; letter-spacing:-0.02em; color:#0B1B33;
}
.pg-nav-links {
  display:flex; gap:6px; flex-wrap:wrap; align-items:center; justify-content:center; flex:1;
}
.pg-nav-links a {
  color:#475569; text-decoration:none; font-size:0.92rem; font-weight:600;
  padding:8px 14px; border-radius:999px; transition:background .15s, color .15s;
}
.pg-nav-links a:hover {background:#EFF6FF; color:#1D4ED8;}
.pg-pill {
  display:inline-flex; align-items:center; gap:6px; flex-shrink:0;
  border-radius:999px; padding:6px 12px; font-size:0.78rem; font-weight:700;
  border:1px solid #BBF7D0; background:#ECFDF5; color:#047857;
}
.pg-pill.warn {border-color:#FDE68A; background:#FFFBEB; color:#B45309;}
.pg-pill .dot {
  width:7px; height:7px; border-radius:50%; background:currentColor;
  animation:pg-dot 1.8s ease-in-out infinite;
}

div[class*="st-key-pg_nav_actions"] {
  margin-top:-2.4rem !important; margin-bottom:0.4rem !important;
}
div[class*="st-key-pg_nav_actions"] .stButton > button {
  border-radius:999px !important; font-weight:700 !important; min-height:2.45rem;
  transition:transform .15s ease, box-shadow .15s ease !important;
}
div[class*="st-key-pg_nav_actions"] .stButton > button:hover {
  transform:translateY(-1px); box-shadow:0 8px 18px #2563eb33 !important;
}

/* —— Hero —— */
.pg-hero {
  display:grid; grid-template-columns:minmax(0,1.05fr) minmax(0,0.95fr);
  gap:clamp(20px, 3vw, 40px); align-items:center;
  padding:18px 0 28px; width:100%;
}
.pg-hero > div:first-child {animation:pg-fade-up .55s ease .05s both;}
.pg-hero > .pg-viz {animation:pg-fade-up .6s ease .12s both, pg-float 5.5s ease-in-out 0.8s infinite;}
.pg-kicker {
  display:inline-block; font-size:0.75rem; font-weight:800; letter-spacing:0.06em;
  text-transform:uppercase; color:#2563EB; margin-bottom:12px;
}
.pg-hero h1 {
  font-family:"Plus Jakarta Sans",sans-serif; font-weight:800;
  font-size:clamp(2rem, 4.2vw, 3.15rem); line-height:1.1; letter-spacing:-0.03em;
  margin:0 0 14px 0; color:#0B1B33; max-width:18ch;
}
.pg-hero p.lead {
  color:#64748B; font-size:1.05rem; line-height:1.55; max-width:46ch; margin:0 0 8px 0;
}
.pg-points {display:flex; gap:14px; flex-wrap:wrap; margin:16px 0 4px;}
.pg-points span {
  color:#047857; font-size:0.88rem; font-weight:700;
  display:inline-flex; align-items:center; gap:6px;
}
.pg-points span::before {
  content:""; width:8px; height:8px; border-radius:50%; background:#10B981; display:inline-block;
}

/* Hero visual — system shelf mock (dominant right plane) */
.pg-viz {
  background:#fff; border:1px solid #E2E8F0; border-radius:20px; padding:16px 16px 14px;
  box-shadow:0 16px 48px #0b183014; width:100%;
  will-change:transform;
}
.pg-viz:hover {animation-play-state:paused;}
.pg-viz-tabs {display:flex; gap:8px; margin-bottom:12px;}
.pg-viz-tabs span {
  font-size:0.78rem; font-weight:700; padding:6px 12px; border-radius:999px; color:#64748B;
  border:1px solid #E2E8F0; background:#F8FAFC; transition:background .15s, color .15s, border-color .15s;
}
.pg-viz-tabs span.on {background:#EFF6FF; border-color:#BFDBFE; color:#1D4ED8;}
.pg-viz-grid {
  display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px;
}
.pg-sku {
  border:1px solid #E2E8F0; border-radius:12px; padding:10px 10px 8px; background:#F8FAFC;
  min-height:72px; transition:transform .15s ease, border-color .15s;
}
.pg-sku:hover {transform:translateY(-2px);}
.pg-sku.ghost {
  background:#EFF6FF; border-color:#93C5FD;
  box-shadow:inset 0 0 0 1px #BFDBFE;
  animation:pg-ghost-glow 2.8s ease-in-out infinite;
}
.pg-sku.ghost:nth-child(3) {animation-delay:.4s;}
.pg-sku.ghost:nth-child(6) {animation-delay:.8s;}
.pg-sku .nm {font-size:0.78rem; font-weight:700; color:#0B1B33; margin:0 0 4px;}
.pg-sku .qty {font-size:1.15rem; font-weight:800; color:#0B1B33; letter-spacing:-0.02em;}
.pg-sku.ghost .qty {color:#1D4ED8;}
.pg-sku .hint {font-size:0.68rem; color:#64748B; margin-top:2px;}
.pg-viz-foot {
  margin-top:12px; padding:10px 12px; border-radius:12px; background:#0B1B33; color:#E2E8F0;
  font-size:0.82rem; line-height:1.4;
}
.pg-viz-foot strong {color:#fff;}

div[class*="st-key-pg_cta_row"] {
  margin:0.35rem 0 0.6rem !important; max-width:520px;
  animation:pg-fade-up .55s ease .18s both;
}
div[class*="st-key-pg_cta_row"] .stButton > button {
  border-radius:12px !important; font-weight:700 !important; min-height:2.75rem;
  transition:transform .15s ease, box-shadow .15s ease !important;
}
div[class*="st-key-pg_cta_row"] .stButton > button:hover {
  transform:translateY(-2px); box-shadow:0 10px 22px #2563eb2e !important;
}

/* —— Sections —— */
.pg-band {
  width:100%; padding:28px 0 8px;
}
.pg-band.alt {background:transparent;}
.pg-section-head {text-align:center; margin:0 auto 22px; max-width:52rem;}
.pg-section-head .eyebrow {
  color:#2563EB; font-size:0.72rem; font-weight:800; letter-spacing:0.08em; text-transform:uppercase;
}
.pg-section-head h2 {
  font-family:"Plus Jakarta Sans",sans-serif; font-weight:800;
  font-size:clamp(1.45rem, 2.4vw, 1.85rem); letter-spacing:-0.02em; color:#0B1B33;
  margin:8px 0 10px;
}
.pg-section-head .sub {color:#64748B; margin:0 auto; max-width:46ch; line-height:1.5;}

.pg-detectors {
  display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:14px; width:100%;
}
.pg-det {
  border:1px solid #E2E8F0; background:#fff; border-radius:16px; padding:18px 16px;
  min-height:100%; transition:transform .18s, box-shadow .18s;
  animation:pg-fade-up .5s ease both;
}
.pg-det:nth-child(1) {animation-delay:.05s;}
.pg-det:nth-child(2) {animation-delay:.12s;}
.pg-det:nth-child(3) {animation-delay:.19s;}
.pg-det:nth-child(4) {animation-delay:.26s;}
.pg-det:hover {transform:translateY(-4px); box-shadow:0 14px 32px #0b183016;}
.pg-det h3 {
  font-family:"Plus Jakarta Sans",sans-serif; margin:0 0 8px; color:#0B1B33; font-size:1.05rem; font-weight:800;
}
.pg-det p {margin:0 0 12px; color:#475569; font-size:0.9rem; line-height:1.45;}
.pg-det .chip {
  display:block; border-radius:10px; padding:10px 12px; font-size:0.8rem; font-weight:600;
  background:#EFF6FF; color:#1E3A8A; line-height:1.35;
}
.pg-det.hybrid {
  background:linear-gradient(165deg,#1D4ED8 0%,#1E3A8A 100%);
  border-color:transparent; color:#fff;
}
.pg-det.hybrid h3, .pg-det.hybrid p {color:#F8FAFC;}
.pg-det.hybrid .chip {background:rgba(255,255,255,.14); color:#EFF6FF;}

/* Savings band */
.pg-save {
  display:grid; grid-template-columns:minmax(0,1.1fr) minmax(0,0.9fr); gap:0;
  background:#fff; border:1px solid #E2E8F0; border-radius:20px; overflow:hidden;
  box-shadow:0 12px 40px #0b183010; width:100%;
  animation:pg-fade-up .55s ease .1s both;
  transition:box-shadow .2s ease, transform .2s ease;
}
.pg-save:hover {box-shadow:0 18px 48px #0b183018; transform:translateY(-2px);}
.pg-save-left {padding:24px 22px; border-right:1px solid #E2E8F0; background:#F8FAFC;}
.pg-save-right {padding:24px 22px; display:flex; flex-direction:column; justify-content:center;}
.pg-save h3 {
  font-family:"Plus Jakarta Sans",sans-serif; font-weight:800; color:#0B1B33;
  font-size:1.15rem; margin:0 0 14px;
}
.pg-assump {display:grid; gap:10px;}
.pg-assump .row {
  display:flex; justify-content:space-between; gap:12px; align-items:center;
  font-size:0.88rem; color:#475569; font-weight:600;
  padding:8px 10px; border-radius:10px; background:#fff; border:1px solid #E2E8F0;
}
.pg-assump .row b {color:#0B1B33; font-variant-numeric:tabular-nums;}
.pg-benefit {
  font-family:"Plus Jakarta Sans",sans-serif; font-weight:800; font-size:clamp(2rem, 3.5vw, 2.6rem);
  color:#047857; letter-spacing:-0.03em; margin:0 0 6px;
  animation:pg-fade-up .6s ease .25s both;
}
.pg-benefit-label {color:#64748B; font-size:0.9rem; font-weight:600; margin:0 0 14px;}
.pg-lines {display:grid; gap:8px;}
.pg-lines .row {
  display:flex; justify-content:space-between; font-size:0.88rem; color:#475569; font-weight:600;
}
.pg-lines .row b {color:#0B1B33;}
.pg-save-note {margin-top:14px; font-size:0.78rem; color:#94A3B8; line-height:1.4;}

/* Ops strip */
.pg-ops {
  display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; width:100%; margin-top:8px;
}
.pg-ops .cell {
  border:1px solid #E2E8F0; background:#fff; border-radius:14px; padding:16px;
}
.pg-ops h3 {margin:0 0 6px; color:#0B1B33; font-size:0.95rem; font-weight:800;}
.pg-ops p {margin:0; color:#475569; font-size:0.85rem; line-height:1.4;}

.pg-foot {
  display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap;
  color:#94A3B8; font-size:0.8rem; padding:28px 0 8px; border-top:1px solid #E2E8F0; margin-top:28px;
}
.pg-foot .brand {display:flex; align-items:center; gap:8px; font-weight:700; color:#64748B;}

@media (max-width:1100px) {
  .pg-detectors, .pg-ops {grid-template-columns:repeat(2,minmax(0,1fr));}
}
@media (max-width:900px) {
  .pg-hero, .pg-save {grid-template-columns:1fr;}
  .pg-save-left {border-right:none; border-bottom:1px solid #E2E8F0;}
  .pg-nav {flex-wrap:wrap;}
  .pg-nav-links {order:3; width:100%; justify-content:flex-start;}
  div[class*="st-key-pg_nav_actions"] {margin-top:0.25rem !important;}
  .pg-hero h1 {max-width:none;}
  .pg-viz-grid {grid-template-columns:repeat(2,minmax(0,1fr));}
}
@media (max-width:560px) {
  .pg-detectors, .pg-ops {grid-template-columns:1fr;}
  .pg-viz-grid {grid-template-columns:1fr 1fr;}
  div[class*="st-key-pg_cta_row"] {max-width:100%;}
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

    nav_brand, nav_links, nav_pill, nav_btn = st.columns([1.4, 2.6, 1.15, 0.95], vertical_alignment="center")
    with nav_brand:
        st.markdown(
            f'<div class="pg-nav-brand"><div class="pg-logo">{logo_mark_html()}</div>'
            f'<div class="n">PhantomGuard</div></div>',
            unsafe_allow_html=True,
        )
    with nav_links:
        st.markdown(
            '<div class="pg-nav-links">'
            '<a href="#home">Try it</a>'
            '<a href="#detectors">How it works</a>'
            '<a href="#savings">Savings</a>'
            '<a href="#ops">Ops</a>'
            "</div>",
            unsafe_allow_html=True,
        )
    with nav_pill:
        st.markdown(
            f'<div class="{pill_class}" style="justify-content:center"><span class="dot"></span>{label}</div>',
            unsafe_allow_html=True,
        )
    with nav_btn:
        if st.button("Sign in", type="primary", width="stretch", key="pg_landing_signin_top"):
            st.session_state["pg_show_login"] = True
            st.rerun()

    hero_copy, hero_viz = st.columns([1.05, 0.95], gap="large")
    with hero_copy:
        st.markdown(
            """
<div id="home">
  <div class="pg-kicker">PhantomGuard</div>
  <h1 style="font-family:'Plus Jakarta Sans',sans-serif;font-weight:800;letter-spacing:-0.03em;
             color:#0B1B33;font-size:clamp(1.75rem,3.4vw,2.55rem);line-height:1.15;margin:8px 0 12px 0;
             max-width:18ch">The shelf is empty. The system says 14 left.</h1>
  <p class="lead" style="color:#475569;font-size:1.05rem;line-height:1.55;max-width:42ch;margin:0 0 14px 0">
      Ghost stock is when records and reality disagree. PhantomGuard ranks the next shelf checks
      for each store, explains why an item was flagged, and records inspections without silently
      rewriting inventory history.
  </p>
  <div class="pg-points">
      <span>Secure</span><span>Store-scoped</span><span>Human-in-the-loop</span>
  </div>
</div>
            """,
            unsafe_allow_html=True,
        )
        c1, c2 = st.columns([1.25, 1.05])
        with c1:
            if st.button("Sign in to workspace →", type="primary", width="stretch", key="pg_landing_cta"):
                st.session_state["pg_show_login"] = True
                st.rerun()
        with c2:
            if st.button("See how it works", width="stretch", key="pg_landing_tour"):
                st.info("Scroll to **How it works** below — prioritize → explain → inspect → govern.")
    with hero_viz:
        st.markdown(
            """
<div class="pg-viz" aria-hidden="true">
  <div class="pg-viz-tabs"><span class="on">System view</span><span>Shelf view</span></div>
  <div class="pg-viz-grid">
    <div class="pg-sku ghost"><div class="nm">Oat milk</div><div class="qty">14</div><div class="hint">ghost risk</div></div>
    <div class="pg-sku"><div class="nm">Basmati</div><div class="qty">6</div><div class="hint">ok</div></div>
    <div class="pg-sku ghost"><div class="nm">Dark choc</div><div class="qty">9</div><div class="hint">ghost risk</div></div>
    <div class="pg-sku"><div class="nm">Shampoo</div><div class="qty">3</div><div class="hint">ok</div></div>
    <div class="pg-sku"><div class="nm">Yogurt</div><div class="qty">11</div><div class="hint">ok</div></div>
    <div class="pg-sku ghost"><div class="nm">Detergent</div><div class="qty">7</div><div class="hint">ghost risk</div></div>
  </div>
  <div class="pg-viz-foot"><strong>Oat milk:</strong> likely phantom · risk 94/100 · next action: shelf count</div>
</div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        """
<div class="pg-band" id="detectors">
  <div class="pg-section-head">
    <div class="eyebrow">Detection</div>
    <h2>Four ways to catch a phantom</h2>
    <p class="sub">Rules, statistics, and supervised learning — fused into one hybrid shortlist for a fixed labor budget.</p>
  </div>
  <div class="pg-detectors">
    <div class="pg-det">
      <h3>Rules</h3>
      <p>Simple, explainable mismatch flags when system stock and sales patterns disagree.</p>
      <div class="chip">Matches known phantom patterns without a black box.</div>
    </div>
    <div class="pg-det">
      <h3>Statistical</h3>
      <p>Compares each item to its own normal sales pace and silence windows.</p>
      <div class="chip">Flags “too quiet” stock that still looks on-hand.</div>
    </div>
    <div class="pg-det">
      <h3>Supervised</h3>
      <p>Learns from labeled injection episodes — never from silent UI clicks.</p>
      <div class="chip">Ranks candidates the rules alone would miss.</div>
    </div>
    <div class="pg-det hybrid">
      <h3>Hybrid</h3>
      <p>Blends the three signals into one Top‑K actionable list per store-day.</p>
      <div class="chip">Quarantine holds weak data out of the floor queue.</div>
    </div>
  </div>
</div>

<div class="pg-band" id="savings">
  <div class="pg-section-head">
    <div class="eyebrow">Value</div>
    <h2>What would catching them be worth?</h2>
    <p class="sub">Illustrative planning math — open Savings Calculator after sign-in to tune assumptions for your stores.</p>
  </div>
  <div class="pg-save">
    <div class="pg-save-left">
      <h3>Example assumptions</h3>
      <div class="pg-assump">
        <div class="row"><span>Products monitored</span><b>20,000</b></div>
        <div class="row"><span>Stores</span><b>25</b></div>
        <div class="row"><span>Share that are phantoms</span><b>3%</b></div>
        <div class="row"><span>Margin on recovered sales</span><b>25%</b></div>
        <div class="row"><span>Minutes per shelf check</span><b>2</b></div>
        <div class="row"><span>Catch rate (planning)</span><b>60%</b></div>
      </div>
    </div>
    <div class="pg-save-right">
      <div class="pg-benefit-label">Estimated net benefit / month (example)</div>
      <div class="pg-benefit">₹2,92,000</div>
      <div class="pg-lines">
        <div class="row"><span>Ghosts in play</span><b>~600</b></div>
        <div class="row"><span>Caught (planning)</span><b>~360</b></div>
        <div class="row"><span>Margin recovered</span><b>₹3,10,000</b></div>
        <div class="row"><span>Inspection labor</span><b>₹18,000</b></div>
      </div>
      <p class="pg-save-note">Not a verified savings claim. Live figures come from confirmed shelf counts in the app.</p>
    </div>
  </div>
</div>

<div class="pg-band" id="ops">
  <div class="pg-section-head">
    <div class="eyebrow">Ops &amp; trust</div>
    <h2>Built for store ops and loss prevention</h2>
    <p class="sub">A trustworthy shortlist — not another opaque model scoreboard.</p>
  </div>
  <div class="pg-ops">
    <div class="cell"><h3>Email OTP</h3><p>Register / reset / optional code login to any work inbox. Role must match.</p></div>
    <div class="cell"><h3>Store scope</h3><p>Self-register starts with no stores; admins assign access before the queue unlocks.</p></div>
    <div class="cell"><h3>Append-only audits</h3><p>Inspections are new events — history is not silently overwritten.</p></div>
    <div class="cell"><h3>Scoring firewall</h3><p>Login and floor actions never rewrite official predictions.</p></div>
  </div>
</div>

<div class="pg-foot">
  <div class="brand"><span>PhantomGuard</span></div>
  <div>Inventory investigation · human approval required for consequential actions</div>
</div>
        """,
        unsafe_allow_html=True,
    )
