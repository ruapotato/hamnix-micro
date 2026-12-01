#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# loops.sh qemu|qemu-m4|feather [ELF] -- long loops and scripts in one
# command line, in the foreground and in a background shell at once
# (tests/shell/loops.ses, checked by loops_check.py).  The arenas are
# collected while a loop turns (docs/shell-memory.md, 10).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
KIND="${1:-qemu}"
case "$KIND" in
qemu) ELF="${2:-build/hmicro.elf}"; O=build/shell-loops;;
qemu-m4) ELF="${2:-build/qemu-m4/hmicro.elf}"; O=build/qemu-m4/shell-loops;;
feather) ELF="${2:-build/feather-nrf52840/hmicro.elf}"; O=build/nrf52/shell-loops;;
*) echo "loops.sh: qemu, qemu-m4 or feather"; exit 2;;
esac
mkdir -p $O
bash tests/shell/diff/emu.sh $KIND $ELF tests/shell/loops.ses $O/loops.out; rc=$?
[ $rc = 77 ] && { echo "[loops] SKIP: no emulator"; exit 77; }
python3 -I tests/shell/loops_check.py $O/loops.out
