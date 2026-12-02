#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""Lucide icons (stroked SVG on a 24 x 24 grid) -> 4-bit alpha masks in a C table.

    python3 -I scripts/lucide2mask.py OUT.h DIR NAME[:SIZE] ...

Each NAME is DIR/NAME.svg, an icon of Lucide (third_party/lucide, ISC
licence), drawn at SIZE x SIZE pixels (default 32).  Lucide icons are strokes
only (fill none, stroke-width 2, round caps and joins), so a pixel's coverage
is the share of its 4 x 4 sample points that lie within half the stroke width
of any segment of the outlines, flattened to lines; a round cap and a round
join come out of that distance by themselves.  Elements understood: path
(M L H V C S Q T A Z, absolute and relative), line, polyline, polygon, rect
(rx, ry), circle, ellipse.  Anything else is an error, so a new icon that
needs more fails loudly here instead of drawing wrong.

Output: `hmicro_icons[]` of {name, w, h, offset} and the masks, two pixels a
byte (the left one in the high nibble), rows padded to a byte; 15 is fully
covered.  drivers/display/icons.c looks names up in it for /dev/draw's
`icon` op.  Standard library only.
"""
import math
import re
import sys
import xml.etree.ElementTree as ET

NUM = re.compile(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?')


def flatten_path(d):
    """SVG path data -> list of polylines [(x, y), ...] in user units."""
    toks = re.findall(r'[MmLlHhVvCcSsQqTtAaZz]|' + NUM.pattern, d)
    i, cmd = 0, None
    x = y = sx = sy = 0.0
    lcx = lcy = None            # last control point (for S/T)
    lines, cur = [], []

    def num():
        nonlocal i
        v = float(toks[i]); i += 1
        return v

    def flag():
        # arc flags may be written without separators ("0 01 ...")
        nonlocal i
        t = toks[i]
        if t in ('0', '1'):
            i += 1
            return int(t)
        v = t[0]; toks[i] = t[1:]
        return int(v)

    def emit(px, py):
        cur.append((px, py))

    def bez(p0, p1, p2, p3, n=16):
        for k in range(1, n + 1):
            t = k / n; u = 1 - t
            emit(u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                 u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1])

    while i < len(toks):
        if re.match(r'[A-Za-z]', toks[i]):
            cmd = toks[i]; i += 1
        rel = cmd.islower()
        c = cmd.upper()
        if c == 'Z':
            emit(sx, sy); x, y = sx, sy
            lines.append(cur); cur = [(x, y)]
            lcx = lcy = None
            continue
        if c == 'M':
            nx, ny = num(), num()
            if rel:
                nx += x; ny += y
            if len(cur) > 1:
                lines.append(cur)
            cur = [(nx, ny)]
            x, y, sx, sy = nx, ny, nx, ny
            cmd = 'l' if rel else 'L'
            lcx = lcy = None
            continue
        if c == 'L':
            nx, ny = num(), num()
            if rel:
                nx += x; ny += y
            emit(nx, ny); x, y = nx, ny; lcx = lcy = None
        elif c == 'H':
            nx = num() + (x if rel else 0)
            emit(nx, y); x = nx; lcx = lcy = None
        elif c == 'V':
            ny = num() + (y if rel else 0)
            emit(x, ny); y = ny; lcx = lcy = None
        elif c in 'CS':
            if c == 'C':
                x1, y1 = num(), num()
                if rel:
                    x1 += x; y1 += y
            else:
                x1, y1 = (2 * x - lcx, 2 * y - lcy) if lcx is not None else (x, y)
            x2, y2, nx, ny = num(), num(), num(), num()
            if rel:
                x2 += x; y2 += y; nx += x; ny += y
            bez((x, y), (x1, y1), (x2, y2), (nx, ny))
            lcx, lcy = x2, y2; x, y = nx, ny
        elif c in 'QT':
            if c == 'Q':
                qx, qy = num(), num()
                if rel:
                    qx += x; qy += y
            else:
                qx, qy = (2 * x - lcx, 2 * y - lcy) if lcx is not None else (x, y)
            nx, ny = num(), num()
            if rel:
                nx += x; ny += y
            bez((x, y), (x + 2 / 3 * (qx - x), y + 2 / 3 * (qy - y)),
                (nx + 2 / 3 * (qx - nx), ny + 2 / 3 * (qy - ny)), (nx, ny))
            lcx, lcy = qx, qy; x, y = nx, ny
        elif c == 'A':
            rx, ry, phi = num(), num(), num()
            fa, fs = flag(), flag()
            nx, ny = num(), num()
            if rel:
                nx += x; ny += y
            arc(x, y, rx, ry, phi, fa, fs, nx, ny, emit)
            x, y = nx, ny; lcx = lcy = None
        else:
            raise ValueError('path command ' + cmd)
    if len(cur) > 1:
        lines.append(cur)
    return lines


def arc(x1, y1, rx, ry, phi, fa, fs, x2, y2, emit):
    """SVG elliptical arc (endpoint form; SVG 1.1 appendix F.6.5)."""
    if rx == 0 or ry == 0 or (x1 == x2 and y1 == y2):
        emit(x2, y2); return
    rx, ry = abs(rx), abs(ry)
    p = math.radians(phi)
    cp, sp = math.cos(p), math.sin(p)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = x1p**2 / rx**2 + y1p**2 / ry**2
    if lam > 1:
        rx *= math.sqrt(lam); ry *= math.sqrt(lam)
    num_ = rx**2 * ry**2 - rx**2 * y1p**2 - ry**2 * x1p**2
    den = rx**2 * y1p**2 + ry**2 * x1p**2
    co = math.sqrt(max(0.0, num_ / den))
    if fa == fs:
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not fs and dt > 0:
        dt -= 2 * math.pi
    elif fs and dt < 0:
        dt += 2 * math.pi
    n = max(4, int(abs(dt) / (math.pi / 16)) + 1)
    for k in range(1, n + 1):
        t = t1 + dt * k / n
        emit(cx + rx * math.cos(t) * cp - ry * math.sin(t) * sp,
             cy + rx * math.cos(t) * sp + ry * math.sin(t) * cp)


def ellipse(cx, cy, rx, ry, n=48):
    return [[(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]]


def rect(x, y, w, h, rx, ry):
    if rx == 0 and ry == 0:
        return [[(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]]
    d = (f'M{x + rx} {y}H{x + w - rx}A{rx} {ry} 0 0 1 {x + w} {y + ry}V{y + h - ry}'
         f'A{rx} {ry} 0 0 1 {x + w - rx} {y + h}H{x + rx}A{rx} {ry} 0 0 1 {x} {y + h - ry}'
         f'V{y + ry}A{rx} {ry} 0 0 1 {x + rx} {y}Z')
    return flatten_path(d)


def outlines(svg):
    root = ET.parse(svg).getroot()
    assert root.get('viewBox') == '0 0 24 24', svg + ': not a 24 x 24 icon'
    assert root.get('fill') == 'none' and root.get('stroke-width') == '2', svg + ': not a stroked icon'
    out = []
    for el in root.iter():
        tag = el.tag.split('}')[-1]
        f = lambda k, dflt=0.0: float(el.get(k, dflt))
        if tag in ('svg', 'title', 'desc', 'g'):
            continue
        if tag == 'path':
            out += flatten_path(el.get('d'))
        elif tag == 'line':
            out.append([(f('x1'), f('y1')), (f('x2'), f('y2'))])
        elif tag in ('polyline', 'polygon'):
            v = [float(t) for t in NUM.findall(el.get('points'))]
            pts = list(zip(v[0::2], v[1::2]))
            if tag == 'polygon':
                pts.append(pts[0])
            out.append(pts)
        elif tag == 'rect':
            rx = el.get('rx'); ry = el.get('ry')
            rx = float(rx) if rx is not None else (float(ry) if ry is not None else 0.0)
            ry = float(ry) if ry is not None else rx
            out += rect(f('x'), f('y'), f('width'), f('height'), rx, ry)
        elif tag == 'circle':
            out += ellipse(f('cx'), f('cy'), f('r'), f('r'))
        elif tag == 'ellipse':
            out += ellipse(f('cx'), f('cy'), f('rx'), f('ry'))
        else:
            raise ValueError(f'{svg}: element <{tag}> not understood')
    return out


def seg_dist2(px, py, a, b):
    ax, ay = a; bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return qx * qx + qy * qy


def render(svg, size):
    segs = [(p[k], p[k + 1]) for p in outlines(svg) for k in range(len(p) - 1)]
    if not any(len(p) > 1 for p in outlines(svg)):
        raise ValueError(svg + ': nothing to draw')
    s = 24.0 / size
    r2 = 1.0 * 1.0               # half the stroke width, squared (user units)
    rows = []
    for py in range(size):
        row = []
        for px in range(size):
            hit = 0
            for sy in range(4):
                for sx in range(4):
                    ux, uy = (px + (sx + 0.5) / 4) * s, (py + (sy + 0.5) / 4) * s
                    if any(seg_dist2(ux, uy, a, b) <= r2 for a, b in segs
                           if min(a[0], b[0]) - 1 <= ux <= max(a[0], b[0]) + 1 and min(a[1], b[1]) - 1 <= uy <= max(a[1], b[1]) + 1):
                        hit += 1
            row.append((hit * 15 + 8) // 16)
        rows.append(row)
    return rows


def main(out, d, specs):
    body, table, off = [], [], 0
    for spec in specs:
        name, _, size = spec.partition(':')
        size = int(size or 32)
        rows = render(f'{d}/{name}.svg', size)
        data = []
        for row in rows:
            row = row + [0] * (len(row) % 2)
            data += [(row[k] << 4) | row[k + 1] for k in range(0, len(row), 2)]
        label = name if size == 32 else f'{name}{size}'
        body.append(f'    /* {label} {size}x{size} */\n' + ''.join(
            '    ' + ', '.join(f'0x{v:02x}' for v in data[k:k + 16]) + ',\n' for k in range(0, len(data), 16)))
        table.append(f'    {{"{label}", {size}, {size}, {off}}},')
        off += len(data)
    with open(out, 'w') as f:
        f.write('/* Generated by scripts/lucide2mask.py from third_party/lucide (ISC). Do not edit. */\n')
        f.write(f'#define HMICRO_ICONS {len(table)}\n')
        f.write('static const unsigned char hmicro_icon_bits[] = {\n' + ''.join(body) + '};\n')
        f.write('static const struct hmicro_icon hmicro_icons[] = {\n' + '\n'.join(table) + '\n};\n')


if __name__ == '__main__':
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
