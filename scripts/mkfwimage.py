#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""mkfwimage.py --app-start ADDR STAGE0.bin MAIN.bin OUT.bin OUT.hex

The nRF52840 flash image of Hamnix Micro with firmware self-update
(docs/update.md): stage-0 (boot/nrf52/, padded with 0xFF to its 8 KB) and
behind it the system image, whose table (boot/nrf52/fwimage.h, FW_HDR_*)
gets its length and its CRC-32 here.  MAIN.bin is `objcopy -O binary
--gap-fill 0xFF` of the kernel's ELF: the unused space between the kernel
and /bin is part of the image and of the CRC, as erased flash.  The two
state words are left as the linker wrote them (0, 0 = confirmed: an image
put on the board through the bootloader's drive starts without a trial).
OUT.bin starts at ADDR; OUT.hex is the same as Intel HEX at its addresses
(every byte, the 0xFF ones too: what the bootloader's drive writes must be
the whole image), and the Makefile makes the .uf2 from that.
"""
import struct
import sys
import zlib

S0_SIZE, S0_OFF, S0_MAGIC = 0x2000, 0x40, 0x30534D48
HDR_OFF, HDR_MAGIC, HDR_VERSION = 0x100, 0x57464D48, 1
W_LEN, W_CRC, W_TRIED, W_CONFIRMED = 2, 3, 4, 5
BASE_END = 0xAD000                 # the base image ends below it (FW_BASE_END: bootloader 0.2.6's UF2 limit)
WRITE_END = 0xEA000                # nothing at or above is ever written (FW_WRITE_END)


def image_crc(main):
    """CRC-32 of the image without its CRC word and its two state words."""
    at = HDR_OFF + 4 * W_CRC
    return zlib.crc32(main[at + 12:], zlib.crc32(main[:at])) & 0xFFFFFFFF


def write_hex(path, base, data):
    def rec(addr, typ, payload):
        r = bytes((len(payload), (addr >> 8) & 255, addr & 255, typ)) + payload
        return ':' + (r + bytes(((-sum(r)) & 255,))).hex().upper() + '\n'
    with open(path, 'w') as f:
        upper = None
        for i in range(0, len(data), 16):
            a = base + i
            if a >> 16 != upper:
                upper = a >> 16
                f.write(rec(0, 4, upper.to_bytes(2, 'big')))
            f.write(rec(a & 0xFFFF, 0, data[i:i + 16]))
        f.write(rec(0, 1, b''))


def main():
    a = sys.argv[1:]
    if len(a) != 6 or a[0] != '--app-start':
        sys.exit(__doc__)
    app = int(a[1], 0)
    s0 = open(a[2], 'rb').read()
    m = bytearray(open(a[3], 'rb').read())
    if len(s0) > S0_SIZE:
        sys.exit(f"mkfwimage: stage-0 is {len(s0)} bytes, more than its {S0_SIZE}")
    w = struct.unpack_from('<11I', s0, S0_OFF)
    if w[0] != S0_MAGIC or w[7] != S0_SIZE or w[8] != BASE_END or w[10] != WRITE_END:
        sys.exit("mkfwimage: no stage-0 table in " + a[2])
    if struct.unpack_from('<I', s0, 0x200 if len(s0) >= 0x204 else 0)[0] == 0x87EEB07C:
        sys.exit("mkfwimage: stage-0 has the bootloader's single-tap magic at +0x200")
    while len(m) % 4:
        m.append(0xFF)
    magic, ver, length, crc, tried, confirmed = struct.unpack_from('<6I', m, HDR_OFF)
    if magic != HDR_MAGIC or ver != HDR_VERSION:
        sys.exit("mkfwimage: no image table at +0x100 of " + a[3])
    if length != len(m):
        sys.exit(f"mkfwimage: the image's table says {length} bytes, the file has {len(m)}")
    if app + S0_SIZE + len(m) > BASE_END:
        sys.exit(f"mkfwimage: the image ends at 0x{app + S0_SIZE + len(m):x}, above 0x{BASE_END:x}")
    struct.pack_into('<I', m, HDR_OFF + 4 * W_CRC, image_crc(m))
    out = s0 + b'\xff' * (S0_SIZE - len(s0)) + bytes(m)
    open(a[4], 'wb').write(out)
    write_hex(a[5], app, out)
    print(f"mkfwimage: stage-0 v{w[1]} {len(s0)} bytes at 0x{app:x} (flasher {w[4]} bytes, runs at 0x{w[5]:x}); "
          f"image 0x{app + S0_SIZE:x}..0x{app + S0_SIZE + len(m):x}, CRC {image_crc(m):08x}, state words {tried:08x} {confirmed:08x}")


main()
