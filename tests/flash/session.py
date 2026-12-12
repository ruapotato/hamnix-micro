#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""session.py BUILD_DIR MACHINE

The flash file system in the running system (QEMU, the flash chip modelled
in 1 MB of the machine's RAM), across emulator restarts: after `halt` the
model's memory is saved to a file through QEMU's monitor protocol and the
next emulator starts with that file loaded, which is what a reset is to a
flash chip.  Four runs:

  1  a blank chip: not mounted, nothing written; mkflashfs; files through
     the shell (redirections, cp, a program run from the flash, vi, mv, rm,
     a pipeline), through 9P from the host (tools/hm9p.py: put), df; halt
  2  the saved chip: mounted at boot, /home and /etc from it, the start-up
     script ran; every file as it was; 9P get; changes; halt
  3  a chip image built on the PC by tools/norfs.py from a directory
  4  a chip with something else on it: not mounted, mkflashfs refused, and
     not one byte of it changed; mkflashfs -f; then an image written to the
     raw device from the host and mounted

After each run tools/norfs.py, which shares no code with the kernel, reads
the saved image: its checksums, and the files compared with what was
written.  Prints "[flash] ok:" or "[flash] FAIL:" per check; the exit
status is the number of failures.
"""
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import hm9p  # noqa: E402
import norfs  # noqa: E402

B, MACHINE = sys.argv[1], sys.argv[2]
QEMU = os.environ.get("QEMU", "qemu-system-arm")
BASE, SIZE = 0x20100000, 0x100000
W = os.path.join(B, "flash-session")
fails = 0
checks = 0
runs = []                           # every emulator started, so that none is left running


def check(cond, msg):
    global fails, checks
    checks += 1
    print(("[flash] ok: " if cond else "[flash] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


class Run:
    """One emulator run: the shell on stdio, QEMU's monitor on a socket."""

    def __init__(self, image):
        self.sock = os.path.join(W, "qmp.sock")
        if os.path.exists(self.sock):
            os.unlink(self.sock)
        argv = [QEMU, "-M", MACHINE, "-nographic", "-monitor", "none", "-serial", "stdio", "-no-reboot", "-no-shutdown",
                "-qmp", "unix:%s,server=on,wait=off" % self.sock, "-kernel", os.path.join(B, "hmicro.elf")]
        if image:
            argv += ["-device", "loader,file=%s,addr=0x%x" % (image, BASE)]
        self.tr = hm9p.Transport.command(argv)
        runs.append(self.tr.proc)
        self.boot = self.tr.read_until(b"hamsh$ ", 90).decode("latin-1")
        self.boot += self.tr.read_until(b"ed-readline-first", 30).decode("latin-1")     # (the shell's input flush is over)

    def sh(self, cmd, timeout=60):
        """Type a command; what the console showed until the marker command's answer."""
        self.tr.write(cmd.encode() + b"\r")
        self.tr.write(b"wc < /dev/null\r")
        return self.tr.read_until(b"0 0 0", timeout).decode("latin-1").replace("\r", "")

    def keys(self, data, pause=0.3):
        self.tr.write(data)
        time.sleep(pause)

    def halt_and_save(self, path):
        self.tr.write(b"halt\r")
        self.tr.read_until(b"[hmicro] exit status 0", 30)
        time.sleep(0.3)
        q = socket.socket(socket.AF_UNIX)
        q.connect(self.sock)
        f = q.makefile("rw")
        f.readline()

        def cmd(c, **a):
            f.write(json.dumps({"execute": c, "arguments": a}) + "\n")
            f.flush()
            while True:
                r = json.loads(f.readline())
                if "return" in r or "error" in r:
                    return r
        cmd("qmp_capabilities")
        r = cmd("pmemsave", val=BASE, size=SIZE, filename=os.path.abspath(path))
        try:
            cmd("quit")
        except Exception:
            pass
        q.close()
        self.tr.proc.wait(timeout=20)
        return "return" in r


def pc(path):
    """The saved image as tools/norfs.py reads it: {path: bytes or None for a directory}, problems."""
    im = norfs.Image(open(path, "rb").read())
    files = {p: (None if r.type == norfs.T_DIR else im.data(r)) for p, r in im.walk()}
    return files, im.problems, im


def main():
    os.makedirs(W, exist_ok=True)
    hello = open(os.path.join(B, "user", "hello"), "rb").read()
    vi = open(os.path.join(B, "user", "vi"), "rb").read()
    blob = bytes((i * 31 + (i >> 8) * 7 + 5) & 255 for i in range(20000))
    img1, img2, img3, img3b, img4, img4b = (os.path.join(W, n) for n in ("chip1.img", "chip2.img", "pc.img", "pc-after.img", "foreign.img", "foreign-after.img"))

    # ---------------------------------------------------------------- 1
    print("[flash] --- run 1: a blank chip", flush=True)
    r = Run(None)
    check("flash: ram model, 1024 KB: not mounted (no Hamnix Micro flash file system on the device); nothing was written to it" in r.boot,
          "boot says: the flash is not mounted, why, and that nothing was written")
    o = r.sh("ls /n/flash")
    check("ls: /n/flash: no such file or directory" in o, "ls /n/flash fails: there is no such directory")
    o = r.sh("cat /dev/flashctl")
    check("device ram model, 1048576 bytes, sectors of 4096, pages of 256" in o and "fs not mounted: no Hamnix Micro flash file system" in o,
          "/dev/flashctl: geometry, and why nothing is mounted")
    check("programs 0, erases 0" in o, "... programs 0, erases 0: the boot wrote nothing")
    r.sh("echo check > /dev/flashctl")
    o = r.sh("cat /dev/flashctl")
    check("content blank" in o, "`echo check > /dev/flashctl`: content blank")
    o = r.sh("mkflashfs")
    check("mkflashfs: done" in o and "fs norfs, mounted at /n/flash" in o, "mkflashfs on the blank chip: done, mounted at /n/flash")
    r.sh("echo hello flash > /n/flash/hello")
    r.sh("echo second line >> /n/flash/hello")
    o = r.sh("cat /n/flash/hello")
    check("hello flash\nsecond line\n" in o, "echo > and >> onto the flash, cat")
    r.sh("cp /bin/hello /n/flash/hello.bin")
    o = r.sh("/n/flash/hello.bin one")
    check("hello from a loaded program" in o and "arg: one" in o, "cp /bin/hello to the flash; the copy runs from there")
    r.sh("cp /bin/vi /n/flash/vi.bin")
    # (wc, head and od read their standard input only; `wc FILE` would wait for the console)
    r.sh("seq 1 2000 > /n/flash/seq")
    o = r.sh("wc < /n/flash/seq")
    o2 = r.sh("cat /n/flash/seq | head -3")
    r.sh("rm /n/flash/seq")
    check("2000 2000 8893" in o.replace("\t", " ") and "1\n2\n3\n" in o2, "a file of three data sectors written line by line: wc < FILE counts 2000 lines and 8893 bytes, cat FILE | head -3 prints the first three")
    r.sh("mkdir /n/flash/home")
    r.sh("mkdir /n/flash/etc")
    r.sh("echo echo rc-ran-from-flash > /n/flash/etc/hamsh.rc")
    r.tr.write(b"vi /n/flash/notes\r")
    time.sleep(1.5)
    r.keys(b"i")
    r.keys(b"written with vi")
    r.keys(b"\x1b")
    r.keys(b":wq\r", 1.0)
    o = r.sh("cat /n/flash/notes")
    check("written with vi\n" in o, "vi writes a file on the flash")
    r.sh("mv /n/flash/notes /n/flash/home/notes")
    o = r.sh("ls /n/flash/home")
    o2 = r.sh("ls /n/flash")
    check("notes\n" in o and "notes\n" not in o2.replace("/notes", ""), "mv into a directory (a rename)")
    r.sh("cat /n/flash/hello | grep second > /n/flash/found")
    o = r.sh("cat /n/flash/found")
    check(o.count("second line\n") >= 1, "a pipeline that ends in a file on the flash")
    o = r.sh("wc < /n/flash/hello")
    check("2 4 24" in o.replace("\t", " ").replace("  ", " "), "wc < a file on the flash: 2 lines, 4 words, 24 bytes")
    r.sh("rm /n/flash/found")
    o = r.sh("ls /n/flash")
    check("found" not in o.split("ls /n/flash", 1)[-1], "rm")
    o = r.sh("df")
    check("/n/flash" in o and "norfs" in o and "free" in o, "df lists /n/flash with its size and free space")
    o = r.sh("mkflashfs")
    check("mkflashfs: not done: the device is not blank" in o and "fs norfs, mounted at /n/flash" in o, "a second mkflashfs is refused: the device holds a file system")
    o = r.sh("cat /n/flash/hello")
    check("hello flash\nsecond line\n" in o, "... which is untouched")
    o = r.sh("ns { bind /n/flash /tmp ; cat /tmp/hello }")
    check("hello flash" in o, "bind /n/flash somewhere else in a namespace of its own")
    # 9P from the host: put
    s = hm9p.Session(r.tr)
    c = s.start("/")
    c.write("/n/flash/put.bin", blob)
    check(c.read("/n/flash/put.bin") == blob, "9P from the host: 20000 bytes put to /n/flash and read back")
    names = sorted(e["name"] for e in c.ls("/n/flash"))
    check(names == ["etc", "hello", "hello.bin", "home", "put.bin", "vi.bin"], "9P: the directory as the host sees it (%s)" % " ".join(names))
    check(c.stat("/n/flash/vi.bin")["length"] == len(vi), "9P: stat gives vi.bin's length")
    s.end()
    r.tr.read_until(b"hamsh$ ", 20)
    time.sleep(0.3)
    check(r.halt_and_save(img1), "halt; the chip's content saved from the emulator")
    f, problems, im = pc(img1)
    check(not problems, "tools/norfs.py reads the saved chip: every checksum matches" + ("" if not problems else " " + "; ".join(problems[:3])))
    check(f.get("hello") == b"hello flash\nsecond line\n" and f.get("home/notes") == b"written with vi\n" and f.get("etc/hamsh.rc") == b"echo rc-ran-from-flash\n",
          "... the text files are what the shell and vi wrote")
    check(f.get("hello.bin") == hello and f.get("vi.bin") == vi and f.get("put.bin") == blob, "... hello.bin, vi.bin and put.bin are byte for byte the originals")
    check(sorted(f) == ["etc", "etc/hamsh.rc", "hello", "hello.bin", "home", "home/notes", "put.bin", "vi.bin"], "... and nothing else is there (%d names)" % len(f))

    # ---------------------------------------------------------------- 2
    print("[flash] --- run 2: the same chip after the reset", flush=True)
    r = Run(img1)
    check("file system mounted at /n/flash" in r.boot, "boot: the file system is mounted at /n/flash")
    check("rc-ran-from-flash" in r.boot, "the shell ran /n/flash/etc/hamsh.rc at its start (through /etc)")
    o = r.sh("cat /n/flash/hello")
    check("hello flash\nsecond line\n" in o, "the text file is there")
    o = r.sh("/n/flash/hello.bin two")
    check("hello from a loaded program" in o and "arg: two" in o, "the program on the flash runs")
    o = r.sh("cat /home/notes")
    check("written with vi" in o, "/home is /n/flash/home: the note written with vi")
    o = r.sh("cat /proc/self/ns")
    check("bind '#n' /n/flash" in o and "bind '#n/home' /home" in o and "bind -bc '#n/etc' /etc" in o, "/proc/self/ns shows the three binds")
    o = r.sh("cat /etc/passwd")
    check("live:x:1:1" in o, "/etc is a union: passwd still comes from RAM")
    o = r.sh("echo made-in-etc > /etc/w9new ; cat /n/flash/etc/w9new ; rm /etc/w9new ; ls /n/flash/etc")
    check("\nmade-in-etc\n" in o and "w9new" not in o.split("ls /n/flash/etc")[-1],
          "a new file under /etc lands on the flash (the union's -c member)")
    s = hm9p.Session(r.tr)
    c = s.start("/")
    check(c.read("/n/flash/put.bin") == blob, "9P get: the 20000 bytes put before the reset")
    check(c.read("/n/flash/vi.bin") == vi, "9P get: vi.bin is the build's vi")
    s.end()
    r.tr.read_until(b"hamsh$ ", 20)
    time.sleep(0.3)
    r.sh("echo third line >> /n/flash/hello")
    r.sh("rm /n/flash/vi.bin")
    r.sh("cp /n/flash/put.bin /n/flash/home/copy")
    o = r.sh("cat /dev/flashctl")
    check("fs norfs, mounted at /n/flash" in o and "sectors 256" in o, "/dev/flashctl: mounted, sector counts")
    # the board's default runlevel (docs/services.md): where /etc has a flash member it is kept there
    o = r.sh("init default 2 ; init default ; runlevel")
    check("init: default runlevel 2 written to /etc/runlevel on the flash (/n/flash/etc/runlevel); it takes effect at the next boot" in o
          and "default runlevel 2 (/etc/runlevel, on the flash)" in o and "\nrunlevel 3\n" in o,
          "init default 2: written to the flash member of /etc; init default says so; the level now is still 3")
    check(r.halt_and_save(img2), "halt; saved")
    f, problems, im = pc(img2)
    check(f.get("etc/runlevel") == b"2\n", "tools/norfs.py: etc/runlevel on the chip is \"2\"")
    r = Run(img2)
    o = r.sh("runlevel ; init default")
    check("\nrunlevel 2\n" in o and "default runlevel 2 (/etc/runlevel, on the flash)" in o, "the same chip after a reset: the boot shell entered runlevel 2")
    check(r.halt_and_save(os.path.join(W, "chip2b.img")), "halt")
    check(not problems and f.get("hello") == b"hello flash\nsecond line\nthird line\n" and "vi.bin" not in f and f.get("home/copy") == blob,
          "tools/norfs.py: the append, the rm and the copy of run 2 are on the chip, checksums good")

    # ---------------------------------------------------------------- 3
    print("[flash] --- run 3: a chip image built on the PC", flush=True)
    src = os.path.join(W, "pcdir")
    subprocess.run(["rm", "-rf", src])
    os.makedirs(os.path.join(src, "docs", "deep"))
    os.makedirs(os.path.join(src, "etc"))
    open(os.path.join(src, "readme"), "w").write("made on the PC\n")
    open(os.path.join(src, "docs", "deep", "data.bin"), "wb").write(blob)
    open(os.path.join(src, "hello"), "wb").write(hello)
    open(os.path.join(src, "etc", "hamsh.rc"), "w").write("echo pc-made-rc\n")
    open(os.path.join(src, "exact"), "wb").write(blob[:4048])
    rc = norfs.main(["build", src, img3, "--size", str(SIZE)])
    check(rc == 0, "tools/norfs.py build: a 1 MB image from a directory")
    r = Run(img3)
    check("file system mounted at /n/flash" in r.boot and "pc-made-rc" in r.boot, "the kernel mounts it; its start-up script ran")
    o = r.sh("cat /n/flash/readme")
    check("made on the PC\n" in o, "cat of a small file")
    o = r.sh("/n/flash/hello three")
    check("hello from a loaded program" in o and "arg: three" in o, "the program in the image runs")
    o = r.sh("wc < /n/flash/docs/deep/data.bin")
    check("20000" in o, "wc of the 20000-byte file two directories down")
    s = hm9p.Session(r.tr)
    c = s.start("/")
    check(c.read("/n/flash/docs/deep/data.bin") == blob and c.read("/n/flash/exact") == blob[:4048], "9P get: both binary files byte for byte")
    s.end()
    r.tr.read_until(b"hamsh$ ", 20)
    time.sleep(0.3)
    # the device full: copies of the shell (1 MB of flash) until one is refused
    o = r.sh("cp /bin/hamsh /n/flash/s1 ; cp /bin/hamsh /n/flash/s2 ; cp /bin/hamsh /n/flash/s3 ; cp /bin/hamsh /n/flash/s4", 300)
    check("cp: write: no space left on the flash" in o and "kernel's memory" not in o, "the device filled with copies of the shell: the writer is told `no space left on the flash`")
    r.sh("rm /n/flash/s1 /n/flash/s2 /n/flash/s3 /n/flash/s4", 120)
    o = r.sh("echo room again > /n/flash/room ; cat /n/flash/room ; rm /n/flash/room")
    check("room again\n" in o, "... and after rm there is room again")
    r.sh("echo added by the kernel >> /n/flash/readme")
    r.sh("rm /n/flash/exact")
    check(r.halt_and_save(img3b), "halt; saved")
    f, problems, im = pc(img3b)
    check(not problems and f.get("readme") == b"made on the PC\nadded by the kernel\n" and "exact" not in f and f.get("docs/deep/data.bin") == blob,
          "tools/norfs.py reads what the kernel made of its image")

    # ---------------------------------------------------------------- 4
    print("[flash] --- run 4: a chip that holds something else", flush=True)
    foreign = bytearray(b"\xFF" * SIZE)
    foreign[0:512] = bytes((i * 13 + 1) & 255 for i in range(512))             # "a boot sector"
    foreign[0x40000:0x40000 + 3000] = bytes((i * 7) & 255 for i in range(3000))
    open(img4, "wb").write(foreign)
    r = Run(img4)
    check("not mounted (no Hamnix Micro flash file system on the device)" in r.boot, "boot: not mounted")
    o = r.sh("mkflashfs")
    check("mkflashfs: not done" in o and "mkflashfs -f erases" in o, "mkflashfs without -f is refused")
    check("the device is not blank: it holds data that is not a Hamnix Micro flash file system" in o, "... with the reason: not blank, not a norfs")
    r.sh("cp /bin/hello /dev/flash")
    r.sh("echo check > /dev/flashctl")
    o = r.sh("cat /dev/flashctl")
    check("content not blank, not a norfs" in o and "programs 0, erases 0" in o, "a write to /dev/flash without `rawon` is refused; /dev/flashctl: not blank, not a norfs; programs 0, erases 0")
    check(r.halt_and_save(img4b), "halt; saved")
    check(open(img4b, "rb").read() == bytes(foreign), "the chip is byte for byte what it was: boot, the refused mkflashfs and the refused write changed nothing")
    r = Run(img4)
    o = r.sh("mkflashfs -f", 120)
    check("mkflashfs: done" in o, "mkflashfs -f: done")
    r.sh("echo now a file system > /n/flash/f")
    o = r.sh("cat /n/flash/f")
    check("now a file system\n" in o, "... and it takes a file")
    # the raw device: an image written over it from the host (a restore)
    o = r.sh("echo unmount > /dev/flashctl ; echo rawon > /dev/flashctl ; cat /dev/flashctl")
    check("fs not mounted" in o and "raw writes allowed" in o, "unmount; rawon")
    part = open(img3, "rb").read()[:10 * 4096]          # the PC-built image's used sectors
    s = hm9p.Session(r.tr)
    c = s.start("/")
    c.write("/dev/flash", part, create=False)
    back = c.read("/dev/flash")
    check(len(back) == SIZE and back[:len(part)] == part, "9P put of an image's first 10 sectors to /dev/flash; /dev/flash read back whole (1 MB)")
    s.end()
    r.tr.read_until(b"hamsh$ ", 20)
    time.sleep(0.3)
    r.sh("echo rawoff > /dev/flashctl ; echo mount > /dev/flashctl")
    o = r.sh("cat /n/flash/readme")
    check("made on the PC\n" in o, "mount: the restored image's files are there")
    check(r.halt_and_save(img4b), "halt; saved")
    f, problems, im = pc(img4b)
    check(not problems and f.get("docs/deep/data.bin") == blob and "f" not in f, "tools/norfs.py: the restored image, checksums good")
    print("[flash] %d checks, %d failed" % (checks, fails), flush=True)
    return fails


if __name__ == "__main__":
    rc = 99
    try:
        rc = main()
    except (hm9p.P9Error, OSError, ValueError, KeyError) as e:
        print("[flash] FAIL: the session stopped: %s" % e, flush=True)
    finally:
        for p in runs:              # an emulator a failed run left behind would spin for ever
            if p.poll() is None:
                p.kill()
    sys.exit(rc)
