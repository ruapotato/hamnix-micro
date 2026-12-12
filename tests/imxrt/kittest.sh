#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Build and run the kit test image (tests/imxrt/kittest_main.ad): PSRAM on
# FlexSPI2, the ST7796 panel and its colour console, the CardKB's codes,
# against register models, in QEMU mps2-an500.  Every picture of the panel
# the test takes (dump_panel(tag): "FRAME"/"PIX" lines) is written by
# tests/display/rgb565png.py as build/imxrt/kit/<tag>.png and its text read
# back from the pixels by matching every 6 x 13 cell against the font: an
# independent check of character -> glyph -> SPI bytes -> panel memory.
# (panel.png is the last picture, as before.)  Needs the QEMU objects of `make` (build/startup.o ...).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
B=build/imxrt/kit; mkdir -p $B
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
for o in startup aeabi cpu romfs; do [ -f build/$o.o ] || { echo "FAIL: build/$o.o missing (run make first)"; exit 1; }; done
bash scripts/mkroot.sh $B/root mps2_an500 soc/imxrt/reg.ad=tests/imxrt/models/reg.ad soc/imxrt/delay.ad=tests/imxrt/models/delay.ad || exit 1
(cd $B/root && "$AC" --backend=llvm --target=thumbv7em-none-eabihf tests/imxrt/kittest_main.ad "$(pwd)/../kittest.ll") > $B/compile.log 2>&1 || { cat $B/compile.log; exit 1; }
clang $CPU -O2 -ffreestanding -fno-pic -ffunction-sections -fdata-sections -Wno-override-module -c $B/kittest.ll -o $B/kittest.o || exit 1
python3 -I scripts/bdf2c.py third_party/misc-fixed-6x13/6x13.bdf font6x13 $B/font6x13.h || exit 1
clang $CPU -O2 -ffreestanding -fno-pic -I$B -c drivers/display/font6x13.c -o $B/font6x13.o || exit 1
python3 -I scripts/bdf2c.py third_party/misc-fixed-4x6/4x6.bdf font4x6 $B/font4x6.h || exit 1
clang $CPU -O2 -ffreestanding -fno-pic -I$B -c drivers/display/font4x6.c -o $B/font4x6.o || exit 1
[ -f build/teensy41/c/icons.o ] || { echo "FAIL: build/teensy41/c/icons.o missing (make BOARD=teensy41)"; exit 1; }
ld.lld -T boards/mps2_an500/link.ld --gc-sections -nostdlib -static -o $B/kittest.elf build/startup.o build/aeabi.o build/cpu.o build/romfs.o $B/font6x13.o $B/font4x6.o build/teensy41/c/icons.o $B/kittest.o || exit 1
timeout 600 qemu-system-arm -M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -kernel $B/kittest.elf </dev/null > $B/kittest.out 2>&1
tr -d '\r' < $B/kittest.out > $B/kittest.txt
grep -v '^PIX ' $B/kittest.txt
want="$(grep -cE '^ +check\(' tests/imxrt/kittest_main.ad)"
npass="$(grep -c '^PASS ' $B/kittest.txt)"; nfail="$(grep -c '^FAIL ' $B/kittest.txt)"
st="$(sed -n 's/^\[hmicro\] exit status \([0-9]*\)$/\1/p' $B/kittest.txt | tail -1)"
rc=0
[ "$nfail" = 0 ] && echo "ok: no FAIL lines" || { echo "FAIL: $nfail checks failed"; rc=1; }
[ "$npass" = "$want" ] && echo "ok: $npass PASS lines, all $want checks ran" || { echo "FAIL: $npass PASS lines, $want checks in the source"; rc=1; }
[ "$st" = 0 ] && echo "ok: exit status 0" || { echo "FAIL: exit status ${st:-none}"; rc=1; }
rm -f $B/*.png
python3 -I tests/display/rgb565png.py $B/kittest.txt $B --font $B/font6x13.h > $B/frames.txt || { cat $B/frames.txt; rc=1; }
grep '^frame \|^FAIL' $B/frames.txt
sed -n '/^text console:/,/^text \|^frame /p' $B/frames.txt | sed -n '2,6p'
cp $B/scrolled.png $B/panel.png 2>/dev/null
mapfile -t L < <(sed -n '/^text scrolled:/,$p' $B/frames.txt | sed -n '2,$p' | sed 's/^    |//')
[ "${#L[@]}" = 24 ] && [ "${L[0]}" = "line 08" ] && [ "${L[22]}" = "line 30" ] && [ -z "${L[23]}" ] \
    && echo "ok: the text read back from the panel's pixels: first row \"line 08\", last line \"line 30\", then the empty prompt line ($B/scrolled.png)" \
    || { echo "FAIL: the scrolled frame reads: ${L[0]:-} / ${L[22]:-} / ${L[23]:-} (${#L[@]} rows)"; rc=1; }
mapfile -t C < <(sed -n '/^text console:/,/^frame /p' $B/frames.txt | sed -n '2,5p' | sed 's/^    |//')
[ "${C[0]:-}" = "hamsh\$ cat /proc/version" ] && [ "${C[2]:-}" = "green inverse bright red" ] && [ "${C[3]:-}" = "hamsh\$" ] \
    && echo "ok: the coloured console frame reads back the same lines ($B/console.png)" \
    || { echo "FAIL: the console frame reads: ${C[*]:-}"; rc=1; }
mapfile -t D < <(sed -n '/^text draw:/,/^frame /p' $B/frames.txt | sed -n '2,25p' | sed 's/^    |//')
[[ "${D[10]:-}" == *"Hello from /dev/draw"* ]] \
    && echo "ok: the /dev/draw frame: the glyphs op reads back from its pixels ($B/draw.png)" \
    || { echo "FAIL: the draw frame's row 10 reads '${D[10]:-}'"; rc=1; }
exit $rc
