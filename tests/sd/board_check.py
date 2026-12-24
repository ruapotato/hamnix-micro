# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# board_check.py: the card's FAT driver tried hard on the board itself.
#
#   hamsh /sd/board_check.py          (copy this file to the card first)
#
# It works only in /sd/board-check, which it makes and removes (one that is
# left from a run that was cut short is removed first).  Every file's
# content is a pattern made here from the file's number and each 4 KB
# block's number, so a sector or a cluster that landed in the wrong place,
# in the wrong file, or not at all shows when the file is read back.
#   sizes     files of sizes around every sector and cluster boundary a
#             card may have (512 bytes to 128 KB, one less, one more), each
#             written with one write, read back whole and in pieces of 300
#   pieces    a file written in pieces of 1 to 33,000 bytes, another grown
#             by opening it for appending again and again
#   again     the large files written anew, shorter (their clusters freed
#             and given to the next), then the others still compare
#   gap       a write that begins past a file's end: zeros between
#   names     cp, cmp, mv (to a long name, to another folder), a folder
#             eight deep with long names
#   many      240 small files in one folder, every second removed, made
#             again, all read back; ls counts them
#   clean     rm -r of it all; the card's free space as before
# The last line is "board-check: ok", or "board-check: FAILED" after a line
# for each thing that was wrong.  On a card with less than 16 MB free (the
# emulators' card: tests/sd/board_check_card.py) the sizes are fewer.
import os, sys, time

D = "/sd/board-check"
W = D + "/w"
fails = []
BASES = {}


def bad(what):
    fails.append(what)
    print("board-check: WRONG: " + what)


def say(what):
    print("board-check: " + what)


def base(seed):
    b = BASES.get(seed)
    if b is None:
        b = bytes([(i * 7 + seed * 13 + (i >> 3)) & 255 for i in range(251)]) * 17
        if len(BASES) > 3:
            BASES.clear()
        BASES[seed] = b
    return b


def block(seed, k):
    # block k (4,096 bytes) of file `seed`
    return ("%06d:%04d:" % (k, seed)).encode() + base(seed)[:4084]


def data(seed, off, n):
    # bytes off .. off + n of file `seed`
    out = []
    end = off + n
    k = off // 4096
    while k * 4096 < end:
        b = block(seed, k)
        lo = max(off - k * 4096, 0)
        hi = min(end - k * 4096, 4096)
        out.append(b[lo:hi])
        k += 1
    return b"".join(out)


def free():
    for l in open("/proc/mounts").read().split("\n"):
        w = l.split()
        if len(w) > 5 and w[0] == "sd0" and w[-1] != "-":
            return int(w[-1])
    return -1


def put(path, seed, n, mode="wb", off=0):
    f = open(path, mode)
    r = f.write(data(seed, off, n)) if n else 0
    f.close()
    return r


def same(path, seed, n, piece=0):
    # is the file exactly the first n bytes of `seed`'s pattern?
    try:
        f = open(path, "rb")
    except OSError as e:
        bad("%s: cannot open it (%s)" % (path, e))
        return False
    ok = True
    at = 0
    step = piece or 16384
    while ok:
        b = f.read(step)
        if not b:
            break
        if b != data(seed, at, len(b)):
            want = data(seed, at, len(b))
            i = 0
            while i < len(b) and b[i] == want[i]:
                i += 1
            bad("%s (%d bytes): differs at byte %d (read in pieces of %d)" % (path, n, at + i, step))
            ok = False
        at += len(b)
    f.close()
    if ok and at != n:
        bad("%s: %d bytes read, %d written" % (path, at, n))
        ok = False
    return ok


def ms():
    return time.ticks_ms()


