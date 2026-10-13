"""Simple, visual-first version of the Round 1 deck (one idea per slide, minimal text)."""
import sys

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches

from pptkit import (BLUE, BORDER, C, DARK, GREEN, GREY, J, L, LIGHT, NAVY, ORANGE, PALE, PALE_GREEN, PALE_RED,
                    RED, TOP, WHITE, apply_font_everywhere, arrow, badge, box, remove, set_geom, shape, text, write)

TEMPLATE, OUT, MOCKUP = sys.argv[1], sys.argv[2], sys.argv[3]
RS = "\u20b9"

prs = Presentation(TEMPLATE)
s1, s2, s3, s4, s5, s6, s7 = prs.slides

# ================= 1. Title =================
track = shape(s1, "Text 7")
set_geom(track, w=4.2)
write(track, [[("R1 - The Phantom Stock-Out Detector", False, WHITE)]], 16, align=L)
write(shape(s1, "Text 9"), [[("11/10/2026", False, WHITE)]], 18, align=L)
text(s1, 0.5, 2.33, 9.0, 0.4, [[("ShelfTruth", True, WHITE),
                                (" - finds the empty shelves your system can't see", False, WHITE)]], 17, align=C)

# ================= 2. Use Case =================
set_geom(shape(s2, "Text 2"), y=0.9)
remove(shape(s2, "Text 3"))
box(s2, 0.5, 1.35, 2.45, 1.4, fill=NAVY, paras=[
    [("SYSTEM SAYS", True, WHITE, 12)], [("6", True, WHITE, 44)], [("units in stock", False, WHITE, 12)]])
badge(s2, 3.02, 1.8, 0.5, "vs", fill=DARK, size=14)
box(s2, 3.6, 1.35, 2.45, 1.4, fill=RED, paras=[
    [("SHELF HAS", True, WHITE, 12)], [("0", True, WHITE, 44)], [("stolen, lost or misplaced", False, WHITE, 12)]])
for i, line in enumerate(["No reorder is ever placed", "Website still shows \"in stock\"",
                          "Sales silently zero for weeks"]):
    y = 1.4 + i * 0.47
    badge(s2, 6.35, y + 0.04, 0.32, "!", fill=RED, size=13)
    text(s2, 6.75, y, 2.8, 0.4, [[(line, True, DARK)]], 13, align=L, anchor=None)

set_geom(shape(s2, "Text 4"), y=2.98)
remove(shape(s2, "Text 5"))
tiles = [("65%", "of store stock records are wrong", "DeHoratius & Raman, 2008"),
         ("$1.2T", "lost every year to out-of-stocks", "IHL Group, 2025"),
         ("~2x", "rise in Indian retail shrinkage", "Trent FY23 to FY24"),
         ("2-11%", "sales lift when records are fixed", "Rekik et al.; arXiv 2025")]
tw, tg = 2.12, 0.17
for i, (big, txt, src) in enumerate(tiles):
    x = 0.5 + i * (tw + tg)
    box(s2, x, 3.42, tw, 1.3, fill=PALE if i % 2 == 0 else LIGHT, line=BORDER, line_w=0.75, paras=[
        [(big, True, NAVY, 28)], [(txt, True, DARK, 11)], [(src, False, GREY, 9)]])
text(s2, 0.5, 4.85, 9.0, 0.4, [[("Who needs it: ", True, NAVY),
                                ("grocery, FMCG and pharmacy chains - store managers and loss-prevention teams",
                                 False, DARK)]], 13, align=C)

# ================= 3. Proposed Solution =================
set_geom(shape(s3, "Text 2"), y=0.9)
remove(shape(s3, "Text 3"))
remove(shape(s3, "Text 4"))
box(s3, 0.5, 1.33, 9.0, 0.55, fill=PALE, line=BLUE, line_w=1, paras=[[
    ("Every morning, each store manager gets the ", False, NAVY),
    ("20 shelves most likely to be empty", True, NAVY),
    (" - with a reason they can trust.", False, NAVY)]], size=14)

