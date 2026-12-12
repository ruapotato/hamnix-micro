#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitboot5_check.py FRAMES_DIR FONT_H SHELL_TXT

The checks of tests/imxrt/kitboot5.sh: the kit booted into runlevel 5 from
the card, flick started while the panel was still being set up."""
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


def main(fdir, font, shell):
    K.FONT = K.load_font(font)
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
    ended = [l for l in lines if l.startswith('init: the shell (process ')]
    quick = [l for l in ended if re.search(r'ended with status \d+ after \d+ ms; starting another in 1 s$', l)]
    slow = [l for l in ended if re.search(r'ended with status \d+; starting another$', l)]
    check(len(ended) == 2 and len(quick) + len(slow) == 2 and len(slow) >= 1,
          f'init: the boot shell ended twice, each time another was started ({ended})')
    if quick:
        ms = int(re.search(r'after (\d+) ms', quick[0]).group(1))
        check(ms < 3000, f'init: the second shell ended {ms} ms after its start: at once, so init waited a second before the third (a crash loop leaves the lower threads the processor)')
    else:
        print('    info: the second exit was typed more than 3 s after the shell\'s start (a slow host): the pause was not seen')
    th = part('b5-third')
    check('runlevel 5' in th and any(re.match(r'flick  state=running ', l) for l in th), 'the third boot shell entered level 5 and started flick again')
    f = frame('b5-again')
    if f:
        check(K.title(f, 'Home'), 'flick\'s home screen again')
    print(f'{checks - fails} of {checks} checks passed')
    return fails


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
