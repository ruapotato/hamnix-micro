#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# measure.sh BOARD [SESSION]: type a session at a shell built with its
# memory measurement (make SHMEM_STAT=1) and print the table of what it
# used (tools/shmem_report.py).  BOARD is qemu-mps2, qemu-m4 (QEMU) or
# feather-nrf52840 (Renode).  The instrumented build goes to build/shmem/BOARD.
# docs/shell-memory.md has the results and how to read them.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
BOARD="${1:-qemu-mps2}"; SESSION="${2:-tests/shell/heavy_session.txt}"
ADDER="${ADDER:-../adder}"
B=build/shmem/$BOARD; mkdir -p build/shmem
make -s BOARD=$BOARD SHMEM_STAT=1 B=$B ADDER=$ADDER $B/hmicro.elf > $B.build.log 2>&1 || { tail -5 $B.build.log; echo "[shmem] FAIL: build"; exit 1; }
PORT=$(( 20000 + RANDOM % 20000 ))
case "$BOARD" in
qemu-mps2|qemu-m4)
    M=mps2-an500; [ $BOARD = qemu-m4 ] && M=mps2-an386
    timeout 600 "${QEMU:-qemu-system-arm}" -M $M -nographic -monitor none -no-reboot \
        -serial tcp:127.0.0.1:$PORT,server=on,wait=on -kernel $B/hmicro.elf </dev/null >$B/emu.log 2>&1 &
    EPID=$!;;
feather-nrf52840)
    RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
    bash tests/nrf52/renode_resc.sh $B/hmicro.elf $PORT > $B/session.resc
    rm -f $B/stdin; mkfifo $B/stdin
    "$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/emu.log 2>&1 &
    EPID=$!; exec 8>$B/stdin;;
*)  echo "measure.sh: BOARD=$BOARD?"; exit 1;;
esac
python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT "$SESSION" $B/console.raw 2> $B/driver.log
drc=$?
kill $EPID 2>/dev/null; wait $EPID 2>/dev/null; exec 8>&- 2>/dev/null; rm -f $B/stdin
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console.raw > $B/console.txt
echo "[shmem] $BOARD: session $SESSION, $drc waits failed; transcript $B/console.txt"
python3 -I tools/shmem_report.py $B/user/hamsh.elf $B/console.txt
