"""Builds the Round 1 submission deck on top of the official template."""
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).parent
ASSETS = HERE / "assets"
TEMPLATE = Path(r"C:\Users\bv793\Downloads\Round1_Template submission.pptx")
OUT = HERE / "ShelfTruth_Round1_Submission.pptx"

NAVY = RGBColor(0x1F, 0x47, 0x88)
CYAN = RGBColor(0x00, 0xA4, 0xEF)
DARK = RGBColor(0x2D, 0x2D, 0x2D)
LIGHT = RGBColor(0xF5, 0xF5, 0xF5)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
RED = RGBColor(0xE5, 0x38, 0x3B)
ORANGE = RGBColor(0xF3, 0x9C, 0x12)
GREEN = RGBColor(0x2B, 0xA8, 0x4A)
GREY = RGBColor(0x7A, 0x86, 0x94)
PALE_BLUE = RGBColor(0xE8, 0xF4, 0xFD)
PALE_RED = RGBColor(0xFD, 0xEC, 0xEC)
PALE_GREEN = RGBColor(0xE9, 0xF7, 0xEE)
PALE_ORANGE = RGBColor(0xFE, 0xF5, 0xE7)
BORDER = RGBColor(0xD5, 0xDB, 0xE3)
FONT = "Calibri"


# ---------- helpers ----------

def _apply(run, size=None, color=None, bold=None, italic=None, link=None):
    f = run.font
    f.name = FONT
    if size is not None:
        f.size = Pt(size)
    if color is not None:
        f.color.rgb = color
    if bold is not None:
        f.bold = bold
    if italic is not None:
        f.italic = italic
    if link:
        run.hyperlink.address = link


def fill_text(tf, paras, size=12, color=DARK, bold=False, italic=None, align=PP_ALIGN.LEFT,
              anchor=MSO_ANCHOR.TOP, margins=(0.04, 0.02), space_after=2, line_spacing=None):
    """paras: list of str | list[(text, style)] | dict(runs=..., align=..., size=..., space_after=...)."""
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = Inches(margins[0])
    tf.margin_top = tf.margin_bottom = Inches(margins[1])
    first = True
    for p in paras:
        opts = {}
        if isinstance(p, dict):
            opts = p
            runs = p["runs"]
        elif isinstance(p, str):
            runs = [(p, {})]
        else:
            runs = p
        if isinstance(runs, str):
            runs = [(runs, {})]
        para = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        para.alignment = opts.get("align", align)
        para.space_after = Pt(opts.get("space_after", space_after))
        if line_spacing or opts.get("line_spacing"):
            para.line_spacing = opts.get("line_spacing", line_spacing)
        for text, st in runs:
            r = para.add_run()
            r.text = text
            _apply(r, size=st.get("size", opts.get("size", size)), color=st.get("color", color),
                   bold=st.get("bold", bold), italic=st.get("italic", italic), link=st.get("link"))
    return tf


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
        kw.setdefault("margins", (0.08, 0.04))
        fill_text(s.text_frame, paras, **kw)
    return s


def arrow(slide, x1, y1, x2, y2, color=GREY, width=1.75):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    tail = etree.SubElement(ln, qn("a:tailEnd"))
    tail.set("type", "triangle")
    tail.set("w", "med")
    tail.set("h", "med")
    return c


def header(slide, title, num):
    box(slide, 0, 0, 10, 0.78, fill=NAVY, shape=MSO_SHAPE.RECTANGLE)
    box(slide, 0, 0.78, 10, 0.045, fill=CYAN, shape=MSO_SHAPE.RECTANGLE)
    text(slide, 0.45, 0.1, 7.6, 0.6, [title], size=28, color=WHITE, bold=True, anchor=MSO_ANCHOR.MIDDLE)
    text(slide, 7.9, 0.2, 1.75, 0.4, [[("Shelf", {"bold": True}), ("Truth", {"bold": True, "color": CYAN})]],
         size=16, color=WHITE, align=PP_ALIGN.RIGHT, anchor=MSO_ANCHOR.MIDDLE)
    text(slide, 0.45, 5.33, 6, 0.25, ["ShelfTruth  |  R1 · The Phantom Stock-Out Detector"], size=8.5, color=GREY)
    text(slide, 8.9, 5.33, 0.7, 0.25, [str(num)], size=8.5, color=GREY, align=PP_ALIGN.RIGHT)


def section(slide, x, y, w, label, size=15):
    text(slide, x, y, w, 0.32, [label], size=size, color=NAVY, bold=True)


