#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The shell's memory on the Feather nRF52840 image, in Renode (as
# tests/nrf52/renode_session.sh starts it): how large the shell is at its
# prompt, that its arenas grow for a line that needs them and give the
# memory back afterwards, that a long script is read, that deep recursion
# and running out of memory are errors the shell survives.
# docs/shell-memory.md.  EMULATOR ONLY.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E=build/feather-nrf52840/hmicro.elf
B=build/nrf52/renodeshm; mkdir -p $B
fails=0
ok()  { echo "[shellmem] ok: $1"; }
bad() { echo "[shellmem] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
[ -x "$RENODE" ] || { echo "[shellmem] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[shellmem] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
PORT=$(( 20000 + RANDOM % 20000 ))
bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT tests/nrf52/shellmem_session.txt $B/console.raw 2> $B/driver.log
drc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
cat $B/driver.log
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console.raw | grep -v '^\[hamsh:stage' > $B/console.txt
S=$B/console.txt
sed 's/^/    /' $S
[ "$drc" = 0 ] && ok "every command was answered" || bad "$drc waits failed (driver.log)"
# MEM-KB of the shell in the ps after a marker line
shell_kb() { awk -v m="$1" '$0==m{on=1} on && $NF=="hamsh" && $5=="proc"{print $6; exit}' $S; }
idle="$(shell_kb idle-ps)"; trimmed="$(shell_kb trimmed-ps)"; final="$(shell_kb final-ps)"
LIMIT_KB=28      # 24 before the room for the collector was kept in the block (docs/shell-memory.md, 9)
[ -n "$idle" ] && [ "$idle" -le $LIMIT_KB ] && ok "the shell at its first prompt is a block of $idle KB (stack, data and heap; the limit here is $LIMIT_KB)" || bad "the shell at its first prompt: '$idle' KB, want at most $LIMIT_KB"
expect "the arenas at the prompt, and the heap behind them" $S '^arenas nodes=[0-9]+/[0-9]+ .* heap=[0-9]+/[0-9]+ peak=[0-9]+ grows=[0-9]+ nomem=0$'
expect "a loop of 300 iterations and a list of 300 numbers in one line (more values than the arena of 256 held before it could grow)" $S '^grown 45150$'
g="$(awk '$0=="grown-arenas"{on=1} on && /^arenas /{print; exit}' $S | sed -n 's/.* grows=\([0-9]*\) .*/\1/p')"
[ -n "$g" ] && [ "$g" -ge 1 ] && ok "... the arenas grew for it ($g times)" || bad "the arenas did not grow (grows='$g')"
[ -n "$trimmed" ] && [ "$trimmed" -le $LIMIT_KB ] && ok "... and at the next prompt the shell is $trimmed KB again: the memory went back to the system" || bad "after the loop the shell is '$trimmed' KB, want at most $LIMIT_KB"
expect "a script of 4 KB (121 lines) is read whole and run to its last line" $S '^big-script-done 119$'
expect "a function that calls itself ten levels deep works" $S '^depth10 10$'
expect "... forty levels deep is refused with an error, not a fault" $S 'recursion too deep'
expect "... and the shell is still there" $S '^still-here$'
expect "a list of 4000 numbers does not fit: \"out of memory\"" $S 'hamsh: runtime error: out of memory'
NPROG=$(ls build/feather-nrf52840/user | grep -cv '\.')
if awk '$0=="after-oom"{on=1} on' $S | grep -Eq "^$NPROG $NPROG [0-9]+\$"; then ok "... and the next line starts programs again (ls /bin | wc)"; else bad "no pipeline after the out-of-memory error"; fi
[ -n "$final" ] && [ "$final" -le $LIMIT_KB ] && ok "... with the shell back at $final KB" || bad "after out of memory the shell is '$final' KB, want at most $LIMIT_KB"
if grep -q "'hamsh' ended" $S; then bad "the shell ended with a fault: $(grep -m1 "'hamsh' ended" $S)"; else ok "the shell never faulted"; fi
expect "sort: 300 lines, the largest first (it had room for 48)" $S '^300$'
expect "... all 300 of them" $S '^ *300 +300 +1092$'
expect "... and 9000 lines, 49 KB, do not fit its 32 KB: \"sort: out of memory\"" $S '^sort: out of memory$'
expect "... after which sort still sorts" $S '^cat$'
expect "'halt 0' ends the run with status 0" $S '^\[hmicro\] exit status 0$'
echo "[shellmem]   $(grep -m1 ' hamsh$' <(awk '/TID KSTACK/{on=1} on' $S) | awk '{print "the shell used " $4 " of its " $5 " bytes of stack"}')"
echo "[shellmem] $fails failures"
exit $fails
