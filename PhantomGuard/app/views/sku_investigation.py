from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from components.data import (get_config, load_alerts, load_meta, load_peers, load_series, pipeline_ready,
                             product_master, sku_index)
from components.ui import (COLORS, DETECTOR_COLORS, cause_label, footnote, kpi, money, no_data_message,
                           reasons_html, risk_badge, section, setup_page, store_labels)

if not pipeline_ready():
    setup_page("SKU Investigation")
    no_data_message()
    st.stop()

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
cur = cfg["revenue"]["currency"]
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page("SKU Investigation", "Sales history, expected demand and recorded stock for one item in one store.",
           meta, day)
idx = sku_index()
names = store_labels(idx if "store_name" in idx.columns else alerts)

with st.container(key="filters"):
    stores = sorted(idx["store_id"].unique(), key=lambda s: names.get(s, s))
    c1, c2, c3 = st.columns([1.3, 2.6, 0.8])
    default_store = st.session_state.get("pg_store")
    store = c1.selectbox("Store", stores, index=stores.index(default_store) if default_store in stores else 0,
                         format_func=lambda s: names.get(s, s))
    skus = idx[idx["store_id"] == store].sort_values("product_name")
    sku_list = skus["sku_id"].tolist()
    label_of = dict(zip(skus["sku_id"], skus["product_name"] + "  ·  " + skus["sku_id"]))
    default_sku = st.session_state.get("pg_sku")
    if default_sku not in sku_list:
        top = alerts[(alerts["date"] == day) & (alerts["store_id"] == store)].sort_values("rank")
        default_sku = top["sku_id"].iloc[0] if len(top) else None
    sku = c2.selectbox("Product", sku_list, index=sku_list.index(default_sku) if default_sku in sku_list else 0,
                       format_func=lambda k: label_of.get(k, k))
    days_back = c3.selectbox("History", [60, 120, 240, 365], index=1, format_func=lambda d: f"{d} days")
st.session_state["pg_store"], st.session_state["pg_sku"] = store, sku

s = load_series(store, sku)
s = s[(s["date"] <= day) & (s["date"] > day - pd.Timedelta(days=days_back))]
if s.empty:
    st.info("No history for this item in this store in the selected window.")
    st.stop()
row = s.iloc[-1]
alert = alerts[(alerts["date"] == day) & (alerts["store_id"] == store) & (alerts["sku_id"] == sku)]

pm = product_master()
info = pm.loc[sku] if sku in pm.index else pd.Series(dtype=object)
facts = [("Brand", info.get("brand")), ("Category", " › ".join(str(x) for x in (info.get("category"),
                                                                                info.get("subcategory")) if pd.notna(x))),
         ("Pack", info.get("pack_size")), ("MRP", money(info["mrp"], cur) if pd.notna(info.get("mrp")) else None),
         ("Selling price", money(info["unit_price"], cur) if pd.notna(info.get("unit_price")) else None),
         ("Barcode", info.get("barcode"))]
facts = [(k, v) for k, v in facts if v not in (None, "") and str(v) != "nan"]
st.write("")
with st.container(key="card_item"):
    badge = risk_badge(alert.iloc[0]["risk_score"]) if len(alert) else ""
    st.markdown(f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px">'
                f'<div><div class="pg-item-title">{html.escape(str(row["product_name"]))}</div>'
                f'<div class="pg-item-meta">{html.escape(sku)} · {html.escape(names.get(store, store))}</div></div>'
                f'<div>{badge}</div></div>'
                + (f'<div class="pg-kv" style="grid-template-columns:repeat({len(facts)},1fr)">'
                   + "".join(f'<div><span>{k}</span><b>{html.escape(str(v))}</b></div>' for k, v in facts)
                   + '</div>' if facts else ""), unsafe_allow_html=True)

k = st.columns(4)
kpi(k[0], "Recorded stock", f"{row['on_hand']:.0f}" if pd.notna(row["on_hand"]) else "n/a",
    f"system figure on {day:%d %b}")
kpi(k[1], "Days without a sale", f"{int(row['zero_streak'])}",
    f"since {pd.Timestamp(row['streak_start_date']):%d %b}" if row["zero_streak"] > 0 else "sold on this day")
kpi(k[2], "Normal daily sales", f"{row['base_rate']:.1f}" if pd.notna(row["base_rate"]) else "n/a",
    f"{row['velocity_band']} seller · {row['expected_units_in_streak']:,.0f} units expected in streak")
if len(alert):
    a = alert.iloc[0]
    kpi(k[3], "Today's queue", f"#{int(a['rank'])} of {meta['top_k']}",
        f"{money(a['recoverable_next_h'], cur)} at risk next 7 days (est.)", accent=True)
