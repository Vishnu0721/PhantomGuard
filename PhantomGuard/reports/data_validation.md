# Data validation report

> **SYNTHETIC DATASET** - generated locally for development. Not official challenge data.

- Overall status: **ok**
- Date range: 2025-01-01 to 2026-06-30 (546 days)
- Stores: 5, SKUs: 100, SKU-store series: 500
- Sales rows: 272,423, inventory rows: 273,000, full grid: 273,000
- Inventory timing assumption: `end_of_day`

| Check | Severity | Count | Handling |
|---|---|---:|---|
| sales: required columns | ok | 0 | missing: [] |
| sales: unparseable dates | ok | 0 | rows with invalid date |
| sales: duplicate keys | warning | 273 | resolved with duplicate_policy='first' |
| inventory: required columns | ok | 0 | missing: [] |
| inventory: unparseable dates | ok | 0 | rows with invalid date |
| inventory: duplicate keys | ok | 0 | resolved with duplicate_policy='first' |
| sales: non-numeric or null units | ok | 0 | treated as missing (not zero) |
| sales: negative units (returns?) | ok | 0 | treated as missing for demand estimation |
| inventory: non-numeric or null on_hand | ok | 0 | row not eligible for recommendation |
| inventory: negative on_hand | warning | 49 | invalid record; row not eligible for recommendation |
| sales rows missing vs full daily grid | warning | 850 | missing sales stay NaN (sales_observed=False); never converted to zero |
| inventory rows missing vs full daily grid | ok | 0 | missing inventory stays NaN; row not eligible |
| sales rows without inventory record | ok | 0 | kept; not eligible |
| stores: ids in inventory missing from master | ok | 0 | examples: [] |
| stores: duplicate ids in master | ok | 0 |  |
| products: ids in inventory missing from master | ok | 0 | examples: [] |
| products: duplicate ids in master | ok | 0 |  |
| promotions: end before start | ok | 0 | rows ignored |
| promotions: unknown SKU | ok | 0 | rows ignored |
