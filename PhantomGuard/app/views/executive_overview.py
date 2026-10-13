from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from components.data import get_audit_store, get_config, load_alerts, load_meta, pipeline_ready
from components.ui import COLORS, SEQ_BLUE, SEQ_RISK, kpi, money, no_data_message, pct, setup_page, synthetic_banner

setup_page("Executive Overview")
if not pipeline_ready():
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur = cfg["revenue"]["currency"]
synthetic_banner(meta)
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
today = alerts[alerts["date"] == day]
audit = get_audit_store().summary()

c = st.columns(5)
kpi(c[0], "Alerts today", f"{len(today):,}", f"{today['store_id'].nunique()} stores, top-{meta['top_k']} each")
kpi(c[1], "Revenue at risk (est.)", money(today["recoverable_next_h"].sum(), cur),
    f"next {cfg['revenue']['forward_horizon_days']} days x {cfg['revenue']['recovery_rate']:.0%} recovery")
kpi(c[2], "Value missed so far (est.)", money(today["value_missed_to_date"].sum(), cur), "during current zero-sale streaks")
kpi(c[3], "Inspection effort", f"{len(today) * cfg['revenue']['inspection_minutes'] / 60:.1f} h",
    f"{cfg['revenue']['inspection_minutes']} min per check")
kpi(c[4], "Audit precision", pct(audit["audit_precision"]) if audit["audit_precision"] is not None else "no audits",
    f"{audit['confirmed']} confirmed of {audit['inspected']} inspected")
st.caption("Revenue figures are estimates from expected demand and the assumptions in the config, "
           "not measured or recovered revenue. Recorded stock does not prove shelf availability.")

st.markdown("")
left, right = st.columns([3, 2])
with left:
    st.subheader("Alert trend (last 90 days)")
    window = alerts[(alerts["date"] <= day) & (alerts["date"] > day - pd.Timedelta(days=90))]
    daily = window.groupby("date").agg(alerts=("sku_id", "size"), high=("risk_score", lambda s: (s >= 70).sum()),
                                       value=("recoverable_next_h", "sum")).reset_index()
    fig = go.Figure()
    fig.add_bar(x=daily["date"], y=daily["alerts"] - daily["high"], name="Other alerts", marker_color=COLORS["sky"])
    fig.add_bar(x=daily["date"], y=daily["high"], name="High risk (>= 70)", marker_color=COLORS["red"])
    fig.add_scatter(x=daily["date"], y=daily["value"], name="Revenue at risk (est.)", yaxis="y2",
                    line=dict(color=COLORS["amber"], width=2))
    fig.update_layout(barmode="stack", height=330, legend=dict(orientation="h", y=1.12),
                      yaxis=dict(title="Alerts"), yaxis2=dict(title=cur, overlaying="y", side="right", showgrid=False))
    st.plotly_chart(fig, width="stretch")
with right:
    st.subheader("Today by store")
    if today.empty:
        st.info("No alerts for this date.")
    else:
        by_store = today.groupby("store_id").agg(alerts=("sku_id", "size"), value=("recoverable_next_h", "sum"),
                                                 risk=("risk_score", "mean")).reset_index()
        fig = px.bar(by_store.sort_values("value"), x="value", y="store_id", orientation="h", color="risk",
                     color_continuous_scale=SEQ_RISK, range_color=[0, 100],
                     labels={"value": f"Revenue at risk ({cur}, est.)", "store_id": "", "risk": "Mean risk"})
        fig.update_layout(height=330)
        st.plotly_chart(fig, width="stretch")

a, b = st.columns(2)
with a:
    st.subheader("Today by category")
    if not today.empty:
        cat = today.groupby("category", observed=True).agg(alerts=("sku_id", "size"),
                                                          value=("recoverable_next_h", "sum")).reset_index()
        fig = px.treemap(cat, path=["category"], values="alerts", color="value",
                         color_continuous_scale=SEQ_BLUE, labels={"value": f"{cur} at risk"})
        fig.update_traces(root_color="rgba(0,0,0,0)", marker=dict(line=dict(color="#FFFFFF", width=2)))
        fig.update_layout(height=300)
        st.plotly_chart(fig, width="stretch")
with b:
    st.subheader("Possible causes today")
    if not today.empty:
        cause = today["possible_cause_code"].value_counts().rename_axis("cause").reset_index(name="alerts")
        fig = px.bar(cause, x="alerts", y="cause", orientation="h", color_discrete_sequence=[COLORS["teal"]])
        fig.update_layout(height=300, yaxis_title="")
        st.plotly_chart(fig, width="stretch")
        st.caption("Heuristic hints from data patterns - confirmed only by a physical check.")

ev = meta.get("evaluation", {})
if ev.get("available"):
    res = ev["results"]
    prim = meta["primary_detector"]
    label = "Synthetic benchmark" if meta.get("synthetic") else "Hidden-label test"
    st.subheader(f"{label}: {prim} vs rule baseline (test period)")
    cols = st.columns(4)
    kpi(cols[0], f"Precision@{meta['top_k']}", pct(res[prim]["precision_at_k_per_prediction_count"]),
        f"rule baseline {pct(res['rule']['precision_at_k_per_prediction_count'])}")
    kpi(cols[1], "PR-AUC", f"{res[prim]['pr_auc_candidates']:.3f}", f"rule baseline {res['rule']['pr_auc_candidates']:.3f}")
    kpi(cols[2], "Median detection delay", f"{res[prim]['detection_delay_median_days']:.0f} d",
        f"rule baseline {res['rule']['detection_delay_median_days']:.0f} d")
    kpi(cols[3], f"P@{meta['top_k']} ceiling", pct(res[prim].get("precision_at_k_ceiling")),
        "best possible for this candidate set")
