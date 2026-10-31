from __future__ import annotations

import html

import pandas as pd
import streamlit as st
from components.access import (
    can_record_inspection,
    filter_stores_frame,
    get_authorized_store_ids,
    render_no_store_access_gate,
    require_authentication,
    require_page,
    require_store_access,
)
from components.data import (
    get_adjustment_store,
    get_audit_store,
    get_case_store,
    get_config,
    get_dual_count_store,
    get_escalation_store,
    get_paths,
    get_vru_store,
    load_alerts,
    load_meta,
    load_post_check_metrics,
    pipeline_ready,
)
from components.ui import (
    alert_key_html,
    cause_label,
    close_the_loop,
    footnote,
    kpi,
    money,
    no_data_message,
    reasons_html,
    recent_check_chip_html,
    risk_badge,
    section,
    setup_page,
    status_chip_html,
    store_labels,
    verify_label_chip_html,
)

from src.adjustment_proposals import AdjustmentSelfApprovalError, should_propose_adjustment
from src.alert_clarity import manager_brief, next_action
from src.alert_status import RECENT_CHECK_DAYS, derive_alert_status, recent_check
from src.audit_service import ACTIONS, CONFIRMED, OUTCOMES, confirmed_gap_rupees
from src.auth import (
    ADMIN,
    PERM_ACK_ESCALATION,
    PERM_APPROVE_ADJUSTMENT,
    PERM_APPROVE_DUAL_COUNT,
    has_permission,
)
from src.case_service import STATUS_AWAITING_DUAL_COUNT, STATUS_COUNTED, STATUS_ESCALATED, STATUS_FOLLOW_UP
from src.dual_count import DualCountSelfApprovalError, requires_dual_count
from src.escalation import should_escalate
from src.ops_loop import alert_key
from src.outcome_verify import POST_CHECK_DAYS, enrich_audit_outcomes, recurrence_set
from src.vru import CAUSE_CODES, evaluate_clearance_eligibility, vru_cfg, vru_enabled

user = require_authentication()
require_page(user, "physical_inspection")

if not pipeline_ready():
    setup_page("Physical Inspection")
    no_data_message()
    st.stop()

render_no_store_access_gate(user, page_title="Physical Inspection")

meta = load_meta()
alerts = filter_stores_frame(load_alerts(), user)
day = pd.Timestamp(st.session_state.get("pg_date", alerts["date"].max())) if len(alerts) else None
setup_page(
    "Physical Inspection",
    "What did the manager verify and do? Record outcome, action taken, and whether follow-up is needed.",
    meta,
    day,
)

allow_write = can_record_inspection(user)
if not allow_write:
    st.info("Your role can view inspection history but cannot record new shelf counts.")

store_db = get_audit_store()
if day is None or alerts.empty:
    st.info("No alerts in your assigned stores for the available data window.")
    st.stop()
today = alerts[alerts["date"] == day]
if today.empty:
    st.info("No alerts for this date in your assigned stores.")
    st.stop()
names = store_labels(alerts)

with st.container(key="filters"):
    stores = sorted(today["store_id"].unique(), key=lambda s: names.get(s, s))
    default_store = st.session_state.get("pg_inspect_store", st.session_state.get("pg_store"))
    c1, c2, c3 = st.columns([1.3, 2.4, 1.3])
    store = c1.selectbox(
        "Store",
        stores,
        index=stores.index(default_store) if default_store in stores else 0,
        format_func=lambda s: names.get(s, s),
    )
    require_store_access(user, store)
    queue = today[today["store_id"] == store].sort_values("rank")
    done = store_db.latest_per_alert()
    done = done[(done["alert_date"] == day.strftime("%Y-%m-%d")) & (done["store_id"] == store)] if len(done) else done
    done_skus = set(done["sku_id"]) if len(done) else set()
    skus = queue["sku_id"].tolist()
    label_of = {
        r["sku_id"]: f"#{int(r['rank'])}  {r['product_name']}" + ("  ✓" if r["sku_id"] in done_skus else "")
        for _, r in queue.iterrows()
    }
    default_sku = st.session_state.get("pg_sku")
    sku = c2.selectbox(
        "Item to check",
        skus,
        index=skus.index(default_sku) if default_sku in skus else 0,
        format_func=lambda k: label_of[k],
    )
    inspector = c3.text_input(
        "Recorded as",
        value=user.get("display_name") or user.get("email") or "",
        disabled=True,
        help="Signed-in user — inspections are attributed to this account (not free-text).",
    )
