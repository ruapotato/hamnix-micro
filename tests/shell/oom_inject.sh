#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# oom_inject.sh: the shell and the programs when memory is refused.
#
# Builds the QEMU image with the instrumented kernel and shell and with the
# Feather's small starting arenas (make SHMEM_STAT=1 SHMEM_SMALL=1, in
# build/oom).  In that kernel `brkfail-N`, typed at the shell, makes every
# N-th growth of any block fail as if the program memory were full
# (kernel/ustat_on.ad).  Then:
#
#   1. tests/shell/diff/oom.ses with N = 2, 3, 5, 7 and 11: a group of
#      commands either reports "out of memory" or gives exactly what it
#      gives with N = 0; no fault, no restarted shell; after the refusals
#      are switched off everything defined before is intact and works
#      (oom_check.py).
#   2. tests/shell/diff/nogrow.ses with N = 1 (nothing can grow at all):
#      looking around, killing a job, removing files, loops and functions
#      on a small scale all still work, three rounds in a row, with no
#      "out of memory" at all.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"; B=build/oom; D=tests/shell/diff
mkdir -p $B/run
make -s SHMEM_STAT=1 SHMEM_SMALL=1 B=$B ADDER=$ADDER > $B/build.log 2>&1 || { tail -5 $B/build.log; echo "[oom] FAIL: build"; exit 1; }
for n in 0 2 3 5 7 11; do
    sed "s/@N@/$n/" $D/oom.ses > $B/run/oom-$n.ses
    python3 -I $D/drive.py --qemu $B/hmicro.elf $B/run/oom-$n.ses $B/run/oom-$n.out &
done
for n in 0 1; do
    sed "s/@N@/$n/" $D/nogrow.ses > $B/run/nogrow-$n.ses
    python3 -I $D/drive.py --qemu $B/hmicro.elf $B/run/nogrow-$n.ses $B/run/nogrow-$n.out &
done
wait
failed=0
for n in 2 3 5 7 11; do
    r="$(python3 -I $D/oom_check.py $B/run/oom-0.out $B/run/oom-$n.out)"; rc=$?
    refused="$(grep -a -o 'refused from now on ([0-9]* refused' $B/run/oom-$n.out.raw | tail -1 | grep -o '[0-9]*')"
    echo "[oom] $([ $rc = 0 ] && echo ok || echo FAIL): every ${n}th growth refused (${refused:-?} refusals): ${r#oom_check: }"
    [ $rc = 0 ] || failed=$((failed + 1))
done
r="$(python3 -I $D/oom_check.py --strict $B/run/nogrow-0.out $B/run/nogrow-1.out)"; rc=$?
echo "[oom] $([ $rc = 0 ] && echo ok || echo FAIL): no growth at all, three rounds of everyday commands: ${r#oom_check: }"
[ $rc = 0 ] || failed=$((failed + 1))
echo "[oom] $failed failed"
exit $failed
