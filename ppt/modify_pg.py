"""Rebuilds slides 2 and 5 of the PhantomGuard deck with pictorial layouts (text kept verbatim)."""
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = Path(__file__).parent
ASSETS = HERE / "pg_assets"
SRC = Path(r"C:\Users\bv793\Downloads\PhantomGuard_Round1_Submission.pptx")
OUT = Path(r"C:\Users\bv793\Downloads\modified r1 ppt.pptx")

NAVY = RGBColor(0x1F, 0x47, 0x88)
INK = RGBColor(0x11, 0x1D, 0x34)
BLUE = RGBColor(0x28, 0x69, 0xB4)
TEAL = RGBColor(0x2F, 0xB2, 0xBE)
GREEN = RGBColor(0x2B, 0x8E, 0x65)
ORANGE = RGBColor(0xED, 0x8F, 0x34)
RED = RGBColor(0xD6, 0x45, 0x45)
DARK = RGBColor(0x23, 0x2D, 0x3A)
MUTED = RGBColor(0x57, 0x65, 0x77)
PANEL = RGBColor(0xF5, 0xF8, 0xFB)
PANEL_LINE = RGBColor(0xD2, 0xDE, 0xEA)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
PALE_RED = RGBColor(0xFB, 0xEC, 0xEC)
PALE_GREEN = RGBColor(0xE8, 0xF4, 0xEE)
PALE_BLUE = RGBColor(0xEA, 0xF1, 0xFA)
PALE_ORANGE = RGBColor(0xFD, 0xF1, 0xE4)
FONT = "Times New Roman"


def fill_text(tf, paras, size=11, color=DARK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP,
              margins=(0.05, 0.03), space_after=2):
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(margins[0])
    tf.margin_top = tf.margin_bottom = Inches(margins[1])
    for i, runs in enumerate(paras):
        if isinstance(runs, str):
            runs = [(runs, {})]
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        for t, st in runs:
            r = p.add_run()
            r.text = t
            f = r.font
            f.name = st.get("font", FONT)
            f.size = Pt(st.get("size", size))
            f.bold = st.get("bold", bold)
            f.color.rgb = st.get("color", color)


def text(slide, x, y, w, h, paras, **kw):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    fill_text(tb.text_frame, paras, **kw)
    return tb


def box(slide, x, y, w, h, fill=WHITE, line=None, shape=MSO_SHAPE.ROUNDED_RECTANGLE, radius=0.12,
        line_w=1.0, paras=None, **kw):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = radius
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(line_w)
    s.shadow.inherit = False
    if paras is not None:
        fill_text(s.text_frame, paras, **kw)
    return s


def icon(slide, x, y, d, glyph, fill, size=14):
    return box(slide, x, y, d, d, fill=fill, shape=MSO_SHAPE.OVAL, paras=[[(glyph, {"font": "Segoe UI Emoji"})]],
               size=size, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))


def arrow(slide, x1, y1, x2, y2, color=TEAL, width=2.0):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    tail = etree.SubElement(c.line._get_or_add_ln(), qn("a:tailEnd"))
    tail.set("type", "triangle")
    return c


def clear_body(slide, keep=("Shape 0", "Text 1")):
    for sh in list(slide.shapes):
        if sh.name not in keep:
            sh._element.getparent().remove(sh._element)


def section(slide, x, y, w, label):
    text(slide, x, y, w, 0.38, [label], size=20, bold=True, color=NAVY)


# ---------------- slide 2 ----------------

