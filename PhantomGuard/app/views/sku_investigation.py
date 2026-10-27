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
    if "sku_store" not in st.session_state or st.session_state["sku_store"] not in stores:
        preferred = st.session_state.get("pg_store")
        st.session_state["sku_store"] = preferred if preferred in stores else stores[0]
    c1, c2, c3 = st.columns([1.4, 2.2, 0.95], vertical_alignment="bottom")
    store = c1.selectbox("Store", stores, key="sku_store", format_func=lambda s: names.get(s, s))
    skus = idx[idx["store_id"] == store].sort_values("product_name")
    sku_list = skus["sku_id"].tolist()
    label_of = dict(zip(skus["sku_id"], skus["product_name"].astype(str) + "  ·  " + skus["sku_id"].astype(str)))
    if "sku_product" not in st.session_state or st.session_state["sku_product"] not in sku_list:
        preferred = st.session_state.get("pg_sku")
        if preferred not in sku_list:
            top = alerts[(alerts["date"] == day) & (alerts["store_id"] == store)].sort_values("rank")
            preferred = top["sku_id"].iloc[0] if len(top) else sku_list[0]
        st.session_state["sku_product"] = preferred if preferred in sku_list else sku_list[0]
    sku = c2.selectbox("Product", sku_list, key="sku_product", format_func=lambda k: label_of.get(k, k))
    if "sku_days" not in st.session_state:
        st.session_state["sku_days"] = 120
    days_back = c3.selectbox("History", [60, 120, 240, 365], key="sku_days",
                             format_func=lambda d: f"{d} days")
st.session_state["pg_store"] = store
st.session_state["pg_sku"] = sku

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
    section("What happened to this item", "Read the left axis for sales. Read the right axis for stock.")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if int(row["zero_streak"]) > 0 and pd.notna(row["streak_start_date"]):
        quiet_from = max(pd.Timestamp(row["streak_start_date"]), s["date"].min())
        fig.add_vrect(x0=quiet_from, x1=day + pd.Timedelta(hours=12), fillcolor="#FDE68A", opacity=0.45,
                      line_width=0, annotation_text="No sales", annotation_position="top left",
                      annotation_font_size=12)
    fig.add_bar(x=s["date"], y=s["units_sold"], name="Units sold that day", marker_color=COLORS["blue"],
                opacity=0.9, hovertemplate="Sold %{y:.0f} units<extra></extra>")
    fig.add_scatter(x=s["date"], y=s["expected_units"], name="Sales we expected",
                    line=dict(color=COLORS["teal"], width=2.4),
                    hovertemplate="Expected %{y:.1f} units<extra></extra>")
    fig.add_scatter(x=s["date"], y=s["on_hand"], name="Stock on the system", secondary_y=True,
                    line=dict(color=COLORS["amber"], width=2.4, dash="dot"),
                    hovertemplate="System stock %{y:.0f}<extra></extra>")
    miss = s[~s["sales_observed"]]
    if len(miss):
        fig.add_scatter(x=miss["date"], y=[0] * len(miss), mode="markers", name="Sales figure missing",
                        marker=dict(symbol="x", color=COLORS["slate"], size=8),
                        hovertemplate="No sales figure reported<extra></extra>")
    promo = s[s["promo_flag"]]
    if len(promo):
        top = float(s["units_sold"].max()) * 1.08 if s["units_sold"].max() > 0 else 1
        fig.add_scatter(x=promo["date"], y=[top] * len(promo), mode="markers", name="On promotion",
                        marker=dict(symbol="triangle-down", color=COLORS["green"], size=9),
                        hovertemplate="Promotion day<extra></extra>")
    fig.update_layout(height=400, bargap=0.25, hovermode="x unified",
                      legend=dict(orientation="h", y=1.08, yanchor="bottom", x=0, font=dict(size=12)),
                      margin=dict(l=64, r=64, t=72, b=8))
    fig.update_yaxes(title_text="Sold per day", secondary_y=False, rangemode="tozero")
    fig.update_yaxes(title_text="System stock", secondary_y=True, showgrid=False, rangemode="tozero")
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    quiet = int(row["zero_streak"])
    if quiet > 0 and pd.notna(row["on_hand"]):
        st.caption(f"The yellow band is the current silence: {quiet} days with no sales, while the system still "
                   f"records {row['on_hand']:.0f} units. The blue bars are what actually sold. The teal line is "
                   f"what this item usually sells. The orange dotted line is stock on the system, using the "
                   f"right-hand scale. Recorded stock does not prove the units are on the shelf.")
    else:
        st.caption("Blue bars are units sold that day. The teal line is the sales we expected. The orange dotted "
                   "line is stock on the system, using the right-hand scale. Recorded stock does not prove the "
                   "units are on the shelf.")

