import sys
from pptx import Presentation
from pptx.util import Emu

p = Presentation(sys.argv[1])
print("slide size", p.slide_width, p.slide_height)
print("layouts:")
for i, l in enumerate(p.slide_layouts):
    print(" ", i, l.name, [(ph.placeholder_format.idx, ph.name) for ph in l.placeholders])
for si, s in enumerate(p.slides):
    print(f"\n=== slide {si+1} layout={s.slide_layout.name}")
    for sh in s.shapes:
        txt = sh.text_frame.text.replace("\n", " | ")[:300] if sh.has_text_frame else ""
        fill = ""
        try:
            if sh.fill.type is not None:
                fill = str(sh.fill.fore_color.rgb)
        except Exception:
            pass
        font = ""
        if sh.has_text_frame:
            for para in sh.text_frame.paragraphs:
                for r in para.runs:
                    font = f"{r.font.name} {r.font.size} bold={r.font.bold} color={r.font.color.rgb if r.font.color and r.font.color.type else None}"
                    break
                if font:
                    break
        print(f" - {sh.shape_type} '{sh.name}' pos=({sh.left},{sh.top}) size=({sh.width},{sh.height}) fill={fill} font={font}\n     text: {txt}")
