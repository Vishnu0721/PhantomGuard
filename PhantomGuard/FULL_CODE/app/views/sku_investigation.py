from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from components.access import (
    filter_stores_frame,
    render_no_store_access_gate,
    require_authentication,
    require_page,
    require_store_access,
)
from components.data import (
    get_audit_store,
    get_config,
    get_manager_message_store,
    load_alerts,
    load_meta,
    load_peers,
    load_series,
    pipeline_ready,
    product_master,
    sku_index,
)
from plotly.subplots import make_subplots

from src.auth import has_permission
from src.manager_messages import (
    confirm_send_to_peer,
    messages_enabled,
    send_review_to_author,
    split_subject_body,
)

# Prefer constant from auth when present; fall back so a stale process never hard-crashes the page.
try:
    from src.auth import PERM_SEND_OPS_MESSAGE as _PERM_SEND
except ImportError:  # pragma: no cover
    _PERM_SEND = "send_ops_message"
from components.ui import (
    COLORS,
    DETECTOR_COLORS,
    cause_label,
    footnote,
    kpi_cards,
    money,
    no_data_message,
    reasons_html,
    risk_badge,
    section,
    setup_page,
    store_labels,
)

from src.alert_clarity import manager_brief
from src.egi import egi_enabled, investigate_alert
from src.shrink_review import latest_count_snapshot

user = require_authentication()
require_page(user, "sku_investigation")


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

render_no_store_access_gate(user, page_title="SKU Investigation")

meta, alerts, cfg = load_meta(), load_alerts(), get_config()
alerts = filter_stores_frame(alerts, user)
idx = filter_stores_frame(sku_index(), user)
if alerts.empty or idx.empty:
    setup_page("SKU Investigation")
    st.info("No SKUs/alerts in your assigned stores for the available data window.")
    st.stop()
cur = cfg["revenue"]["currency"]
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max()))
setup_page("SKU Investigation", "Sales vs stock for this item — summary first, chart second.", meta, day)
names = store_labels(idx if "store_name" in idx.columns else alerts)

with st.container(key="filters"):
    stores = sorted(idx["store_id"].unique(), key=lambda s: names.get(s, s))
    if "sku_store" not in st.session_state or st.session_state["sku_store"] not in stores:
        preferred = st.session_state.get("pg_store")
        st.session_state["sku_store"] = preferred if preferred in stores else stores[0]
    c1, c2, c3 = st.columns([1.4, 2.2, 0.95], vertical_alignment="bottom")
    store = c1.selectbox("Store", stores, key="sku_store", format_func=lambda s: names.get(s, s))
    require_store_access(user, store)
    skus = idx[idx["store_id"] == store].sort_values("product_name")
    sku_list = skus["sku_id"].tolist()
    label_of = dict(
        zip(skus["sku_id"], skus["product_name"].astype(str) + "  ·  " + skus["sku_id"].astype(str), strict=False)
    )
    if "sku_product" not in st.session_state or st.session_state["sku_product"] not in sku_list:
        preferred = st.session_state.get("pg_sku")
        if preferred not in sku_list:
            top = alerts[(alerts["date"] == day) & (alerts["store_id"] == store)].sort_values("rank")
            preferred = top["sku_id"].iloc[0] if len(top) else sku_list[0]
        st.session_state["sku_product"] = preferred if preferred in sku_list else sku_list[0]
    sku = c2.selectbox("Product", sku_list, key="sku_product", format_func=lambda k: label_of.get(k, k))
    if "sku_days" not in st.session_state:
        st.session_state["sku_days"] = 120
    days_back = c3.selectbox("History", [60, 120, 240, 365], key="sku_days", format_func=lambda d: f"{d} days")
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
facts = [
    ("Brand", info.get("brand")),
    ("Category", " › ".join(str(x) for x in (info.get("category"), info.get("subcategory")) if pd.notna(x))),
    ("Pack", info.get("pack_size")),
    ("MRP", money(info["mrp"], cur) if pd.notna(info.get("mrp")) else None),
    ("Selling price", money(info["unit_price"], cur) if pd.notna(info.get("unit_price")) else None),
    ("Barcode", info.get("barcode")),
]
facts = [(k, v) for k, v in facts if v not in (None, "") and str(v) != "nan"]
st.write("")
with st.container(key="card_item"):
    badge = risk_badge(alert.iloc[0]["risk_score"]) if len(alert) else ""
    st.markdown(
        f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px">'
        f'<div><div class="pg-item-title">{html.escape(str(row["product_name"]))}</div>'
        f'<div class="pg-item-meta">{html.escape(sku)} · {html.escape(names.get(store, store))}</div></div>'
        f"<div>{badge}</div></div>"
        + (
            f'<div class="pg-kv" style="grid-template-columns:repeat({len(facts)},1fr)">'
            + "".join(f"<div><span>{k}</span><b>{html.escape(str(v))}</b></div>" for k, v in facts)
            + "</div>"
            if facts
            else ""
        ),
        unsafe_allow_html=True,
    )

