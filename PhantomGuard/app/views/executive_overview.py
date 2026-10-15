from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from components.data import get_audit_store, get_config, load_alerts, load_meta, pipeline_ready
from components.ui import (COLORS, footnote, kpi, money, no_data_message, pct, section, setup_page,
                           store_labels)

if not pipeline_ready():
    setup_page("Executive Overview")
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur, rev = cfg["revenue"]["currency"], cfg["revenue"]
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page("Executive Overview", "Where shelves are most likely empty while the system still shows stock.",
           meta, day)
today = alerts[alerts["date"] == day]
audit = get_audit_store().summary()
names = store_labels(alerts)

c = st.columns(4)
kpi(c[0], "Shelf checks today", f"{len(today):,}",
    f"{today['store_id'].nunique()} stores · top {meta['top_k']} each", accent=True)
kpi(c[1], f"Revenue at risk · {rev['forward_horizon_days']} days", money(today["recoverable_next_h"].sum(), cur),
    f"estimate · {rev['recovery_rate']:.0%} recovery assumed")
kpi(c[2], "High-risk alerts", f"{int((today['risk_score'] >= 70).sum()):,}",
    f"risk score 70+ · {len(today) * rev['inspection_minutes'] / 60:.1f} h total checking effort")
kpi(c[3], "Audit precision", pct(audit["audit_precision"]) if audit["audit_precision"] is not None else "—",
    f"{audit['confirmed']} confirmed of {audit['inspected']} inspected" if audit["inspected"]
    else "no inspections recorded yet")

st.write("")
left, right = st.columns([1.7, 1], gap="medium")
with left, st.container(key="card_trend"):
    section("High-risk alerts per day", "last 60 days · line: revenue at risk, 7-day average")
    window = alerts[(alerts["date"] <= day) & (alerts["date"] > day - pd.Timedelta(days=60))]
    daily = window.groupby("date").agg(high=("risk_score", lambda s: int((s >= 70).sum())),
                                       value=("recoverable_next_h", "sum")).reset_index()
    daily["value_7d"] = daily["value"].rolling(7, min_periods=1).mean()
    fig = go.Figure()
    fig.add_bar(x=daily["date"], y=daily["high"], name="High-risk alerts", marker_color=COLORS["sky"],
                marker_line_width=0)
    fig.add_scatter(x=daily["date"], y=daily["value_7d"], name="Revenue at risk (est.)", yaxis="y2",
                    line=dict(color=COLORS["blue"], width=2.5, shape="spline"))
    fig.update_layout(height=300, bargap=0.3, yaxis=dict(title=None, rangemode="tozero"), hovermode="x unified",
                      yaxis2=dict(title=None, overlaying="y", side="right", showgrid=False, tickprefix="\u20b9",
                                  rangemode="tozero"))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

with right, st.container(key="card_stores"):
    section("Stores today", "revenue at risk (est.)")
    if today.empty:
        st.info("No alerts for this date.")
    else:
        by_store = today.groupby("store_id").agg(alerts=("sku_id", "size"), value=("recoverable_next_h", "sum"),
                                                 high=("risk_score", lambda s: int((s >= 70).sum()))).reset_index()
        by_store["Store"] = by_store["store_id"].map(names)
        by_store = by_store.sort_values("value", ascending=False)
        st.dataframe(
            by_store[["Store", "high", "value"]], hide_index=True, width="stretch",
            height=min(300, 35 * (len(by_store) + 1) + 3),
            column_config={
                "Store": st.column_config.TextColumn(width=170),
                "high": st.column_config.NumberColumn("High risk", width=70),
                "value": st.column_config.NumberColumn("At risk (est.)", format="\u20b9%d", width=110),
            })
        st.caption(f"{len(today)} checks across {len(by_store)} stores · high risk = score 70+")

a, b = st.columns(2, gap="medium")
with a, st.container(key="card_category"):
    section("Categories today", "number of shelf checks")
    if not today.empty:
        cat = (today.groupby("category").agg(alerts=("sku_id", "size"), value=("recoverable_next_h", "sum"))
               .reset_index().sort_values("alerts"))
        fig = px.bar(cat, x="alerts", y="category", orientation="h", text="alerts",
                     color_discrete_sequence=[COLORS["blue"]], labels={"alerts": "Checks", "category": ""},
                     hover_data={"value": ":,.0f"})
        fig.update_traces(textposition="outside", cliponaxis=False, marker_line_width=0, width=0.6)
        fig.update_layout(height=320, xaxis=dict(showgrid=False, visible=False))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
with b, st.container(key="card_causes"):
    section("Likely causes today", "pattern-based hints, unconfirmed")
    if not today.empty:
        col = "possible_cause_label" if "possible_cause_label" in today.columns else "possible_cause_code"
        cause = today[col].value_counts().rename_axis("cause").reset_index(name="alerts")
        cause["legend"] = cause["cause"] + "  ·  " + cause["alerts"].astype(str)
        fig = px.pie(cause, names="legend", values="alerts", hole=0.66,
                     color_discrete_sequence=[COLORS["blue"], COLORS["sky"], COLORS["amber"], COLORS["violet"],
                                              COLORS["slate"], COLORS["teal"]])
        fig.update_traces(textinfo="none", sort=True, marker=dict(line=dict(width=2, color="rgba(255,255,255,0.9)")),
                          hovertemplate="%{label}<br>%{percent}<extra></extra>", domain=dict(x=[0, 0.48]))
        fig.update_layout(height=320, legend=dict(orientation="v", x=0.54, y=0.5, yanchor="middle", font=dict(size=13)),
                          annotations=[dict(text=f"<b>{int(cause['alerts'].sum())}</b><br>checks", showarrow=False,
                                            font=dict(size=16), x=0.24, y=0.5, xref="paper", yref="paper",
                                            xanchor="center")])
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

ev = meta.get("evaluation", {})
if ev.get("available"):
    res, prim = ev["results"], meta["primary_detector"]
    st.write("")
    with st.container(key="card_bench"):
        label = "Synthetic benchmark" if meta.get("synthetic") else "Hidden-label test"
        section(f"Detection quality · {label}", f"{prim} detector vs simple rule, test period")
        k = meta["top_k"]
        cols = st.columns(4)
        rnd = res.get("random", {})
        kpi(cols[0], f"Precision@{k}", pct(res[prim]["precision_at_k_per_prediction_count"]),
            f"rule {pct(res['rule']['precision_at_k_per_prediction_count'])} · "
            + (f"random {pct(rnd.get('precision_random_in_stock'))} · " if rnd else "")
            + f"ceiling {pct(res[prim].get('precision_at_k_ceiling'))}")
        kpi(cols[1], "PR-AUC", f"{res[prim]['pr_auc_candidates']:.3f}",
            f"rule {res['rule']['pr_auc_candidates']:.3f}")
        kpi(cols[2], "Median detection delay", f"{res[prim]['detection_delay_median_days']:.0f} days",
            f"rule {res['rule']['detection_delay_median_days']:.0f} days")
        kpi(cols[3], "Episodes caught", pct(res[prim].get("event_recall")),
            f"rule {pct(res['rule'].get('event_recall'))}")
        st.write("")

footnote(meta, "Revenue values are estimates from expected demand and configured assumptions, not measured or "
               "recovered revenue. Recorded stock does not prove shelf availability; risk is a ranking score, "
               "not a probability.")
