#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Feather nRF52840 image in Renode (as tests/nrf52/renode_session.sh
# starts it), its console on a TCP socket, and tests/9p/host_test.py at the
# other end of that socket: `exportfs /dev/console` typed at the shell, then
# the device's tree used from the host over 9P2000 on the console's UARTE0.
# EMULATOR ONLY.  The UARTE is this tree's model
# (tests/nrf52/renode/HmNrfUarte.cs: bytes arrive at the baud rate, a
# five-byte FIFO behind the DMA transfer, PPI and a counting TIMER as the
# driver uses them).  IRQ_DELAY_US=N makes every UARTE interrupt N
# microseconds late; HMICRO_ELF= names another image (the one-byte
# driver's).  It is my reading of the chip, not the chip.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E="${HMICRO_ELF:-build/feather-nrf52840/hmicro.elf}"
B=build/nrf52/renode9p; mkdir -p $B
[ -x "$RENODE" ] || { echo "[renode-9p] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode-9p] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
PORT=$(( 20000 + RANDOM % 20000 ))
XONXOFF=0 bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/9p/host_test.py --tcp 127.0.0.1:$PORT build/feather-nrf52840/user/hello --halt
rc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
exit $rc
