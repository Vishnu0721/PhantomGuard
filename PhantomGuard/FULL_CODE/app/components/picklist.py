"""Printable shelf-check list (standalone HTML, one page per store)."""

from __future__ import annotations

import html

import pandas as pd

WHERE_TO_LOOK = {
    "receiving_error": "Backroom / receiving area first - the delivery may never have reached the shelf",
    "theft_or_damage": "Shelf and nearby displays; look for empty or damaged packs",
    "chain_wide": "Confirm the shelf; supply may be short across the chain",
    "slow_mover_noise": "Quick shelf look - slow seller, gaps are common",
    "store_disruption": "Check whether this section was closed or disrupted",
    "unclear": "Shelf, backroom and promotion displays",
}

CSS = """
@page { size: A4 landscape; margin: 12mm; }
* { box-sizing: border-box; }
body { font-family: Inter, Segoe UI, Arial, sans-serif; color: #0F172A; margin: 0; }
.page { page-break-after: always; padding: 4px 0; }
.page:last-child { page-break-after: auto; }
.head { display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 2px solid #2563EB;
        padding-bottom: 6px; margin-bottom: 8px; }
.brand { color: #2563EB; font-size: 11px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; }
h1 { font-size: 20px; margin: 2px 0 0 0; }
.meta { font-size: 12px; color: #475569; text-align: right; line-height: 1.6; }
.syn { display: inline-block; background: #FEF9C3; color: #A16207; border: 1px solid #FDE68A; border-radius: 999px;
       padding: 1px 8px; font-size: 10px; font-weight: 700; }
table { width: 100%; border-collapse: collapse; font-size: 11px; }
th { text-align: left; background: #F1F5F9; color: #475569; font-weight: 700; padding: 5px 6px;
     border-bottom: 1px solid #CBD5E1; }
td { padding: 6px; border-bottom: 1px solid #E2E8F0; vertical-align: top; }
td.n { text-align: right; white-space: nowrap; }
.box { display: inline-block; width: 11px; height: 11px; border: 1.5px solid #475569; border-radius: 2px;
       margin-right: 3px; vertical-align: -2px; }
.res { white-space: nowrap; font-size: 10px; color: #475569; line-height: 1.8; }
.risk { font-weight: 700; }
.small { color: #64748B; font-size: 10px; }
.foot { margin-top: 8px; font-size: 10px; color: #64748B; display: flex; justify-content: space-between; }
@media screen { body { background: #F8FAFC; } .page { background: #fff; max-width: 1100px; margin: 16px auto;
                padding: 18px 22px; border: 1px solid #E2E8F0; border-radius: 12px; } }
"""


def _e(x) -> str:
    return html.escape("" if x is None or (isinstance(x, float) and pd.isna(x)) else str(x))


def _ni(x, default: str = "—") -> str:
    try:
        if x is None or (isinstance(x, float) and pd.isna(x)) or pd.isna(x):
            return default
        return str(int(float(x)))
    except (TypeError, ValueError):
        return default


def picklist_html(
    q: pd.DataFrame,
    day: pd.Timestamp,
    names: dict[str, str],
    barcodes: dict[str, str] | None = None,
    synthetic: bool = False,
) -> str:
    """q: alert rows (store_id, rank, product_name, pack_size, sku_id, category, on_hand, zero_streak,
    risk_score, possible_cause_code)."""
    barcodes = barcodes or {}
    pages = []
    for sid, g in q.sort_values(["store_id", "rank"]).groupby("store_id", sort=False):
        rows = []
        for r in g.itertuples(index=False):
            d = r._asdict()
            rows.append(
                f"<tr><td><span class='box'></span></td><td class='n'>{int(d['rank'])}</td>"
                f"<td><b>{_e(d['product_name'])}</b><br><span class='small'>{_e(d['sku_id'])} · "
                f"{_e(barcodes.get(str(d['sku_id']), ''))} · {_e(d.get('category'))}</span></td>"
                f"<td class='n'>{_ni(d.get('on_hand'))}</td><td class='n'>{_ni(d.get('zero_streak'), '0')}</td>"
                f"<td class='n risk'>{d['risk_score']:.0f}</td>"
                f"<td>{_e(WHERE_TO_LOOK.get(str(d.get('possible_cause_code')), WHERE_TO_LOOK['unclear']))}</td>"
                f"<td class='res'><span class='box'></span>On shelf <span class='box'></span>Empty<br>"
                f"<span class='box'></span>Backroom <span class='box'></span>Damaged<br>Count: ______</td></tr>"
            )
        syn = "<span class='syn'>SYNTHETIC DATA</span><br>" if synthetic else ""
        pages.append(
            f"<div class='page'><div class='head'><div><div class='brand'>PhantomGuard · shelf-check list</div>"
            f"<h1>{_e(names.get(str(sid), sid))} <span class='small'>({_e(sid)})</span></h1></div>"
            f"<div class='meta'>{syn}{day:%A, %d %B %Y} · {len(g)} checks<br>"
            f"Inspector: ____________________ &nbsp; Time: ________</div></div>"
            f"<table><thead><tr><th></th><th>#</th><th>Product</th><th>System stock</th><th>Days no sale</th>"
            f"<th>Rank score</th><th>Where to look</th><th>Result</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
            f"<div class='foot'><span>Record each result in PhantomGuard → Physical Inspection. Rank score is a "
            f"0-100 ordering, not a probability; system stock does not prove the item is on the shelf.</span>"
            f"<span>Page {len(pages) + 1}</span></div></div>"
        )
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>PhantomGuard pick list {day:%Y-%m-%d}</title>"
        f"<style>{CSS}</style></head><body>{''.join(pages)}</body></html>"
    )