steps = [("WATCH", "Reads daily sales and stock for every product in every store", NAVY),
         ("DETECT", "Spots a silence that shouldn't happen, using 5 clues", BLUE),
         ("ACT", "Top-20 \"go check\" list with reason, chart and fix", GREEN)]
cw, cg = 2.7, 0.45
for i, (title, body, col) in enumerate(steps):
    x = 0.5 + i * (cw + cg)
    box(s3, x, 2.12, cw, 1.25, fill=WHITE, line=col, line_w=1.75)
    badge(s3, x + 0.15, 2.25, 0.5, str(i + 1), fill=col, size=18)
    text(s3, x + 0.75, 2.27, cw - 0.85, 0.45, [[(title, True, col)]], 17, align=L)
    text(s3, x + 0.15, 2.8, cw - 0.3, 0.55, [[(body, False, DARK)]], 12, align=C)
    if i < 2:
        arrow(s3, x + cw + 0.05, 2.745, x + cw + cg - 0.05, 2.745, color=DARK, width=2.5)

text(s3, 0.5, 3.55, 1.6, 0.3, [[("Sample alert", True, GREY)]], 11, align=L)
box(s3, 0.5, 3.85, 9.0, 1.25, fill=WHITE, line=BORDER, line_w=1)
box(s3, 0.5, 3.85, 0.09, 1.25, fill=RED, shp=MSO_SHAPE.RECTANGLE)
text(s3, 0.75, 3.92, 6.5, 0.35, [[("#1   Dettol Liquid 500ml   |   Store 07", True, NAVY)]], 14, align=L)
box(s3, 7.35, 3.95, 0.95, 0.32, "94% sure", fill=NAVY, size=11, color=WHITE, bold=True)
box(s3, 8.38, 3.95, 0.98, 0.32, "PHANTOM", fill=RED, size=11, color=WHITE, bold=True)
text(s3, 0.75, 4.3, 8.6, 0.4, [[("Why: ", True, DARK), ("usually sells 4 a day, sold 0 for 5 days. 23 other stores "
                                                         "are selling it normally. System shows 6, likely 0.",
                                                         False, DARK)]], 12, align=L)
text(s3, 0.75, 4.67, 8.6, 0.35, [[("Fix: ", True, GREEN), ("set stock to 0 and reorder.", False, GREEN)]], 12,
     align=L)

# ================= 4. Design Steps & Architecture =================
set_geom(shape(s4, "Text 2"), x=0.5, y=0.9)
remove(shape(s4, "Text 3"))
how = [("Learn \"normal\"", "expected sales per product, store and day (weekday, season, promos)"),
       ("Check 5 clues", "should-have-sold, other stores selling, sudden stop, frozen stock, repeat pattern"),
       ("Score", "AI model trained on planted fake problems gives a 0-100% confidence"),
       ("Rank and explain", "top 20 per store with reason and chart; measured by precision@20 and recall")]
for i, (t, b) in enumerate(how):
    y = 1.4 + i * 0.86
    badge(s4, 0.5, y, 0.42, str(i + 1), fill=NAVY if i % 2 == 0 else BLUE, size=15)
    text(s4, 1.05, y - 0.04, 3.95, 0.3, [[(t, True, NAVY)]], 13.5, align=L)
    text(s4, 1.05, y + 0.26, 3.95, 0.55, [[(b, False, DARK)]], 11, align=J)
x = 0.5
for c_ in ["Python", "pandas", "LightGBM", "Streamlit", "Plotly"]:
    w = 0.16 + 0.08 * len(c_)
    box(s4, x, 4.95, w, 0.3, c_, fill=PALE, line=BLUE, size=10, color=NAVY, bold=True, line_w=0.75, margin=0.02)
    x += w + 0.08

