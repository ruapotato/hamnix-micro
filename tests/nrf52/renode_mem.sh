#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Out of memory on the Feather nRF52840 image, in Renode (started as
# tests/nrf52/renode_session.sh starts it; tests/nrf52/mem_session.txt is
# typed at it):
#   * / is filled until the kernel refuses (files keep their data in the
#     kernel heap, less a reserve: mm/slab.ad); a command still starts, rm
#     gives the memory back;
#   * more background jobs than fit are refused one by one, and when they
#     have ended commands start again;
#   * two pipelines read one file through one 9P mount at the same moment:
#     the shell, exportfs and four more processes, which milestone 6 could
#     not hold (no kernel heap for their stacks).
# EMULATOR ONLY: the sizes are the real image's, the timing is not.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E=build/feather-nrf52840/hmicro.elf
B=build/nrf52/renode-mem; mkdir -p $B
fails=0
ok()  { echo "[renode-mem] ok: $1"; }
bad() { echo "[renode-mem] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
[ -x "$RENODE" ] || { echo "[renode-mem] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode-mem] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
PORT=$(( 20000 + RANDOM % 20000 ))
bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT tests/nrf52/mem_session.txt $B/console.raw 2> $B/driver.log
drc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
cat $B/driver.log
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console.raw | grep -v '^\[hamsh:stage' > $B/console.txt
M=$B/console.txt
grep -v '^she-[0-9]*-done$\|^$' $M | sed 's/^/    /'
[ "$drc" = 0 ] && ok "every command was answered: no hang" || bad "$drc waits failed (driver.log)"
NPROG=$(ls build/feather-nrf52840/user | grep -cv '\.')
after() { awk -v m="$1" -v n="${3:-1}" '$0==m{f=1; next} f&&n>0{print; n--}' $M | grep -Eq -- "$2"; }   # after <mark line> <regex> [lines]
val() { awk -v m="$1" -v k="$2" '$0==m{f=1} f&&$1==k{print $2; exit}' $M; }                              # val <mark line> <label:>
rsv="$(awk '/^KernelReserve:/{print $2; exit}' $M)"
expect "/proc/meminfo: the kernel heap's largest free block, the file data, the reserve ($rsv kB)" $M '^KernelReserve: +[1-9][0-9]* kB$'
expect "a copy into a full / is refused, and cp says so" $M '^cp: short write to /tmp/[b-g]$'
expect "... and the kernel tells the writer on its descriptor 2 (ENOSPC)" $M '^cp: write: no space left'
expect "... so a program that ignores what write returns (seq) does not fail silently" $M '^seq: write: no space left'
fd="$(val mem-full FileData:)"; blk="$(val mem-full KernelHeapBlock:)"; fr="$(val mem-full KernelHeapFree:)"
echo "[renode-mem]   with / full: file data $fd kB; kernel heap free $fr kB, its largest block $blk kB, while cat runs"
[ -n "$fd" ] && [ "$fd" -ge 16 ] && ok "/ took what the heap had beyond the reserve ($fd kB of file data)" || bad "file data after the fill: '$fd' kB"
after mem-full '^FileDataRefused: +[1-9]' 20 && ok "/proc/meminfo counts the refused allocations" || bad "no FileDataRefused count after the fill"
after still-starts '^1500 1500 6393$' 3 && ok "with / full a program still starts (the reserve): wc < /tmp/a" || bad "wc did not run with / full"
after refilled '^500 500 1892$' 3 && ok "rm gives the memory back: the file that was refused is written" || bad "after rm the file was not written"
nref="$(grep -cE '^hamsh: cannot start: sleep$|^exec: OUT OF MEMORY \(ENOMEM\) loading /bin/sleep' $M)"; njob="$(grep -cE '^\[[0-9]+\] [0-9]+$' $M)"
nreal=$(( njob - 1 - $(grep -c '^exec: OUT OF MEMORY (ENOMEM) loading /bin/sleep' $M) ))     # less exportfs's line, less jobs whose exec found no program memory
[ "$nref" -ge 1 ] && [ "$nreal" -ge 3 ] && ok "14 background jobs at once: $nreal run, $nref refused with a message (no kernel stack, or no program memory)" || bad "background jobs: $nreal run, $nref refused"
after after-bomb "^$NPROG $NPROG [0-9]+\$" 20 && ok "when the jobs have ended a pipeline starts again (an ended job's kernel stack is freed before the shell collects it)" || bad "no pipeline after the burst of jobs"
n2="$(grep -c '^1500 1500 6393$' $M)"
[ "$n2" = 3 ] && ok "9P: two pipelines read one 6.4 KB file through one mount at the same moment (shell, exportfs, four more processes)" || bad "9P: the two readers printed $((n2 - 1)) of 2 counts"
grep -q 'ended:' $M && bad "a fault was reported during the session" || ok "no fault was reported"
expect "'halt 0' ends the run with status 0" $M '^\[hmicro\] exit status 0$'
grep '^handler stack\|^kernel stack of a process\|^the most user\|^memory:' $M | sed 's/^/[renode-mem]   /'
echo "[renode-mem] $fails failures"
exit $fails