def rebuild_use_case(slide):
    clear_body(slide)
    section(slide, 0.5, 0.9, 5.5, "Problem Statement")

    rows = [("⚠️", PALE_RED, "Problem",
             "inventory systems can show positive stock even when products are missing, misplaced, or "
             "unavailable. Reorder and online availability rules may therefore fail to trigger."),
            ("👥", PALE_BLUE, "Stakeholders",
             "store managers, inventory/audit teams, replenishment planners, and online shoppers."),
            ("📉", PALE_ORANGE, "Impact",
             "silent lost sales, inaccurate stock records, wasted staff time, and poor customer trust."),
            ("🗂️", PALE_GREEN, "Scope",
             "18 months of daily sales for ~800 SKUs across 25 stores, recorded on-hand stock, promotions, "
             "and store metadata. Hidden labels are reserved for evaluation.")]
    heights = [0.5, 0.36, 0.36, 0.5]
    y = 1.3
    for (glyph, bg, label, body), h in zip(rows, heights):
        icon(slide, 0.5, y + 0.01, 0.34, glyph, bg, size=11)
        text(slide, 0.92, y - 0.04, 5.08, h, [[(label + ": ", {"bold": True, "color": NAVY}), (body, {})]],
             size=10)
        y += h + 0.04

    # "book stock vs real shelf" illustration
    px, py, pw, ph = 6.1, 0.98, 3.45, 2.2
    box(slide, px, py, pw, ph, fill=PANEL, line=PANEL_LINE, radius=0.06)
    text(slide, px, py + 0.04, pw, 0.25, ["What the system sees vs. what the shopper sees"], size=9.5,
         bold=True, color=MUTED, align=PP_ALIGN.CENTER)

    # system screen
    box(slide, px + 0.18, py + 0.38, 1.3, 0.95, fill=INK, radius=0.08)
    box(slide, px + 0.26, py + 0.46, 1.14, 0.72, fill=WHITE, radius=0.04,
        paras=[[("System record", {"size": 8, "color": MUTED, "bold": True})],
               [("6 units", {"size": 15, "bold": True, "color": NAVY})],
               [("✔ In stock", {"size": 8.5, "bold": True, "color": GREEN, "font": "Segoe UI Symbol"})]],
        align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0, margins=(0.02, 0.01))
    box(slide, px + 0.7, py + 1.33, 0.26, 0.1, fill=INK, shape=MSO_SHAPE.RECTANGLE)
    box(slide, px + 0.55, py + 1.43, 0.56, 0.05, fill=INK, shape=MSO_SHAPE.RECTANGLE)

    text(slide, px + 1.45, py + 0.55, 0.55, 0.6, ["≠"], size=34, bold=True, color=RED, align=PP_ALIGN.CENTER,
         anchor=MSO_ANCHOR.MIDDLE)

    # empty shelf
    sx, sy = px + 2.0, py + 0.38
    box(slide, sx, sy, 1.28, 1.1, fill=WHITE, line=MUTED, shape=MSO_SHAPE.RECTANGLE, line_w=1.5)
    for k in range(3):
        box(slide, sx, sy + 0.34 + k * 0.36, 1.28, 0.05, fill=MUTED, shape=MSO_SHAPE.RECTANGLE)
    text(slide, sx, sy + 0.02, 1.28, 0.3, ["Actual shelf"], size=8, bold=True, color=MUTED, align=PP_ALIGN.CENTER)
    text(slide, sx, sy + 0.36, 1.28, 0.42, ["0"], size=20, bold=True, color=RED, align=PP_ALIGN.CENTER,
         anchor=MSO_ANCHOR.MIDDLE)
    text(slide, sx, sy + 0.74, 1.28, 0.3, ["empty"], size=9, bold=True, color=RED, align=PP_ALIGN.CENTER)

    chips = [("No reorder", BLUE), ("Shown 'available' online", ORANGE), ("Sales silently → 0", RED)]
    cx = px + 0.1
    widths = [0.78, 1.33, 1.1]
    for (lbl, col), w in zip(chips, widths):
        box(slide, cx, py + 1.65, w, 0.3, fill=col, radius=0.5, paras=[lbl], size=8, bold=True, color=WHITE,
            align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.02, 0))
        cx += w + 0.04

    section(slide, 0.5, 3.2, 6, "Market Opportunity")
    cards = [("🎯", INK, "Target users",
              "multi-store retailers, grocery/convenience chains, and store operations teams with limited audit capacity."),
             ("💡", BLUE, "Value opportunity",
              "prioritize scarce physical checks toward the products most likely to be unavailable and commercially important."),
             ("🧭", GREEN, "Competitive landscape",
              "retail shelf-availability platforms often use cameras/RFID or broader enterprise data. PhantomGuard is "
              "designed for sales + book-inventory data when extra hardware is unavailable."),
             ("📊", ORANGE, "Market sizing",
              "no verified market-size figure is assumed in this submission; quantify it later using a cited retail "
              "analytics / inventory accuracy report.")]
    cw, gap = 2.15, 0.133
    for i, (glyph, col, label, body) in enumerate(cards):
        x = 0.5 + i * (cw + gap)
        box(slide, x, 3.62, cw, 1.88, fill=WHITE, line=PANEL_LINE, radius=0.06)
        box(slide, x, 3.62, cw, 0.42, fill=col, shape=MSO_SHAPE.RECTANGLE)
        icon(slide, x + 0.07, 3.66, 0.34, glyph, WHITE, size=11)
        text(slide, x + 0.45, 3.62, cw - 0.48, 0.42, [label], size=11.5, bold=True, color=WHITE,
             anchor=MSO_ANCHOR.MIDDLE)
        text(slide, x + 0.04, 4.07, cw - 0.08, 1.4, [body], size=10)


