# Shipped model artifacts

Binaries are **not** stored in git (no `.pkl`, no large LightGBM weight files).

## Formats

| File | Format |
|---|---|
| `demand_state.json` | JSON (factors, dispersion, choice) |
| `demand_lgbm.txt` | LightGBM text model |
| `pre70/PhantomGuard_Model.txt` | LightGBM text booster |
| `pre70/PhantomGuard_Feature_Schema.json` | Feature schema |
| `ship_meta.json` | Provenance metadata |

## Restore after clone

```powershell
cd FULL_CODE
# From a machine that already trained / has runs/official/models:
py -3.11 scripts/fetch_shipped_models.py --from-dir runs/official/models

# Or after train:
py -3.11 scripts/run_pipeline.py --config configs/real.yaml
py -3.11 scripts/ship_models.py --config configs/real.yaml
```

Optional URL:

```powershell
py -3.11 scripts/fetch_shipped_models.py --url https://example.com/phantomguard_models.zip
```
