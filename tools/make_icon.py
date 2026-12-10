"""Draws the plugin icon (toolbar button and Salt package list) and writes it into the repo.

    python3 tools/make_icon.py [STYLE]   # needs Pillow; writes python/alda_placer/icon.png, updates grain.xml

Drawn in KLayout's own toolbar style: transparent background, orange gradient fills, dark
outlines that stay >= 1 px at 32 px, white-haloed "+" vertex markers. A device is an orange
diffusion box with one red poly gate across it. Styles (one idea each):
  morph   - transistor symbol -> arrow -> layout device (netlist to layout)
  drop    - a device dropping into an empty socket (placement)
  file    - netlist page -> arrow -> placed devices (file to layout)
  wand    - magic wand and sparkle over a device (automatic)
  corner  - a device snapping into a set-square corner (placed to the rules)
"""
from __future__ import annotations

import base64
import io
import math
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
S = 512                    # drawing size; scaled down with antialiasing
OUT = 64                   # file size (KLayout scales it for the toolbar)
DEFAULT = "file"

INK = (28, 28, 28, 255)
LIGHT, DARK = (255, 228, 170), (240, 120, 0)           # orange gradient, top-left to bottom-right
POLY = (235, 60, 50, 255)
ARROW = (255, 176, 40, 255)
WHITE = (255, 255, 255, 255)
LINE = 26                  # outline width (1.6 px at 32 px)
HALO = 10                  # light rim around dark lines, for dark toolbars
HALO_COL = (255, 255, 255, 235)


def _gradient() -> Image.Image:
    g = Image.new("RGBA", (S, S))
    px = g.load()
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * S - 2)
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(LIGHT, DARK)) + (255,)
    return g


GRAD = _gradient()


def device(img: Image.Image, x: int, y: int, w: int, h: int, gate_out: int = 34) -> None:
    """One transistor: gradient diffusion box, one red poly gate across it, light halo outside."""
    box = (x, y, x + w, y + h)
    gw = max(w // 4, 56)
    gx = x + (w - gw) // 2
    gate = (gx, y - gate_out, gx + gw, y + h + gate_out)
    d = ImageDraw.Draw(img)
    for r in (box, gate):                                   # halo: keeps the outline visible on dark
        d.rounded_rectangle((r[0] - HALO, r[1] - HALO, r[2] + HALO, r[3] + HALO), radius=24, fill=HALO_COL)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=18, fill=255)
    img.paste(GRAD, (0, 0), mask)
    d.rounded_rectangle(box, radius=18, outline=INK, width=LINE)
    d.rectangle(gate, fill=POLY, outline=INK, width=LINE - 4)


def line(d: ImageDraw.ImageDraw, seg, width: int, halo: int = HALO) -> None:
    """A dark line with a light halo."""
    d.line(seg, fill=HALO_COL, width=width + 2 * halo)
    d.line(seg, fill=INK, width=width)


def plus(d: ImageDraw.ImageDraw, cx: int, cy: int, r: int = 44) -> None:
    """KLayout's vertex marker: a dark '+' with a white halo."""
    for col, wd, ext in ((WHITE, 40, 12), (INK, 16, 0)):
        d.line((cx - r - ext, cy, cx + r + ext, cy), fill=col, width=wd)
        d.line((cx, cy - r - ext, cx, cy + r + ext), fill=col, width=wd)


def arrow(d: ImageDraw.ImageDraw, x0, y0, x1, y1, body=40, head=96) -> None:
    """Straight block arrow from (x0,y0) to the tip (x1,y1), orange with a dark outline."""
    n = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    px, py = -uy, ux
    bx, by = x1 - ux * head, y1 - uy * head
    hw = head * 0.62
    pts = [(x0 + px * body / 2, y0 + py * body / 2), (bx + px * body / 2, by + py * body / 2),
           (bx + px * hw, by + py * hw), (x1, y1), (bx - px * hw, by - py * hw),
           (bx - px * body / 2, by - py * body / 2), (x0 - px * body / 2, y0 - py * body / 2)]
    d.line(pts + pts[:1], fill=HALO_COL, width=18 + 2 * HALO, joint="curve")
    d.polygon(pts, fill=ARROW, outline=INK, width=18)


def dashed_rect(d, box, dash, gap, width, fill) -> None:
    x0, y0, x1, y1 = box
    for (ax, ay, bx, by) in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
        length = abs(bx - ax) + abs(by - ay)
        sx, sy = (bx - ax) / length, (by - ay) / length
        t = 0
        while t < length:
            e = min(t + dash, length)
            seg = (ax + sx * t, ay + sy * t, ax + sx * e, ay + sy * e)
            d.line(seg, fill=HALO_COL, width=width + 2 * HALO)
            d.line(seg, fill=fill, width=width)
            t += dash + gap


