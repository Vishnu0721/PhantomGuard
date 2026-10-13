"""Evaluation. This is the ONLY module that reads the hidden evaluation labels, and it does so only
after predictions have been produced. Nothing computed here feeds back into features or models.

Precision@K is averaged over store-days. Until the official evaluate.py is available the denominator
is configurable (evaluation.precision_mode) and both variants are reported.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import label_path
from .ranking import rank_top_k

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
    return lab[KEY].drop_duplicates()


def _episodes(truth: pd.DataFrame) -> pd.DataFrame:
    t = truth.sort_values(["store_id", "sku_id", "date"]).reset_index(drop=True)
    new = (t["store_id"] != t["store_id"].shift()) | (t["sku_id"] != t["sku_id"].shift()) | \
          (t["date"] - t["date"].shift() != pd.Timedelta(days=1))
    t["episode"] = new.cumsum()
    return t


def metrics_from_alerts(alerts: pd.DataFrame, truth: pd.DataFrame, candidates: pd.DataFrame | None,
                        k: int, score_col: str = "score") -> dict:
    """alerts: ranked top-K rows (date, store_id, sku_id, rank, score, ...).
    truth: positive rows (date, store_id, sku_id) for the same period.
    candidates: all scored candidate rows (for PR-AUC); optional."""
    truth = truth[KEY].drop_duplicates()
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"], truth["sku_id"]))
    a = alerts.copy()
    a["hit"] = [(d, s, k_) in pos for d, s, k_ in zip(a["date"].to_numpy(), a["store_id"], a["sku_id"])]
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
    flagged = set(zip(a.loc[a["hit"], "date"].to_numpy(), a.loc[a["hit"], "store_id"], a.loc[a["hit"], "sku_id"]))
    ep["flagged"] = [(d, s, k_) in flagged for d, s, k_ in zip(ep["date"].to_numpy(), ep["store_id"], ep["sku_id"])]
    per_ep = ep.groupby("episode").agg(start=("date", "min"), length=("date", "size"), detected=("flagged", "any"))
    first = ep[ep["flagged"]].groupby("episode")["date"].min()
    per_ep["delay"] = (first - per_ep["start"]).dt.days
    res.update({
        "episodes": int(len(per_ep)),
        "event_recall": float(per_ep["detected"].mean()) if len(per_ep) else float("nan"),
        "event_recall_episodes_ge_3_days": float(per_ep.loc[per_ep["length"] >= 3, "detected"].mean())
        if (per_ep["length"] >= 3).any() else float("nan"),
        "detection_delay_median_days": float(per_ep["delay"].median()) if per_ep["detected"].any() else float("nan"),
        "detection_delay_mean_days": float(per_ep["delay"].mean()) if per_ep["detected"].any() else float("nan"),
    })
    if candidates is not None and len(candidates):
        from sklearn.metrics import average_precision_score
        c = candidates[["date", "store_id", "sku_id", score_col]].copy()
        c["store_id"] = c["store_id"].astype(str)
        c["sku_id"] = c["sku_id"].astype(str)
        y = np.array([(d, s, k_) in pos for d, s, k_ in zip(c["date"].to_numpy(), c["store_id"], c["sku_id"])])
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
        reach = set(zip(c.loc[y, "date"].to_numpy(), c.loc[y, "store_id"], c.loc[y, "sku_id"]))
        ep["reachable"] = [(d, s, k_) in reach for d, s, k_ in zip(ep["date"].to_numpy(), ep["store_id"], ep["sku_id"])]
        reachable = ep.groupby("episode")["reachable"].any()
        res["event_recall_reachable"] = float(per_ep.loc[reachable[reachable].index, "detected"].mean()) \
            if reachable.any() else float("nan")
    return res


def evaluate_detectors(p: pd.DataFrame, truth: pd.DataFrame, detectors: list[str], k: int, split: str,
                       by_band: bool = True) -> dict:
    """Evaluate each detector on rows of the given split against the given truth rows."""
    sub = p[p["split"] == split]
    dates = sub["date"].unique()
    t = truth[truth["date"].isin(dates)]
    pos = set(zip(t["date"].to_numpy(), t["store_id"], t["sku_id"]))
    out = {}
    for det in detectors:
        alerts = rank_top_k(sub, det, k)
        cands = sub.loc[sub["candidate"], ["date", "store_id", "sku_id", f"score_{det}"]].rename(
            columns={f"score_{det}": "score"})
        m = metrics_from_alerts(alerts, t, cands, k)
        if by_band:
            hit = np.array([(d, s, k_) in pos for d, s, k_ in
                            zip(alerts["date"].to_numpy(), alerts["store_id"], alerts["sku_id"])])
            m["by_velocity_band"] = {
                band: {"alerts": int(len(ix)), "hit_rate": float(hit[ix].mean())}
                for band, ix in alerts.groupby("velocity_band").indices.items()}
        out[det] = m
    return out


def daily_precision(p: pd.DataFrame, truth: pd.DataFrame, detectors: list[str], k: int, split: str) -> pd.DataFrame:
    """Precision@K per day (mean over that day's store-days), one column per detector."""
    sub = p[p["split"] == split]
    pos = set(zip(truth["date"].to_numpy(), truth["store_id"], truth["sku_id"]))
    frames = []
    for det in detectors:
        a = rank_top_k(sub, det, k)
        a["hit"] = [(d, s, q) in pos for d, s, q in zip(a["date"].to_numpy(), a["store_id"], a["sku_id"])]
        g = a.groupby(["date", "store_id"])["hit"].mean().groupby("date").mean().rename(det)
        frames.append(g)
    return pd.concat(frames, axis=1).reset_index() if frames else pd.DataFrame()


def injected_truth(p_inj: pd.DataFrame) -> pd.DataFrame:
    t = p_inj.loc[p_inj["inj_label"] == 1, KEY].copy()
    t["store_id"] = t["store_id"].astype(str)
    t["sku_id"] = t["sku_id"].astype(str)
    return t


def comparison_table(results: dict, k: int) -> str:
    cols = [("precision_at_k_per_prediction_count", f"P@{k}"), ("precision_at_k_fixed_k", f"P@{k} (/{k})"),
            ("precision_at_k_ceiling", f"P@{k} ceiling"), ("recall_at_k", f"Recall@{k}"),
            ("event_recall", "Event recall"), ("event_recall_reachable", "Event recall (reachable)"),
            ("detection_delay_median_days", "Median delay (d)"), ("pr_auc_candidates", "PR-AUC")]
    lines = ["| Detector | " + " | ".join(c[1] for c in cols) + " |", "|---|" + "---:|" * len(cols)]
    for det, m in results.items():
        vals = []
        for key, _ in cols:
            v = m.get(key, float("nan"))
            vals.append("n/a" if v is None or (isinstance(v, float) and np.isnan(v)) else
                        (f"{v:.1f}" if "delay" in key else f"{v:.3f}"))
        lines.append(f"| {det} | " + " | ".join(vals) + " |")
    return "\n".join(lines)
