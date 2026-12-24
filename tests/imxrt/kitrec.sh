#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Recording on the kit (docs/audio.md A.12; emulator only): the kit system
# of tests/imxrt/kitsys.sh, whose microphone is a model at the other end of
# SAI1's (tests/imxrt/kitsys/pcmkit.ad, models/sai_mic_model.ad), under the
# Teensy's own capture driver.  The session (kitrec_session.sh) records with
# `rec`, `cat` and the shell; the files come out of the emulator whole
# (/dev/model/out) and tests/imxrt/kitrec_check.py opens them as a PC does
# (Python's wave module).  What is measured in time is measured in frames of
# the sound's one clock.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
TAG=${KITREC_TAG:-kitrec}
B=build/imxrt/$TAG
mkdir -p $B
KITSYS_TAG=$TAG KITSYS_SESSION=tests/imxrt/kitrec_session.sh bash tests/imxrt/kitsys.sh > $B/kitsys.log 2>&1; rc=$?
grep -a 'FAIL' $B/kitsys.log && rc=1
[ $rc -eq 0 ] || { echo "[kitrec] FAIL: the system or the session (status $rc; $B/kitsys.log)"; exit 1; }
python3 -I tests/imxrt/kitrec_check.py $B/shell.txt $B/audio.bin $B; crc=$?
echo "[kitrec] $crc failed"
exit $crc
