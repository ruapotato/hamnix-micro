#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""prof.py IMAGE.elf [PROGRAM.elf ...] < prof.txt

Turns what /proc/prof printed (kernel/prof.ad: a header line, then
"ADDRESS COUNT" lines) into time by function: the kernel's functions from
IMAGE.elf (build/teensy41/hmicro.elf), a program's from its unstripped ELF
(build/teensy41/user/hamsh.elf).  A program run in place from /bin is found
in the image by its code's bytes (the file lies in the image's /bin), so its
addresses need no other hint; `--base NAME=ADDR` gives the address of the
code of a program copied into RAM instead (/proc/blocks: its block, plus
its stack).

    cat /proc/prof              (on the board, after start ... stop)
    python3 tools/prof.py build/teensy41/hmicro.elf build/teensy41/user/hamsh.elf < prof.txt
"""
import bisect, os, re, struct, subprocess, sys


def loads(path):
    """[(vaddr, flags, bytes)] of an ELF32's PT_LOAD segments."""
    d = open(path, "rb").read()
    phoff, = struct.unpack_from("<I", d, 28)
    phentsize, phnum = struct.unpack_from("<HH", d, 42)
    out = []
    for i in range(phnum):
        t, off, va, pa, fs, ms, fl, al = struct.unpack_from("<8I", d, phoff + i * phentsize)
        if t == 1 and fs:
            out.append((va, fl, d[off:off + fs]))
    return out


def symbols(path):
    out = []
    for l in subprocess.check_output(["llvm-nm", "-n", "--defined-only", path], text=True).splitlines():
        p = l.split()
        if len(p) == 3 and p[1] in "tTwW":
            out.append((int(p[0], 16) & ~1, p[2]))
    out.sort()
    return out


class Space:
    def __init__(self, name, base, link, size, syms):
        self.name, self.base, self.link, self.size, self.syms = name, base, link, size, syms
        self.addrs = [a for a, _ in syms]

    def find(self, a):
        if not (self.base <= a < self.base + self.size):
            return None
        o = a - self.base + self.link
        i = bisect.bisect_right(self.addrs, o) - 1
        return "%s:%s" % (self.name, self.syms[i][1] if i >= 0 else "?")


def main(argv):
    bases = {}
    files = []
    for a in argv:
        if a.startswith("--base"):
            n, _, v = a.split("=", 1)[1].partition("=")
            bases[n] = int(v, 16)
        else:
            files.append(a)
    if not files:
        sys.exit(__doc__)
    image = files[0]
    spaces = []
    ksyms = symbols(image)
    img = loads(image)
    for va, fl, b in img:
        if fl & 1:
            spaces.append(Space("kernel", va, va, len(b), ksyms))
    for p in files[1:]:
        name = os.path.basename(p).split(".")[0]
        code = [s for s in loads(p) if s[1] & 1]
        if not code:
            continue
        va, _, b = code[0]
        base = bases.get(name)
        if base is None:
            key = b[:256]
            for iva, _, ib in img:
                k = ib.find(key)
                if k >= 0:
                    base = iva + k
                    break
        if base is None:
            print("prof.py: %s: its code is not in the image (copied into RAM? --base %s=ADDR)" % (p, name), file=sys.stderr)
            continue
        spaces.insert(0, Space(name, base, va, len(b), symbols(p)))
    head = ""
    counts = {}
    total = 0
    for l in sys.stdin:
        l = l.strip()
        if l.startswith("prof "):
            head = l
            continue
        m = re.fullmatch(r"([0-9a-fA-F]{8}) (\d+)", l)
        if not m:
            continue
        a, c = int(m.group(1), 16), int(m.group(2))
        total += c
        f = None
        for s in spaces:
            f = s.find(a)
            if f:
                break
        counts[f or "other:%08x" % a] = counts.get(f or "other:%08x" % a, 0) + c
    print(head)
    by_space = {}
    for k, c in counts.items():
        by_space[k.split(":")[0]] = by_space.get(k.split(":")[0], 0) + c
    print("  " + ", ".join("%s %.1f%%" % (k, 100.0 * c / max(total, 1)) for k, c in sorted(by_space.items(), key=lambda x: -x[1])))
    for k, c in sorted(counts.items(), key=lambda x: -x[1])[:40]:
        print("%6d %5.1f%%  %s" % (c, 100.0 * c / max(total, 1), k))


if __name__ == "__main__":
    main(sys.argv[1:])
