"""Redesigns slide 6 (USP) of 'modified r1 ppt' as a pillars-and-foundation visual (text kept verbatim)."""
import shutil
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN

from modify_pg import (BLUE, GREEN, INK, MUTED, NAVY, PANEL, PANEL_LINE, TEAL, WHITE, box, clear_body, icon,
                       text)

DECK = Path(r"C:\Users\bv793\Downloads\modified r1 ppt.pptx")
BACKUP = Path(__file__).parent / "modified r1 ppt (before USP change).pptx"

PILLARS = [
    ("🎯", BLUE, "Key Differentiator 1", "Demand-aware detection",
     "Compare observed sales with expected demand for that exact SKU and store, reducing alerts for naturally "
     "slow-moving items."),
    ("🏬", TEAL, "Key Differentiator 2", "Cross-store context",
     "Use comparable-store sales to identify local anomalies that broad demand declines may not explain."),
    ("🧠", GREEN, "Key Differentiator 3", "Inspection-budget intelligence",
     "Rank evidence and potential business value, enforce the 20-check limit per store-day, and explain each "
     "recommendation."),
]

FOUNDATION = [
    ("📷", "Works with sales and recorded-stock data—no new shelf cameras or RFID required."),
    ("✅", "Enforces the real operational limit: at most 20 checks per store per day."),
    ("🔍", "Explains alerts with traceable evidence and separates estimated revenue from verified recovery."),
    ("⚖️", "Advantage will be proven through fair baseline comparisons, not assumed."),
]


def rebuild_usp(slide):
    clear_body(slide)

    # roof
    box(slide, 0.85, 0.92, 8.3, 0.52, fill=NAVY, shape=MSO_SHAPE.ISOSCELES_TRIANGLE)
    box(slide, 4.79, 1.0, 0.42, 0.42, fill=WHITE, shape=MSO_SHAPE.OVAL,
        paras=[[("★", {"font": "Segoe UI Symbol", "color": NAVY})]], size=16, align=PP_ALIGN.CENTER,
        anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))
    box(slide, 0.85, 1.44, 8.3, 0.09, fill=TEAL, shape=MSO_SHAPE.RECTANGLE)

    # pillars
    pw, gap = 2.42, 0.38
    x0 = 5.0 - (3 * pw + 2 * gap) / 2
    top, bottom = 1.58, 3.8
    for i, (glyph, col, tag, title, body) in enumerate(PILLARS):
        x = x0 + i * (pw + gap)
        box(slide, x - 0.08, top, pw + 0.16, 0.12, fill=NAVY, shape=MSO_SHAPE.RECTANGLE)
        box(slide, x, top + 0.12, pw, bottom - top - 0.24, fill=PANEL, line=PANEL_LINE, shape=MSO_SHAPE.RECTANGLE)
        box(slide, x, top + 0.12, 0.06, bottom - top - 0.24, fill=col, shape=MSO_SHAPE.RECTANGLE)
        box(slide, x - 0.08, bottom - 0.12, pw + 0.16, 0.12, fill=NAVY, shape=MSO_SHAPE.RECTANGLE)

        icon(slide, x + pw / 2 - 0.22, top + 0.2, 0.44, glyph, col, size=14)
        text(slide, x + 0.08, top + 0.66, pw - 0.12, 0.22, [tag.upper()], size=8.5, bold=True, color=MUTED,
             align=PP_ALIGN.CENTER)
        text(slide, x + 0.02, top + 0.86, pw - 0.04, 0.3, [title], size=11.5, bold=True, color=col,
             align=PP_ALIGN.CENTER, margins=(0.01, 0.02))
        text(slide, x + 0.1, top + 1.16, pw - 0.16, 0.9, [body], size=10, align=PP_ALIGN.CENTER)

    # foundation: two steps
    box(slide, 0.7, 3.85, 8.6, 0.36, fill=NAVY, shape=MSO_SHAPE.RECTANGLE,
        paras=["Competitive Advantage Summary"], size=14, bold=True, color=WHITE, align=PP_ALIGN.CENTER,
        anchor=MSO_ANCHOR.MIDDLE)
    box(slide, 0.45, 4.21, 9.1, 1.25, fill=PANEL, line=PANEL_LINE, shape=MSO_SHAPE.RECTANGLE)
    cw = 9.1 / 4
    for i, (glyph, body) in enumerate(FOUNDATION):
        x = 0.45 + i * cw
        if i:
            box(slide, x, 4.33, 0.015, 1.01, fill=PANEL_LINE, shape=MSO_SHAPE.RECTANGLE)
        icon(slide, x + 0.1, 4.33, 0.36, glyph, WHITE, size=11)
        text(slide, x + 0.5, 4.27, cw - 0.58, 1.15, [body], size=9.5, anchor=MSO_ANCHOR.MIDDLE)


def main(out=DECK):
    if not BACKUP.exists():
        shutil.copy(DECK, BACKUP)
    prs = Presentation(str(BACKUP))
    rebuild_usp(prs.slides[5])
    prs.save(str(out))
    print("saved", out)


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DECK)
