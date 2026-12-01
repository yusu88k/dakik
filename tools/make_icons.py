"""Draw Dakik's app icon ("dk" as an LED headsign cell) as SVG and PNG, standard library only.

python tools/make_icons.py web/

The mark is geometric, not typed, so it looks the same everywhere (home screens have
no access to the app's fonts).
"""

import math
import struct
import sys
import zlib
from pathlib import Path

INK = (0x11, 0x11, 0x11)
AMBER = (0xFF, 0xB0, 0x00)

# Shapes on a 512 grid, kept inside the central 60% so maskable crops never cut them.
RING = (196, 296, 64, 36)            # cx, cy, outer r, inner r: the bowl of "d"
RECTS = [(232, 160, 260, 362),        # stem of "d"
         (290, 160, 318, 362)]        # stem of "k"
STROKES = [((318, 296), (380, 228), 15),   # upper arm of "k" (centre line, half width)
           ((334, 282), (386, 362), 15)]   # leg of "k"


def inside(x, y):
    cx, cy, ro, ri = RING
    d = math.hypot(x - cx, y - cy)
    if ri <= d <= ro:
        return True
    for x0, y0, x1, y1 in RECTS:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    for (ax, ay), (bx, by), half in STROKES:
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        if math.hypot(x - (ax + t * dx), y - (ay + t * dy)) <= half:
            return True
    return False


def render(size, samples=3):
    scale = 512 / size
    rows = []
    for py in range(size):
        row = bytearray([0])  # PNG filter: none
        for px in range(size):
            hits = 0
            for sy in range(samples):
                for sx in range(samples):
                    x = (px + (sx + 0.5) / samples) * scale
                    y = (py + (sy + 0.5) / samples) * scale
                    hits += inside(x, y)
            a = hits / (samples * samples)
            row += bytes(round(INK[i] + (AMBER[i] - INK[i]) * a) for i in range(3))
        rows.append(bytes(row))
    return b"".join(rows)


def png(size, pixels):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels, 9)) + chunk(b"IEND", b"")


def svg():
    cx, cy, ro, ri = RING
    parts = [f'<rect width="512" height="512" rx="96" fill="#111111"/>',
             f'<circle cx="{cx}" cy="{cy}" r="{(ro + ri) / 2}" fill="none" stroke="#FFB000" stroke-width="{ro - ri}"/>']
    for x0, y0, x1, y1 in RECTS:
        parts.append(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="#FFB000"/>')
    for (ax, ay), (bx, by), half in STROKES:
        parts.append(f'<line x1="{ax}" y1="{ay}" x2="{bx}" y2="{by}" stroke="#FFB000" stroke-width="{half * 2}" stroke-linecap="round"/>')
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">' + "".join(parts) + "</svg>\n"


def main():
    out = Path(sys.argv[1])
    (out / "icon.svg").write_text(svg(), encoding="utf-8")
    for size in (192, 512):
        (out / f"icon-{size}.png").write_bytes(png(size, render(size)))
        print(f"wrote icon-{size}.png")


if __name__ == "__main__":
    main()
