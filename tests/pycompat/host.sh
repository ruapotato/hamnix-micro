#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# tests/pycompat/host.sh [corpus|FILE.py ...] -- hamsh's Python core on the
# PC: lib/py compiled by the Adder compiler's LLVM lane for x86-64
# (host_ac --backend=llvm, clang), with tests/pycompat/host/host_rt.c as
# the port.  With no argument it builds build/pyhost/pyhost; with `corpus`
# it also runs the compatibility corpus (tests/pycompat/scripts and
# basics) and prints the pass rate -- seconds, against minutes in QEMU.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
B="${B:-build/pyhost}"
CLANG="${CLANG:-clang}"
HOST_AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
mkdir -p "$B"
bash scripts/mkroot.sh "$B/root" mps2_an500 >/dev/null
( cd "$B/root" && "$HOST_AC" --backend=llvm -O2 tests/pycompat/host/pyhost.ad "$(pwd)/../pyhost.ll" ) > "$B/compile.log" 2>&1 \
    || { echo "[pyhost] FAIL: compile ($B/compile.log)"; grep -v '^; ADDER' "$B/compile.log" | tail -15; exit 1; }
"$CLANG" -O2 -w "$B/pyhost.ll" tests/pycompat/host/host_rt.c -o "$B/pyhost" > "$B/link.log" 2>&1 \
    || { echo "[pyhost] FAIL: link ($B/link.log)"; tail -15 "$B/link.log"; exit 1; }
[ $# = 0 ] && exit 0
if [ "$1" = corpus ]; then
    pass=0; total=0; : > "$B/results.txt"
    for f in tests/pycompat/scripts/*.py tests/pycompat/basics/*.py; do
        [ -f "${f%.py}.exp" ] || continue
        total=$((total+1))
        if timeout 10 "$B/pyhost" "$f" > "$B/out.txt" 2>&1 && cmp -s <(sed 's/[[:space:]]*$//' "$B/out.txt") <(sed 's/[[:space:]]*$//' "${f%.py}.exp"); then
            pass=$((pass+1)); echo "PASS $f" >> "$B/results.txt"
        elif cmp -s <(sed 's/[[:space:]]*$//' "$B/out.txt") <(sed 's/[[:space:]]*$//' "${f%.py}.exp"); then
            pass=$((pass+1)); echo "PASS $f" >> "$B/results.txt"
        else
            echo "FAIL $f" >> "$B/results.txt"
        fi
    done
    echo "[pyhost] $pass of $total pass"
    exit 0
fi
for f in "$@"; do "$B/pyhost" "$f"; done
