"""One-off: rasterize app/assets/logo.png (transparent) from the brand mark geometry."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "app" / "assets" / "logo.png"
SIZE = 256


def main() -> None:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def sx(x: float) -> float:
        return x * SIZE / 64

    def sy(y: float) -> float:
        return y * SIZE / 64

    shield = [
        (sx(32), sy(4)), (sx(54), sy(13)), (sx(54), sy(31.5)),
        (sx(50), sy(44)), (sx(42), sy(53)), (sx(32), sy(60.5)),
        (sx(22), sy(53)), (sx(14), sy(44)), (sx(10), sy(31.5)), (sx(10), sy(13)),
    ]
    cx, cy = sx(32), sy(34)
    for i in range(28):
        t = i / 27
        r = int(96 + (29 - 96) * t)
        g = int(165 + (78 - 165) * t)
        b = int(250 + (216 - 250) * t)
        shrink = i * 0.28
        pts = [(cx + (x - cx) * (1 - shrink / 42), cy + (y - cy) * (1 - shrink / 42)) for x, y in shield]
        d.polygon(pts, fill=(r, g, b, 255))

    d.rounded_rectangle([sx(19), sy(23.5), sx(29.5), sy(37)], radius=sx(2.2), fill=(255, 255, 255, 255))

    x0, y0, x1, y1 = sx(33.5), sy(24.25), sx(44.5), sy(36.25)
    radius = sx(2.2)
    width = max(2, int(sx(2.1)))
    white = (255, 255, 255, 255)
    dash, gap = 11, 8

    def dashed_h(y: float, xa: float, xb: float) -> None:
        x = xa
        while x < xb:
            x2 = min(x + dash, xb)
            d.line([(x, y), (x2, y)], fill=white, width=width)
            x += dash + gap

    def dashed_v(x: float, ya: float, yb: float) -> None:
        y = ya
        while y < yb:
            y2 = min(y + dash, yb)
            d.line([(x, y), (x, y2)], fill=white, width=width)
            y += dash + gap

    dashed_h(y0, x0 + radius, x1 - radius)
    dashed_h(y1, x0 + radius, x1 - radius)
    dashed_v(x0, y0 + radius, y1 - radius)
    dashed_v(x1, y0 + radius, y1 - radius)
    for ang0, ang1, cx_, cy_ in (
        (180, 270, x0 + radius, y0 + radius),
        (270, 360, x1 - radius, y0 + radius),
        (0, 90, x1 - radius, y1 - radius),
        (90, 180, x0 + radius, y1 - radius),
    ):
        pts = []
        for a in range(ang0, ang1 + 1, 6):
            rad = math.radians(a)
            pts.append((cx_ + radius * math.cos(rad), cy_ + radius * math.sin(rad)))
        if len(pts) > 1:
            d.line(pts, fill=white, width=width)

    d.line([(sx(16.5), sy(40.5)), (sx(47.5), sy(40.5))], fill=white, width=max(2, int(sx(2.8))))
    d.line([(sx(22), sy(46.5)), (sx(42), sy(46.5))], fill=(191, 219, 254, 255), width=max(2, int(sx(2.1))))

    img.save(OUT, "PNG")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
