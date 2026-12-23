# -*- coding: utf-8 -*-
"""
SculptPilot avatar generator — pure-Python PNG, no dependencies.

Concept A: top view of the knurled SculptPilot knob — steel-blue disc,
24 rim scallops with an orange rim light, engraved "SP".
Concept B: flat geometric "SP" monogram built from chunky block letterforms,
Blender-orange on charcoal.

Run: python make_avatars.py
Output: avatar_sp_knob.png / avatar_sp_mono.png (1024x1024, RGBA).
"""
import math
import struct
import zlib
from pathlib import Path

SIZE = 1024
R_OUT = 470.0          # outer disc radius (concept A)
R_SCALLOP = 60.0       # scallop cut radius
SCALLOPS = 24
BG = (31, 36, 48, 255)         # charcoal
STEEL = (62, 78, 104, 255)     # steel blue
STEEL_D = (40, 52, 74, 255)    # darker steel (bevel shadow)
STEEL_L = (94, 116, 150, 255)  # lighter steel (highlight)
ORANGE = (245, 121, 42, 255)   # Blender orange
ENGRAVE = (22, 28, 40, 255)    # engraved text color


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return tuple(int(round(lerp(c1[i], c2[i], t))) for i in range(4))


def clamp01(t):
    return max(0.0, min(1.0, t))


def draw_px(px, x, y, color):
    if 0 <= x < SIZE and 0 <= y < SIZE:
        px[y * SIZE + x] = color


def fill_circle(px, cx, cy, r, color, soft=2.0):
    x0, x1 = int(cx - r - soft), int(cx + r + soft)
    y0, y1 = int(cy - r - soft), int(cy + r + soft)
    for y in range(max(0, y0), min(SIZE, y1)):
        dy2 = (y - cy) ** 2
        for x in range(max(0, x0), min(SIZE, x1)):
            d = math.sqrt((x - cx) ** 2 + dy2)
            t = clamp01((r - d) / soft + 0.5)
            if t > 0:
                old = px[y * SIZE + x]
                draw_px(px, x, y, mix(old, color, t))


def ring(px, cx, cy, r_out, r_in, color, soft=2.0):
    x0, x1 = int(cx - r_out - soft), int(cx + r_out + soft)
    y0, y1 = int(cy - r_out - soft), int(cy + r_out + soft)
    for y in range(max(0, y0), min(SIZE, y1)):
        dy2 = (y - cy) ** 2
        for x in range(max(0, x0), min(SIZE, x1)):
            d = math.sqrt((x - cx) ** 2 + dy2)
            if r_in - soft <= d <= r_out + soft:
                t_out = clamp01((r_out - d) / soft + 0.5)
                t_in = clamp01((d - r_in) / soft + 0.5)
                t = min(t_out, t_in)
                if t > 0:
                    old = px[y * SIZE + x]
                    draw_px(px, x, y, mix(old, color, t))


def chunky_text(px, text, cx, cy, cell, color, spacing=1.6):
    """Engrave 'text' with a chunky 3x5 pixel-font, centered at (cx, cy)."""
    GLYPHS = {
        "S": ["###", "#..", "###", "..#", "###"],
        "C": ["###", "#..", "#..", "#..", "###"],
        "U": ["#.#", "#.#", "#.#", "#.#", "###"],
        "L": ["#..", "#..", "#..", "#..", "###"],
        "P": ["###", "#.#", "###", "#..", "#.."],
        "T": ["###", ".#.", ".#.", ".#.", ".#."],
        "I": ["###", ".#.", ".#.", ".#.", "###"],
        "O": ["###", "#.#", "#.#", "#.#", "###"],
    }
    cols = 3 * len(text) + int(spacing * (len(text) - 1))
    rows = 5
    ox = cx - cols * cell / 2.0
    oy = cy - rows * cell / 2.0
    for ti, ch in enumerate(text):
        glyph = GLYPHS.get(ch)
        if glyph is None:
            continue
        gx0 = ox + ti * (3 + spacing) * cell
        for ry, line in enumerate(glyph):
            for rx, filled in enumerate(line):
                if filled != "#":
                    continue
                for yy in range(int(oy + ry * cell), int(oy + (ry + 1) * cell)):
                    for xx in range(int(gx0 + rx * cell), int(gx0 + (rx + 1) * cell)):
                        draw_px(px, xx, yy, color)


def save_png(path, px):
    raw = bytearray()
    for y in range(SIZE):
        raw.append(0)  # filter none
        row = bytes()
        for x in range(SIZE):
            row += struct.pack("4B", *px[y * SIZE + x])
        raw += row

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        c += struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        return c

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    Path(path).write_bytes(data)


