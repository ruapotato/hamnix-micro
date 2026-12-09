#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Teensy 4.1's software in the Teensy's memory, in QEMU.
#
# Builds a QEMU mps2-an500 system image whose /bin holds the programs of
# build/teensy41/user/ -- the same files that go into the Teensy image, its
# sizes and --llvm-optsize included -- and whose kernel has the Teensy's
# table sizes (boards/teensy41/config.ad), linked with:
#   * a kernel heap of exactly the Teensy's (__heap_end - __heap_start of
#     build/teensy41/hmicro.elf: what DTCM leaves after data and stacks);
#   * a program arena of exactly the Teensy's 704 KB, 1 MB aligned like its
#     0x20200000, so processes get the same MPU blocks.
# Then types the shell session of `make test` (tests/run_all.sh, part 8) at
# it.  Differences from that session, because of the memory: a script is run
# with `source` as well as with `hamsh FILE`: the programs are RWPI and their
# code runs in place from the ROM table, as on the Teensy (this image's
# /bin is put on a 128 KB boundary in QEMU's code memory and the board's
# in-place window opened over it, as boards/teensy41/board.ad does), so a
# second shell's block (data and stack only) fits beside the first.
# What this does NOT emulate: the Teensy's clocks and peripherals, cache and
# bus timing, and the kernel's static data living in 256 KB of DTCM (the
# sizes are the same; QEMU's RAM is larger).
#
# Programs from the card (both runs): the card is build/sd.img with a /bin
# holding the Teensy's seq (not in this image's /bin: found by PATH), the
# QEMU board's seq (built for another board: refused) and a text file
# (not a program: refused); a program copied to the card and to /tmp runs.
#
# T41_PSRAM_MB=7: the same session with 7 MB of PSRAM (the stand-in of
# tests/imxrt/t41image.sh: the 6 MB of program memory 8 MB give) and more checks: /proc/meminfo and free show it,
# a program that may grow to 256 KB (sort) is placed in it, the shell is not
# (FASTMEM), a second shell goes there when on-chip RAM has no slot for it.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
T=build/teensy41
PS="${T41_PSRAM_MB:-0}"
B=build/imxrt/t41mem; [ "$PS" != 0 ] && B=build/imxrt/t41mem-psram
mkdir -p $B
QEMU="${QEMU:-qemu-system-arm}"
fails=0
ok()  { echo "[t41mem] ok: $1"; }
bad() { echo "[t41mem] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
for f in $T/hmicro.elf $T/user/hamsh build/startup.o build/sd.img; do [ -f $f ] || { echo "FAIL: $f missing (make; make BOARD=teensy41)"; exit 1; }; done
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
T41_TAG=t41mem; T41_SWAPS=""; T41_OBJS=""; [ "$PS" != 0 ] && T41_TAG=t41mem-psram
PROGS="hello ptest halt echo cat ls cp rm mkdir wc head grep ps hamsh uptime uname cmp sort sleep free"
. tests/imxrt/t41image.sh
t41_image || exit 1

# the card: build/sd.img and a /bin of programs to run from it
cp build/sd.img $B/card.img && mmd -i $B/card.img ::bin && mcopy -i $B/card.img $T/user/seq ::bin/seq \
    && mcopy -i $B/card.img build/user/seq ::bin/qseq && mcopy -i $B/card.img tests/sd/readme.txt ::bin/junk || exit 1
# Guest time, not the host's (as tests/imxrt/kitsys.sh, which says how):
# the checks below that read the board's clock (50 ms slept reads 45 to
# 90 ms, a sleep of 0.3 s is a wait of 295 to 309 ms in /proc/prof) then
# measure the kernel, not how late a busy PC ran the emulator's timers.
QFLAGS="-M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -icount shift=0,sleep=on"
rm -f $B/uart.in; mkfifo $B/uart.in; : > $B/shell.out
timeout 400 "$QEMU" $QFLAGS -device loader,file=$B/card.img,addr=0x20200000 -kernel $B/hmicro.elf <$B/uart.in >$B/shell.out 2>$B/shell.err &
QPID=$!; exec 9>$B/uart.in
wait_for() { local n="${2:-1}" i=0; while [ "$(grep -cF -- "$1" $B/shell.out 2>/dev/null)" -lt "$n" ]; do i=$((i+1)); [ $i -gt 600 ] && return 1; kill -0 $QPID 2>/dev/null || return 1; sleep 0.1; done; }
say() { printf "$1" >&9; }
m=0
sh() { m=$((m+1)); say "$1\\r"; say 'wc < /dev/null\r'; wait_for "0 0 0" $m || { bad "no answer to command #$m ($1)"; return 1; }; }
shn() { say "$1\\r"; }
if wait_for "hamsh\$ " && wait_for "ed-readline-first"; then
    sh 'echo hello from hamsh'
    sh 'ls /bin'
    sh 'ls /bin | wc'
    sh 'ls /bin | grep ha'
    sh 'ls /bin | grep h | head -2 | wc'
    sh 'echo builtin in a pipeline | wc'
    sh 'echo first line > /tmp/note'
    sh 'echo second line >> /tmp/note'
    sh 'cat /tmp/note'
    sh 'wc < /tmp/note'
    sh 'cat /tmp/note | grep second > /tmp/found'
    sh 'cat /tmp/found'
    sh 'cp /tmp/note /tmp/copy'
    sh 'mkdir /tmp/dir'
    sh 'ls /tmp'
    sh 'rm /tmp/note'
    sh 'head -1 < /tmp/copy'
    shn '/bin/hello with two'
    sh 'echo status was $status'
    sh 'cat /bin/hello | wc'
    sh 'no-such-command'
    shn 'ptest peek 20000000'
    sh 'echo after the fault $status'
    shn 'ptest loop'; sleep 1; say '\x03'
    sh 'echo interrupted $status'
    sh 'ls /sd'
    sh 'cat /sd/README.TXT'
    sh 'cp /sd/PATTERN.BIN /tmp/pattern'
    sh 'cat /tmp/pattern | wc'
    sh 'cp /tmp/pattern /sd/BACK.BIN'
    sh 'cat /sd/BACK.BIN | wc'
    sh 'rm /sd/BACK.BIN'
    sh "echo 'echo script started' > /tmp/s.hsh"
    sh "echo 'ls /bin | wc > /tmp/count' >> /tmp/s.hsh"
    sh "echo 'cat /tmp/count' >> /tmp/s.hsh"
    sh "echo 'n = 6 * 7' >> /tmp/s.hsh"
    sh "echo 'for w in [\"alpha\", \"beta\"] { echo script word \$w }' >> /tmp/s.hsh"
    sh "echo 'if n == 42 { echo script n is \$n }' >> /tmp/s.hsh"
    sh "echo 'echo script piped | wc' >> /tmp/s.hsh"
    sh 'source /tmp/s.hsh'
    sh 'cp /tmp/s.hsh /tmp/s2.hsh'
    sh "echo 'cat /proc/blocks' >> /tmp/s2.hsh"
    sh "echo 'exit 5' >> /tmp/s2.hsh"
    shn 'hamsh /tmp/s2.hsh'
    sh 'echo second shell status $status'
    sh 'for i in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] { echo loop $i | wc }'
    sh 'ls /tmp | wc'
    sh 'cat /proc/meminfo'
    sh 'ps'
    # the everyday commands of 2026-12-01
    sh 'uptime'
    sh 'uname -a'
    sh 'which uptime history'
    sh 'echo same start > /tmp/c1 ; echo same > /tmp/c2 ; cmp /tmp/c1 /tmp/c2'
    # programs from the card (docs/handbook.md 5.4)
    sh 'echo path is $PATH'
    sh 'seq 7 9'
    sh 'which seq'
    sh '/sd/bin/qseq 1 2 ; echo foreign status $status'
    sh '/sd/bin/junk ; echo junk status $status'
    sh 'cp /sd/bin/seq /tmp/seq2 ; /tmp/seq2 11 12'
    sh 'cp /bin/uname /sd/bin/myuname ; myuname'
    sh 'rm /sd/bin/myuname /tmp/seq2 /tmp/pattern /tmp/copy'
    # where the memory is: the shell, and sort (may grow to 256 KB), which
    # reads the list itself
    sh 'sort /proc/blocks'
    if [ "$PS" != 0 ]; then
        # a process's second segment with the Teensy's MPU plan (region 10:
        # region 4 is the flash window), on-chip while it is small and there
        # is room, else in PSRAM; a second shell's Python heap that outgrows
        # what on-chip RAM leaves it goes there
        sh 'ptest seg'
        sh "echo 'x = [7] * 300000' > /tmp/big.py ; echo 'print(\"big\", len(x), sum(x))' >> /tmp/big.py ; echo 'cat /proc/blocks' >> /tmp/big.py"
        sh 'hamsh /tmp/big.py'
        sh 'cat /proc/blocks'
        # /proc/prof: samples of a Python loop, named on the PC (tools/prof.py)
        sh "echo 't = 0' > /tmp/spin.py ; echo 'for i in range(300000): t = t + i' >> /tmp/spin.py ; echo 'print(\"spun\", t)' >> /tmp/spin.py"
        sh 'echo start > /proc/prof'
        sh 'hamsh /tmp/spin.py'
        sh 'echo stop > /proc/prof'
        sh 'cat /proc/prof'
        # ... and the waits of 20 ms or more: sleep's 300 ms
        sh 'echo start > /proc/prof ; sleep 0.3 ; echo stop > /proc/prof ; grep wait /proc/prof'
    fi
    # the kernel's clock in microseconds (system call 531): read directly
    # (ptest ticks), and through Python: two readings around a 50 ms sleep
    sh 'ptest ticks'
    sh "echo 'import time' > /tmp/tk.py ; echo 'a = time.ticks_us()' >> /tmp/tk.py ; echo 'time.sleep_ms(50)' >> /tmp/tk.py ; echo 'b = time.ticks_us()' >> /tmp/tk.py ; echo 'c = time.ticks_ms()' >> /tmp/tk.py ; echo 'd = time.ticks_diff(b, a)' >> /tmp/tk.py ; echo 'print(\"slept\", 45000 <= d <= 90000, abs(time.ticks_diff(c * 1000, b)) < 5000)' >> /tmp/tk.py"
    sh 'hamsh /tmp/tk.py'
    sh 'free'
    sh 'cat /proc/meminfo'
    say 'halt 0\r'
else
    bad "the shell never printed its prompt"
fi
wait $QPID; rc=$?; exec 9>&-; rm -f $B/uart.in
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/shell.out > $B/shell.txt
S=$B/shell.txt
sed 's/^/    /' $S
NPROG=$(echo $PROGS | wc -w)
grep -q '^\[hmicro\] exit status 0$' $S && ok "'halt 0' ended the run with status 0" || bad "the run did not end with status 0 (timeout rc $rc)"
expect "hamsh runs as a process (its banner)" $S "^hamsh . Hamnix shell"
expect "a built-in" $S '^hello from hamsh$'
expect "ls /bin" $S '^hamsh$'
expect "ls | wc counts the $NPROG programs" $S "^$NPROG $NPROG [0-9]+\$"
expect "ls | grep" $S '^halt$'
expect "a four-stage pipeline (four children beside the shell)" $S '^2 2 [0-9]+$'
expect "a built-in as the first stage of a pipeline" $S '^1 4 22$'
expect "> and >> to a file, read back" $S '^second line$'
expect "< from a file" $S '^2 4 23$'
expect "cp, mkdir, ls /tmp" $S '^copy$'
expect "head" $S '^first line$'
expect "arguments and exit status of a program" $S '^status was 3$'
expect "a binary file through a pipe" $S "^[0-9]+ [0-9]+ $(stat -c %s $T/user/hello)\$"
expect "unknown command" $S '^hamsh: command not found: no-such-command$'
expect "a faulting program is ended, the shell carries on" $S '^after the fault 139$'
expect "Ctrl-C ends a looping program" $S '^interrupted 130$'
expect "the FAT volume" $S '^PATTERN\.BIN$'
n40k="$(grep -c '^157 627 40000$' $S)"
[ "$n40k" = 2 ] && ok "cp card -> tmpfs -> card, 40000 bytes each way (tmpfs: 10 chunks of the Teensy's 4 KiB)" || bad "40000-byte copies counted $n40k times"
expect "script by source: started" $S '^script started$'
expect "script: for loop" $S '^script word beta$'
expect "script: arithmetic and if" $S '^script n is 42$'
expect "script: built-in into a pipe" $S '^1 2 13$'
expect "a second shell (hamsh FILE) runs a script beside the first and ends with its status" $S '^second shell status 5$'
[ "$(grep -c '^script n is 42$' $S)" = 2 ] && ok "the script ran twice: by source and by a second shell" || bad "the script ran $(grep -c '^script n is 42$' $S) times, expected 2"
shkb="$(awk '$NF=="hamsh" && $5=="proc" {print $6; exit}' $S)"
[ -n "$shkb" ] && [ "$shkb" -lt 256 ] && ok "the shell's block is ${shkb} KB at the prompt (its code is not in it: run in place)" || bad "the shell's block is '${shkb}' KB (expected under 256 with its code in flash)"

expect "uptime" $S '^up [0-9]+ (sec|min), [0-9]+ processes, idle [0-9]+\.[0-9]%$'
expect "uname -a" $S '^Hamnix Micro 0\.[0-9]+ '
expect "which: a program" $S '^/bin/uptime$'
expect "which: a built-in" $S '^history: shell built-in$'
expect "cmp" $S '^/tmp/c1 /tmp/c2 differ: byte 5, line 1$'
n12="$(grep -cE '^1 2 [78]$' $S)"
[ "$n12" = 12 ] && ok "a loop of 12 pipelines, 24 processes one after another (the shell's arenas and collector at the Teensy sizes)" || bad "the loop of 12 pipelines printed $n12 counts"
expect "PATH: /bin, then the card's and the flash's /bin" $S '^path is /bin:/sd/bin:/n/flash/bin$'
expect "a program on the card found by PATH (/sd/bin/seq, not in /bin)" $S '^9$'
expect "which finds it there" $S '^/sd/bin/seq$'
expect "a program built for another board is refused, with the reason" $S '^/sd/bin/qseq: exec: built for qemu-mps2, this is teensy41$'
expect "... status 126" $S '^foreign status 126$'
expect "system call 531 (the kernel's clock in microseconds) read directly: no error, 50 ms slept reads 45-90 ms, readings within the millisecond (ptest ticks)" $S '^ticks: ok$'
expect "time.ticks_us() and ticks_ms() around time.sleep_ms(50): 45-90 ms apart, and they agree" $S '^slept True True$'
expect "a file that is not a program is refused, with the reason" $S '^/sd/bin/junk: exec: not a 32-bit little-endian ELF file$'
expect "... status 126" $S '^junk status 126$'
expect "a program copied from the card to /tmp runs from there (its code loaded into RAM)" $S '^12$'
expect "installed: cp /bin/uname /sd/bin/myuname; myuname" $S '^Hamnix Micro$'
if [ "$PS" != 0 ]; then
    for l in "made, reads as zeros" "a system call takes the segment's bytes" "/proc/self/mem reads it" "/proc/blocks lists it" \
        "grown, contents kept, new bytes zero" "a vfork child shares it, its exec leaves it" "shrunk where it lies" \
        "more than 64 MB refused" "freed" "gone from /proc/blocks"; do
        expect "second segment: $l" $S "^seg: $l\$"
    done
    expect "a second shell's Python heap of over 1 MB runs (in its second segment)" $S '^big 300000 2100000$'
    expect "... which is in PSRAM" $S '^ +[0-9]+ 60[2-7][0-9a-f]{5} +[0-9]+ psram hamsh \(seg\)$'
    expect "/proc/prof lists the waits of 20 ms or more: sleep 0.3, its timer (no wait queue), ended by the time-out" $S '^wait (29[5-9]|30[0-9]) tid [0-9]+ wq 00000000 reason 1$'
    expect "/proc/prof: a Python loop sampled at every tick" $S '^prof samples [1-9][0-9]+ in_handlers [0-9]+ lost 0 running 0$'
    top="$(sed -n '/^prof samples/,/^0 0 0$/p' $S | python3 -I tools/prof.py $B/hmicro.elf $T/user/hamsh.elf 2>&1 | sed -n 3p)"
    [[ "$top" == *"hamsh:lib_py_vm__run" ]] && ok "/proc/prof named on the PC (tools/prof.py): most samples in the engine's dispatch loop ($top)" || bad "/proc/prof: the most samples not in hamsh:lib_py_vm__run: $top"
    expect "psram: /proc/meminfo: 7 MB of PSRAM" $S '^ExtRAM: +7168 kB$'
    expect "psram: 6 MB of it program memory" $S '^ExtArena: +6144 kB$'
    expect "psram: a quarter, in whole MB, for file data (less the heap's own words)" $S '^ExtFileHeap: +102[0-4] kB$'
    expect "psram: free shows the pools" $S '^psram: +6144 +[0-9]+$'
    expect "psram: free: on-chip program memory" $S '^ram: +704 +[0-9]+$'
    expect "psram: sort (may grow to 256 KB) is placed in PSRAM" $S '^ +[0-9]+ 60[2-7][0-9a-f]{5} +[0-9]+ psram sort$'
    expect "psram: cat (small) in on-chip RAM" $S '^ +[0-9]+ 60[89a][0-9a-f]{5} +[0-9]+ ram +cat$'
    expect "psram: the shell in on-chip RAM (FASTMEM), at the arena's start" $S '^ +[0-9]+ 60800000 +[0-9]+ ram +hamsh$'
    expect "psram: a second shell (FASTMEM) in on-chip RAM too, where a 512 KB slot is left" $S '^ +[0-9]+ 60880000 +[0-9]+ ram +hamsh$'
else
    expect "no psram: no Ext lines in /proc/meminfo" $S '^ProgArena: +704 kB$'
    grep -q '^ExtRAM:' $S && bad "no psram: an ExtRAM line" || ok "no psram: /proc/meminfo has no ExtRAM line"
    expect "no psram: sort in on-chip RAM" $S '^ +[0-9]+ 60[89a][0-9a-f]{5} +[0-9]+ ram +sort$'
fi
nmark="$(grep -c '^0 0 0$' $S)"
[ "$nmark" = "$m" ] && ok "all $m commands were answered" || bad "$nmark of $m commands answered"
echo "[t41mem] $fails failures"
exit $fails
