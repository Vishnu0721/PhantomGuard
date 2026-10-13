import sys

from pptx import Presentation

p = Presentation(sys.argv[1])
for i, s in enumerate(p.slides, start=1):
    print(f"=== slide {i}")
    for sh in s.shapes:
        if sh.has_text_frame and sh.text_frame.text.strip():
            print("  -", sh.text_frame.text.replace("\n", " | "))
        if sh.has_table:
            for row in sh.table.rows:
                print("  T:", " | ".join(c.text for c in row.cells))
