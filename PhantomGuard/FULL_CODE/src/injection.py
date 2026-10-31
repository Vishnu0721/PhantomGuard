"""Inject controlled phantom stock-out episodes for supervised training and development validation.

An injected episode on (store, sku, days a..b) sets observed sales to zero and freezes the recorded
stock at its pre-episode level, which is what a real phantom looks like in the data: nothing sells,
and because nothing sells the system's on-hand figure does not move. Missing sales stay missing.
Injected labels are the ONLY labels used for training. Hidden evaluation labels are never used.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .preprocessing import derive_stock_columns
from .utils import get_logger

log = get_logger()


def inject_episodes(
    panel: pd.DataFrame, cfg: dict, windows: dict[str, tuple[str, str]], seed: int | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """windows: {tag: (start_date, end_date)}; one episode per selected series per window."""
    tcfg = cfg["training"]
    rng = np.random.default_rng(tcfg["seed"] if seed is None else seed)
    p = panel.copy()
    first_window_end = min(pd.Timestamp(e) for _, e in windows.values())
    hist = p[(p["date"] <= first_window_end) & p["sales_observed"] & (p["opening_stock"] > 0)]
    rate = hist.groupby("series_id")["units_sold"].mean()
    pool = rate[rate >= float(tcfg["min_base_rate"])].index.to_numpy()
    n = min(
        int(round(tcfg["inject_series_fraction"] * p["series_id"].nunique())), int(tcfg["inject_max_series"]), len(pool)
    )
    chosen = np.sort(rng.choice(pool, size=n, replace=False)) if n else np.array([], int)

    dates = pd.DatetimeIndex(np.sort(p["date"].unique()))
    n_days = len(dates)
    row0 = p.groupby("series_id").indices  # series -> row positions (sorted by date)
    units = p["units_sold"].to_numpy(dtype=float).copy()
    on_hand = p["on_hand"].to_numpy(dtype=float).copy()
    label = np.zeros(len(p), dtype=np.int8)
    episode_id = np.full(len(p), -1, dtype=np.int32)
    episodes = []
    lmin, lmax = int(tcfg["episode_min_days"]), int(tcfg["episode_max_days"])
    for tag, (ws, we) in windows.items():
        a_min = dates.get_loc(pd.Timestamp(ws))
        a_max = dates.get_loc(pd.Timestamp(we))
        for s in chosen:
            length = int(rng.integers(lmin, lmax + 1))
            if a_max - a_min - length < 1:
                continue
            a = int(rng.integers(a_min + 1, a_max - length + 1))
            rows = row0[s][a : a + length]
            frozen = on_hand[row0[s][a - 1]]
            if not np.isfinite(frozen) or frozen < 1:
                continue
            obs = ~np.isnan(units[rows])
            units[rows[obs]] = 0.0
            on_hand[rows] = frozen
            label[rows] = 1
            eid = len(episodes)
            episode_id[rows] = eid
            episodes.append(
                {
                    "episode_id": eid,
                    "window": tag,
                    "series_id": int(s),
                    "store_id": str(p["store_id"].iat[rows[0]]),
                    "sku_id": str(p["sku_id"].iat[rows[0]]),
                    "start_date": dates[a],
                    "end_date": dates[min(a + length - 1, n_days - 1)],
                    "length": length,
                    "frozen_on_hand": frozen,
                }
            )
    p["units_sold"] = units
    p["on_hand"] = on_hand
    p["inventory_valid"] = p["inventory_valid"] | (label == 1)
    p["inj_label"] = label
    p["inj_episode"] = episode_id
    derive_stock_columns(p, cfg)
    ep = pd.DataFrame(episodes)
    log.info(
        "Injected %d episodes into %d series (%s)",
        len(ep),
        len(chosen),
        ", ".join(f"{t}: {int((ep['window'] == t).sum()) if len(ep) else 0}" for t in windows),
    )
    return p, ep
