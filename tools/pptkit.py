"""Shared drawing helpers for building decks on the Round 1 template."""
from lxml import etree
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

FONT = "Times New Roman"
J, C, L = PP_ALIGN.JUSTIFY, PP_ALIGN.CENTER, PP_ALIGN.LEFT
TOP, MID = MSO_ANCHOR.TOP, MSO_ANCHOR.MIDDLE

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
GREY = RGBColor(0x7F, 0x8C, 0x8D)
BORDER = RGBColor(0xD6, 0xDE, 0xEA)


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
    """paras: list of paragraphs; each is a str or a list of (text, bold, color|None[, size]) runs."""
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
        for run in ([(para, False, None)] if isinstance(para, str) else para):
            text, bold, col = run[:3]
            r = p.add_run()
            r.text = text
            r.font.size = Pt(run[3] if len(run) > 3 else size)
            r.font.bold = bold
            r.font.color.rgb = col or color


def text(slide, x, y, w, h, paras, size, **kw):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tb.text_frame.margin_left = tb.text_frame.margin_right = Inches(0.02)
    write(tb, paras, size, **kw)
    return tb


def box(slide, x, y, w, h, txt="", fill=LIGHT, line=None, size=10, color=DARK, bold=False,
        shp=MSO_SHAPE.ROUNDED_RECTANGLE, align=C, anchor=MID, paras=None, margin=0.06, line_w=1.25,
        space_after=0, radius=0.1):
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
        s.adjustments[0] = radius
    write(s, paras if paras is not None else [[(txt, bold, color)]], size, color=color, align=align,
          space_after=space_after, anchor=anchor)
    return s


def badge(slide, x, y, d, txt, fill=NAVY, size=12, color=WHITE):
    return box(slide, x, y, d, d, txt, fill=fill, size=size, color=color, bold=True, shp=MSO_SHAPE.OVAL, margin=0)


def arrow(slide, x1, y1, x2, y2, color=NAVY, width=2.0):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(width)
    etree.SubElement(c.line._get_or_add_ln(), qn("a:tailEnd")).set("type", "triangle")
    return c


def apply_font_everywhere(prs, font=FONT):
    for slide in prs.slides:
        for el in slide.shapes._spTree.iter(qn("a:rPr"), qn("a:endParaRPr"), qn("a:defRPr")):
            for tag in ("a:latin", "a:ea", "a:cs"):
                for node in el.findall(qn(tag)):
                    el.remove(node)
            for fill_tag in ("a:solidFill", "a:noFill"):
                f = el.find(qn(fill_tag))
                if f is not None:
                    el.remove(f)
                    el.insert(0, f)
            for tag in ("a:latin", "a:ea", "a:cs"):
                etree.SubElement(el, qn(tag)).set("typeface", font)