set_geom(shape(s4, "Text 4"), x=5.3, y=0.9)
a_box = shape(s4, "Text 5")
set_geom(a_box, x=5.25, y=1.33, w=4.3, h=4.0)
write(a_box, [""], 8)
X0, W = 5.4, 4.0
box(s4, X0, 1.43, W, 0.5, fill=WHITE, line=NAVY, paras=[[("Daily data: ", True, NAVY),
                                                       ("sales, stock, promos, stores", False, DARK)]], size=11.5)
arrow(s4, X0 + W / 2, 1.95, X0 + W / 2, 2.13)
box(s4, X0, 2.15, W, 0.45, "Expected sales (what normal looks like)", fill=NAVY, size=11.5, color=WHITE, bold=True)
arrow(s4, X0 + W / 2, 2.62, X0 + W / 2, 2.8)
cw5 = (W - 4 * 0.06) / 5
for i, c_ in enumerate(["Should\nhave sold", "Peers\nselling", "Sudden\nstop", "Frozen\nstock", "Repeat\npattern"]):
    box(s4, X0 + i * (cw5 + 0.06), 2.82, cw5, 0.58, c_, fill=BLUE, size=9.5, color=WHITE, bold=True, margin=0.01)
arrow(s4, X0 + W / 2, 3.42, X0 + W / 2, 3.6)
box(s4, X0, 3.62, W, 0.45, "AI confidence score (0-100%)", fill=NAVY, size=11.5, color=WHITE, bold=True)
arrow(s4, X0 + W / 2, 4.09, X0 + W / 2, 4.27)
ow = (W - 0.2) / 3
for i, t in enumerate(["Top-20 list", "Manager screen", f"{RS} savings"]):
    box(s4, X0 + i * (ow + 0.1), 4.29, ow, 0.45, t, fill=GREEN, size=11, color=WHITE, bold=True, margin=0.02)
text(s4, X0, 4.8, W, 0.3, [[("+ evaluate.py: precision@20 per store-day and recall", False, GREY)]], 10, align=C)

# ================= 5. Challenges & Mitigation =================
for n in ("Text 2", "Text 3", "Shape 4", "Text 5", "Text 6", "Shape 7", "Text 8", "Text 9"):
    remove(shape(s5, n))
chal = [("Slow sellers often sell 0 and look empty", "Smart N: each product gets its own alarm time"),
        ("No answer key to learn from", "Practice on planted fake problems, like a fire drill"),
        ("Managers ignore black-box alerts", "Every alert shows reason, chart and fix - max 20 a day")]
cw, cg = 2.9, 0.15
for i, (p, m) in enumerate(chal):
    x = 0.5 + i * (cw + cg)
    box(s5, x, 0.98, cw, 0.92, fill=PALE_RED, paras=[[("CHALLENGE", True, RED, 10)], [(p, True, DARK, 12.5)]])
    arrow(s5, x + cw / 2, 1.92, x + cw / 2, 2.12, color=GREY, width=2.5)
    box(s5, x, 2.14, cw, 0.92, fill=PALE_GREEN, paras=[[("OUR FIX", True, GREEN, 10)], [(m, True, DARK, 12.5)]])

text(s5, 0.5, 3.25, 9.0, 0.35, [[("Smart N in action: ", True, NAVY),
                                 ("how long a product must sell zero before we raise an alarm", False, DARK)]], 13,
     align=L)
rows = [("Milk", "sells ~10 a day", 1, "1 day"), ("Shampoo", "sells ~3 a day", 2, "2 days"),
        ("Hair dye", "sells 1 every 2 days", 10, "10 days"), ("Rare spice", "sells 1 a month", None,
                                                              "not flagged on zeros alone")]
