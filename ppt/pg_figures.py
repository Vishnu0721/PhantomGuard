"""Mini illustrations for the PhantomGuard slide 5 challenge rows."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Rectangle

OUT = Path(__file__).parent / "pg_assets"
OUT.mkdir(exist_ok=True)

NAVY = "#1F4788"
BLUE = "#2869B4"
TEAL = "#2FB2BE"
GREEN = "#2B8E65"
ORANGE = "#ED8F34"
RED = "#D64545"
DARK = "#232D3A"
GREY = "#9AA5B1"

plt.rcParams.update({"font.family": ["Times New Roman", "Segoe UI Symbol"], "font.size": 10})


def slow_mover():
    rng = np.random.default_rng(11)
    t = np.arange(35)
    weekday = np.array([0.8, 0.8, 0.9, 1.0, 1.2, 1.5, 1.3])[t % 7]
    promo = np.where((t >= 21) & (t <= 24), 2.2, 1.0)
    expected = 0.45 * weekday * promo
    sales = rng.poisson(expected)
    fig, ax = plt.subplots(figsize=(2.3, 1.35), dpi=250)
    ax.axvspan(20.5, 24.5, color=ORANGE, alpha=0.15, lw=0)
    ax.bar(t, sales, color=BLUE, width=0.75)
    ax.plot(t, expected, color=GREEN, lw=1.8, ls="--")
    zeros = t[sales == 0]
    ax.scatter(zeros, np.full_like(zeros, -0.25, dtype=float), marker="o", s=6, color=GREY, clip_on=False)
    ax.text(22.5, 2.75, "promo", ha="center", fontsize=7.5, color=ORANGE, fontweight="bold")
    ax.text(0, 2.75, "expected baseline", fontsize=7.5, color=GREEN, fontweight="bold")
    ax.set_ylim(-0.4, 3.2)
    ax.set_xticks([]); ax.set_yticks([])
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.set_xlabel("slow SKU  ·  ● = normal zero-sale day", fontsize=7.5, color=DARK)
    fig.tight_layout(pad=0.2)
    fig.savefig(OUT / "slow_mover.png", transparent=True)
    plt.close(fig)


def imbalance_waffle():
    fig, ax = plt.subplots(figsize=(2.3, 1.35), dpi=250)
    positives = {(2, 7), (6, 3), (8, 8)}
    for r in range(10):
        for c in range(10):
            col = RED if (r, c) in positives else "#DCE3EC"
            ax.add_patch(Rectangle((c * 0.11, r * 0.11), 0.095, 0.095, color=col, lw=0))
    ax.text(1.18, 0.78, "~3%", fontsize=17, color=RED, fontweight="bold", va="center")
    ax.text(1.18, 0.5, "phantom\nrows", fontsize=8, color=DARK, va="center")
    ax.text(1.18, 0.18, "97% normal", fontsize=8, color=GREY, va="center")
    ax.set_xlim(-0.02, 1.75); ax.set_ylim(-0.02, 1.1)
    ax.set_aspect("equal"); ax.axis("off")
    fig.tight_layout(pad=0.1)
    fig.savefig(OUT / "imbalance.png", transparent=True)
    plt.close(fig)


def no_sensor():
    fig, ax = plt.subplots(figsize=(2.3, 1.35), dpi=250)
    ax.set_xlim(0, 2.3); ax.set_ylim(0, 1.35); ax.axis("off")
    for x, sym, lab in [(0.42, "📷", "camera"), (1.15, "📡", "RFID")]:
        ax.add_patch(plt.Circle((x, 0.82), 0.27, color="#EEF2F7"))
        ax.text(x, 0.82, sym, ha="center", va="center", fontsize=17, color=DARK)
        ax.plot([x - 0.2, x + 0.2], [0.62, 1.02], color=RED, lw=2.4)
        ax.text(x, 0.4, lab, ha="center", fontsize=8, color=DARK)
    ax.add_patch(plt.Circle((1.88, 0.82), 0.27, color="#E8F3EE"))
    ax.text(1.88, 0.82, "?", ha="center", va="center", fontsize=22, color=GREEN, fontweight="bold")
    ax.text(1.88, 0.4, "only signals", ha="center", fontsize=8, color=DARK)
    ax.text(1.15, 0.08, "sales + book stock = evidence, not proof", ha="center", fontsize=7.5,
            color=GREY, style="italic")
    fig.savefig(OUT / "no_sensor.png", transparent=True)
    plt.close(fig)


if __name__ == "__main__":
    slow_mover()
    imbalance_waffle()
    no_sensor()
    print("saved", OUT)
