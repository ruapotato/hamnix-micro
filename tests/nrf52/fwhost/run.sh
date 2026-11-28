#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The firmware update's tests that need no emulator (docs/update.md):
#   fwsim unit         boot/nrf52/flasher.c compiled for the PC: the two
#                      functions that change flash refuse every address
#                      outside the allowed range before they touch the
#                      flash controller
#   test_hmflash.py    tools/hmflash.py's frames, files and plan; its
#                      protocol code against that same flasher
# Run from the firmware root after `make BOARD=feather-nrf52840`.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../.."
B=build/nrf52/fwhost; mkdir -p $B
HOSTCC="${HOSTCC:-clang}"
$HOSTCC -O1 -g -std=c11 -D_POSIX_C_SOURCE=200809L -Wall -Wextra -Werror -Itests/nrf52/fwhost -Iboot/nrf52 \
    tests/nrf52/fwhost/fwsim.c -o $B/fwsim || { echo "FAIL: the flasher does not compile for the host"; exit 1; }
rc=0
$B/fwsim unit || rc=1
python3 -I tests/nrf52/fwhost/test_hmflash.py $B/fwsim build/feather-nrf52840 $B || rc=1
exit $rc
