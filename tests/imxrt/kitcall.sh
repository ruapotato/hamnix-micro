#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# A call's sound on the kit (docs/audio.md A.13; emulator only): the kit
# system of tests/imxrt/kitsys.sh with phoned and the emulated EG25-G
# (KITSYS_PHONE=1), whose PCM pins are the SAI2 model's other end
# (tests/imxrt/kitsys/pcmkit.ad).  The session (kitcall_session.sh) makes
# calls with `phone`; tests/imxrt/kitcall_check.py looks at the transcript
# and the modem's log: phoned sets the module's digital audio interface,
# the modem's clock runs while a call is connected and phoned turns the
# call's sound on and off with it; what the modem sends comes out of the
# output, the microphone's sound reaches the modem, at their rates and
# levels, with the clocks 150 ppm apart (the microphone is SAI1's, under the
# Teensy's own capture driver: soc/imxrt1062/mic.ad); music under the call is turned
# down; a recording in the call; the latency each way; the processor's cost.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/imxrt/kitcall; T=build/teensy41
mkdir -p $B
KITSYS_TAG=kitcall KITSYS_PHONE=1 KITSYS_SESSION=tests/imxrt/kitcall_session.sh bash tests/imxrt/kitsys.sh > $B/kitsys.log 2>&1; rc=$?
grep -a 'FAIL' $B/kitsys.log && rc=1
[ $rc -eq 0 ] || { echo "[kitcall] FAIL: the system or the session (status $rc; $B/kitsys.log)"; exit 1; }
python3 -I tests/imxrt/kitcall_check.py $B/shell.txt $B/modem.log $B/audio.bin $B; crc=$?
echo "[kitcall] $crc failed"
exit $crc
