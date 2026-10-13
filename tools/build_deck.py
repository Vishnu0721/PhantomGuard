"""Fills the Round 1 template with the ShelfTruth solution (Times New Roman, justified body text)."""
import sys

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

TEMPLATE, OUT, MOCKUP = sys.argv[1], sys.argv[2], sys.argv[3]
FONT = "Times New Roman"
J = PP_ALIGN.JUSTIFY
C = PP_ALIGN.CENTER
L = PP_ALIGN.LEFT

NAVY = RGBColor(0x1F, 0x47, 0x88)
BLUE = RGBColor(0x00, 0xA4, 0xEF)
DARK = RGBColor(0x2D, 0x2D, 0x2D)
LIGHT = RGBColor(0xF5, 0xF5, 0xF5)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
PALE = RGBColor(0xE8, 0xF4, 0xFD)
RED = RGBColor(0xE7, 0x4C, 0x3C)
PALE_RED = RGBColor(0xFD, 0xED, 0xEC)
GREEN = RGBColor(0x2E, 0x9E, 0x5B)
PALE_GREEN = RGBColor(0xEA, 0xF7, 0xEF)
ORANGE = RGBColor(0xF3, 0x9C, 0x12)
PALE_ORANGE = RGBColor(0xFE, 0xF5, 0xE7)
GREY = RGBColor(0x7F, 0x8C, 0x8D)

prs = Presentation(TEMPLATE)


def shape(slide, name):
    return next(s for s in slide.shapes if s.name == name)


def remove(sh):
    sh._element.getparent().remove(sh._element)


def set_geom(sh, x=None, y=None, w=None, h=None):
    for attr, v in (("left", x), ("top", y), ("width", w), ("height", h)):
        if v is not None:
            setattr(sh, attr, Inches(v))


def _bullet(p, on):
    pPr = p._p.get_or_add_pPr()
    for tag in ("a:buNone", "a:buChar", "a:buAutoNum", "a:buSzPct"):
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    if on:
        pPr.set("marL", "200000")
        pPr.set("indent", "-200000")
        etree.SubElement(pPr, qn("a:buSzPct")).set("val", "100000")
        etree.SubElement(pPr, qn("a:buChar")).set("char", "\u2022")
    else:
        pPr.set("marL", "0")
        pPr.set("indent", "0")
        etree.SubElement(pPr, qn("a:buNone"))


def write(sh, paras, size, color=DARK, bullet=False, align=J, space_after=3, anchor=None):
    """paras: list of paragraphs; each is a str or a list of (text, bold, color|None) runs."""
    tf = sh.text_frame
    tf.word_wrap = True
    if anchor is not None:
        tf.vertical_anchor = anchor
    for p in list(tf.paragraphs)[1:]:
        p._p.getparent().remove(p._p)
    first = tf.paragraphs[0]
    for r in list(first.runs):
        r._r.getparent().remove(r._r)
    for i, para in enumerate(paras):
        p = first if i == 0 else tf.add_paragraph()
        _bullet(p, bullet)
        p.alignment = align
        p.space_after = Pt(space_after)
        for text, bold, col in ([(para, False, None)] if isinstance(para, str) else para):
            r = p.add_run()
            r.text = text
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = col or color


def box(slide, x, y, w, h, text="", fill=LIGHT, line=None, size=10, color=DARK, bold=False,
        shp=MSO_SHAPE.ROUNDED_RECTANGLE, align=C, anchor=MSO_ANCHOR.MIDDLE, paras=None, margin=0.06,
        line_w=1.25, space_after=0):
    s = slide.shapes.add_shape(shp, Inches(x), Inches(y), Inches(w), Inches(h))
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
    tf = s.text_frame
    tf.margin_left = tf.margin_right = Inches(margin)
    tf.margin_top = tf.margin_bottom = Inches(0.03)
    if shp == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = 0.1
    write(s, paras if paras is not None else [[(text, bold, color)]], size, color=color, align=align,
          space_after=space_after, anchor=anchor)
    return s


