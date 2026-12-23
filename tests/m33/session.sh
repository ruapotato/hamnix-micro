#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The shell session of `make test-m33` (tests/m33/run_all.sh): the system image
# of BOARD=qemu-m33 (QEMU mps2-an505, Cortex-M33) in its 512 KB of RAM, typed
# into the console as tests/run_all.sh section 8 does on the 16 MB boards.
# That session itself needs more memory than this (its files in / alone fill
# a 143 KB kernel heap); this one does what an RP2350-sized system should do:
# programs from /bin run in place, pipelines, a second shell, the card,
# Python with software float64, and the PMSAv8 MPU keeping every process to
# its own block and piece.  Emulator only.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/qemu-m33
QEMU="${QEMU:-qemu-system-arm}"
fails=0
ok()  { echo "[m33-session] ok: $1"; }
bad() { echo "[m33-session] FAIL: $1"; fails=$((fails+1)); }
S=$B/m33-session.txt
L=$B/m33-session.out
rm -f $B/m33.in; mkfifo $B/m33.in
: > $L
setpriv --pdeathsig TERM timeout 300 "$QEMU" -M mps2-an505 -nographic -monitor none -serial stdio -no-reboot \
    -device loader,file=$B/sd.img,addr=0x38200000 -kernel $B/hmicro.elf < $B/m33.in > $L 2> $L.err &
QPID=$!
exec 9> $B/m33.in
wait_for() {  # wait_for <fixed string> [occurrences]  (up to 60 s)
    local n="${2:-1}" i=0
    while [ "$(grep -cF -- "$1" "$L" 2>/dev/null)" -lt "$n" ]; do
        i=$((i+1)); [ $i -gt 600 ] && return 1
        kill -0 $QPID 2>/dev/null || return 1
        sleep 0.1
    done
}
say() { printf "$1" >&9; }
m=0
sh() {  # one command line, then the marker command; wait for the marker
    m=$((m+1))
    say "$1\\r"; say 'wc < /dev/null\r'
    wait_for "0 0 0" $m || { bad "no answer to command #$m ($1)"; return 1; }
}
if wait_for 'hamsh$ ' && wait_for "ed-readline-first"; then
    sh 'echo hello from the m33'
    sh 'uname -a'
    sh 'ls /bin | wc -l'
    sh 'ls /bin | grep ha | wc -l'
    sh 'echo first line > /tmp/note ; echo second line >> /tmp/note ; cat /tmp/note'
    sh 'wc /tmp/note'
    sh 'sort -r /tmp/note | head -1 | tr a-z A-Z'
    sh 'cut -c1-4 /tmp/note | uniq -c | grep -c sec'
    sh 'cat /tmp/note | grep second | wc -c'
    sh 'hamsh -c "echo from a second shell"'
    sh 'hamsh -c "print(1.5 * 3, 2 ** 40, 7 / 2)"'
    sh 'cat /sd/README.TXT | head -1'
    sh '/sd/DOCS/HELLO card ; echo card status $status'
    # memory: the budget as the kernel reports it, and where the shell is
    sh 'cat /proc/meminfo'
    sh 'cat /proc/blocks'
    sh 'cat /proc/stacks'
    # the PMSAv8 MPU, from the shell: a process gets its block and nothing else
    sh 'ptest image ; echo image $status'
    sh 'ptest peek 38000000 ; echo kram $status'
    sh 'ptest peek 10000400 ; echo kcode $status'
    sh 'ptest poke 38001000 ; echo kpoke $status'
    sh 'ptest mem'
    sh 'ptest deep ; echo deep $status'
    sh 'ptest seg'
    sh 'ptest segfree ; echo segfree $status'
    sh 'ptest guard 12000 ; echo guard $status'
    sh 'ptest lowsp ; echo lowsp $status'
    sh 'cat /proc/meminfo | grep -e Failed -e Free'
    say 'halt\r'
else
    bad "the shell never prompted"
