"""Manager-facing alert clarity helpers.

All outputs are derived from fields the pipeline already produces (reasons, caveats,
possible_cause_code, list_tier, rank/risk). Nothing here invents stock, labels, or savings.
"""
from __future__ import annotations

from typing import Any, Mapping

import pandas as pd

from .cause_analysis import CAUSE_LABELS

# Short next steps — aligned with picklist WHERE_TO_LOOK / cause hints.
NEXT_ACTION = {
    "receiving_error": "Check backroom / receiving first",
    "theft_or_damage": "Check shelf and nearby displays",
    "chain_wide": "Confirm shelf; escalate supply if empty",
    "slow_mover_noise": "Quick shelf look (slow seller)",
    "store_disruption": "Confirm store open / section not disrupted",
    "unclear": "Check shelf and backroom",
    "closure_pad": "Confirm store-wide silence before checking SKUs",
}

EVIDENCE = {
    "peers_selling": "Peers selling",
    "peers_quiet": "Peers also quiet",
    "store_quiet": "Store-wide quiet",
    "fill": "Fill slot",
    "closure_pad": "Closure pad",
    "local": "Local signal",
}


def _get(row: Mapping[str, Any] | pd.Series, key: str, default=None):
    if hasattr(row, "get"):
        return row.get(key, default)
    try:
        return row[key]
    except Exception:
        return default


def _reason_blob(row) -> str:
    return str(_get(row, "reasons") or "")


def _caveat_blob(row) -> str:
    return str(_get(row, "caveats") or "")


def _cause_code(row) -> str:
    code = _get(row, "possible_cause_code")
    if isinstance(code, str) and code in NEXT_ACTION:
        return code
    # Fall back from label text if code missing (older frames).
    lab = str(_get(row, "possible_cause_label") or "")
    for k, v in CAUSE_LABELS.items():
        if lab == v:
            return k
    return "unclear"


def _list_tier(row) -> str:
    return str(_get(row, "list_tier") or "preferred")


def short_reason(row) -> str:
    """One-line reason for the queue — prefer concrete days/stock so rows differ."""
    tier = _list_tier(row)
    if tier == "closure_pad" or "STORE_CLOSED_PAD" in _reason_blob(row):
        return "Store-wide silence (pad)"
    streak = _get(row, "zero_streak")
    on_hand = _get(row, "on_hand")

    def _as_int(v):
        if v is None:
            return None
        try:
            if pd.isna(v):
                return None
        except (TypeError, ValueError):
            pass
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    streak_i = _as_int(streak)
    stock_i = _as_int(on_hand)

    blob = _reason_blob(row)
    first = blob.split(" | ")[0].strip() if blob and blob != "nan" else ""
    code = ""
    if first:
        code, _, _ = first.partition(": ")
        code = code.strip()

    # Concrete first: most phantoms share ZERO_STREAK — differentiate by numbers.
    if code == "ZERO_STREAK" or (streak_i and streak_i > 0 and stock_i is not None and stock_i >= 1):
        days = f"{streak_i}d" if streak_i else "quiet"
        stock = f"stock {stock_i}" if stock_i is not None else "stock?"
        return f"{days} no sale · {stock}"
    titles = {
        "UNUSUAL_SILENCE": "Unusual vs demand",
        "PEERS_SELLING": "Peers still selling",
        "STOCK_FROZEN": "Stock not moving",
        "DELIVERY_THEN_SILENCE": "Quiet after delivery",
        "PROMO_NO_SALES": "Promo · no sales",
        "HOLIDAY_NO_SALES": "Holiday · no sales",
    }
    if code in titles:
        extra = f" · {streak_i}d" if streak_i else ""
        return titles[code] + extra
    if first:
        body = first.partition(": ")[2].strip() or first
        return (body[:56] + "…") if len(body) > 56 else body
    lab = _get(row, "possible_cause_label")
    if isinstance(lab, str) and lab:
        return lab
    return CAUSE_LABELS.get(_cause_code(row), "Check shelf")


def next_action(row) -> str:
    """What the manager should do next — hypothesis-based, not a confirmed diagnosis."""
    tier = _list_tier(row)
    if tier == "closure_pad" or "STORE_CLOSED_PAD" in _reason_blob(row):
        return NEXT_ACTION["closure_pad"]
    caveats = _caveat_blob(row)
    if "STORE_WIDE_ZEROS" in caveats or "PEERS_ALSO_LOW" in caveats:
        # Prefer disruption / supply actions when caveats already say so.
        if "STORE_WIDE_ZEROS" in caveats:
            return NEXT_ACTION["store_disruption"]
        return NEXT_ACTION["chain_wide"]
    return NEXT_ACTION.get(_cause_code(row), NEXT_ACTION["unclear"])


def evidence_label(row) -> str:
    """Tiny evidence chip for the queue (peers / store / fill / local)."""
    tier = _list_tier(row)
    if tier == "closure_pad":
        return EVIDENCE["closure_pad"]
    if tier == "fill":
        return EVIDENCE["fill"]
    reasons, caveats = _reason_blob(row), _caveat_blob(row)
    if "PEERS_SELLING" in reasons:
        return EVIDENCE["peers_selling"]
    if "PEERS_ALSO_LOW" in caveats:
        return EVIDENCE["peers_quiet"]
    if "STORE_WIDE_ZEROS" in caveats:
        return EVIDENCE["store_quiet"]
    return EVIDENCE["local"]