def badge(slide, x, y, d, text, fill=NAVY, size=12):
    return box(slide, x, y, d, d, text, fill=fill, size=size, color=WHITE, bold=True, shp=MSO_SHAPE.OVAL,
               margin=0)


def arrow(slide, x1, y1, x2, y2, color=NAVY, width=1.75):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    etree.SubElement(c.line._get_or_add_ln(), qn("a:tailEnd")).set("type", "triangle")
    return c


def card(slide, x, y, w, h, title, body, accent, fill=WHITE, tsize=12, bsize=10):
    box(slide, x, y, w, h, fill=fill, line=RGBColor(0xD6, 0xDE, 0xEA), line_w=0.75)
    box(slide, x, y, 0.07, h, fill=accent, shp=MSO_SHAPE.RECTANGLE)
    box(slide, x + 0.14, y + 0.05, w - 0.22, h - 0.1, fill=None, align=J, anchor=MSO_ANCHOR.TOP,
        paras=[[(title, True, accent)], [(body, False, DARK)]], size=bsize, margin=0.02, space_after=2)


def matrix(slide, x, y, w, h, rows, col_w, size=8.5):
    t = slide.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(h)).table
    for j, cw in enumerate(col_w):
        t.columns[j].width = Inches(cw)
    palette = {"Yes": (PALE_GREEN, GREEN), "No": (PALE_RED, RED), "Partial": (PALE_ORANGE, ORANGE),
               "n/a": (LIGHT, GREY)}
    last = len(rows[0]) - 1
    for i, row in enumerate(rows):
        t.rows[i].height = Inches(h / len(rows))
        for j, val in enumerate(row):
            cell = t.cell(i, j)
            cell.margin_left = cell.margin_right = Inches(0.04)
            cell.margin_top = cell.margin_bottom = Inches(0.01)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if i == 0:
                cell.fill.fore_color.rgb = BLUE if j == last else NAVY
                write(cell, [[(val, True, WHITE)]], size, align=C if j else L, space_after=0)
            elif j == 0:
                cell.fill.fore_color.rgb = WHITE if i % 2 else LIGHT
                write(cell, [[(val, True, DARK)]], size, align=L, space_after=0)
            else:
                bg, fg = palette.get(val, (WHITE, DARK))
                cell.fill.fore_color.rgb = bg
                write(cell, [[(val, True, fg)]], size, align=C, space_after=0)
    return t


def apply_font_everywhere(prs):
    """Force Times New Roman on every run, including template text and table cells."""
    for slide in prs.slides:
        for el in slide.shapes._spTree.iter(qn("a:rPr"), qn("a:endParaRPr"), qn("a:defRPr")):
            for tag in ("a:latin", "a:ea", "a:cs"):
                for node in el.findall(qn(tag)):
                    el.remove(node)
            for tag in ("a:latin", "a:ea", "a:cs"):
                etree.SubElement(el, qn(tag)).set("typeface", FONT)
            # schema order: fill elements must precede latin/ea/cs
            for fill_tag in ("a:solidFill", "a:noFill"):
                f = el.find(qn(fill_tag))
                if f is not None:
                    el.remove(f)
                    el.insert(0, f)


s1, s2, s3, s4, s5, s6, s7 = prs.slides

# =============== Slide 1: title ===============
track = shape(s1, "Text 7")
set_geom(track, w=4.2)
write(track, [[("R1 - The Phantom Stock-Out Detector", False, WHITE)]], 16, align=L)
write(shape(s1, "Text 9"), [[("11/10/2026", False, WHITE)]], 18, align=L)
tag = s1.shapes.add_textbox(Inches(0.5), Inches(2.33), Inches(9.0), Inches(0.4))
write(tag, [[("ShelfTruth", True, WHITE),
             (" - an AI detective that finds empty shelves the system can't see", False, LIGHT)]], 16, align=C)

