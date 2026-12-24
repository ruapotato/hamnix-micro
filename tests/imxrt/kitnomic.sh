#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# A call's sound on a kit WITHOUT a microphone (a Teensy built with T41_MIC
# = 0; emulator only): the kit system of tests/imxrt/kitsys.sh with
# KITSYS_NOMIC=1.  With a microphone the output cannot be stopped in a call
# (the microphone holds its clock); without one, `rate N` written to
# /dev/audioctl, which `play` does before every file, stopped the output
# and started it again in the middle of the call until 2026-12-24 (the
# sink's ramp down and up: the other side not heard for 0.2 s and more).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/imxrt/kitnomic
mkdir -p $B
KITSYS_TAG=kitnomic KITSYS_NOMIC=1 KITSYS_SESSION=tests/imxrt/kitnomic_session.sh bash tests/imxrt/kitsys.sh > $B/kitsys.log 2>&1; rc=$?
grep -a 'FAIL' $B/kitsys.log && rc=1
[ $rc -eq 0 ] || { echo "[kitnomic] FAIL: the system or the session (status $rc; $B/kitsys.log)"; exit 1; }
python3 -I - $B/shell.txt <<'PYEOF'
import re, sys
lines = open(sys.argv[1], errors='replace').read().split('\n')
fails = 0
def check(c, m):
    global fails
    print(('[kitnomic] ok: ' if c else '[kitnomic] FAIL: ') + m)
    fails += 0 if c else 1
def part(mark):
    if mark not in lines:
        return {}
    i = lines.index(mark)
    d = {}
    for l in lines[i + 1:i + 16]:
        if l.startswith('kn-') or 'mark-' in l:
            break
        w = l.split()
        if w and w[0] in ('state', 'rate', 'call', 'in'):
            d[w[0]] = w[1]
        m = re.match(r'^irqs \d+ errors (\d+) starts (\d+)$', l)
        if m:
            d['errors'], d['starts'] = m.group(1), m.group(2)
    return d
c, r22, r48, pl, off = (part(m) for m in ('kn-call', 'kn-rate22', 'kn-rate48', 'kn-played', 'kn-off'))
check(c.get('call') == 'on' and c.get('in') == 'none' and c.get('rate') == '44100' and c.get('starts') == '1' and c.get('state') == 'playing',
      'no microphone on this kit (in none); `call on`: the output runs for the call at 44100 Hz, started once (%r)' % c)
check(r22.get('starts') == '1' and r22.get('rate') == '44100' and r48.get('starts') == '1' and r48.get('rate') == '44100',
      '`rate 22050` and `rate 48000` written in the call: the output is not stopped and started again (starts %s, %s; rate %s, %s)' % (r22.get('starts'), r48.get('starts'), r22.get('rate'), r48.get('rate')))
check(pl.get('starts') == '1' and pl.get('call') == 'on' and pl.get('errors') == '0', 'a file at 22050 Hz played in the call (`play` writes its rate first): still the one start, no error (%r)' % pl)
check(off.get('call') == 'off' and 'kn-end' in lines, '`call off`; the session ran to its end')
print('[kitnomic] %d failed' % fails)
sys.exit(1 if fails else 0)
PYEOF
