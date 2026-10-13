"""Replaces only the architecture diagram on slide 4 of 'modified r1 ppt.pptx'."""
import shutil
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from modify_pg import (BLUE, DARK, GREEN, INK, MUTED, ORANGE, PANEL, PANEL_LINE, TEAL, WHITE, arrow, box,
                       text)

DECK = Path(r"C:\Users\bv793\Downloads\modified r1 ppt.pptx")
BACKUP = Path(__file__).parent / "backup" / "modified r1 ppt (before slide4 change).pptx"

DIAGRAM_SHAPES = {"Text 5", "Rounded Rectangle 7", "TextBox 8", "Connector 9", "Rounded Rectangle 10",
                  "TextBox 11", "Connector 12", "Rounded Rectangle 13", "Connector 14",
                  "Rounded Rectangle 15", "TextBox 16"}


def line(slide, x1, y1, x2, y2, color, width=2.0):
    from pptx.enum.shapes import MSO_CONNECTOR
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    return c


def stage(slide, y, glyph, title, color, chips):
    x, w = 5.25, 3.75
    box(slide, x, y, w, 0.34, fill=color, radius=0.25)
    box(slide, x + 0.04, y + 0.03, 0.28, 0.28, fill=WHITE, shape=MSO_SHAPE.OVAL,
        paras=[[(glyph, {"font": "Segoe UI Emoji"})]], size=9.5, align=PP_ALIGN.CENTER,
        anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))
    text(slide, x + 0.36, y, w - 0.4, 0.34, [title], size=10.5, bold=True, color=WHITE, anchor=MSO_ANCHOR.MIDDLE,
         align=PP_ALIGN.CENTER)
    gap = 0.06
    cw = (w - gap * (len(chips) - 1)) / len(chips)
    for i, c in enumerate(chips):
        box(slide, x + i * (cw + gap), y + 0.39, cw, 0.25, fill=WHITE, line=color, line_w=1.0, radius=0.3,
            paras=[c], size=8, color=DARK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.02, 0))


def rebuild(slide):
    for sh in list(slide.shapes):
        if sh.name in DIAGRAM_SHAPES:
            sh._element.getparent().remove(sh._element)

    box(slide, 5.15, 1.3, 4.5, 3.66, fill=PANEL, line=PANEL_LINE, radius=0.04)

    stages = [(1.4, "🗄️", "INPUT DATA", INK, ["Sales", "On-hand stock", "Promos", "Stores"]),
              (2.2, "⚙️", "FEATURE + DEMAND ENGINE", BLUE, ["Expected demand", "Anomalies", "Peer signals"]),
              (3.0, "🎯", "RISK SCORE + TOP-20 POLICY", GREEN, ["Calibrated score", "≤ 20 / store-day", "Plain-English reason"]),
              (3.8, "📊", "STREAMLIT DASHBOARD + AUDIT LOG", ORANGE, ["Ranked alerts", "Sales-vs-stock chart", "Audit outcome"])]
    for y, glyph, title, color, chips in stages:
        stage(slide, y, glyph, title, color, chips)
    for y in (2.04, 2.84, 3.64):
        arrow(slide, 7.125, y, 7.125, y + 0.15, color=TEAL, width=2.25)

    # feedback loop: audit log -> risk model
    lx = 9.38
    line(slide, 9.0, 3.97, lx, 3.97, TEAL, 2.0)
    line(slide, lx, 3.97, lx, 3.17, TEAL, 2.0)
    arrow(slide, lx, 3.17, 9.02, 3.17, color=TEAL, width=2.0)
    lbl = text(slide, lx - 0.52, 3.43, 1.0, 0.25, ["learn ↺"], size=8.5, bold=True, color=TEAL,
               align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))
    lbl.rotation = 270
    lbl.left = Inches(lx - 0.38)

    box(slide, 5.25, 4.55, 3.75, 0.32, fill=WHITE, line=TEAL, line_w=1.0, radius=0.3,
        paras=[[("📏 ", {"font": "Segoe UI Emoji"}), ("Evaluation: ", {"bold": True, "color": TEAL}),
                ("Precision@20 • recall • PR-AUC • detection delay", {})]],
        size=8.5, color=DARK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.03, 0))

    stack = ["Python", "Pandas/Polars", "scikit-learn/LightGBM", "DuckDB/PostgreSQL", "Plotly"]
    widths = [0.15 + 0.056 * len(s) for s in stack]
    gap = 0.05
    x = 5.15 + (4.5 - sum(widths) - gap * (len(stack) - 1)) / 2
    for s, w in zip(stack, widths):
        box(slide, x, 5.06, w, 0.25, fill=WHITE, line=PANEL_LINE, radius=0.5, paras=[s], size=7.5, bold=True,
            color=MUTED, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.01, 0))
        x += w + gap


def main():
    BACKUP.parent.mkdir(exist_ok=True)
    if not BACKUP.exists():
        shutil.copy2(DECK, BACKUP)
    prs = Presentation(str(BACKUP))
    rebuild(prs.slides[3])
    prs.save(str(DECK))
    print("saved", DECK)


if __name__ == "__main__":
    main()