# =============== Slide 2: use case ===============
set_geom(shape(s2, "Text 2"), y=0.92)
p_text = shape(s2, "Text 3")
set_geom(p_text, x=0.6, y=1.3, w=5.7, h=1.1)
write(p_text, [
    [("The pain: ", True, NAVY), ("the system says 6 units are in stock, but the shelf is empty (stolen, lost or "
                                  "misplaced). No reorder is triggered and the website still says \"in stock\".",
                                  False, None)],
    [("Who is affected: ", True, NAVY), ("store managers, replenishment teams, online shoppers and brands - "
                                         "31% of shoppers facing an empty shelf switch stores, 9% buy nothing.",
                                         False, None)],
], 11.5, bullet=True, space_after=3)

chain = [("Units stolen\nor lost", NAVY), ("System still\nshows 6 units", BLUE),
         ("No reorder; online\nsays \"in stock\"", ORANGE), ("Sales silently\n0 for weeks", RED)]
cw_, gap_, cx = 1.28, 0.21, 0.6
for i, (t, col) in enumerate(chain):
    x = cx + i * (cw_ + gap_)
    box(s2, x, 2.45, cw_, 0.58, t, fill=col, size=10, color=WHITE, bold=True, margin=0.03)
    if i < len(chain) - 1:
        arrow(s2, x + cw_ + 0.02, 2.74, x + cw_ + gap_ - 0.02, 2.74, color=DARK)
cap = s2.shapes.add_textbox(Inches(0.6), Inches(3.03), Inches(5.8), Inches(0.25))
write(cap, [[("The invisible leak: nothing in the system raises an alarm", False, GREY)]], 9, align=C)

stats = [("65%", "of store stock records are wrong", "DeHoratius & Raman, 2008"),
         ("$690B", "lost every year to empty shelves", "IHL Group, 2025"),
         ("2-11%", "sales lift when records are fixed", "Rekik et al.; arXiv 2025")]
for i, (big, txt, src) in enumerate(stats):
    y = 1.0 + i * 0.7
    box(s2, 6.55, y, 2.95, 0.62, fill=LIGHT)
    box(s2, 6.55, y, 0.08, 0.62, fill=BLUE, shp=MSO_SHAPE.RECTANGLE)
    box(s2, 6.66, y, 1.05, 0.62, big, fill=None, size=20, color=NAVY, bold=True)
    box(s2, 7.7, y + 0.02, 1.78, 0.58, fill=None, align=L, paras=[[(txt, True, DARK)], [(src, False, GREY)]],
        size=9.5)

set_geom(shape(s2, "Text 4"), y=3.25)
m_text = shape(s2, "Text 5")
set_geom(m_text, x=0.6, y=3.65, w=5.3, h=1.8)
write(m_text, [
    [("Market size: ", True, NAVY), ("inventory distortion costs retail $1.77T a year; Indian chains report rising "
                                     "shrinkage (Trent 0.22% to 0.41%, V-Mart 0.5% of sales, FY24).", False, None)],
    [("Target users: ", True, NAVY), ("multi-store grocery, FMCG and pharmacy chains - store managers and "
                                      "loss-prevention teams.", False, None)],
    [("Competition: ", True, NAVY), ("RELEX (closed, costly), robots / cameras such as Simbe and Scandit "
                                     "(hardware), simple N-day rules (noisy).", False, None)],
], 10.5, bullet=True, space_after=3)

box(s2, 6.1, 3.25, 3.4, 2.2, fill=PALE, line=BLUE)
box(s2, 6.1, 3.25, 3.4, 0.34, "Annual Rupees Recovered (25 stores)", fill=NAVY, size=11.5, color=WHITE,
    bold=True, shp=MSO_SHAPE.RECTANGLE)