n_done = len(done_skus & set(skus))
st.progress(n_done / max(len(queue), 1), text=f"{n_done} of {len(queue)} checks recorded at {names.get(store, store)}")
a = queue[queue["sku_id"] == sku].iloc[0]
brief = manager_brief(a)
akey = alert_key(day, store, a["sku_id"])
all_audits = store_db.all()
recent = recent_check(all_audits, store, a["sku_id"], day, lookback_days=RECENT_CHECK_DAYS)
# Today's latest audit for this store×SKU (status chip).
today_audit = done[done["sku_id"].astype(str) == str(sku)] if len(done) else done
if len(today_audit):
    ta = today_audit.iloc[-1]
    today_status = derive_alert_status(ta.get("outcome"), ta.get("follow_up_needed"), ta.get("action_taken"))
    today_done_by = ta.get("inspector")
else:
    today_status = "To check"
    today_done_by = None

left, right = st.columns([1, 1.1], gap="medium")
with left, st.container(key="card_alert"):
    meta_line = " · ".join(x for x in (a.get("brand", ""), a.get("pack_size", ""), a["sku_id"], a["category"]) if x)
    done_line = ""
    if isinstance(today_done_by, str) and today_done_by.strip():
        done_line = f'<div class="pg-item-meta">Done by: <b>{html.escape(today_done_by.strip())}</b></div>'
    st.markdown(
        f"{risk_badge(a['risk_score'])} {status_chip_html(today_status)}"
        f'<div class="pg-item-title" style="margin-top:8px">{html.escape(a["product_name"])}</div>'
        f'<div class="pg-item-meta">{html.escape(meta_line)}</div>'
        f"{alert_key_html(akey)}{done_line}"
        f"{recent_check_chip_html(recent['label'] if recent else '')}"
        f'<div class="pg-kv" style="grid-template-columns:1fr 1fr"><div><span>System stock</span>'
        f"<b>{int(a['on_hand'])}</b></div>"
        f"<div><span>Days no sale</span><b>{int(a['zero_streak'])}</b></div></div>",
        unsafe_allow_html=True,
    )
    if recent:
        st.caption(
            f"Soft note only — this SKU was already inspected in the last {RECENT_CHECK_DAYS} days. "
            "It stays on the list; confirm whether a re-check is still needed."
        )
    # Phase 2 — adaptive recommendation (advisory; does not hide the form)
    try:
        from src.adaptive_inspection import adaptive_enabled, recommend_action

        cfg_pi = get_config()
        if adaptive_enabled(cfg_pi):
            ad = (cfg_pi.get("innovations") or {}).get("adaptive_inspection") or {}
            ans = recommend_action(
                a,
                audits=all_audits,
                as_of=day,
                count_now_ranks=int(ad.get("count_now_ranks", 5)),
                suppress_min_checks=int(ad.get("suppress_min_checks", 3)),
                suppress_window_days=int(ad.get("suppress_window_days", 14)),
                high_value_rupees=float(ad.get("high_value_rupees", 2000)),
            )
            st.info(f"Adaptive (advisory): **{ans['label']}** — {ans['reason']}")
    except Exception as exc:
        import logging

        logging.getLogger(__name__).debug("adaptive advisory skipped: %s", exc)
    # Phase C — post-check sales signal for the latest audit on this store×SKU.
    sku_audits = (
        all_audits[
            (all_audits["store_id"].astype(str) == str(store)) & (all_audits["sku_id"].astype(str) == str(a["sku_id"]))
        ]
        if len(all_audits)
        else all_audits
    )
    if len(sku_audits):
        latest_a = sku_audits.sort_values("id").iloc[-1]
        one = pd.DataFrame([latest_a.to_dict()])
        post = load_post_check_metrics(one, window_days=POST_CHECK_DAYS)
        recur_keys = recurrence_set(all_audits, alerts, as_of=day)
        enriched = enrich_audit_outcomes(one, post, recurred_keys=recur_keys)
        ev = enriched.iloc[0]
        on_end = ev.get("on_hand_end")
        on_txt = f"{float(on_end):.0f}" if pd.notna(on_end) else "—"
        st.markdown(
            f'<div class="pg-brief" style="grid-template-columns:1fr;margin-top:10px">'
            f'<div class="cell"><span>Verify outcome ({POST_CHECK_DAYS}d after audit · soft)</span>'
            f'<div style="margin:4px 0">{verify_label_chip_html(str(ev.get("label", "")))}</div>'
            f"<b>{html.escape(str(ev.get('evidence', '')))}</b></div>"
            f'<div class="cell"><span>Post-check system stock</span><b>{on_txt}</b></div>'
            f'<div class="cell"><span>Why this is only a signal</span>'
            f"<b>{html.escape(str(ev.get('hypothesis_note', '')))}</b></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
    else:
        st.caption(
            f"Verify outcome appears after an inspection is saved — uses the next {POST_CHECK_DAYS} panel days "
            "(observed sales vs expected). It never claims the check fixed the issue."
        )
    st.markdown(
        f'<div class="pg-brief" style="grid-template-columns:1fr;margin-top:10px">'
        f'<div class="cell"><span>Suggested check</span><b>{html.escape(brief["what_to_verify"])}</b></div>'
        f'<div class="cell"><span>Suspected cause</span><b>{html.escape(cause_label(a))} (unconfirmed)</b></div>'
        f"</div>",
        unsafe_allow_html=True,
    )
    section("Where to look", "shelf · backroom · promo · damaged")
    with st.expander("Why flagged", expanded=False):
        st.markdown(reasons_html(a["reasons"]), unsafe_allow_html=True)
with right, st.container(key="card_form"):
    section("Inspection result", "outcome = what you found · action = what you did")
    try:
        from src.egi import egi_enabled, investigate_alert

        if egi_enabled(get_config()):
            _eg = investigate_alert(a, day=day, cfg=get_config())
            _pri = ((_eg.get("next_checks") or {}).get("primary") or {}).get("label")
            if _pri:
                st.caption(f"EGI discriminating check (advisory): {_pri} — does not change ranking.")
    except Exception:
        pass
    # Default action suggestion from clarity helper — manager can change it.
    suggested = next_action(a)
    default_action_idx = 0
    for i, act in enumerate(ACTIONS):
        if "backroom" in suggested.lower() and "shelf / backroom" in act.lower():
            default_action_idx = i
            break
        if "supply" in suggested.lower() and "Escalated" in act:
            default_action_idx = i
            break
    st.caption(f"Suggested next step: {suggested}")
    with st.form("inspection", clear_on_submit=True, border=False):
        outcome = st.radio(
            "Outcome — what did you find?",
            OUTCOMES,
            index=None,
            horizontal=False,
        )
        action_taken = st.selectbox("Action taken — what did you do?", ACTIONS, index=default_action_idx)
        follow_up = st.checkbox("Follow-up needed (recheck later / escalate still open)", value=False)
        st.markdown(
            '<div class="pg-sec" style="margin-top:4px"><span class="t">Counts</span>'
            '<span class="c">optional · used for confirmed gap ₹ only</span></div>',
            unsafe_allow_html=True,
        )
        cc1, cc2 = st.columns(2)
        units_found = cc1.number_input("Sellable units on shelf", min_value=0, step=1, value=None)
        corrected = cc2.number_input(
            "Corrected stock count",
            min_value=0,
            step=1,
            value=None,
            help="Optional physical count of all units in the store",
        )
        cfg_form = get_config()
        vru_on = vru_enabled(cfg_form)
        cause_code = None
        backroom_checked = False
        if vru_on:
            st.markdown(
                '<div class="pg-sec" style="margin-top:4px"><span class="t">VRU clearance</span>'
                '<span class="c">required for adjustment / replenishment unlock</span></div>',
                unsafe_allow_html=True,
            )
            cause_code = st.selectbox(
                "Cause code",
                options=[""] + list(CAUSE_CODES),
                index=0,
                format_func=lambda c: "(select cause)" if c == "" else c.replace("_", " ").title(),
                help="Verified Replenishment Unlock — certificate will not issue without a cause.",
            )
            backroom_checked = st.checkbox("Backroom checked", value=False)
        notes = st.text_area("Notes", max_chars=1000, height=72, placeholder="Optional context for the log")
        submitted = st.form_submit_button(
            "Save inspection",
            type="primary",
            width="stretch",
            disabled=not allow_write,
        )
    # WP2.1 — surface pending dual-count for this SKU
    ops_cfg = get_config().get("ops") or {}
    dual_threshold = float(ops_cfg.get("dual_count_gap_rupees", 5000))
    dual_store = get_dual_count_store()
    pending_gate = dual_store.pending_for(day.strftime("%Y-%m-%d"), store, a["sku_id"])
    if pending_gate:
        st.warning(
            f"High-value dual-count pending (gap ₹{float(pending_gate['gap_rupees']):,.0f} ≥ "
            f"₹{dual_threshold:,.0f}). First count by "
            f"**{pending_gate.get('first_user_name') or pending_gate.get('first_user_id')}**. "
            "A *different* signed-in user must save a second count, or LP/Admin can approve."
        )

    if submitted:
        if not allow_write:
            st.error("Your role cannot record inspections.")
        elif outcome is None:
            st.error("Choose an outcome.")
        else:
            who = user.get("display_name") or user.get("email") or "user"
            uf = None if units_found is None else int(units_found)
            co = None if corrected is None else int(corrected)
            gap = confirmed_gap_rupees(a.get("on_hand"), a.get("unit_price"), uf, co)
            rid = store_db.record(
                alert_date=day.strftime("%Y-%m-%d"),
                store_id=store,
                sku_id=a["sku_id"],
                outcome=outcome,
                alert_rank=int(a["rank"]),
                risk_score=float(a["risk_score"]),
                detector=str(a["detector"]),
                model_version=str(a.get("model_version", "")),
                units_found=uf,
                corrected_on_hand=co,
                inspector=who,
                notes=notes,
                is_synthetic=bool(meta.get("synthetic")),
                action_taken=action_taken,
                follow_up_needed=bool(follow_up),
                inspector_user_id=user.get("id"),
            )
            msg_bits = [f"Saved inspection #{rid}"]
            try:
                cases = get_case_store()
                cases.sync_from_alerts(today, day=day, store_ids=[str(store)])
                crow = cases.get(day.strftime("%Y-%m-%d"), store, a["sku_id"])
                case_id = int(crow["id"]) if crow else None

                # WP2.1 — second counter completes an open gate
                dual_just_cleared = False
                if pending_gate and allow_write:
                    try:
                        dual_store.record_second_count(
                            int(pending_gate["id"]),
                            second_audit_id=rid,
                            second_user_id=user["id"],
                            second_user_name=who,
                            note="Second physical count",
                        )
                        dual_just_cleared = True
                        if case_id:
                            cases.transition(
                                case_id,
                                STATUS_FOLLOW_UP if follow_up else STATUS_COUNTED,
                                actor_user_id=user["id"],
                                actor_role=user["role"],
                                note=f"Dual-count cleared via inspection #{rid}",
                                mark_first_check=True,
                            )
                        msg_bits.append("dual-count cleared")
                    except DualCountSelfApprovalError as exc:
                        st.error(str(exc))
                        st.stop()

                need_dual = (
                    requires_dual_count(gap, threshold=dual_threshold)
                    and outcome in CONFIRMED
                    and not dual_just_cleared
                )
                if need_dual and dual_store.may_open_gate(
                    day.strftime("%Y-%m-%d"),
                    store,
                    a["sku_id"],
                ):
                    dual_store.open_gate(
                        case_id=case_id,
                        alert_date=day.strftime("%Y-%m-%d"),
                        store_id=str(store),
                        sku_id=str(a["sku_id"]),
                        first_audit_id=rid,
                        first_user_id=user["id"],
                        first_user_name=who,
                        gap_rupees=float(gap),
                        threshold_rupees=dual_threshold,
                        note="Auto-opened — high gap ₹",
                    )
                    if case_id:
                        cases.transition(
                            case_id,
                            STATUS_AWAITING_DUAL_COUNT,
                            actor_user_id=user["id"],
                            actor_role=user["role"],
                            note=f"Inspection #{rid} · awaiting dual-count (gap ₹{gap:,.0f})",
                            mark_first_check=True,
                        )
                    msg_bits.append(f"awaiting dual-count (gap ₹{gap:,.0f})")
                elif case_id and not dual_just_cleared and not need_dual:
                    to_st = STATUS_FOLLOW_UP if follow_up else STATUS_COUNTED
                    cases.transition(
                        case_id,
                        to_st,
                        actor_user_id=user["id"],
                        actor_role=user["role"],
                        note=f"Inspection #{rid}",
                        mark_first_check=True,
                    )

                # WP2.2 + VRU — adjustment only after dual clear; certificate when VRU on
                has_count = uf is not None or co is not None
                dual_ok = dual_store.is_cleared(day.strftime("%Y-%m-%d"), store, a["sku_id"])
                if should_propose_adjustment(outcome=outcome, has_count=has_count) and dual_ok:
                    proposed = float(co if co is not None else uf)
                    cert_id = None
                    if vru_enabled(get_config()):
                        elig = evaluate_clearance_eligibility(
                            outcome=outcome,
                            units_found=uf,
                            corrected_on_hand=co,
                            gap_rupees=gap,
                            dual_cleared=True,
                            cause_code=(cause_code or None) or None,
                            backroom_checked=bool(backroom_checked),
                            cfg=get_config(),
                        )
                        if not elig["ok"]:
                            msg_bits.append(
                                "VRU blocked adjustment (" + ", ".join(elig["missing"]) + ")"
                            )
                        else:
                            gate_row = dual_store.latest_for(
                                day.strftime("%Y-%m-%d"), store, a["sku_id"]
                            )
                            dual_gate_id = int(gate_row["id"]) if gate_row else None
                            cert = get_vru_store().issue(
                                audit_id=rid,
                                dual_gate_id=dual_gate_id,
                                alert_date=day.strftime("%Y-%m-%d"),
                                store_id=str(store),
                                sku_id=str(a["sku_id"]),
                                system_on_hand=float(a["on_hand"]) if pd.notna(a.get("on_hand")) else None,
                                units_found=uf,
                                corrected_on_hand=co,
                                gap_rupees=float(gap) if gap is not None else None,
                                cause_code=str(cause_code),
                                backroom_checked=bool(backroom_checked),
                                outcome=outcome,
                                inspector_user_id=user["id"],
                                inspector_name=who,
                                cfg=get_config(),
                            )
                            cert_id = cert["certificate_id"]
                            msg_bits.append(f"VRU certificate {cert_id}")
                            pid = get_adjustment_store().create(
                                case_id=case_id,
                                audit_id=rid,
                                alert_date=day.strftime("%Y-%m-%d"),
                                store_id=str(store),
                                sku_id=str(a["sku_id"]),
                                system_on_hand=float(a["on_hand"]) if pd.notna(a.get("on_hand")) else None,
                                proposed_on_hand=proposed,
                                reason=f"{outcome} · inspection #{rid} · {cert_id}",
                                requested_by_user_id=user["id"],
                                requested_by_name=who,
                                certificate_id=cert_id,
                            )
                            get_vru_store().attach_proposal(cert_id, pid)
                            msg_bits.append(f"adjustment proposal #{pid} pending")
                    else:
                        pid = get_adjustment_store().create(
                            case_id=case_id,
                            audit_id=rid,
                            alert_date=day.strftime("%Y-%m-%d"),
                            store_id=str(store),
                            sku_id=str(a["sku_id"]),
                            system_on_hand=float(a["on_hand"]) if pd.notna(a.get("on_hand")) else None,
                            proposed_on_hand=proposed,
                            reason=f"{outcome} · inspection #{rid}",
                            requested_by_user_id=user["id"],
                            requested_by_name=who,
                        )
                        msg_bits.append(f"adjustment proposal #{pid} pending")

                # WP2.3 — recurrence escalation (no auto-notify)
                esc_min = int(ops_cfg.get("escalation_min_confirmed", 2))
                esc_win = int(ops_cfg.get("escalation_window_days", 14))
                hit, n_conf = should_escalate(
                    store_db.all(),
                    store_id=store,
                    sku_id=a["sku_id"],
                    as_of=day,
                    min_confirmed=esc_min,
                    window_days=esc_win,
                )
                if hit:
                    eid = get_escalation_store().open_if_needed(
                        case_id=case_id,
                        store_id=str(store),
                        sku_id=str(a["sku_id"]),
                        n_confirmed=n_conf,
                        window_days=esc_win,
                    )
                    if case_id and eid:
                        cases.transition(
                            case_id,
                            STATUS_ESCALATED,
                            actor_user_id=user["id"],
                            actor_role=user["role"],
                            note=f"Recurrence escalation #{eid} ({n_conf} confirmed / {esc_win}d)",
                        )
                        msg_bits.append(f"escalated (recurrence ×{n_conf})")
            except Exception as exc:
                st.warning(f"Inspection saved, but ops workflow note: {exc}")
            if follow_up:
                msg_bits.append("follow-up flagged")
            st.success(" · ".join(msg_bits) + ".")
            st.rerun()

st.write("")
summary = store_db.summary()
s = st.columns(4)
kpi(s[0], "Inspections recorded", f"{summary['audits']}")
kpi(s[1], "Inspected", f"{summary['inspected']}", "excludes 'could not inspect'")
kpi(s[2], "Confirmed phantoms", f"{summary['confirmed']}", "empty shelf or only damaged stock")
kpi(s[3], "Follow-up open", f"{summary.get('follow_up_needed', 0)}", "latest audits marked for recheck")
gaps = []
used_corrected = False
latest = store_db.latest_per_alert()
if len(latest) and "unit_price" in today.columns:
    counted = latest[latest["alert_date"] == day.strftime("%Y-%m-%d")]
    counted = counted.merge(
        today[["store_id", "sku_id", "on_hand", "unit_price"]], on=["store_id", "sku_id"], how="inner"
    )
    for row in counted.itertuples(index=False):
        gap = confirmed_gap_rupees(row.on_hand, row.unit_price, row.units_found, row.corrected_on_hand)
        if gap is None:
            continue
        gaps.append(gap)
        used_corrected = used_corrected or pd.notna(row.corrected_on_hand)
cur = get_config()["revenue"]["currency"]
if gaps:
    st.caption(f"Confirmed gap today: {money(sum(gaps), cur)} · {len(gaps)} items · not in annual savings.")
else:
    st.caption("No shelf count saved today — no confirmed gap ₹.")

# --- Phase 2 governance panels (dual-count / adjustments / escalations / VRU) ---
_scope = get_authorized_store_ids(user)
_store_filter = None if _scope is None else list(_scope)
pending_duals = dual_store.list_pending(store_ids=_store_filter)
pending_adjs = get_adjustment_store().list_pending(store_ids=_store_filter)
open_escs = get_escalation_store().list_open(store_ids=_store_filter)
vru_certs: list = []
if vru_enabled(get_config()):
    vru_certs = get_vru_store().list_recent(store_ids=_store_filter, limit=40)

if pending_duals or pending_adjs or open_escs or vru_certs:
    st.write("")
    with st.container(key="card_phase2"):
        section(
            "Phase 2 controls",
            "dual-count · adjustment proposals · VRU certificates · recurrence escalations",
        )
        if pending_duals:
            st.markdown("**Dual-count gates (pending)**")
            for g in pending_duals[:12]:
                c1, c2 = st.columns([3.2, 1.2])
                c1.caption(
                    f"#{g['id']} · {g['store_id']} · {g['sku_id']} · gap ₹{float(g['gap_rupees']):,.0f} · "
                    f"first by {g.get('first_user_name') or g.get('first_user_id')}"
                )
                if has_permission(user.get("role", ""), PERM_APPROVE_DUAL_COUNT):
                    if c2.button("Approve override", key=f"dual_apr_{g['id']}"):
                        try:
                            dual_store.approve(
                                int(g["id"]),
                                approver_user_id=user["id"],
                                approver_role=user["role"],
                                note="LP/Admin override",
                            )
                            crow = get_case_store().get(g["alert_date"], g["store_id"], g["sku_id"])
                            if crow:
                                get_case_store().transition(
                                    int(crow["id"]),
                                    STATUS_COUNTED,
                                    actor_user_id=user["id"],
                                    actor_role=user["role"],
                                    note=f"Dual-count gate #{g['id']} approved",
                                )
                            st.success(f"Gate #{g['id']} approved.")
                            st.rerun()
                        except DualCountSelfApprovalError as exc:
                            st.error(str(exc))
                        except Exception as exc:
                            st.error(str(exc))
        if pending_adjs:
            st.markdown("**Adjustment proposals (pending)**")
            for p in pending_adjs[:12]:
                c1, c2, c3 = st.columns([2.8, 1, 1])
                c1.caption(
                    f"#{p['id']} · {p['store_id']} · {p['sku_id']} · "
                    f"system {p.get('system_on_hand')} → proposed {p['proposed_on_hand']}"
                )
                can_adj = has_permission(user.get("role", ""), PERM_APPROVE_ADJUSTMENT)
                if can_adj and c2.button("Approve", key=f"adj_ok_{p['id']}"):
                    try:
                        out = get_adjustment_store().decide(
                            int(p["id"]),
                            approve=True,
                            actor_user_id=user["id"],
                            actor_role=user["role"],
                            note="Approved for ERP stub",
                        )
                        unlock = out.get("unlock_stub") or {}
                        extra = ""
                        if unlock and not unlock.get("error"):
                            extra = f" · unlock {unlock.get('certificate_id', '')}"
                        elif unlock and unlock.get("error"):
                            extra = f" · unlock note: {unlock['error']}"
                        st.success(
                            f"Proposal #{p['id']} approved (ERP stub logged — no live mutate){extra}."
                        )
                        st.rerun()
                    except AdjustmentSelfApprovalError as exc:
                        st.error(str(exc))
                    except Exception as exc:
                        st.error(str(exc))
                if can_adj and c3.button("Reject", key=f"adj_no_{p['id']}"):
                    get_adjustment_store().decide(
                        int(p["id"]),
                        approve=False,
                        actor_user_id=user["id"],
                        actor_role=user["role"],
                        note="Rejected",
                    )
                    st.rerun()
        if vru_certs:
            st.markdown("**VRU clearance certificates**")
            for c in vru_certs[:12]:
                c1, c2 = st.columns([3.4, 1])
                c1.caption(
                    f"{c['certificate_id']} · {c['store_id']} · {c['sku_id']} · "
                    f"{c['status']} · cause {c.get('cause_code')} · until {str(c.get('valid_until') or '')[:16]}"
                )
                can_revoke = (
                    user.get("role") == ADMIN
                    and bool(vru_cfg(get_config()).get("allow_admin_override", True))
                    and c.get("status") == "issued"
                )
                if can_revoke and c2.button("Revoke", key=f"vru_rev_{c['id']}"):
                    try:
                        get_vru_store().revoke(
                            str(c["certificate_id"]),
                            note=f"Revoked by {user.get('display_name') or user['id']}",
                        )
                        st.success(f"Revoked {c['certificate_id']}.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
        if open_escs:
            st.markdown("**Recurrence escalations (open)**")
            for e in open_escs[:12]:
                c1, c2 = st.columns([3.2, 1.2])
                c1.caption(f"#{e['id']} · {e['store_id']} · {e['sku_id']} · {e.get('template', '')[:120]}")
                if has_permission(user.get("role", ""), PERM_ACK_ESCALATION):
                    if c2.button("Acknowledge", key=f"esc_ack_{e['id']}"):
                        get_escalation_store().acknowledge(
                            int(e["id"]),
                            actor_user_id=user["id"],
                            actor_role=user["role"],
                            note="Acknowledged — no auto-notify",
                        )
                        st.success(f"Escalation #{e['id']} acknowledged.")
                        st.rerun()

log = store_db.all()
if len(log) and "store_id" in log.columns:
    log = filter_stores_frame(log, user)
if len(log):
    st.write("")
    with st.container(key="card_log"):
        section("Inspection log", "alert key · status · done by · outcome · action · follow-up")
        log = log.drop(columns=["is_synthetic"], errors="ignore")
        if "store_id" in log.columns:
            log.insert(log.columns.get_loc("store_id") + 1, "store", log["store_id"].map(names))
        if {"alert_date", "store_id", "sku_id"}.issubset(log.columns):
            log.insert(
                0, "alert_key", [alert_key(r.alert_date, r.store_id, r.sku_id) for r in log.itertuples(index=False)]
            )
        log["status"] = [
            derive_alert_status(r.outcome, getattr(r, "follow_up_needed", 0), getattr(r, "action_taken", None))
            for r in log.itertuples(index=False)
        ]
        if "inspector" in log.columns:
            log = log.rename(columns={"inspector": "done_by"})
        show_cols = [
            c
            for c in (
                "id",
                "alert_key",
                "created_at",
                "alert_date",
                "store",
                "sku_id",
                "status",
                "outcome",
                "action_taken",
                "follow_up_needed",
                "units_found",
                "corrected_on_hand",
                "done_by",
                "notes",
            )
            if c in log.columns
        ]
        st.dataframe(log[show_cols] if show_cols else log, hide_index=True, width="stretch", height=240)
        from components.access import can_export_audits

        if can_export_audits(user):
            if st.button("Export audit labels for a reviewed retraining run", icon=":material/upload_file:"):
                path = store_db.export_training_labels(get_paths().outputs / "audit_labels_for_review.csv")
                st.success(
                    f"Written to {path}. Models are never retrained automatically; review this file and set "
                    f"dataset.labels.training_labels_path to use it in a controlled run."
                )

close_the_loop(
    ("record", "action", "verify"),
    compact=True,
    note=f"Verify = {POST_CHECK_DAYS}d post-check sales + recurrence (soft signal).",
)
footnote(
    meta,
    "Audits never auto-retrain. Confirmed gap ₹ ≠ Savings planning estimate. "
    "Count gaps stay on this page and Priority Queue (not automatic theft ID).",
)
