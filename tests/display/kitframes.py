#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitframes.py STREAM OUTDIR

The camera of the kit system test (tests/imxrt/kitsys.sh): the panel model's
pictures as the second UART carried them (tests/imxrt/kitsys/devices.ad,
`frame NAME`):

    FRAME <name> <width> <height>\\n  then width x height RGB565 words, big-endian

Each frame becomes OUTDIR/<name>.png (8-bit RGB) and OUTDIR/<name>.rgb565
(the raw words, for tests/imxrt/kitsys_check.py); a name used twice gets
-2, -3 ... after it.  Prints one line per frame.  Standard library only.
Exit status: 0, or 1 for a malformed stream.
"""
import struct
import sys
import zlib


def png_write(path, w, h, words):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for v in words[y * w:(y + 1) * w]:
            raw += bytes((((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xFFFFFFFF)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
                + chunk(b'IDAT', zlib.compress(bytes(raw), 6)) + chunk(b'IEND', b''))


def main(stream, outdir):
    d = open(stream, 'rb').read()
    pos, seen, bad = 0, {}, 0
    while True:
        k = d.find(b'FRAME ', pos)
        if k < 0:
            break
        e = d.find(b'\n', k)
        try:
            _, name, w, h = d[k:e].decode().split()
            w, h = int(w), int(h)
        except ValueError:
            print(f'FAIL: a malformed frame header at byte {k}'); return 1
        body = d[e + 1:e + 1 + 2 * w * h]
        if len(body) != 2 * w * h:
            print(f'FAIL: frame {name}: {len(body)} bytes, expected {2 * w * h}'); bad = 1; break
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            name = f'{name}-{seen[name]}'
        words = struct.unpack(f'>{w * h}H', body)
        png_write(f'{outdir}/{name}.png', w, h, words)
        with open(f'{outdir}/{name}.rgb565', 'wb') as f:
            f.write(struct.pack('<II', w, h) + body)
        print(f'frame {name}: {w} x {h} -> {outdir}/{name}.png')
        pos = e + 1 + 2 * w * h
    return bad


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
