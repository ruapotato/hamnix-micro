#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitsys_check.py FRAMEDIR FONT_H SHELL_TXT

The checks of the kit system test (tests/imxrt/kitsys.sh): what the panel
showed at each `frame NAME` of tests/imxrt/kitsys_session.sh, read from
FRAMEDIR/NAME.rgb565 (tests/display/kitframes.py).  Pixels and regions are
compared with the colours flick draws (user/progs/flick.ad, Flick's palette),
and text is read back from the pixels through the font table FONT_H
(scripts/bdf2c.py's misc-fixed 6x13): every character cell at the place the
shell puts it must be that glyph in that colour, pixel for pixel.  The text
in a card's preview is read the same way through font4x6.h beside FONT_H
(the small font: lib/flick/sb.ad, /dev/draw's op `small`).  The
positions are flick's layout (docs/flick-micro.md, section 2).  SHELL_TXT,
the session's transcript, gives /dev/draw's counters at each `pix NAME`:
the pixels each step sent, printed as a table and bounded.
Standard library only.  Exit status: the number of failed checks.
"""
import os
import re
import struct
import sys


def c565(rgb):
    return (((rgb >> 19) & 31) << 11) | (((rgb >> 10) & 63) << 5) | ((rgb >> 3) & 31)


def blend(c, d, a):
    na = 255 - a
    r = (((c >> 11) & 31) * a + ((d >> 11) & 31) * na + 127) // 255
    g = (((c >> 5) & 63) * a + ((d >> 5) & 63) * na + 127) // 255
    b = ((c & 31) * a + (d & 31) * na + 127) // 255
    return (r << 11) | (g << 5) | b


BG, BAR, SURF = c565(0x0a0a0f), c565(0x12121a), c565(0x1a1a24)
PRI, ACC, TXT, DIM = c565(0x4a9eff), c565(0xe94560), c565(0xffffff), c565(0x888899)
DOT_OFF = c565(0x333344)
TEAL = c565(0x0d9488)
TILES = [c565(0x1e293b), PRI, ACC, c565(0xf59e0b), c565(0x8b5cf6), TEAL]
NAMES = ['Terminal', 'System', 'Clock', 'Calculator', 'Music', 'Audiobooks']

fails = 0
checks = 0


def check(ok, what):
    global fails, checks
    checks += 1
    print(('ok: ' if ok else 'FAIL: ') + what)
    if not ok:
        fails += 1


class Frame:
    def __init__(self, path):
        d = open(path, 'rb').read()
        self.w, self.h = struct.unpack('<II', d[:8])
        self.px = struct.unpack(f'>{self.w * self.h}H', d[8:])

    def at(self, x, y):
        return self.px[y * self.w + x]


def load_font(path):
    rows = {}
    for m in re.finditer(r'^\s+\{([^}]*)\},\s+/\* (.*?) \*/', open(path).read(), re.M):
        rows[eval(m.group(2))] = tuple(int(v, 16) for v in m.group(1).split(','))
    return rows


FONT = None
SMALL = None                # the 4 x 6 font of the cards' previews


SW_SP = 90


def card_box(i, pos):
    """Card i of the switcher with the row scrolled to pos (user/progs/flick.ad card_box,
    card_h): (x, y, w, h, scale of 1024).  A card is its title strip over the app's whole
    screen, 320 x 460 scaled to the card's width less the frame: 256 x 385 in the middle."""
    d = i * SW_SP - pos
    sc = max(768, 1024 - abs(d) * 1024 // SW_SP // 10)
    w = 256 * sc // 1024
    h = 24 * sc // 1024 + ((w - 8) * 460 + 319) // 320 + 4
    return 160 + d - w // 2, 238 - h // 2, w, h, sc


class Preview:
    """The transform of card (x, y, w, h, sc)'s preview (user/progs/flick.ad draw_card,
    lib/flick/sb.ad): app pixel (X, Y) is at (px + X * s / 1024, py + Y * s / 1024)."""
    def __init__(self, box):
        x, y, w, h, sc = box
        th = 24 * sc // 1024
        self.px, self.py, self.pw, self.ph = x + 4, y + th, w - 8, h - th - 4
        self.s = self.pw * 1024 // 320
        self.pitch = self.s * 3 // 2            # of a character, in 1/256 pixel

    def cell(self, X, Y, i):
        """Top left of the small cell of character i of 6 x 13 text at app (X, Y)."""
        x256 = self.px * 256 + X * self.s // 4
        return (x256 // 256) + ((x256 % 256 + i * self.pitch) >> 8), self.py + (Y + 11) * self.s // 1024 - 5

    def inside(self, X, Y, n):
        x, y = self.cell(X, Y, n - 1)
        return x + 4 <= min(320, self.px + self.pw) and y + 6 <= self.py + self.ph and self.cell(X, Y, 0)[0] >= 0


def small_at(f, pv, X, Y, s, fg):
    """1 when 6 x 13 text s at app (X, Y) is in the preview in the small font, colour fg:
    in every 4 x 6 cell the glyph's ink fg and the other pixels not."""
    for i, c in enumerate(s):
        x, y = pv.cell(X, Y, i)
        g = SMALL[c]
        for r in range(6):
            for b in range(4):
                if (f.at(x + b, y + r) == fg) != bool(g[r] & (0x80 >> b)):
                    return False
    return True


def read_small(f, pv, X, Y, n, bg):
    """n small cells of text at app (X, Y): each the glyph its non-bg pixels make, or '?'."""
    inv = {v: k for k, v in SMALL.items()}
    s = ''
    for i in range(n):
        x, y = pv.cell(X, Y, i)
        bits = tuple(sum(0x80 >> b for b in range(4) if f.at(x + b, y + r) != bg) for r in range(6))
        s += ' ' if not any(bits) else inv.get(bits, '?')
    return s


def card_term_lines(f, pv, lines):
    """The terminal's rows in a card, read from the small glyphs: row r's text
    is looked for where the scene builder puts it (one op from the row's
    first character, lib/flick/term.ad); the rows that are wholly inside the
    card."""
    out = []
    for r, want in enumerate(lines):
        c0 = len(want) - len(want.lstrip())
        n = max(len(want) - c0, 1)
        X, Y = 1 + c0 * 6, 2 + r * 13
        if not pv.inside(X, Y, n):
            break
        out.append(' ' * c0 + read_small(f, pv, X, Y, n, BG).rstrip())
    return out


def glyph_at(f, x, y, ch, fg, sc=1):
    """1 when character ch is at (x, y) in colour fg, scale sc: its ink pixels fg, the others not."""
    g = FONT[ch]
    for r in range(13 * sc):
        bits = g[r // sc]
        for b in range(6 * sc):
            ink = bits & (0x80 >> (b // sc))
            if (f.at(x + b, y + r) == fg) != bool(ink):
                return False
    return True


def text_at(f, x, y, s, fg, sc=1):
    return all(glyph_at(f, x + i * 6 * sc, y, c, fg, sc) for i, c in enumerate(s))


def textc_x(x, w, s, sc=1):
    n = len(s) * 6 * sc
    return x + int((w - n) / 2)


def read_cells(f, x, y, n, bg):
    """n cells from (x, y): each the glyph its non-bg pixels make, or '?'."""
    inv = {v: k for k, v in FONT.items()}
    s = ''
    for i in range(n):
        bits = tuple(sum(0x80 >> b for b in range(6) if f.at(x + i * 6 + b, y + r) != bg) for r in range(13))
        s += ' ' if not any(bits) else inv.get(bits, '?')
    return s.rstrip()


def term_lines(f, rows=35):
    return [read_cells(f, 1, 22 + r * 13, 53, BG) for r in range(rows)]


# the on-screen keyboard (lib/flick/osk.ad)
KB_BG, KEY_BG, KEY_FN, KEY_DN, KEY_ARM = c565(0x12121a), c565(0x2a2a3c), c565(0x1e1e2c), c565(0x4a4a66), c565(0x24324a)


def kb_shown(f):
    return f.at(1, 341) == KB_BG and f.at(5, 341) == KEY_BG and f.at(5, 303) == KEY_FN


def kb_row(f, r, s):
    # the labels of character row r (1..3) read s; a '"' is drawn as two
    # ticks, "''" (the scene grammar has no '"' in a string)
    x0 = {1: 13, 2: 29, 3: 61}[r]
    y = 286 + r * 38 + 10
    return all(text_at(f, x0 + i * 32 - 3, y, "''", TXT) if c == '"' else glyph_at(f, x0 + i * 32, y, c, TXT)
               for i, c in enumerate(s))


def kb_icon(f, col):
    return sum(f.at(x, y) == col for x in range(208, 224) for y in range(2, 18)) > 15


def title(f, s):
    return text_at(f, textc_x(0, 320, s), 4, s, TXT)


def tile_xy(i):
    return 1 + (i % 3) * 106 + 21, 36 + (i // 3) * 104


def dots(f, which):
    return all(f.at(147 + i * 14, 455) == (PRI if i == which else DOT_OFF) for i in range(3))


def main(fdir, font, shell):
    global FONT, SMALL
    FONT = load_font(font)
    SMALL = load_font(os.path.join(os.path.dirname(font), 'font4x6.h'))
    fr = {}

    def F(name):
        if name not in fr:
            try:
                fr[name] = Frame(f'{fdir}/{name}.rgb565')
            except OSError:
                fr[name] = None
        return fr[name]

    def need(name):
        f = F(name)
        check(f is not None and (f.w, f.h) == (320, 480), f'frame {name}: taken, 320 x 480 (portrait)')
        return f

    f = need('home')
    if f:
        check(f.at(160, 1) == BAR and f.at(300, 18) == BAR, 'home: the status bar, 20 pixels, #12121a')
        check(title(f, 'Home'), 'home: the title "Home" in the bar, centred')
        clock = read_cells(f, 6, 4, 7, BAR)
        check(re.fullmatch(r'\d:\d\d:\d\d', clock) is not None, f'home: the time up in the bar reads "{clock}" (H:MM:SS)')
        mems = [read_cells(f, 294 - n * 6, 4, n, BAR) for n in range(7, 1, -1)]
        mem = next((m for m in mems if re.fullmatch(r'\d+K', m)), mems)
        check(isinstance(mem, str), f'home: free memory in the bar, right-aligned, reads "{mem}"')
        for i in range(6):
            x, y = tile_xy(i)
            check(f.at(x + 32, y + 4) == TILES[i] and f.at(x + 4, y + 32) == TILES[i] and f.at(x, y) == BG,
                  f'home: tile {i} ({NAMES[i]}) at ({x}, {y}): 64 x 64, rounded, its colour')
            check(text_at(f, textc_x(x - 21, 106, NAMES[i]), y + 74, NAMES[i], TXT), f'home: the label "{NAMES[i]}" under tile {i}')
        x, y = tile_xy(0)
        check(sum(f.at(x + 16 + i, y + 16 + j) == c565(0x4ade80) for i in range(32) for j in range(32)) > 60,
              'home: the terminal icon drawn in green on its tile')
        check(dots(f, 1), 'home: the middle of the three dots is lit (notifications, home, open apps)')
        check(f.at(160, 469) == c565(0x555566), 'home: the home bar')
    f = need('pill')
    if f:
        check(f.at(55, 236) == blend(PRI, BG, 200) and f.at(45, 236) == BG and f.at(55, 340) == BG,
              'pill: half way through a swipe from the left edge, a 10 x 64 pill follows the finger (x 50..59)')
    f = need('notifications')
    if f:
        check(title(f, 'Notifications'), 'notifications: the title')
        check(f.at(14, 60) == SURF and text_at(f, 62, 44, 'Welcome to Flick Micro', TXT), 'notifications: a card, "Welcome to Flick Micro"')
        check(text_at(f, textc_x(100, 120, 'Clear all'), 421, 'Clear all', ACC), 'notifications: "Clear all"')
        check(dots(f, 0), 'notifications: the left dot is lit')
    f = need('home2')
    if f:
        check(title(f, 'Home') and dots(f, 1), 'swipe left from the right edge in the notifications: home again')
    f = need('apps-empty')
    if f:
        check(title(f, 'Open apps') and dots(f, 2), 'swipe left from the right edge on home: open apps, the right dot lit')
        check(text_at(f, textc_x(0, 320, 'No open apps'), 224, 'No open apps', DIM), 'open apps: "No open apps"')
    f = need('terminal')
    if f:
        check(title(f, 'Terminal'), 'tap on the terminal tile: the terminal, its name in the bar')
        L = term_lines(f)
        check(any(l.startswith('hamsh$') for l in L), f'terminal: hamsh\'s prompt on the screen (rows: {[l for l in L if l][:4]})')
        check(L[0] == "hamsh - Hamnix shell. Type 'help'.", f'terminal: the banner\'s em dash (UTF-8) shown as "-": "{L[0]}"')
        check(kb_shown(f) and kb_row(f, 1, 'qwertyuiop') and kb_row(f, 2, 'asdfghjkl') and kb_row(f, 3, 'zxcvbnm'),
              'terminal: the on-screen keyboard docked at the bottom (y 282..480), its letters')
        check(text_at(f, 11, 296, 'esc', TXT) and text_at(f, 13, 448, '123', TXT) and kb_icon(f, PRI),
              'terminal: the keyboard\'s esc and 123 keys; its key in the status bar lit')
    f = need('terminal-echo')
    if f:
        check(not kb_shown(f) and kb_icon(f, DIM), 'terminal: a key typed on the CardKB hides the on-screen keyboard (its bar key dim)')
        L = term_lines(f)
        k = next((i for i, l in enumerate(L) if l == 'hamsh$ echo flick-ok'), None)
        check(k is not None and L[k + 1] == 'flick-ok' and L[k + 2].startswith('hamsh$'),
              'terminal: keys typed on the CardKB reach hamsh: "echo flick-ok", its output, the next prompt')
    f = need('home-running')
    if f:
        x, y = tile_xy(0)
        x1, _ = tile_xy(1)
        check(title(f, 'Home') and f.at(x + 32, y + 69) == PRI and f.at(x1 + 32, y + 69) == BG,
              'swipe up from the bottom: home; a dot under the terminal (it runs), none under System')
    f = need('system')
    if f:
        check(title(f, 'System'), 'tap on System: the system app')
        check(text_at(f, 72, 34, 'Hamnix Micro', TXT, 2), 'system: "Hamnix Micro" at twice the font size')
        check(text_at(f, 16, 146, 'Uptime', DIM) and text_at(f, 16, 270, 'Panel', DIM) and text_at(f, 136, 270, 'ST7796U 320 x 480', TXT),
              'system: the rows "Uptime" ... "Panel  ST7796U 320 x 480"')
        up = read_cells(f, 136, 146, 8, BG)
        check(re.fullmatch(r'\d:\d\d:\d\d', up) is not None, f'system: the uptime reads "{up}"')
    CARD = c565(0x2a2a3c)

    def card_title(f, i, pos, name):
        x, y, w, h, sc = card_box(i, pos)
        th = 24 * sc // 1024
        return text_at(f, x + 10, y + (th - 13) // 2, name, TXT)

    def preview_ink(f, i, pos):
        x, y, w, h, sc = card_box(i, pos)
        th = 24 * sc // 1024
        return sum(f.at(xx, yy) not in (BG, CARD) for xx in range(max(0, x + 4), min(320, x + w - 4), 2) for yy in range(y + th, y + h - 4, 2))

    f = need('apps-3')
    if f:
        check(title(f, 'Open apps') and dots(f, 2), 'switcher: from an app, the open apps; the right dot lit')
        check(card_box(0, 0) == (32, 46, 256, 385, 1024) and card_title(f, 0, 0, 'Clock') and f.at(33, 240) == CARD and f.at(160, 43) == BG
              and f.at(160, 429) == CARD and f.at(160, 434) == BG,
              'switcher, three apps: the most recent (Clock) in the middle, a card 256 x 385 at (32, 46), its name in its title strip')
        pv = Preview(card_box(0, 0))
        check((pv.pw, pv.ph) == (248, 357) and pv.ph * 320 >= pv.pw * 460 > (pv.ph - 1) * 320
              and small_at(f, pv, 43, 250, 'time since start (the clock is not set)', DIM) and small_at(f, pv, 115, 268, 'setdate sets it', DIM),
              'switcher: a card has the shape of an app (David, 2026-12-11): its preview is the app\'s whole 320 x 460 at 248 x 357, no row cut; '
              'the clock\'s two lines under the time in the small font')
        check(text_at(f, 64, 26, 'tap to switch, flick up to close', DIM) and all(f.at(x, y) == BG for x in range(40, 280, 3) for y in range(436, 450)) and dots(f, 2),
              'switcher: the hint is above the cards (y 26), nothing between the cards and the dots, the dots where they were')
        check(f.at(300, 68) == CARD and f.at(10, 68) == BG, 'switcher: the next card (System) peeks out on the right, nothing on the left')
        check(preview_ink(f, 0, 0) > 200, f'switcher: the middle card shows a preview of the clock\'s screen ({preview_ink(f, 0, 0)} pixels of it sampled)')
    f = need('apps-scroll')
    if f:
        check(card_title(f, 1, 80, 'System'), 'switcher, half way through a scroll: the cards followed the finger (80 pixels: System nearly in the middle, on top, scaled 0.99)')
        pv = Preview(card_box(1, 80))
        check(pv.s != Preview(card_box(1, 90)).s and small_at(f, pv, 16, 126, 'Uptime', DIM) and small_at(f, pv, 136, 250, 'ST7796U 320 x 480', TXT),
              f'switcher, half way: the preview\'s text follows the card\'s scale ({pv.s}/1024: a pitch of {pv.pitch}/256 pixels)')
    f = need('apps-snap')
    if f:
        check(card_title(f, 1, 90, 'System') and f.at(10, 68) == CARD and f.at(300, 68) == CARD,
              'switcher, the finger lifted: System at rest in the middle, Clock and Terminal peek out on both sides')
        check(preview_ink(f, 1, 90) > 200, 'switcher: System\'s card shows its screen (the title at its own size)')
        pv = Preview(card_box(1, 90))
        check(pv.s == 793 and small_at(f, pv, 16, 126, 'Uptime', DIM) and small_at(f, pv, 16, 250, 'Panel', DIM) and small_at(f, pv, 136, 250, 'ST7796U 320 x 480', TXT),
              'switcher: the preview\'s text is letters, not blocks: "Uptime", "Panel", "ST7796U 320 x 480" in the small font (4 x 6), '
              'each character where the 6 x 13 cell scaled by 793/1024 is, pixel for pixel, in the row\'s colours')
        up = read_small(f, pv, 136, 126, 8, BG).rstrip()
        check(re.fullmatch(r'\d:\d\d:\d\d', up) is not None, f'switcher: the uptime in the card reads "{up}" (the preview is live)')
    f = need('apps-2')
    if f:
        check(card_title(f, 1, 90, 'Terminal') and f.at(10, 68) == CARD and f.at(300, 68) == BG,
              'switcher: System flicked up is closed; two cards, Terminal in the middle, Clock peeking left')
        check(preview_ink(f, 1, 90) > 50, 'switcher: the terminal\'s card shows its lines')
    fc = f
    f = need('terminal-again')
    if f:
        check(title(f, 'Terminal') and 'flick-ok' in term_lines(f), 'tap on the card: the terminal again, as it was')
    if f and fc:
        # the card's rows against the terminal's own, both read from pixels
        full = term_lines(f)
        last = max(r for r in range(len(full)) if full[r])
        if full[last].endswith('?'):
            full[last] = full[last][:-1].rstrip()      # the cursor's cell (a card has no cursor)
        pv = Preview(card_box(1, 90))
        got = card_term_lines(fc, pv, full)
        shown = [l for l in got if l.strip()]
        check(len(got) == 35 and got == full and 'flick-ok' in got and any(l.endswith('echo flick-ok') for l in got),
              f'switcher: the terminal\'s card is readable and whole: all its {len(got)} rows (35: down to the last), read glyph by glyph from the small font, '
              f'are the terminal\'s own ({len(shown)} with text: {shown[:3]} ...)')
        ink = [sum(fc.at(pv.cell(1, 2 + r * 13, 0)[0] + i, pv.cell(1, 2 + r * 13, 0)[1] + j) != BG for j in range(6))
               for r in range(len(got)) if got[r].strip() for i in range(len(got[r].rstrip()) * pv.pitch // 256)]
        check(len(ink) > 0 and max(ink) <= 5 and sum(1 for v in ink if v == 0) * 5 > len(ink),
              f'switcher: no solid bar in the terminal\'s card: of the {len(ink)} pixel columns under its text none is ink from top to bottom, '
              f'{sum(1 for v in ink if v == 0)} are empty (the gaps between letters)')
    f = need('keyboard')
    if f:
        check(kb_shown(f) and kb_icon(f, PRI), 'keyboard: the bar\'s keyboard key shows it again')
        L = term_lines(f, 20)
        check(any(l.startswith('hamsh$') for l in L), 'keyboard: the terminal\'s 20 rows above it, the prompt on them')
    f = need('keyboard-press')
    if f:
        check(f.at(80, 276) == PRI and text_at(f, 68, 283, 'e', TXT, 2) and f.at(69, 341) == KEY_DN,
              'keyboard: "e" held: the key pressed, a balloon above it with the "e" twice as large')
    f = need('keyboard-echo')
    if f:
        L = term_lines(f, 20)
        k = next((i for i, l in enumerate(L) if l == 'hamsh$ echo hi'), None)
        check(k is not None and L[k + 1] == 'hi', f'keyboard: "echo hi" tapped (after an "e" and backspace) runs: "hi" (rows: {[l for l in L if l][-4:]})')
    f = need('keyboard-shift')
    if f:
        check(kb_row(f, 1, 'QWERTYUIOP') and kb_row(f, 3, 'ZXCVBNM') and f.at(6, 417) == KEY_ARM,
              'keyboard: shift tapped: capitals on the keys, shift lit')
    f = need('keyboard-123')
    if f:
        check(kb_row(f, 1, '1234567890') and kb_row(f, 2, '|><&;$~"\'') and kb_row(f, 3, '()*?!=_')
              and text_at(f, 13, 448, 'abc', TXT) and text_at(f, 15, 410, '#+=', TXT),
              'keyboard: the 123 layer: digits and the shell\'s symbols, abc, #+=')
    f = need('keyboard-sym2')
    if f:
        check(kb_row(f, 1, '[]{}#@%^+\\') and kb_row(f, 2, '`,:<>|&;$') and kb_row(f, 3, '()\'"~!?') and text_at(f, 15, 410, '123', TXT),
              'keyboard: the #+= layer: the rest of the symbols')
    f = need('keyboard-ctrl')
    if f:
        L = term_lines(f, 20)
        k = next((i for i, l in enumerate(L) if l == 'hamsh$ echo Hi;echo a_b=OK'), None)
        check(k is not None and L[k + 1] == 'Hi' and L[k + 2] == 'a_b=OK',
              f'keyboard: shift, the 123 layer, backspace and caps lock: "echo Hi;echo a_b=OK" runs (rows: {[l for l in L if l][-8:]})')
        check(any(l.startswith('hamsh$ echo bad') for l in L) and 'bad' not in L and L.count('a_b=OK') == 2,
              'keyboard: Ctrl + c drops the line "echo bad"; the up arrow and Enter run the last command again')
    f = need('keyboard-sym')
    if f:
        L = term_lines(f, 20)
        sym = "|><&;$~/\\-_='`*?[]{}()#!@%^+"
        k = next((i for i, l in enumerate(L) if l == "hamsh$ echo '" + sym + "'"), None)
        check(k is not None and L[k + 1] == sym, f'keyboard: every symbol a shell needs typed and echoed: {sym} (rows: {[l for l in L if l][-6:]})')
        check("it's" in L, 'keyboard: echo "it\'s": the quotes')
    f = need('keyboard-hidden')
    if f:
        L = term_lines(f)
        check(not kb_shown(f) and kb_icon(f, DIM) and any(l.startswith('hamsh$') for l in L[:20]) and all(l == '' for l in L[20:]),
              'keyboard: its hide key: gone, the terminal\'s 35 rows back (blank below the prompt)')
    f = need('keyboard-swipe-up')
    if f:
        check(title(f, 'Terminal') and kb_shown(f), 'a short swipe up from the bottom in the terminal: the keyboard (still the terminal, not home)')
    f = need('keyboard-swipe-down')
    if f:
        check(title(f, 'Terminal') and not kb_shown(f), 'a swipe down on the keyboard: hidden, still the terminal')
    f = need('terminal-long')
    cmd = 'echo long-' + 'abcdefghijABCDEFGHIJ' * 3
    full = 'hamsh$ ' + cmd
    if f:
        L = [l for l in term_lines(f) if l]
        n = sum(1 for l in L if l.startswith('hamsh$ echo long-'))
        check(n == 1 and len(L) >= 2 and L[-2] == full[:52] and L[-1].rstrip('?').rstrip() == full[52:],
              f'terminal: a line of {len(full)} characters typed (53 columns): on the screen once, in two rows of the editor\'s own wrapping '
              f'(52 and {len(full) - 52} characters), not once more for every key after the wrap ({n} row(s) begin with the prompt and the command)')
    f = need('terminal-long-run')
    if f:
        L = [l for l in term_lines(f) if l]
        out = cmd[5:]
        check(len(L) >= 5 and L[-5:-1] == [full[:52], full[52:], out[:53], out[53:]] and L[-1].startswith('hamsh$'),
              f'terminal: Enter: the output below the two rows, then the prompt ({L[-3:]})')
    f = need('closed')
    if f:
        x, y = tile_xy(0)
        check(title(f, 'Home') and f.at(x + 32, y + 69) == BG, 'swipe down from the top: the terminal closed, home, no dot under it')
    f = need('apps-1')
    if f:
        check(title(f, 'Open apps') and card_title(f, 0, 0, 'Clock') and f.at(300, 68) == BG and f.at(10, 68) == BG,
              'F3: the switcher with one card (Clock), alone')
    f = need('keys-system')
    if f:
        check(title(f, 'System'), 'Esc, right arrow, Enter: home, System selected, opened')
    f = need('calc')
    if f:
        check(title(f, 'Calculator') and text_at(f, 296 - 3 * 18, 64, '408', TXT, 3), 'calculator: "12*34=" typed reads 408')
    f = need('calc-tap')
    if f:
        check(text_at(f, 296 - 2 * 18, 64, '12', TXT, 3), 'calculator: C 7 + 5 = tapped reads 12')
    f = need('clock')
    if f:
        check(title(f, 'Clock'), 'clock: its name in the bar')
        t = ''.join(c if glyph_at(f, 16 + i * 36, 170, c, TXT, 6) else '?' for i, c in enumerate('00:00:00') if c == ':')
        check(t == '::', 'clock: the time at six times the font size (its colons in place)')
    f = need('notifications-2')
    if f:
        texts = [read_cells(f, 62, 32 + i * 62 + 12, 40, SURF) for i in range(6)]
        check('Terminal closed' in texts and 'Terminal: hamsh started' in texts, f'F2: notifications: {texts[:4]}')

    f = F('console-back')
    check(f is not None and (f.w, f.h) == (480, 320), 'flick killed, a key pressed: the screen is the console\'s again, landscape 480 x 320')
    if f:
        lines = [read_cells(f, 0, r * 13, 80, f.at(479, 319)) for r in range(24)]
        check(any(l.startswith('hamsh$') for l in lines), 'console-back: the console\'s text redrawn (a "hamsh$" prompt on it)')
    check(re.search(r'size 480 320 .* console 1', open(shell, errors='replace').read()) is not None, 'console-back: /dev/draw/ctl says console 1')

    # the Music app (lib/flick/music.ad)
    txt = open(shell, errors='replace').read()

    def ctl(tag):
        m = re.search(r'\n%s\s*\n((?:[a-z]+ .*\n){8})' % tag, txt)
        return dict(l.split(' ', 1) for l in m.group(1).splitlines()) if m else {}
    VIOLET = c565(0x8b5cf6)
    f = need('music')
    if f:
        check(title(f, 'Music'), 'music: tap on the Music tile: its name in the bar')
        rows = [read_cells(f, 44, 328, 30, SURF)] + [read_cells(f, 44, 328 + r * 32, 30, BG) for r in range(1, 5)]
        check(rows == ['A long tone', 'Ab tone', 'adpcm', 'bad-24bit', 'high-96k'], f'music: the .wav files of /sd/music (long names, lower case), sorted, without ".wav" (rows: {rows})')
        check(text_at(f, 100, 82, 'Stopped', DIM) and text_at(f, 24, 158, '8 files', DIM), 'music: "Stopped", "8 files" (the seven WAVs and an MP3)')
        check(f.at(30, 60) == VIOLET and f.at(160, 228) == PRI, 'music: the violet tile, the play button')
    f = need('apps-music')
    if f:
        # (until 2026-12-11 a card of Music, Files or Audiobooks made a list
        # /dev/draw refused, for an icon name: the open apps did not appear)
        pv = Preview(card_box(0, 0))
        check(title(f, 'Open apps') and text_at(f, 42, 51, 'Music', TXT), 'music in the open apps: the switcher is drawn, the middle card is Music\'s')
        check(small_at(f, pv, 100, 62, 'Stopped', DIM) and small_at(f, pv, 24, 138, '8 files', DIM) and text_at(f, pv.px + 100 * pv.s // 1024, pv.py + 30 * pv.s // 1024, 'Music', TXT),
              'music\'s card: "Stopped" and "8 files" in the small font, the name (twice the font in the app) at the font\'s size')
        vx, vy = pv.px + 72 * pv.s // 1024 + (16 * pv.s // 1024 - 16) // 2, pv.py + 262 * pv.s // 1024 + (16 * pv.s // 1024 - 16) // 2
        ink = sum(f.at(vx + i, vy + j) != SURF and f.at(vx + i, vy + j) != BG for i in range(16) for j in range(16))
        mx, my = pv.px + 26 * pv.s // 1024 + (32 * pv.s // 1024 - 16) // 2, pv.py + 254 * pv.s // 1024 + (32 * pv.s // 1024 - 16) // 2
        bar = [j for j in range(16) if sum(f.at(mx + i, my + j) != SURF for i in range(16)) >= 10]
        check(ink > 15 and bar == [7, 8] and all(f.at(mx + i, my + j) == SURF for i in range(16) for j in (0, 1, 2, 13, 14, 15)),
              f'music\'s card: the 16-pixel volume icon as it is ({ink} pixels of it), the 32-pixel minus as its 16-pixel version, each centred where the scaled icon is')
    f = need('apps-left-short')
    if f:
        check(title(f, 'Music'), 'open apps, a short swipe from the left edge (96 pixels): back where it came from, the app (Music)')
    fm = f
    f = need('apps-left-pill')
    if f and fm:
        g = c565(0x4ade80)
        check(title(f, 'Open apps') and all(f.at(x, y) == blend(g, fm.at(x, y), 200) for x in (168, 170, 173) for y in (215, 240, 265)) and f.at(180, 240) == fm.at(180, 240),
              'open apps, the finger 176 pixels in from the left edge: the pill (x 166..175) is green over the cards (lifting goes home)')
    f = need('apps-left-far')
    if f:
        check(title(f, 'Home') and dots(f, 1), 'open apps, a far swipe from the left edge (160 pixels or more): the home screen with all the apps (David, 2026-12-11), not the app it came from')
    f = need('music-playing')
    c = ctl('music-1')
    if f:
        check(text_at(f, 100, 50, 'A long tone', TXT, 2) and text_at(f, 100, 82, 'Playing', DIM), 'music: tapped "A long tone": its name large, "Playing"')
        t = read_cells(f, 100, 100, 12, SURF)
        check(re.fullmatch(r'0:0[1-3] / 0:08', t) is not None, f'music: the time "{t}" (of 0:08)')
        check(sum(f.at(x, 140) == PRI for x in range(24, 296)) > 10, 'music: the progress bar has moved')
        check(sum(f.at(20 + i, 326 + j) == PRI for i in range(16) for j in range(16)) > 8 and text_at(f, 44, 328, 'A long tone', PRI), 'music: the file playing marked in the list')
    check(c.get('state') == 'playing' and c.get('title') == 'A long tone' and c.get('rate') == '22050', f'music: /dev/audioctl: playing "A long tone" at 22050 Hz ({c.get("state")}, {c.get("title")}, {c.get("rate")})')
    f = need('music-home')
    c = ctl('music-2')
    if f:
        check(title(f, 'Home') and sum(f.at(x, y) == PRI for x in range(200, 280) for y in range(2, 18)) > 8, 'music: home, the music icon lit in the bar')
    check(c.get('state') == 'playing' and c.get('title') == 'A long tone', 'music: at home the sound goes on (state playing)')
    f = need('music-notification')
    if f:
        check(title(f, 'Notifications') and f.at(14, 36) == c565(0x24243a) and text_at(f, 62, 44, 'A long tone', TXT) and text_at(f, 62, 62, 'Now playing', DIM),
              'music: notifications: the now-playing card on top ("A long tone", "Now playing")')
        check(text_at(f, 62, 106, 'Now playing: A long tone', TXT), 'music: the notification "Now playing: A long tone" below it')
    f = need('music-paused')
    c = ctl('music-3')
    if f:
        check(text_at(f, 62, 62, 'Paused', DIM) and sum(f.at(x, y) == DIM for x in range(200, 280) for y in range(2, 18)) > 8, 'music: its pause button: "Paused", the bar\'s music icon dimmed')
    check(c.get('state') == 'paused', f'music: /dev/audioctl state paused ({c.get("state")})')
    c = ctl('music-4')
    check(c.get('vol') == '50', f'music: volume down: vol 60 -> {c.get("vol")}')
    f = need('music-next')
    c = ctl('music-5')
    if f:
        check(text_at(f, 100, 50, 'Ab tone', TXT, 2) and text_at(f, 100, 82, 'Playing', DIM), 'music: next: "Ab tone" playing')
    check(c.get('title') == 'Ab tone' and c.get('state') == 'playing' and c.get('rate') == '16000', f'music: /dev/audioctl: Ab tone playing at 16000 Hz ({c.get("title")}, {c.get("state")}, {c.get("rate")})')
    c = ctl('music-6')
    check(c.get('title') in ('high-96k', 'low-8bit', 'sine-marker') and int(c.get('underruns', '0').split()[0]) == 1, f'music: played on to the next files by itself ({c.get("title")}, {c.get("state")}), no underrun added')
    c = ctl('music-7')
    check(c.get('state') in ('idle', 'off') and c.get('buffer', '').split()[2] == '0', f'music: closed: the sound stopped, nothing queued ({c.get("state")}, {c.get("buffer")})')
    f = need('music-notes')
    if f:
        notes = [read_cells(f, 62, 44 + i * 62, 40, SURF) for i in range(6)]
        check('Music: cannot play bad-24bit' in notes, f'music: notifications: the refused file was skipped ({notes})')

    # the Audiobooks app (lib/flick/books.ad)
    OK = c565(0x4ade80)

    def mmss(sv):
        m = re.fullmatch(r'-?(\d+):(\d\d)', sv or '')
        return int(m.group(1)) * 60 + int(m.group(2)) if m else None

    def ptime(f):
        # the chapter's time under the bar, as seconds
        return mmss(read_cells(f, 24, 230, 6, BG))

    def resume(tag):
        # the "b ..." lines of the newer resume file printed after tag
        i = txt.find('\n' + tag + '\n')
        best = (-1, {})
        for blk in re.finditer(r'seq (\d+)\n((?:.*\n){1,20}?)sum \d+', txt[i:i + 1500] if i >= 0 else ''):
            if int(blk.group(1)) > best[0]:
                best = (int(blk.group(1)), {l.split(' ', 5)[5]: tuple(int(v) for v in l.split(' ')[1:5]) for l in blk.group(2).splitlines() if l.startswith('b ')})
        return best
    f = need('books')
    if f:
        check(title(f, 'Audiobooks'), 'books: tap on the Audiobooks tile: its name in the bar')
        check(f.at(40, 50) == TEAL and text_at(f, 96, 46, 'Audiobooks', TXT, 2) and text_at(f, 96, 76, '2 books', DIM), 'books: the teal tile, "Audiobooks", "2 books"')
        check(text_at(f, 24, 128, 'One File', TXT) and text_at(f, 24, 186, 'Short Stories', TXT), 'books: the library: "One File" (a file, no ".mp3") and "Short Stories" (a folder), in order')
        check(text_at(f, 24, 148, 'Not started', DIM) and text_at(f, 24, 206, 'Not started', DIM), 'books: both "Not started"')
    f = need('books-player')
    if f:
        check(text_at(f, 58, 32, 'Short Stories', TXT) and text_at(f, 58, 50, 'Chapter 1 of 3', DIM), 'books: the book open: "Short Stories", "Chapter 1 of 3"')
        check(text_at(f, textc_x(0, 320, '1 Opening'), 190, '1 Opening', TXT) and read_cells(f, 24, 230, 4, BG) == '0:00', 'books: chapter "1 Opening" at 0:00')
        check(f.at(160, 288) == PRI and f.at(20, 288) == SURF, 'books: the round play button, the chapter buttons')
    c = ctl('books-1')
    check(c.get('state') == 'playing' and c.get('title') == '1 Opening' and c.get('rate') == '8000', f'books: play: /dev/audioctl playing "1 Opening" at 8000 Hz ({c.get("state")}, {c.get("title")}, {c.get("rate")})')
    f = need('books-playing')
    if f:
        check(text_at(f, 58, 50, 'Chapter 1 of 3  Playing', DIM), 'books: "Playing"')
        t = ptime(f)
        check(t is not None and 0 <= t <= 4, f'books: the time shown, near the start ({t} s)')
    c = ctl('books-2')
    check(c.get('state') == 'playing' and c.get('title') == '1 Opening', f'books: +30 s: still chapter 1 ({c.get("title")})')
    f = need('books-skip')
    t_skip = None
    if f:
        t_skip = ptime(f)
        check(text_at(f, 58, 50, 'Chapter 2 of 3  Playing', DIM) and t_skip is not None and 18 <= t_skip <= 30, f'books: +30 s again: across into chapter 2, at {t_skip} s')
    c = ctl('books-3')
    check(c.get('title') == '2 Middle' and c.get('state') == 'playing', f'books: /dev/audioctl: "2 Middle" ({c.get("title")})')
    seq, pl = resume('books-3')
    check('Short Stories' in pl and pl['Short Stories'][0] == 1 and 15000 <= pl['Short Stories'][1] <= 30000 and pl['Short Stories'][2] == 3,
          f'books: the place on the card (resume file {seq}): chapter index 1, {pl.get("Short Stories")}')
    f = need('books-back10')
    if f and t_skip is not None:
        t = ptime(f)
        check(t is not None and t_skip - 11 <= t <= t_skip - 7, f'books: -10 s: {t_skip} -> {t} s')
    f = need('books-chapters')
    if f:
        check(text_at(f, 58, 34, 'Chapters', TXT, 2), 'books: the chapter list')
        rows = [read_cells(f, 24, 92 + r * 40, 30, SURF if r == 1 else BG) for r in range(3)]
        check(rows[0].startswith('1  1 Opening') and rows[1].startswith('2  2 Middle') and rows[2].startswith('3  10 End'),
              f'books: chapters in natural order (1, 2, 10), the one playing marked ({rows})')
        check(text_at(f, 24, 132, '2  2 Middle', PRI), 'books: the chapter playing in blue')
    c = ctl('books-4')
    check(c.get('title') == '10 End' and c.get('state') == 'playing', f'books: a chapter tapped in the list plays ({c.get("title")}, {c.get("state")})')
    vol4 = c.get('vol')
    f = need('books-sleep')
    if f:
        st = ''
        for x in range(146, 164):
            v = read_cells(f, x, 352, 5, SURF)
            if re.fullmatch(r'\d+:\d\d', v) and text_at(f, x, 352, v, OK):
                st = v
                break
        check(st != '', 'books: the sleep timer counting down, in green ("%s")' % st)
    c = ctl('books-5')
    check(c.get('state') == 'paused' and c.get('vol') == vol4, f'books: the sleep timer ran out: paused, the volume back to {vol4} after the fade ({c.get("state")}, vol {c.get("vol")})')
    f = need('books-notes')
    if f:
        notes = [read_cells(f, 62, 44 + i * 62, 40, SURF) for i in range(7)] + [read_cells(f, 62, 106 + i * 62, 40, SURF) for i in range(6)]
        check('Audiobooks: sleep timer, paused' in notes, f'books: a notification says so ({notes[:4]})')
    c = ctl('books-6')
    check(c.get('title') in ('A long tone', 'Ab tone', 'adpcm', 'high-96k', 'low-8bit', 'sine-marker', 'Tone mp3') and c.get('state') == 'playing', f'books: Music started while the book played: Music has the sound ({c.get("title")}, {c.get("state")})')
    f = need('books-yielded')
    if f:
        check(text_at(f, 58, 50, 'Chapter 3 of 3', DIM) and not text_at(f, 58, 50, 'Chapter 3 of 3  Playing', DIM), 'books: the book was paused by Music (not "Playing")')
    c = ctl('books-7')
    check(c.get('title') == '10 End' and c.get('state') == 'playing', f'books: play again: the book has the sound back ({c.get("title")}, {c.get("state")})')
    f = need('books-notification')
    if f:
        check(f.at(36, 59) != c565(0x24243a) and text_at(f, 62, 44, 'Short Stories', TXT) and text_at(f, 62, 62, '10 End', DIM),
              'books: the now-playing card is the book\'s: "Short Stories", "10 End"')
        check(f.at(235, 59) == PRI and f.at(197, 59) == SURF and f.at(273, 59) == SURF, 'books: its -30 s, play/pause and +30 s buttons')
    c = ctl('books-8')
    check(c.get('state') == 'paused', f'books: paused from the card ({c.get("state")})')
    seq8, pl8 = resume('books-8')
    saved = pl8.get('Short Stories')
    check(saved is not None and saved[0] == 2, f'books: the place written at the pause: {saved} (resume file {seq8})')
    f = need('books-relaunch')
    if f:
        sub = read_cells(f, 24, 206, 40, SURF)
        check(sub.startswith('Chapter 3 of 3 at 0:'), f'books: flick started again: the library shows the place ("{sub}")')
    f = need('books-resume')
    if f and saved:
        t = ptime(f)
        check(text_at(f, 58, 50, 'Chapter 3 of 3', DIM) and t is not None and abs(t - saved[1] // 1000) <= 1, f'books: opened at its place: chapter 3 at {t} s (saved {saved[1]} ms)')
    c = ctl('books-9')
    check(c.get('title') == '10 End' and c.get('state') == 'playing', f'books: play goes on from there ({c.get("title")}, {c.get("state")})')
    f = need('books-resume-playing')
    if f and saved:
        t = ptime(f)
        check(t is not None and saved[1] // 1000 + 1 <= t <= saved[1] // 1000 + 4, f'books: playing on from the place: {t} s')
    c = ctl('books-10')
    check(c.get('state') in ('idle', 'off'), f'books: closed: the sound stopped ({c.get("state")})')
    sl0 = txt.splitlines()

    def after0(marker, pat, n=12):
        for i, l in enumerate(sl0):
            if l.strip() == marker:
                for m in sl0[i + 1:i + n]:
                    if re.search(pat, m):
                        return m
                return None
        return None
    check(after0('bk-dark-1', r'screen off') is not None and after0('bk-dark-1', r'^title 1 Opening$') is not None, 'books: the screen off, chapter 1 playing')
    check(after0('bk-dark-2', r'screen off') is not None and after0('bk-dark-2', r'^title 2 Middle$') is not None and after0('bk-dark-2', r'^state playing$') is not None,
          'books: with the screen still off, chapter 1 ended and chapter 2 started by itself')

    # the counters at each `pix NAME`
    px = {}
    name = None
    for line in open(shell, errors='replace'):
        m = re.match(r'measure (\S+)', line)
        if m:
            name = m.group(1)
            continue
        m = re.match(r'size 320 480 depth 16 gen (\d+) .* pixels (\d+) .* last (\d+) rects (\d+)', line)
        if m and name:
            px[name] = (int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(1)))
            name = None
    order = ['home', 'idle-1s', 'notifications', 'f1-home', 'terminal', 'terminal-echo', 'before-switcher', 'switcher', 'scroll-snap', 'closed']
    have = [n for n in order if n in px]
    check(len(have) == len(order), f'counters recorded at {len(have)} of {len(order)} steps')
    # the screen's power: flick -d 2 -o 6 (the end of kitsys_session.sh)
    sl = open(shell, errors='replace').read().splitlines()
    def after(marker, pat):
        # the first line matching pat after the line that is exactly marker
        for i, l in enumerate(sl):
            if l.strip() == marker:
                for m in sl[i + 1:i + 8]:
                    if re.search(pat, m):
                        return m
                return None
        return None
    check(after('pw-on', r'screen on backlight 100$') is not None, 'screen power: flick started: screen on, backlight 100')
    check(after('pw-dim', r'screen dim backlight 15$') is not None, 'screen power: 2 s without input: dimmed to 15 %')
    check(after('pw-dim', r'asleep 0 shown 1 backlight 150 keyboard_idle 0$') is not None, 'screen power: dimmed: the panel awake and showing, the backlight PWM at 150 per mille')
    check(after('pw-off', r'screen off backlight 0$') is not None, 'screen power: 6 s without input: off')
    check(after('pw-off', r'asleep 1 shown 0 backlight 0 keyboard_idle 1$') is not None, 'screen power: off: the controller asleep (SLPIN), display off, backlight 0, the keyboard polled slower')
    check(after('pw-off', r'pmode 1$') is not None, 'screen power: off: the touch panel in monitor mode (ID_G_PMODE 1)')
    check(after('pw-woken', r'screen on backlight 100$') is not None, 'screen power: a tap while off turns the screen on')
    check(after('pw-woken', r'asleep 0 shown 1 backlight 1000 keyboard_idle 0$') is not None, 'screen power: woken: the controller awake and showing, full backlight, the keyboard fast again')
    check(after('pw-woken', r'pmode 0$') is not None, 'screen power: woken: the touch panel active again (ID_G_PMODE 0)')
    f = need('wake-home')
    if f:
        check(title(f, 'Home'), 'screen power: the waking tap (on the Terminal tile) did nothing else: still home')
    f = need('wake-terminal')
    if f:
        check(title(f, 'Terminal'), 'screen power: the next tap opens the terminal')
    check(after('pw-end', r'console 1 .*screen on backlight 100$') is not None, 'screen power: flick ended, the console back, the screen on')
    # runlevels: flick as the service of level 5
    check(after('rl5-start', r'^runlevel 3$') is not None and after('rl5-start', r'^flick  state=stopped .* exec=/bin/flick') is not None,
          'runlevels: the boot shell is in level 3 (no /etc/runlevel); flick is a service it knows (built in), stopped')
    check(after('rl5-on', r'^runlevel 5$') is not None and after('rl5-on', r'^flick  state=running .* restart=on-failure  restarts=0 ') is not None
          and after('rl5-on', r'^size 320 480 .* console 0 ') is not None, 'runlevels: init 5: flick runs as a service and has the panel (portrait, console 0)')
    f = need('rl5-home')
    if f:
        check(title(f, 'Home'), 'runlevels: init 5: flick\'s home screen on the panel model')
    check(after('rl5-off', r'^flick  state=stopped ') is not None and after('rl5-off', r'^size 480 320 .* console 1 .*screen on') is not None
          and after('rl5-off', r'^[1-9][0-9]*$') is not None, 'runlevels: init 3: flick stopped, the panel the console\'s again (landscape, console 1, the screen on), its text there')
    f = F('rl5-console')
    rows = []
    if f is not None and (f.w, f.h) == (480, 320):
        rows = [read_cells(f, 0, r * 13, 6, 0x0000) for r in range(24)]
    check(any(r == 'hamsh$' for r in rows), f'runlevels: init 3: the frame is the console, 480 x 320, a prompt read from its pixels ({[r for r in rows if r.strip()][:3]})')
    check(after('rl5-killed', r'^flick  state=restarting .* restarts=1 ') is not None and after('rl5-killed', r' console 1 ') is not None,
          'runlevels: flick killed: the supervisor sees it (restarting, 1), the console has the panel meanwhile')
    check(after('rl5-back', r'^flick  state=running .* restarts=1 ') is not None and after('rl5-back', r'^size 320 480 .* console 0 ') is not None,
          'runlevels: ... and it is started again after the pause (on-failure)')
    f = need('rl5-again')
    if f:
        check(title(f, 'Home'), 'runlevels: the restarted flick shows home')
    check(after('rl5-boot', r'^runlevel 5$') is not None and after('rl5-boot', r'^flick  state=running ') is not None,
          'runlevels: echo 5 > /etc/runlevel: the next boot shell enters level 5 and starts flick by itself')
    f = need('rl5-boot')
    if f:
        check(title(f, 'Home'), 'runlevels: boot at level 5: flick\'s home screen on the panel model')
    check(after('rl5-end', r'^runlevel 3$') is not None and after('rl5-end', r'^flick  state=stopped ') is not None and after('rl5-end', r' console 1 ') is not None,
          'runlevels: init 3 again: the console')
    # the default runlevel kept on the card
    check(after('rld-set', r'^default runlevel 3 \(built in: no /etc/runlevel, no /sd/etc/runlevel\)$') is not None
          and after('rld-set', r'^init: default runlevel 5 written to /sd/etc/runlevel on the card; it takes effect at the next boot$') is not None
          and after('rld-set', r'^default runlevel 5 \(/sd/etc/runlevel, on the card\)$') is not None
          and after('rld-set', r'^runlevel 3$') is not None and after('rld-set', r'^5$') is not None,
          'init default 5: written to /sd/etc/runlevel (the card; /sd/etc made), init default names it, the level now is still 3')
    check(after('rld-boot', r'^runlevel 5$') is not None and after('rld-boot', r'^flick  state=running ') is not None,
          'init default 5: the next boot shell (no /etc/runlevel) takes level 5 from the card and starts flick by itself')
    f = need('rld-boot')
    if f:
        check(title(f, 'Home'), 'init default 5: boot at level 5 from the card: flick\'s home screen on the panel model')
    check(after('rld-end', r'^default runlevel 3 \(/sd/etc/runlevel, on the card\)$') is not None and after('rld-end', r'^runlevel 3$') is not None
          and after('rld-end', r'^flick  state=stopped ') is not None, 'init default 3 and init 3: the card says 3, the console')

    print('pixels sent between steps (and the SPI time at 15 MHz, 16 bits a pixel):')
    for a, b in zip(have, have[1:]):
        d = px[b][0] - px[a][0]
        print(f'    {a:>14} -> {b:<14} {d:>7} px  {d * 16 / 15000:6.1f} ms')
    if 'home' in px and 'idle-1s' in px:
        d = px['idle-1s'][0] - px['home'][0]
        check(0 < d <= 2 * 1200, f'a second on home sends only the clock and memory text of the bar: {d} pixels')
    def step(a, b, what, limit):
        if a not in px or b not in px:
            check(False, f'{what}: not measured')
            return
        d, g = px[b][0] - px[a][0], px[b][3] - px[a][3]
        print(f'    {what}: {d} px in {g} commits, {d * 16 / 15000:.1f} ms at 15 MHz')
        check(g >= 1 and 0 < d <= limit * g, f'{what}: {d} pixels in {g} commit(s), at most {limit} each')
    step('pill-a', 'pill-b', 'one step of the edge-swipe pill', 6000)
    if 'pill-b' in px and 'notifications' in px:
        d = px['notifications'][0] - px['pill-b'][0]
        check(d < 320 * 480, f'home -> notifications redraws less than the whole screen: {d} pixels')
    step('osk-0', 'osk-down', 'a key of the on-screen keyboard pressed (the key and its balloon)', 6000)
    step('osk-down', 'osk-up', 'the key lifted (the key, the balloon gone) and its character echoed', 8000)
    step('osk-preshift', 'osk-shift', 'shift tapped (the letter labels change, the keys do not)', 24000)
    step('step-a', 'step-b', 'one scroll step of the switcher (the card band, 320 x 389)', 320 * 400)
    print(f'{checks - fails} of {checks} checks passed')
    return fails


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