fi
wait $QPID; rc=$?
exec 9>&-; rm -f $B/m33.in
tr -d '\r' < $L > $S
cat $S
expect() {  # expect <description> <extended regex>
    if grep -Eq -- "$2" "$S"; then ok "$1"; else bad "$1 (no match for /$2/ in $S)"; fi
}
nprog="$(ls $B/user | grep -cv '\.')"
expect "the banner names the Cortex-M33 and the machine" '^Hamnix Micro .* -- ARM Cortex-M33, QEMU mps2-an505$'
expect "a command" '^hello from the m33$'
expect "uname" '^Hamnix Micro [0-9.]+ QEMU mps2-an505$'
expect "every program of the build is in /bin ($nprog)" "^$nprog\$"
nha="$(ls $B/user | grep -v '\.' | grep -c ha)"
[ "$(grep -c "^$nha\$" $S)" -ge 1 ] && ok "a pipeline of three programs (ls | grep | wc: $nha)" || bad "ls /bin | grep ha | wc -l: $nha not printed"
expect "files in /: written, appended, read" '^second line$'
expect "wc of a file" '^2 4 23 /tmp/note$'
expect "sort | head | tr" '^SECOND LINE$'
expect "cut | uniq | grep" '^1$'
expect "cat | grep | wc" '^12$'
expect "a second shell" '^from a second shell$'
expect "Python in the shell: float64 in software on the single-precision FPU, big integers" '^4\.5 1099511627776 3\.5$'
expect "the card (FAT on the RAM disk)" '^This file was put on the FAT32 image by the build \(mcopy\)\.$'
expect "a program loaded from the card" '^card status 2$'
expect "the program arena is the 288 KB of link.ld" '^ProgArena: +288 kB$'
expect "nothing refused on the way to the prompt" '^ProgArenaFailed: +0$'
expect "the shell's block in the arena" '^ +[0-9]+ 3803[0-9a-f]{4} +[0-9]+ ram +hamsh$'
expect "a program's data, bss, constants and function pointers (code run in place from /bin)" '^image 127$'
expect "a process reading kernel RAM is ended" "process [0-9]+ 'ptest' ended: unprivileged access violation at 0x38000000"
expect "... status 139" '^kram 139$'
expect "a process reading the kernel's code is ended (region 0 is the kernel's while a process runs)" "process [0-9]+ 'ptest' ended: unprivileged access violation at 0x10000400"
expect "... status 139" '^kcode 139$'
expect "a process writing kernel RAM is ended" '^kpoke 139$'
expect "/proc/self/mem: own memory yes, kernel RAM no" '^mem: kernel RAM refused$'
expect "a process running off its stack is ended at its block's bottom" "process [0-9]+ 'ptest' ended: stack overflow at 0x380"
expect "... status 139" '^deep 139$'
for l in "made, reads as zeros" "a system call takes the segment's bytes" "/proc/self/mem reads it" "/proc/blocks lists it" "freed" "gone from /proc/blocks"; do
    expect "the second segment (a piece, MPU region 3): $l" "^seg: $l\$"
done
expect "a freed piece is not the process's any more" '^segfree 139$'
expect "another process reading a process's piece is ended, the piece untouched" '^guard: another process reading the piece was ended \(139\); the piece is as it was$'
expect "... status 0" '^guard 0$'
expect "a process whose stack pointer leaves no room for its context is ended at the next switch" '^lowsp 139$'
expect "the system halts cleanly" '^\[hmicro\] exit status 0$'
grep -q 'FAULT' $S && bad "a fatal fault report in the session" || ok "no fatal fault"
echo "[m33-session] info: $(grep -E '^(KernelHeap|KernelHeapFree|ProgArenaFree|ProgArenaBlock):' $S | head -4 | tr -s ' ' | tr '\n' ';')"
if [ $fails -eq 0 ]; then echo "[m33-session] ALL CHECKS PASSED"; exit 0; fi
echo "[m33-session] $fails CHECK(S) FAILED"; exit 1