# S3: system vs physical only when an inspection count exists (never invent physical).
_snap = latest_count_snapshot(
    get_audit_store().all(),
    store_id=store,
    sku_id=sku,
    system_on_hand=row.get("on_hand"),
)
if _snap["available"]:
    var = _snap["variance"]
    phys = (
        f"{_snap['physical_count']:.0f}",
        f"last check {_snap.get('alert_date') or '—'} · {_snap.get('status_label') or ''}",
    )
    var_card = (
        f"{var:+.0f}" if var is not None else "—",
        "system − counted · positive = shortage gap (not proven theft)",
    )
else:
    phys = ("Not counted", "Record a check on Physical Inspection")
    var_card = ("—", "Available after a shelf / corrected count")
if len(alert):
    a = alert.iloc[0]
    q4 = (
        f"#{int(a['rank'])} of {meta['top_k']}",
        f"{money(a['recoverable_next_h'], cur)} estimated at risk if still empty for 7 days",
        True,
    )
else:
    risk = row.get(f"risk_{meta['primary_detector']}")
    q4 = ("Not listed", f"rank score {risk:.0f}" if pd.notna(risk) else "not eligible today", False)
kpi_cards(
    [
        (
            "System stock",
            f"{row['on_hand']:.0f}" if pd.notna(row["on_hand"]) else "n/a",
            f"POS / system figure on {day:%d %b}",
        ),
        ("Physical count", phys[0], phys[1]),
        ("Variance", var_card[0], var_card[1]),
        ("Today's queue", q4[0], q4[1], q4[2]),
    ]
)
streak_txt = f"{int(row['zero_streak'])}d no sale" if int(row["zero_streak"]) > 0 else "sold today"
base_txt = f"{row['base_rate']:.1f}/day ({row['velocity_band']})" if pd.notna(row["base_rate"]) else "n/a"
_exp = row.get("expected_units_in_streak")
if pd.notna(_exp):
    st.caption(f"{streak_txt} · normal demand {base_txt} · expected in streak {_exp:,.0f}")
else:
    st.caption(f"{streak_txt} · normal demand {base_txt}")
if not _snap["available"]:
    if st.button("Record check to capture physical count", key="sku_record_count"):
        st.session_state["pg_inspect_store"] = store
        st.session_state["pg_sku"] = sku
        st.switch_page("views/physical_inspection.py")
elif _snap.get("variance") is not None and _snap["variance"] > 0:
    st.caption(
        f"Last physical count variance {_snap['variance']:+.0f} (system − counted) · record another check to update."
    )

st.write("")
# Manager strip — derived only from fields already on the alert / series row.
brief_src = alert.iloc[0] if len(alert) else row
brief = manager_brief(brief_src)
with st.container(key="card_brief"):
    section("Summary", "unconfirmed until a shelf check")
    st.markdown(
        f'<div class="pg-brief">'
        f'<div class="cell"><span>What happened</span><b>{html.escape(brief["what_happened"])}</b></div>'
        f'<div class="cell"><span>Suspected cause</span><b>{html.escape(brief["suspected_cause"])}</b></div>'
        f'<div class="cell"><span>What to verify</span><b>{html.escape(brief["what_to_verify"])}</b></div>'
        f"</div>",
        unsafe_allow_html=True,
    )

