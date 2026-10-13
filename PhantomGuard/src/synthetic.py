"""SYNTHETIC retail data generator for local development.

Every file written here is synthetic: rows carry is_synthetic=1, label files are suffixed
_SYNTHETIC and DATASET_INFO.json documents the generator. Nothing produced here is a real
result and it must never be reported as official challenge performance.

Simulation (per SKU-store series, one step per day):
  * true shelf stock (T) and recorded stock (R) start equal;
  * demand ~ Negative Binomial with weekday, seasonality, festival, holiday and promotion effects;
  * sales = min(demand, T) (reduced when an item is misplaced, zero on store-closure days);
  * replenishment orders are triggered by the RECORDED stock (R <= reorder point), lead time 2 days;
  * unrecorded shrinkage (theft / damage / drift) and receiving errors make T fall below R;
  * periodic cycle counts reset R to T.
A phantom stock-out (label) is an end-of-day state with T == 0 and R > 0. Because orders are driven
by R, a phantom can persist for weeks: the system never reorders and nothing sells.
Distractors that look similar but are NOT phantoms: slow movers, misplaced items, delisted SKUs,
store closures, promotion ends.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pandas as pd

CATEGORIES = {
    # name: (price range INR, weekend uplift, seasonal amplitude, seasonal peak day-of-year, festive uplift)
    "Dairy": ((30, 250), 1.10, 0.05, 150, 1.10),
    "Bakery": ((25, 180), 1.15, 0.05, 330, 1.15),
    "Snacks": ((10, 200), 1.30, 0.08, 300, 1.60),
    "Beverages": ((20, 220), 1.25, 0.30, 130, 1.25),
    "Personal Care": ((40, 600), 1.05, 0.03, 100, 1.20),
    "Household": ((35, 500), 1.10, 0.03, 290, 1.50),
    "Staples": ((40, 900), 1.10, 0.04, 290, 1.30),
    "Frozen": ((60, 450), 1.20, 0.25, 140, 1.10),
    "Fruits & Veg": ((15, 200), 1.15, 0.10, 200, 1.15),
    "Baby Care": ((90, 900), 1.00, 0.02, 100, 1.05),
}
ITEMS = {
    "Dairy": ["Toned Milk", "Curd", "Paneer", "Butter", "Cheese Slices", "Ghee", "Lassi", "Buttermilk"],
    "Bakery": ["Brown Bread", "White Bread", "Rusk", "Pav", "Cake Slice", "Cookies", "Bun", "Muffin"],
    "Snacks": ["Potato Chips", "Namkeen Mix", "Bhujia", "Nachos", "Peanuts", "Popcorn", "Biscuits", "Wafers"],
    "Beverages": ["Cola", "Mango Drink", "Lemon Soda", "Green Tea", "Coffee", "Energy Drink", "Juice", "Water"],
    "Personal Care": ["Shampoo", "Soap Bar", "Toothpaste", "Face Wash", "Hair Oil", "Deodorant", "Lotion"],
    "Household": ["Detergent", "Dishwash Gel", "Floor Cleaner", "Toilet Cleaner", "Agarbatti", "Tissue Roll"],
    "Staples": ["Basmati Rice", "Atta", "Toor Dal", "Sugar", "Salt", "Sunflower Oil", "Poha", "Besan"],
    "Frozen": ["Frozen Peas", "Ice Cream Tub", "Frozen Paratha", "Veg Nuggets", "Kulfi", "Frozen Corn"],
    "Fruits & Veg": ["Onion", "Tomato", "Banana", "Apple", "Potato", "Lemon", "Ginger", "Spinach"],
    "Baby Care": ["Diapers", "Baby Wipes", "Baby Lotion", "Baby Powder", "Cereal Mix"],
}
BRANDS = ["Sunrise", "Nandini", "GoodDay", "Fresho", "Vedic", "Orchid", "Kesar", "Bluebell", "Tara", "Aarogya"]
SIZES = ["100g", "200g", "250g", "500g", "1kg", "1L", "500ml", "Pack of 4", "Family Pack"]
CITIES = [("Hyderabad", 1), ("Bengaluru", 1), ("Chennai", 1), ("Pune", 1), ("Vijayawada", 2),
          ("Warangal", 3), ("Nellore", 3), ("Mysuru", 2), ("Coimbatore", 2), ("Guntur", 3)]
FORMATS = ["Hypermarket", "Supermarket", "Neighbourhood"]

HOLIDAYS = {
    "2025-01-01": "New Year", "2025-01-14": "Sankranti", "2025-01-26": "Republic Day",
    "2025-03-14": "Holi", "2025-03-31": "Eid al-Fitr", "2025-04-14": "Ambedkar Jayanti",
    "2025-04-18": "Good Friday", "2025-08-15": "Independence Day", "2025-08-27": "Ganesh Chaturthi",
    "2025-10-02": "Dussehra / Gandhi Jayanti", "2025-10-20": "Diwali", "2025-10-21": "Diwali (Day 2)",
    "2025-12-25": "Christmas", "2026-01-01": "New Year", "2026-01-14": "Sankranti",
    "2026-01-26": "Republic Day", "2026-03-04": "Holi", "2026-03-20": "Eid al-Fitr",
    "2026-04-03": "Good Friday", "2026-04-14": "Ambedkar Jayanti",
}
FESTIVE_WINDOWS = [("2025-10-08", "2025-10-22"), ("2026-01-10", "2026-01-15")]


@dataclass
class SyntheticSpec:
    n_skus: int = 100
    n_stores: int = 5
    start: str = "2025-01-01"
    end: str = "2026-06-30"
    seed: int = 7
    nb_dispersion: float = 3.0
    shrink_event_prob: float = 0.0006     # per series-day: unrecorded loss (theft / damage)
    drift_prob: float = 0.0015            # per series-day: single unrecorded unit lost
    receiving_error_prob: float = 0.012   # per delivery: recorded but not physically received
    cycle_count_days: tuple = (30, 70)    # mean days between counts, per store
    misplaced_prob: float = 0.0008
    delist_fraction: float = 0.03
    closure_days_per_store: int = 3
    missing_sales_frac: float = 0.003
    duplicate_frac: float = 0.001
    negative_inventory_frac: float = 0.0002
    lead_time: int = 2


def _velocity_rates(rng, n):
    cls = rng.choice(["fast", "medium", "slow"], size=n, p=[0.15, 0.35, 0.50])
    rate = np.where(cls == "fast", rng.uniform(3.0, 12.0, n),
                    np.where(cls == "medium", rng.uniform(0.6, 3.0, n), rng.uniform(0.04, 0.6, n)))
    return cls, rate


def make_products(rng, n_skus):
    cats = list(CATEGORIES)
    category = rng.choice(cats, size=n_skus)
    cls, rate = _velocity_rates(rng, n_skus)
    rows = []
    for i in range(n_skus):
        c = category[i]
        lo, hi = CATEGORIES[c][0]
        rows.append({
            "sku_id": f"SKU{i + 1:04d}",
            "product_name": f"{rng.choice(BRANDS)} {rng.choice(ITEMS[c])} {rng.choice(SIZES)}",
            "category": c,
            "unit_price": round(float(np.exp(rng.uniform(np.log(lo), np.log(hi)))), 0),
            "velocity_class": cls[i],
        })
    return pd.DataFrame(rows), rate


def make_stores(rng, n_stores):
    rows = []
    for j in range(n_stores):
        city, tier = CITIES[j % len(CITIES)]
        fmt = rng.choice(FORMATS, p=[0.25, 0.5, 0.25])
        size = {"Hypermarket": rng.integers(40000, 80000), "Supermarket": rng.integers(12000, 30000),
                "Neighbourhood": rng.integers(3000, 9000)}[fmt]
        rows.append({"store_id": f"ST{j + 1:03d}", "size_sqft": int(size), "format": fmt,
                     "city_tier": int(tier), "city": city})
    df = pd.DataFrame(rows)
    factor = (df["size_sqft"] / df["size_sqft"].median()) ** 0.4 * np.where(df["city_tier"] == 1, 1.15, 1.0)
    return df, factor.to_numpy()


def make_promotions(rng, products, stores, dates):
    rows = []
    n_days = len(dates)
    for sku in products["sku_id"]:
        day = int(rng.integers(0, 60))
        while day < n_days:
            length = int(rng.integers(3, 11))
            discount = float(rng.choice([0.10, 0.15, 0.20, 0.25, 0.30, 0.40]))
            if rng.random() < 0.6:
                promo_stores = list(stores["store_id"])
            else:
                k = int(rng.integers(1, min(3, len(stores)) + 1))
                promo_stores = list(rng.choice(stores["store_id"], size=k, replace=False))
            end = min(day + length - 1, n_days - 1)
            for st in promo_stores:
                rows.append({"sku_id": sku, "store_id": st, "start_date": dates[day].strftime("%Y-%m-%d"),
                             "end_date": dates[end].strftime("%Y-%m-%d"), "discount_pct": discount})
            day += length + int(rng.integers(35, 110))
    return pd.DataFrame(rows)


def generate(spec: SyntheticSpec, out_dir: Path, verbose: bool = True) -> dict:
    rng = np.random.default_rng(spec.seed)
    dates = pd.date_range(spec.start, spec.end, freq="D")
    D = len(dates)
    products, sku_rate = make_products(rng, spec.n_skus)
    stores, store_factor = make_stores(rng, spec.n_stores)
    P, St = len(products), len(stores)
    S = P * St
    # series index s = store_index * P + sku_index
    sku_idx = np.tile(np.arange(P), St)
    store_idx = np.repeat(np.arange(St), P)
    base = sku_rate[sku_idx] * store_factor[store_idx] * rng.lognormal(0.0, 0.35, S)
    cat_of_sku = products["category"].to_numpy()
    cat_series = cat_of_sku[sku_idx]

    # ---- demand multipliers (series x day) built per category for memory efficiency ----
    dow = dates.dayofweek.to_numpy()
    doy = dates.dayofyear.to_numpy()
    hol_set = {pd.Timestamp(d) for d in HOLIDAYS}
    is_hol = np.array([d in hol_set for d in dates])
    pre_hol = np.roll(is_hol, -1) & ~is_hol
    festive = np.zeros(D, dtype=bool)
    for a, b in FESTIVE_WINDOWS:
        festive |= (dates >= a) & (dates <= b)
    trend = 1.0 + 0.06 * (np.arange(D) / D)

    cat_mult = {}
    for c, (_, wkend, amp, peak, fest) in CATEGORIES.items():
        wk = np.where(dow >= 5, wkend, 1.0) * np.where(dow == 4, 1.05, 1.0)
        season = 1.0 + amp * np.cos(2 * np.pi * (doy - peak) / 365.25)
        hol = np.where(is_hol, 1.25, 1.0) * np.where(pre_hol, 1.15, 1.0)
        cat_mult[c] = wk * season * hol * np.where(festive, fest, 1.0) * trend

    promos = make_promotions(rng, products, stores, dates)
    promo_disc = np.zeros((S, D), dtype=np.float32)
    sku_pos = {s: i for i, s in enumerate(products["sku_id"])}
    store_pos = {s: j for j, s in enumerate(stores["store_id"])}
    for r in promos.itertuples(index=False):
        s = store_pos[r.store_id] * P + sku_pos[r.sku_id]
        a = dates.get_loc(pd.Timestamp(r.start_date))
        b = dates.get_loc(pd.Timestamp(r.end_date))
        promo_disc[s, a:b + 1] = r.discount_pct
    promo_mult = 1.0 + 4.0 * promo_disc
    # post-promotion dip (pantry loading)
    post = np.zeros_like(promo_disc)
    ended = (promo_disc[:, :-1] > 0) & (promo_disc[:, 1:] == 0)
    for lag in range(1, 5):
        post[:, lag:] = np.maximum(post[:, lag:], ended[:, : D - lag].astype(np.float32))
    promo_mult = promo_mult * np.where(post > 0, 0.8, 1.0)

    # delisting (chain-wide, demand fades and replenishment stops)
    events = []
    delist_day = np.full(P, D + 10)
    n_delist = max(1, int(round(spec.delist_fraction * P)))
    lo_d, hi_d = int(0.45 * D), int(0.88 * D)
    for p in rng.choice(P, size=n_delist, replace=False):
        delist_day[p] = int(rng.integers(lo_d, hi_d))
        events.append({"cause": "delisting", "store_id": "ALL", "sku_id": products.sku_id[p],
                       "start_date": dates[delist_day[p]].strftime("%Y-%m-%d"), "end_date": spec.end,
                       "is_phantom_cause": 0})
    day_idx = np.arange(D)
    fade = np.clip(1.0 - (day_idx[None, :] - delist_day[:, None]) / 14.0, 0.03, 1.0)
    fade = np.where(day_idx[None, :] >= delist_day[:, None], fade, 1.0)

    # store closures
    closed = np.zeros((St, D), dtype=bool)
    for j in range(St):
        for d in rng.choice(np.arange(30, D - 5), size=spec.closure_days_per_store, replace=False):
            length = int(rng.integers(1, 3))
            closed[j, d:d + length] = True
            events.append({"cause": "store_closure", "store_id": stores.store_id[j], "sku_id": "ALL",
                           "start_date": dates[d].strftime("%Y-%m-%d"),
                           "end_date": dates[min(d + length - 1, D - 1)].strftime("%Y-%m-%d"),
                           "is_phantom_cause": 0})

    # ---- inventory policy ----
    rop = np.ceil(base * (spec.lead_time + 2) + 1.5 * np.sqrt(base * (spec.lead_time + 2))).astype(int) + 1
    out_level = rop + np.ceil(base * 7).astype(int) + 2
    T = out_level.copy()
    R = out_level.copy()
    pending_qty = np.zeros(S, dtype=int)
    pending_true = np.zeros(S, dtype=int)
    arrival = np.full(S, -1)
    cc_mean = rng.uniform(*spec.cycle_count_days, St)[store_idx]
    misplaced_until = np.full(S, -1)

    sales = np.zeros((S, D), dtype=np.int32)
    rec = np.zeros((S, D), dtype=np.int32)
    phantom = np.zeros((S, D), dtype=bool)
    receipts = np.zeros((S, D), dtype=np.int32)
    cause_now = np.full(S, "", dtype=object)
    start_cause: dict[tuple[int, int], str] = {}
    r = spec.nb_dispersion

    for d in range(D):
        # deliveries at start of day
        arr = arrival == d
        if arr.any():
            cause_now[arr & (pending_true < pending_qty)] = "receiving_error"
            T[arr] += pending_true[arr]
            R[arr] += pending_qty[arr]
            receipts[arr, d] = pending_qty[arr]
            pending_qty[arr] = 0
            pending_true[arr] = 0
            arrival[arr] = -1

        # unrecorded losses
        shock = rng.random(S) < spec.shrink_event_prob
        if shock.any():
            frac = np.where(rng.random(S) < 0.55, 1.0, rng.uniform(0.3, 0.9, S))
            loss = np.ceil(T * frac).astype(int)
            hit = shock & (T > 0)
            T = np.where(hit, T - loss, T)
            cause_now[hit] = np.where(frac[hit] >= 1.0, "theft_or_damage", "partial_shrinkage")
        drift = (rng.random(S) < spec.drift_prob) & (T > 0)
        T = T - drift.astype(int)
        cause_now[drift & (cause_now == "")] = "unrecorded_drift"

        # misplaced items
        new_mis = (rng.random(S) < spec.misplaced_prob) & (misplaced_until < d) & (T > 0)
        if new_mis.any():
            dur = rng.integers(3, 15, S)
            misplaced_until = np.where(new_mis, d + dur, misplaced_until)
            for s in np.flatnonzero(new_mis):
                events.append({"cause": "misplaced", "store_id": stores.store_id[store_idx[s]],
                               "sku_id": products.sku_id[sku_idx[s]],
                               "start_date": dates[d].strftime("%Y-%m-%d"),
                               "end_date": dates[min(d + dur[s] - 1, D - 1)].strftime("%Y-%m-%d"),
                               "is_phantom_cause": 0})

        # demand and sales
        mult = np.empty(S)
        for c, m in cat_mult.items():
            mult[cat_series == c] = m[d]
        mu = base * mult * promo_mult[:, d] * fade[sku_idx, d]
        mu = np.where(closed[store_idx, d], 0.0, mu)
        demand = np.where(mu > 0, rng.negative_binomial(r, r / (r + np.maximum(mu, 1e-9))), 0)
        sold = np.minimum(demand, T)
        mis = misplaced_until >= d
        if mis.any():
            sold = np.where(mis, rng.binomial(sold, 0.1), sold)
        T -= sold
        R -= sold
        sales[:, d] = sold

        # cycle counts reset the record to the truth
        count = rng.random(S) < 1.0 / cc_mean
        R = np.where(count, T, R)
        cause_now[count] = ""

        # replenishment driven by the recorded stock (stops after delisting)
        active = d < delist_day[sku_idx]
        need = (R <= rop) & (arrival < 0) & active
        if need.any():
            q = np.maximum(out_level - R, 1)
            short = rng.random(S) < spec.receiving_error_prob
            true_q = np.where(short, np.floor(q * rng.uniform(0.0, 0.5, S)).astype(int), q)
            pending_qty = np.where(need, q, pending_qty)
            pending_true = np.where(need, true_q, pending_true)
            arrival = np.where(need, d + spec.lead_time, arrival)

        rec[:, d] = R
        phantom[:, d] = (T == 0) & (R > 0)
        new_ph = phantom[:, d] & (~phantom[:, d - 1] if d > 0 else True)
        for s in np.flatnonzero(new_ph):
            start_cause[(s, d)] = cause_now[s] or "unknown"
        cause_now[(R == T)] = ""

    # ---- phantom episodes for the synthetic event log ----
    starts = phantom & ~np.concatenate([np.zeros((S, 1), bool), phantom[:, :-1]], axis=1)
    ends = phantom & ~np.concatenate([phantom[:, 1:], np.zeros((S, 1), bool)], axis=1)
    for s, a in zip(*np.nonzero(starts)):
        b = a + int(np.argmax(ends[s, a:]))
        events.append({"cause": "phantom_episode", "store_id": stores.store_id[store_idx[s]],
                       "sku_id": products.sku_id[sku_idx[s]], "start_date": dates[a].strftime("%Y-%m-%d"),
                       "end_date": dates[b].strftime("%Y-%m-%d"), "is_phantom_cause": 1,
                       "root_cause": start_cause.get((s, a), "unknown")})

    # ---- assemble long tables ----
    date_str = np.array([d.strftime("%Y-%m-%d") for d in dates])
    store_ids = stores["store_id"].to_numpy()[store_idx]
    sku_ids = products["sku_id"].to_numpy()[sku_idx]
    long_date = np.tile(date_str, S)
    long_store = np.repeat(store_ids, D)
    long_sku = np.repeat(sku_ids, D)
    sales_df = pd.DataFrame({"date": long_date, "store_id": long_store, "sku_id": long_sku,
                             "units_sold": sales.ravel()})
    inv_df = pd.DataFrame({"date": long_date, "store_id": long_store, "sku_id": long_sku,
                           "on_hand_eod": rec.ravel()})
    labels_df = pd.DataFrame({"date": long_date, "store_id": long_store, "sku_id": long_sku,
                              "is_phantom": phantom.ravel().astype(np.int8)})
    labels_df = labels_df[labels_df["is_phantom"] == 1].reset_index(drop=True)

    # ---- realistic data-quality issues (output only; simulation unaffected) ----
    n = len(sales_df)
    miss = rng.random(n) < spec.missing_sales_frac
    sales_out = sales_df[~miss]
    dup_idx = rng.choice(np.flatnonzero(~miss), size=int(spec.duplicate_frac * n), replace=False)
    sales_out = pd.concat([sales_out, sales_df.iloc[dup_idx]], ignore_index=True)
    sales_out = sales_out.sort_values(["store_id", "sku_id", "date"], kind="stable").reset_index(drop=True)
    neg = rng.random(n) < spec.negative_inventory_frac
    inv_df["on_hand_eod"] = inv_df["on_hand_eod"].astype(np.int64)
    inv_df.loc[neg, "on_hand_eod"] = -rng.integers(1, 5, int(neg.sum())).astype(np.int64)

    holidays_df = pd.DataFrame([{"date": k, "holiday_name": v} for k, v in HOLIDAYS.items()])
    events_df = pd.DataFrame(events)

    for df in (sales_out, inv_df, promos, holidays_df, stores, products, labels_df, events_df):
        df["is_synthetic"] = 1

    out_dir = Path(out_dir)
    (out_dir / "labels").mkdir(parents=True, exist_ok=True)
    sales_out.to_csv(out_dir / "sales.csv", index=False)
    inv_df.to_csv(out_dir / "inventory.csv", index=False)
    promos.to_csv(out_dir / "promotions.csv", index=False)
    holidays_df.to_csv(out_dir / "holidays.csv", index=False)
    stores.to_csv(out_dir / "stores.csv", index=False)
    products.drop(columns=["velocity_class"]).to_csv(out_dir / "products.csv", index=False)
    labels_df.to_csv(out_dir / "labels" / "ground_truth_SYNTHETIC.csv", index=False)
    events_df.to_csv(out_dir / "labels" / "events_SYNTHETIC.csv", index=False)

    info = {
        "WARNING": "SYNTHETIC DATA generated for local development. Not real retail data. "
                   "Scores computed on it are synthetic benchmarks, not official challenge results.",
        "generator": "src/synthetic.py",
        "spec": asdict(spec),
        "rows_sales_written": int(len(sales_out)),
        "rows_inventory": int(len(inv_df)),
        "series": int(S),
        "days": int(D),
        "phantom_row_rate": float(phantom.mean()),
        "phantom_episodes": int(starts.sum()),
        "missing_sales_rows": int(miss.sum()),
        "duplicate_sales_rows": int(len(dup_idx)),
        "negative_inventory_rows": int(neg.sum()),
        "label_definition": "is_phantom = 1 when simulated true shelf stock is 0 and recorded on-hand > 0 at end of day",
    }
    (out_dir / "DATASET_INFO.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    if verbose:
        print(json.dumps({k: v for k, v in info.items() if k != "spec"}, indent=2))
    return info
