#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# emu.sh qemu|qemu-m4 ELF SESSION OUT
# Types SESSION (drive.py) at the shell of the image ELF in an emulator and
# writes the transcript to OUT.  Run from the top of the tree the image was
# built from.  (The retired Feather's Renode case: tag feather-legacy.)
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KIND="$1"; ELF="$2"; SES="$3"; OUT="$4"
case "$OUT" in /*) ;; *) OUT="$(pwd)/$OUT";; esac
case "$KIND" in
qemu)    exec python3 -I "$HERE/drive.py" --qemu "$ELF" "$SES" "$OUT";;
qemu-m4) exec python3 -I "$HERE/drive.py" --qemu "$ELF" --machine mps2-an386 "$SES" "$OUT";;
*) echo "emu.sh: qemu or qemu-m4"; exit 2;;
esac
