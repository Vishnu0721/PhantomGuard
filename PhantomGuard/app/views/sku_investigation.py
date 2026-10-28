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


def _plain_drivers(raw: str) -> str:
    """Turn model feature weights into short plain phrases for managers."""
    mapping = {
        "days since last delivery": "how long since the last delivery",
        "how unlikely the zero run is (log)": "how unusual this silence is",
        "recent demand trend": "whether demand was already falling",
        "peer sales ratio": "how peers are selling the same item",
        "zero streak": "days with no sale",
        "surprise": "how surprising the silence is",
        "store zero share": "whether the whole store looks quiet",
        "stock unchanged days": "stock not moving on the system",
        "receipt before streak": "a delivery just before sales stopped",
    }
    parts = []
    for chunk in str(raw).split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        name, _, _w = chunk.partition("(")
        name = name.strip().lower()
        label = next((v for k, v in mapping.items() if k in name), name.replace("_", " "))
        parts.append(label)
    return ", ".join(parts[:3]) if parts else ""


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
        f"{money(a['recoverable_next_h'], cur)} estimated at risk if still empty for 7 days", accent=True)
else:
    risk = row.get(f"risk_{meta['primary_detector']}")
    kpi(k[3], "Today's queue", "Not listed",
        f"rank score {risk:.0f}" if pd.notna(risk) else "not eligible today")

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

if len(alert):
    a = alert.iloc[0]
    horizon = int(cfg["revenue"]["forward_horizon_days"])
    rate = float(cfg["revenue"]["recovery_rate"])
    daily = float(max(a.get("expected_units", 0) or 0, a.get("base_rate", 0) or 0))
    st.caption(
        f"Estimated at risk for the next {horizon} days = "
        f"usual daily sales ({daily:.2f}) × {horizon} days × selling price "
        f"({money(a.get('unit_price', 0), cur)}) × recovery share ({rate:.0%}) "
        f"= {money(a['recoverable_next_h'], cur)}. "
        f"This is not a forecast that the model “predicts risk.” It is the margin we may keep losing "
        f"if the shelf stays empty."
    )

st.write("")
left, right = st.columns([1.2, 1], gap="medium")
with left, st.container(key="card_why"):
    section("What the data noticed", "Signals that put this item on the check list")
    if len(alert):
        a = alert.iloc[0]
        st.markdown(reasons_html(a["reasons"], a["caveats"]), unsafe_allow_html=True)
        st.markdown(f'<div class="pg-item-meta" style="margin-top:8px">Possible cause: <b>{html.escape(cause_label(a))}'
                    f'</b> (unconfirmed)</div>', unsafe_allow_html=True)
        drivers = a.get("model_drivers")
        if isinstance(drivers, str) and drivers.strip():
            plain = _plain_drivers(drivers)
            if plain:
                st.caption(f"The model also paid attention to: {plain}.")
            with st.expander("Technical model weights", expanded=False):
                st.code(drivers, language=None)
    else:
        st.caption("This item is not in today's check list for this store.")
