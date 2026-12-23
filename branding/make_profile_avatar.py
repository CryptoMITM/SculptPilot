# -*- coding: utf-8 -*-
"""
Finalize the SculptPilot profile avatar: circular crop + size previews.

Reads avatar_sp_knob.png (RGBA 1024), applies a GitHub-style circular mask,
outputs:
  avatar_profile.png  — 1024x1024, circular alpha (upload this)
  preview_256.png     — what it looks like at 256 px
  preview_64.png      — what it looks like at 64 px (comment-size check)
"""
import math
import struct
import zlib
from pathlib import Path

SRC = Path(__file__).resolve().parent / "avatar_sp_knob.png"


def read_png_rgba(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    w = h = None
    idat = bytearray()
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if tag == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
            assert depth == 8 and ctype == 6, "expect 8-bit RGBA"
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
        pos += 12 + length
    raw = zlib.decompress(bytes(idat))
    stride = w * 4
    out = [[None] * w for _ in range(h)]
    prev = [0] * stride
    off = 0
    for y in range(h):
        ft = raw[off]
        line = bytearray(raw[off + 1:off + 1 + stride])
        off += 1 + stride
        if ft == 1:
            for i in range(4, stride):
                line[i] = (line[i] + line[i - 4]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = line[i - 4] if i >= 4 else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        prev = bytes(line)
        row = out[y]
        for x in range(w):
            row[x] = (line[4 * x], line[4 * x + 1], line[4 * x + 2], line[4 * x + 3])
    return w, h, out


def write_png_rgba(path, w, h, px):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += struct.pack("4B", *px[y][x])

    def chunk(tag, d):
        c = struct.pack(">I", len(d)) + tag + d
        return c + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    Path(path).write_bytes(out)


def circular_crop(px, size):
    cx = cy = (size - 1) / 2.0
    r = size / 2.0 - 0.5
    for y in range(size):
        dy = y - cy
        for x in range(size):
            dx = x - cx
            d = math.hypot(dx, dy)
            if d > r + 1.0:
                px[y][x] = (0, 0, 0, 0)
            elif d > r - 1.0:
                t = max(0.0, min(1.0, (r + 1.0 - d) / 2.0))
                p = px[y][x]
                px[y][x] = (p[0], p[1], p[2], int(p[3] * t))


def box_resize(px, sw, sh, dw, dh):
    out = []
    fx = sw / dw
    fy = sh / dh
    for y in range(dh):
        y0, y1 = int(y * fy), max(int((y + 1) * fy), int(y * fy) + 1)
        row = []
        for x in range(dw):
            x0, x1 = int(x * fx), max(int((x + 1) * fx), int(x * fx) + 1)
            r = g = b = a = 0
            n = 0
            for yy in range(y0, min(y1, sh)):
                for xx in range(x0, min(x1, sw)):
                    p = px[yy][xx]
                    r += p[0] * p[3]; g += p[1] * p[3]; b += p[2] * p[3]; a += p[3]; n += 255
            if a == 0:
                row.append((34, 39, 51, 255))
            else:
                row.append((r // n if n else 0, g // n if n else 0, b // n if n else 0, min(255, a * 255 // n)))
        out.append(row)
    return out


def main():
    w, h, px = read_png_rgba(SRC)
    assert w == h == 1024, (w, h)
    circular_crop(px, w)
    out_dir = SRC.parent
    write_png_rgba(out_dir / "avatar_profile.png", w, h, px)
    for name, dw in (("preview_256.png", 256), ("preview_64.png", 64)):
        small = box_resize(px, w, h, dw, dw)
        write_png_rgba(out_dir / name, dw, dw, small)
    print("done:", out_dir / "avatar_profile.png")


if __name__ == "__main__":
    main()
