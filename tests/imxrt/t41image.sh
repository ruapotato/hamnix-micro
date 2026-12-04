#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Sourced by tests/imxrt/t41mem.sh and kitsys.sh: t41_image builds a QEMU
# mps2-an500 system image with the Teensy 4.1's memory (its kernel heap and
# 704 KB program arena, its kernel table sizes, /bin run in place from a
# ROM table on a 128 KB boundary), as $B/hmicro.elf.  Uses, from the caller:
#   B, T (build/teensy41), AC, CPU     directories and the compiler
#   PROGS                              programs of $T/user/ for /bin
#   T41_TAG                            the prefix of the lines it prints
#   T41_SWAPS                          more PATH=REPLACEMENT pairs for mkroot.sh
#   T41_OBJS                           more objects to link
#   T41_BOARD_EXTRA                    (optional) a Python script run on the
#                                      board file after the in-place window
#                                      is put in (its path the argument)
#   T41_PSRAM_MB                       (optional) PSRAM of this many MB, at
#                                      most 7: a stand-in just below the arena
#                                      (which is at 0x60800000), above the
#                                      kernel heap.  QEMU's an500 has no memory
#                                      at the Teensy's 0x70000000.  It is given
#                                      to the kernel as boards/teensy41/board.ad
#                                      does after its PSRAM test (mm/slab.ad
#                                      kmem_add_ext): 7 MB give the arena the
#                                      6 MB 8 MB of PSRAM give, and files 1 MB
t41_image() {
    heap=$(( 0x$(llvm-nm $T/hmicro.elf | awk '$3=="__heap_end"{print $1}') - 0x$(llvm-nm $T/hmicro.elf | awk '$3=="__heap_start"{print $1}') ))
    arena=$(( 0x$(llvm-nm $T/hmicro.elf | awk '$3=="__prog_end"{print $1}') - 0x$(llvm-nm $T/hmicro.elf | awk '$3=="__prog_start"{print $1}') ))
    echo "[$T41_TAG] Teensy kernel heap $heap bytes, program arena $arena bytes"
    # (The QEMU board's emulated display stays off in this image: its
    # board_display_start refuses with a heap as small as the Teensy's.)
    # The QEMU board with the Teensy's in-place window: its four board_xip /
    # board_mpu_xip functions replaced by the Teensy's (boards/teensy41/board.ad).
    python3 -I - boards/mps2_an500/board.ad boards/teensy41/board.ad $B/board_xip.ad "${T41_PSRAM_MB:-0}" <<'PY' || return 1
import sys, re
q, t, out = (open(sys.argv[1]).read(), open(sys.argv[2]).read(), sys.argv[3])
mb = int(sys.argv[4])
assert 0 <= mb <= 7
if mb:
    old = 'def board_late_init():\n    return\n'
    assert old in q
    q = q.replace(old, 'def board_late_init():\n    kmem_add_ext(0x60800000 - %d * 0x100000, 0x60800000)     # tests/imxrt/t41image.sh: the PSRAM stand-in\n' % mb)
    q = q.replace('from kernel.cpu import mmio_read32, mmio_write32\n', 'from kernel.cpu import mmio_read32, mmio_write32\nfrom mm.slab import kmem_add_ext\n', 1)
def fn(src, name):
    m = re.search(r'^def ' + name + r'\(.*?(?=^\S)', src, re.S | re.M)
    return m.group(0)
for name in ('board_mpu_xip_rbar', 'board_mpu_xip_rasr', 'board_xip_lo', 'board_xip_hi'):
    q = q.replace(fn(q, name), '')
add = fn(t, 'board_xip_lo') + fn(t, 'board_xip_hi') + fn(t, '_xip_size') + fn(t, 'board_mpu_xip_rbar') + fn(t, 'board_mpu_xip_rasr')
q = q.replace('BOARD_TAG: Ptr[uint8] = "qemu-mps2"', 'BOARD_TAG: Ptr[uint8] = "teensy41"     # tests/imxrt/t41image.sh: it runs the Teensy\'s programs')
q = q + '\n\n# tests/imxrt/t41mem.sh: the Teensy\'s in-place window\nextern def __romfs_start()\nextern def __romfs_end()\n\n\n' + add
open(out, 'w').write(q)
PY
    if [ -n "${T41_BOARD_EXTRA:-}" ]; then python3 -I "$T41_BOARD_EXTRA" $B/board_xip.ad || return 1; fi
    bash scripts/mkroot.sh $B/root mps2_an500 boards/mps2_an500/config.ad=boards/teensy41/config.ad boards/mps2_an500/board.ad=$B/board_xip.ad $T41_SWAPS || return 1
    (cd $B/root && "$AC" --backend=llvm --target=thumbv7em-none-eabihf init/main.ad "$(pwd)/../hmicro.ll") > $B/compile.log 2>&1 || { cat $B/compile.log; return 1; }
    clang $CPU -O2 -ffreestanding -fno-pic -ffunction-sections -fdata-sections -Wno-override-module -c $B/hmicro.ll -o $B/hmicro.o || return 1
    bash scripts/mkromfs.sh $B/romfs.S $(for p in $PROGS; do echo $T/user/$p; done) || return 1
    clang $CPU -ffreestanding -c $B/romfs.S -o $B/romfs.o || return 1
    python3 - boards/mps2_an500/link.ld $B/link.ld $heap $arena "${T41_PSRAM_MB:-0}" <<'PY'
import sys
src, dst, heap, arena, psmb = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
s = open(src).read()
old = '''    __heap_start = ALIGN(__xbss_end, 16);
    __prog_end = __user_start;
    __prog_start = __prog_end - __prog_size;
    __heap_end = __prog_start;'''
assert old in s
s = s.replace(old, '''    /* tests/imxrt/t41mem.sh: the Teensy 4.1's kernel heap and program arena */
    __heap_start = ALIGN(__xbss_end, 16);
    __heap_end = __heap_start + %d;
    __prog_start = 0x60800000;
    __prog_end = __prog_start + %d;
    ASSERT(__heap_end <= __prog_start - %d * 0x100000, "the heap overlaps the PSRAM stand-in or the arena")''' % (heap // 16 * 16, arena, psmb))
old = """        *(.text .text.*)
        *(.rodata .rodata.*)
        . = ALIGN(8);
        __text_end = .;
    } > CODE
"""
assert old in s
s = s.replace(old, """        *(.text .text.*)
        *(EXCLUDE_FILE(*romfs.o) .rodata EXCLUDE_FILE(*romfs.o) .rodata.*)
        . = ALIGN(8);
        __text_end = .;
    } > CODE

    /* tests/imxrt/t41mem.sh: /bin on a 128 KB boundary, run in place */
    .romfs ALIGN(0x20000) :
    {
        __romfs_start = .;
        KEEP(*romfs.o(.rodata .rodata.*))
        . = ALIGN(8);
        __romfs_end = .;
    } > CODE
""")
open(dst, 'w').write(s)
PY
    ld.lld -T $B/link.ld --gc-sections -nostdlib -static -o $B/hmicro.elf build/startup.o build/aeabi.o build/cpu.o build/switch.o build/c/font8x8.o build/c/sht4x_i2c.o build/c/sensirion_i2c.o build/c/sensirion_common.o build/c/libc.o $T41_OBJS $B/romfs.o $B/hmicro.o || return 1
    llvm-nm $B/hmicro.elf | awk -v tag="$T41_TAG" '$3 ~ /^__(heap|prog)_(start|end)$/ {print "[" tag "]   " $3 " = 0x" $1}'
}
