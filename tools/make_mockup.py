"""Renders an illustrative ShelfTruth dashboard mockup (mock data) for the demo slide."""
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
plt.rcParams["font.family"] = "Times New Roman"
import numpy as np
from matplotlib.patches import FancyBboxPatch

NAVY, BLUE, DARK, RED, GREEN, ORANGE = "#1F4788", "#00A4EF", "#2D2D2D", "#E74C3C", "#2E9E5B", "#F39C12"

out = sys.argv[1]
rng = np.random.default_rng(7)

fig = plt.figure(figsize=(12.8, 5.9), dpi=150)
fig.patch.set_facecolor("white")

fig.add_artist(FancyBboxPatch((0, 0.92), 1, 0.08, boxstyle="square,pad=0", transform=fig.transFigure,
                              facecolor=NAVY, edgecolor="none"))
fig.text(0.015, 0.955, "ShelfTruth  |  Store 07 - Andheri (Large, Tier 1)  |  Go-check list for 11 Oct 2026",
         color="white", fontsize=15, fontweight="bold", va="center")
fig.text(0.985, 0.955, "Budget: 20 / 20 checks", color="white", fontsize=12, va="center", ha="right")

# Left: ranked list
axl = fig.add_axes([0.01, 0.03, 0.42, 0.86])
axl.axis("off")
rows = [
    ("1", "Dettol Liquid 500ml", "94%", "Phantom", RED, "0 sold 6 days (normally ~4/day); 23 stores selling"),
    ("2", "Colgate MaxFresh 150g", "91%", "Phantom", RED, "Stock frozen at 6, no delivery 12 days"),
    ("3", "Parachute Oil 300ml", "88%", "Misplaced", ORANGE, "Sales fell 5/day to 1/day suddenly"),
    ("4", "Maggi Noodles 4-pack", "86%", "Phantom", RED, "0 sold 3 days; normally 9/day"),
    ("5", "Surf Excel 1kg", "83%", "Phantom", RED, "Repeat pattern: stops at 4 units"),
    ("6", "Himalaya Face Wash", "79%", "Misplaced", ORANGE, "Trickle sales, other stores normal"),
    ("7", "Bru Coffee 100g", "74%", "Delisted", "#7F8C8D", "Falling in all 25 stores"),
    ("8", "Dove Soap 3-pack", "71%", "Phantom", RED, "0 sold 6 days; normally 2/day"),
]
for x, label in [(0.0, "#"), (0.04, "SKU  /  reason"), (0.60, "Conf."), (0.74, "Type")]:
    axl.text(x, 0.985, label, fontsize=10.5, fontweight="bold", color=NAVY, va="top")
y = 0.9
for i, (rk, sku, conf, typ, col, why) in enumerate(rows):
    if i == 0:
        axl.add_patch(FancyBboxPatch((-0.01, y - 0.075), 1.02, 0.1, boxstyle="round,pad=0.005",
                                     facecolor="#E8F4FD", edgecolor=BLUE, lw=1.5))
    axl.text(0.0, y, f"{rk}    {sku}", fontsize=10, color=DARK, va="center")
    axl.text(0.60, y, conf, fontsize=10, fontweight="bold", color=DARK, va="center")
    axl.add_patch(FancyBboxPatch((0.70, y - 0.025), 0.17, 0.05, boxstyle="round,pad=0.005",
                                 facecolor=col, edgecolor="none"))
    axl.text(0.785, y, typ, fontsize=8.5, color="white", ha="center", va="center", fontweight="bold")
    axl.text(0.04, y - 0.045, why, fontsize=8.3, color="#555555", va="center", style="italic")
    y -= 0.112

# Right: sales vs stock chart for the selected SKU
axr = fig.add_axes([0.49, 0.18, 0.45, 0.63])
days = np.arange(60)
weekday = 1 + 0.35 * (days % 7 >= 5)
expected = 4.0 * weekday
promo = (days >= 50) & (days <= 53)
expected = expected * np.where(promo, 1.6, 1.0)
sales = rng.poisson(expected).astype(float)
onset = 54
sales[onset:] = 0
axr.fill_between(days, np.maximum(expected - 2 * np.sqrt(expected), 0), expected + 2 * np.sqrt(expected),
                 color=BLUE, alpha=0.15, label="Expected sales (normal range)")
axr.bar(days, sales, color=NAVY, width=0.75, label="Actual daily sales")
axr.axvspan(onset - 0.5, 59.5, color=RED, alpha=0.12)
axr.text(56.9, 14.6, "Silent", color=RED, ha="center", fontsize=9, fontweight="bold")
axr.axvspan(49.5, 53.5, color=GREEN, alpha=0.10)
axr.text(51.5, 14.6, "Promo", color=GREEN, ha="center", fontsize=9, fontweight="bold")
axr.set_ylabel("Units sold / day", color=NAVY)
axr.set_ylim(0, 16)
axr.set_xlim(-0.5, 59.5)
axr.set_xticks([0, 14, 28, 42, 56])
axr.set_xticklabels(["12 Aug", "26 Aug", "9 Sep", "23 Sep", "7 Oct"])
axr.spines[["top"]].set_visible(False)

ax2 = axr.twinx()
stock = np.zeros(60)
level = 40.0
for d in days:
    if d < onset:
        if level <= 12:
            level += 36
        level -= sales[d]
    stock[d] = level
frozen = int(stock[onset - 1])
ax2.step(days, stock, where="mid", color=ORANGE, lw=2.5, label="System stock (record)")
ax2.step(days[onset - 1:], np.zeros(60 - onset + 1), where="mid", color=RED, lw=2.4, ls="--",
         label="Estimated real stock")
ax2.set_ylabel("Units in stock", color=ORANGE)
ax2.set_ylim(-2, 80)
ax2.spines[["top"]].set_visible(False)

h1, l1 = axr.get_legend_handles_labels()
h2, l2 = ax2.get_legend_handles_labels()
axr.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8.5, ncol=2, frameon=False,
           bbox_to_anchor=(0, 1.0))
fig.text(0.49, 0.865, "Dettol Liquid 500ml - why this alert?", fontsize=12.5, fontweight="bold", color=NAVY)
fig.text(0.49, 0.03, f"System says {frozen} units, but 0 sold for 6 days (expected ~4/day, <0.1% chance).\n"
         f"Suggested fix: set stock {frozen} -> 0 and reorder.", fontsize=9.5, color=DARK)
fig.text(0.49, 0.835, "Clues fired:  Zero-run surprise  |  Peers selling  |  Change day 6 Oct  |  "
         "Stock frozen", fontsize=9, color=GREEN)

fig.savefig(out, dpi=150)