with right, st.container(key="card_peers"):
    section("Same item across stores", "Last 7 days. Hover a bar for exact units. Dark blue is this store.")
    peers = load_peers(sku)
    peers = peers[(peers["date"] <= day) & (peers["date"] > day - pd.Timedelta(days=7))]
    if peers.empty:
        st.caption("No other store carries this item.")
    else:
        g = peers.groupby("store_id").agg(sold=("units_sold", "sum"), expected=("expected_units", "sum")).reset_index()
        g["label"] = g["store_id"].map(lambda x: names.get(x, x).split(",")[0].split(" · ")[0])
        g = g.sort_values("sold", ascending=False)
        this = g[g["store_id"] == store]
        best = g.iloc[0]
        least = g.iloc[-1]
        f2 = go.Figure()
        f2.add_bar(x=g["label"], y=g["expected"], name="Sales we expected", marker_color=COLORS["sky"],
                   hovertemplate="<b>%{x}</b><br>Expected %{y:.0f} units<extra></extra>")
        f2.add_bar(x=g["label"], y=g["sold"], name="Units actually sold",
                   marker_color=[COLORS["navy"] if sid == store else COLORS["blue"] for sid in g["store_id"]],
                   text=[f"{v:.0f}" for v in g["sold"]], textposition="outside", cliponaxis=False,
                   hovertemplate="<b>%{x}</b><br>Sold %{y:.0f} units<extra></extra>")
        f2.update_layout(barmode="group", height=300, bargap=0.28,
                         yaxis=dict(title="Units in 7 days", rangemode="tozero"),
                         legend=dict(orientation="h", y=1.14, yanchor="bottom", x=0),
                         margin=dict(t=48, b=8))
        st.plotly_chart(f2, width="stretch",
                        config={"displayModeBar": True, "displaylogo": False,
                                "modeBarButtonsToRemove": ["lasso2d", "select2d"]})
        sold_here = float(this["sold"].iloc[0]) if len(this) else 0.0
        if sold_here + 0.5 < float(best["sold"]) and float(best["sold"]) >= 1:
            st.info(
                f"**After a shelf check:** {best['label']} sold **{best['sold']:.0f}** units while "
                f"{least['label']} sold **{least['sold']:.0f}**. If this store’s shelf is empty, restock here first. "
                f"PhantomGuard never moves inventory by itself."
            )
            # Soft hand-off only: a draft message managers can send. No stock is written.
            if str(best["store_id"]) != str(store):
                product = str(row.get("product_name", sku))
                draft = (
                    f"Stock transfer request (draft — not executed by PhantomGuard)\n"
                    f"Item: {product} ({sku})\n"
                    f"From (quieter sales): {names.get(str(least['store_id']), least['label'])} "
                    f"— sold {least['sold']:.0f} in 7 days\n"
                    f"To (stronger sales): {names.get(str(best['store_id']), best['label'])} "
                    f"— sold {best['sold']:.0f} in 7 days\n"
                    f"Suggested next step: both managers confirm physical counts, then approve any move "
                    f"in the store ops / WMS process.\n"
                    f"Date: {day:%Y-%m-%d}"
                )
                with st.expander("Draft a message to the other store manager", expanded=False):
                    st.caption("This only prepares text you can copy. It does not change on-hand stock.")
                    st.text_area("Request text", value=draft, height=150, key=f"xfer_draft_{store}_{sku}")
                    if st.button("Save draft in this browser session", key=f"xfer_save_{store}_{sku}"):
                        bag = st.session_state.setdefault("pg_transfer_drafts", [])
                        bag.append({"date": day.strftime("%Y-%m-%d"), "sku_id": str(sku),
                                    "from_store": str(least["store_id"]), "to_store": str(best["store_id"]),
                                    "text": draft})
                        st.success(f"Draft saved locally ({len(bag)} in this session). Still not a stock move.")
        else:
            st.caption("Hover the bars to compare stores. A quiet store with positive system stock is the "
                       "shelf to check first.")

st.write("")
with st.container(key="card_risk"):
    section("Was this item on the daily list?",
            "Filled days = it was scored. Higher = closer to the top of that day’s checks.")
    prim = meta["primary_detector"]
    prim_col = f"risk_{prim}"
    f3 = go.Figure()
    if prim_col in s.columns:
        scored = s[s[prim_col].notna()]
        f3.add_scatter(
            x=s["date"], y=s[prim_col], name=f"Rank score · {prim}",
            mode="lines+markers",
            line=dict(color=COLORS["blue"], width=2.6),
            marker=dict(size=5),
            connectgaps=False,
            hovertemplate="%{x|%d %b}: score %{y:.0f}<extra></extra>")
        if len(scored):
            urgent = scored[scored[prim_col] >= 70]
            if len(urgent):
                f3.add_scatter(x=urgent["date"], y=urgent[prim_col], mode="markers", name="Urgent (70+)",
                               marker=dict(size=9, color=COLORS["amber"], symbol="diamond"),
                               hovertemplate="Urgent on %{x|%d %b}: %{y:.0f}<extra></extra>")
    f3.add_hline(y=70, line_dash="dot", line_color=COLORS["amber"], opacity=0.65,
                 annotation_text="Urgent band", annotation_position="top left")
    f3.update_layout(height=280, yaxis=dict(range=[0, 105], title="Rank score (0 = bottom, 100 = top)"),
                     legend=dict(orientation="h", y=1.12, yanchor="bottom", x=0),
                     margin=dict(t=48, b=8))
    st.plotly_chart(f3, width="stretch", config={"displayModeBar": False})
    st.caption("Gaps mean the item was not a shelf-check candidate that day (it sold, had no stock, or was ineligible).")
    other = [c for c in s.columns if c.startswith("risk_") and c != prim_col]
    if other:
        with st.expander("Compare other detectors", expanded=False):
            f4 = go.Figure()
            for col in [prim_col] + other:
                det = col.replace("risk_", "")
                f4.add_scatter(x=s["date"], y=s[col], name=det, mode="lines",
                               line=dict(color=DETECTOR_COLORS.get(det),
                                         width=2.4 if det == prim else 1.3,
                                         dash="solid" if det == prim else "dot"),
                               connectgaps=False)
            f4.update_layout(height=240, yaxis=dict(range=[0, 105]),
                             legend=dict(orientation="h", y=1.1, x=0), margin=dict(t=36, b=4))
            st.plotly_chart(f4, width="stretch", config={"displayModeBar": False})

footnote(meta, "Recorded stock is the system figure and does not prove the item is on the shelf.")