else:
    risk = row.get(f"risk_{meta['primary_detector']}")
    kpi(k[3], "Today's queue", "Not listed", f"risk {risk:.0f}" if pd.notna(risk) else "not eligible today")

st.write("")
with st.container(key="card_history"):
    section("Sales, expected demand and recorded stock", "shaded days: item listed with risk 50 or more")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_bar(x=s["date"], y=s["units_sold"], name="Units sold", marker_color=COLORS["blue"], opacity=0.85)
    fig.add_scatter(x=s["date"], y=s["expected_units"], name="Expected demand",
                    line=dict(color=COLORS["teal"], width=2))
    fig.add_scatter(x=s["date"], y=s["on_hand"], name="Recorded stock", secondary_y=True,
                    line=dict(color=COLORS["amber"], width=2, dash="dot"))
    miss = s[~s["sales_observed"]]
    if len(miss):
        fig.add_scatter(x=miss["date"], y=[0] * len(miss), mode="markers", name="Sales not reported",
                        marker=dict(symbol="x", color=COLORS["slate"], size=7))
    promo = s[s["promo_flag"]]
    if len(promo):
        top = s["units_sold"].max() * 1.05 if s["units_sold"].max() > 0 else 1
        fig.add_scatter(x=promo["date"], y=[top] * len(promo), mode="markers", name="Promotion",
                        marker=dict(symbol="triangle-down", color=COLORS["green"], size=7))
    flagged = alerts[(alerts["store_id"] == store) & (alerts["sku_id"] == sku) & (alerts["date"].isin(s["date"]))
                     & (alerts["risk_score"] >= 50)]
    for d in flagged["date"]:
        fig.add_vrect(x0=d - pd.Timedelta(hours=12), x1=d + pd.Timedelta(hours=12), fillcolor=COLORS["red"],
                      opacity=0.10, line_width=0)
    fig.update_layout(height=380, bargap=0.2)
    fig.update_yaxes(title_text="Units / day", secondary_y=False)
    fig.update_yaxes(title_text="Recorded stock", secondary_y=True, showgrid=False)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

st.write("")
left, right = st.columns([1.2, 1], gap="medium")
with left, st.container(key="card_why"):
    section("Why this item?")
    if len(alert):
        a = alert.iloc[0]
        st.markdown(reasons_html(a["reasons"], a["caveats"]), unsafe_allow_html=True)
        st.markdown(f'<div class="pg-item-meta" style="margin-top:8px">Likely cause: <b>{html.escape(cause_label(a))}'
                    f'</b> (unconfirmed)</div>', unsafe_allow_html=True)
        if isinstance(a.get("model_drivers"), str) and a["model_drivers"]:
            st.caption(f"Model drivers: {a['model_drivers']}")
    else:
        st.caption("This item is not in today's check list for this store.")
with right, st.container(key="card_peers"):
    section("Same item at other stores", "last 7 days")
    peers = load_peers(sku)
    peers = peers[(peers["date"] <= day) & (peers["date"] > day - pd.Timedelta(days=7))]
    if peers.empty:
        st.caption("No other store carries this item.")
    else:
        g = peers.groupby("store_id").agg(sold=("units_sold", "sum"), expected=("expected_units", "sum")).reset_index()
        g["label"] = g["store_id"].map(lambda x: names.get(x, x).split(",")[0])
        f2 = go.Figure()
        f2.add_bar(x=g["label"], y=g["expected"], name="Expected", marker_color=COLORS["sky"], opacity=0.45)
        f2.add_bar(x=g["label"], y=g["sold"], name="Sold",
                   marker_color=[COLORS["red"] if sid == store else COLORS["blue"] for sid in g["store_id"]])
        f2.update_layout(barmode="overlay", height=280, bargap=0.35)
        st.plotly_chart(f2, width="stretch", config={"displayModeBar": False})

st.write("")
with st.container(key="card_risk"):
    section("Risk score by detector", "gaps: item not eligible that day (sold, no stock, closed or sales missing)")
    f3 = go.Figure()
    for col in [c for c in s.columns if c.startswith("risk_")]:
        det = col.replace("risk_", "")
        f3.add_scatter(x=s["date"], y=s[col], name=det, mode="lines",
                       line=dict(color=DETECTOR_COLORS.get(det), width=2.4 if det == meta["primary_detector"] else 1.4),
                       connectgaps=False)
    f3.update_layout(height=240, yaxis=dict(range=[0, 100]))
    st.plotly_chart(f3, width="stretch", config={"displayModeBar": False})

footnote(meta, "Recorded stock is the system figure and does not prove the item is on the shelf.")
