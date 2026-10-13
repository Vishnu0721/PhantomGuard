from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from components.data import get_config, load_alerts, load_meta, load_peers, load_series, pipeline_ready, sku_index
from components.ui import COLORS, DETECTOR_COLORS, kpi, money, no_data_message, setup_page, synthetic_banner

setup_page("SKU Investigation")
if not pipeline_ready():
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur = cfg["revenue"]["currency"]
synthetic_banner(meta)
idx = sku_index()
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))

stores = sorted(idx["store_id"].unique())
c1, c2, c3 = st.columns([1, 2.5, 1])
store = c1.selectbox("Store", stores, index=stores.index(st.session_state.get("pg_store", stores[0]))
                     if st.session_state.get("pg_store") in stores else 0)
skus = idx[idx["store_id"] == store]
labels = (skus["sku_id"] + "  -  " + skus["product_name"]).tolist()
default_sku = st.session_state.get("pg_sku")
pos = skus["sku_id"].tolist().index(default_sku) if default_sku in skus["sku_id"].tolist() else 0
choice = c2.selectbox("SKU", labels, index=pos)
sku = choice.split("  -  ")[0]
days_back = c3.selectbox("History", [60, 120, 240, 365], index=1)
st.session_state["pg_store"], st.session_state["pg_sku"] = store, sku

s = load_series(store, sku)
s = s[(s["date"] <= day) & (s["date"] > day - pd.Timedelta(days=days_back))]
if s.empty:
    st.info("No history for this SKU-store in the selected window.")
    st.stop()
row = s.iloc[-1]
alert = alerts[(alerts["date"] == day) & (alerts["store_id"] == store) & (alerts["sku_id"] == sku)]

k = st.columns(5)
kpi(k[0], "Recorded stock", f"{row['on_hand']:.0f}" if pd.notna(row["on_hand"]) else "n/a", f"as of {day:%d %b}")
kpi(k[1], "Days without a sale", f"{int(row['zero_streak'])}",
    f"since {pd.Timestamp(row['streak_start_date']):%d %b}" if row["zero_streak"] > 0 else "sold today")
kpi(k[2], "Normal daily sales", f"{row['base_rate']:.2f}" if pd.notna(row["base_rate"]) else "n/a",
    f"{row['velocity_band']} mover")
kpi(k[3], "Units expected in streak", f"{row['expected_units_in_streak']:.1f}", "frozen pre-streak baseline")
if len(alert):
    a = alert.iloc[0]
    kpi(k[4], "Today's alert", f"#{int(a['rank'])}  risk {a['risk_score']:.0f}",
        f"{money(a['recoverable_next_h'], cur)} at risk (est.)")
else:
    risk = row.get(f"risk_{meta['primary_detector']}")
    kpi(k[4], "Today's alert", "not in top list", f"risk {risk:.0f}" if pd.notna(risk) else "not a candidate")

fig = make_subplots(specs=[[{"secondary_y": True}]])
fig.add_bar(x=s["date"], y=s["units_sold"], name="Units sold", marker_color=COLORS["blue"], opacity=0.85)
fig.add_scatter(x=s["date"], y=s["expected_units"], name="Expected demand", line=dict(color=COLORS["teal"], width=2))
fig.add_scatter(x=s["date"], y=s["on_hand"], name="Recorded stock (system)", line=dict(color=COLORS["amber"], width=2,
                dash="dot"), secondary_y=True)
miss = s[~s["sales_observed"]]
if len(miss):
    fig.add_scatter(x=miss["date"], y=[0] * len(miss), mode="markers", name="Sales missing",
                    marker=dict(symbol="x", color=COLORS["slate"], size=7))
promo = s[s["promo_flag"]]
if len(promo):
    fig.add_scatter(x=promo["date"], y=[s["units_sold"].max() * 1.05 if s["units_sold"].max() > 0 else 1] * len(promo),
                    mode="markers", name="Promotion", marker=dict(symbol="triangle-down", color=COLORS["green"], size=7))
flagged = alerts[(alerts["store_id"] == store) & (alerts["sku_id"] == sku) & (alerts["date"].isin(s["date"]))]
for d in flagged["date"]:
    fig.add_vrect(x0=d - pd.Timedelta(hours=12), x1=d + pd.Timedelta(hours=12), fillcolor=COLORS["red"], opacity=0.12,
                  line_width=0)
st.markdown("##### Sales vs expected demand vs recorded stock")
st.caption("Red bands mark days this item was in the store's top-20 list.")
fig.update_layout(height=420, margin=dict(t=30), legend=dict(orientation="h", y=1.08, x=0))
fig.update_yaxes(title_text="Units / day", secondary_y=False)
fig.update_yaxes(title_text="Recorded stock", secondary_y=True, showgrid=False)
st.plotly_chart(fig, width="stretch")

left, right = st.columns([1.3, 1])
with left:
    st.subheader("Why this item?")
    if len(alert):
        a = alert.iloc[0]
        for r in str(a["reasons"]).split(" | "):
            if r and r != "nan":
                st.markdown(f'<div class="pg-reason">{r}</div>', unsafe_allow_html=True)
        for r in str(a["caveats"]).split(" | "):
            if r and r != "nan":
                st.markdown(f'<div class="pg-caveat">{r}</div>', unsafe_allow_html=True)
        st.markdown(f"**Possible cause (unconfirmed):** {a['possible_cause']}")
        if "model_drivers" in a and isinstance(a["model_drivers"], str) and a["model_drivers"]:
            st.caption(f"Top model drivers: {a['model_drivers']}")
    else:
        st.info("This item is not in today's priority list for this store.")
with right:
    st.subheader("Same SKU at other stores (7-day sales vs expected)")
    peers = load_peers(sku)
    peers = peers[(peers["date"] <= day) & (peers["date"] > day - pd.Timedelta(days=7))]
    if peers.empty:
        st.caption("No peer data.")
    else:
        g = peers.groupby("store_id").agg(sold=("units_sold", "sum"), expected=("expected_units", "sum")).reset_index()
        g["ratio"] = g["sold"] / g["expected"].where(g["expected"] > 0)
        f2 = go.Figure()
        f2.add_bar(x=g["store_id"], y=g["expected"], name="Expected", marker_color=COLORS["sky"], opacity=0.35)
        f2.add_bar(x=g["store_id"], y=g["sold"], name="Sold",
                   marker_color=[COLORS["red"] if sid == store else COLORS["teal"] for sid in g["store_id"]])
        f2.update_layout(barmode="overlay", height=300, legend=dict(orientation="h", y=1.15))
        st.plotly_chart(f2, width="stretch")

st.subheader("Risk by detector")
risk_cols = [c for c in s.columns if c.startswith("risk_")]
f3 = go.Figure()
for c in risk_cols:
    det = c.replace("risk_", "")
    f3.add_scatter(x=s["date"], y=s[c], name=det, mode="lines", line=dict(color=DETECTOR_COLORS.get(det), width=2),
                   connectgaps=False)
f3.update_layout(height=260, yaxis=dict(range=[0, 100], title="Risk (0-100)"), legend=dict(orientation="h", y=1.15))
st.plotly_chart(f3, width="stretch")
st.caption("Gaps mean the item was not a candidate that day (it sold, stock was zero or invalid, or sales were missing).")
