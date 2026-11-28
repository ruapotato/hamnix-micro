#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""norfs.py -- read and build images of Hamnix Micro's flash file system.

    norfs.py ls IMAGE                     the tree, with sizes
    norfs.py cat IMAGE PATH               one file to standard output
    norfs.py extract IMAGE DIR            every file and directory into DIR
    norfs.py check IMAGE                  verify every checksum; sector and
                                          erase statistics
    norfs.py build DIR IMAGE [--size BYTES] [--sector BYTES]
                                          an image holding DIR's files
                                          (default: 2 MiB in 4096-byte
                                          sectors, the Feather's chip)

An image is the raw content of the flash device, byte for byte: what
`hm9p get /dev/flash` fetches from a board, what the emulator's flash model
holds, and what `hm9p put IMAGE /dev/flash` (after "raw on") writes back.

Written from docs/flash.md, not from the kernel's code (fs/norfs.ad): the
tests use it to check that the two agree on the format.  Python standard
library only.
"""
import os
import struct
import sys
import zlib

MAGIC = 0x53464E48                  # "HNFS"
VERSION = 1
SH = 48                             # sector header
RH = 36                             # record header
K_META, K_DATA = 0x4D, 0x44
T_SUPER, T_DIR, T_INLINE, T_BLOCKS = 1, 2, 3, 4
INLINE_MAX = 1024
HOLE = 0xFFFF
NONE = 0xFFFFFFFF


class Bad(Exception):
    pass


def crc(b):
    return zlib.crc32(bytes(b)) & 0xFFFFFFFF


class Sector:
    def __init__(self, img, n, S):
        b = img[n * S:(n + 1) * S]
        self.n = n
        self.b = b
        magic, self.erases, ca = struct.unpack_from("<III", b, 0)
        self.a_ok = magic == MAGIC and ca == crc(b[0:8])
        self.kind = b[12]
        self.seq, self.gcsrc, self.gcseq, cb = struct.unpack_from("<IIII", b, 16)
        self.b_ok = cb == crc(b[12:28])
        self.id, self.idx, self.len, self.dcrc, cc = struct.unpack_from("<IHHII", b, 32)
        self.c_ok = cc == crc(b[32:44]) and self.len <= S - SH
        self.blank = all(x == 0xFF for x in b)


class Record:
    pass


class Image:
    """A parsed image.  self.records: the live records by id; self.problems:
    what a checksum or a pointer says is wrong."""

    def __init__(self, img, S=4096):
        if len(img) % S or len(img) < 8 * S:
            raise Bad("the image is not a whole number of %d-byte sectors (or fewer than 8)" % S)
        self.img, self.S, self.D = img, S, S - SH
        self.n = len(img) // S
        self.sec = [Sector(img, i, S) for i in range(self.n)]
        self.problems = []
        meta = [s for s in self.sec if s.a_ok and s.b_ok and s.kind == K_META]
        if not meta:
            raise Bad("no log sector: not a Hamnix Micro flash file system")
        # a log sector that is the copy of a sector still alive is not valid yet
        alive = {s.n: s.seq for s in meta}
        self.discarded = [s.n for s in meta if s.gcsrc != s.n and alive.get(s.gcsrc) == s.gcseq]
        meta = [s for s in meta if s.n not in self.discarded]
        self.meta = meta
        head = max(meta, key=lambda s: s.seq)
        self.head = head.n
        recs = []                       # every valid record, obsolete or not
        last = None
        for s in meta:
            off = SH
            while off + RH <= S:
                h = s.b[off:off + RH]
                if h[0:4] == b"\0\0\0\0":
                    off += 4
                    continue
                if h[1] in (0, 0xFF) or struct.unpack_from("<I", h, 32)[0] != crc(h[1:32]):
                    break
                r = Record()
                r.live = h[0] == 0xFF
                r.type, r.nlen = h[1], h[2]
                r.plen, = struct.unpack_from("<H", h, 4)
                r.id, r.parent, r.size, r.mtime, r.repl, r.pcrc = struct.unpack_from("<IIIIII", h, 8)
                ln = (RH + r.nlen + r.plen + 3) & ~3
                if off + ln > S:
                    break
                r.sector, r.off = s.n, off
                r.name = bytes(s.b[off + RH:off + RH + r.nlen])
                r.payload = bytes(s.b[off + RH + r.nlen:off + RH + r.nlen + r.plen])
                r.crc_ok = crc(r.name + r.payload) == r.pcrc
                recs.append(r)
                if s is head:
                    last = r
                off += ln
            if s is head:
                self.head_end = off
        # the last record written retires its predecessor and what it replaced,
        # even if the power failed before they were marked
        self.unfinished = 0
        if last is not None:
            for r in recs:
                if r.live and r is not last and r.type != T_SUPER and (r.id == last.id or (last.repl and r.id == last.repl)):
                    r.live = False
                    self.unfinished += 1
        self.all_records = recs
        live = [r for r in recs if r.live]
        sup = [r for r in live if r.type == T_SUPER]
        if not sup or sup[0].plen != 12 or struct.unpack("<III", sup[0].payload) != (VERSION, S, self.n):
            raise Bad("no valid super record (version %d, %d sectors of %d bytes)" % (VERSION, self.n, S))
        self.records = {}
        for r in live:
            if r.type == T_SUPER:
                continue
            if r.id in self.records:
                self.problems.append("two live records with id %d" % r.id)
            self.records[r.id] = r
            if not r.crc_ok:
                self.problems.append("record of %r: checksum of name and payload does not match" % r.name)

    def children(self, parent):
        return sorted((r for r in self.records.values() if r.parent == parent), key=lambda r: r.name)

    def data(self, r):
        """The bytes of file record r (zeros where a checksum says a block is bad)."""
        if r.type == T_INLINE:
            return r.payload[:r.size]
        out = bytearray()
        for i in range(r.plen // 2):
            p, = struct.unpack_from("<H", r.payload, i * 2)
            blk = bytearray(self.D)
            if p != HOLE:
                if p >= self.n:
                    self.problems.append("%r block %d: sector %d does not exist" % (r.name, i, p))
                else:
                    s = self.sec[p]
                    d = s.b[SH:SH + s.len] if s.c_ok else b""
                    if not (s.a_ok and s.kind == K_DATA and s.c_ok and s.id == r.id and s.idx == i and crc(d) == s.dcrc):
                        self.problems.append("%r block %d (sector %d): seal or checksum does not match" % (r.name, i, p))
                    else:
                        blk[:len(d)] = d
            out += blk
        if len(out) < r.size:
            out += bytes(r.size - len(out))
        return bytes(out[:r.size])

    def walk(self, parent=1, prefix=""):
        for r in self.children(parent):
            path = prefix + r.name.decode("utf-8", "replace")
            yield path, r
            if r.type == T_DIR:
                yield from self.walk(r.id, path + "/")

    def find(self, path):
        cur = 1
        r = None
        for part in [p for p in path.split("/") if p]:
            m = [x for x in self.children(cur) if x.name == part.encode()]
            if not m:
                return None
            r = m[0]
            cur = r.id
        return r


class Builder:
    def __init__(self, size, S):
        self.S, self.D, self.n = S, S - SH, size // S
        if size % S or self.n < 8 or self.n > 65534:
            raise Bad("size must be a multiple of the sector size, 8 to 65534 sectors")
        self.img = bytearray(b"\xFF" * size)
        for i in range(self.n):
            a = struct.pack("<II", MAGIC, 0)
            self.img[i * S:i * S + 12] = a + struct.pack("<I", crc(a))
        self.next = 0                   # next unused sector
        self.seq = 0
        self.head = None
        self.off = 0
        self.id = 2
        self.record(T_SUPER, b"", struct.pack("<III", VERSION, S, self.n), 0, 0, 0, 0)

    def take(self, kind, seq):
        if self.next >= self.n - 2:     # two sectors stay free, as on the device
            raise Bad("the files do not fit in the image")
        s = self.next
        self.next += 1
        b = struct.pack("<B3xIII", kind, seq, NONE, 0)
        self.img[s * self.S + 12:s * self.S + 32] = b + struct.pack("<I", crc(b))
        return s

    def record(self, typ, name, payload, id_, parent, size, mtime):
        ln = (RH + len(name) + len(payload) + 3) & ~3
        if ln > self.D:
            raise Bad("%r: too large for one record" % name)
        if self.head is None or self.off + ln > self.S:
            self.seq += 1
            self.head = self.take(K_META, self.seq)
            self.off = SH
        h = struct.pack("<BBBBHHIIIIII", 0xFF, typ, len(name), 0, len(payload), 0, id_, parent, size, mtime, 0,
                        crc(name + payload))
        h += struct.pack("<I", crc(h[1:32]))
        a = self.head * self.S + self.off
        self.img[a:a + len(h) + len(name) + len(payload)] = h + name + payload
        self.off += ln

    def add_dir(self, name, parent, mtime=0):
        i = self.id
        self.id += 1
        self.record(T_DIR, name, b"", i, parent, 0, mtime)
        return i

    def add_file(self, name, parent, data, mtime=0):
        i = self.id
        self.id += 1
        if len(data) <= INLINE_MAX:
            self.record(T_INLINE, name, data, i, parent, len(data), mtime)
            return
        ptrs = b""
        for k in range(0, len(data), self.D):
            d = data[k:k + self.D]
            s = self.take(K_DATA, 0)
            a = s * self.S
            seal = struct.pack("<IHHI", i, k // self.D, len(d), crc(d))
            self.img[a + 32:a + 48] = seal + struct.pack("<I", crc(seal))
            self.img[a + SH:a + SH + len(d)] = d
            ptrs += struct.pack("<H", s)
        self.record(T_BLOCKS, name, ptrs, i, parent, len(data), mtime)

    def add_tree(self, path, parent=1):
        for name in sorted(os.listdir(path)):
            p = os.path.join(path, name)
            nb = name.encode()
            if len(nb) > 63:
                raise Bad("%s: name longer than 63 bytes" % p)
            mt = int(os.stat(p).st_mtime)
            if os.path.isdir(p):
                self.add_tree(p, self.add_dir(nb, parent, mt))
            elif os.path.isfile(p):
                self.add_file(nb, parent, open(p, "rb").read(), mt)


def main(argv):
    S = 4096
    size = 2 * 1024 * 1024
    args = []
    i = 0
    while i < len(argv):
        if argv[i] == "--sector":
            S = int(argv[i + 1], 0)
            i += 2
        elif argv[i] == "--size":
            size = int(argv[i + 1], 0)
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if len(args) < 2 or args[0] not in ("ls", "cat", "extract", "check", "build"):
        raise SystemExit(__doc__)
    try:
        if args[0] == "build":
            b = Builder(size, S)
            b.add_tree(args[1])
            open(args[2], "wb").write(b.img)
            print("%s: %d sectors used of %d" % (args[2], b.next, b.n))
            return 0
        im = Image(open(args[1], "rb").read(), S)
        if args[0] == "ls":
            for path, r in im.walk():
                print("%s/" % path if r.type == T_DIR else "%-40s %d" % (path, r.size))
        elif args[0] == "cat":
            r = im.find(args[2])
            if r is None or r.type == T_DIR:
                raise Bad("%s: no such file" % args[2])
            sys.stdout.buffer.write(im.data(r))
        elif args[0] == "extract":
            os.makedirs(args[2], exist_ok=True)
            for path, r in im.walk():
                dst = os.path.join(args[2], path)
                if r.type == T_DIR:
                    os.makedirs(dst, exist_ok=True)
                else:
                    open(dst, "wb").write(im.data(r))
        elif args[0] == "check":
            nfiles = ndirs = nbytes = 0
            used = set(s.n for s in im.meta)
            for path, r in im.walk():
                if r.type == T_DIR:
                    ndirs += 1
                else:
                    nfiles += 1
                    nbytes += len(im.data(r))
                    if r.type == T_BLOCKS:
                        used |= set(p for p, in struct.iter_unpack("<H", r.payload) if p != HOLE)
            orphans = [r for r in im.records.values() if r.parent != 1 and (r.parent not in im.records or im.records[r.parent].type != T_DIR)]
            for r in orphans:
                im.problems.append("%r: its directory (id %d) does not exist" % (r.name, r.parent))
            er = [s.erases for s in im.sec if s.a_ok]
            print("sectors %d: log %d, data %d, free %d" % (im.n, len(im.meta), len(used) - len(im.meta), im.n - len(used)))
            print("files %d, directories %d, bytes %d" % (nfiles, ndirs, nbytes))
            print("records in the log %d, live %d" % (len(im.all_records), len(im.records) + 1))
            print("erases: least %d, most %d, all %d (%d sectors without a count)" % (min(er or [0]), max(er or [0]), sum(er), im.n - len(er)))
            print("unfinished at the last power-off: %d record(s) to retire, %d copied sector(s) to discard" % (im.unfinished, len(im.discarded)))
        for p in im.problems:
            print("PROBLEM: " + p, file=sys.stderr)
        return 1 if im.problems else 0
    except Bad as e:
        print("norfs.py: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
