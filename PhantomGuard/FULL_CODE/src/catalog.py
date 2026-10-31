"""Product catalogue and store network used by the SYNTHETIC generator.

Brand names are fictional. Pack sizes and MRPs are set per item so that names, sizes and prices are
consistent (e.g. "Godavari Dairy Toned Milk 500 ml", MRP 28), like a real retailer's item master.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# category -> (code, brands, items); item = (subcategory, item name, velocity tier, [(pack, MRP INR), ...])
CATALOG = {
    "Dairy": (
        "DAI",
        [
            "Godavari Dairy",
            "Nandan Farms",
            "Amrit Valley",
            "Krishna Milk",
            "Sahyadri Fresh",
            "Kaveri Gold",
            "Green Meadows",
        ],
        [
            ("Milk", "Toned Milk", "fast", [("500 ml", 28), ("1 L", 56)]),
            ("Milk", "Full Cream Milk", "fast", [("500 ml", 34), ("1 L", 68)]),
            ("Curd", "Fresh Curd", "fast", [("400 g", 35), ("1 kg", 80)]),
            ("Paneer", "Malai Paneer", "medium", [("200 g", 95), ("500 g", 225)]),
            ("Butter", "Salted Butter", "medium", [("100 g", 58), ("500 g", 285)]),
            ("Cheese", "Cheese Slices", "slow", [("200 g", 150)]),
            ("Ghee", "Pure Cow Ghee", "slow", [("500 ml", 330), ("1 L", 640)]),
            ("Dairy Drinks", "Spiced Buttermilk", "medium", [("200 ml", 15), ("500 ml", 30)]),
        ],
    ),
    "Bakery": (
        "BAK",
        ["Daily Bake", "Oven Gold", "Bake House", "Golden Crust", "Morning Star", "Breadsmith", "Crumbs & Co"],
        [
            ("Bread", "Sandwich Bread", "fast", [("400 g", 45), ("800 g", 80)]),
            ("Bread", "Brown Bread", "medium", [("400 g", 55)]),
            ("Bread", "Ladi Pav", "fast", [("6 pcs", 30)]),
            ("Rusk", "Elaichi Rusk", "medium", [("200 g", 40), ("600 g", 110)]),
            ("Cakes", "Plum Cake", "slow", [("300 g", 120)]),
            ("Buns", "Sweet Bun", "medium", [("4 pcs", 35)]),
        ],
    ),
    "Snacks": (
        "SNK",
        ["Masala Mile", "Chatpata Co", "Snackwell", "Golden Fry", "Crunch Club", "Desi Bites", "Tiffin Time"],
        [
            ("Chips", "Classic Salted Chips", "fast", [("52 g", 20), ("150 g", 50)]),
            ("Chips", "Magic Masala Chips", "fast", [("52 g", 20), ("150 g", 50)]),
            ("Namkeen", "Aloo Bhujia", "medium", [("200 g", 55), ("400 g", 105)]),
            ("Namkeen", "Navratan Mixture", "medium", [("200 g", 60), ("1 kg", 260)]),
            ("Biscuits", "Glucose Biscuits", "fast", [("250 g", 30), ("800 g", 90)]),
            ("Biscuits", "Chocolate Cream Biscuits", "medium", [("120 g", 30)]),
            ("Biscuits", "Digestive Biscuits", "slow", [("250 g", 75)]),
            ("Nuts", "Salted Peanuts", "slow", [("200 g", 60)]),
        ],
    ),
    "Beverages": (
        "BEV",
        ["Fizzup", "Sunfresh", "Chai Bagan", "AquaPure", "Kool Kraft", "Monsoon Estates", "Tropic Grove"],
        [
            ("Soft Drinks", "Cola", "fast", [("750 ml", 40), ("2 L", 95)]),
            ("Soft Drinks", "Lemon Soda", "medium", [("750 ml", 40)]),
            ("Juices", "Mango Drink", "fast", [("600 ml", 38), ("1.2 L", 70)]),
            ("Juices", "Mixed Fruit Juice", "slow", [("1 L", 120)]),
            ("Tea", "Premium Leaf Tea", "medium", [("250 g", 140), ("1 kg", 520)]),
            ("Coffee", "Instant Coffee", "slow", [("50 g", 180), ("100 g", 340)]),
            ("Water", "Packaged Drinking Water", "fast", [("1 L", 20), ("5 L", 75)]),
            ("Energy Drinks", "Energy Drink", "slow", [("250 ml", 125)]),
        ],
    ),
    "Personal Care": (
        "PCR",
        ["Herbal Glow", "Pure Leaf", "Clinix", "Silkline", "Vedanta Naturals", "Mintfresh", "Aura Care"],
        [
            ("Hair Care", "Anti-Dandruff Shampoo", "medium", [("180 ml", 190), ("340 ml", 350)]),
            ("Hair Care", "Coconut Hair Oil", "medium", [("200 ml", 110), ("500 ml", 250)]),
            ("Bath", "Sandal Bathing Soap", "fast", [("125 g", 48), ("4 x 100 g", 160)]),
            ("Oral Care", "Fluoride Toothpaste", "fast", [("150 g", 110), ("300 g", 205)]),
            ("Skin Care", "Neem Face Wash", "slow", [("100 ml", 160)]),
            ("Skin Care", "Moisturising Body Lotion", "slow", [("400 ml", 340)]),
            ("Deodorants", "Deodorant Spray", "slow", [("150 ml", 230)]),
        ],
    ),
    "Household": (
        "HHD",
        ["Brite", "Clean Max", "Shine Pro", "Fresh Home", "Sparkle", "Neatly", "Homeguard"],
        [
            ("Laundry", "Detergent Powder", "medium", [("1 kg", 130), ("4 kg", 480)]),
            ("Laundry", "Liquid Detergent", "slow", [("1 L", 230)]),
            ("Dishwash", "Dishwash Bar", "fast", [("200 g", 20), ("500 g", 45)]),
            ("Dishwash", "Dishwash Gel", "medium", [("500 ml", 115)]),
            ("Cleaners", "Floor Cleaner", "slow", [("1 L", 199)]),
            ("Cleaners", "Toilet Cleaner", "medium", [("500 ml", 99)]),
            ("Pooja Needs", "Agarbatti", "medium", [("100 sticks", 60)]),
            ("Paper", "Kitchen Towel", "slow", [("2 rolls", 120)]),
        ],
    ),
    "Staples": (
        "STP",
        ["Annapurna Gold", "Desi Harvest", "Kisan Choice", "Royal Grain", "Village Farm", "Swarna", "Pantry Pride"],
        [
            ("Atta & Flours", "Whole Wheat Atta", "fast", [("5 kg", 280), ("10 kg", 540)]),
            ("Rice", "Sona Masoori Rice", "fast", [("5 kg", 420), ("10 kg", 820)]),
            ("Rice", "Basmati Rice", "medium", [("1 kg", 160), ("5 kg", 760)]),
            ("Pulses", "Toor Dal", "fast", [("500 g", 88), ("1 kg", 170)]),
            ("Pulses", "Moong Dal", "medium", [("500 g", 75)]),
            ("Sugar & Salt", "Sugar", "fast", [("1 kg", 48), ("5 kg", 230)]),
            ("Sugar & Salt", "Iodised Salt", "medium", [("1 kg", 28)]),
            ("Edible Oils", "Refined Sunflower Oil", "fast", [("1 L", 165), ("5 L", 790)]),
        ],
    ),
    "Frozen": (
        "FRZ",
        ["Polar Fresh", "Snowpeak", "Frosty Farms", "Chill Bite", "Arctic Kitchen", "Igloo Foods", "Coolberry"],
        [
            ("Frozen Veg", "Green Peas", "medium", [("500 g", 110), ("1 kg", 200)]),
            ("Frozen Veg", "Sweet Corn", "slow", [("500 g", 120)]),
            ("Ice Cream", "Vanilla Ice Cream", "medium", [("700 ml", 180), ("1 L", 250)]),
            ("Ice Cream", "Chocolate Cone", "medium", [("110 ml", 40)]),
            ("Ready to Cook", "Malabar Paratha", "slow", [("5 pcs", 95)]),
            ("Ready to Cook", "Veg Nuggets", "slow", [("400 g", 175)]),
        ],
    ),
    "Fruits & Vegetables": (
        "FNV",
        ["Farm Fresh", "Green Basket", "Store Fresh"],
        [
            ("Vegetables", "Onion", "fast", [("1 kg", 40)]),
            ("Vegetables", "Tomato", "fast", [("1 kg", 35)]),
            ("Vegetables", "Potato", "fast", [("1 kg", 32)]),
            ("Fruits", "Banana Robusta", "fast", [("1 dozen", 60)]),
            ("Fruits", "Shimla Apple", "medium", [("1 kg", 180)]),
            ("Vegetables", "Lemon", "medium", [("250 g", 30)]),
            ("Vegetables", "Ginger", "medium", [("250 g", 40)]),
            ("Leafy Vegetables", "Spinach", "medium", [("1 bunch", 25)]),
        ],
    ),
    "Baby Care": (
        "BBY",
        ["Little Ones", "Tiny Care", "BabySoft", "Cuddles", "Mamma's Choice"],
        [
            ("Diapers", "Diaper Pants Medium", "medium", [("Pack of 40", 699), ("Pack of 76", 1199)]),
            ("Diapers", "Diaper Pants Large", "medium", [("Pack of 36", 699)]),
            ("Wipes", "Baby Wipes", "medium", [("72 pcs", 199)]),
            ("Baby Skin Care", "Baby Lotion", "slow", [("200 ml", 210)]),
            ("Baby Skin Care", "Baby Powder", "slow", [("200 g", 180)]),
            ("Baby Food", "Baby Cereal", "slow", [("300 g", 290)]),
        ],
    ),
}

# (city code, city, locality, state, city tier, format)
STORES = [
    ("HYD", "Hyderabad", "Banjara Hills", "Telangana", 1, "Hypermarket"),
    ("HYD", "Hyderabad", "Kukatpally", "Telangana", 1, "Supermarket"),
    ("BLR", "Bengaluru", "Indiranagar", "Karnataka", 1, "Supermarket"),
    ("CHN", "Chennai", "Anna Nagar", "Tamil Nadu", 1, "Hypermarket"),
    ("VJA", "Vijayawada", "Benz Circle", "Andhra Pradesh", 2, "Neighbourhood"),
    ("HYD", "Hyderabad", "Gachibowli", "Telangana", 1, "Neighbourhood"),
    ("BLR", "Bengaluru", "Whitefield", "Karnataka", 1, "Hypermarket"),
    ("PNQ", "Pune", "Kothrud", "Maharashtra", 1, "Supermarket"),
    ("CHN", "Chennai", "Velachery", "Tamil Nadu", 1, "Supermarket"),
    ("WGL", "Warangal", "Hanamkonda", "Telangana", 3, "Neighbourhood"),
    ("MYS", "Mysuru", "Kuvempunagar", "Karnataka", 2, "Supermarket"),
    ("CBE", "Coimbatore", "RS Puram", "Tamil Nadu", 2, "Supermarket"),
    ("VSK", "Visakhapatnam", "MVP Colony", "Andhra Pradesh", 2, "Hypermarket"),
    ("PNQ", "Pune", "Baner", "Maharashtra", 1, "Neighbourhood"),
    ("HYD", "Hyderabad", "Dilsukhnagar", "Telangana", 1, "Supermarket"),
    ("BLR", "Bengaluru", "Jayanagar", "Karnataka", 1, "Neighbourhood"),
    ("NLR", "Nellore", "Magunta Layout", "Andhra Pradesh", 3, "Neighbourhood"),
    ("GNT", "Guntur", "Brodipet", "Andhra Pradesh", 3, "Supermarket"),
    ("CHN", "Chennai", "T Nagar", "Tamil Nadu", 1, "Neighbourhood"),
    ("MDU", "Madurai", "KK Nagar", "Tamil Nadu", 2, "Supermarket"),
    ("HYD", "Hyderabad", "Secunderabad", "Telangana", 1, "Hypermarket"),
    ("BLR", "Bengaluru", "HSR Layout", "Karnataka", 1, "Supermarket"),
    ("TPT", "Tirupati", "Tilak Road", "Andhra Pradesh", 3, "Neighbourhood"),
    ("COK", "Kochi", "Edappally", "Kerala", 2, "Hypermarket"),
    ("MLR", "Mangaluru", "Kadri", "Karnataka", 3, "Neighbourhood"),
]
SIZE_SQFT = {"Hypermarket": (40000, 80000), "Supermarket": (12000, 30000), "Neighbourhood": (3000, 9000)}
# share of the catalogue carried by each format (fast movers are always carried)
RANGE_SHARE = {"Hypermarket": 1.0, "Supermarket": 0.88, "Neighbourhood": 0.70}
TIER_RATE = {"fast": (4.0, 12.0), "medium": (0.8, 3.5), "slow": (0.15, 0.9)}


def _ean13(rng) -> str:
    body = "890" + "".join(str(d) for d in rng.integers(0, 10, 9))
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body))
    return body + str((10 - total % 10) % 10)


def make_products(rng, n_skus: int) -> tuple[pd.DataFrame, np.ndarray]:
    pool = []
    for cat, (code, brands, items) in CATALOG.items():
        for sub, item, tier, packs in items:
            for b in brands:
                for k, (pack, mrp) in enumerate(packs):
                    pool.append((cat, code, sub, b, item, tier, pack, mrp, k))
    order = rng.permutation(len(pool))
    chosen = [pool[i] for i in order[:n_skus]]
    while len(chosen) < n_skus:  # catalogue exhausted: add value packs
        c = pool[order[len(chosen) % len(pool)]]
        chosen.append(c[:6] + (f"Value Pack {c[6]}", round(c[7] * 0.95), c[8] + 1))
    chosen.sort(key=lambda c: (list(CATALOG).index(c[0]), c[2], c[4], c[3], c[8]))
    seq: dict[str, int] = {}
    rows, rates = [], []
    for cat, code, sub, brand, item, tier, pack, mrp, k in chosen:
        seq[code] = seq.get(code, 0) + 1
        lo, hi = TIER_RATE[tier]
        rate = rng.uniform(lo, hi) * (1.0 if k == 0 else 0.5) * rng.lognormal(0, 0.35)
        rows.append(
            {
                "sku_id": f"{code}{seq[code]:04d}",
                "barcode": _ean13(rng),
                "product_name": f"{brand} {item} {pack}",
                "brand": brand,
                "category": cat,
                "subcategory": sub,
                "pack_size": pack,
                "mrp": float(mrp),
                "unit_price": float(round(mrp * rng.choice([1.0, 1.0, 0.97, 0.95, 0.92, 0.90]))),
                "velocity_class": tier,
            }
        )
        rates.append(rate)
    return pd.DataFrame(rows), np.array(rates)


def make_stores(rng, n_stores: int) -> tuple[pd.DataFrame, np.ndarray]:
    rows = []
    for j in range(n_stores):
        code, city, loc, state, tier, fmt = STORES[j % len(STORES)]
        lo, hi = SIZE_SQFT[fmt]
        rows.append(
            {
                "store_id": f"{code}{101 + j:03d}",
                "store_name": loc,
                "city": city,
                "state": state,
                "city_tier": int(tier),
                "format": fmt,
                "size_sqft": int(rng.integers(lo, hi) // 100 * 100),
            }
        )
    df = pd.DataFrame(rows)
    factor = (df["size_sqft"] / df["size_sqft"].median()) ** 0.4 * np.where(df["city_tier"] == 1, 1.15, 1.0)
    return df, factor.to_numpy()


def ranged_mask(rng, products: pd.DataFrame, stores: pd.DataFrame) -> np.ndarray:
    """(n_stores, n_skus) boolean: whether each store carries each SKU."""
    fast = (products["velocity_class"] == "fast").to_numpy()
    out = np.zeros((len(stores), len(products)), dtype=bool)
    for j, fmt in enumerate(stores["format"]):
        out[j] = fast | (rng.random(len(products)) < RANGE_SHARE[fmt])
    return out
