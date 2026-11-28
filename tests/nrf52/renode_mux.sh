#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Feather nRF52840 image in Renode (as tests/nrf52/renode_9p.sh starts
# it: this tree's UARTE model, bytes at the baud rate), and
# tests/9p/mux_test.py at the other end of its console socket: the console
# line shared between the shell, 9P served by the device and 9P served by
# the PC (drivers/tty/conmux.ad, tools/hmterm.py).  EMULATOR ONLY.
# IRQ_DELAY_US=N makes every UARTE interrupt N microseconds late.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E="${HMICRO_ELF:-build/feather-nrf52840/hmicro.elf}"
B=build/nrf52/renodemux; mkdir -p $B
[ -x "$RENODE" ] || { echo "[renode-mux] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode-mux] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
PORT=$(( 20000 + RANDOM % 20000 ))
XONXOFF=0 bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/9p/mux_test.py --tcp 127.0.0.1:$PORT build/feather-nrf52840/user $B --small --halt
rc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
exit $rc
