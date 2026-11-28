#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# mkroot.sh OUT BOARD_DIR [PATCH | PATH=REPLACEMENT ...]
#
# Builds the source tree one board is compiled from.  The Adder compiler
# resolves `from a.b import x` as a/b.ad relative to its working directory and
# has no search path, so board selection is done by the tree it runs in:
#
#   OUT/<dir>/...   a symbolic link to every file of the firmware tree
#   OUT/board       a link to boards/BOARD_DIR (kernel code imports board.board)
#   OUT/<path>      for each PATCH = boards/*/patches/<path>.patch: a
#                   real file, <path> with that patch applied (a per-board size
#                   configuration of copied code; the committed file is left
#                   as it is; tests/imxrt/t41mem.sh applies the teensy41
#                   patches in a tree for the QEMU board)
#   OUT/<PATH>      for each PATH=REPLACEMENT: a link to REPLACEMENT instead
#                   (the driver tests swap soc/imxrt/reg.ad and delay.ad for
#                   register models this way; a board.mk names such pairs
#                   in BOARD_SWAPS to choose between two drivers:
#                   boards/feather_nrf52840/board.mk, NRF_UARTE_RX)
#
# Run from the firmware root.  OUT is removed and made again.
set -euo pipefail
out="$1"; board="$2"; shift 2
top="$(pwd)"
[ -d "boards/$board" ] || { echo "mkroot: no boards/$board" >&2; exit 1; }
rm -rf "$out"; mkdir -p "$out"
for d in arch boards demo drivers fs init kernel lib mm soc tests user; do
    [ -d "$d" ] && cp -rs "$top/$d" "$out/$d"
done
ln -s "$top/boards/$board" "$out/board"
for p in "$@"; do
    case "$p" in
    *=*)
        rel="${p%%=*}"; src="${p#*=}"
        [ -f "$rel" ] && [ -f "$src" ] || { echo "mkroot: $p: both must be files" >&2; exit 1; }
        rm -f "$out/$rel"; ln -s "$top/$src" "$out/$rel"
        continue;;
    esac
    rel="${p#boards/*/patches/}"; rel="${rel%.patch}"
    [ "$rel" != "$p" ] && [ -f "$rel" ] || { echo "mkroot: $p does not name a file under boards/*/patches/" >&2; exit 1; }
    rm -f "$out/$rel"
    patch -s -o "$out/$rel" "$rel" "$p" || { echo "mkroot: $p does not apply to $rel" >&2; exit 1; }
done
touch "$out/.stamp"
