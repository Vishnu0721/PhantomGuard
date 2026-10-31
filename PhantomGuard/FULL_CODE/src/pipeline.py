"""End-to-end pipeline: load -> validate -> panel -> demand + features -> injection + supervised
training -> scoring -> ranking + reasons + causes + revenue -> evaluation -> export."""

from __future__ import annotations

import gc
import pickle
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .anomaly_detection import available_detectors, is_pre70_model, resolve_hybrid_weight, score_all
from .cause_analysis import add_possible_cause, synthetic_cause_agreement
from .config import PROJECT_ROOT, Paths, label_path, load_config
from .data_loader import dataset_is_synthetic, load_all, load_training_labels
from .data_validation import validate, write_report
from .demand_forecasting import add_history, fit_demand
from .evaluation import (
    comparison_table,
    cross_store_ablation,
    daily_precision,
    evaluate_detectors,
    injected_truth,
    load_hidden_labels,
)
from .explain import add_reason_codes, model_drivers
from .feature_engineering import build_features
from .injection import inject_episodes
from .pre70_adapter import (
    apply_pre70_supervised_to_panel,
    load_booster,
    load_schema,
    load_training_frame,
    resolve_pack_paths,
    resolve_pre70_artifact_dirs,
    score_lookup_from_pack,
)
from .preprocessing import build_panel
from .ranking import chain_supply_table, day_to_day_overlap, ensure_k_per_store_day, rank_top_k
from .revenue_estimation import add_revenue_columns, summarize
from .train_model import train_supervised
from .utils import get_logger, read_json, write_json

log = get_logger()

SHIPPED_MODELS = PROJECT_ROOT / "models" / "shipped"

PANEL_COLS = [
    "date",
    "store_id",
    "store_name",
    "city",
    "state",
    "sku_id",
    "product_name",
    "brand",
    "category",
    "subcategory",
    "pack_size",
    "unit_price",
    "units_sold",
    "sales_observed",
    "on_hand",
    "inventory_valid",
    "inferred_receipt",
    "promo_flag",
    "discount_pct",
    "holiday_flag",
    "closure_flag",
    "zero_streak",
    "streak_start_date",
    "expected_units",
    "expected_units_in_streak",
    "base_rate",
    "velocity_band",
    "surprise",
    "peer_ratio_7",
    "store_zero_share",
    "trend_ratio",
    "stock_unchanged_days",
    "days_since_receipt",
    "eligible",
    "candidate",
    "split",
    "est_value_missed",
]


def choose_primary(cfg: dict, dev: dict, detectors: list[str]) -> str:
    want = cfg["ranking"].get("primary_detector", "auto")
    if want != "auto":
        if want not in detectors:
            raise ValueError(f"primary_detector '{want}' not available ({detectors})")
        return want
    pool = [d for d in ("hybrid", "supervised", "statistical") if d in dev]
    return max(pool, key=lambda d: dev[d]["precision_at_k_per_prediction_count"]) if pool else "statistical"


def export_predictions(alerts: pd.DataFrame, cfg: dict, path) -> None:
    ex = cfg["export"]["columns"]
    frame = alerts.copy()
    # Official evaluate.py requires a column named confidence in [0, 1].
    # This is a scaled rank score (risk/100), NOT a calibrated probability of phantom.
    if "confidence" in ex.values() and "confidence" not in frame.columns:
        if "risk_score" in frame.columns:
            frame["confidence"] = (pd.to_numeric(frame["risk_score"], errors="coerce") / 100.0).clip(0, 1)
        elif "score" in frame.columns:
            frame["confidence"] = pd.to_numeric(frame["score"], errors="coerce").clip(0, 1)
        else:
            frame["confidence"] = np.nan
    if "reasons" in ex.values() and "reasons" not in frame.columns:
        frame["reasons"] = ""
    missing = [c for c in ex.values() if c not in frame.columns]
    if missing:
        raise KeyError(f"export.columns references missing alert columns: {missing}")
    out = frame[list(ex.values())].copy()
    out.columns = list(ex.keys())
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)


def shipped_model_dir() -> Path:
    return SHIPPED_MODELS


