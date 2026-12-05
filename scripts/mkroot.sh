#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# mkroot.sh OUT BOARD_DIR [PATH=REPLACEMENT ...]
#
# Builds the source tree one board is compiled from.  The Adder compiler
# resolves `from a.b import x` as a/b.ad relative to its working directory and
# has no search path, so board selection is done by the tree it runs in:
#
#   OUT/<dir>/...   a symbolic link to every file of the firmware tree
#   OUT/board       a link to OUT/boards/BOARD_DIR: code imports the board as
#                   board.board, board.devices, and its sizes as board.config
#                   (kernel), board.progs (programs) and board.shell (hamsh)
#   OUT/<PATH>      for each PATH=REPLACEMENT: a link to REPLACEMENT instead
#                   (the driver tests swap soc/imxrt/reg.ad and delay.ad for
#                   register models this way; tests/imxrt/t41mem.sh gives the
#                   QEMU board the Teensy's config.ad; a board.mk names such
#                   pairs in BOARD_SWAPS to choose between two drivers,
#                   as boards/teensy41/board.mk does for the USB controller)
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
ln -s "boards/$board" "$out/board"
for p in "$@"; do
    case "$p" in
    *=*)
        rel="${p%%=*}"; src="${p#*=}"
        [ -f "$rel" ] && [ -f "$src" ] || { echo "mkroot: $p: both must be files" >&2; exit 1; }
        rm -f "$out/$rel"; ln -s "$top/$src" "$out/$rel";;
    *)  echo "mkroot: $p: not PATH=REPLACEMENT" >&2; exit 1;;
    esac
done
touch "$out/.stamp"
