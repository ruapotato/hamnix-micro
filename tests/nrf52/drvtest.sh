#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Build and run the nRF52 driver test image (tests/nrf52/drvtest_main.ad):
# soc/nrf52/rtc.ad and uarte.ad against register models whose clock runs
# while the driver computes, in QEMU mps2-an500.  Needs the QEMU objects of
# `make` (build/startup.o ...; `make test-nrf52` builds them).
#
#   drvtest.sh                 the drivers as they are: every check must pass
#   drvtest.sh REV NAME REGEX  soc/nrf52/rtc.ad as of git revision REV instead
#                              (a version with a known fault): succeeds when
#                              a check matching REGEX FAILS, i.e. when the
#                              test would have caught that fault.  NAME
#                              labels the build directory.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
REV="${1:-}"; NAME="${2:-drv}"; RE="${3:-.}"
B=build/nrf52/$NAME; mkdir -p $B
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
for o in startup aeabi; do [ -f build/$o.o ] || { echo "FAIL: build/$o.o missing (run make first)"; exit 1; }; done
RTC=soc/nrf52/rtc.ad
if [ -n "$REV" ]; then
    git show "$REV:soc/nrf52/rtc.ad" > $B/rtc_old.ad || { echo "FAIL: no soc/nrf52/rtc.ad at $REV"; exit 1; }
    RTC=$B/rtc_old.ad
fi
bash scripts/mkroot.sh $B/root mps2_an500 kernel/cpu.ad=tests/nrf52/models/cpu.ad soc/nrf52/delay.ad=tests/nrf52/models/delay.ad soc/nrf52/rtc.ad=$RTC || exit 1
(cd $B/root && "$AC" --backend=llvm --target=thumbv7em-none-eabihf tests/nrf52/drvtest_main.ad "$(pwd)/../drvtest.ll") > $B/compile.log 2>&1 || { cat $B/compile.log; exit 1; }
clang $CPU -O2 -ffreestanding -fno-pic -ffunction-sections -fdata-sections -Wno-override-module -c $B/drvtest.ll -o $B/drvtest.o || exit 1
ld.lld -T boards/mps2_an500/link.ld --gc-sections -nostdlib -static -o $B/drvtest.elf build/startup.o build/aeabi.o $B/drvtest.o || exit 1
timeout 300 qemu-system-arm -M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -kernel $B/drvtest.elf </dev/null > $B/drvtest.out 2>&1
tr -d '\r' < $B/drvtest.out > $B/drvtest.txt
want=57      # PASS lines of a full run (loops repeat some check() lines, so the source cannot be counted)
npass="$(grep -c '^PASS ' $B/drvtest.txt)"; nfail="$(grep -c '^FAIL ' $B/drvtest.txt)"
st="$(sed -n 's/^\[hmicro\] exit status \([0-9]*\)$/\1/p' $B/drvtest.txt | tail -1)"
if [ -n "$REV" ]; then
    grep '^FAIL ' $B/drvtest.txt | head -8
    grep '^FAIL ' $B/drvtest.txt | grep -Eq -- "$RE" && { echo "ok: the test fails on soc/nrf52/rtc.ad of $REV ($nfail checks, among them /$RE/): it would have caught that fault"; exit 0; }
    echo "FAIL: no failed check matching /$RE/ on soc/nrf52/rtc.ad of $REV: the test does not catch that fault"; exit 1
fi
cat $B/drvtest.txt
rc=0
[ "$nfail" = 0 ] && echo "ok: no FAIL lines" || { echo "FAIL: $nfail checks failed"; rc=1; }
[ "$npass" = "$want" ] && echo "ok: $npass PASS lines, all $want checks ran" || { echo "FAIL: $npass PASS lines, $want expected"; rc=1; }
[ "$st" = 0 ] && echo "ok: exit status 0" || { echo "FAIL: exit status ${st:-none}"; rc=1; }
exit $rc
