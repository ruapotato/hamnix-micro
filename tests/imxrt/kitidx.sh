#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# An MP3's index file from somebody else's hands (lib/mp3/seek.ad; emulator
# only): the kit system of tests/imxrt/kitsys.sh with, beside
# /sd/mp3/s44.mp3, an index that passes play's checks and whose offsets
# (0xFFFFFFF0) are not in the file (tests/imxrt/kitidx_fill.sh).  `play -t`
# must not read where they point: until 2026-12-24 it did (the window's
# test added 4 to the offset, which wrapped).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/imxrt/kitidx
mkdir -p $B
KITSYS_TAG=kitidx KITSYS_CARD_FILL=tests/imxrt/kitidx_fill.sh KITSYS_SESSION=tests/imxrt/kitidx_session.sh bash tests/imxrt/kitsys.sh > $B/kitsys.log 2>&1; rc=$?
grep -a 'FAIL' $B/kitsys.log && rc=1
[ $rc -eq 0 ] || { echo "[kitidx] FAIL: the system or the session (status $rc; $B/kitsys.log)"; exit 1; }
python3 -I - $B/shell.txt $B/evil.idx.name <<'PYEOF'
import re, sys
txt = open(sys.argv[1], errors='replace').read()
name = open(sys.argv[2]).read().strip()
fails = 0
def check(c, m):
    global fails
    print(('[kitidx] ok: ' if c else '[kitidx] FAIL: ') + m)
    fails += 0 if c else 1
def part(a, b):
    i, j = txt.find('\n' + a + '\n'), txt.find('\n' + b)
    return txt[i:j] if i >= 0 and j > i else ''
check(name.lower() in part('ki-ls', 'ki-info').lower(), 'the card has the index file beside s44.mp3 (%s)' % name)
whole = re.search(r'play: (\d+) frames', part('ki-whole', 'ki-end'))
p = part('ki-play', 'ki-whole')
m = re.search(r'play: (\d+) frames', p)
check('ki-st 0' in p and 'ended' not in p and 'violation' not in p and m is not None and whole is not None and int(whole.group(1)) - int(m.group(1)) == 22050,
      'play -t 500 with that index: no fault, status 0, the file played from half a second in (%s of %s frames)' % (m.group(1) if m else '?', whole.group(1) if whole else '?'))
if not ('ki-st 0' in p and m):
    print('[kitidx]   it said: %r' % p[-300:])
check('ki-end' in txt, 'the session ran to its end')
print('[kitidx] %d failed' % fails)
sys.exit(1 if fails else 0)
PYEOF
