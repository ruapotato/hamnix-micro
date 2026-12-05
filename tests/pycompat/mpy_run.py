#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""mpy_run.py FIRMWARE [--icount] [--bench] FILE.py...

Runs Python files on MicroPython's QEMU port (ports/qemu, BOARD=MPS2_AN500:
the same Cortex-M7 machine as the Hamnix Micro QEMU board) through its raw
REPL, one emulator for all files, and prints each file's output between
`=== FILE` lines.  For comparing, not for the gate: MicroPython is not part
of this tree: git clone --depth 1 https://github.com/micropython/micropython; git submodule update --init --depth 1 lib/lwip lib/berkeley-db-1.xx; make -C mpy-cross; make -C ports/qemu BOARD=MPS2_AN500 FROZEN_MANIFEST= (arm-none-eabi-gcc on PATH).

  --icount  run QEMU with -icount shift=0,sleep=off: the guest's clock counts
            instructions (1 ms = 1,000,000 instructions)
  --compare compare each file's output with FILE.exp (as run.py does) and
            print PASS/FAIL lines and the pass rate instead of the outputs
  --bench   also print `@@T US` per file: time.ticks_us() before the file was
            sent (so its compilation is counted) and after it ran"""
import os, re, select, subprocess, sys, time

args = sys.argv[1:]
if not args:
    sys.exit(__doc__)
fw = args.pop(0)
icount = bench = compare = False
files = []
for a in args:
    if a == "--icount":
        icount = True
    elif a == "--compare":
        compare = True
    elif a == "--bench":
        bench = True
    else:
        files.append(a)
cmd = [os.environ.get("QEMU", "qemu-system-arm"), "-M", "mps2-an500", "-nographic", "-monitor", "none",
       "-serial", "stdio", "-no-reboot", "-semihosting", "-kernel", fw]
if icount:
    cmd[1:1] = ["-icount", "shift=0,sleep=off"]
p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
buf = bytearray()


def pump(t):
    r, _, _ = select.select([p.stdout.fileno()], [], [], t)
    if r:
        d = os.read(p.stdout.fileno(), 65536)
        if d:
            buf.extend(d)


def wait(pat, limit, start=0):
    end = time.time() + limit
    rx = re.compile(pat, re.S)
    while time.time() < end:
        m = rx.search(buf, start)
        if m:
            return m
        pump(0.05)
    return None


def send(b):
    # the emulated UART takes a small FIFO: send in short pieces
    for i in range(0, len(b), 64):
        p.stdin.write(b[i:i + 64])
        p.stdin.flush()
        time.sleep(0.005)


def raw_exec(src, limit=600):
    pos = len(buf)
    send(src.encode() + b"\x04")
    m = wait(rb"OK(.*?)\x04(.*?)\x04>", limit, pos)
    if not m:
        return None, "TIMEOUT"
    return m.group(1).decode("utf-8", "replace"), m.group(2).decode("utf-8", "replace")


wait(rb">>> ", 30)
send(b"\r\x03\x03\x01")
if not wait(rb"raw REPL; CTRL-B to exit\r\n>", 10):
    sys.exit("mpy_run.py: no raw REPL")
npass = 0
for f in files:
    src = open(f).read()
    if not compare:
        print("=== " + f)
    if bench:
        raw_exec("import time\n_t0 = time.ticks_us()\n")
    out, err = raw_exec(src)
    text = (out or "") + (("ERR: " + err) if err else "")
    text = text.replace("\r\n", "\n")
    if compare:
        got = [l.rstrip() for l in text.rstrip("\n").split("\n")]
        exp = [l.rstrip() for l in open(f[:-3] + ".exp").read().rstrip("\n").split("\n")]
        ok = got == exp
        npass += ok
        print("%-5s %s" % ("PASS" if ok else "FAIL", f), flush=True)
    else:
        sys.stdout.write(text)
    if bench:
        o2, _ = raw_exec("print('@@T', time.ticks_diff(time.ticks_us(), _t0))\n")
        sys.stdout.write((o2 or "@@T ?\n").replace("\r\n", "\n"))
    # a fresh interpreter state for the next file
    raw_exec("import sys\nfor _k in list(globals()):\n  if not _k.startswith('__'): del globals()[_k]\n")
p.kill()
if compare:
    print("[mpy] %d of %d pass (%.1f%%)" % (npass, len(files), 100.0 * npass / max(1, len(files))))
