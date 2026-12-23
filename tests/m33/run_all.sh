#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# `make test-m33`: Hamnix Micro on QEMU's Cortex-M33 machine (`-M mps2-an505`,
# BOARD=qemu-m33; docs/boards/qemu-m33.md).  Emulator only.  First static
# checks that the build is what it claims (Armv8-M Mainline code, float64 in
# software, the PMSAv8 MPU file, RWPI programs, the system image inside an
# RP2350's 512 KB), then the kernel tests of tests/run_all.sh (section 5:
# their image has the machine's 16 MB, link.ld) and a shell session of the
# system image in its 512 KB (tests/m33/session.sh; run_all.sh's section 8
# needs more memory than that).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B=build/qemu-m33
fails=0
ok()  { echo "[test-m33] ok: $1"; }
bad() { echo "[test-m33] FAIL: $1"; fails=$((fails+1)); }
echo "[test-m33] === static: the images are Armv8-M Mainline (Cortex-M33) code"
for img in ktest hmicro; do
    cpu="$(llvm-readelf -A $B/$img.o 2>/dev/null | grep -A1 'TagName: CPU_name' | sed -n 's/.*Value: //p')"
    arch="$(llvm-readelf -A $B/$img.o 2>/dev/null | grep -A1 'TagName: CPU_arch$' | sed -n 's/.*Description: //p')"
    [ "$cpu" = cortex-m33 ] && [ "$arch" = "ARM v8-M Mainline" ] && ok "$img.o is built for $cpu ($arch)" || bad "$img.o is built for '$cpu' ('$arch')"
    n="$(grep -cE '\sv(add|sub|mul|div|sqrt|cmp|cvt)[a-z]*\.f64|\svcvt\.[su]32\.f64' $B/$img.lst)"
    [ "$n" = 0 ] && ok "$img: no double-precision FPU instruction (fpv5-sp-d16)" || bad "$img: $n double-precision FPU instructions"
done
n="$(grep -cE '<__aeabi_d(add|mul|div|sub)>:' $B/ktest.lst)"
[ "$n" -ge 3 ] && ok "ktest: float64 arithmetic is linked as software ($n of the __aeabi_d* helpers)" || bad "ktest: software float64 helpers missing"
n="$(llvm-nm $B/user/hamsh.elf | grep -cE ' T __aeabi_d(add|mul|div)$')"
[ "$n" = 3 ] && ok "the shell links software float64 too" || bad "hamsh: $n of 3 software float64 helpers"
cpu="$(llvm-readelf -A $B/user/hamsh.o 2>/dev/null | grep -A1 'TagName: CPU_name' | sed -n 's/.*Value: //p' | head -1)"
[ "$cpu" = cortex-m33 ] && ok "the programs are built for cortex-m33 too" || bad "hamsh is built for '$cpu'"
[ "$(readlink $B/root/kernel/mpu.ad)" = "$(pwd)/kernel/mpu_v8.ad" ] && ok "the kernel is built with the PMSAv8 MPU file (kernel/mpu_v8.ad as kernel/mpu.ad)" || bad "kernel/mpu.ad of this build is $(readlink $B/root/kernel/mpu.ad)"
# RWPI: an ET_EXEC with code at 0 and data at the marker address, no relocations
t="$(llvm-readelf -h $B/user/hamsh.elf | sed -n 's/^ *Type: *\([A-Z]*\).*/\1/p')"
d="$(llvm-readelf -l $B/user/hamsh.elf | awk '$1=="LOAD"{print $3}' | tr '\n' ' ')"
[ "$t" = EXEC ] && [ "$d" = "0x00000000 0x40000000 " ] && ok "programs are RWPI (code at 0, run in place from /bin; data at 0x40000000, r9-relative)" || bad "hamsh: type $t, load addresses '$d'"
# the system image's RAM: an RP2350's 512 KB, everything inside it
sym() { llvm-nm $B/hmicro.elf | awk -v s="$1" '$3==s{print $1}'; }
lo=$((16#$(sym __data_start))); hi=$((16#$(sym __user_end))); ps=$((16#$(sym __prog_start)))
[ $lo -eq $((0x38000000)) ] && [ $((hi - lo)) -eq 524288 ] && ok "hmicro: RAM 0x38000000..0x38080000, 512 KB for the kernel and every program" || bad "hmicro: RAM $(printf %x $lo)..$(printf %x $hi)"
over="$(llvm-readelf -S $B/hmicro.elf | awk '$2 ~ /^\.(data|xbss|bss|stack|fault_stack)$/ {a=strtonum("0x"$4); s=strtonum("0x"$6); if (a < 0x38000000 || a + s > 0x38080000) print $2}')"
[ -z "$over" ] && ok "hmicro: kernel data, stacks and heap ($(( (ps - lo) / 1024 )) KB to the program arena) inside it" || bad "hmicro: sections outside the 512 KB: $over"
echo "[test-m33] info: kernel text $(llvm-size -A $B/hmicro.elf | awk '$1==".text"{print $2}') bytes, /bin $(llvm-size -A $B/hmicro.elf | awk '$1==".romfs"{print $2}') bytes (flash); RAM: .data+.bss $(llvm-size -A $B/hmicro.elf | awk '$1==".data"||$1==".bss"||$1==".xbss"{s+=$2} END{print s}') bytes, program arena $(( (hi - ps) / 1024 )) KB with the shared arena"
HMICRO_B=$B HMICRO_MACHINE=mps2-an505 HMICRO_XP=80 HMICRO_KP=80 HMICRO_SD=0x38200000 HMICRO_ONLY=5 ADDER="${ADDER:-../adder}" bash tests/run_all.sh; rc=$?
[ $rc -eq 0 ] || fails=$((fails+1))
echo "[test-m33] === the shell session in 512 KB (tests/m33/session.sh)"
bash tests/m33/session.sh; rc=$?
[ $rc -eq 0 ] || fails=$((fails+1))
echo
if [ $fails -eq 0 ]; then echo "[test-m33] ALL CHECKS PASSED"; exit 0; fi
echo "[test-m33] $fails CHECK GROUP(S) FAILED"; exit 1
