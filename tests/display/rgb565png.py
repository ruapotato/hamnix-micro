#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""rgb565png.py LOG OUTDIR [--font font6x13.h] [--cell 6x13]

"What the screen shows", from a test image's console output.  A test that
runs a colour panel model (tests/imxrt/models/st7796_model.ad) prints the
model's frame memory at any point it chooses (kittest_main.ad, dump_panel):

    FRAME <tag> <width> <height>
    PIX <width x 4 hex digits: one RGB565 word per pixel>     (height lines)

Each frame is written as OUTDIR/<tag>.png (8-bit RGB; the words are the
colours the driver meant: the panel's BGR filter and its inversion, which
the driver sets for an IPS panel, cancel out on the glass).  Every PNG is
read back (CRCs, zlib, filter 0) and compared.  With --font (the table
scripts/bdf2c.py made) the text on each frame is read back by matching every
cell against the glyphs, either way up, and printed under "text <tag>:";
a cell that is no glyph is '?'.  Standard library only.
Exit status: 0, or 1 for a malformed frame.
"""
import re
import struct
import sys
import zlib


def png_write(path, w, h, px):
    raw = bytearray()
    for row in px:
        raw.append(0)
        for v in row:
            raw += bytes((((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(bytes(raw), 9)) + chunk(b'IEND', b''))
    return bytes(raw)


def png_raw(path):
    d = open(path, 'rb').read()
    assert d[:8] == b'\x89PNG\r\n\x1a\n'
    pos, idat = 8, b''
    while pos < len(d):
        n, t = struct.unpack('>I4s', d[pos:pos + 8])
        body = d[pos + 8:pos + 8 + n]
        assert struct.unpack('>I', d[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(t + body) & 0xFFFFFFFF, 'CRC'
        if t == b'IDAT':
            idat += body
        pos += 12 + n
    return zlib.decompress(idat)


def load_glyphs(path, ch):
    glyphs = {}
    for m in re.finditer(r'^\s+\{([^}]*)\},\s+/\* (.*?) \*/', open(path).read(), re.M):
        bits = tuple(int(v, 16) for v in m.group(1).split(','))
        assert len(bits) == ch
        glyphs.setdefault(bits, eval(m.group(2)))
    return glyphs


def read_text(px, w, h, glyphs, cw, ch):
    mask = (0xFF << (8 - cw)) & 0xFF
    lines = []
    for cy in range(h // ch):
        s = ''
        for cx in range(w // cw):
            cell = [px[cy * ch + r][cx * cw:cx * cw + cw] for r in range(ch)]
            bg = cell[ch - 1][cw - 1]           # the bottom right pixel is no glyph's in misc-fixed
            bits = tuple(sum(0x80 >> b for b in range(cw) if cell[r][b] != bg) for r in range(ch))
            two = len({v for row in cell for v in row}) <= 2
            inv = tuple((~v) & mask for v in bits)
            s += glyphs.get(bits, glyphs.get(inv, '?')) if two else '?'
        lines.append(s.rstrip())
    return lines


def frames(log):
    """-> [(tag, w, h, rows of words)]"""
    out, cur = [], None
    for line in open(log, errors='replace'):
        line = line.rstrip('\r\n')
        if line.startswith('FRAME '):
            _, tag, w, h = line.split()
            cur = (tag, int(w), int(h), [])
            out.append(cur)
        elif line.startswith('PIX ') and cur is not None:
            r = line[4:].strip()
            cur[3].append([int(r[i:i + 4], 16) for i in range(0, len(r), 4)])
    return out


def main():
    args = sys.argv[1:]
    font, cw, ch, pos = None, 6, 13, []
    while args:
        a = args.pop(0)
        if a == '--font':
            font = args.pop(0)
        elif a == '--cell':
            cw, ch = (int(v) for v in args.pop(0).split('x'))
        else:
            pos.append(a)
    log, outdir = pos
    glyphs = load_glyphs(font, ch) if font else None
    bad = 0
    fs = frames(log)
    for tag, w, h, px in fs:
        if len(px) != h or any(len(r) != w for r in px):
            print(f'FAIL: frame {tag}: {len(px)} rows, expected {h} of {w} pixels'); bad = 1; continue
        name = f'{outdir}/{tag}.png'
        raw = png_write(name, w, h, px)
        if png_raw(name) != raw:
            print(f'FAIL: {name} reads back differently'); bad = 1
        print(f'frame {tag}: {w} x {h} -> {name}')
        if glyphs:
            print(f'text {tag}:')
            for l in read_text(px, w, h, glyphs, cw, ch):
                print('    |' + l)
    if not fs:
        print('FAIL: no FRAME in ' + log); bad = 1
    return bad


if __name__ == '__main__':
    sys.exit(main())