for i, (prod, rate, days, label) in enumerate(rows):
    y = 3.68 + i * 0.42
    text(s5, 0.5, y, 1.25, 0.34, [[(prod, True, NAVY)]], 12, align=L)
    text(s5, 1.75, y + 0.02, 1.9, 0.34, [[(rate, False, GREY)]], 11, align=L)
    if days:
        bw = 0.45 * days
        box(s5, 3.7, y + 0.04, bw, 0.28, fill=[RED, ORANGE, BLUE][i], shp=MSO_SHAPE.RECTANGLE)
        text(s5, 3.75 + bw, y, 1.8, 0.34, [[(label, True, DARK)]], 12, align=L)
    else:
        box(s5, 3.7, y + 0.04, 0.12, 0.28, fill=GREY, shp=MSO_SHAPE.RECTANGLE)
        text(s5, 3.9, y, 3.5, 0.34, [[(label, True, GREY)]], 12, align=L)

# ================= 6. USP =================
diffs = [("5 Clues, Not 1", "Others check one signal. We combine five, so far fewer false alarms."),
         ("Learns Without Labels", "Trains on planted problems and gets smarter from manager feedback."),
         ("Explains and Fixes", "Every alert: reason, chart, real-stock estimate and the fix.")]
for k, ((bar, hn, tn), (title, body)) in enumerate(zip(
        [("Shape 2", "Text 3", "Text 4"), ("Shape 5", "Text 6", "Text 7"), ("Shape 8", "Text 9", "Text 10")],
        diffs)):
    b = shape(s6, bar)
    set_geom(b, y=1.12)
    cx = b.left / 914400 + b.width / 914400 / 2
    badge(s6, cx - 0.22, 0.93, 0.44, str(k + 1), fill=NAVY, size=15)
    h = shape(s6, hn)
    set_geom(h, y=1.45)
    write(h, [[(title, True, NAVY)]], 15, align=C)
    t = shape(s6, tn)
    set_geom(t, y=1.82, h=0.8)
    write(t, [body], 12, align=C)

set_geom(shape(s6, "Text 11"), y=2.75, w=8.0)
remove(shape(s6, "Text 12"))
impact = [(f"~{RS}1 Cr", "saved per year\n(25 stores)", GREEN), ("< 5 days", "to catch an empty shelf\n(target; "
                                                                             "today: weeks)", BLUE),
          ("0", "cameras or RFID\nneeded", NAVY), ("20", "checks per store a day\n- fits manager time", ORANGE)]
for i, (big, small, col) in enumerate(impact):
    x = 0.5 + i * (tw + tg)
    box(s6, x, 3.15, tw, 1.3, fill=WHITE, line=col, line_w=1.75, paras=[
        [(big, True, col, 28)], [(small, False, DARK, 11)]])
text(s6, 0.5, 4.6, 9.0, 0.7, [
    [(f"{RS} math: ", True, NAVY),
     (f"10,430 phantom events a year x 70% caught x 16 days earlier x 1.5 units x {RS}250 x 25% margin - {RS}9 L "
      f"staff time = ~{RS}1 Cr net a year", False, DARK)],
    [("Illustrative inputs; final figures will be computed from the dataset.", False, GREY, 9)]], 10.5, align=C,
     space_after=1)

# ================= 7. Demo =================
remove(shape(s7, "Text 4"))
set_geom(shape(s7, "Text 2"), y=0.9)
set_geom(shape(s7, "Shape 3"), x=1.05, y=1.36, w=7.9, h=3.62)
s7.shapes.add_picture(MOCKUP, Inches(1.1), Inches(1.4), width=Inches(7.8), height=Inches(3.54))
cap = shape(s7, "Text 5")
set_geom(cap, x=0.5, y=5.03, w=9.0, h=0.4)
write(cap, [[("What the manager sees: ", True, NAVY), ("today's list + why each alert fired.   ", False, DARK),
             ("Demo video: ", True, NAVY), ("[add link]", False, BLUE)]], 12, align=C)

apply_font_everywhere(prs)
prs.save(OUT)
print("saved", OUT)
