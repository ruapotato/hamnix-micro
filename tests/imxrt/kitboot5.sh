#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The kit booted straight into runlevel 5 (tests/imxrt/kitsys.sh's system,
# with etc/runlevel = 5 on the card before the boot): the boot shell starts
# flick while the display thread is still resetting and waking the panel
# (386 ms of thread_sleep, as on the board).  On the real kit, 2026-12-11,
# flick then wrote `portrait` to /dev/draw/ctl, the driver was called before
# its bus functions were set, flick died with the panel's lock held and the
# console stopped; /dev/draw now waits for the panel (ccon_panel_wait).
# The kit session (kitsys_session.sh) never saw it: there level 5 is
# entered seconds after the boot, by a second boot shell.
# Checked here: flick was started before the panel was up (the test's
# devices say so in the boot time line); it runs, was never restarted and
# shows its home screen; the console lives (level 3: the shell's lines on
# the panel); a boot shell that ends at once is followed by a pause; the
# next boot shell takes flick over (one flick, the same process, its app
# still open, still taking touch) and starts it again when it is killed.
# The boot splash (drivers/display/ccon.ad): the panel showed the Hamnix logo
# and its name, pixel for pixel as scripts/logo2c.py made them, until flick's
# first frame (the frame `boot-splash`, taken as flick turned the panel to
# portrait: KITSYS_SPLASH_FRAME); shown again, a key and a runlevel end it.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/imxrt/kitboot5; T=build/teensy41
mkdir -p $B
KITSYS_TAG=kitboot5 KITSYS_CARD_RUNLEVEL=5 KITSYS_SPLASH_FRAME=1 KITSYS_SESSION=tests/imxrt/kitboot5_session.sh bash tests/imxrt/kitsys.sh > $B/kitsys.log 2>&1; rc=$?
grep -a 'FAIL' $B/kitsys.log
[ $rc -eq 0 ] || { echo "[kitboot5] FAIL: the system or the session (status $rc; $B/kitsys.log)"; exit 1; }
python3 -I tests/imxrt/kitboot5_check.py $B/frames $T/c/font6x13.h $B/shell.txt $T/c/logo.h; crc=$?
echo "[kitboot5] $crc failed"
exit $crc