# EGI Phase 2 — evidence-grounded investigation (rules only; never mutates Top-20)
if egi_enabled(cfg):
    with st.expander("Evidence-grounded investigation (advisory)", expanded=False):
        try:
            alert_src = alert.iloc[0] if len(alert) else row
            audits_all = get_audit_store().all()
            dual_pending = False
            vru_id = None
            try:
                from components.data import get_dual_count_store, get_vru_store
                from src.vru import vru_enabled as _vru_on

                gate = get_dual_count_store().pending_for(day.strftime("%Y-%m-%d"), store, sku)
                dual_pending = gate is not None
                if _vru_on(cfg):
                    latest = get_vru_store().latest_for(day.strftime("%Y-%m-%d"), store, sku)
                    if latest and latest.get("status") == "issued":
                        vru_id = latest.get("certificate_id")
            except Exception:
                dual_pending = False
                vru_id = None

            eg = investigate_alert(
                alert_src,
                series=s,
                audits=audits_all if len(audits_all) else None,
                day=day,
                cfg=cfg,
                dual_pending=dual_pending,
                vru_certificate_id=vru_id,
            )
            st.caption(eg.get("honesty_note") or "")
            primary = (eg.get("next_checks") or {}).get("primary") or {}
            if primary:
                st.info(
                    f"**Next discriminating check:** {primary.get('label')} — {primary.get('reason')}"
                )
            hyps = eg.get("hypotheses") or []
            if hyps:
                st.markdown("**Hypotheses** (unconfirmed · citations required)")
                for h in hyps:
                    cites = ", ".join(h.get("cited_evidence_ids") or [])[:180]
                    miss = ", ".join(h.get("missing_evidence") or [])[:120]
                    st.markdown(
                        f"- `{h.get('status')}` **{html.escape(str(h.get('label') or ''))}**  \n"
                        f"  cites: `{html.escape(cites)}`  \n"
                        f"  missing: `{html.escape(miss)}`"
                    )
            pack = eg.get("pack") or {}
            ev = pack.get("evidence") or []
            if ev:
                with st.expander(f"Evidence pack ({len(ev)} items)", expanded=False):
                    show = pd.DataFrame(
                        [
                            {
                                "id": e.get("evidence_id"),
                                "type": e.get("type"),
                                "label": e.get("label"),
                                "value": str(e.get("value"))[:80],
                                "date": e.get("date"),
                                "note": e.get("note") or "",
                            }
                            for e in ev
                        ]
                    )
                    st.dataframe(show, hide_index=True, width="stretch", height=260)
            checks = (eg.get("next_checks") or {}).get("checks") or []
            if len(checks) > 1:
                st.caption("Other checks: " + " · ".join(c.get("label") for c in checks[1:4]))
            st.caption(
                f"EGI {eg.get('policy_version')} · LLM off · does not change ranking / P@20"
            )
        except Exception as exc:
            st.caption(f"EGI unavailable: {exc}")

with st.container(key="card_history"):
    section("Sales vs stock", "blue sold · teal expected · orange stock (right axis)")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    if int(row["zero_streak"]) > 0 and pd.notna(row["streak_start_date"]):
        quiet_from = max(pd.Timestamp(row["streak_start_date"]), s["date"].min())
        fig.add_vrect(
            x0=quiet_from,
            x1=day + pd.Timedelta(hours=12),
            fillcolor="#FDE68A",
            opacity=0.45,
            line_width=0,
            annotation_text="No sales",
            annotation_position="top left",
            annotation_font_size=12,
        )
    fig.add_bar(
        x=s["date"],
        y=s["units_sold"],
        name="Units sold that day",
        marker_color=COLORS["blue"],
        opacity=0.9,
        hovertemplate="Sold %{y:.0f} units<extra></extra>",
    )
    fig.add_scatter(
        x=s["date"],
        y=s["expected_units"],
        name="Sales we expected",
        line=dict(color=COLORS["teal"], width=2.4),
        hovertemplate="Expected %{y:.1f} units<extra></extra>",
    )
    fig.add_scatter(
        x=s["date"],
        y=s["on_hand"],
        name="Stock on the system",
        secondary_y=True,
        line=dict(color=COLORS["amber"], width=2.4, dash="dot"),
        hovertemplate="System stock %{y:.0f}<extra></extra>",
    )
    miss = s[~s["sales_observed"]]
    if len(miss):
        fig.add_scatter(
            x=miss["date"],
            y=[0] * len(miss),
            mode="markers",
            name="Sales figure missing",
            marker=dict(symbol="x", color=COLORS["slate"], size=8),
            hovertemplate="No sales figure reported<extra></extra>",
        )
    promo = s[s["promo_flag"]]
    if len(promo):
        top = float(s["units_sold"].max()) * 1.08 if s["units_sold"].max() > 0 else 1
        fig.add_scatter(
            x=promo["date"],
            y=[top] * len(promo),
            mode="markers",
            name="On promotion",
            marker=dict(symbol="triangle-down", color=COLORS["green"], size=9),
            hovertemplate="Promotion day<extra></extra>",
        )
    fig.update_layout(
        height=400,
        bargap=0.25,
        hovermode="x unified",
        legend=dict(orientation="h", y=1.08, yanchor="bottom", x=0, font=dict(size=12)),
        margin=dict(l=64, r=64, t=72, b=8),
    )
    fig.update_yaxes(title_text="Sold per day", secondary_y=False, rangemode="tozero")
    fig.update_yaxes(title_text="System stock", secondary_y=True, showgrid=False, rangemode="tozero")
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    quiet = int(row["zero_streak"])
    if quiet > 0 and pd.notna(row["on_hand"]):
        st.caption(f"Yellow = {quiet}d no sale · system stock {row['on_hand']:.0f} (not proof it’s on shelf).")

