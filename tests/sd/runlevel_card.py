#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""runlevel_card.py BUILD_DIR MACHINE

The board's default runlevel kept on the card (docs/services.md): for a
board whose /etc is memory (the Teensy 4.1: no flash file system, and the
loader erases the chip), `init default N` writes /sd/etc/runlevel, and the
boot shell takes its level from there when /etc/runlevel does not name one.

The QEMU boards' card is a FAT image loaded into RAM before the kernel
starts.  Four emulator runs:

  1  the build's card: default 3 (built in); `init default 4` makes /sd/etc
     and writes the file; the level now does not change.  The card's sectors
     are saved from the emulator's memory (QMP pmemsave)
  -  the saved card on the PC: mtools reads etc/runlevel
  2  a new emulator (the device re-imaged: nothing of run 1 but the card):
     the boot shell enters 4 by itself; /etc/runlevel, if it names a level,
     comes first
  3  a card written on the PC (mtools), never seen by the device: level 2
  4  no card: `init default N` fails and says what is missing; the level is
     3; the boot shell was not kept waiting

Exit status 0 if every check passed."""
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import hm9p  # noqa: E402

B, MACHINE = sys.argv[1], sys.argv[2]
QEMU = os.environ.get("QEMU", "qemu-system-arm")
BASE, SIZE = 0x20200000, 2 << 20
W = os.path.join(B, "runlevel-card")
fails = 0
runs = []


def check(cond, msg):
    global fails
    print(("[card] ok: " if cond else "[card] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


class Run:
    def __init__(self, card):
        self.sock = os.path.join(W, "qmp.sock")
        if os.path.exists(self.sock):
            os.unlink(self.sock)
        argv = [QEMU, "-M", MACHINE, "-nographic", "-monitor", "none", "-serial", "stdio", "-no-reboot", "-no-shutdown",
                "-qmp", "unix:%s,server=on,wait=off" % self.sock, "-kernel", os.path.join(B, "hmicro.elf")]
        if card:
            argv += ["-device", "loader,file=%s,addr=0x%x" % (card, BASE)]
        t0 = time.time()
        self.tr = hm9p.Transport.command(argv)
        runs.append(self.tr.proc)
        self.boot = self.tr.read_until(b"hamsh$ ", 90).decode("latin-1")
        self.boot_s = time.time() - t0
        self.boot += self.tr.read_until(b"ed-readline-first", 30).decode("latin-1")

    def sh(self, cmd, timeout=60):
        self.tr.write(cmd.encode() + b"\r")
        self.tr.write(b"wc < /dev/null\r")
        return self.tr.read_until(b"0 0 0", timeout).decode("latin-1").replace("\r", "")

    def end(self, save=None):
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
        r = {"return": 0}
        if save:
            r = cmd("pmemsave", val=BASE, size=SIZE, filename=os.path.abspath(save))
        try:
            cmd("quit")
        except Exception:
            pass
        q.close()
        self.tr.proc.wait(timeout=20)
        return "return" in r


def main():
    os.makedirs(W, exist_ok=True)
    card0 = os.path.join(B, "sd.img")
    card1, card3 = os.path.join(W, "card-after-run1.img"), os.path.join(W, "card-pc.img")

    print("[card] --- run 1: the build's card", flush=True)
    r = Run(card0)
    o = r.sh("runlevel ; init default")
    check("\nrunlevel 3\n" in o and "default runlevel 3 (built in: no /etc/runlevel, no /sd/etc/runlevel)" in o,
          "no file anywhere: the level is 3, and `init default` says it is the built-in one")
    o = r.sh("init default 4")
    check("init: default runlevel 4 written to /sd/etc/runlevel on the card; it takes effect at the next boot" in o,
          "init default 4: says it wrote /sd/etc/runlevel on the card and that it takes effect at the next boot")
    o = r.sh("cat /sd/etc/runlevel ; runlevel ; init default")
    check("\n4\n" in o and "\nrunlevel 3\n" in o and "default runlevel 4 (/sd/etc/runlevel, on the card)" in o,
          "/sd/etc was made, the file holds 4; the level now is still 3; `init default` names the card")
    o = r.sh("init default 0 ; init default 6 ; init default x ; init default 44 ; cat /sd/etc/runlevel")
    check(o.count("the default runlevel is 1..5 (init default N)") == 4 and "\n4\n" in o,
          "init default 0, 6, x, 44 are refused and the file is as it was")
    check(r.end(card1), "halt; the card's sectors saved from the emulator")
    m = subprocess.run(["mtype", "-i", card1, "::etc/runlevel"], capture_output=True, text=True)
    check(m.returncode == 0 and m.stdout == "4\n", "the saved card on the PC (mtools): etc/runlevel is \"4\" (%r)" % (m.stdout or m.stderr))
    m = subprocess.run(["mdir", "-b", "-i", card1, "::etc"], capture_output=True, text=True)
    check(m.returncode == 0 and "::/etc/runlevel" in m.stdout, "... and etc is a directory mtools lists (the device made it: FAT mkdir)")

    print("[card] --- run 2: a new emulator with that card (the device re-imaged)", flush=True)
    r = Run(card1)
    o = r.sh("runlevel ; init default")
    check("\nrunlevel 4\n" in o and "default runlevel 4 (/sd/etc/runlevel, on the card)" in o, "the boot shell entered runlevel 4 by itself")
    check("entering runlevel" not in r.boot, "... without a word at boot")
    o = r.sh("echo 2 > /etc/runlevel ; init default")
    check("default runlevel 2 (/etc/runlevel, in memory: until the next restart; then 4 from /sd/etc/runlevel)" in o,
          "/etc/runlevel comes first when it names a level; `init default` says that it is in memory and what follows it")
    r.tr.write(b"exit\r")
    r.tr.read_until(b"starting another", 30)
    r.tr.read_until(b"ed-readline-first", 30)
    o = r.sh("runlevel ; rm /etc/runlevel ; init default 3 ; init default")
    check("\nrunlevel 2\n" in o and "default runlevel 3 (/sd/etc/runlevel, on the card)" in o,
          "the next boot shell entered 2 (/etc/runlevel first); init default 3 puts the card back to 3")
    check(r.end(), "halt")

    print("[card] --- run 3: a card written on the PC", flush=True)
    subprocess.run(["cp", card0, card3], check=True)
    rl = os.path.join(W, "runlevel")
    open(rl, "w").write("2\n")
    ok = subprocess.run(["mmd", "-i", card3, "::etc"]).returncode == 0 and subprocess.run(["mcopy", "-i", card3, rl, "::etc/runlevel"]).returncode == 0
    check(ok, "mtools: etc/runlevel = 2 on a copy of the build's card")
    r = Run(card3)
    o = r.sh("runlevel ; init default")
    check("\nrunlevel 2\n" in o and "default runlevel 2 (/sd/etc/runlevel, on the card)" in o, "the boot shell entered runlevel 2")
    check(r.end(), "halt")

    print("[card] --- run 4: no card", flush=True)
    r = Run(None)
    o = r.sh("runlevel ; init default ; init default 5")
    check("\nrunlevel 3\n" in o and "default runlevel 3 (built in" in o
          and "init: default: nowhere to keep it: /etc has no flash member (no /n/flash/etc) and there is no card at /sd" in o,
          "the level is 3; init default 5 fails and says what is missing")
    o = r.sh("init default 5 ; echo st=$status")
    check("st=1" in o, "... with status 1")
    check(r.end(), "halt")
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:           # a run that did not answer
        print("[card] FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        rc = 1
    finally:
        for p in runs:
            if p.poll() is None:
                p.kill()
    sys.exit(rc)