def load_shipped_models() -> tuple[dict, object | None, dict]:
    """Load demand + supervised from FULL_CODE/models/shipped/ (safe JSON/txt; no pickle required)."""
    from .model_artifacts import load_demand_state, load_supervised_model

    meta_path = SHIPPED_MODELS / "ship_meta.json"
    try:
        demand_state = load_demand_state(SHIPPED_MODELS)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"{exc} — after training run "
            "`py -3.11 scripts/ship_models.py --config configs/real.yaml` "
            "or restore with `py -3.11 scripts/fetch_shipped_models.py --from-dir <dir>`."
        ) from exc
    model = load_supervised_model(SHIPPED_MODELS)
    ship_meta = read_json(meta_path) if meta_path.exists() else {}
    return demand_state, model, ship_meta


def ship_models_from_run(paths: Paths, meta: dict) -> Path:
    """Copy trained artifacts into the committed shipped/ folder for inference-only reruns.

    Hard refusals (never overwrite shipped artifacts from accidental test/synth trains):
      - config path looks like pytest / Temp / tiny.yaml
      - dataset.is_synthetic is true
    """
    cfg_hint = str(meta.get("config") or "")
    low = cfg_hint.replace("\\", "/").lower()
    refuse_tokens = ("pytest", "/temp/", "/tmp/", "tiny.yaml", "appdata/local/temp")
    if any(t in low for t in refuse_tokens):
        log.warning("Refusing ship_models_from_run — non-official config: %s", cfg_hint)
        return SHIPPED_MODELS
    # Extra safety: Paths output under tempfile often still ships to PROJECT_ROOT/models/shipped
    try:
        out_root = str(paths.root).replace("\\", "/").lower()
        if any(t in out_root for t in ("/temp/", "/tmp/", "pytest")):
            log.warning("Refusing ship_models_from_run — output_root looks temporary: %s", paths.root)
            return SHIPPED_MODELS
    except Exception as exc:
        log.warning("Could not inspect output_root for ship guard: %s", exc)

    from .model_artifacts import load_demand_state, save_demand_state, save_supervised_pre70

    SHIPPED_MODELS.mkdir(parents=True, exist_ok=True)
    # Prefer safe demand export from run models dir (pickle input ok locally; output is JSON+txt)
    demand_pkl = paths.models / "demand_state.pkl"
    demand_json = paths.models / "demand_state.json"
    if demand_json.exists() or (SHIPPED_MODELS / "demand_state.json").exists():
        # already safe somewhere — reload via helper if needed
        src_dir = paths.models if demand_json.exists() else SHIPPED_MODELS
        try:
            save_demand_state(load_demand_state(src_dir), SHIPPED_MODELS)
        except Exception as exc:
            log.warning("Could not refresh safe demand artifacts: %s", exc)
    elif demand_pkl.exists():
        with open(demand_pkl, "rb") as fh:
            save_demand_state(pickle.load(fh), SHIPPED_MODELS)
    # Pre-70 text model (safe) — never copy supervised.pkl into shipped/
    pre70_src = paths.models / "pre70"
    model_txt = pre70_src / "PhantomGuard_Model.txt"
    schema = pre70_src / "PhantomGuard_Feature_Schema.json"
    supervised = meta.get("supervised") or {}
    if model_txt.exists() and schema.exists():
        save_supervised_pre70(
            SHIPPED_MODELS,
            model_txt=model_txt,
            schema_json=schema,
            meta={
                "kind": supervised.get("kind") or "pre70_booster",
                "status": supervised.get("status"),
            },
        )
    # Remove any legacy pickles from shipped/ so the tree stays pickle-free
    for legacy in ("demand_state.pkl", "supervised.pkl"):
        p = SHIPPED_MODELS / legacy
        if p.exists():
            try:
                p.unlink()
                log.info("Removed legacy %s from shipped/", legacy)
            except OSError as exc:
                log.warning("Could not remove %s: %s", p, exc)
    ship_meta = {
        "shipped_at": datetime.now().isoformat(timespec="seconds"),
        "source_model_version": meta.get("model_version"),
        "primary_detector": meta.get("primary_detector"),
        "demand_choice": (meta.get("demand_model") or {}).get("choice"),
        "supervised_status": supervised.get("status"),
        "hybrid_supervised_weight": supervised.get("hybrid_supervised_weight"),
        "supervised_kind": supervised.get("kind"),
        "phase5": supervised.get("phase5"),
        "pre70": bool(meta.get("pre70_promoted") or supervised.get("kind") == "pre70_booster"),
        "artifact_format": "lightgbm_txt_json",
        "config": meta.get("config"),
        "lightgbm_note": "Artifacts are LightGBM text + JSON (no pickle in shipped/).",
    }
    write_json(ship_meta, SHIPPED_MODELS / "ship_meta.json")
    log.info("Shipped models -> %s", SHIPPED_MODELS)
    return SHIPPED_MODELS


