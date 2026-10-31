"""Data validation report. Problems are counted and documented, never silently repaired."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .data_loader import REQUIRED
from .utils import write_json

KEY = ["date", "store_id", "sku_id"]


def _check(name, severity, count, detail):
    return {"check": name, "severity": severity if count else "ok", "count": int(count), "detail": detail}


def validate(tables: dict, cfg: dict) -> dict:
    sales, inv = tables["sales"], tables["inventory"]
    checks = []
    summary = {}

    for key, df in (("sales", sales), ("inventory", inv)):
        miss_cols = [c for c in REQUIRED[key] if c not in df.columns]
        checks.append(_check(f"{key}: required columns", "error", len(miss_cols), f"missing: {miss_cols}"))
        checks.append(_check(f"{key}: unparseable dates", "error", df["date"].isna().sum(), "rows with invalid date"))
        dups = df.duplicated(KEY, keep="first").sum()
        checks.append(
            _check(
                f"{key}: duplicate keys",
                "warning",
                dups,
                f"resolved with duplicate_policy='{cfg['dataset'].get('duplicate_policy', 'first')}'",
            )
        )
        summary[f"{key}_rows"] = len(df)

    sales_num = pd.to_numeric(sales["units_sold"], errors="coerce")
    inv_num = pd.to_numeric(inv["on_hand"], errors="coerce")
    checks.append(
        _check("sales: non-numeric or null units", "warning", sales_num.isna().sum(), "treated as missing (not zero)")
    )
    checks.append(
        _check(
            "sales: negative units (returns?)",
            "warning",
            (sales_num < 0).sum(),
            "treated as missing for demand estimation",
        )
    )
    checks.append(
        _check(
            "inventory: non-numeric or null on_hand",
            "warning",
            inv_num.isna().sum(),
            "row not eligible for recommendation",
        )
    )
    checks.append(
        _check(
            "inventory: negative on_hand",
            "warning",
            (inv_num < 0).sum(),
            "invalid record; row not eligible for recommendation",
        )
    )

    d0 = min(sales["date"].min(), inv["date"].min())
    d1 = max(sales["date"].max(), inv["date"].max())
    n_series = inv[["store_id", "sku_id"]].drop_duplicates().shape[0]
    n_days = (d1 - d0).days + 1
    grid = n_series * n_days
    s_keys = sales.drop_duplicates(KEY)[KEY]
    i_keys = inv.drop_duplicates(KEY)[KEY]
    checks.append(
        _check(
            "sales rows missing vs full daily grid",
            "warning",
            grid - len(s_keys),
            "missing sales stay NaN (sales_observed=False); never converted to zero",
        )
    )
    checks.append(
        _check(
            "inventory rows missing vs full daily grid",
            "warning",
            grid - len(i_keys),
            "missing inventory stays NaN; row not eligible",
        )
    )
    only_sales = s_keys.merge(i_keys, on=KEY, how="left", indicator=True)["_merge"].eq("left_only").sum()
    checks.append(_check("sales rows without inventory record", "info", only_sales, "kept; not eligible"))

    for key, ids in (("stores", "store_id"), ("products", "sku_id")):
        ref = tables.get(key)
        if ref is None:
            checks.append(
                {
                    "check": f"{key} master file",
                    "severity": "info",
                    "count": 0,
                    "detail": "not supplied; related features fall back to defaults",
                }
            )
            continue
        unknown = set(inv[ids]) - set(ref[ids])
        checks.append(
            _check(
                f"{key}: ids in inventory missing from master",
                "warning",
                len(unknown),
                f"examples: {sorted(unknown)[:5]}",
            )
        )
        checks.append(_check(f"{key}: duplicate ids in master", "warning", ref[ids].duplicated().sum(), ""))

    promos = tables.get("promotions")
    if promos is not None:
        if {"start_date", "end_date"} <= set(promos.columns):
            bad = (promos["end_date"] < promos["start_date"]).sum()
            checks.append(_check("promotions: end before start", "warning", bad, "rows ignored"))
        unknown_sku = (~promos["sku_id"].isin(set(inv["sku_id"]))).sum()
        checks.append(_check("promotions: unknown SKU", "info", unknown_sku, "rows ignored"))

    summary.update(
        {
            "date_min": d0.strftime("%Y-%m-%d"),
            "date_max": d1.strftime("%Y-%m-%d"),
            "days": n_days,
            "stores": int(inv["store_id"].nunique()),
            "skus": int(inv["sku_id"].nunique()),
            "series": int(n_series),
            "full_grid_rows": int(grid),
            "inventory_timing": cfg["dataset"].get("inventory_timing", "end_of_day"),
            "synthetic": bool(cfg["dataset"].get("is_synthetic")),
        }
    )
    status = "error" if any(c["severity"] == "error" for c in checks) else "ok"
    return {"status": status, "summary": summary, "checks": checks}


def write_report(report: dict, reports_dir: Path) -> Path:
    write_json(report, reports_dir / "data_validation.json")
    s = report["summary"]
    lines = ["# Data validation report", ""]
    if s.get("synthetic"):
        lines += ["> **SYNTHETIC DATASET** - generated locally for development. Not official challenge data.", ""]
    lines += [
        f"- Overall status: **{report['status']}**",
        f"- Date range: {s['date_min']} to {s['date_max']} ({s['days']} days)",
        f"- Stores: {s['stores']}, SKUs: {s['skus']}, SKU-store series: {s['series']}",
        f"- Sales rows: {s['sales_rows']:,}, inventory rows: {s['inventory_rows']:,}, "
        f"full grid: {s['full_grid_rows']:,}",
        f"- Inventory timing assumption: `{s['inventory_timing']}`",
        "",
        "| Check | Severity | Count | Handling |",
        "|---|---|---:|---|",
    ]
    for c in report["checks"]:
        lines.append(f"| {c['check']} | {c['severity']} | {c['count']:,} | {c['detail']} |")
    path = reports_dir / "data_validation.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
