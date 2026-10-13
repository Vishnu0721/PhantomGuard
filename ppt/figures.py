"""Generates the illustrative visuals used in the Round 1 deck."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch, Rectangle

OUT = Path(__file__).parent / "assets"
OUT.mkdir(exist_ok=True)

NAVY = "#1F4788"
CYAN = "#00A4EF"
DARK = "#2D2D2D"
RED = "#E5383B"
ORANGE = "#F39C12"
GREEN = "#2BA84A"
GREY = "#9AA5B1"
LIGHT = "#F5F5F5"

plt.rcParams.update({
    "font.family": ["Calibri", "Segoe UI Symbol"],
    "font.size": 11,
    "axes.edgecolor": "#C9CED6",
    "axes.labelcolor": DARK,
    "xtick.color": DARK,
    "ytick.color": DARK,
})


def phantom_series(seed=7, days=60, onset=46):
    rng = np.random.default_rng(seed)
    t = np.arange(days)
    weekday = np.array([0.85, 0.8, 0.9, 1.0, 1.15, 1.4, 1.3])[t % 7]
    expected = 4.0 * weekday
    sales = rng.poisson(expected).astype(float)
    sales[onset:] = 0

    stock = np.zeros(days)
    level = 30
    for d in range(days):
        if d < onset:
            level -= sales[d]
            if level <= 8:
                level += 28
        stock[d] = level
    phantom_level = 6
    stock[onset - 1:] = phantom_level
    true_stock = stock.copy()
    true_stock[onset:] = 0
    return t, sales, expected, stock, true_stock, onset


def draw_signature(ax_s, ax_k, small=False):
    t, sales, expected, stock, true_stock, onset = phantom_series()
    fs = 8 if small else 9.5
    ax_s.fill_between(t, expected * 0.55, expected * 1.45, color=CYAN, alpha=0.18, lw=0,
                      label="Expected sales")
    ax_s.bar(t, sales, color=NAVY, width=0.75, label="Actual sales")
    for a in (ax_s, ax_k):
        a.axvspan(onset - 0.5, t[-1] + 0.5, color=RED, alpha=0.08)
        a.set_xlim(-0.5, t[-1] + 0.5)
        a.spines[["top", "right"]].set_visible(False)
        a.tick_params(labelsize=fs - 1)
    ax_s.set_ylim(0, 12.5)
    ax_s.set_ylabel("Sold / day", fontsize=fs)
    ax_s.tick_params(labelbottom=False)
    ax_s.text(52.5, 11.3, "Shelf actually empty", ha="center", fontsize=fs, color=RED, fontweight="bold")
    ax_s.legend(loc="upper left", fontsize=fs - 1.5, frameon=False, ncol=2)
    if not small:
        ax_s.annotate("ShelfTruth alert\nday 3 · 94% sure", xy=(onset + 2, 0.3), xytext=(onset + 6.5, 7.2),
                      fontsize=fs, fontweight="bold", color=RED, ha="center",
                      arrowprops=dict(arrowstyle="-|>", color=RED, lw=1.5))

    ax_k.plot(t, stock, color=ORANGE, lw=2.2, label="Stock the system shows")
    ax_k.plot(t[onset - 1:], true_stock[onset - 1:], color=RED, lw=2, ls="--", label="Real stock (estimated)")
    ax_k.set_ylim(-3, 42)
    ax_k.set_ylabel("In stock", fontsize=fs)
    ax_k.set_xlabel("Day", fontsize=fs)
    ax_k.text(onset + 0.5, 11, "System: 6", color=ORANGE, fontsize=fs, fontweight="bold")
    ax_k.legend(loc="upper left", fontsize=fs - 1.5, frameon=False, ncol=2)


def hero_chart():
    fig, (ax_s, ax_k) = plt.subplots(2, 1, figsize=(6.4, 3.3), dpi=220, sharex=True,
                                     gridspec_kw={"height_ratios": [1.6, 1]})
    draw_signature(ax_s, ax_k)
    fig.tight_layout(h_pad=0.4)
    fig.savefig(OUT / "hero.png", facecolor="white")
    plt.close(fig)


def adaptive_n_chart():
    rate = np.logspace(np.log10(0.08), np.log10(12), 200)
    n_needed = np.ceil(np.log(100) / rate)
    fig, ax = plt.subplots(figsize=(4.6, 2.6), dpi=220)
    ax.plot(rate, n_needed, color=NAVY, lw=2.6, label="ShelfTruth: adaptive N (<1% chance)")
    ax.axhline(7, color=RED, lw=2, ls="--", label="Typical fixed rule: N = 7")
    ax.fill_between(rate, 7, n_needed, where=n_needed > 7, color=RED, alpha=0.10)
    ax.fill_between(rate, n_needed, 7, where=n_needed < 7, color=ORANGE, alpha=0.15)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Normal sales per day")
    ax.set_ylabel("Zero-sale days before alert")
    ax.set_xticks([0.1, 0.5, 1, 3, 10])
    ax.set_xticklabels(["0.1", "0.5", "1", "3", "10"])
    ax.set_yticks([1, 2, 7, 10, 46])
    ax.set_yticklabels(["1", "2", "7", "10", "46"])
    ax.spines[["top", "right"]].set_visible(False)
    for x, y, name in [(10, 1, "Milk"), (3, 2, "Shampoo"), (0.5, 10, "Hair dye"), (0.1, 46, "Spice")]:
        ax.scatter([x], [y], color=CYAN, zorder=5, s=28)
        ax.text(x * 1.12, y * 1.15, name, fontsize=9, color=DARK, fontweight="bold")
    ax.text(0.11, 3.2, "Fixed N floods list\nwith slow movers", fontsize=8, color=RED)
    ax.text(2.2, 4.4, "Fixed N reacts\ndays too late", fontsize=8, color="#B9770E")
    ax.legend(fontsize=7.5, frameon=False, loc="upper right")
    fig.tight_layout()
    fig.savefig(OUT / "adaptive_n.png", facecolor="white")
    plt.close(fig)


def fingerprints_chart():
    rng = np.random.default_rng(3)
    t = np.arange(42)
    base = 4 + 0.8 * np.sin(t / 7 * 2 * np.pi)
    fig, axes = plt.subplots(1, 3, figsize=(7.4, 1.75), dpi=220, sharey=True)
    cases = []

    s = rng.poisson(base).astype(float); s[26:] = 0
    peers = base
    cases.append(("Phantom: sudden drop to 0", s, peers, RED, "Other stores normal · never recovers"))

    s = rng.poisson(base).astype(float); s[22:34] = rng.poisson(0.7, 12)
    cases.append(("Misplaced: drop to trickle", s, base, ORANGE, "Bounces back with no delivery"))

    fade = base * np.clip(1 - (t - 14) / 24, 0, 1) ** 1.2
    fade[:14] = base[:14]
    s = rng.poisson(fade).astype(float)
    cases.append(("Delisted: slow fade", s, fade, GREY, "All stores fade together"))

    for ax, (title, s, p, c, note) in zip(axes, cases):
        ax.bar(t, s, color=c, width=0.8)
        ax.plot(t, p, color=NAVY, lw=1.4, ls="--")
        ax.set_title(title, fontsize=10, color=DARK, fontweight="bold", loc="left")
        ax.text(0, -0.30, note, transform=ax.transAxes, fontsize=8.5, color=DARK)
        ax.set_xticks([]); ax.set_yticks([])
        ax.spines[["top", "right", "left"]].set_visible(False)
    axes[0].plot([], [], color=NAVY, ls="--", label="Other stores")
    axes[0].legend(fontsize=7.5, frameon=False, loc="upper right")
    fig.tight_layout()
    fig.savefig(OUT / "fingerprints.png", facecolor="white")
    plt.close(fig)


def dashboard_mock():
    fig = plt.figure(figsize=(12, 6.6), dpi=170)
    fig.patch.set_facecolor("white")
    bg = fig.add_axes([0, 0, 1, 1]); bg.axis("off"); bg.set_xlim(0, 1); bg.set_ylim(0, 1)
    bg.add_patch(Rectangle((0, 0.9), 1, 0.1, color=NAVY))
    bg.text(0.02, 0.95, "ShelfTruth", color="white", fontsize=22, fontweight="bold", va="center")
    bg.text(0.19, 0.95, "Store 07 · Koramangala, Bengaluru   |   Sat, 11 Oct   |   20 shelves to check today",
            color="white", fontsize=13, va="center")

    bg.text(0.02, 0.855, "Today's 'Go Check This Shelf' list", fontsize=14, fontweight="bold", color=NAVY)
    rows = [
        ("1", "Dettol Liquid 500ml", 94, "Phantom", RED),
        ("2", "Colgate MaxFresh 150g", 91, "Phantom", RED),
        ("3", "Maggi Masala 12-pack", 88, "Misplaced", ORANGE),
        ("4", "Surf Excel 1kg", 85, "Phantom", RED),
        ("5", "Dove Shampoo 340ml", 81, "Phantom", RED),
        ("6", "Tata Tea Gold 500g", 77, "Misplaced", ORANGE),
        ("7", "Parle-G Family Pack", 73, "Phantom", RED),
        ("8", "Old Spice Deo 150ml", 69, "Delisted?", GREY),
    ]
    y = 0.80
    bg.text(0.025, y, "#", fontsize=10, color=GREY, fontweight="bold")
    bg.text(0.05, y, "Product", fontsize=10, color=GREY, fontweight="bold")
    bg.text(0.235, y, "Confidence", fontsize=10, color=GREY, fontweight="bold")
    bg.text(0.36, y, "Type", fontsize=10, color=GREY, fontweight="bold")
    for i, (r, name, conf, kind, col) in enumerate(rows):
        yy = 0.75 - i * 0.075
        if i == 0:
            bg.add_patch(FancyBboxPatch((0.015, yy - 0.025), 0.42, 0.06,
                                        boxstyle="round,pad=0.003", fc="#E8F4FD", ec=CYAN, lw=1.5))
        bg.text(0.025, yy, r, fontsize=12, color=DARK, va="center")
        bg.text(0.05, yy, name, fontsize=12, color=DARK, va="center")
        bg.add_patch(Rectangle((0.235, yy - 0.012), 0.09, 0.024, color="#E3E7EC"))
        bg.add_patch(Rectangle((0.235, yy - 0.012), 0.09 * conf / 100, 0.024, color=NAVY))
        bg.text(0.33, yy, f"{conf}%", fontsize=11, color=DARK, va="center")
        bg.add_patch(FancyBboxPatch((0.36, yy - 0.017), 0.068, 0.034, boxstyle="round,pad=0.004",
                                    fc=col, ec="none"))
        bg.text(0.394, yy, kind, fontsize=9.5, color="white", ha="center", va="center", fontweight="bold")
    bg.text(0.025, 0.12, "+ 12 more  ·  Ranked by confidence  ·  'Money mode' toggle available",
            fontsize=10, color=GREY)

    bg.add_patch(Rectangle((0.455, 0.04), 0.002, 0.83, color="#E3E7EC"))
    bg.text(0.475, 0.855, "Dettol Liquid 500ml  —  why are we flagging it?", fontsize=14,
            fontweight="bold", color=NAVY)
    bg.text(0.475, 0.815,
            "\"Usually sells ~4/day; 0 sold for 5 days incl. a promo day (<0.1% chance). "
            "23 other stores selling normally.\"",
            fontsize=10.5, color=DARK, style="italic")

    ax_s = fig.add_axes([0.51, 0.47, 0.46, 0.29])
    ax_k = fig.add_axes([0.51, 0.30, 0.46, 0.15])
    draw_signature(ax_s, ax_k, small=True)

    clues = [("Should have sold by now", True), ("Other stores still selling", True),
             ("Sales stopped on 6 Oct", True), ("Stock frozen at 6", True),
             ("Repeat offender pattern", False)]
    for i, (c, on) in enumerate(clues):
        x = 0.475 + (i % 3) * 0.175
        yy = 0.215 - (i // 3) * 0.06
        bg.add_patch(FancyBboxPatch((x, yy - 0.018), 0.162, 0.036, boxstyle="round,pad=0.004",
                                    fc="#E9F7EE" if on else LIGHT, ec=GREEN if on else "#D5D9DE", lw=1))
        bg.text(x + 0.008, yy, ("✔ " if on else "– ") + c, fontsize=9.5,
                color=GREEN if on else GREY, va="center", fontweight="bold" if on else "normal")
    for i, (label, col) in enumerate([("Shelf empty", RED), ("Found it", GREEN), ("Misplaced", ORANGE)]):
        x = 0.62 + i * 0.12
        bg.add_patch(FancyBboxPatch((x, 0.05), 0.105, 0.05, boxstyle="round,pad=0.004", fc=col, ec="none"))
        bg.text(x + 0.0525, 0.075, label, fontsize=11, color="white", ha="center", va="center",
                fontweight="bold")
    bg.text(0.475, 0.075, "Manager feedback:", fontsize=10.5, color=DARK, va="center")
    fig.savefig(OUT / "dashboard_mock.png", facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    hero_chart()
    adaptive_n_chart()
    fingerprints_chart()
    dashboard_mock()
    print("saved to", OUT)
