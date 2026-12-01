#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""mkoverflow.py BASE.bin OUT.bin OUT.hex PROGRAM...

The overflow part of the Feather nRF52840 image (docs/update.md, "The
overflow part"): the flash from 0xAD000 (FW_OVF_START) to at most 0xEA000
(FW_WRITE_END), which Adafruit's bootloader 0.2.6 cannot write from a UF2
file and only tools/hmflash.py installs.  It holds a header
(boot/nrf52/fwimage.h, FW_OVF_*) and a second program table for /bin, in
the format of the base image's (scripts/mkromfs.sh): {name address, data
address, size, 0} per program, then the names and the files, each file on
an 8-byte boundary (programs run in place from there).

BASE.bin is the build's hmicro.bin (stage-0 + the base image, made by
scripts/mkfwimage.py): the header names the CRC and the length of that
base image, and the kernel uses the part only under that base.  OUT.bin
holds the bytes from 0xAD000; OUT.hex the same at their addresses.  There
is deliberately no .uf2: bootloader 0.2.6 would drop every block of it
without a word.
"""
import os
import struct
import sys
import zlib

S0_SIZE, HDR_OFF, HDR_MAGIC = 0x2000, 0x100, 0x57464D48
OVF_START = 0xAD000                # FW_OVF_START = FW_BASE_END
WRITE_END = 0xEA000                # FW_WRITE_END: nothing at or above is written
OVF_MAGIC, OVF_VERSION = 0x564F4D48, 1
W_CRC = 3
OVF_WORDS = 8
MAX_PROGS = 64


def ovf_crc(data):
    """CRC-32 of the part without its CRC word."""
    at = 4 * W_CRC
    return zlib.crc32(data[at + 4:], zlib.crc32(data[:at])) & 0xFFFFFFFF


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


def build(base_crc, base_len, progs):
    """progs: [(name, bytes)].  Returns the part's bytes."""
    if len(progs) > MAX_PROGS:
        sys.exit(f"mkoverflow: {len(progs)} programs, at most {MAX_PROGS}")
    table = 4 * OVF_WORDS
    out = bytearray(table + 16 * len(progs))
    entries = []
    for name, data in progs:
        n = name.encode() + b'\0'
        name_at = len(out)
        out += n
        while len(out) % 8:
            out.append(0)
        data_at = len(out)
        out += data
        entries.append((OVF_START + name_at, OVF_START + data_at, len(data), 0))
    while len(out) % 8:
        out.append(0)
    for i, e in enumerate(entries):
        struct.pack_into('<4I', out, table + 16 * i, *e)
    struct.pack_into('<8I', out, 0, OVF_MAGIC, OVF_VERSION, len(out), 0, base_crc, base_len, table, len(progs))
    struct.pack_into('<I', out, 4 * W_CRC, ovf_crc(out))
    return out


def main():
    a = sys.argv[1:]
    if len(a) < 4:
        sys.exit(__doc__)
    base = open(a[0], 'rb').read()
    magic, _, base_len, base_crc = struct.unpack_from('<4I', base, S0_SIZE + HDR_OFF)
    if magic != HDR_MAGIC or len(base) != S0_SIZE + base_len:
        sys.exit("mkoverflow: %s is not stage-0 + a base image with its table (scripts/mkfwimage.py's output)" % a[0])
    progs = [(os.path.basename(p), open(p, 'rb').read()) for p in a[3:]]
    out = build(base_crc, base_len, progs)
    if OVF_START + len(out) > WRITE_END:
        sys.exit(f"mkoverflow: the overflow part would end at 0x{OVF_START + len(out):x}, above 0x{WRITE_END:x} (the Arduino data area)")
    open(a[1], 'wb').write(out)
    write_hex(a[2], OVF_START, out)
    print(f"mkoverflow: {len(progs)} programs, {sum(len(d) for _, d in progs)} bytes of files; part 0x{OVF_START:x}..0x{OVF_START + len(out):x} "
          f"({len(out)} of {WRITE_END - OVF_START} bytes), CRC {ovf_crc(out):08x}, for base CRC {base_crc:08x} length {base_len}")


if __name__ == '__main__':
    main()