def _apply_pre70_supervised(feats: pd.DataFrame, model, hybrid_w: float, paths: Paths) -> None:
    """Join pack booster scores onto feats (mutates). Used when supervised.pkl is Pre70BoosterModel."""
    art = resolve_pre70_artifact_dirs(
        paths.models / "pre70",
        SHIPPED_MODELS / "pre70",
        PROJECT_ROOT / "models" / "pre70_freeze" / "LATEST" / "pre70",
    )
    booster = getattr(model, "booster_", None)
    if art is None and booster is None:
        raise FileNotFoundError(
            "Pre-70 supervised model is active but schema/model txt not found under "
            f"{paths.models / 'pre70'} or {SHIPPED_MODELS / 'pre70'}"
        )
    schema = load_schema(art["schema"]) if art else None
    if booster is None:
        booster = load_booster(art["model"])
    if schema is None:
        schema = load_schema(art["schema"])
    # Prefer pack parquet beside artifacts; else Downloads pack
    data_path = None
    for cand in (
        (art or {}).get("root", Path()) / "PhantomGuard_Training_Data.parquet" if art else None,
        paths.models / "pre70" / "PhantomGuard_Training_Data.parquet",
    ):
        if cand and Path(cand).exists():
            data_path = Path(cand)
            break
    if data_path is None:
        try:
            data_path = resolve_pack_paths()["data"]
        except FileNotFoundError as exc:
            raise FileNotFoundError(
                "Pre-70 training parquet required to join supervised scores onto the panel"
            ) from exc
    pack = load_training_frame(data_path)
    keys = score_lookup_from_pack(booster, schema, pack)
    updated = apply_pre70_supervised_to_panel(feats, keys, hybrid_supervised_weight=hybrid_w)
    for col in ("score_supervised", "risk_supervised", "score_hybrid", "risk_hybrid"):
        if col in updated.columns:
            feats[col] = updated[col].to_numpy()


