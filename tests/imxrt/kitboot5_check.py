#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitboot5_check.py FRAMES_DIR FONT_H SHELL_TXT LOGO_H

The checks of tests/imxrt/kitboot5.sh: the kit booted into runlevel 5 from
the card, flick started while the panel was still being set up; the boot
splash (the picture made from LOGO_H, scripts/logo2c.py's tables, and the
font) until flick's first frame."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitsys_check as K  # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(('ok: ' if cond else 'FAIL: ') + msg)
    if not cond:
        fails += 1


def splash(logo, w=480, h=320):
    """The boot splash as drivers/display/ccon.ad draws it (_splash_draw): a
    list of w x h RGB565 words."""
    t = open(logo).read()
    lw, lh = (int(re.search(f'#define HMICRO_SPLASH_{k} (\\d+)', t).group(1)) for k in 'WH')
    runs = [int(v, 16) for v in re.findall(r'0x([0-9a-f]{2})', t.split('hmicro_logo_bits')[0])]
    bits, lit = [], 0
    for n in runs:
        bits += [lit] * n
        lit ^= 1
    bits += [0] * (lw * lh - len(bits))
    name = 'Hamnix Micro'
    tw, th = len(name) * 12, 26
    ly = (h - lh - 12 - th) // 2
    lx, ty, tx = (w - lw) // 2, ly + lh + 12, (w - tw) // 2
    px = [0] * (w * h)
    for y in range(lh):
        for x in range(lw):
            if bits[y * lw + x]:
                px[(ly + y) * w + lx + x] = 0xFFFF
    for i, c in enumerate(name):
        g = K.FONT[c]
        for r in range(th):
            for b in range(12):
                if g[r // 2] & (0x80 >> (b // 2)):
                    px[(ty + r) * w + tx + i * 12 + b] = 0xFFFF
    return px, sum(bits)


def main(fdir, font, shell, logo):
    K.FONT = K.load_font(font)
    want, lit = splash(logo)
    white = [i for i, v in enumerate(want) if v]
    txt = open(shell, errors='replace').read()
    lines = txt.split('\n')

    def part(a, b=None):
        """The lines after the line `a` (up to the line `b`)."""
        if a not in lines:
            return []
        i = lines.index(a) + 1
        j = lines.index(b, i) if b and b in lines[i:] else min(len(lines), i + 80)
        return lines[i:j]

    def frame(name):
        try:
            f = K.Frame(f'{fdir}/{name}.rgb565')
        except OSError:
            f = None
        check(f is not None and (f.w, f.h) == (320, 480) if name != 'b5-console' else f is not None, f'frame {name}: taken')
        return f

    boot = txt[:txt.find('ed-readline-first')]
    check('home: /home is /sd/home, on the card' in boot and 'entering runlevel' not in boot,
          'boot: a card with etc/runlevel = 5; the boot shell says nothing about the level')
    st = part('b5-state', 'b5-ps')
    marks = {m.group(2): int(m.group(1)) for m in (re.match(r'boot: (\d+) us (.*)$', l) for l in st) if m}
    up = marks.get('panel: set up')
    check('runlevel 5' in st and any(re.match(r'flick  state=running .* restarts=0 ', l) for l in st),
          'the boot shell entered level 5 by itself; flick runs and was never restarted (it died on the board, 2026-12-11)')
    check('panel: set up while flick was already running' in marks and up is not None and up >= 380000,
          f'the race was there: flick was started before the panel was set up (the panel: {up} us after the boot, its waits slept in the display thread)')
    check(any(re.search(r'console 0 .*screen on', l) for l in st) and '1' in st,
          'flick has the screen (/dev/draw/ctl: console 0, screen on); the panel\'s read-back line is in the kernel log: its set-up ran to the end')
    check('panel: the boot splash drawn' in marks and 'draw: the first frame drawn' in marks
          and up is not None and up <= marks['panel: the boot splash drawn'] <= marks['draw: the first frame drawn'],
          f'boot: the panel set up, the boot splash drawn, then flick\'s first frame ({marks})')
    check(any(re.match(r'size \d+ \d+ depth 16 text 80 24 splash 0 ', l) for l in st), '/dev/screen/ctl: splash 0 once flick has the screen')
    try:
        bs = K.Frame(f'{fdir}/boot-splash.rgb565')
    except OSError:
        bs = None
    check(bs is not None and (bs.w, bs.h) == (480, 320) and list(bs.px) == want,
          f'the boot splash: what the panel showed when flick turned it to portrait is the Hamnix logo ({lit} lit pixels) '
          'and "Hamnix Micro" under it, pixel for pixel')
    f = frame('b5-flick')
    if f:
        check(K.title(f, 'Home') and K.dots(f, 1), 'the panel shows flick\'s home screen, in portrait')
    ps = part('b5-ps', 'b5-model')
    check(any(re.search(r' proc .* flick$', l) or l.rstrip().endswith(' flick') for l in ps) and any(l.rstrip().endswith(' display') for l in ps),
          'ps: flick and the display thread are there')
    md = [l for l in part('b5-model') if l.startswith('pixels ')]
    check(bool(md) and re.search(r' errors 0 overrun 0 orphans 0 unselected 0 madctl 72 asleep 0 shown 1 ', md[0]) is not None,
          f'the panel model: no stray byte, MADCTL 0x48 (portrait), awake and showing ({md[0][:90] if md else None})')
    co = part('b5-console')
    seen = co[co.index('b5-on-the-panel') + 1] if 'b5-on-the-panel' in co[:-1] else ''
    check(any(re.match(r'flick  state=stopped ', l) for l in co) and any(re.search(r'console 1 ', l) for l in co) and seen.isdigit() and int(seen) >= 1,
          'the console lives: init 3 stops flick, the console has the panel again and the shell\'s line is in the panel\'s text cells')
    frame('b5-console')
    cmd = "hamsh$ echo b5-console; svc status flick; cat /dev/draw/ctl; echo b5-on-the-panel; grep -c 'b5-on-the-panel' /dev/screen/text"
    rows = [cmd[i:i + 79] for i in range(0, len(cmd), 79)]
    tx = [l.rstrip() for l in part('b5-text', 'b5-text-end')]
    at = [i for i, l in enumerate(tx) if l == rows[0]]
    check(len(at) == 1 and tx[at[0]:at[0] + len(rows)] == rows and tx[at[0] + len(rows)] == 'b5-console',
          f'the panel\'s console: the command of {len(cmd)} characters typed at the console is on the panel once, in {len(rows)} rows of 79 '
          f'(the shell took the panel\'s width), its output below ({len(at)} row(s) begin as the command does)')
    sp = part('b5-splash', 'b5-key')
    check(any(re.search(r' splash 1 ', l) for l in sp), f'/dev/screen/ctl `splash`: splash 1 ({sp[:1]})')
    f = K.Frame(f'{fdir}/b5-splash.rgb565') if os.path.exists(f'{fdir}/b5-splash.rgb565') else None
    check(f is not None and list(f.px) == want, 'the splash shown again is the boot\'s, pixel for pixel (the console\'s lines meanwhile not drawn)')
    ky = part('b5-key', 'b5-level')
    f = K.Frame(f'{fdir}/b5-key.rgb565') if os.path.exists(f'{fdir}/b5-key.rgb565') else None
    def gone(f):
        # the console drawn over it: of the splash's white pixels at most a tenth still white
        return f is not None and sum(1 for i in white if f.px[i] == 0xFFFF) * 10 <= len(white) and any(f.px)
    check(any(re.search(r' splash 0 ', l) for l in ky) and gone(f),
          'a key on the panel\'s keyboard ended it: splash 0, the console drawn over it')
    lv = part('b5-level')
    f = K.Frame(f'{fdir}/b5-level.rgb565') if os.path.exists(f'{fdir}/b5-level.rgb565') else None
    check(any(re.search(r' splash 0 ', l) for l in lv) and gone(f),
          'shown again, `init 3` (the boot shell entering a level other than 5) ended it: splash 0, the console drawn')
    # (the second shell is killed at its prompt: init's line can follow the prompt on its row)
    ended = re.findall(r'init: the shell \(process \d+\) ended with status \d+(?: after \d+ ms)?; starting another(?: in 1 s)?$', txt, re.M)
    quick = [l for l in ended if re.search(r'ended with status \d+ after \d+ ms; starting another in 1 s$', l)]
    slow = [l for l in ended if re.search(r'ended with status \d+; starting another$', l)]
    check(len(ended) == 2 and len(slow) == 1 and len(quick) == 1,
          f'init: the boot shell ended twice, each time another was started: the first after seconds, the second at once ({ended})')
    ms = int(re.search(r'after (\d+) ms', quick[0]).group(1)) if quick else None
    check(ms is not None and ms < 3000, f'init: the second shell ended {ms} ms after its start: at once, so init waited a second before the third (a crash loop leaves the lower threads the processor)')
    def flicks(ls):
        return [l.split() for l in ls if len(l.split()) == 10 and l.split()[9] == 'flick']

    def svcpid(ls):
        m = [re.match(r'flick  state=running  ns=init  pid=(\d+) .* restarts=(\d+) ', l) for l in ls]
        m = [x for x in m if x]
        return (int(m[0].group(1)), int(m[0].group(2))) if m else (None, None)
    fp, _ = svcpid(part('b5-first', 'b5-exit'))
    f = frame('b5-system')
    if f:
        check(K.title(f, 'System') and fp is not None, f'level 5 again, System opened in flick (process {fp}), before the boot shell ends')
    th = part('b5-third', 'b5-third-end')
    tp, tr = svcpid(th)
    fl = flicks(th)
    hs = {w[0]: w for w in (l.split() for l in th) if len(w) == 10 and w[9] == 'hamsh'}
    check('runlevel 5' in th and tp is not None and tp == fp and tr == 0 and len(fl) == 1 and fl[0][0] == str(fp),
          f'the third boot shell entered level 5 and took flick over: one flick, the same process ({fp} -> {tp}, restarts {tr}; ps: {[w[0] + " " + w[1] for w in fl]})')
    check(len(fl) == 1 and fl[0][1] in hs and hs[fl[0][1]][1] != '0',
          f'... and it is the new boot shell\'s child (parent {fl[0][1] if fl else None}, a hamsh started by init)')
    f = frame('b5-again')
    if f:
        check(K.title(f, 'System'), 'flick as it was: System still open (the app\'s state survived the shells\' ends)')
    f = frame('b5-touch')
    if f:
        check(K.title(f, 'Home'), 'flick still takes touch: a swipe down from the top closed System, home')
    kl = part('b5-killed', 'b5-killed-end')
    kp, kr = svcpid(kl)
    fl = flicks(kl)
    check(kp is not None and kp != fp and kr == 1 and len(fl) == 1 and fl[0][0] == str(kp),
          f'flick killed: the boot shell started it again, one flick ({fp} -> {kp}, restarts {kr})')
    f = frame('b5-restarted')
    if f:
        check(K.title(f, 'Home'), 'flick\'s home screen again')
    print(f'{checks - fails} of {checks} checks passed')
    return fails


if __name__ == '__main__':
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
