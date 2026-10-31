"""Evaluation. This is the ONLY module that reads the hidden evaluation labels, and it does so only
after predictions have been produced. Nothing computed here feeds back into features or models.

Precision@K is averaged over store-days. Until the official evaluate.py is available the denominator
is configurable (evaluation.precision_mode) and both variants are reported.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import label_path
from .ranking import rank_top_k, shelf_mask

KEY = ["date", "store_id", "sku_id"]


def load_hidden_labels(cfg: dict) -> pd.DataFrame | None:
    path = label_path(cfg, "hidden_eval_path")
    if path is None or not path.exists():
        return None
    lab = pd.read_csv(path)
    lab["date"] = pd.to_datetime(lab["date"])
    for c in ("store_id", "sku_id"):
        lab[c] = lab[c].astype(str)
    if "is_phantom" in lab.columns:
        lab = lab[lab["is_phantom"].astype(int) == 1]
    elif "label_type" in lab.columns:
        # Official TalentAP truth: phantom + misplaced are hits; delisted is a decoy.
        lab = lab[lab["label_type"].astype(str).isin(["phantom", "misplaced"])]
    return lab[KEY].drop_duplicates()


def _episodes(truth: pd.DataFrame) -> pd.DataFrame:
    t = truth.sort_values(["store_id", "sku_id", "date"]).reset_index(drop=True)
    new = (
        (t["store_id"] != t["store_id"].shift())
        | (t["sku_id"] != t["sku_id"].shift())
        | (t["date"] - t["date"].shift() != pd.Timedelta(days=1))
    )
    t["episode"] = new.cumsum()
    return t


def episode_timing_breakdown(
    alerts: pd.DataFrame,
    truth: pd.DataFrame,
    *,
    early_max_delay_days: int = 1,
) -> dict:
    """Phase 3 — missed vs early vs late episode catch (public/local truth only).

    delay = days from episode start to first top-K hit (0 = caught on first day).
    early = detected with delay <= early_max_delay_days (default: day 1–2 of episode).
    """
    if truth is None or len(truth) == 0:
        return {"available": False, "reason": "no truth rows"}
    if alerts is None or len(alerts) == 0:
        return {"available": False, "reason": "no alerts"}
    truth = truth[KEY].drop_duplicates()
    a = alerts.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"].astype(str), truth["sku_id"].astype(str), strict=False))
    a["hit"] = [
        (d, str(s), str(k_)) in pos for d, s, k_ in zip(a["date"].to_numpy(), a["store_id"], a["sku_id"], strict=False)
    ]
    ep = _episodes(truth.assign(store_id=truth["store_id"].astype(str), sku_id=truth["sku_id"].astype(str)))
    flagged = set(
        zip(a.loc[a["hit"], "date"].to_numpy(), a.loc[a["hit"], "store_id"], a.loc[a["hit"], "sku_id"], strict=False)
    )
    ep["flagged"] = [
        (d, str(s), str(k_)) in flagged
        for d, s, k_ in zip(ep["date"].to_numpy(), ep["store_id"], ep["sku_id"], strict=False)
    ]
    per_ep = ep.groupby("episode").agg(start=("date", "min"), length=("date", "size"), detected=("flagged", "any"))
    first = ep[ep["flagged"]].groupby("episode")["date"].min()
    per_ep["delay"] = (first - per_ep["start"]).dt.days
    n = len(per_ep)
    if not n:
        return {"available": False, "reason": "no episodes"}
    detected = per_ep["detected"]
    n_det = int(detected.sum())
    delays = per_ep.loc[detected, "delay"]
    early = int((delays <= early_max_delay_days).sum()) if n_det else 0
    late = int((delays > early_max_delay_days).sum()) if n_det else 0
    return {
        "available": True,
        "n_episodes": n,
        "n_detected": n_det,
        "n_missed": n - n_det,
        "episode_recall": float(detected.mean()),
        "share_early_of_all": float(early / n),
        "share_late_of_all": float(late / n),
        "share_missed_of_all": float((n - n_det) / n),
        "share_early_of_detected": float(early / n_det) if n_det else float("nan"),
        "detection_delay_median_days": float(delays.median()) if n_det else float("nan"),
        "early_max_delay_days": int(early_max_delay_days),
        "note": (
            "early = first top-K hit within early_max_delay_days of episode start; "
            "late = detected later; missed = never in top-K on any episode day."
        ),
    }


def time_window_precision_slices(
    alerts: pd.DataFrame,
    truth: pd.DataFrame,
    k: int,
    *,
    n_slices: int = 3,
) -> dict:
    """Phase 3 — same protocol on contiguous time thirds of the alert window."""
    if alerts is None or len(alerts) == 0 or truth is None or len(truth) == 0:
        return {"available": False, "reason": "need alerts and truth"}
    a = alerts.copy()
    a["date"] = pd.to_datetime(a["date"])
    a["store_id"] = a["store_id"].astype(str)
    t = truth.copy()
    t["date"] = pd.to_datetime(t["date"])
    t["store_id"] = t["store_id"].astype(str)
    # Restrict to labelled stores so unlabelled store-days do not dilute local P@K.
    labelled = set(t["store_id"].unique())
    a = a[a["store_id"].isin(labelled)]
    if a.empty:
        return {"available": False, "reason": "no alerts on labelled stores"}
    d0, d1 = a["date"].min(), a["date"].max()
    if pd.isna(d0) or pd.isna(d1) or d0 == d1:
        return {"available": False, "reason": "need a multi-day window"}
    # Equal calendar thirds spanning labelled alert dates.
    edges = [d0 + (d1 - d0) * i / n_slices for i in range(n_slices)] + [d1 + pd.Timedelta(days=1)]
    rows = []
    for i in range(n_slices):
        lo, hi = edges[i], edges[i + 1]
        aa = a[(a["date"] >= lo) & (a["date"] < hi)]
        tt = t[(t["date"] >= lo) & (t["date"] < hi)]
        if aa.empty:
            rows.append(
                {
                    "slice": i + 1,
                    "start": str(lo.date()),
                    "end": str((hi - pd.Timedelta(days=1)).date()),
                    "precision_at_k_fixed_k": None,
                    "event_recall": None,
                    "alerts": 0,
                }
            )
            continue
        m = metrics_from_alerts(aa, tt, None, k)
        rows.append(
            {
                "slice": i + 1,
                "start": str(lo.date()),
                "end": str((hi - pd.Timedelta(days=1)).date()),
                "precision_at_k_fixed_k": m.get("precision_at_k_fixed_k"),
                "event_recall": m.get("event_recall"),
                "recall_at_k": m.get("recall_at_k"),
                "detection_delay_median_days": m.get("detection_delay_median_days"),
                "alerts": m.get("alerts"),
            }
        )
    return {
        "available": True,
        "n_slices": n_slices,
        "slices": rows,
        "note": (
            "Local metrics_from_alerts on equal calendar thirds, "
            "restricted to stores present in truth — not a second official evaluate.py run."
        ),
    }


def precision_at_rank_cutoffs(
    alerts: pd.DataFrame,
    truth: pd.DataFrame,
    cutoffs: tuple[int, ...] = (5, 8, 20),
) -> dict[str, float]:
    """P1 — shortlist trust: mean hits/cutoff over store-days using alerts.rank <= cutoff.

    Uses the same fixed-k convention as official P@20 (denominator = cutoff), restricted
    to rows already on the exported Top-K list. Store-days are limited to stores present
    in truth (same spirit as evaluate.py). Local diagnostic — not a second evaluate.py.
    """
    if alerts is None or len(alerts) == 0 or truth is None or len(truth) == 0:
        return {f"precision_at_{c}": float("nan") for c in cutoffs}
    if "rank" not in alerts.columns:
        return {f"precision_at_{c}": float("nan") for c in cutoffs}
    truth = truth[KEY].drop_duplicates()
    truth_stores = set(truth["store_id"].astype(str))
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"].astype(str), truth["sku_id"].astype(str), strict=False))
    a = alerts.copy()
    a["store_id"] = a["store_id"].astype(str)
    a["sku_id"] = a["sku_id"].astype(str)
    a = a[a["store_id"].isin(truth_stores)]
    if a.empty:
        return {f"precision_at_{c}": float("nan") for c in cutoffs}
    a["rank"] = pd.to_numeric(a["rank"], errors="coerce")
    a["hit"] = [(d, s, k_) in pos for d, s, k_ in zip(a["date"].to_numpy(), a["store_id"], a["sku_id"], strict=False)]
    out: dict[str, float] = {}
    for c in cutoffs:
        sub = a[a["rank"].notna() & (a["rank"] <= int(c))]
        if sub.empty:
            out[f"precision_at_{c}"] = float("nan")
            continue
        g = sub.groupby(["date", "store_id"])["hit"].sum()
        out[f"precision_at_{c}"] = float((g / float(c)).mean()) if len(g) else float("nan")
    return out


def metrics_from_alerts(
    alerts: pd.DataFrame, truth: pd.DataFrame, candidates: pd.DataFrame | None, k: int, score_col: str = "score"
) -> dict:
    """alerts: ranked top-K rows (date, store_id, sku_id, rank, score, ...).
    truth: positive rows (date, store_id, sku_id) for the same period.
    candidates: all scored candidate rows (for PR-AUC); optional."""
    truth = truth[KEY].drop_duplicates()
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"], truth["sku_id"], strict=False))
    a = alerts.copy()
    a["hit"] = [(d, s, k_) in pos for d, s, k_ in zip(a["date"].to_numpy(), a["store_id"], a["sku_id"], strict=False)]
    g = a.groupby(["date", "store_id"])["hit"].agg(["sum", "size"])
    res = {
        "store_days_with_alerts": int(len(g)),
        "alerts": int(len(a)),
        "hits": int(a["hit"].sum()),
        "precision_at_k_per_prediction_count": float((g["sum"] / g["size"]).mean()) if len(g) else float("nan"),
        "precision_at_k_fixed_k": float((g["sum"] / k).mean()) if len(g) else float("nan"),
        "positive_rows": int(len(truth)),
        "recall_at_k": float(a["hit"].sum() / len(truth)) if len(truth) else float("nan"),
    }
    ep = _episodes(truth)
    flagged = set(
        zip(a.loc[a["hit"], "date"].to_numpy(), a.loc[a["hit"], "store_id"], a.loc[a["hit"], "sku_id"], strict=False)
    )
    ep["flagged"] = [
        (d, s, k_) in flagged for d, s, k_ in zip(ep["date"].to_numpy(), ep["store_id"], ep["sku_id"], strict=False)
    ]
    per_ep = ep.groupby("episode").agg(start=("date", "min"), length=("date", "size"), detected=("flagged", "any"))
    first = ep[ep["flagged"]].groupby("episode")["date"].min()
    per_ep["delay"] = (first - per_ep["start"]).dt.days
    res.update(
        {
            "episodes": int(len(per_ep)),
            "event_recall": float(per_ep["detected"].mean()) if len(per_ep) else float("nan"),
            "event_recall_episodes_ge_3_days": float(per_ep.loc[per_ep["length"] >= 3, "detected"].mean())
            if (per_ep["length"] >= 3).any()
            else float("nan"),
            "detection_delay_median_days": float(per_ep["delay"].median())
            if per_ep["detected"].any()
            else float("nan"),
            "detection_delay_mean_days": float(per_ep["delay"].mean()) if per_ep["detected"].any() else float("nan"),
        }
    )
    det_ep = per_ep[per_ep["detected"]]
    res.update(
        {
            "episode_length_mean_days": float(per_ep["length"].mean()) if len(per_ep) else float("nan"),
            "detected_episode_length_mean_days": float(det_ep["length"].mean()) if len(det_ep) else float("nan"),
            # day of the episode on which it was first flagged (1 = its first day)
            "detection_day_mean": float((det_ep["delay"] + 1).mean()) if len(det_ep) else float("nan"),
            # phantom days that would not have happened if each flagged episode were fixed the day it was flagged
            "phantom_days_after_first_flag": int((det_ep["length"] - det_ep["delay"] - 1).sum()) if len(det_ep) else 0,
        }
    )
    if candidates is not None and len(candidates):
        from sklearn.metrics import average_precision_score

        c = candidates[["date", "store_id", "sku_id", score_col]].copy()
        c["store_id"] = c["store_id"].astype(str)
        c["sku_id"] = c["sku_id"].astype(str)
        y = np.array(
            [(d, s, k_) in pos for d, s, k_ in zip(c["date"].to_numpy(), c["store_id"], c["sku_id"], strict=False)]
        )
        sc = c[score_col].to_numpy(dtype=float)
        ok = np.isfinite(sc)
        res["pr_auc_candidates"] = float(average_precision_score(y[ok], sc[ok])) if y[ok].any() else float("nan")
        res["candidate_positive_rate"] = float(y[ok].mean()) if ok.any() else float("nan")
        res["positives_reachable_as_candidates"] = float(y.sum() / len(truth)) if len(truth) else float("nan")
        # Best achievable Precision@K for this candidate set (a perfect ranker), per store-day.
        c["y"] = y
        sd = c[ok].groupby(["date", "store_id"])["y"].agg(["sum", "size"])
        sd = sd.loc[sd.index.isin(g.index)] if len(g) else sd
        n_pred = np.minimum(sd["size"], k)
        res["precision_at_k_ceiling"] = float((np.minimum(sd["sum"], k) / n_pred).mean()) if len(sd) else float("nan")
        reach = set(zip(c.loc[y, "date"].to_numpy(), c.loc[y, "store_id"], c.loc[y, "sku_id"], strict=False))
        ep["reachable"] = [
            (d, s, k_) in reach for d, s, k_ in zip(ep["date"].to_numpy(), ep["store_id"], ep["sku_id"], strict=False)
        ]
        reachable = ep.groupby("episode")["reachable"].any()
        res["event_recall_reachable"] = (
            float(per_ep.loc[reachable[reachable].index, "detected"].mean()) if reachable.any() else float("nan")
        )
    return res


def _split_rows(p: pd.DataFrame, split: str, detectors: list[str]) -> pd.DataFrame:
    """Rows of one split with only the columns ranking and evaluation need (keeps memory flat)."""
    cols = [
        "date",
        "store_id",
        "sku_id",
        "candidate",
        "split",
        "on_hand",
        "est_value_missed",
        "velocity_band",
        "peer_ratio_7",
        "store_zero_share",
    ]
    cols += [f"{kind}_{d}" for d in detectors for kind in ("score", "risk")]
    return p.loc[p["split"].to_numpy() == split, [c for c in cols if c in p.columns]]


def per_store_metrics(
    alerts: pd.DataFrame, truth: pd.DataFrame, k: int, candidates: pd.DataFrame | None = None
) -> dict:
    """Precision@K, its ceiling, recall, event recall and delay for each store separately."""
    out = {}
    t_store = truth.assign(store_id=truth["store_id"].astype(str))
    c_store = None
    if candidates is not None:
        c_store = candidates.assign(store_id=candidates["store_id"].astype(str))
    keys = (
        "alerts",
        "hits",
        "positive_rows",
        "precision_at_k_per_prediction_count",
        "precision_at_k_ceiling",
        "recall_at_k",
        "episodes",
        "event_recall",
        "detection_delay_median_days",
    )
    for sid, a in alerts.groupby("store_id"):
        cs = c_store[c_store["store_id"] == str(sid)] if c_store is not None else None
        m = metrics_from_alerts(a, t_store[t_store["store_id"] == str(sid)], cs, k)
        out[str(sid)] = {key: m.get(key, float("nan")) for key in keys}
    return out


def _with_breakdowns(
    m: dict, alerts: pd.DataFrame, t: pd.DataFrame, pos: set, k: int, candidates: pd.DataFrame | None = None
) -> dict:
    hit = np.array(
        [
            (d, s, k_) in pos
            for d, s, k_ in zip(alerts["date"].to_numpy(), alerts["store_id"], alerts["sku_id"], strict=False)
        ],
        dtype=bool,
    )
    if "velocity_band" in alerts.columns:
        m["by_velocity_band"] = {
            str(band): {"alerts": int(len(ix)), "hit_rate": float(hit[ix].mean())}
            for band, ix in alerts.groupby("velocity_band", observed=True).indices.items()
        }
    m["by_store"] = per_store_metrics(alerts, t, k, candidates)
    return m


def random_baseline(sub: pd.DataFrame, truth: pd.DataFrame, k: int, seed: int = 0) -> dict:
    """What picking items at random would achieve on the same store-days.

    Precision fields are exact expectations: picking min(K, n) of a store-day's n candidates at random
    has expected precision = positives / n. `precision_random_in_stock` is the same expectation when picking
    from every item with recorded stock (no eligibility filter). Recall, event recall and delay come from one
    seeded random ranking of the candidates.
    """
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"].astype(str), truth["sku_id"].astype(str), strict=False))
    keys = ["date", "store_id", "sku_id"]
    keep = [
        c
        for c in ("candidate", "on_hand", "est_value_missed", "velocity_band", "peer_ratio_7", "store_zero_share")
        if c in sub.columns
    ]
    frame = sub[keys + keep].copy()
    frame["store_id"] = frame["store_id"].astype(str)
    frame["sku_id"] = frame["sku_id"].astype(str)
    frame["y"] = [
        (d, s, q) in pos for d, s, q in zip(frame["date"].to_numpy(), frame["store_id"], frame["sku_id"], strict=False)
    ]

    # Same shelf pool the ranked list uses, so the random expectation is comparable.
    cand = frame[frame["candidate"].fillna(False) & shelf_mask(frame)]
    sd = cand.groupby(["date", "store_id"])["y"].agg(["sum", "size"])
    stock = frame[frame["on_hand"] > 0] if "on_hand" in frame.columns else frame
    sd_stock = stock.groupby(["date", "store_id"])["y"].mean()

    rng = np.random.default_rng(seed)
    frame["score_random"] = np.where(frame["candidate"], rng.random(len(frame)), np.nan)
    frame["risk_random"] = 100.0 * frame["score_random"]
    # Preferred-only pool: fill-to-K would mix routed-off rows into the random reference.
    alerts = rank_top_k(frame, "random", k, fill_short_lists=False)
    shelf = frame["candidate"].fillna(False) & shelf_mask(frame)
    cands = frame.loc[shelf, keys + ["score_random"]].rename(columns={"score_random": "score"})
    m = metrics_from_alerts(alerts, truth, cands, k)
    m["precision_at_k_per_prediction_count"] = float((sd["sum"] / sd["size"]).mean()) if len(sd) else float("nan")
    m["precision_at_k_fixed_k"] = (
        float((np.minimum(sd["size"], k) * sd["sum"] / sd["size"] / k).mean()) if len(sd) else float("nan")
    )
    m["precision_random_in_stock"] = float(sd_stock.mean()) if len(sd_stock) else float("nan")
    m["method"] = f"expected precision of random picks; recall/event recall/delay from one random ranking (seed {seed})"
    return _with_breakdowns(m, alerts, truth, pos, k, cands)


def evaluate_detectors(
    p: pd.DataFrame,
    truth: pd.DataFrame,
    detectors: list[str],
    k: int,
    split: str,
    by_band: bool = True,
    include_random: bool = False,
) -> dict:
    """Evaluate each detector on rows of the given split against the given truth rows.

    by_band adds hit rate by velocity band and per-store metrics. include_random adds a `random` entry
    (a reference point only; it is never a candidate for the primary detector)."""
    sub = _split_rows(p, split, detectors)
    dates = sub["date"].unique()
    t = truth[truth["date"].isin(dates)]
    pos = set(zip(t["date"].to_numpy(), t["store_id"], t["sku_id"], strict=False))
    out = {}
    for det in detectors:
        alerts = rank_top_k(sub, det, k)
        shelf = sub["candidate"].fillna(False) & shelf_mask(sub)
        cands = sub.loc[shelf, ["date", "store_id", "sku_id", f"score_{det}"]].rename(columns={f"score_{det}": "score"})
        m = metrics_from_alerts(alerts, t, cands, k)
        out[det] = _with_breakdowns(m, alerts, t, pos, k, cands) if by_band else m
    if include_random:
        out["random"] = random_baseline(sub, t, k)
    return out


def cross_store_ablation(feats: pd.DataFrame, truth: pd.DataFrame, k: int, split: str = "test") -> dict:
    """Precision@K of the statistical detector with and without cross-store evidence.

    "With" uses peer damping and removes chain-wide and store-silent rows from each store's list.
    "Without" forces the peer factor to 1 and leaves those rows on the list. The supervised model
    is not retrained: zeroing its inputs after training would not be a fair comparison.
    """
    need = ["surprise", "peer_ratio_7", "trend_ratio", "candidate", "split", "date", "store_id", "sku_id"]
    missing = [c for c in need if c not in feats.columns]
    if missing:
        return {"available": False, "reason": "scored panel is missing " + ", ".join(missing)}
    cols = need + [c for c in ("est_value_missed", "store_zero_share", "on_hand") if c in feats.columns]
    sub = feats.loc[feats["split"].to_numpy() == split, cols].copy()
    if sub.empty:
        return {"available": False, "reason": "no rows in this split"}
    from .anomaly_detection import statistical_score

    t = truth[truth["date"].isin(sub["date"].unique())]

    def _scored(use_peer: bool) -> pd.DataFrame:
        f = sub.copy()
        if not use_peer:
            f["peer_ratio_7"] = np.nan
        s, r = statistical_score(f)
        ok = f["candidate"].fillna(False).to_numpy()
        f["score_statistical"] = np.where(ok, s, np.nan)
        f["risk_statistical"] = np.where(ok, np.round(r, 1), np.nan)
        if not use_peer:
            f = f.drop(columns=[c for c in ("peer_ratio_7", "store_zero_share") if c in f.columns])
        return f

    def _precision(frame: pd.DataFrame) -> tuple[float, int]:
        # Ablation compares routing on/off — do not pad short lists (that would undo removals).
        alerts = rank_top_k(frame, "statistical", k, fill_short_lists=False)
        m = metrics_from_alerts(alerts, t, None, k)
        return m["precision_at_k_per_prediction_count"], int(m["alerts"])

    with_p, with_n = _precision(_scored(True))
    without_p, without_n = _precision(_scored(False))
    if not np.isfinite(with_p) or not np.isfinite(without_p):
        finding = "Precision@K could not be computed for both sides."
    elif abs(with_p - without_p) < 0.005:
        finding = "Cross-store evidence did not change Precision@K on this test."
    elif with_p > without_p:
        finding = "Cross-store evidence raised Precision@K on this test."
    else:
        finding = "Cross-store evidence lowered Precision@K on this test, so it is not helping here."
    return {
        "available": True,
        "detector": "statistical",
        "with_cross_store_precision_at_k": with_p,
        "without_cross_store_precision_at_k": without_p,
        "with_cross_store_alerts": with_n,
        "without_cross_store_alerts": without_n,
        "finding": finding,
        "note": (
            "Statistical detector only, same test rows. With: peer damping, and chain-wide or "
            "store-silent rows removed from each store's list. Without: peer factor forced to 1 and "
            "those rows left on the list. The supervised model is not retrained."
        ),
    }


def daily_precision(p: pd.DataFrame, truth: pd.DataFrame, detectors: list[str], k: int, split: str) -> pd.DataFrame:
    """Precision@K per day (mean over that day's store-days), one column per detector."""
    sub = _split_rows(p, split, detectors)
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"], truth["sku_id"], strict=False))
    frames = []
    for det in detectors:
        a = rank_top_k(sub, det, k)
        a["hit"] = [(d, s, q) in pos for d, s, q in zip(a["date"].to_numpy(), a["store_id"], a["sku_id"], strict=False)]
        g = a.groupby(["date", "store_id"])["hit"].mean().groupby("date").mean().rename(det)
        frames.append(g)
    return pd.concat(frames, axis=1).reset_index() if frames else pd.DataFrame()


def injected_truth(p_inj: pd.DataFrame) -> pd.DataFrame:
    t = p_inj.loc[p_inj["inj_label"] == 1, KEY].copy()
    t["store_id"] = t["store_id"].astype(str)
    t["sku_id"] = t["sku_id"].astype(str)
    return t


def comparison_table(results: dict, k: int) -> str:
    cols = [
        ("precision_at_k_per_prediction_count", f"P@{k}"),
        ("precision_at_k_fixed_k", f"P@{k} (/{k})"),
        ("precision_at_k_ceiling", f"P@{k} ceiling"),
        ("recall_at_k", f"Recall@{k}"),
        ("event_recall", "Event recall"),
        ("event_recall_reachable", "Event recall (reachable)"),
        ("detection_delay_median_days", "Median delay (d)"),
        ("pr_auc_candidates", "PR-AUC"),
    ]
    lines = ["| Detector | " + " | ".join(c[1] for c in cols) + " |", "|---|" + "---:|" * len(cols)]
    for det, m in results.items():
        vals = []
        for key, _ in cols:
            v = m.get(key, float("nan"))
            vals.append(
                "n/a"
                if v is None or (isinstance(v, float) and np.isnan(v))
                else (f"{v:.1f}" if "delay" in key else f"{v:.3f}")
            )
        lines.append(f"| {det} | " + " | ".join(vals) + " |")
    return "\n".join(lines)
