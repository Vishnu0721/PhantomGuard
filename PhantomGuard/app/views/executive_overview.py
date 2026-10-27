from __future__ import annotations

import html

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from components.data import get_audit_store, get_config, load_alerts, load_meta, pipeline_ready
from components.ui import (COLORS, footnote, kpi, kpi_strip, money, no_data_message, pct, section,
                           setup_page, store_labels)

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

hours = len(today) * rev["inspection_minutes"] / 60
kpi_strip([
    ("Shelf checks today", f"{len(today):,}", f"{today['store_id'].nunique()} stores · top {meta['top_k']} each"),
    (f"At risk · {rev['forward_horizon_days']} days", money(today["recoverable_next_h"].sum(), cur),
     f"estimate · {rev['recovery_rate']:.0%} recovery assumed"),
    ("Rank score 70+", f"{int((today['risk_score'] >= 70).sum()):,}", f"{hours:.1f} h to check these shelves"),
    ("Audit precision", pct(audit["audit_precision"]) if audit["audit_precision"] is not None else "—",
     f"{audit['confirmed']} confirmed of {audit['inspected']} inspected" if audit["inspected"]
     else "no inspections recorded yet"),
])

left, right = st.columns([1.45, 1], gap="medium")
with left, st.container(key="card_trend"):
    section("Alerts per day", "Rank score 70+ · last 60 days")
    window = alerts[(alerts["date"] <= day) & (alerts["date"] > day - pd.Timedelta(days=60))]
    daily = window.groupby("date").agg(high=("risk_score", lambda s: int((s >= 70).sum())),
                                       value=("recoverable_next_h", "sum")).reset_index()
    daily["value_7d"] = daily["value"].rolling(7, min_periods=1).mean()
    fig = go.Figure()
    fig.add_bar(x=daily["date"], y=daily["high"], name="Rank score 70+", marker_color=COLORS["sky"],
                marker_line_width=0)
    fig.add_scatter(x=daily["date"], y=daily["value_7d"], name="At risk, 7-day average", yaxis="y2",
                    line=dict(color=COLORS["blue"], width=2.5, shape="spline"))
    fig.update_layout(height=258, bargap=0.28, hovermode="x unified",
                      margin=dict(l=4, r=8, t=28, b=0),
                      legend=dict(orientation="h", y=1.08, yanchor="bottom", x=0, font=dict(size=12)),
                      yaxis=dict(title=None, rangemode="tozero", tickfont=dict(size=11), showgrid=True,
                                 gridcolor="#E2E8F0", zeroline=False),
                      yaxis2=dict(title=None, overlaying="y", side="right", showgrid=False, tickprefix="\u20b9",
                                  rangemode="tozero", tickfont=dict(size=11)),
                      xaxis=dict(tickfont=dict(size=11), showgrid=False))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

with right, st.container(key="card_stores"):
    section("Stores today", "Estimated value at risk")
    if today.empty:
        st.info("No alerts for this date.")
    else:
        by_store = today.groupby("store_id").agg(alerts=("sku_id", "size"), value=("recoverable_next_h", "sum"),
                                                 high=("risk_score", lambda s: int((s >= 70).sum()))).reset_index()
        by_store["Store"] = by_store["store_id"].map(names).str.split(",").str[0]
        by_store = by_store.sort_values("value", ascending=False)
        body = "".join(
            f"<tr><td>{html.escape(str(r.Store))}</td><td class='n'>{int(r.high)}</td>"
            f"<td class='n'>{money(r.value, cur)}</td></tr>"
            for r in by_store.itertuples(index=False))
        st.markdown(
            "<table class='pg-mini'><thead><tr><th>Store</th><th class='n'>Score 70+</th>"
            f"<th class='n'>At risk</th></tr></thead><tbody>{body}</tbody></table>",
            unsafe_allow_html=True)
        st.caption(f"{len(today)} checks · {len(by_store)} stores · 70+ is the rank score")