# ---------------- slide 5 ----------------

def rebuild_challenges(slide):
    clear_body(slide)
    rows = [("slow_mover.png",
             "slow-moving SKUs naturally have zero-sales days; promotions and holidays alter demand.",
             "SKU–store-specific expected-demand baselines, calendar features, minimum-demand safeguards, and "
             "validation by product velocity."),
            ("imbalance.png",
             "only ~3% of rows may be positive, so accuracy can look high while useful events are missed.",
             "chronological evaluation, precision@20/recall/PR-AUC, class-weighted training where appropriate, "
             "and threshold tuning on validation only."),
            ("no_sensor.png",
             "no camera/RFID or physical stock labels at prediction time; sales patterns cannot prove the shelf is empty.",
             "present risk as a hypothesis, show the evidence and uncertainty, record manager audits, and avoid "
             "claiming certainty or measured recovery without proof.")]
    row_h, y0 = 1.45, 0.98
    for i, (img, prob, mit) in enumerate(rows):
        y = y0 + i * (row_h + 0.07)
        box(slide, 0.4, y, 9.2, row_h, fill=PANEL, line=PANEL_LINE, radius=0.06)
        box(slide, 0.55, y + 0.1, 1.15, 0.28, fill=BLUE, radius=0.5, paras=[f"Challenge {i + 1}"], size=10.5,
            bold=True, color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))
        slide.shapes.add_picture(str(ASSETS / img), Inches(0.5), Inches(y + 0.43), width=Inches(1.68))

        bx, bw = 2.35, 3.15
        box(slide, bx, y + 0.12, bw, row_h - 0.24, fill=PALE_RED, line=RED, line_w=1.25, radius=0.08)
        text(slide, bx + 0.08, y + 0.15, bw - 0.16, 0.3,
             [[("⚠ ", {"font": "Segoe UI Symbol", "color": RED}), ("Problem", {"color": RED})]],
             size=12, bold=True)
        text(slide, bx + 0.08, y + 0.45, bw - 0.16, row_h - 0.6, [prob], size=11)

        arrow(slide, bx + bw + 0.05, y + row_h / 2, bx + bw + 0.38, y + row_h / 2, color=TEAL, width=2.5)

        mx, mw = 5.95, 3.5
        box(slide, mx, y + 0.12, mw, row_h - 0.24, fill=PALE_GREEN, line=GREEN, line_w=1.25, radius=0.08)
        text(slide, mx + 0.08, y + 0.15, mw - 0.16, 0.3,
             [[("✔ ", {"font": "Segoe UI Symbol", "color": GREEN}), ("Mitigation", {"color": GREEN})]],
             size=12, bold=True)
        text(slide, mx + 0.08, y + 0.45, mw - 0.16, row_h - 0.6, [mit], size=11)


def main():
    prs = Presentation(str(SRC))
    rebuild_use_case(prs.slides[1])
    rebuild_challenges(prs.slides[4])
    prs.save(str(OUT))
    print("saved", OUT)


if __name__ == "__main__":
    main()
