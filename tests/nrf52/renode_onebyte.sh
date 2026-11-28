#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The way back: the Feather image built with the one-byte UARTE driver
# (make BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte; `make test-nrf52`
# builds it as build/feather-onebyte/) boots in Renode and its console
# works: typed commands, Ctrl-C, a pasted block with XON/XOFF.  So that the
# switch is known to build and run on the day the new driver misbehaves on
# a board.  EMULATOR ONLY, and with this tree's UARTE model
# (tests/nrf52/renode/HmNrfUarte.cs), in which an interrupt is never late:
# what this driver cannot stand (tests/nrf52/drvtest.sh shows it) does not
# happen here.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E=build/feather-onebyte/hmicro.elf
B=build/nrf52/renode-onebyte; mkdir -p $B
fails=0
ok()  { echo "[renode-onebyte] ok: $1"; }
bad() { echo "[renode-onebyte] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
[ -x "$RENODE" ] || { echo "[renode-onebyte] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode-onebyte] FAIL: $E missing (make BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte B=build/feather-onebyte build/feather-onebyte/hmicro.elf)"; exit 1; }
[ "$(readlink build/feather-onebyte/root/soc/nrf52/uarte.ad)" = "$(pwd)/soc/nrf52/uarte_onebyte.ad" ] && ok "the image's source tree has soc/nrf52/uarte_onebyte.ad in place of uarte.ad" || bad "build/feather-onebyte was not built from the one-byte driver"
n="$(llvm-nm $E | grep -c ' ua_rx_idle$')"; m="$(llvm-nm $E | grep -c ' rx_cur_base$')"
[ "$n" = 1 ] && [ "$m" = 0 ] && ok "... and the linked image holds that driver's state, not the new one's" || bad "symbols: ua_rx_idle $n, rx_cur_base $m"
PORT=$(( 20000 + RANDOM % 20000 ))
bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT tests/nrf52/onebyte_session.txt $B/console.raw 2> $B/driver.log
drc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
cat $B/driver.log
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console.raw | grep -v '^\[hamsh:stage' > $B/console.txt
S=$B/console.txt
[ "$drc" = 0 ] && ok "every command was answered" || bad "$drc waits failed (driver.log)"
expect "typed commands run" $S '^hello from hamsh$'
expect "Ctrl-C ends a looping program (the receive interrupt)" $S '^interrupted 130$'
expect "a pasted block of 40 command lines: every line ran" $S '^40 120 600$'
expect "... with the sender held off (XON/XOFF), nothing dropped, no overrun" $S '^console: [0-9]+ bytes in, input ring peak [0-9]+, sender held off [1-9][0-9]* times, dropped 0, UART overruns 0, other UART errors 0,'
expect "'halt 0' ends the run with status 0" $S '^\[hmicro\] exit status 0$'
echo "[renode-onebyte] $fails failures"
exit $fails
