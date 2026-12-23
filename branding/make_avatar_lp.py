# -*- coding: utf-8 -*-
"""LP Studio profile avatar — ~70% like the original logo:
purple diagonal gradient, white italic bold "LP" + "STUDIO", plus a small
orange terminal-cursor accent (the 30% agent twist) and subtle diagonal texture.

Outputs: avatar_lp.png (square), avatar_lp_profile.png (circular crop),
avatar_lp_preview_64.png.
"""
import math
import struct
import zlib
from pathlib import Path

SIZE = 1024
WHITE = (255, 255, 255, 255)
SHADOW = (86, 24, 150, 210)
CURSOR = (255, 170, 60, 255)

# purple diagonal gradient stops
TOP = (168, 60, 235, 255)
BOTTOM = (150, 95, 232, 255)


def draw_px(px, x, y, color):
    if 0 <= x < SIZE and 0 <= y < SIZE:
        px[y * SIZE + x] = color


def mix(c1, c2, t):
    return tuple(int(round(c1[i] + (c2[i] - c1[i]) * t)) for i in range(4))


def background(px):
    for y in range(SIZE):
        for x in range(SIZE):
            t = (x + y) / (2.0 * (SIZE - 1))
            c = mix(BOTTOM, TOP, t)
            # subtle diagonal texture stripes
            s = math.sin((x + y) / 26.0) * 5
            draw_px(px, x, y, (int(c[0] + s), int(c[1] + s), int(c[2] + s), 255))


def glyph_rows(ch):
    return {
        "L": ["##.", "#..", "#..", "#..", "###"],
        "P": ["###", "#.#", "###", "#..", "#.."],
        "S": ["###", "#..", "###", "..#", "###"],
        "T": ["###", ".#.", ".#.", ".#.", ".#."],
        "U": ["#.#", "#.#", "#.#", "#.#", "###"],
        "D": ["##.", "#.#", "#.#", "#.#", "##."],
        "I": ["###", ".#.", ".#.", ".#.", "###"],
        "O": ["###", "#.#", "#.#", "#.#", "###"],
    }[ch]


def draw_text(px, text, ox, oy, cell, color, skew=0.0, spacing=0.9):
    """Block letters; skew shifts rows: row 0 (top) moves right by `skew`."""
    for ti, ch in enumerate(text):
        g = glyph_rows(ch)
        gx0 = ox + ti * (3 + spacing) * cell
        for ry, line in enumerate(g):
            dx = skew * (len(g) - 1 - ry)
            for rx, filled in enumerate(line):
                if filled == "#":
                    for yy in range(int(oy + ry * cell), int(oy + (ry + 1) * cell)):
                        for xx in range(int(gx0 + rx * cell + dx), int(gx0 + (rx + 1) * cell + dx)):
                            draw_px(px, xx, yy, color)


def draw_text_shadow(px, text, ox, oy, cell, skew=0.0, spacing=0.9, off=12):
    draw_text(px, text, ox + off, oy + off, cell, SHADOW, skew, spacing)


def save_png(path, px):
    nested = isinstance(px[0], (list, tuple)) and isinstance(px[0][0], (list, tuple))

    def at(x, y):
        return px[y * SIZE + x] if not nested else px[y][x]

    raw = bytearray()
    for y in range(SIZE):
        raw.append(0)
        for x in range(SIZE):
            raw += struct.pack("4B", *at(x, y))

    def chunk(tag, d):
        c = struct.pack(">I", len(d)) + tag + d
        return c + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def main():
    out = Path(__file__).resolve().parent
    px = [None] * (SIZE * SIZE)
    background(px)

    # --- LP: big, bold, italic (skew)
    cell = 80
    lp_width = 2 * 3 * cell + 1.0 * cell  # two glyphs + gap
    skew = 10.0
    ox = (SIZE - lp_width) / 2.0 - 20
    oy = 140
    draw_text_shadow(px, "LP", ox, oy, cell, skew=skew, spacing=1.0, off=14)
    draw_text(px, "LP", ox, oy, cell, WHITE, skew=skew, spacing=1.0)

    # --- STUDIO: smaller, letterspaced, straight
    cell2 = 34
    st_width = 6 * 3 * cell2 + 5 * 1.2 * cell2
    ox2 = (SIZE - st_width) / 2.0
    oy2 = 620
    draw_text_shadow(px, "STUDIO", ox2, oy2, cell2, spacing=1.2, off=10)
    draw_text(px, "STUDIO", ox2, oy2, cell2, WHITE, spacing=1.2)

    # underline bar + orange cursor (the agent twist)
    bar_y = oy2 + 5 * cell2 + 16
    for x in range(150, 820):
        for y in range(bar_y, bar_y + 16):
            draw_px(px, x, y, WHITE)
    for x in range(832, 866):
        for y in range(bar_y, bar_y + 16):
            draw_px(px, x, y, CURSOR)

    save_png(out / "avatar_lp.png", px)

    # --- circular crop
    cx = cy = (SIZE - 1) / 2.0
    r = SIZE / 2.0 - 0.5
    crop = [[None] * SIZE for _ in range(SIZE)]
    for y in range(SIZE):
        dy = y - cy
        for x in range(SIZE):
            d = math.hypot(x - cx, dy)
            if d > r + 1.0:
                crop[y][x] = (0, 0, 0, 0)
            elif d > r - 1.0:
                t = max(0.0, min(1.0, (r + 1.0 - d) / 2.0))
                p = px[y * SIZE + x]
                crop[y][x] = (p[0], p[1], p[2], int(p[3] * t))
            else:
                crop[y][x] = px[y * SIZE + x]
    save_png(out / "avatar_lp_profile.png", crop)

    # --- 64px preview
    dw = 64
    fx = SIZE / dw
    small = []
    for y in range(dw):
        row = []
        for x in range(dw):
            r_acc = g_acc = b_acc = n = 0
            for yy in range(int(y * fx), int((y + 1) * fx)):
                for xx in range(int(x * fx), int((x + 1) * fx)):
                    p = crop[yy][xx]
                    a = p[3]
                    r_acc += p[0] * a; g_acc += p[1] * a; b_acc += p[2] * a; n += 255
            if n == 0:
                row.append(BG)
            else:
                row.append((r_acc // n, g_acc // n, b_acc // n, 255))
        small.append(row)
    raw = bytearray()
    for y in range(dw):
        raw.append(0)
        for x in range(dw):
            raw += struct.pack("4B", *small[y][x])

    def chunk(tag, d):
        c = struct.pack(">I", len(d)) + tag + d
        return c + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", dw, dw, 8, 6, 0, 0, 0)
    (out / "avatar_lp_preview_64.png").write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    )
    print("done:", out / "avatar_lp_profile.png")


if __name__ == "__main__":
    main()