def star(img: Image.Image, cx: int, cy: int, r: int) -> None:
    """Four-point sparkle, gradient fill, dark outline."""
    k = r * 0.28
    pts = [(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
           (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)]
    d = ImageDraw.Draw(img)
    d.line(pts + pts[:1], fill=HALO_COL, width=18 + 2 * HALO, joint="curve")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    img.paste(GRAD, (0, 0), mask)
    d.polygon(pts, outline=INK, width=18)


def blank() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)


def draw_morph() -> Image.Image:
    """Netlist transistor symbol -> layout device."""
    img, d = blank()
    for seg in ((24, 256, 96, 256), (96, 150, 96, 362), (146, 130, 146, 382),
                (146, 168, 226, 168), (210, 168, 210, 60), (146, 344, 226, 344), (210, 344, 210, 452)):
        line(d, seg, 40, halo=6)
    arrow(d, 236, 256, 328, 256, body=50, head=80)
    device(img, 338, 104, 156, 304)
    return img


def draw_drop() -> Image.Image:
    """A device dropping into an empty socket."""
    img, d = blank()
    # socket: open-top U
    for seg in ((112, 276, 112, 474), (92, 474, 420, 474), (400, 276, 400, 474)):
        line(d, seg, 40)
    arrow(d, 256, 176, 256, 368, body=66, head=104)               # tail hidden under the device
    device(img, 148, 28, 216, 156, gate_out=24)
    return img


def draw_file() -> Image.Image:
    """Netlist file -> placed devices."""
    img, d = blank()
    x0, y0, x1, y1, f = 24, 36, 196, 268, 52                      # page with a folded corner
    page = [(x0, y0), (x1 - f, y0), (x1, y0 + f), (x1, y1), (x0, y1)]
    d.line(page + page[:1], fill=HALO_COL, width=LINE + 2 * HALO, joint="curve")
    d.polygon(page, fill=WHITE, outline=INK, width=LINE)
    d.line([(x1 - f, y0), (x1 - f, y0 + f), (x1, y0 + f)], fill=INK, width=LINE - 2)
    for yy, xe in ((136, 158), (200, 134)):                      # netlist lines
        d.line((58, yy, xe, yy), fill=INK, width=28)
    arrow(d, 204, 300, 296, 300, body=52, head=84)
    device(img, 306, 132, 178, 136, gate_out=22)                   # placed devices
    device(img, 306, 340, 178, 136, gate_out=22)
    return img


def draw_wand() -> Image.Image:
    """Magic wand + sparkle over a device: automatic placement."""
    img, d = blank()
    device(img, 270, 236, 216, 224)
    line(d, (34, 478, 168, 344), 44)                               # wand stick
    d.line((146, 366, 168, 344), fill=WHITE, width=34)             # white tip
    star(img, 196, 196, 116)                                       # sparkle at the tip
    star(img, 380, 84, 48)
    return img


def draw_corner() -> Image.Image:
    """A device snapping into a set-square corner."""
    img, d = blank()
    sq = [(24, 40), (96, 40), (96, 416), (480, 416), (480, 488), (24, 488)]
    d.line(sq + sq[:1], fill=HALO_COL, width=LINE + 2 * HALO, joint="curve")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon(sq, fill=255)
    img.paste(GRAD, (0, 0), mask)
    d.polygon(sq, outline=INK, width=LINE)
    for t in range(140, 400, 56):                                  # ruler ticks
        d.line((96, t, 70, t), fill=INK, width=12)
        d.line((t + 40, 416, t + 40, 442), fill=INK, width=12)
    arrow(d, 476, 36, 352, 160, body=66, head=104)
    device(img, 122, 196, 236, 196, gate_out=0)
    return img


STYLES = {"morph": draw_morph, "drop": draw_drop, "file": draw_file, "wand": draw_wand, "corner": draw_corner}


def draw(style: str = DEFAULT) -> Image.Image:
    return STYLES[style]()


def main() -> None:
    style = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if style not in STYLES:
        raise SystemExit(f"unknown style {style!r}; one of {', '.join(STYLES)}")
    small = draw(style).resize((OUT, OUT), Image.LANCZOS)
    png = ROOT / "python" / "alda_placer" / "icon.png"
    small.save(png, optimize=True)

    buf = io.BytesIO()
    small.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    grain = ROOT / "grain.xml"
    text = grain.read_text(encoding="utf-8")
    text, n = re.subn(r"<icon\s*/>|<icon>.*?</icon>", f"<icon>{b64}</icon>", text, flags=re.S)
    if n != 1:
        raise SystemExit("grain.xml: no single <icon> element")
    grain.write_text(text, encoding="utf-8")
    print(f"style {style}: wrote {png.relative_to(ROOT)} and the <icon> in grain.xml ({len(b64)} chars)")


if __name__ == "__main__":
    main()