a, b = st.columns(2, gap="medium")
with a, st.container(key="card_category"):
    section("Categories today", "Shelf checks")
    if not today.empty:
        cat = (today.groupby("category").agg(alerts=("sku_id", "size"), value=("recoverable_next_h", "sum"))
               .reset_index().sort_values("alerts"))
        fig = px.bar(cat, x="alerts", y="category", orientation="h", text="alerts",
                     color_discrete_sequence=[COLORS["blue"]], labels={"alerts": "Checks", "category": ""},
                     hover_data={"value": ":,.0f"})
        fig.update_traces(textposition="outside", cliponaxis=False, marker_line_width=0, width=0.62)
        fig.update_layout(height=268, margin=dict(l=4, r=28, t=4, b=4),
                          xaxis=dict(showgrid=False, visible=False, range=[0, float(cat["alerts"].max()) * 1.4]),
                          yaxis=dict(tickfont=dict(size=12)))
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
with b, st.container(key="card_causes"):
    section("Possible causes today", "Unconfirmed hints")
    if not today.empty:
        col = "possible_cause_label" if "possible_cause_label" in today.columns else "possible_cause_code"
        cause = today[col].value_counts().rename_axis("cause").reset_index(name="alerts")
        cause["legend"] = cause["cause"] + "  ·  " + cause["alerts"].astype(str)
        fig = px.pie(cause, names="legend", values="alerts", hole=0.66,
                     color_discrete_sequence=[COLORS["blue"], COLORS["sky"], COLORS["amber"], COLORS["violet"],
                                              COLORS["slate"], COLORS["teal"]])
        fig.update_traces(textinfo="none", sort=True, marker=dict(line=dict(width=2, color="rgba(255,255,255,0.9)")),
                          hovertemplate="%{label}<br>%{percent}<extra></extra>", domain=dict(x=[0, 0.48]))
        fig.update_layout(height=268, margin=dict(l=0, r=0, t=4, b=4),
                          legend=dict(orientation="v", x=0.52, y=0.5, yanchor="middle", font=dict(size=12)),
                          annotations=[dict(text=f"<b>{int(cause['alerts'].sum())}</b><br>checks", showarrow=False,
                                            font=dict(size=16), x=0.24, y=0.5, xref="paper", yref="paper",
                                            xanchor="center")])
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        hint = (meta.get("evaluation") or {}).get("cause_hint_check_SYNTHETIC") or {}
        rec = hint.get("receiving_error_hint_rate_on_true_receiving_errors")
        shrink = hint.get("receiving_error_hint_rate_on_true_shrinkage")
        if meta.get("synthetic") and rec is not None and shrink is not None:
            st.caption(f"Synthetic check: the receiving hint matched {rec:.0%} of true receiving errors and "
                       f"{shrink:.0%} of true theft or shrinkage. A hint is not a confirmed cause.")

ev = meta.get("evaluation", {})
if ev.get("available"):
    res, prim = ev["results"], meta["primary_detector"]
    st.write("")
    with st.container(key="card_bench"):
        label = "Synthetic benchmark" if meta.get("synthetic") else "Hidden-label test"
        section(f"Detection quality · {label}", f"{prim} vs the zero-sales rule, test period")
        k = meta["top_k"]
        rnd = res.get("random", {})
        cols = st.columns(4)
        kpi(cols[0], f"Precision@{k}", pct(res[prim]["precision_at_k_per_prediction_count"]),
            f"ceiling {pct(res[prim].get('precision_at_k_ceiling'))}")
        kpi(cols[1], f"Rule Precision@{k}", pct(res["rule"]["precision_at_k_per_prediction_count"]),
            "fixed run of zero-sales days")
        rnd_p = rnd.get("precision_at_k_per_prediction_count")
        kpi(cols[2], f"Random Precision@{k}", pct(rnd_p) if rnd_p is not None else "—",
            "among shelf-check candidates")
        kpi(cols[3], "Median delay", f"{res[prim]['detection_delay_median_days']:.0f} days",
            f"rule {res['rule']['detection_delay_median_days']:.0f} days")
        st.caption("A fixed number of zero-sales days is the weaker policy: a fast seller can be suspicious on "
                   "day one, and a slow seller can be quiet for a week and still be normal. Random is the expected "
                   "precision of picking shelf-check candidates at random. The ceiling is the best this list can reach.")
        ab = ev.get("cross_store_ablation") or {}
        if ab.get("available"):
            st.caption(f"Cross-store evidence, statistical detector: Precision@{k} "
                       f"{pct(ab['with_cross_store_precision_at_k'])} with it, "
                       f"{pct(ab['without_cross_store_precision_at_k'])} without it. {ab['finding']}")
        st.write("")

footnote(meta, "Revenue values are estimates from expected demand and configured assumptions, not measured or "
               "recovered revenue. Recorded stock does not prove shelf availability; the rank score is an "
               "ordering, not a probability.")