if len(alert):
    a = alert.iloc[0]
    st.caption(
        f"At risk (estimate): {money(a['recoverable_next_h'], cur)} over "
        f"{int(cfg['revenue']['forward_horizon_days'])}d — not a model probability."
    )

st.write("")
left, right = st.columns([1.2, 1], gap="medium")
with left, st.container(key="card_why"):
    section("Signals", "why it’s on the list")
    if len(alert):
        a = alert.iloc[0]
        st.markdown(reasons_html(a["reasons"], a["caveats"]), unsafe_allow_html=True)
        st.caption(f"Cause hint: {cause_label(a)} (unconfirmed)")
        drivers = a.get("model_drivers")
        if isinstance(drivers, str) and drivers.strip():
            with st.expander("Model weights", expanded=False):
                plain = _plain_drivers(drivers)
                if plain:
                    st.caption(plain)
                st.code(drivers, language=None)
    else:
        st.caption("Not on today’s list for this store.")
with right, st.container(key="card_peers"):
    section("Peers (7 days)", "dark bar = this store")
    peers = load_peers(sku)
    peers = peers[(peers["date"] <= day) & (peers["date"] > day - pd.Timedelta(days=7))]
    if peers.empty:
        st.caption("No peer stores.")
    else:
        g = peers.groupby("store_id").agg(sold=("units_sold", "sum"), expected=("expected_units", "sum")).reset_index()
        g["label"] = g["store_id"].map(lambda x: names.get(x, x).split(",")[0].split(" · ")[0])
        g = g.sort_values("sold", ascending=False)
        this = g[g["store_id"] == store]
        best = g.iloc[0]
        least = g.iloc[-1]
        f2 = go.Figure()
        f2.add_bar(
            x=g["label"],
            y=g["expected"],
            name="Expected",
            marker_color=COLORS["sky"],
            hovertemplate="<b>%{x}</b><br>Expected %{y:.0f}<extra></extra>",
        )
        f2.add_bar(
            x=g["label"],
            y=g["sold"],
            name="Sold",
            marker_color=[COLORS["navy"] if sid == store else COLORS["blue"] for sid in g["store_id"]],
            text=[f"{v:.0f}" for v in g["sold"]],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="<b>%{x}</b><br>Sold %{y:.0f}<extra></extra>",
        )
        f2.update_layout(
            barmode="group",
            height=300,
            bargap=0.28,
            yaxis=dict(title="Units", rangemode="tozero"),
            legend=dict(orientation="h", y=1.14, yanchor="bottom", x=0),
            margin=dict(t=48, b=8),
        )
        st.plotly_chart(f2, width="stretch", config={"displayModeBar": False, "displaylogo": False})
        sold_here = float(this["sold"].iloc[0]) if len(this) else 0.0
        if sold_here + 0.5 < float(best["sold"]) and float(best["sold"]) >= 1:
            st.caption(
                f"Peer gap: {best['label']} sold {best['sold']:.0f} · {least['label']} sold {least['sold']:.0f}. "
                "Confirm shelves before any transfer."
            )
            if str(best["store_id"]) != str(store):
                product = str(row.get("product_name", sku))
                quiet_name = names.get(str(least["store_id"]), least["label"])
                busy_name = names.get(str(best["store_id"]), best["label"])
                draft = (
                    f"Subject: Stock check request — {product}\n\n"
                    f"Hello,\n\n"
                    f"Could you please confirm physical shelf and backroom counts for the item below?\n\n"
                    f"Item: {product}\n"
                    f"SKU: {sku}\n"
                    f"As of: {day:%d %b %Y}\n\n"
                    f"Last 7 days (panel sales):\n"
                    f"  • {quiet_name}: {least['sold']:.0f} units sold\n"
                    f"  • {busy_name}: {best['sold']:.0f} units sold\n\n"
                    f"If the quieter store has sellable stock and the busier store needs shelf fill, "
                    f"please coordinate any transfer through store ops / WMS after both managers "
                    f"confirm counts.\n\n"
                    f"Thank you.\n"
                    f"— Prepared in PhantomGuard for discussion only (does not move stock)"
                )
                with st.expander("Manager message (human-in-loop)", expanded=False):
                    st.caption(
                        "Draft → email yourself to review → edit → send to peer. PhantomGuard never transfers stock."
                    )
                    draft_edit = st.text_area(
                        "Message",
                        value=draft,
                        height=260,
                        key=f"xfer_draft_{store}_{sku}",
                    )
                    can_send = has_permission(user.get("role", ""), _PERM_SEND)
                    cfg = get_config()
                    msg_on = messages_enabled(cfg)
                    if not msg_on:
                        st.caption(
                            "Email send is **off** (`innovations.manager_messages.enabled`). "
                            "You can still copy the draft or dry-run."
                        )
                    peer_email = st.text_input(
                        "Peer manager email (final send)",
                        value="",
                        key=f"xfer_peer_{store}_{sku}",
                        placeholder="manager@store.example",
                    )
                    b1, b2, b3 = st.columns(3)
                    if b1.button("Copy-ready only", key=f"xfer_save_{store}_{sku}"):
                        bag = st.session_state.setdefault("pg_transfer_drafts", [])
                        bag.append(
                            {
                                "date": day.strftime("%Y-%m-%d"),
                                "sku_id": str(sku),
                                "from_store": str(least["store_id"]),
                                "to_store": str(best["store_id"]),
                                "text": draft_edit,
                            }
                        )
                        st.success(f"Saved in session ({len(bag)}). Not a stock move.")
                    if can_send and b2.button(
                        "Email me to review",
                        key=f"xfer_review_{store}_{sku}",
                        disabled=not msg_on,
                    ):
                        subj, body = split_subject_body(draft_edit)
                        mstore = get_manager_message_store()
                        row = mstore.create_draft(
                            author_user_id=str(user["id"]),
                            author_email=str(user.get("email") or ""),
                            author_role=str(user.get("role") or ""),
                            subject=subj,
                            body_text=body,
                            sku_id=str(sku),
                            product_name=str(product),
                            from_store_id=str(least["store_id"]),
                            to_store_id=str(best["store_id"]),
                            alert_date=day.strftime("%Y-%m-%d"),
                        )
                        try:
                            res = send_review_to_author(mstore, row["id"], cfg=cfg, dry_run=False)
                            if res.get("ok"):
                                st.success(
                                    f"Review mail sent to **{res.get('to')}**. "
                                    f"Token: `{res.get('token')}` — use outbox below to edit/send."
                                )
                            else:
                                st.error(res.get("error") or "Send failed")
                        except Exception as exc:
                            st.error(str(exc))
                    if can_send and b3.button(
                        "Dry-run review mail",
                        key=f"xfer_dry_{store}_{sku}",
                    ):
                        subj, body = split_subject_body(draft_edit)
                        mstore = get_manager_message_store()
                        row = mstore.create_draft(
                            author_user_id=str(user["id"]),
                            author_email=str(user.get("email") or "you@example.com"),
                            author_role=str(user.get("role") or ""),
                            subject=subj,
                            body_text=body,
                            sku_id=str(sku),
                            product_name=str(product),
                            from_store_id=str(least["store_id"]),
                            to_store_id=str(best["store_id"]),
                            alert_date=day.strftime("%Y-%m-%d"),
                        )
                        res = send_review_to_author(mstore, row["id"], cfg=cfg, dry_run=True)
                        st.info(f"Dry-run OK · token `{res.get('token')}` · would email {res.get('to')}")

                    st.markdown("##### Outbox (this account)")
                    token_in = st.text_input(
                        "Review token",
                        key=f"xfer_token_{store}_{sku}",
                        placeholder="Paste token from your review email",
                    )
                    if token_in and can_send:
                        mstore = get_manager_message_store()
                        pending = mstore.get_by_token(token_in.strip())
                        if not pending:
                            st.warning("No pending message for that token.")
                        else:
                            edit_subj = st.text_input(
                                "Subject",
                                value=pending["subject"],
                                key=f"xfer_subj_{store}_{sku}",
                            )
                            edit_body = st.text_area(
                                "Body",
                                value=pending["body_text"],
                                height=180,
                                key=f"xfer_body_{store}_{sku}",
                            )
                            s1, s2 = st.columns(2)
                            if s1.button(
                                "Send to peer", type="primary", key=f"xfer_send_{store}_{sku}", disabled=not msg_on
                            ):
                                try:
                                    out = confirm_send_to_peer(
                                        mstore,
                                        pending["id"],
                                        peer_email=peer_email,
                                        subject=edit_subj,
                                        body_text=edit_body,
                                        cfg=cfg,
                                        dry_run=False,
                                    )
                                    if out.get("ok"):
                                        st.success(f"Sent to **{out.get('to')}** via {out.get('channel')}.")
                                    else:
                                        st.error(out.get("error") or "Send failed")
                                except Exception as exc:
                                    st.error(str(exc))
                            if s2.button("Cancel draft", key=f"xfer_cancel_{store}_{sku}"):
                                mstore.cancel(pending["id"], note="cancelled_in_ui")
                                st.info("Cancelled.")

