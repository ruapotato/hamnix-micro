#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitphone2_check.py FRAMES_DIR FONT_H SHELL_TXT MODEM_LOG AUDIO_BIN

The checks of tests/imxrt/kitphone2.sh: flick as a phone, driven as an
impatient user drives it (docs/flick-micro.md 6e and 9).  Positions are
the apps' layouts (lib/flick/phone.ad, lib/flick/msgs.ad)."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitsys_check as K  # noqa: E402

OK = K.c565(0x22c55e)
TXT, DIM, PRI, ACC, SURF, BG = K.TXT, K.DIM, K.PRI, K.ACC, K.SURF, K.BG
fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(('ok: ' if cond else 'FAIL: ') + msg)
    if not cond:
        fails += 1


def main(fdir, font, shell, mlog, audio):
    K.FONT = K.load_font(font)
    txt = open(shell, errors='replace').read()
    lines = txt.split('\n')

    def part(a):
        """The lines between the line `a` and the line `a`-end."""
        if a not in lines or a + '-end' not in lines:
            return []
        return lines[lines.index(a) + 1:lines.index(a + '-end')]

    def frame(name, size=(320, 480)):
        try:
            f = K.Frame(f'{fdir}/{name}.rgb565')
        except OSError:
            f = None
        check(f is not None and (f.w, f.h) == size, f'frame {name}: taken')
        return f if f is not None and (f.w, f.h) == size else None

    def cen(f, x, w, y, s, fg):
        return K.text_at(f, K.textc_x(x, w, s), y, s, fg)

    def procs(p, name):
        return [ln for ln in p if ln.split()[-1:] == [name] and ' proc ' in ln]

    # ---- the terminal: Ctrl-C, and a terminal closed over a program
    p = part('p2-intr')
    check(p[:1] == ['t-130'], f'terminal: Ctrl-C (Fn+C) interrupts `sleep 300`, the program the terminal\'s shell runs: the shell goes on with status 130 ({p[:1]}; until 2026-12-24 the sleep ran on and the next line was not run)')
    p = part('p2-running')
    q = part('p2-closed')
    check(len(procs(p, 'sleep')) == 1 and len(procs(q, 'sleep')) == 0 and len(procs(q, 'hamsh')) == 1,
          f'terminal: closed (a swipe down) while its shell ran `sleep 301`: the program ends with the shell ({len(procs(p, "sleep"))} sleep before, {len(procs(q, "sleep"))} after; it ran on without a parent until 2026-12-24)')

    # ---- a call under a finger
    p = part('p2-held')
    f = frame('p2-held')
    check('state ringing' in p and f is not None and cen(f, 0, 320, 160, 'Incoming call', DIM),
          f'a call comes in while a finger is down where Answer appears: the lift does not answer it ({[x for x in p if x.startswith("state")]}; it did until 2026-12-24)')
    f = frame('p2-gone')
    if f:
        check(K.title(f, 'Home'), 'the caller gives up while a finger is down on the call\'s screen; the finger moves and lifts: nothing under that screen is pressed (the home screen stays; the Calculator opened until 2026-12-24)')
    f = frame('p2-next')
    if f:
        check(K.title(f, 'System'), 'the next touch counts: System opens')

    # ---- a message in the conversation that is shown
    p = part('p2-shown')
    f = frame('p2-shown')
    log = [x for x in p if re.match(r'^\d{6} ', x)]
    check('unread 0' in p and len(log) == 2 and all(x[7] == 'r' for x in log),
          f'a message arrives while its conversation is on the screen: it is read (unread 0, both flagged r: {[x[:8] for x in log]}, {[x for x in p if x.startswith("unread")]}; it stayed unread until 2026-12-24)')
    if f:
        check(K.text_at(f, 16, 209 + 0, 'Hello two', TXT) or any(K.text_at(f, 16, y, 'Hello two', TXT) for y in range(60, 300)), 'the conversation shows the new message')
    f = frame('p2-shown-list')
    if f:
        check(not any(f.at(x, 84) == ACC for x in range(270, 296)), 'back in the conversations: no unread count on its row')

    # ---- the recent calls follow the finger
    def big(f, y, t, fg, sc=2):
        return K.text_at(f, K.textc_x(0, 320, t, sc), y, t, fg, sc)

    f = frame('p2-recent')
    if f:
        check(K.text_at(f, 52, 100, '+15550000209', TXT) and K.text_at(f, 52, 100 + 6 * 52, '+15550000203', TXT) and f.at(315, 100) != BG,
              'Recent: ten calls, the newest seven on the screen, the mark at the right edge at the top')
    f = frame('p2-recent-press')
    if f:
        check(f.at(20, 310) == K.c565(0x47474f) and f.at(20, 258) == SURF, 'Recent: the row under the finger is lit while it is pressed (the pressed look, as in Music\'s list)')
    f = frame('p2-recent-drag')
    if f:
        check(K.text_at(f, 52, 122, '+15550000208', TXT) and not K.text_at(f, 52, 100, '+15550000209', TXT) and f.at(20, 280) == SURF,
              'Recent: the list follows the finger: 30 pixels up with the finger still on it, the rows 30 pixels higher, the first cut at the box\'s edge, the pressed look gone')
    f = frame('p2-recent-moved')
    if f:
        check(K.text_at(f, 52, 100, '+15550000208', TXT), 'Recent: let go at rest a row (52 pixels) up: it stays there')
    f = frame('p2-recent-end')
    if f:
        check(K.text_at(f, 52, 412, '+15557654321', TXT) and K.text_at(f, 52, 100, '+15550000206', TXT), 'Recent: flung up: it runs on to the list\'s end, the oldest call in the last row')
    f = frame('p2-recent-tap')
    if f:
        check(big(f, 94, '+15557654321', TXT), 'Recent: a tap on the last row after the list has moved: that call\'s number on the keypad')

    # ---- fifteen cards
    f = frame('p2-cards')
    g = frame('p2-card-app')
    if f and g:
        check(K.title(f, 'Open apps') and not K.title(g, 'Open apps') and any(K.title(g, t) for t in ['Terminal'] + [f'Terminal {i}' for i in range(2, 7)]),
              'every app open and six terminals (fifteen cards), the row flung on and the middle card tapped at its left, where it covers its neighbour: its terminal is in front (the cards\' order was kept in room for thirteen until 2026-12-24: the tap went to another card, or closed one)')

    # ---- flick has died
    p = part('p2-dead')
    q = part('p2-orphan')
    f = frame('p2-orphan', (480, 320))
    check(any(' console 0 ' in x for x in p) and any(' console 1 ' in x for x in q) and f is not None,
          'flick killed: its last picture stays; a touch gives the screen back to the console (landscape), as a key does (a touch did nothing until 2026-12-24)')

    check('p2-end' in lines, 'the session ran to its end')
    print(f'{checks} checks, {fails} failed')
    return fails


if __name__ == '__main__':
    sys.exit(1 if main(*sys.argv[1:6]) else 0)
