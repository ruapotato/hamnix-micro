#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Run the flash file system test image (tests/flash/fstest_main.ad) in QEMU.
#   run.sh [BUILD_DIR [MACHINE]]      default: build mps2-an500
# Every check prints PASS or FAIL; the number of PASS lines must be the
# number of checks in the source.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B="${1:-build}"; M="${2:-mps2-an500}"
timeout 900 "${QEMU:-qemu-system-arm}" -M "$M" -nographic -monitor none -serial stdio -no-reboot -kernel $B/fstest.elf </dev/null > $B/fstest.out 2>&1
tr -d '\r' < $B/fstest.out > $B/fstest.txt
grep -v '^PASS ' $B/fstest.txt
want="$(grep -c '^ *check(' tests/flash/fstest_main.ad)"
npass="$(grep -c '^PASS ' $B/fstest.txt)"; nfail="$(grep -c '^FAIL ' $B/fstest.txt)"
st="$(sed -n 's/^\[hmicro\] exit status \([0-9]*\)$/\1/p' $B/fstest.txt | tail -1)"
rc=0
[ "$nfail" = 0 ] && echo "ok: no FAIL lines" || { echo "FAIL: $nfail checks failed"; rc=1; }
[ "$npass" = "$want" ] && echo "ok: $npass PASS lines, all $want checks ran" || { echo "FAIL: $npass PASS lines, $want expected"; rc=1; }
[ "$st" = 0 ] && echo "ok: exit status 0" || { echo "FAIL: exit status ${st:-none}"; rc=1; }
exit $rc