def main():
    t00 = ms()
    try:
        os.stat(D)
        say("a folder left from an earlier run: removed first")
        rm -r $D
    except OSError:
        pass
    try:
        os.mkdir(D)
    except OSError as e:
        say("cannot make %s (%s): is a card in?" % (D, e))
        return 1
    f0 = free()
    os.mkdir(W)
    small = f0 >= 0 and f0 < 16000000
    sizes = [0, 1, 511, 512, 513, 1023, 1024, 1025, 4095, 4096, 4097]
    if not small:
        for c in (8192, 16384, 32768, 65536, 131072):
            sizes += [c - 1, c, c + 1]
        sizes += [3 * 32768 + 511, 300000]
    else:
        sizes += [8191, 8192, 8193, 40000]
    # ---- sizes
    t0 = ms()
    total = 0
    for i, n in enumerate(sizes):
        p = "%s/s%02d.bin" % (W, i)
        if put(p, 100 + i, n) != n:
            bad("%s: the write of %d bytes was not taken whole" % (p, n))
        total += n
    t1 = ms()
    for i, n in enumerate(sizes):
        same("%s/s%02d.bin" % (W, i), 100 + i, n)
    t2 = ms()
    for i, n in enumerate(sizes):
        if n <= 70000:
            same("%s/s%02d.bin" % (W, i), 100 + i, n, 300)
    say("sizes: %d files, %d bytes: written in %d ms, read back in %d ms" % (len(sizes), total, t1 - t0, t2 - t1))
    # ---- pieces
    steps = [1, 511, 1, 512, 513, 4095, 4097, 7, 32767, 32769, 33000, 100, 4096, 4096]
    if small:
        steps = [1, 511, 1, 512, 513, 4095, 4097, 7, 9000, 100, 4096, 4096]
    p = W + "/pieces.bin"
    f = open(p, "wb")
    at = 0
    for r in range(2):
        for n in steps:
            f.write(data(201, at, n))
            at += n
    f.close()
    same(p, 201, at)
    np = at
    p = W + "/appended.bin"
    put(p, 202, 0)
    at = 0
    for r in range(2):
        for n in steps:
            put(p, 202, n, "ab", at)
            at += n
    same(p, 202, at)
    same(p, 202, at, 300)
    na = at
    say("pieces: one file written in %d writes, one grown by %d opens for appending (%d bytes each)" % (2 * len(steps), 2 * len(steps), at))
    # ---- again: the large files anew and shorter; their clusters go to others
    big = [i for i, n in enumerate(sizes) if n >= 4096]
    for i in big:
        put("%s/s%02d.bin" % (W, i), 300 + i, sizes[i] // 3 + 1)
    for j in range(6):
        put("%s/n%d.bin" % (W, j), 400 + j, 5000 + 3000 * j)
    for i, n in enumerate(sizes):
        if i in big:
            same("%s/s%02d.bin" % (W, i), 300 + i, n // 3 + 1)
        else:
            same("%s/s%02d.bin" % (W, i), 100 + i, n)
    for j in range(6):
        same("%s/n%d.bin" % (W, j), 400 + j, 5000 + 3000 * j)
    same(W + "/pieces.bin", 201, np)
    same(W + "/appended.bin", 202, na)
    say("again: %d files written anew and shorter, 6 new ones in what they gave back; all compare" % len(big))
    # ---- gap
    p = W + "/gap.bin"
    try:
        f = open(p, "wb")
        f.write(b"head")
        f.seek(5000)
        f.write(b"tail")
        f.close()
        b = open(p, "rb").read()
        if b != b"head" + bytes(4996) + b"tail":
            bad("gap: a write past the end: %d bytes, zeros between: %s" % (len(b), b[4:5000] == bytes(4996)))
        else:
            say("gap: a write past the file's end leaves zeros between")
    except OSError as e:
        bad("gap: %s" % e)
    # ---- names
    a = W + "/pieces.bin"
    long = W + "/A copy with a long name, and more than one dot.in.it.bin"
    cp $a $long
    if status != 0:
        bad("cp to a long name: status %s" % status)
    cmp -s $a $long
    if status != 0:
        bad("cmp of a file and its copy: status %s" % status)
    same(long, 201, np)
    deep = W
    for k in range(8):
        deep = deep + "/level %d of a deep folder" % k
        os.mkdir(deep)
    there = deep + "/at the bottom.bin"
    mv $long $there
    if status != 0:
        bad("mv into the deep folder: status %s" % status)
    same(there, 201, np)
    try:
        os.stat(long)
        bad("mv: the old name is still there")
    except OSError:
        pass
    back = W + "/back.bin"
    mv $there $back
    same(back, 201, np)
    put(deep + "/small.txt", 210, 700)
    same(deep + "/small.txt", 210, 700)
    say("names: cp, cmp, mv to a long name and through a folder 8 deep (%d bytes of path)" % len(there))
    # ---- many
    M = W + "/many"
    os.mkdir(M)
    t0 = ms()
    N = 240
    if small:
        N = 120

    def name(i):
        if i % 6 == 0:
            return "%s/a longer name for file number %03d.txt" % (M, i)
        return "%s/f%03d.txt" % (M, i)
    for i in range(N):
        put(name(i), 500 + i, 20 + i)
    t1 = ms()
    for i in range(0, N, 2):
        os.remove(name(i))
    n = len([x for x in os.listdir(M) if x])
    if n != N // 2:
        bad("many: %d names listed after every second of %d was removed" % (n, N))
    for i in range(0, N, 2):
        put(name(i), 700 + i, 40 + i)
    for i in range(N):
        if i % 2:
            same(name(i), 500 + i, 20 + i)
        else:
            same(name(i), 700 + i, 40 + i)
    n = len([x for x in os.listdir(M) if x])
    if n != N:
        bad("many: %d names listed, %d made" % (n, N))
    say("many: %d files made in %d ms, every second removed and made again, all read back" % (N, t1 - t0))
    # ---- clean
    rm -r $W
    if status != 0:
        bad("rm -r: status %s" % status)
    left = [x for x in os.listdir(D) if x]
    if left:
        bad("rm -r left %s" % left)
    f1 = free()
    if f0 < 0 or f1 != f0:
        bad("the card's free space: %d bytes before, %d after" % (f0, f1))
    else:
        say("clean: rm -r of it all; %d bytes free, as before" % f1)
    rmdir $D
    say("%d ms in all" % (ms() - t00))
    if fails:
        say("FAILED (%d things wrong, above)" % len(fails))
        return 1
    say("ok")
    return 0


sys.exit(main())