def manager_brief(row) -> dict[str, str]:
    """SKU Investigation strip: what happened / suspected cause / what to verify."""
    streak = _get(row, "zero_streak")
    on_hand = _get(row, "on_hand")
    try:
        streak_i = int(streak) if streak is not None and str(streak) != "nan" else None
    except (TypeError, ValueError):
        streak_i = None
    try:
        stock_s = f"{int(float(on_hand))}" if on_hand is not None and str(on_hand) != "nan" else "n/a"
    except (TypeError, ValueError):
        stock_s = "n/a"

    if _list_tier(row) == "closure_pad":
        what = "This store looks silent across many items today; this SKU was added only to fill the 20-check budget."
    elif streak_i and streak_i > 0:
        what = f"No recorded sales for {streak_i} day{'s' if streak_i != 1 else ''}, while the system shows {stock_s} units."
    else:
        what = "Flagged on today's shelf-check list from sales-vs-stock patterns."

    cause = CAUSE_LABELS.get(_cause_code(row), "Unclear - full check")
    verify = next_action(row)
    return {
        "what_happened": what,
        "suspected_cause": f"{cause} (unconfirmed hint)",
        "what_to_verify": verify,
        "short_reason": short_reason(row),
        "evidence": evidence_label(row),
    }


def overview_why_bullets(row, snap: Mapping[str, Any] | None = None) -> list[str]:
    """Plain-language 'why flagged' lines for Queue Overview (honest fields only).

    Does not invent sales spikes or multi-day physical counts. ``snap`` is optional output
    from ``shrink_review.latest_count_snapshot``.
    """
    bullets: list[str] = []
    snap = snap or {}
    streak = _get(row, "zero_streak")
    on_hand = _get(row, "on_hand")
    try:
        streak_i = int(float(streak)) if streak is not None and str(streak) != "nan" else 0
    except (TypeError, ValueError):
        streak_i = 0
    try:
        stock_i = int(float(on_hand)) if on_hand is not None and str(on_hand) != "nan" else None
    except (TypeError, ValueError):
        stock_i = None

    if streak_i > 0 and stock_i is not None:
        bullets.append(
            f"No recorded sales for {streak_i} day{'s' if streak_i != 1 else ''} while the system shows "
            f"{stock_i} units (system stock ≠ proof on shelf)."
        )
    elif streak_i > 0:
        bullets.append(f"No recorded sales for {streak_i} days.")

    exp = _get(row, "expected_units_in_streak")
    try:
        if exp is not None and str(exp) != "nan" and float(exp) >= 1:
            bullets.append(f"About {float(exp):,.0f} units would normally sell during this quiet stretch.")
    except (TypeError, ValueError):
        pass

    peer = _get(row, "peer_ratio_7")
    try:
        if peer is not None and str(peer) != "nan":
            p = float(peer)
            if p >= 0.7:
                bullets.append(
                    f"Peer stores sold this SKU at about {p:.0%} of expected this week "
                    f"(local shelf issue more likely)."
                )
            elif p < 0.4:
                bullets.append(
                    f"Peers are also quiet (~{p:.0%} of expected) — possible chain-wide supply "
                    f"or demand fade."
                )
    except (TypeError, ValueError):
        pass

    caveats = _caveat_blob(row)
    if "STORE_WIDE_ZEROS" in caveats:
        bullets.append("Many items in this store were quiet the same day — confirm the store/section is open.")
    if bool(_get(row, "receipt_before_streak")):
        bullets.append("A delivery was recorded shortly before sales stopped — check receiving / backroom.")

    cause = _get(row, "possible_cause_label") or _get(row, "cause")
    if isinstance(cause, str) and cause.strip():
        bullets.append(f"Suspected cause hint: {cause.strip()} (unconfirmed until a shelf check).")

    if snap.get("available") and snap.get("variance") is not None:
        v = snap["variance"]
        sys_v = snap.get("system_on_hand")
        phy = snap.get("physical_count")
        bullets.append(
            f"Last inspection count: system {sys_v:.0f}, physical {phy:.0f}, variance {v:+.0f} "
            f"(shortage gap if positive — not a theft verdict)."
        )
    else:
        bullets.append("Physical count: not recorded yet — use Record check to log shelf / corrected stock.")

    seen: set[str] = set()
    out: list[str] = []
    for b in bullets:
        if b not in seen:
            seen.add(b)
            out.append(b)
    return out[:6]


def today_management_action(today: pd.DataFrame, store_names: dict[str, str] | None = None) -> str:
    """One recommended action sentence for Executive Overview."""
    if today is None or len(today) == 0:
        return "No shelf-check items for this business date. Pick another date in the sidebar if needed."
    names = store_names or {}
    n = len(today)
    urgent = int((pd.to_numeric(today.get("risk_score"), errors="coerce").fillna(0) >= 70).sum())
    by_store = today.groupby("store_id").size().sort_values(ascending=False)
    top_sid = str(by_store.index[0])
    top_n = int(by_store.iloc[0])
    top_name = names.get(top_sid, top_sid).split(" · ")[0].split(",")[0]
    cause_col = "possible_cause_label" if "possible_cause_label" in today.columns else (
        "possible_cause_code" if "possible_cause_code" in today.columns else None
    )
    cause_bit = ""
    if cause_col:
        mode = today[cause_col].astype(str).mode()
        if len(mode):
            label = mode.iloc[0]
            if cause_col == "possible_cause_code":
                label = CAUSE_LABELS.get(label, label)
            cause_bit = f" Most common hint: {label}."
    return (
        f"Run today's shelf checks: {n} items"
        f"{f' ({urgent} with rank score 70+)' if urgent else ''}. "
        f"Start at {top_name} ({top_n} on the list).{cause_bit} "
        f"Rank score orders the queue — it is not a probability. ₹ figures are estimates on alerts, not confirmed hits."
    )