st.write("")
left, right = st.columns([1.2, 1], gap="medium")
with left, st.container(key="card_why"):
    section("Why this item?")
    if len(alert):
        a = alert.iloc[0]
        st.markdown(reasons_html(a["reasons"], a["caveats"]), unsafe_allow_html=True)
        st.markdown(f'<div class="pg-item-meta" style="margin-top:8px">Possible cause: <b>{html.escape(cause_label(a))}'
                    f'</b> (unconfirmed)</div>', unsafe_allow_html=True)
        if isinstance(a.get("model_drivers"), str) and a["model_drivers"]:
            st.caption(f"Model drivers: {a['model_drivers']}")
    else:
        st.caption("This item is not in today's check list for this store.")
with right, st.container(key="card_peers"):
    section("Same item at other stores", "Units in the last 7 days. Dark blue is this store.")
    peers = load_peers(sku)
    peers = peers[(peers["date"] <= day) & (peers["date"] > day - pd.Timedelta(days=7))]
    if peers.empty:
        st.caption("No other store carries this item.")
    else:
        g = peers.groupby("store_id").agg(sold=("units_sold", "sum"), expected=("expected_units", "sum")).reset_index()
        g["label"] = g["store_id"].map(lambda x: names.get(x, x).split(",")[0])
        f2 = go.Figure()
        f2.add_bar(x=g["label"], y=g["expected"], name="Sales we expected", marker_color=COLORS["sky"],
                   hovertemplate="%{x}<br>Expected %{y:.0f} units<extra></extra>")
        f2.add_bar(x=g["label"], y=g["sold"], name="Units actually sold",
                   marker_color=[COLORS["navy"] if sid == store else COLORS["blue"] for sid in g["store_id"]],
                   hovertemplate="%{x}<br>Sold %{y:.0f} units<extra></extra>")
        f2.update_layout(barmode="group", height=280, bargap=0.28,
                         yaxis=dict(title="Units in 7 days", rangemode="tozero"),
                         legend=dict(orientation="h", y=1.16, x=0), margin=dict(t=40, b=8))
        st.plotly_chart(f2, width="stretch", config={"displayModeBar": False})
        st.caption("Each pair of bars is one store. If this store sold nothing while the others sold the item, "
                   "the shelf here is the thing to check.")

st.write("")
with st.container(key="card_risk"):
    section("How high this item ranked", "0 is the bottom of the list and 100 is the top. A gap means that day was not scored.")
    f3 = go.Figure()
    for col in [c for c in s.columns if c.startswith("risk_")]:
        det = col.replace("risk_", "")
        f3.add_scatter(x=s["date"], y=s[col], name=det, mode="lines",
                       line=dict(color=DETECTOR_COLORS.get(det), width=2.4 if det == meta["primary_detector"] else 1.4),
                       connectgaps=False, hovertemplate=det + ": %{y:.0f}<extra></extra>")
    f3.update_layout(height=240, yaxis=dict(range=[0, 100], title="Rank score"),
                     legend=dict(orientation="h", y=1.16, x=0), margin=dict(t=36, b=8))
    st.plotly_chart(f3, width="stretch", config={"displayModeBar": False})

footnote(meta, "Recorded stock is the system figure and does not prove the item is on the shelf.")