box(s2, 6.18, 3.62, 3.25, 1.8, fill=None, align=L, anchor=MSO_ANCHOR.TOP, size=10, margin=0.04, paras=[
    [("20,000 SKU-stores x 365 x 3% / 21 days", False, DARK)],
    [("   = 10,430 phantom events / year", True, NAVY)],
    [("x 70% caught x 16 days earlier", False, DARK)],
    [("   = 1,16,800 product-days of sales saved", True, NAVY)],
    [("x 1.5 units x Rs 250 = Rs 4.38 Cr revenue", False, DARK)],
    [("x 25% margin = Rs 1.10 Cr - Rs 9 L staff time", False, DARK)],
    [("= ~Rs 1 Cr net / year (~Rs 4 L per store)", True, GREEN)],
    [("Illustrative inputs; final figures from dataset", False, GREY)],
])

# =============== Slide 3: proposed solution ===============
set_geom(shape(s3, "Text 2"), y=0.92)
remove(shape(s3, "Text 3"))
remove(shape(s3, "Text 4"))
cards = [
    ("What it is", "A daily \"go check this shelf\" list: the 20 SKUs per store most likely to be empty while the "
                   "system still shows stock - each with a confidence score, a reason and a fix.", NAVY),
    ("How it works", "Five research-backed clues per SKU-store-day - should-have-sold surprise (SKU-specific N), "
                     "peer stores, change day, frozen stock and repeat pattern - fused by an AI model into one "
                     "confidence score.", BLUE),
    ("Key features", "Plain-English reason, sales-vs-stock chart, estimated real stock and fix (\"set 6 to 0, "
                     "reorder\"), cause type (phantom / misplaced / delisted), 20-per-store budget, 7-day "
                     "cooldown.", GREEN),
    ("Why it is unique", "Fuses five methods where others use one, learns without labels by planting fake "
                         "problems, and slow-moving items never flood the list.", ORANGE),
]
for i, (t, b, col) in enumerate(cards):
    card(s3, 0.5 + (i % 2) * 4.55, 1.33 + (i // 2) * 1.25, 4.45, 1.15, t, b, col, bsize=10.5)

flow = [("Daily Data", "sales, stock, promos, stores", NAVY),
        ("5 Clues", "per SKU-store-day", BLUE),
        ("AI Confidence", "0-100% + cause type", NAVY),
        ("Top-20 List", "reason, chart, fix", BLUE),
        ("Manager Checks", "1-tap feedback", GREEN)]
bw, gap, y0 = 1.55, 0.22, 3.98
for i, (title, sub, col) in enumerate(flow):
    x = 0.5 + i * (bw + gap)
    box(s3, x, y0, bw, 0.8, fill=col, paras=[[(title, True, WHITE)], [(sub, False, WHITE)]], size=11)
    badge(s3, x + bw / 2 - 0.15, y0 - 0.17, 0.3, str(i + 1), fill=ORANGE, size=10)
    if i < len(flow) - 1:
        arrow(s3, x + bw + 0.02, y0 + 0.4, x + bw + gap - 0.02, y0 + 0.4)
fb = s3.shapes.add_textbox(Inches(0.5), Inches(4.9), Inches(8.95), Inches(0.3))
write(fb, [[("Manager feedback (Empty / Found / Misplaced) retrains the model every week - it gets smarter over "
             "time", False, GREY)]], 10, align=C)

# =============== Slide 4: design steps & architecture ===============
set_geom(shape(s4, "Text 2"), x=0.5, y=0.92)
remove(shape(s4, "Text 3"))
step_items = [
    ("Data prep", "join sales, stock, promo calendar and store master; detect deliveries from stock jumps."),
    ("Expected demand", "forecast normal sales per SKU-store-day (weekday, season, promo, holiday, store type), "
                        "trained only on clean days."),
    ("5 clue engines", "zero-run surprise (adaptive N), peer-store check, change-day filter, Bayesian stock "
                       "belief, repeat-plateau pattern."),
    ("Self-training", "plant fake phantom / misplaced / delisted events, train LightGBM for a calibrated "
                      "confidence."),
    ("Ranker", "top 20 per store-day, 7-day cooldown, optional Rs-at-risk mode, plain-English reason."),
    ("evaluate.py", "precision@20 per store-day, recall, days-to-detect; train months 1-12, test 13-18."),
    ("Delivery", "Streamlit manager screen and rupee savings notebook."),
]
for i, (a, b) in enumerate(step_items):
    y = 1.36 + i * 0.5
    badge(s4, 0.5, y + 0.04, 0.3, str(i + 1), fill=NAVY if i % 2 == 0 else BLUE, size=11)
    tb = s4.shapes.add_textbox(Inches(0.88), Inches(y - 0.02), Inches(4.2), Inches(0.5))
    tb.text_frame.margin_top = Inches(0.0)
    write(tb, [[(a + ": ", True, NAVY), (b, False, None)]], 10, space_after=0)
chips = ["Python", "pandas", "statsmodels", "LightGBM", "Streamlit", "Plotly"]
x = 0.5
for c_ in chips:
    w = 0.12 + 0.075 * len(c_)
    box(s4, x, 5.0, w, 0.27, c_, fill=PALE, line=BLUE, size=9, color=NAVY, bold=True, line_w=0.75, margin=0.02)
    x += w + 0.07

set_geom(shape(s4, "Text 4"), x=5.3, y=0.92)
a_box = shape(s4, "Text 5")
set_geom(a_box, x=5.25, y=1.33, w=4.3, h=4.1)
write(a_box, [""], 8)
X0, W = 5.35, 4.1
iw = (W - 0.3) / 4
for i, t in enumerate(["Sales", "Stock", "Promos", "Stores"]):
    box(s4, X0 + i * (iw + 0.1), 1.42, iw, 0.36, t, fill=WHITE, line=NAVY, size=10, color=NAVY, bold=True)
arrow(s4, X0 + W / 2, 1.8, X0 + W / 2, 1.95)
box(s4, X0, 1.96, W, 0.4, fill=NAVY, size=10.5,
    paras=[[("Expected-Demand Forecast", True, WHITE), ("  (what normal looks like)", False, WHITE)]])
arrow(s4, X0 + W / 2, 2.37, X0 + W / 2, 2.52)
box(s4, X0, 2.53, W, 0.82, fill=PALE, line=BLUE)
box(s4, X0, 2.54, W, 0.22, "5 Clue Engines", fill=None, size=10, color=NAVY, bold=True)
clue_w = (W - 0.1 - 0.06 * 4) / 5
for i, c_ in enumerate(["Zero-run\nsurprise", "Peer\nstores", "Change\nday", "Stock\nbelief", "Repeat\npattern"]):
    box(s4, X0 + 0.05 + i * (clue_w + 0.06), 2.79, clue_w, 0.5, c_, fill=BLUE, size=9, color=WHITE, bold=True,
        margin=0.02)
arrow(s4, X0 + 1.4, 3.36, X0 + 1.4, 3.51)
box(s4, X0, 3.52, 2.8, 0.42, fill=NAVY, size=10,
    paras=[[("Fusion Model (LightGBM)", True, WHITE)], [("calibrated confidence + cause", False, WHITE)]])
box(s4, X0 + 2.95, 3.52, W - 2.95, 0.42, fill=WHITE, line=ORANGE, size=9,
    paras=[[("Planted events", True, ORANGE)], [("training data", False, DARK)]])
arrow(s4, X0 + 2.94, 3.73, X0 + 2.82, 3.73, color=ORANGE)
arrow(s4, X0 + 1.4, 3.95, X0 + 1.4, 4.1)
box(s4, X0, 4.11, W, 0.38, fill=GREEN, size=10.5,
    paras=[[("Ranker: ", True, WHITE), ("top-20 / store / day, cooldown, reasons", False, WHITE)]])
arrow(s4, X0 + W / 2, 4.5, X0 + W / 2, 4.65)
for i, t in enumerate(["Daily\nchecklist", "Manager\nscreen", "evaluate\n.py", "Rs savings\nreport"]):
    box(s4, X0 + i * (iw + 0.1), 4.66, iw, 0.62, t, fill=WHITE, line=GREEN, size=9.5, color=GREEN, bold=True)

# =============== Slide 5: challenges ===============
for n in ("Text 2", "Text 3", "Shape 4", "Text 5", "Text 6", "Shape 7", "Text 8", "Text 9"):
    remove(shape(s5, n))
challenges = [
    ("Slow-moving SKUs create false alarms",
     "A spice that sells once a month has many normal zero-sales days that look like an empty shelf.",
     "No fixed N: we compute \"how unlikely is this silence?\" from each SKU's own expected sales (weekday, promo "
     "and season aware). Milk is flagged after 1 day, shampoo after ~2, slow items only when truly abnormal."),
    ("No ground-truth labels to learn from",
     "The real phantom labels are hidden, and physical audits to create labels are expensive.",
     "Self-training \"fire drill\": we plant realistic phantom, misplaced and delisted events in clean history "
     "and train on them. Hidden labels are used only once, for the final score - no overfitting."),
    ("Look-alike causes and manager trust",
     "Promo endings, holidays, closures, delisting and supply gaps also cause zero sales; unclear alerts get "
     "ignored.",
     "Peer-store and same-store checks rule out demand drops; promo and holiday calendars feed the forecast. "
     "Every alert has a reason, chart and fix, capped at 20 per store with a 7-day cooldown."),
]
for k, (title, prob, mit) in enumerate(challenges):
    top = 0.92 + k * 1.2
    badge(s5, 0.5, top, 0.34, str(k + 1), fill=NAVY, size=13)
    tb = s5.shapes.add_textbox(Inches(0.92), Inches(top - 0.02), Inches(8.5), Inches(0.36))
    write(tb, [[(f"Challenge {k + 1}: {title}", True, NAVY)]], 14, align=L)
    box(s5, 0.92, top + 0.38, 3.15, 0.74, fill=PALE_RED, align=J, anchor=MSO_ANCHOR.TOP, size=10, margin=0.08,
        paras=[[("Problem: ", True, RED), (prob, False, DARK)]])
    box(s5, 4.17, top + 0.38, 5.33, 0.74, fill=PALE_GREEN, align=J, anchor=MSO_ANCHOR.TOP, size=10, margin=0.08,
        paras=[[("Mitigation: ", True, GREEN), (mit, False, DARK)]])
    arrow(s5, 4.07, top + 0.75, 4.16, top + 0.75, color=GREY, width=1.25)

box(s5, 0.5, 4.55, 9.0, 0.92, fill=PALE, line=BLUE)
box(s5, 0.6, 4.6, 1.75, 0.82, fill=None, align=L, size=11,
    paras=[[("Stretch goal:", True, NAVY)], [("telling causes apart by signal shape", False, DARK)]])
for i, (name, col, desc) in enumerate([
        ("Phantom", RED, "sudden drop to exactly 0, peers normal, record frozen - count and reorder"),
        ("Misplaced", ORANGE, "drop to a trickle, bounces back with no delivery - search the backroom"),
        ("Delisted", GREY, "slow fade in all stores, no deliveries - remove from the shelf plan")]):
    box(s5, 2.45 + i * 2.35, 4.63, 2.25, 0.76, fill=WHITE, line=col, align=J, anchor=MSO_ANCHOR.TOP, size=9.5,
        margin=0.07, paras=[[(name, True, col)], [(desc, False, DARK)]])

# =============== Slide 6: USP ===============
diffs = [
    ("5 Clues, Not 1", "Fuses five research-backed signals - zero-run surprise, peer stores, change day, stock "
                       "belief and repeat pattern. Existing tools use only one, so we raise fewer false alarms "
                       "and achieve higher precision@20."),
    ("Learns Without Labels", "Trains itself on planted phantom, misplaced and delisted events, so no costly "
                              "audits are needed. One-tap manager feedback (Empty / Found / Misplaced) makes it "
                              "smarter every week."),
    ("Explains and Fixes", "Every alert shows confidence, a plain-English reason, a sales-vs-stock chart, the "
                           "estimated real stock, the suggested fix and the cause type, so managers trust it and "
                           "act on it."),
]
for k, ((bar, hn, tn), (title, body)) in enumerate(zip(
        [("Shape 2", "Text 3", "Text 4"), ("Shape 5", "Text 6", "Text 7"), ("Shape 8", "Text 9", "Text 10")],
        diffs)):
    b = shape(s6, bar)
    set_geom(b, y=1.12)
    cx_ = b.left / 914400 + b.width / 914400 / 2
    badge(s6, cx_ - 0.21, 0.94, 0.42, str(k + 1), fill=NAVY, size=14)
    h = shape(s6, hn)
    set_geom(h, y=1.42)
    write(h, [[(title, True, NAVY)]], 14, align=C)
    t = shape(s6, tn)
    set_geom(t, y=1.75, h=1.45)
    write(t, [body], 10.5, align=J)

set_geom(shape(s6, "Text 11"), y=3.25, w=4.0)
sum_text = shape(s6, "Text 12")
set_geom(sum_text, x=0.6, y=3.62, w=3.7, h=1.85)
write(sum_text, [
    [("Fits the real constraint: ", True, NAVY), ("exactly 20 checks per store per day, no repeat nagging.",
                                                  False, None)],
    [("No hardware: ", True, NAVY), ("uses only the sales and stock data stores already have; runs on a laptop.",
                                     False, None)],
    [("Clear payback: ", True, NAVY), ("~Rs 1 Cr a year net for 25 stores; empty shelves caught in under 5 days "
                                       "instead of weeks.", False, None)],
], 10.5, bullet=True, space_after=3)
matrix(s6, 4.45, 3.3, 5.05, 2.12, [
    ["Capability", "N-day rules", "Academic", "RELEX", "Robots", "ShelfTruth"],
    ["Promo / weekday-aware N", "No", "Partial", "Yes", "n/a", "Yes"],
    ["Combines many signals", "No", "No", "Yes", "n/a", "Yes"],
    ["Reason + chart per alert", "No", "No", "Partial", "Partial", "Yes"],
    ["Phantom / misplaced / delisted", "No", "No", "No", "Partial", "Yes"],
    ["No hardware, low cost", "Yes", "Yes", "No", "No", "Yes"],
    ["Respects 20-check budget", "No", "No", "Yes", "Yes", "Yes"],
], col_w=[1.65, 0.7, 0.66, 0.6, 0.62, 0.82], size=8.5)

# =============== Slide 7: demo ===============
remove(shape(s7, "Text 4"))
set_geom(shape(s7, "Text 2"), y=0.92)
frame = shape(s7, "Shape 3")
set_geom(frame, x=1.05, y=1.36, w=7.9, h=3.62)
s7.shapes.add_picture(MOCKUP, Inches(1.1), Inches(1.4), width=Inches(7.8), height=Inches(3.54))
cap = shape(s7, "Text 5")
set_geom(cap, x=0.5, y=5.03, w=9.0, h=0.4)
write(cap, [[("Prototype view (mock data): ", True, NAVY),
             ("daily top-20 list + sales-vs-stock chart for a flagged SKU.   ", False, None),
             ("Demo video: ", True, NAVY), ("[add link]", False, BLUE)]], 11.5, align=C)

apply_font_everywhere(prs)
prs.save(OUT)
print("saved", OUT)