def avatar_knob(path):
    """Concept A: top view of the SculptPilot knurled knob with SP engraving."""
    px = [BG] * (SIZE * SIZE)
    cx = cy = SIZE / 2.0

    # drop shadow
    fill_circle(px, cx, cy + 18, R_OUT + 14, (18, 22, 32, 255), soft=26)

    # scallop cuts: erase rim arcs by drawing background-colored circles over the disc edge
    fill_circle(px, cx, cy, R_OUT, STEEL_D, soft=3)          # dark base disc
    fill_circle(px, cx, cy, R_OUT - 26, STEEL, soft=3)       # main face
    scallop_centers = []
    for i in range(SCALLOPS):
        a = 2 * math.pi * i / SCALLOPS
        sx = cx + math.cos(a) * (R_OUT - 14)
        sy = cy + math.sin(a) * (R_OUT - 14)
        scallop_centers.append((sx, sy, a))
        fill_circle(px, sx, sy, R_SCALLOP, BG, soft=3)       # bite out of rim
    # orange rim light inside each scallop
    for (sx, sy, a) in scallop_centers:
        for k in range(-1, 2):
            a2 = a + k * 2 * math.pi / SCALLOPS * 0.12
            lx = cx + math.cos(a2) * (R_OUT - 6)
            ly = cy + math.sin(a2) * (R_OUT - 6)
            fill_circle(px, lx, ly, 7, ORANGE, soft=2)

    # top face shading: radial highlight toward upper-left
    for y in range(SIZE):
        for x in range(SIZE):
            d = math.hypot(x - cx, y - cy)
            if d < R_OUT - 26:
                t = clamp01((d / (R_OUT - 26) - 0.15) / 0.85)
                hl = clamp01(1.0 - ((x - (cx - 140)) ** 2 + (y - (cy - 140)) ** 2) / (2 * 520 ** 2))
                c = mix(STEEL, STEEL_L, hl * (1 - t) * 0.55)
                old = px[y * SIZE + x]
                if old != BG:
                    draw_px(px, x, y, mix(old, c, 0.8))

    # center hub
    ring(px, cx, cy, 168, 162, STEEL_D, soft=3)
    fill_circle(px, cx, cy, 160, mix(STEEL, STEEL_L, 0.18), soft=3)

    # engraved monogram
    chunky_text(px, "SP", cx, cy, 26, ENGRAVE)
    # engraving highlight: 1px offset lighter edge
    chunky_text(px, "SP", cx + 3, cy + 3, 26, mix(STEEL_L, ORANGE, 0.25))

    save_png(path, px)


def avatar_mono(path):
    """Concept B: flat geometric SP monogram, block letterforms, orange on charcoal."""
    px = [BG] * (SIZE * SIZE)

    # subtle corner blocks (knob reference)
    for (bx, by) in ((70, 70), (SIZE - 140, 70), (70, SIZE - 140), (SIZE - 140, SIZE - 140)):
        for y in range(by, by + 70):
            for x in range(bx, bx + 70):
                draw_px(px, x, y, mix(BG, ORANGE, 0.14))

    cell = 84           # letter cell size
    gap = 34
    # S: 5 rows x 3 cols; P: 5 rows x 3 cols  -> total width 3+3 cells + gap
    S = ["###", "#..", "###", "..#", "###"]
    P = ["###", "#.#", "###", "#..", "#.."]
    cols_total = 7 * cell + gap
    ox = (SIZE - cols_total) / 2.0
    oy = (SIZE - 5 * cell) / 2.0
    teal = (86, 196, 186, 255)

    def block(x0, y0, w, h, color, accent=False):
        for y in range(int(y0), int(y0 + h)):
            for x in range(int(x0), int(x0 + w)):
                c = color
                if accent and (x == int(x0) or y == int(y0)):
                    c = mix(color, teal, 0.45)
                draw_px(px, x, y, c)
                # 3D bottom-right edge
        for y in range(int(y0), int(y0 + h)):
            draw_px(px, int(x0 + w), y, mix(color, (0, 0, 0, 255), 0.4))
        for x in range(int(x0), int(x0 + w)):
            draw_px(px, x, int(y0 + h), mix(color, (0, 0, 0, 255), 0.4))

    for ry, line in enumerate(S):
        for rx, filled in enumerate(line):
            if filled == "#":
                block(ox + rx * cell, oy + ry * cell, cell, cell, ORANGE, accent=(ry == 0 and rx == 0))
    px_offset = 4 * cell + gap
    for ry, line in enumerate(P):
        for rx, filled in enumerate(line):
            if filled == "#":
                block(ox + px_offset + rx * cell, oy + ry * cell, cell, cell, ORANGE, accent=(ry == 0 and rx == 2))

    save_png(path, px)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent
    avatar_knob(out / "avatar_sp_knob.png")
    avatar_mono(out / "avatar_sp_mono.png")
    print("done:", out / "avatar_sp_knob.png", out / "avatar_sp_mono.png")
