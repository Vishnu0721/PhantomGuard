import sys

from pptx import Presentation
from pptx.util import Emu

p = Presentation(sys.argv[1])
s = p.slides[int(sys.argv[2]) - 1]
for sh in s.shapes:
    print(f"[{sh.name}] x={Emu(sh.left).inches:.2f} y={Emu(sh.top).inches:.2f} "
          f"w={Emu(sh.width).inches:.2f} h={Emu(sh.height).inches:.2f}")
    if sh.has_text_frame:
        for para in sh.text_frame.paragraphs:
            print("   P:", " || ".join(f"{r.text!r}(b={r.font.bold},sz={r.font.size.pt if r.font.size else None})"
                                      for r in para.runs))
