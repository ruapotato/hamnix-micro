#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# What sound playback costs the processor, counted in instructions: the kit
# system image of tests/imxrt/kitsys.sh (run it first) in QEMU with
# `-icount shift=0,sleep=off`, so that the kernel's clock advances one
# nanosecond per instruction executed: a millisecond of /dev/ticks is 10^6
# instructions.
#
#   decoding   `play -q -o /dev/null FILE` between two reads of /dev/ticks:
#              the player's whole work for the file (reading it from the
#              card, parsing, decoding, writing the samples), minus the same
#              for a file it refuses at once (starting the program, the
#              header), per second of sound
#   interrupt  /dev/model/audio `bench N`: N blocks of 256 frames through
#              audio_fill, the DMA interrupt's work, at gain 1 and at a
#              volume below 100 (a multiply a sample)
# The percentages assume one instruction a cycle at 600 MHz (the
# Cortex-M7 often does better, flash wait states and cache misses worse):
# they are estimates, not measurements on the chip.  The models' own work
# (the SAI and eDMA models) is not in either number.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/imxrt/kitsys
O=build/imxrt/audioload; mkdir -p $O
QEMU="${QEMU:-qemu-system-arm}"
fails=0
ok()  { echo "[audioload] ok: $1"; }
bad() { echo "[audioload] FAIL: $1"; fails=$((fails+1)); }
for f in $B/hmicro.elf $B/card.img; do [ -f $f ] || { echo "FAIL: $f missing (tests/imxrt/kitsys.sh first)"; exit 1; }; done
rm -f $O/in; mkfifo $O/in; : > $O/out
timeout 600 "$QEMU" -M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -icount shift=0,sleep=off \
    -serial file:$O/frames.bin -serial file:$O/audio.bin -device loader,file=$B/card.img,addr=0x20200000 \
    -kernel $B/hmicro.elf <$O/in >$O/out 2>$O/err &
QPID=$!; exec 9>$O/in
wait_for() { local i=0; while [ "$(grep -cF -- "$1" $O/out 2>/dev/null)" -lt "${2:-1}" ]; do i=$((i+1)); [ $i -gt 1500 ] && return 1; kill -0 $QPID 2>/dev/null || return 1; sleep 0.1; done; }
m=0
sh() { m=$((m+1)); printf '%s\r' "$1" >&9; printf 'echo mark-%d-done\r' $m >&9; wait_for "mark-$m-done" 2 || { bad "no answer to: $1"; return 1; }; }
if wait_for 'hamsh$ ' && wait_for ed-readline-first; then
    sleep 0.5
    sh 'cat /dev/ticks'                         # warm: the card's directory read once
    for f in bad-24bit bad-24bit sine-marker adpcm low-8bit high-96k; do
        sh "echo T-$f; cat /dev/ticks; play -q -o /dev/null /sd/music/$f.wav; cat /dev/ticks"
    done
    for f in s44 s44 st48 m22v m8; do
        sh "echo T-$f; cat /dev/ticks; play -q -o /dev/null /sd/mp3/$f.mp3; cat /dev/ticks"
    done
    sh "echo T-book; cat /dev/ticks; play -q -o /dev/null '/sd/books/Short Stories/1 Opening.mp3'; cat /dev/ticks"
    sh "echo T-seek; cat /dev/ticks; play -q -o /dev/null -t 39000 '/sd/books/Short Stories/2 Middle.mp3'; cat /dev/ticks"
    sh "echo T-seek2; cat /dev/ticks; play -q -o /dev/null -t 39000 '/sd/books/Short Stories/2 Middle.mp3'; cat /dev/ticks"
    sh 'echo vol 100 > /dev/audioctl; echo bench 2000 > /dev/model/audio; echo B-unity; cat /dev/model/audio'
    sh 'echo vol 60 > /dev/audioctl; echo bench 2000 > /dev/model/audio; echo B-vol60; cat /dev/model/audio'
    printf 'halt 0\r' >&9
else
    bad "the shell never printed its prompt"
fi
wait $QPID; exec 9>&-; rm -f $O/in
tr -d '\r' < $O/out | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' > $O/out.txt
python3 -I - $O/out.txt <<'PY' || fails=$((fails+1))
import re, sys
t = open(sys.argv[1], errors='replace').read()
frames = {'sine-marker': (50500, 44100, '44.1 kHz 16-bit stereo PCM'), 'adpcm': (44100, 44100, '44.1 kHz IMA ADPCM stereo'),
          'low-8bit': (13073, 22050, '22.05 kHz 8-bit mono PCM'), 'high-96k': (52096, 96000, '96 kHz 16-bit mono, resampled to 48 kHz'),
          's44': (67968, 44100, 'MP3 44.1 kHz joint stereo 128 kbps'), 'st48': (49536, 48000, 'MP3 48 kHz stereo 160 kbps'),
          'm22v': (34560, 22050, 'MP3 22.05 kHz mono VBR'), 'm8': (9216, 8000, 'MP3 8 kHz mono 16 kbps'),
          'book': (None, 8000, 'MP3 8 kHz mono 8 kbps (a book chapter)')}
ms = {}
for m in re.finditer(r'T-(\S+)\s*\n(\d+)\s*\n(?:.*\n)*?(\d+)\s*\n', t):
    ms.setdefault(m.group(1), []).append(int(m.group(3)) - int(m.group(2)))
if 'bad-24bit' not in ms or len(ms) < 5:
    print('[audioload] FAIL: timings not found: %s' % ms)
    sys.exit(1)
base = min(ms['bad-24bit'])
print('[audioload] start-up and header of a refused file: %d ms = %.1f M instructions (subtracted below)' % (base, base))
rc = 0
for name, (n, rate, what) in frames.items():
    if name not in ms:
        print('[audioload] FAIL: no timing for ' + name)
        rc = 1
        continue
    d = min(ms[name]) - base
    if n is None:
        n = 40 * rate                   # 40 s (the encoder's delay and padding add a few frames)
    secs = n / rate
    mips = d / secs                 # ms of icount time per second of sound = M instructions per second
    print('[audioload] ok: decoding %-42s %6.1f M instructions per second of sound = %5.2f %% of 600 MHz' % (what, mips, mips / 6))
    if mips > 60:
        print('[audioload] FAIL: %s needs more than 10 %% of the processor' % what)
        rc = 1
if 'seek' in ms and 'seek2' in ms:
    print('[audioload] ok: play -t 39000 into a 40 s chapter: %.1f M instructions with the index written first, %.1f M with it there (both include decoding the last second and the start-up)' % (ms['seek'][0], ms['seek2'][0]))
for tag, what in (('B-unity', 'gain 1 (vol 100)'), ('B-vol60', 'vol 60 (a multiply a sample)')):
    m = re.search(tag + r'\s*\n.* bench (\d+)', t)
    if not m:
        print('[audioload] FAIL: no bench result for ' + tag)
        rc = 1
        continue
    per = int(m.group(1)) * 40 / 2000           # TIMER1 counts x 40 = instructions; per block of 256 frames
    mips = per * 44100 / 256 / 1e6
    print('[audioload] ok: interrupt (audio_fill), %-28s %6.0f instructions a block of 256 frames, %4.2f M a second at 44.1 kHz = %5.2f %%' % (what, per, mips, mips / 6))
print('[audioload] the kernel side besides: one eDMA interrupt a block (172 a second at 44.1 kHz), a write() of the ring (memcpy) per 1024 frames')
sys.exit(rc)
PY
echo "[audioload] $fails failed"
exit $fails