def picture(slide, path, x, y, w=None, h=None):
    kw = {}
    if w:
        kw["width"] = Inches(w)
    if h:
        kw["height"] = Inches(h)
    return slide.shapes.add_picture(str(path), Inches(x), Inches(y), **kw)


def circle_num(slide, x, y, d, label, fill=NAVY, size=12):
    return box(slide, x, y, d, d, fill=fill, shape=MSO_SHAPE.OVAL,
               paras=[label], size=size, color=WHITE, bold=True, align=PP_ALIGN.CENTER,
               anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))


# ---------- slides ----------

def slide_title(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = NAVY
    box(s, 0, 0, 0.18, 5.625, fill=CYAN, shape=MSO_SHAPE.RECTANGLE)

    text(s, 0.6, 0.38, 8.8, 0.35, ["ROUND 1 REVIEW  ·  AI Frontier Challenge 2026 Round 1 Submission"],
         size=13, color=CYAN, bold=True)
    text(s, 0.6, 0.75, 8.8, 0.95, [[("Shelf", {}), ("Truth", {"color": CYAN})]], size=60, color=WHITE, bold=True)
    text(s, 0.6, 1.68, 8.8, 0.5, ["The Phantom Stock-Out Detector"], size=26, color=WHITE)
    text(s, 0.6, 2.2, 8.6, 0.5,
         ["Finds the empty shelves your system thinks are full, using only the sales & stock data stores already have."],
         size=14, color=RGBColor(0xC9, 0xDA, 0xF2), italic=None)

    chips = ["No cameras · No RFID", "5 research-backed clues", "Top-20 daily check list", "Every alert explained"]
    x = 0.6
    for c in chips:
        w = 0.2 + 0.085 * len(c)
        box(s, x, 2.85, w, 0.36, fill=RGBColor(0x2A, 0x5A, 0xA6), line=CYAN, radius=0.5,
            paras=[c], size=11, color=WHITE, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        x += w + 0.15

    fields = [("Team Name", "[Enter Team Name]", 0.6, 3.6), ("Team Leader", "[Enter Leader Name]", 5.1, 3.6),
              ("Track", "[Select Track]", 0.6, 4.45), ("Date", "[Enter Date]", 5.1, 4.45)]
    for label, val, fx, fy in fields:
        text(s, fx, fy, 4, 0.3, [label], size=12, color=CYAN, bold=True)
        text(s, fx, fy + 0.28, 4, 0.4, [val], size=17, color=WHITE)


def slide_use_case(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Use Case", 2)
    section(s, 0.4, 0.92, 6, "Problem Statement: retail's invisible leak")

    flow = [("System says", "6 in stock", ORANGE, PALE_ORANGE),
            ("Reality", "Shelf is empty\n(stolen · lost · misplaced)", RED, PALE_RED),
            ("So", "No reorder, and online\nstill shows 'In stock'", NAVY, PALE_BLUE),
            ("Result", "Sales silently hit 0,\nunnoticed for weeks", DARK, LIGHT)]
    x = 0.4
    for i, (k, v, c, bg) in enumerate(flow):
        box(s, x, 1.3, 2.05, 0.82, fill=bg, line=c, line_w=1.5,
            paras=[[(k.upper(), {"size": 9, "bold": True, "color": c})], [(v, {"size": 11.5, "bold": True})]],
            color=DARK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
        if i < 3:
            arrow(s, x + 2.07, 1.71, x + 2.33, 1.71, color=c, width=2.25)
        x += 2.36

    section(s, 0.4, 2.27, 4.4, "Who gets hurt", size=13)
    hurt = [("🛒", "Shoppers", "Can't find the item: 31% buy at another store, 9% buy nothing."),
            ("🏬", "Store managers", "800 SKUs, no idea which shelf to check; blind audits waste staff hours."),
            ("🏢", "Chains & brands", "Lost sales, missed reorders, cancelled online / quick-commerce orders, wrong forecasts.")]
    y = 2.62
    for icon, who, what in hurt:
        box(s, 0.4, y, 0.5, 0.5, fill=PALE_BLUE, shape=MSO_SHAPE.OVAL, paras=[icon], size=16,
            align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))
        text(s, 1.0, y - 0.04, 3.75, 0.65, [[(who + "  ", {"bold": True, "color": NAVY}), (what, {})]], size=11)
        y += 0.66
    box(s, 0.4, 4.62, 4.35, 0.6, fill=PALE_RED, line=None,
        paras=[[("Today: ", {"bold": True, "color": RED}),
                ("found only by luck (a customer complaint or a yearly count), often ", {}),
                ("weeks later.", {"bold": True})]],
        size=11, anchor=MSO_ANCHOR.MIDDLE)

    section(s, 5.0, 2.27, 4.6, "Market Opportunity", size=13)
    stats = [("65%", "of store stock records are wrong", "DeHoratius & Raman, 2008"),
             ("$690B", "lost yearly to empty shelves", "IHL Group, 2025"),
             ("$230B", "India organised retail by 2030", "Deloitte–RAI, 2025"),
             ("2–11%", "sales lift once records are fixed", "Rekik et al.; arXiv 2025")]
    for i, (big, desc, src) in enumerate(stats):
        cx = 5.0 + (i % 2) * 2.33
        cy = 2.62 + (i // 2) * 0.93
        box(s, cx, cy, 2.22, 0.85, fill=WHITE, line=BORDER)
        box(s, cx, cy, 0.07, 0.85, fill=CYAN, shape=MSO_SHAPE.RECTANGLE)
        text(s, cx + 0.12, cy, 2.05, 0.4, [big], size=21, color=NAVY, bold=True)
        text(s, cx + 0.12, cy + 0.4, 2.05, 0.42,
             [[(desc, {"size": 9.5})], [(src, {"size": 7.5, "color": GREY, "italic": True})]], space_after=0)
    text(s, 5.0, 4.5, 4.6, 0.8,
         [[("Target users: ", {"bold": True, "color": NAVY}),
           ("supermarket, pharmacy & fashion chains, quick-commerce dark stores (70–80% CAGR), FMCG brands.", {})],
          [("Gap: ", {"bold": True, "color": RED}),
           ("robots/cameras = costly hardware; RFID = per-tag cost; enterprise suites = closed & expensive; "
            "simple rules = flood of false alarms.", {})]],
         size=9.5, space_after=3)


def slide_solution(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Proposed Solution", 3)
    section(s, 0.4, 0.92, 4.3, "Solution Overview")
    text(s, 0.4, 1.25, 4.25, 0.75,
         [[("ShelfTruth is a daily AI ", {}), ("detective", {"bold": True, "color": NAVY}),
           (". It spots shelves that are empty even though the system says they're stocked.", {})]],
         size=12.5)
    steps = [("1", "WATCH", "Each night it learns what every product should sell, allowing for weekday, season, promos, festivals and store type.", CYAN),
             ("2", "INVESTIGATE", "It checks 5 independent clues. An AI model combines them into one confidence score.", NAVY),
             ("3", "ACT", "Each manager gets exactly 20 shelves to check, each with confidence, a plain-English reason, a chart and the fix.", GREEN)]
    y = 2.0
    for n, k, v, c in steps:
        circle_num(s, 0.4, y + 0.04, 0.42, n, fill=c, size=14)
        text(s, 0.92, y - 0.03, 3.75, 0.85, [[(k + "  ", {"bold": True, "color": c}), (v, {})]], size=11)
        y += 0.82
    box(s, 0.4, 4.5, 4.25, 0.72, fill=PALE_BLUE, line=None,
        paras=[[("Why it's different: ", {"bold": True, "color": NAVY}),
                ("5 clues instead of 1 · learns without an answer key · explains every alert · "
                 "no cameras, RFID or new hardware.", {})]],
        size=10.5, anchor=MSO_ANCHOR.MIDDLE)

    text(s, 4.85, 0.92, 4.8, 0.3, [[("The 'phantom signature' ShelfTruth catches", {"bold": True, "color": NAVY})]],
         size=12.5)
    picture(s, ASSETS / "hero.png", 4.85, 1.22, w=4.8)
    box(s, 4.85, 3.82, 4.8, 1.2, fill=WHITE, line=RED, line_w=1.75, radius=0.08)
    box(s, 4.85, 3.82, 4.8, 0.36, fill=RED, shape=MSO_SHAPE.RECTANGLE,
        paras=[[("SAMPLE ALERT  ", {"bold": True}), ("Store 07 · Dettol 500ml · ", {}),
                ("94% · Phantom", {"bold": True})]],
        size=11, color=WHITE, anchor=MSO_ANCHOR.MIDDLE)
    text(s, 4.95, 4.2, 4.6, 1.0,
         [[("\"Usually sells ~4/day; ", {}), ("0 sold for 5 days", {"bold": True}),
           (" incl. a promo day (normally <0.1% chance). 23 other stores selling normally. "
            "System shows 6, likely 0.\"", {})],
          [("Action: ", {"bold": True, "color": GREEN}), ("set stock 6 → 0 and reorder today.", {"bold": True})]],
         size=10.5, space_after=3)


def slide_architecture(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Design Steps & Architecture", 4)
    section(s, 0.4, 0.92, 3.6, "Technical Implementation", size=14)
    steps = [("Clean & join data", "sales, stock, promos, store master"),
             ("Forecast expected sales", "LightGBM, trained only on 'healthy' days"),
             ("Compute 5 clues", "for every SKU × store × day"),
             ("Fire-drill training", "plant fake problems, train fusion model"),
             ("Budget-aware ranking", "top 20 per store, 7-day cooldown, reasons"),
             ("Deliver", "checklist, manager screen, evaluate.py, ₹ report")]
    y = 1.3
    for i, (k, v) in enumerate(steps):
        circle_num(s, 0.4, y + 0.03, 0.36, str(i + 1), fill=NAVY if i % 2 == 0 else CYAN, size=12)
        text(s, 0.85, y - 0.02, 2.95, 0.6, [[(k, {"bold": True, "color": NAVY})], [(v, {"size": 9.5, "color": GREY})]],
             size=11.5, space_after=0)
        y += 0.6

    section(s, 4.0, 0.92, 5.6, "Architecture Diagram", size=14)
    box(s, 3.95, 1.25, 5.7, 3.5, fill=RGBColor(0xFA, 0xFB, 0xFD), line=BORDER, radius=0.04)

    def col_label(x, w, label):
        text(s, x, 1.3, w, 0.25, [label], size=8.5, color=GREY, bold=True, align=PP_ALIGN.CENTER)

    col_label(4.05, 1.1, "INPUT DATA")
    for i, (lbl, c) in enumerate([("Daily sales", NAVY), ("System stock", ORANGE),
                                  ("Promo calendar", CYAN), ("Store master", GREY)]):
        box(s, 4.05, 1.58 + i * 0.55, 1.1, 0.45, fill=WHITE, line=c, line_w=1.5,
            paras=[lbl], size=9.5, bold=True, color=DARK, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)

    col_label(5.42, 1.45, "EVIDENCE")
    box(s, 5.42, 1.58, 1.45, 0.5, fill=PALE_BLUE, line=CYAN, line_w=1.25,
        paras=[[("Expected-sales", {"bold": True})], [("engine", {"bold": True})]], size=9.5,
        align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
    box(s, 5.42, 2.2, 1.45, 1.98, fill=WHITE, line=NAVY, line_w=1.5,
        paras=[[("5 Clue engines", {"bold": True, "color": NAVY, "size": 10})],
               "① Should've sold", "② Other stores selling", "③ Switch-off day", "④ Frozen stock", "⑤ Repeat pattern"],
        size=9, space_after=1, margins=(0.07, 0.05))
    arrow(s, 6.14, 2.08, 6.14, 2.2, color=CYAN)

    col_label(7.12, 1.2, "AI DECISION")
    box(s, 7.12, 1.9, 1.2, 0.85, fill=NAVY, line=None,
        paras=[[("Fusion AI", {"bold": True, "size": 11})], [("confidence 0–100%", {"size": 8.5})],
               [("trained on planted events", {"size": 7.5, "italic": True})]],
        color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
    box(s, 7.12, 3.0, 1.2, 0.85, fill=CYAN, line=None,
        paras=[[("Budget-aware", {"bold": True, "size": 10.5})], [("ranker", {"bold": True, "size": 10.5})],
               [("top 20 · cooldown", {"size": 8.5})]],
        color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
    arrow(s, 7.72, 2.75, 7.72, 3.0, color=NAVY)

    col_label(8.5, 1.05, "OUTPUTS")
    outs = [("Top-20 list\n+ reasons", GREEN), ("Manager\nscreen", GREEN), ("evaluate.py", NAVY), ("₹ report", ORANGE)]
    for i, (lbl, c) in enumerate(outs):
        box(s, 8.5, 1.58 + i * 0.6, 1.05, 0.5, fill=WHITE, line=c, line_w=1.5,
            paras=[lbl], size=9, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)

    for i in range(4):
        arrow(s, 5.15, 1.8 + i * 0.55, 5.42, 1.83 if i == 0 else 2.6 + (i - 1) * 0.35, color=GREY, width=1.25)
    arrow(s, 6.87, 3.0, 7.12, 2.4, color=NAVY)
    for i in range(4):
        arrow(s, 8.32, 3.42, 8.5, 1.83 + i * 0.6, color=GREY, width=1.1)

    box(s, 4.05, 4.3, 5.5, 0.36, fill=PALE_GREEN, line=GREEN, line_w=1,
        paras=[[("↺ Feedback loop: ", {"bold": True, "color": GREEN}),
                ("manager taps Empty / Found / Misplaced → model retrains weekly", {})]],
        size=9.5, anchor=MSO_ANCHOR.MIDDLE, align=PP_ALIGN.CENTER)

    text(s, 0.4, 4.88, 1.2, 0.32, ["Tech stack:"], size=10.5, bold=True, color=NAVY, anchor=MSO_ANCHOR.MIDDLE)
    x = 1.45
    for t in ["Python", "pandas", "LightGBM", "SciPy / statsmodels", "Streamlit", "Plotly"]:
        w = 0.25 + 0.075 * len(t)
        box(s, x, 4.9, w, 0.3, fill=LIGHT, line=BORDER, radius=0.5, paras=[t], size=9.5, bold=True,
            color=NAVY, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.02, 0))
        x += w + 0.1
    text(s, x + 0.05, 4.88, 9.6 - x, 0.32, ["Runs on a laptop"],
         size=9.5, color=GREY, italic=True, anchor=MSO_ANCHOR.MIDDLE)


def challenge_row(s, y, n, title, problem, fix):
    box(s, 0.4, y, 1.15, 0.3, fill=NAVY, radius=0.5, paras=[f"Challenge {n}"], size=10, bold=True,
        color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0, 0))
    text(s, 1.65, y - 0.03, 4.0, 0.35, [title], size=14, bold=True, color=NAVY)


def slide_challenges(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Challenges & Mitigation", 5)

    # Challenge 1
    challenge_row(s, 0.98, 1, "Slow sellers look like phantoms", "", "")
    text(s, 0.4, 1.36, 5.95, 1.25,
         [[("Problem: ", {"bold": True, "color": RED}),
           ("a spice that sells once a month has many normal zero days, so a fixed 'N days' rule floods the list.", {})],
          [("Our fix (adaptive N): ", {"bold": True, "color": GREEN}),
           ("alert only when that many zero days would happen <1% of the time ", {}),
           ("for that product", {"bold": True}),
           (", given weekday, season & promos. Milk is flagged in 1 day, shampoo in 2, a slow spice almost never.", {})]],
         size=11, space_after=4)
    picture(s, ASSETS / "adaptive_n.png", 6.55, 0.9, w=3.05)
    box(s, 0.4, 2.67, 9.2, 0.02, fill=BORDER, shape=MSO_SHAPE.RECTANGLE)

    # Challenge 2
    challenge_row(s, 2.78, 2, "No answer key to learn from", "", "")
    text(s, 0.4, 3.13, 4.85, 1.0,
         [[("Problem: ", {"bold": True, "color": RED}), ("real labels are hidden; physical audits are expensive.", {})],
          [("Our fix (fire-drill training): ", {"bold": True, "color": GREEN}),
           ("plant realistic fake problems into healthy history and learn from them. Hidden labels used ", {}),
           ("once", {"bold": True}), (", for the final score, so there's no overfitting.", {})]],
         size=11, space_after=4)
    drill = [("Healthy\nhistory", LIGHT, DARK), ("Plant fake\nproblems", PALE_RED, RED),
             ("Model learns\nthe patterns", PALE_BLUE, NAVY), ("Score once\non real labels", PALE_GREEN, GREEN)]
    x = 5.4
    for i, (lbl, bg, c) in enumerate(drill):
        box(s, x, 3.1, 0.95, 0.75, fill=bg, line=c, line_w=1.25, paras=[lbl], size=9.5, bold=True,
            color=c, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.02, 0.02))
        if i < 3:
            arrow(s, x + 0.96, 3.47, x + 1.1, 3.47, color=c, width=1.75)
        x += 1.1
    box(s, 0.4, 4.0, 9.2, 0.02, fill=BORDER, shape=MSO_SHAPE.RECTANGLE)

    # Challenge 3
    challenge_row(s, 4.1, 3, "Many things look like 'zero sales'", "", "")
    text(s, 0.4, 4.45, 4.55, 0.85,
         [[("Problem: ", {"bold": True, "color": RED}), ("holidays, store closures, delisting, misplacement.", {})],
          [("Our fix: ", {"bold": True, "color": GREEN}),
           ("peer-store & same-store checks rule out demand drops; ", {}),
           ("signal shapes", {"bold": True}), (" separate the 3 causes (stretch goal).", {})]],
         size=10.5, space_after=3)
    picture(s, ASSETS / "fingerprints.png", 5.05, 4.08, w=4.55)


def slide_usp(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Unique Selling Proposition (USP)", 6)
    diffs = [("🔍", "5 clues, not 1",
              "Combines 5 research-backed signals: forecast surprise, other stores, switch-off day, "
              "frozen stock, repeat pattern. Every existing method uses just one."),
             ("🧯", "Learns without answers",
              "Fire-drill training on planted problems, so it works in a new store from day one. "
              "No costly audits or labelled data needed."),
             ("🎯", "Explains & fixes, in budget",
              "Exactly 20 checks a day. Each has a plain-English reason, a chart, the likely cause "
              "and the stock correction ('set 6 → 0').")]
    for i, (icon, title, body) in enumerate(diffs):
        x = 0.4 + i * 3.1
        box(s, x, 0.98, 2.95, 0.07, fill=CYAN, shape=MSO_SHAPE.RECTANGLE)
        text(s, x, 1.1, 2.95, 0.4, [[(icon + "  ", {"size": 16}), (title, {})]], size=14, bold=True, color=NAVY,
             align=PP_ALIGN.CENTER)
        text(s, x + 0.05, 1.52, 2.85, 1.15, [body], size=10.5, align=PP_ALIGN.CENTER)

    section(s, 0.4, 2.62, 9, "Competitive Advantage Summary", size=14)
    cols = ["", "Simple rules\n(fixed N days)", "Research\nmethods", "Enterprise\nsuites (RELEX)",
            "Robots /\ncameras", "ShelfTruth"]
    Y, N, P = ("✔", GREEN), ("✘", RED), ("◐", ORANGE)
    rows = [("Works with existing data only (no hardware)", [Y, Y, Y, N, Y]),
            ("Adapts to slow sellers, promos, weekdays", [N, P, Y, Y, Y]),
            ("Explains every alert in plain English", [N, N, P, P, Y]),
            ("Tells phantom vs misplaced vs delisted", [N, N, N, P, Y]),
            ("Affordable & transparent for Indian chains", [Y, Y, N, N, Y])]
    tbl_shape = s.shapes.add_table(len(rows) + 1, len(cols), Inches(0.4), Inches(2.98), Inches(9.2), Inches(2.2))
    tbl = tbl_shape.table
    tbl.first_row = True
    tbl.horz_banding = False
    widths = [3.35, 1.17, 1.17, 1.17, 1.17, 1.17]
    for i, w in enumerate(widths):
        tbl.columns[i].width = Inches(w)
    tbl.rows[0].height = Inches(0.45)
    for r in range(1, len(rows) + 1):
        tbl.rows[r].height = Inches(0.34)

    def set_cell(cell, paras, fill, **kw):
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill
        cell.margin_top = cell.margin_bottom = Inches(0.02)
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.text_frame.paragraphs[0].text = ""
        fill_text(cell.text_frame, paras, anchor=MSO_ANCHOR.MIDDLE, margins=(0.06, 0.01), space_after=0, **kw)

    for c, name in enumerate(cols):
        hi = c == len(cols) - 1
        set_cell(tbl.cell(0, c), [name], CYAN if hi else NAVY, size=9.5, bold=True, color=WHITE,
                 align=PP_ALIGN.CENTER)
    for r, (cap, marks) in enumerate(rows, start=1):
        bg = WHITE if r % 2 else LIGHT
        set_cell(tbl.cell(r, 0), [cap], bg, size=10, color=DARK, bold=False)
        for c, (sym, col) in enumerate(marks, start=1):
            hi = c == len(cols) - 1
            set_cell(tbl.cell(r, c), [sym], PALE_BLUE if hi else bg, size=13, color=col, bold=True,
                     align=PP_ALIGN.CENTER)


def slide_impact(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Business Impact & How We Prove It", 7)

    section(s, 0.4, 0.92, 4.5, "How we prove it (evaluate.py)", size=14)
    metrics = [("Precision@20", "Of the 20 shelves flagged per store-day, how many were truly empty", NAVY),
               ("Recall", "Of all real phantom stock-outs, how many we caught", CYAN),
               ("Days-to-detect", "How fast we catch it. Target: under 5 days (today: weeks)", GREEN)]
    for i, (k, v, c) in enumerate(metrics):
        y = 1.3 + i * 0.58
        box(s, 0.4, y, 1.45, 0.5, fill=c, paras=[k], size=11.5, bold=True, color=WHITE,
            align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.02, 0))
        text(s, 1.95, y, 2.85, 0.52, [v], size=10, anchor=MSO_ANCHOR.MIDDLE)

    text(s, 0.4, 3.08, 4.5, 0.3, [[("Proof ladder: ", {"bold": True, "color": NAVY}),
                                   ("each step must beat the one before (illustrative)", {"italic": True, "color": GREY})]],
         size=11)
    ladder = [("Random\n≈3%", GREY), ("Fixed\nN = 7", RGBColor(0x9A, 0xA5, 0xB1)), ("+ Adaptive\nN", CYAN),
              ("+ Peers &\nswitch-off", RGBColor(0x2E, 0x86, 0xC1)), ("+ Stock &\nrepeat", RGBColor(0x2A, 0x5A, 0xA6)),
              ("Full\nShelfTruth", NAVY)]
    base_y = 5.2
    for i, (lbl, c) in enumerate(ladder):
        h = 0.45 + i * 0.25
        x = 0.4 + i * 0.75
        box(s, x, base_y - h, 0.7, h, fill=c, shape=MSO_SHAPE.RECTANGLE, paras=[lbl], size=8, bold=True,
            color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM, margins=(0.01, 0.03), space_after=0)

    section(s, 5.15, 0.92, 4.5, "Annual ₹ recovered: 25 stores (arithmetic)", size=14)
    rows = [("Product-store pairs", "800 × 25", "20,000"),
            ("Phantom days / year", "20,000 × 365 × 3%", "2.19 lakh"),
            ("Phantom events / year", "÷ 21 days avg. if unnoticed", "≈ 10,430"),
            ("Events we catch", "× 70% recall", "≈ 7,300"),
            ("Selling days saved", "× (21 − 5) days earlier", "1.17 lakh"),
            ("Revenue recovered", "× 1.5 units × ₹250", "₹4.38 Cr"),
            ("Gross profit", "× 25% margin", "₹1.10 Cr"),
            ("Staff time for checks", "20 × 25 × 365 × 2 min × ₹150/h", "− ₹9 L")]
    y = 1.3
    for i, (a, b, c) in enumerate(rows):
        bg = WHITE if i % 2 else LIGHT
        box(s, 5.15, y, 4.45, 0.3, fill=bg, shape=MSO_SHAPE.RECTANGLE)
        text(s, 5.2, y, 1.6, 0.3, [a], size=9.5, bold=True, color=NAVY, anchor=MSO_ANCHOR.MIDDLE)
        text(s, 6.75, y, 1.85, 0.3, [b], size=9, color=GREY, anchor=MSO_ANCHOR.MIDDLE)
        text(s, 8.55, y, 1.0, 0.3, [c], size=10, bold=True, color=DARK, align=PP_ALIGN.RIGHT,
             anchor=MSO_ANCHOR.MIDDLE)
        y += 0.3
    box(s, 5.15, y + 0.08, 4.45, 0.55, fill=GREEN,
        paras=[[("Net ≈ ₹1 crore / year", {"size": 17, "bold": True})],
               [("≈ ₹4 lakh per store per year · no hardware cost", {"size": 10})]],
        color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)
    text(s, 5.15, y + 0.68, 4.45, 0.55,
         [[("Conservative: ", {"bold": True, "color": GREEN}),
           ("≈1–2% sales lift vs 2–11% seen in research. Illustrative inputs; final numbers will be "
            "computed from the dataset & backtest.", {})]],
         size=8.5, color=GREY)


def slide_demo(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Demo & POC Video", 8)
    section(s, 0.4, 0.92, 3, "Live Demonstration")
    steps = [("Pick", "store & date"), ("See", "today's 20 shelves, ranked by confidence"),
             ("Click", "any item to see its sales-vs-stock chart + which clues fired"),
             ("Tap", "Empty / Found / Misplaced, and the model learns")]
    y = 1.35
    for i, (k, v) in enumerate(steps):
        circle_num(s, 0.4, y + 0.02, 0.38, str(i + 1), fill=CYAN if i % 2 else NAVY, size=12)
        text(s, 0.88, y - 0.04, 2.1, 0.7, [[(k + " ", {"bold": True, "color": NAVY}), (v, {})]], size=11)
        y += 0.72
    box(s, 0.4, 4.3, 2.55, 0.9, fill=PALE_BLUE,
        paras=[[("Why managers trust it: ", {"bold": True, "color": NAVY}),
                ("they see the system claiming 6 units while sales sit at zero inside the 'should sell ~4' band.", {})]],
        size=9.5, anchor=MSO_ANCHOR.MIDDLE)

    pic = picture(s, ASSETS / "dashboard_mock.png", 3.15, 0.95, w=6.45)
    pic.line.color.rgb = BORDER
    pic.line.width = Pt(1)
    box(s, 3.15, 4.58, 6.45, 0.62, fill=NAVY,
        paras=[[("▶  Demo / POC video: ", {"bold": True, "color": CYAN}), ("[Insert video link]", {"bold": True})],
               [("Prototype UI mockup with illustrative data · built in Streamlit + Plotly", {"size": 9, "italic": True})]],
        size=12, color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, space_after=0)


def slide_refs(prs):
    s = prs.slides.add_slide(prs.slide_layouts[0])
    header(s, "Research Backing (Appendix)", 9)
    refs = [
        ("Inventory Record Inaccuracy: An Empirical Analysis. DeHoratius & Raman, Mgmt Science 2008",
         "https://pubsonline.informs.org/doi/10.1287/mnsc.1070.0789", "65% of records wrong"),
        ("Retail Inventory Mgmt When Records Are Inaccurate. DeHoratius, Mersereau, Schrage, MSOM 2008",
         "https://pubsonline.informs.org/doi/10.1287/msom.1070.0203", "Clue ④ stock belief"),
        ("Fixing Inventory Inaccuracies at Scale. Farias, Li, Peng (MIT), arXiv 2006.13126",
         "https://arxiv.org/pdf/2006.13126", "Clue ② peer stores"),
        ("A Hidden Markov Model to Detect On-Shelf OOS Using POS Data. Montoya & Gonzalez, MSOM 2019",
         "https://pubsonline.informs.org/doi/abs/10.1287/msom.2018.0732", "Clue ③ switch-off"),
        ("Detection of Phantom Inventories Using a Bayesian Approach. MIT thesis",
         "https://dspace.mit.edu/entities/publication/3869cd6f-ce70-4537-a682-33ee76b3c64d", "Clue ① zero-run odds"),
        ("Overstated Perpetual Inventory detection. Walmart, US Patent 11,257,016",
         "https://patents.justia.com/patent/11257016", "Clue ⑤ repeat pattern"),
        ("Bayesian Online Changepoint Detection. Adams & MacKay 2007",
         "https://arxiv.org/pdf/0710.3742", "Event start date"),
        ("Effect of Product Variety & Inventory on Sales (misplaced items). Ton & Raman, POM 2010",
         "https://onlinelibrary.wiley.com/doi/10.1111/j.1937-5956.2010.01120.x", "Misplaced class"),
        ("Rule-based OOS detection from POS data. Papakiriakopoulos et al., DSS 2009",
         "https://dl.acm.org/doi/10.1016/j.dss.2008.11.004", "Needed audits; we don't"),
        ("Inventory record inaccuracy in grocery retailing. arXiv 2506.05357 (2025)",
         "https://arxiv.org/pdf/2506.05357", "Audits → ~11% sales lift"),
        ("Fixing Inventory Distortion 2025. IHL Group",
         "https://www.ihlservices.com/product/fixing-inventory-distortion-whos-winning-whos-failing-whats-working/",
         "$690B empty shelves"),
        ("Retail Out-of-Stocks: Worldwide Study. Gruen, Corsten, Bharadwaj (GMA 2002)",
         "https://www.supplychain247.com/images/pdfs/GMA_2002_Worldwide_OOS_Study.pdf", "8.3% OOS; 31% switch store"),
        ("Organised retail to reach $230B by 2030. Deloitte–RAI (Economic Times)",
         "https://economictimes.indiatimes.com/industry/services/retail/organised-retail-set-to-reach-230-billion-by-2030-deloitte-rai-report/articleshow/118603575.cms",
         "India market"),
        ("RELEX True Inventory: industry benchmark",
         "https://www.relexsolutions.com/resources/phantom-inventory/", "Closed enterprise suite"),
    ]
    half = (len(refs) + 1) // 2
    for col in range(2):
        paras = []
        for title, url, tag in refs[col * half:(col + 1) * half]:
            paras.append({"runs": [(title, {"link": url, "color": NAVY, "bold": True})], "space_after": 0})
            paras.append({"runs": [("→ " + tag, {"color": GREY, "italic": True})], "space_after": 6})
        text(s, 0.4 + col * 4.65, 0.98, 4.5, 4.3, paras, size=10.5)


def build():
    prs = Presentation(str(TEMPLATE))
    sld_ids = prs.slides._sldIdLst
    for sld_id in list(sld_ids):
        prs.part.drop_rel(sld_id.rId)
        sld_ids.remove(sld_id)

    slide_title(prs)
    slide_use_case(prs)
    slide_solution(prs)
    slide_architecture(prs)
    slide_challenges(prs)
    slide_usp(prs)
    slide_impact(prs)
    slide_demo(prs)
    slide_refs(prs)
    prs.save(str(OUT))
    print("saved", OUT)


if __name__ == "__main__":
    build()
