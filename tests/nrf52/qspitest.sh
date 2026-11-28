#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Build and run the QSPI flash driver test image
# (tests/nrf52/qspitest_main.ad): soc/nrf52/qspi.ad against a register model
# of the peripheral and of the flash chip, in QEMU mps2-an500.  Needs the
# QEMU objects of `make` (build/startup.o ...; `make test-nrf52` builds
# them).  Every check prints PASS or FAIL; the number of PASS lines must be
# the number of check() calls the run makes.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
B=build/nrf52/qspi; mkdir -p $B
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
for o in startup aeabi; do [ -f build/$o.o ] || { echo "FAIL: build/$o.o missing (run make first)"; exit 1; }; done
bash scripts/mkroot.sh $B/root mps2_an500 kernel/cpu.ad=tests/nrf52/models/qspi_cpu.ad soc/nrf52/delay.ad=tests/nrf52/models/delay.ad || exit 1
(cd $B/root && "$AC" --backend=llvm --target=thumbv7em-none-eabihf tests/nrf52/qspitest_main.ad "$(pwd)/../qspitest.ll") > $B/compile.log 2>&1 || { cat $B/compile.log; exit 1; }
clang $CPU -O2 -ffreestanding -fno-pic -ffunction-sections -fdata-sections -Wno-override-module -c $B/qspitest.ll -o $B/qspitest.o || exit 1
ld.lld -T boards/mps2_an500/link.ld --gc-sections -nostdlib -static -o $B/qspitest.elf build/startup.o build/aeabi.o $B/qspitest.o || exit 1
timeout 600 qemu-system-arm -M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -kernel $B/qspitest.elf </dev/null > $B/qspitest.out 2>&1
tr -d '\r' < $B/qspitest.out > $B/qspitest.txt
cat $B/qspitest.txt
want=56      # PASS lines of a full run (test_rw runs three times, so the source cannot be counted)
npass="$(grep -c '^PASS ' $B/qspitest.txt)"; nfail="$(grep -c '^FAIL ' $B/qspitest.txt)"
st="$(sed -n 's/^\[hmicro\] exit status \([0-9]*\)$/\1/p' $B/qspitest.txt | tail -1)"
rc=0
[ "$nfail" = 0 ] && echo "ok: no FAIL lines" || { echo "FAIL: $nfail checks failed"; rc=1; }
[ "$npass" = "$want" ] && echo "ok: $npass PASS lines, all $want checks ran" || { echo "FAIL: $npass PASS lines, $want expected"; rc=1; }
[ "$st" = 0 ] && echo "ok: exit status 0" || { echo "FAIL: exit status ${st:-none}"; rc=1; }
exit $rc