st.write("")
with st.container(key="card_risk"):
    section("On the daily list?", "higher = closer to top of that day’s checks")
    prim = meta["primary_detector"]
    prim_col = f"risk_{prim}"
    f3 = go.Figure()
    if prim_col in s.columns:
        scored = s[s[prim_col].notna()]
        f3.add_scatter(
            x=s["date"],
            y=s[prim_col],
            name=f"Rank score · {prim}",
            mode="lines+markers",
            line=dict(color=COLORS["blue"], width=2.6),
            marker=dict(size=5),
            connectgaps=False,
            hovertemplate="%{x|%d %b}: score %{y:.0f}<extra></extra>",
        )
        if len(scored):
            urgent = scored[scored[prim_col] >= 70]
            if len(urgent):
                f3.add_scatter(
                    x=urgent["date"],
                    y=urgent[prim_col],
                    mode="markers",
                    name="Urgent (70+)",
                    marker=dict(size=9, color=COLORS["amber"], symbol="diamond"),
                    hovertemplate="Urgent on %{x|%d %b}: %{y:.0f}<extra></extra>",
                )
    f3.add_hline(
        y=70,
        line_dash="dot",
        line_color=COLORS["amber"],
        opacity=0.65,
        annotation_text="Urgent band",
        annotation_position="top left",
    )
    f3.update_layout(
        height=280,
        yaxis=dict(range=[0, 105], title="Rank score (0 = bottom, 100 = top)"),
        legend=dict(orientation="h", y=1.12, yanchor="bottom", x=0),
        margin=dict(t=48, b=8),
    )
    st.plotly_chart(f3, width="stretch", config={"displayModeBar": False})
    st.caption(
        "Gaps mean the item was not a shelf-check candidate that day (it sold, had no stock, or was ineligible)."
    )
    other = [c for c in s.columns if c.startswith("risk_") and c != prim_col]
    if other:
        with st.expander("Compare other detectors", expanded=False):
            f4 = go.Figure()
            for col in [prim_col] + other:
                det = col.replace("risk_", "")
                f4.add_scatter(
                    x=s["date"],
                    y=s[col],
                    name=det,
                    mode="lines",
                    line=dict(
                        color=DETECTOR_COLORS.get(det),
                        width=2.4 if det == prim else 1.3,
                        dash="solid" if det == prim else "dot",
                    ),
                    connectgaps=False,
                )
            f4.update_layout(
                height=240, yaxis=dict(range=[0, 105]), legend=dict(orientation="h", y=1.1, x=0), margin=dict(t=36, b=4)
            )
            st.plotly_chart(f4, width="stretch", config={"displayModeBar": False})

footnote(meta, "Recorded stock is the system figure and does not prove the item is on the shelf.")
