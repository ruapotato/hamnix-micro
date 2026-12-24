#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The card socket as a whole system in QEMU: the Teensy 4.1's memory, kernel
# and programs (as tests/imxrt/t41mem.sh builds them), with the Teensy's own
# card code (boards/teensy41/board.ad's board_storage_*, drivers/sd/sd.ad,
# soc/imxrt/usdhc.ad) over the model of uSDHC1 and a card that keeps its
# state through a reset of the processor (tests/imxrt/models/usdhc_model.ad;
# tests/imxrt/sdsys_patch.py puts it in the QEMU board's file).  Then
# tests/imxrt/sdsys_test.py boots it with the card left in the middle of a
# write, busy, stuck and absent, and resets it with `halt` while a program
# writes the card.
# EMULATOR ONLY: the model is the same reading of the manuals as the driver.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
T=build/teensy41
B=build/imxrt/sdsys; mkdir -p $B
for f in $T/hmicro.elf $T/user/hamsh build/startup.o; do [ -f $f ] || { echo "FAIL: $f missing (make; make BOARD=teensy41)"; exit 1; }; done
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
T41_TAG=sdsys
T41_SWAPS="soc/imxrt/reg.ad=tests/imxrt/models/reg.ad soc/imxrt/delay.ad=tests/imxrt/models/delay.ad"
T41_OBJS=""
T41_BOARD_EXTRA=tests/imxrt/sdsys_patch.py
PROGS="halt echo cat ls cp rm mkdir wc head grep ps hamsh sleep cmp mkhmfs mv rmdir"
. tests/imxrt/t41image.sh
t41_image || exit 1
python3 -I tests/imxrt/sdsys_test.py $B $T
