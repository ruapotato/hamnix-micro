#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""card_session.py BUILD_DIR MACHINE

The card's hmfs in the running system (docs/fs.md section 9): /sd/hamnix.fs
on the QEMU boards' card (a FAT image in RAM), mounted at /n/card, across
emulator runs; the card's memory is saved from the emulator and read on
the PC with mtools and tools/hmfs.py, which shares no code with the kernel.

  1  the build's card: nothing at /n/card; mkhmfs -s 1; files through the
     shell (long names, a directory, a program run from it, chmod, mv, rm),
     df, fsck, /dev/sd/ctl; mkhmfs refuses a second time; halt
  2  the saved card on the PC: tools/hmfs.py check and the files; then the
     next emulator mounts it at boot and has everything; changes; halt
  3  an image built on the PC by tools/hmfs.py, copied onto the card
  4  the emulator stopped dead (QMP "stop", the card's memory saved) in the
     middle of writing files, several times: each card mounts, passes
     fsck and tools/hmfs.py check, and every file is whole
  5  a flipped bit in a file's block: the read fails, fsck says so
  6  the flash as hmfs: mkflashfs -t hmfs on the blank flash model, /etc on
     it, the chip saved and mounted again at the next boot, tools/hmfs.py

Prints "[hmfs] ok:" or "[hmfs] FAIL:" per check; exit status 1 on a failure.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import runlevel_card as rc  # noqa: E402
import hmfs  # noqa: E402

B = sys.argv[1]
W = os.path.join(B, "hmfs-card")
rc.W = W
fails = 0
LONG = "A file with a long name, longer than the 8.3 names of FAT and the 63 bytes of norfs, for the card hmfs.text"


def check(cond, msg):
    global fails
    print(("[hmfs] ok: " if cond else "[hmfs] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def out(o):
    return [l for l in o.split("\n") if l and not l.startswith("hamsh$ ") and l != "0 0 0"]


def mt(*a):
    m = subprocess.run(list(a), capture_output=True)
    return m.returncode, m.stdout, m.stderr


def fs_of(card, name):
    """hamnix.fs out of a card image (mtools), as tools/hmfs.py sees it."""
    p = os.path.join(W, name)
    if os.path.exists(p):
        os.unlink(p)
    c, o, e = mt("mcopy", "-n", "-i", card, "::hamnix.fs", p)
    if c != 0:
        return None
    try:
        return hmfs.Image(open(p, "rb").read())
    except hmfs.Bad:
        return None


def files(im):
    res = {}
    for path, x, t in im.walk():
        m = im.inode(x)
        res[path] = None if t == hmfs.T_DIR else im.content(m)
    return res


def stop_and_save(r, path):
    """The emulator stopped where it stands (a power cut), the card saved."""
    q = socket.socket(socket.AF_UNIX)
    q.connect(r.sock)
    f = q.makefile("rw")
    f.readline()

    def cmd(c, **a):
        f.write(json.dumps({"execute": c, "arguments": a}) + "\n")
        f.flush()
        while True:
            x = json.loads(f.readline())
            if "return" in x or "error" in x:
                return x
    cmd("qmp_capabilities")
    cmd("stop")
    x = cmd("pmemsave", val=rc.BASE, size=rc.SIZE, filename=os.path.abspath(path))
    try:
        cmd("quit")
    except Exception:
        pass
    q.close()
    r.tr.proc.wait(timeout=20)
    return "return" in x


FBASE, FSIZE = 0x20100000, 0x100000      # the QEMU boards' flash model


def halt_save(r, path, base, size):
    r.tr.write(b"halt\r")
    r.tr.read_until(b"[hmicro] exit status 0", 30)
    time.sleep(0.3)
    q = socket.socket(socket.AF_UNIX)
    q.connect(r.sock)
    f = q.makefile("rw")
    f.readline()

    def cmd(c, **a):
        f.write(json.dumps({"execute": c, "arguments": a}) + "\n")
        f.flush()
        while True:
            x = json.loads(f.readline())
            if "return" in x or "error" in x:
                return x
    cmd("qmp_capabilities")
    x = cmd("pmemsave", val=base, size=size, filename=os.path.abspath(path))
    try:
        cmd("quit")
    except Exception:
        pass
    q.close()
    r.tr.proc.wait(timeout=20)
    return "return" in x


def main():
    os.makedirs(W, exist_ok=True)
    hello = open(os.path.join(B, "user", "hello"), "rb").read()
    card0 = os.path.join(W, "card0.img")
    shutil.copy(os.path.join(B, "sd.img"), card0)
    card1, card2 = os.path.join(W, "card1.img"), os.path.join(W, "card2.img")

    print("[hmfs] --- run 1: the build's card", flush=True)
    r = rc.Run(card0)
    check("hamnix.fs" not in r.boot, "a card without /sd/hamnix.fs: the boot says nothing about it")
    o = r.sh("ls /n/card ; cat /dev/sd/ctl")
    check("hmfs" not in o, "/dev/sd/ctl has no hmfs line for a card that never had a hamnix.fs (%r)" % out(o)[-1:])
    o = r.sh("mkhmfs -s 1", 120)
    check("mkhmfs: done" in o and "hmfs /sd/hamnix.fs, mounted at /n/card: blocks 256 of 4096 bytes" in o,
          "mkhmfs -s 1: a 1 MB /sd/hamnix.fs, an empty hmfs in it, mounted at /n/card (%r)" % out(o)[-3:])
    o = r.sh("mkhmfs -s 1 ; echo st-$status")
    check("mkhmfs: /sd/hamnix.fs exists; it is left as it is." in o and "st-1" in o, "a second mkhmfs is refused, saying why")
    r.sh("echo remember this > /n/card/note ; echo 'one with a long name' > '/n/card/%s'" % LONG)
    r.sh("mkdir /n/card/home /n/card/home/deep ; cp /bin/hello /n/card/home/deep/hello", 60)
    r.sh("cp /sd/PATTERN.BIN /n/card/pattern ; echo gone > /n/card/gone ; rm /n/card/gone", 60)
    r.sh("echo moved > /n/card/m1 ; mv /n/card/m1 /n/card/home/m2 ; chmod 600 /n/card/note")
    o = r.sh("ls /n/card")
    names = out(o)
    check(sorted(names[-4:]) == sorted(["note", LONG, "home", "pattern"]), "files, a long name, directories, cp, rm, mv, chmod on /n/card (%r)" % names[-4:])
    o = r.sh("cat /n/card/note ; cat '/n/card/%s' ; /n/card/home/deep/hello ; cmp /sd/PATTERN.BIN /n/card/pattern ; echo cmp-$status" % LONG)
    check("remember this" in o and "one with a long name" in o and "hello from a loaded program" in o and "cmp-0" in o,
          "read back; a program run from /n/card; a 40,000-byte copy compares equal")
    o = r.sh("ls -l /n/card")
    check(any(l.startswith("-rw-------") and l.endswith("note") for l in out(o)) and any(l.startswith("d") and l.endswith("home") for l in out(o)),
          "ls -l: the mode set by chmod and the directory (%r)" % out(o)[:3])
    o = r.sh("df")
    check(any(l.startswith("card0") and "/n/card" in l and "hmfs" in l for l in out(o)), "df has /n/card (%r)" % [l for l in out(o) if "card" in l])
    o = r.sh("fsck card ; echo st-$status")
    check(any(l.startswith("/n/card: hmfs check: problems 0, files 5, directories 3") for l in out(o)) and "st-0" in o,
          "fsck card: no problems, 5 files and 3 directories (%r)" % out(o))
    o = r.sh("echo across > /n/card/x ; mv /n/card/x /tmp/x ; cat /tmp/x /n/card/x")
    check("across" in o, "mv from /n/card to memory: the file is not lost (%r)" % out(o))
    r.sh("rm /n/card/x /tmp/x")
    check(r.end(card1), "halt; the card saved")

    print("[hmfs] --- the saved card on the PC", flush=True)
    c, o, e = mt("mdir", "-b", "-i", card1, "::")
    check(c == 0 and b"hamnix.fs" in o.lower(), "mtools lists /sd/hamnix.fs on the card (it stays a FAT volume)")
    im = fs_of(card1, "fs1.img")
    check(im is not None, "tools/hmfs.py reads hamnix.fs")
    if im is None:
        return 1
    cnt = im.check()
    check(not im.problems, "tools/hmfs.py check: no problems (%r)" % im.problems[:3])
    f = files(im)
    pat = bytes((i * 7 + 3) & 255 for i in range(40000))      # the build's /sd/PATTERN.BIN (Makefile)
    check(f.get(LONG) == b"one with a long name\n" and f.get("home/deep/hello") == hello and f.get("pattern") == pat
          and f.get("home/m2") == b"moved\n" and "gone" not in f, "the files are what was written (%r)" % sorted(f))
    m = im.inode(im.find("note")) if "note" in f else None
    check(m is not None and (m[2] | m[3] << 8) == 0o600, "note's mode is 600 on the PC too")

    print("[hmfs] --- run 2: the saved card", flush=True)
    r = rc.Run(card1)
    check("sd: /sd/hamnix.fs is an hmfs: mounted at /n/card" in r.boot, "the boot mounts it at /n/card and says so")
    r.sh("cat /n/card/note ; echo more >> /n/card/note")
    o = r.sh("cat /n/card/note ; rm '/n/card/%s' ; ls /n/card" % LONG)
    check("remember this\nmore" in o.replace("\r", "") and LONG not in out(o)[-3:], "everything is there; >> appends; rm (%r)" % out(o)[-3:])
    o = r.sh("rm /sd/hamnix.fs ; echo st-$status ; echo x > /sd/HAMNIX.FS ; echo st2-$status ; cat /n/card/note ; ls -l /sd")
    check("st-1" in o and "st2-1" in o and "mounted at /n/card" in o and "remember this" in o and any("1048576" in l and l.lower().endswith("hamnix.fs") for l in out(o)),
          "/sd/hamnix.fs cannot be removed or written over through /sd while it is mounted at /n/card (%r)" % out(o)[:4])
    o = r.sh("echo hmfs unmount > /dev/sd/ctl ; ls /n/card ; echo hmfs mount > /dev/sd/ctl ; cat /n/card/note")
    check("remember this" in o, "hmfs unmount, then hmfs mount through /dev/sd/ctl")
    check(r.end(card2), "halt; the card saved")
    im = fs_of(card2, "fs2.img")
    check(im is not None and not im.check() is None and not im.problems and files(im).get("note") == b"remember this\nmore\n",
          "tools/hmfs.py: clean, and the appended file")

    print("[hmfs] --- run 3: an image built on the PC", flush=True)
    src = os.path.join(W, "src")
    shutil.rmtree(src, ignore_errors=True)
    os.makedirs(os.path.join(src, "etc"))
    open(os.path.join(src, "etc", "hamsh.rc"), "w").write("echo from the pc\n")
    open(os.path.join(src, "big"), "wb").write(bytes((i * 13) & 255 for i in range(100000)))
    card3 = os.path.join(W, "card3.img")
    shutil.copy(os.path.join(B, "sd.img"), card3)
    pcfs = os.path.join(W, "pc.fs")
    check(subprocess.run([sys.executable, "-I", os.path.join(HERE, "..", "..", "tools", "hmfs.py"), "build", src, pcfs, "--size", "524288"]).returncode == 0,
          "tools/hmfs.py build: a 512 KB image")
    c, o, e = mt("mcopy", "-i", card3, pcfs, "::hamnix.fs")
    r = rc.Run(card3)
    o = r.sh("cat /n/card/etc/hamsh.rc ; wc -c < /n/card/big ; fsck card")
    check("echo from the pc" in o and "100000" in o and "problems 0" in o, "the kernel mounts it, reads it, fsck agrees (%r)" % out(o)[-3:])
    r.end()

    print("[hmfs] --- run 4: the emulator stopped dead while files are written", flush=True)
    ok_n = 0
    for k, delay in enumerate((0.4, 0.9, 1.6, 2.5)):
        r = rc.Run(card2)
        r.tr.write(b"for i in range(40): { cp /sd/PATTERN.BIN /n/card/p$i ; rm /n/card/p$i ; echo $i > /n/card/count }\r")
        time.sleep(delay)
        cut = os.path.join(W, "cut%d.img" % k)
        stop_and_save(r, cut)
        im = fs_of(cut, "cut%d.fs" % k)
        good = im is not None
        if good:
            im.check()
            ff = files(im)
            # a copy is whole, or empty (created, its content not yet committed at its close);
            # and so is `count`, which `echo $i > /n/card/count` creates the first time round
            # (stopped then, it is there and empty: seen on a busy PC, 2026-12-15, where the
            # first stop, 0.4 s of the PC's time after the line was typed, fell there)
            good = not im.problems and ff.get("note") == b"remember this\nmore\n" and all(
                v in (b"", pat) for p, v in ff.items() if p.startswith("p") and p != "pattern") and (ff.get("count") in (None, b"") or ff["count"].strip().isdigit())
            if not good:
                print("[hmfs] info: cut %d: problems %r, files %r" % (k, im.problems[:3], {p: len(v) for p, v in ff.items() if v is not None}), flush=True)
        if good:
            r = rc.Run(cut)
            o = r.sh("cat /n/card/note ; fsck card")
            good = "remember this" in o and "problems 0" in o
            r.end()
        ok_n += 1 if good else 0
    check(ok_n == 4, "stopped at four moments in a loop of copies, removes and rewrites: every card mounts, every file whole "
          "(or a new one empty), fsck and tools/hmfs.py find nothing (%d of 4)" % ok_n)

    print("[hmfs] --- run 5: a flipped bit", flush=True)
    im = fs_of(card2, "fs5.img")
    m = im.inode(im.find("pattern"))
    blk = int.from_bytes(m[32 + 8:32 + 12], "little")       # its second block
    fsimg = bytearray(open(os.path.join(W, "fs5.img"), "rb").read())
    fsimg[blk * 4096 + 100] ^= 0x20
    open(os.path.join(W, "fs5.img"), "wb").write(fsimg)
    card5 = os.path.join(W, "card5.img")
    shutil.copy(card2, card5)
    mt("mcopy", "-o", "-i", card5, os.path.join(W, "fs5.img"), "::hamnix.fs")
    r = rc.Run(card5)
    o = r.sh("cat /n/card/pattern | wc -c ; cat /n/card/pattern > /dev/null ; echo st-$status ; cat /n/card/note ; fsck card")
    check("st-1" in o or "input/output error" in o, "the damaged block is a read error, not wrong bytes (%r)" % out(o)[:2])
    check("remember this" in o and "problems 1" in o and "does not match" in o, "the file beside it reads; fsck finds the one problem")
    r.end()

    print("[hmfs] --- run 6: the flash as hmfs", flush=True)
    r = rc.Run(card0)
    o = r.sh("mkflashfs -t hmfs ; cat /dev/flashctl", 120)
    check("mkflashfs: done" in o and "fs hmfs, mounted at /n/flash" in o and "content hmfs" in o,
          "mkflashfs -t hmfs on the blank flash: hmfs mounted at /n/flash (%r)" % [l for l in out(o) if "fs " in l or "content" in l])
    r.sh("mkdir /n/flash/etc ; echo 'echo from the flash hmfs' > /n/flash/etc/hamsh.rc ; echo secret > /n/flash/key ; chmod 600 /n/flash/key")
    o = r.sh("df ; fsck flash")
    check(any(l.startswith("flash0") and "hmfs" in l for l in out(o)) and any(l.startswith("/n/flash: fsck: problems 0") for l in out(o)),
          "df says hmfs; fsck flash: no problems (%r)" % [l for l in out(o) if "flash" in l])
    fl1 = os.path.join(W, "flash1.img")
    check(halt_save(r, fl1, FBASE, FSIZE), "halt; the flash model saved")
    try:
        fim = hmfs.Image(open(fl1, "rb").read())
        fim.check()
        ff = files(fim)
        good = not fim.problems and ff.get("etc/hamsh.rc") == b"echo from the flash hmfs\n" and ff.get("key") == b"secret\n" and fim.kind == 1
    except hmfs.Bad:
        good = False
    check(good, "tools/hmfs.py reads the flash: clean, the files, the flash variant of the format")
    r = rc.Run(card0, ["-device", "loader,file=%s,addr=0x%x" % (fl1, FBASE)])
    check("hmfs mounted at /n/flash" in r.boot and "from the flash hmfs" in r.boot, "the next boot mounts it and runs /etc/hamsh.rc from it (the /etc convention)")
    o = r.sh("cat /n/flash/key ; ls -l /n/flash/key ; mkflashfs ; echo st-$status")
    check("secret" in o and any(l.startswith("-rw-------") for l in out(o)) and "st-1" in o, "the file and its mode; mkflashfs without -f refuses a flash that holds a file system")
    r.end()
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        rcode = main()
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    print("[hmfs] %s" % ("all checks passed" if fails == 0 else "%d checks failed" % fails), flush=True)
    sys.exit(rcode)
