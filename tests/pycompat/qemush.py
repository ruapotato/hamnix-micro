# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""qemush.py -- the Hamnix Micro QEMU board with a card, its shell on a pipe
(used by run.py and bench.py)."""
import os, re, select, subprocess, time


class Emu:
    def __init__(self, elf, machine, img, sdaddr="0x20200000", icount=False):
        cmd = [os.environ.get("QEMU", "qemu-system-arm"), "-M", machine,
               "-nographic", "-monitor", "none", "-serial", "stdio", "-no-reboot",
               "-device", "loader,file=%s,addr=%s" % (img, sdaddr), "-kernel", elf]
        if icount:
            # the guest's clock counts instructions: 1 ms = 1,000,000
            cmd[1:1] = ["-icount", "shift=0,sleep=off"]
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, bufsize=0)
        self.buf = bytearray()

    def send(self, b):
        try:
            self.p.stdin.write(b)
            self.p.stdin.flush()
        except OSError:
            pass

    def pump(self, t):
        r, _, _ = select.select([self.p.stdout.fileno()], [], [], t)
        if not r:
            return False
        try:
            d = os.read(self.p.stdout.fileno(), 65536)
        except OSError:
            d = b""
        if not d:
            time.sleep(0.05)
            return False
        self.buf.extend(d)
        return True

    def wait(self, pattern, limit, start=0):
        end = time.time() + limit
        rx = re.compile(pattern)
        while True:
            m = rx.search(self.buf, start)
            if m:
                return m
            if time.time() > end or self.p.poll() is not None:
                return None
            self.pump(0.05)

    def start(self):
        if not self.wait(rb"hamsh\$ ", 120):
            return False
        for _ in range(10):
            self.pump(0.1)
        for _ in range(40):
            p0 = len(self.buf)
            self.send(b"zq")
            if self.wait(rb"zq", 1, p0):
                break
            self.send(b"\x15")
        self.send(b"\x15")
        for _ in range(8):
            p0 = len(self.buf)
            self.send(b'parentok = "ok"\r')
            for _ in range(3):
                self.pump(0.1)
            self.send(b'echo "LVL[$parentok]"\r')
            if self.wait(rb"LVL\[ok\]\r?\n", 4, p0):
                return True
        return False

    def stop(self):
        try:
            self.p.kill()
            self.p.wait(5)
        except Exception:
            pass


def clean(b):
    t = b.decode("utf-8", "replace")
    t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)
    lines = []
    for l in t.replace("\r\n", "\n").split("\n"):
        segs = [x for x in l.split("\r") if x]
        l = segs[-1] if segs else ""
        while "\b" in l:
            l = re.sub(r"[^\b]?\b", "", l, count=1)
        lines.append(l.rstrip())
    return lines


