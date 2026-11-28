#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# How long does the kernel keep its interrupts masked?  (`make irqoff`)
#
# Builds the QEMU system image (mps2-an500, Cortex-M7, -O2) once more with
# every outermost critical section timed (tests/measure/cpu_irqstat.S in
# place of arch/armv7m/cpu.S, tests/measure/irqstat.ad in place of
# kernel/irqstat.ad), runs a shell session in it under QEMU's instruction
# counter (-icount shift=5: 32 ns of emulated time per instruction, so the
# SysTick counter measures instructions), and prints the table the image
# leaves at `halt`: per call site of cpu_irq_save, the longest section in
# instructions, how many there were, and their mean.
#
# What it measures: `irq = cpu_irq_save() ... cpu_irq_restore(irq)`, the
# only way kernel code masks kernel interrupts (BASEPRI), from the outermost
# save to the restore that unmasks.  The UART receive handler and the tick
# handler run their whole body in such a section, so they are in the table.
# What it does not: time spent in other exception handlers (SVC entry,
# PendSV: fixed, short, assembly), the idle thread's PRIMASK around WFI,
# and a section longer than a tick period is short by whole milliseconds
# ("crossed" counts the sections in which the SysTick counter wrapped).
# Instructions, not time: QEMU has no cycle model.  A Cortex-M4 at 64 MHz
# executes very roughly 40 to 60 of them per microsecond.
# The session is typed in host time while the guest's clock is the
# instruction counter, so two runs differ a little in what they catch.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
B=build/measure/irqoff; mkdir -p $B
QEMU="${QEMU:-qemu-system-arm}"
for f in build/startup.o build/aeabi.o build/switch.o build/romfs.o build/sd.img build/c/font8x8.o build/c/libc.o; do
    [ -f $f ] || { echo "irqoff: $f missing (run make first)"; exit 1; }
done
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
bash scripts/mkroot.sh $B/root mps2_an500 kernel/irqstat.ad=tests/measure/irqstat.ad || exit 1
(cd $B/root && "$AC" --backend=llvm --target=thumbv7em-none-eabihf init/main.ad "$(pwd)/../hmicro.ll") > $B/compile.log 2>&1 || { cat $B/compile.log; exit 1; }
clang $CPU -O2 -ffreestanding -fno-pic -ffunction-sections -fdata-sections -Wno-override-module -c $B/hmicro.ll -o $B/hmicro.o || exit 1
clang $CPU -ffreestanding -Iboards/mps2_an500 -c tests/measure/cpu_irqstat.S -o $B/cpu_irqstat.o || exit 1
ld.lld -T boards/mps2_an500/link.ld --gc-sections -nostdlib -static -o $B/hmicro.elf build/startup.o build/aeabi.o $B/cpu_irqstat.o build/switch.o build/c/font8x8.o build/c/sht4x_i2c.o build/c/sensirion_i2c.o build/c/sensirion_common.o build/c/libc.o build/romfs.o $B/hmicro.o || exit 1

rm -f $B/uart.in; mkfifo $B/uart.in; : > $B/out.raw
timeout 300 "$QEMU" -M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -icount shift=5,sleep=off \
    -device loader,file=build/sd.img,addr=0x20200000 -kernel $B/hmicro.elf <$B/uart.in >$B/out.raw 2>$B/qemu.err &
QPID=$!; exec 9>$B/uart.in
wait_for() { local n="${2:-1}" i=0; while [ "$(grep -acF -- "$1" $B/out.raw 2>/dev/null)" -lt "$n" ]; do i=$((i+1)); [ $i -gt 600 ] && return 1; kill -0 $QPID 2>/dev/null || return 1; sleep 0.1; done; }
say() { printf "$1" >&9; }
e=0
she() { e=$((e+1)); say "$1\\r"; say "echo she-$e-done\\r"; wait_for "she-$e-done" 2 || { echo "irqoff: no answer to command #$e ($1)"; return 1; }; }
if wait_for "hamsh\$ " && wait_for "ed-readline-first"; then
    sleep 0.5
    she 'ls /bin | grep h | head -2 | wc'
    she 'seq 1 20000 > /tmp/a'
    she 'cp /tmp/a /tmp/b'
    she 'cat /tmp/b | wc'
    she 'rm /tmp/a /tmp/b'
    she 'ptest peek 20000000'
    say 'ptest loop\r'; sleep 1; say '\x03'
    she 'echo interrupted $status'
    she 'mkdir /tmp/ex'
    she 'seq 1 3000 > /tmp/ex/big'
    she 'exportfs -s ex /tmp/ex &'
    she 'mount /srv/ex /n/ex'
    she 'cat /n/ex/big | wc'
    she 'cat /n/ex/big > /tmp/c1 &'
    she 'cat /n/ex/big | wc'
    she 'unmount /n/ex'
    she 'rm /srv/ex'
    she 'for i in [1, 2, 3, 4, 5, 6, 7, 8] { sleep 1 & }'
    she 'ps'
    she 'cat /proc/meminfo'
    # a pasted block: 30 command lines in one write
    blk=""; for i in $(seq 1 30); do blk="$blk""echo paste line $i >> /tmp/paste\\r"; done
    say "$blk"
    she 'wc < /tmp/paste'
    she 'sleep 2'
    say 'halt 0\r'
else
    echo "irqoff: the shell never printed its prompt"
fi
wait $QPID; exec 9>&-; rm -f $B/uart.in
tr -d '\r' < $B/out.raw > $B/out.txt
grep -aq '^IRQOFF-END' $B/out.txt || { echo "irqoff: the image printed no table"; tail -5 $B/out.txt; exit 1; }
llvm-nm -n $B/hmicro.elf | awk '$2 ~ /^[tT]$/' > $B/syms.txt
python3 -I - $B/out.txt $B/syms.txt "${1:-25}" <<'PY'
import sys, bisect
out, syms, top = sys.argv[1], sys.argv[2], int(sys.argv[3])
S = sorted((int(l.split()[0], 16), l.split()[2]) for l in open(syms) if len(l.split()) == 3)
addrs = [a for a, _ in S]
def name(a):
    if a >= 0xF0000000:
        return "(a tail call: the handler's return)"
    i = bisect.bisect_right(addrs, a) - 1
    return "%s+%d" % (S[i][1], a - S[i][0]) if i >= 0 else hex(a)
rows = []
for l in open(out, errors="replace"):
    f = l.split()
    if len(f) == 12 and f[0] == "IRQOFF":
        site, mx, n, sm, cr, end = int(f[1], 16), int(f[3]), int(f[5]), int(f[7]), int(f[9]), int(f[11], 16)
        rows.append((mx * 5 // 4, n, sm * 5 // 4 // max(n, 1), cr, name(site), name(end)))
    elif f and f[0] == "IRQOFF-END":
        print("[irqoff] %s call sites recorded, %s sections not recorded (table full)" % (f[2], f[4]))
rows.sort(reverse=True)
tot = sum(r[1] for r in rows)
print("[irqoff] %d critical sections in the session; the %d call sites with the longest one:" % (tot, min(top, len(rows))))
print("[irqoff]   %8s %9s %6s %7s  %-44s %s" % ("longest", "sections", "mean", "crossed", "opened in (cpu_irq_save's caller)", "the longest was closed in"))
for r in rows[:top]:
    print("[irqoff]   %8d %9d %6d %7d  %-44s %s" % r)
print("[irqoff] (instructions, at 32 ns of emulated time each; 'crossed': sections in which a tick period ended)")
PY
