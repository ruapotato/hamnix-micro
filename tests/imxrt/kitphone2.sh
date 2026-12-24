#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# flick as a phone, driven as an impatient user drives it (the review of
# 2026-12-24; docs/flick-micro.md 6e, 9): tests/imxrt/kitphone.sh's system
# (the Teensy's programs and memory, the panel and the touch panel as models,
# phoned and the emulated modem) with a session of its own
# (tests/imxrt/kitphone2_session.sh): Ctrl-C in flick's terminal and a
# terminal closed over a running program, a call that comes in under a
# finger, a message that arrives in the conversation on the screen, every
# app open at once, a touch after flick has died; and what flick learnt that
# day (lists that follow the finger, Contacts, drafts, the ring silenced, a
# ring tone from a file, a waiting call's softer sound, Settings).
# tests/imxrt/kitphone2_check.py looks at the frames and the transcript.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/imxrt/kitphone2; T=build/teensy41
mkdir -p $B
KITSYS_TAG=kitphone2 KITSYS_PHONE=1 KITSYS_SESSION=tests/imxrt/kitphone2_session.sh KITSYS_CARD_FILL=tests/imxrt/kitphone2_fill.sh bash tests/imxrt/kitsys.sh > $B/kitsys.log 2>&1; rc=$?
grep -a 'FAIL' $B/kitsys.log
[ $rc -eq 0 ] || { echo "[kitphone2] FAIL: the system or the session (status $rc; $B/kitsys.log)"; exit 1; }
python3 -I tests/imxrt/kitphone2_check.py $B/frames $T/c/font6x13.h $B/shell.txt $B/modem.log $B/audio.bin; crc=$?
echo "[kitphone2] $crc failed"
exit $crc
