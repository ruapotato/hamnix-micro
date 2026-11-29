#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Build and run the kit test image (tests/imxrt/kittest_main.ad): PSRAM on
# FlexSPI2, the ST7796 panel and its colour console, the CardKB's codes,
# against register models, in QEMU mps2-an500.  Then the panel's final
# picture (the "PIX" lines) is written as build/imxrt/kit/panel.png and its
# text read back from the pixels by matching every 6 x 13 cell against the
# font: an independent check of character -> glyph -> SPI bytes -> panel
# memory.  Needs the QEMU objects of `make` (build/startup.o ...).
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
ld.lld -T boards/mps2_an500/link.ld --gc-sections -nostdlib -static -o $B/kittest.elf build/startup.o build/aeabi.o build/cpu.o build/romfs.o $B/font6x13.o $B/kittest.o || exit 1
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
python3 -I - $B/kittest.txt $B/font6x13.h $B/panel.png <<'PY' || rc=1
import sys, re, zlib, struct
txt, fonth, png = sys.argv[1:4]
rows = [l[4:].strip() for l in open(txt) if l.startswith('PIX ')]
if len(rows) != 320 or any(len(r) != 480 * 4 for r in rows):
    print('FAIL: panel picture: %d rows' % len(rows)); sys.exit(1)
px = [[int(r[i:i + 4], 16) for i in range(0, 1920, 4)] for r in rows]
raw = b''
for row in px:
    raw += b'\0' + b''.join(bytes((((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31)) for v in row)
def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
open(png, 'wb').write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 480, 320, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))
glyphs = {}
for m in re.finditer(r'^\s+\{([^}]*)\},\s+/\* (.*?) \*/', open(fonth).read(), re.M):
    ch = eval(m.group(2))
    glyphs[tuple(int(v, 16) for v in m.group(1).split(','))] = ch
lines = []
for cy in range(24):
    s = ''
    for cx in range(80):
        cell = [px[cy * 13 + r][cx * 6:cx * 6 + 6] for r in range(13)]
        bg = cell[12][5]
        bits = tuple(sum((0x80 >> b) for b in range(6) if cell[r][b] != bg) for r in range(13))
        inv = tuple((~v) & 0xFC for v in bits)
        s += glyphs.get(bits, glyphs.get(inv, '?'))
    lines.append(s.rstrip())
print('[kit] the panel reads:')
for l in lines:
    print('    |' + l)
ok = lines[0] == 'line 08' and lines[-2] == 'line 30' and lines[-1] == ''
print(('ok' if ok else 'FAIL') + ': the text read back from the panel\'s pixels: first row "line 08", last line "line 30", then the empty prompt line (%s)' % png)
sys.exit(0 if ok else 1)
PY
exit $rc