def run(config_path=None, skip_supervised: bool = False, inference_only: bool = False) -> dict:
    t0 = time.time()
    cfg = load_config(config_path)
    paths = Paths.from_config(cfg).ensure()
    k = int(cfg["ranking"]["top_k"])
    fill = bool(cfg["ranking"].get("fill_short_lists", True))
    inference_only = inference_only or bool(cfg.get("training", {}).get("inference_only", False))

    # Stabilize: refuse accidental full retrain that would wipe promoted pre-70 official scores.
    prior = read_json(paths.metadata) if paths.metadata.exists() else {}
    lock = bool((cfg.get("training") or {}).get("pre70_lock", False))
    force = bool((cfg.get("training") or {}).get("pre70_force_overwrite", False))
    if prior.get("pre70_promoted") and lock and not force and not inference_only:
        raise RuntimeError(
            "Official pre-70 run is locked (training.pre70_lock=true). "
            "Refusing full pipeline retrain so P@20 / alerts stay stable. "
            "Use --inference-only, or set training.pre70_force_overwrite: true to rebuild."
        )

    tables = load_all(cfg)
    synthetic = dataset_is_synthetic(cfg, tables)
    report = validate(tables, cfg)
    write_report(report, paths.reports)
    if report["status"] == "error":
        raise RuntimeError("Data validation failed; see reports/data_validation.md")
    panel = build_panel(tables, cfg)
    del tables

    model, model_info, dev = None, {"status": "skipped"}, {}
    ship_meta: dict = {}
    if inference_only:
        log.info("Inference-only: loading shipped models from %s", SHIPPED_MODELS)
        demand_state, model, ship_meta = load_shipped_models()
        model_info = {
            "status": "loaded_shipped",
            "ship_meta": ship_meta,
            "leakage_protocol": "N/A (inference only; no retrain)",
        }
        if model is None and not skip_supervised:
            log.warning("No supervised.pkl in shipped/; continuing without supervised/hybrid")
    else:
        log.info("Fitting demand models")
        hist = add_history(panel.copy(), cfg)
        demand_state = fit_demand(hist, cfg)
        del hist
        gc.collect()

        # ---- supervised detector on injected episodes ----
        # runs before the real feature panel is built so the two large frames are never in memory together
        if not skip_supervised:
            d0 = panel["date"].min() + pd.Timedelta(days=int(cfg["splits"]["warmup_days"]) + 7)
            windows = {
                "train": (d0.strftime("%Y-%m-%d"), cfg["splits"]["train_end"]),
                "val": (
                    (pd.Timestamp(cfg["splits"]["train_end"]) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                    cfg["splits"]["val_end"],
                ),
            }
            p_inj, episodes = inject_episodes(
                panel[panel["date"] <= pd.Timestamp(cfg["splits"]["val_end"])], cfg, windows
            )
            inj_feats, _ = build_features(p_inj, cfg, demand_state)
            inj_feats["inj_label"] = p_inj["inj_label"].to_numpy()
            model, model_info = train_supervised(inj_feats, cfg, load_training_labels(cfg))
            hw = resolve_hybrid_weight(cfg, model_info)
            score_all(inj_feats, model, hybrid_supervised_weight=hw)
            dets = available_detectors(inj_feats)
            dev = evaluate_detectors(inj_feats, injected_truth(inj_feats), dets, k, split="val", by_band=False)
            episodes.to_csv(paths.reports / "injected_episodes.csv", index=False)
            del inj_feats, p_inj
            gc.collect()

    # ---- score the real (un-injected) panel ----
    log.info("Building features")
    feats, _ = build_features(panel, cfg, demand_state)
    del panel
    gc.collect()
    hybrid_w = resolve_hybrid_weight(cfg, model_info, ship_meta)
    if model_info.get("status") == "loaded_shipped" and ship_meta.get("hybrid_supervised_weight") is not None:
        model_info["hybrid_supervised_weight"] = ship_meta["hybrid_supervised_weight"]
    if is_pre70_model(model):
        # Rule + statistical only; supervised scores joined from pack features (not MODEL_FEATURES).
        score_all(feats, model=None, hybrid_supervised_weight=hybrid_w)
        log.info("Applying pre-70 supervised scores via pack join")
        _apply_pre70_supervised(feats, model, hybrid_w, paths)
        model_info = {
            **model_info,
            "kind": "pre70_booster",
            "status": model_info.get("status") or "loaded_pre70",
            "hybrid_supervised_weight": hybrid_w,
        }
    else:
        score_all(feats, model, hybrid_supervised_weight=hybrid_w)
    detectors = available_detectors(feats)
    if inference_only and ship_meta.get("primary_detector") in detectors:
        primary = ship_meta["primary_detector"]
    elif (
        prior.get("pre70_promoted")
        and "supervised" in detectors
        and ((cfg.get("ranking") or {}).get("primary_detector") in (None, "auto", "supervised"))
    ):
        primary = "supervised"
    else:
        primary = choose_primary(cfg, dev, detectors)
    log.info(
        "Detectors: %s | primary: %s | fill_short_lists=%s | inference_only=%s",
        detectors,
        primary,
        fill,
        inference_only,
    )

    version = datetime.now().strftime("pg-%Y%m%d-%H%M%S")
    if inference_only and ship_meta.get("source_model_version"):
        version = f"{ship_meta['source_model_version']}-infer-{datetime.now().strftime('%Y%m%d')}"
    extra = ["risk_rule", "risk_statistical"] + [c for c in ("risk_supervised", "risk_hybrid") if c in feats.columns]
    list_prio = (cfg.get("ranking") or {}).get("list_priority")
    list_strata = (cfg.get("ranking") or {}).get("list_strata")
    fp_demote = (cfg.get("ranking") or {}).get("fp_demote")
    alerts = rank_top_k(
        feats,
        primary,
        k,
        extra_cols=extra,
        fill_short_lists=fill,
        list_priority_cfg=list_prio,
        list_strata_cfg=list_strata,
        fp_demote_cfg=fp_demote,
    )
    # Cover store-days with zero candidates (full closures) so the export hits 25×N×20.
    split_dates = {
        "train": feats.loc[feats["split"] == "train", "date"].unique(),
        "val": feats.loc[feats["split"] == "val", "date"].unique(),
        "test": feats.loc[feats["split"] == "test", "date"].unique(),
    }
    all_stores = feats["store_id"].astype(str).unique()
    cover_dates = (
        np.concatenate([split_dates["val"], split_dates["test"]]) if len(split_dates["val"]) else split_dates["test"]
    )
    alerts = ensure_k_per_store_day(alerts, feats, primary, k, cover_dates, all_stores)
    alerts = add_reason_codes(alerts)
    alerts = add_possible_cause(alerts)
    alerts = add_revenue_columns(alerts, cfg)
    if model is not None and primary in ("supervised", "hybrid") and len(alerts) and not is_pre70_model(model):
        idx = feats.index[feats["candidate"]]
        key = alerts[["date", "store_id", "sku_id"]]
        sub = feats.loc[idx]
        sub_key = pd.MultiIndex.from_arrays([sub["date"], sub["store_id"].astype(str), sub["sku_id"].astype(str)])
        pos = sub_key.get_indexer(pd.MultiIndex.from_frame(key))
        alerts["model_drivers"] = model_drivers(model, sub.iloc[pos])
    elif is_pre70_model(model) and len(alerts):
        alerts["model_drivers"] = ""
    alerts["model_version"] = version
    alerts["is_synthetic"] = int(synthetic)
    alerts.to_parquet(paths.processed / "alerts.parquet", index=False)
    chain_supply_table(feats, primary).to_parquet(paths.processed / "supply_alerts.parquet", index=False)

    # all-detector top-K for comparison pages and per-detector prediction files
    for det in detectors:
        a = (
            alerts
            if det == primary
            else rank_top_k(
                feats,
                det,
                k,
                fill_short_lists=fill,
                list_priority_cfg=list_prio,
                list_strata_cfg=list_strata,
                fp_demote_cfg=fp_demote,
            )
        )
        export_predictions(a[a["split"] == "test"], cfg, paths.predictions / f"test_top{k}_{det}.csv")
    test_alerts = alerts[alerts["split"] == "test"]
    export_path = paths.root / cfg["export"]["path"]
    export_predictions(test_alerts, cfg, export_path)
    test_alerts.head(200).to_csv(paths.outputs / "daily_alerts_example.csv", index=False)
    list_behavior = day_to_day_overlap(test_alerts if len(test_alerts) else alerts)

    # ---- evaluation with hidden labels (after predictions are fixed) ----
    evaluation = {"available": False}
    truth = load_hidden_labels(cfg)
    if truth is not None:
        res = evaluate_detectors(feats, truth, detectors, k, split="test", include_random=True)
        evaluation = {"available": True, "split": "test", "results": res, "synthetic": synthetic}
        _per_store_csv(res, feats).to_csv(paths.reports / "per_store_test.csv", index=False)
        daily_precision(feats, truth, detectors, k, "test").to_csv(
            paths.reports / "daily_precision_test.csv", index=False
        )
        events_path = label_path(cfg, "synthetic_events_path")
        if synthetic and events_path is not None and events_path.exists():
            events = pd.read_csv(events_path)
            evaluation["cause_hint_check_SYNTHETIC"] = synthetic_cause_agreement(test_alerts, events)
        # value of alerts that hit a labelled phantom (synthetic benchmark only when synthetic)
        pos = set(zip(truth["date"].to_numpy(), truth["store_id"], truth["sku_id"], strict=False))
        hit = np.array(
            [
                (d, s, q) in pos
                for d, s, q in zip(
                    test_alerts["date"].to_numpy(), test_alerts["store_id"], test_alerts["sku_id"], strict=False
                )
            ]
        )
        evaluation["primary_test_hits_estimated_recoverable"] = float(test_alerts.loc[hit, "recoverable_next_h"].sum())
        evaluation["cross_store_ablation"] = cross_store_ablation(feats, truth, k, split="test")

    revenue = {"test_period": summarize(test_alerts, cfg), "all_periods": summarize(alerts, cfg)}

    # ---- persist ----
    keep = [
        c
        for c in PANEL_COLS + [f"score_{d}" for d in detectors] + [f"risk_{d}" for d in detectors]
        if c in feats.columns
    ]
    feats[keep].to_parquet(paths.scored_panel, index=False)
    if not inference_only:
        with open(paths.models / "demand_state.pkl", "wb") as fh:
            pickle.dump(demand_state, fh)
        if model is not None:
            with open(paths.models / "supervised.pkl", "wb") as fh:
                pickle.dump(model, fh)

    meta = {
        "model_version": version,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "config": cfg["_path"],
        "dataset": cfg["dataset"]["name"],
        "synthetic": synthetic,
        "top_k": k,
        "primary_detector": primary,
        "detectors": detectors,
        "fill_short_lists": fill,
        "list_priority": (cfg.get("ranking") or {}).get("list_priority"),
        "list_strata": (cfg.get("ranking") or {}).get("list_strata"),
        "hybrid_supervised_weight": hybrid_w,
        "inference_only": inference_only,
        "splits": cfg["splits"],
        "precision_mode": cfg["evaluation"]["precision_mode"],
        "demand_model": {
            "choice": demand_state["choice"],
            "comparison": demand_state.get("comparison", {}),
            "dispersion": demand_state["dispersion"],
        },
        "supervised": model_info,
        "dev_validation_injected": dev,
        "evaluation": evaluation,
        "revenue": revenue,
        "list_behavior_test_window": list_behavior,
        "confidence_definition": "CSV column confidence = risk_score/100 (rank scale), not a calibrated probability",
        "data_summary": report["summary"],
        "runtime_seconds": round(time.time() - t0, 1),
    }
    write_json(meta, paths.metadata)
    write_json(evaluation, paths.reports / "evaluation.json")
    _write_evaluation_md(meta, paths, k)
    # Default FALSE — never auto-overwrite models/shipped from synth/pytest.
    if (not inference_only) and bool(cfg.get("training", {}).get("ship_models", False)):
        if bool((cfg.get("dataset") or {}).get("is_synthetic")):
            log.warning("ship_models ignored for synthetic dataset")
        else:
            ship_models_from_run(paths, meta)
    log.info("Pipeline finished in %.1fs. Primary detector: %s", time.time() - t0, primary)
    return meta


def _per_store_csv(results: dict, feats: pd.DataFrame) -> pd.DataFrame:
    names = {}
    if "store_name" in feats.columns:
        u = feats[["store_id", "store_name"] + (["city"] if "city" in feats.columns else [])].drop_duplicates(
            "store_id"
        )
        for r in u.itertuples(index=False):
            names[str(r.store_id)] = f"{r.store_name}, {r.city}" if "city" in u.columns else str(r.store_name)
    rows = []
    for det, m in results.items():
        for sid, v in m.get("by_store", {}).items():
            rows.append({"detector": det, "store_id": sid, "store": names.get(sid, sid), **v})
    return pd.DataFrame(rows)


def _write_evaluation_md(meta: dict, paths: Paths, k: int) -> None:
    lines = ["# PhantomGuard evaluation report", ""]
    if meta["synthetic"]:
        lines += [
            "> **SYNTHETIC BENCHMARK.** All numbers below come from locally generated synthetic data. "
            "They are not official challenge results and must not be presented as real-world performance.",
            "",
        ]
    lines += [
        f"- Model version: `{meta['model_version']}`",
        f"- Primary detector: **{meta['primary_detector']}**",
        f"- Splits: train <= {meta['splits']['train_end']}, validation <= {meta['splits']['val_end']}, "
        f"test <= {meta['splits']['test_end']}",
        "",
    ]
    dm = meta["demand_model"]
    lines += ["## Demand estimation (validation split, Poisson deviance - lower is better)", ""]
    for name, v in dm["comparison"].items():
        lines.append(
            f"- {name}: deviance {v.get('val_poisson_deviance', float('nan')):.4f}, "
            f"MAE {v.get('val_mae', float('nan')):.3f}"
            if "error" not in v
            else f"- {name}: unavailable"
        )
    lines += [f"- Used: **{dm['choice']}**", ""]
    if meta["dev_validation_injected"]:
        lines += [
            "## Development validation on injected episodes (validation split, no hidden labels)",
            "",
            "Real unlabelled phantoms count as false positives here, so precision is understated. "
            "The supervised detector was trained on episodes from the same injection process, which favours it.",
            "",
            comparison_table(meta["dev_validation_injected"], k),
            "",
        ]
    ev = meta["evaluation"]
    if ev.get("available"):
        title = "Synthetic hidden-label test" if meta["synthetic"] else "Hidden-label test"
        lines += [
            f"## {title} (test split, top-{k} per store-day)",
            "",
            "Precision, its ceiling and PR-AUC use the shelf-check list. When peer sales and the "
            "store-wide zero share are available, an item quiet across other stores is taken off every "
            "store's list, and a store that is silent that day is left off the list.",
            "",
            comparison_table(ev["results"], k),
            "",
        ]
        rnd = ev["results"].get("random")
        if rnd:
            lines += [
                f"`random` is a reference point: its P@{k} is the expected precision of picking shelf-check "
                f"candidates at random ({rnd['precision_at_k_per_prediction_count']:.3f}). Picking at random "
                f"from every item with recorded stock would give {rnd['precision_random_in_stock']:.3f}. "
                f"Recall, event recall and delay for `random` come from one seeded random ranking.",
                "",
            ]
        prim = meta["primary_detector"]
        lines += ["Velocity-band hit rates (primary detector):", ""]
        for band, v in ev["results"][prim].get("by_velocity_band", {}).items():
            lines.append(f"- {band}: {v['alerts']} alerts, hit rate {v['hit_rate']:.3f}")
        lines.append("")
        stores = ev["results"][prim].get("by_store", {})
        if stores:
            lines += [
                "Per-store results (primary detector, full table in `reports/per_store_test.csv`):",
                "",
                f"| Store | P@{k} | P@{k} ceiling | Recall@{k} | Event recall | Median delay (d) |",
                "|---|---:|---:|---:|---:|---:|",
            ]
            for sid, v in sorted(stores.items(), key=lambda kv: kv[1]["precision_at_k_per_prediction_count"]):
                lines.append(
                    f"| {sid} | {v['precision_at_k_per_prediction_count']:.3f} | "
                    f"{v.get('precision_at_k_ceiling', float('nan')):.3f} | {v['recall_at_k']:.3f} | "
                    f"{v['event_recall']:.3f} | {v['detection_delay_median_days']:.1f} |"
                )
            lines += [
                "",
                f"A low P@{k} with a low ceiling means the store had few phantoms per day, not that the "
                f"detector missed them.",
                "",
            ]
        ab = ev.get("cross_store_ablation") or {}
        if ab.get("available"):
            lines += [
                "## Cross-store evidence",
                "",
                f"- Statistical detector with it: P@{k} {ab['with_cross_store_precision_at_k']:.3f} "
                f"({ab['with_cross_store_alerts']:,} alerts)",
                f"- Statistical detector without it: P@{k} {ab['without_cross_store_precision_at_k']:.3f} "
                f"({ab['without_cross_store_alerts']:,} alerts)",
                f"- {ab['finding']}",
                f"- {ab['note']}",
                "",
            ]
        elif ab.get("reason"):
            lines += ["## Cross-store evidence", "", f"Not computed: {ab['reason']}", ""]
        lines.append("")
    else:
        lines += [
            "## Hidden-label test",
            "",
            "No hidden evaluation labels configured; run the official evaluator on "
            "`outputs/submission/predictions_for_evaluator.csv`.",
            "",
        ]
    rv = meta["revenue"]["test_period"]
    lines += [
        "## Revenue-at-risk estimate (test period, primary detector)",
        "",
        "> **Not measured savings.** Figures multiply assumptions across **all alerts**, not confirmed "
        "hits. At ~0.40 baseline precision, roughly half the alerts may be misses; the recovery rate "
        "is an operational assumption, not an audit result.",
        "",
        f"- Unique incidents flagged: {rv['unique_incidents']:,} from {rv['alerts']:,} alerts",
        f"- Estimated value missed to date: {rv['currency']} {rv['estimated_value_missed_to_date']:,.0f}",
        f"- Estimated recoverable over next {rv['assumptions']['forward_horizon_days']} days "
        f"(recovery rate {rv['assumptions']['recovery_rate']}): {rv['currency']} "
        f"{rv['estimated_recoverable_next_horizon']:,.0f}",
        f"- Inspection effort: {rv['inspection_hours']:,.0f} staff-hours "
        f"({rv['currency']} {rv['inspection_cost_total']:,.0f})",
        f"- {rv['note']}",
        "",
    ]
    lb = meta.get("list_behavior_test_window") or {}
    if lb.get("available"):
        lines += [
            "## Day-to-day list behaviour (test window)",
            "",
            f"- Consecutive store-day pairs: {lb['n_consecutive_store_day_pairs']:,}",
            f"- Mean Jaccard overlap with previous day: {lb['mean_jaccard_overlap']:.1%}",
            f"- Mean share of SKUs new vs previous day: {lb['mean_share_new_skus']:.1%}",
            f"- {lb['note']}",
            "",
        ]
    lines += [
        "## Confidence column",
        "",
        meta.get(
            "confidence_definition", "CSV `confidence` is a scaled rank score for evaluate.py, not a probability."
        ),
        "",
    ]
    (paths.reports / "evaluation.md").write_text("\n".join(lines), encoding="utf-8")
