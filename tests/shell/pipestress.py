#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""pipestress.py [options] OUT

Runs pipelines at the shell, in loops of the shell's own, and watches for
one that never finishes (docs/handbook.md 6.8: the pipeline hang).

  --qemu ELF [--machine M] [--icount]   a QEMU board (icount: the
                                        instruction counter as the clock)
  --tcp HOST:PORT                       a console on a socket (Renode)
  --serial DEV                          a real board's serial port
  --count N        pipelines in all (default 2000)
  --batch N        pipelines per typed loop (default 100)
  --cmd TEXT       the pipeline (default "free | wc -l"); several --cmd
                   are run in turn inside each loop
  --stall S        no progress for S seconds is a hang (default 10)
  --keep-going     after a hang: Ctrl-C and go on (default: stop there)
  --limit S        stop after S seconds whatever the count (0: no limit)
  --line           type every pipeline as a line of its own, with its mark
                   typed while it runs (as tests/shell/diff/drive.py does),
                   instead of loops of the shell's
  --setup TEXT     a line typed once before the pipelines (several allowed),
                   e.g. "sleep 100000 &" for a background job meanwhile

Each pipeline is followed by `echo PS-K` inside the loop; the driver counts
the marks.  On a hang it sends Ctrl-\\ (0x1C), which makes the kernel print
the thread table, the wait queues, the pipes and the scheduler's event ring
(kernel/kdump.ad), and copies that into OUT.  Exit status: 0 when every
pipeline finished, 1 on a hang, 2 when the shell never answered."""
import os, re, select, socket, subprocess, sys, time

args = sys.argv[1:]
elf = tcp = dev = None
machine = "mps2-an500"
icount = False
count, batch, stall, limit = 2000, 100, 10.0, 0.0
cmds = []
keep = False
line = False
setup = []
while args and args[0].startswith("--"):
    o = args.pop(0)
    if o == "--qemu": elf = args.pop(0)
    elif o == "--machine": machine = args.pop(0)
    elif o == "--icount": icount = True
    elif o == "--tcp": tcp = args.pop(0)
    elif o == "--serial": dev = args.pop(0)
    elif o == "--count": count = int(args.pop(0))
    elif o == "--batch": batch = int(args.pop(0))
    elif o == "--cmd": cmds.append(args.pop(0))
    elif o == "--stall": stall = float(args.pop(0))
    elif o == "--limit": limit = float(args.pop(0))
    elif o == "--keep-going": keep = True
    elif o == "--line": line = True
    elif o == "--setup": setup.append(args.pop(0))
    else: sys.exit("pipestress.py: option " + o + "?")
if not cmds:
    cmds = ["free | wc -l"]
(outpath,) = args
out = open(outpath, "w")
raw = open(outpath + ".raw", "wb")
proc = None

if tcp:
    host, port = tcp.rsplit(":", 1)
    for _ in range(240):
        try:
            s = socket.create_connection((host, int(port)), timeout=5); break
        except OSError:
            time.sleep(0.25)
    else:
        sys.exit("pipestress.py: cannot connect")
    rfd = s.fileno()
    send = s.sendall
elif dev:
    import termios, tty
    fd = os.open(dev, os.O_RDWR | os.O_NOCTTY)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    rfd = fd

    def send(b):
        # a real board's line discipline: not faster than it can echo
        for i in range(0, len(b), 16):
            os.write(fd, b[i:i + 16]); time.sleep(0.002)
else:
    q = [os.environ.get("QEMU", "qemu-system-arm"), "-M", machine, "-nographic",
         "-monitor", "none", "-serial", "stdio", "-no-reboot", "-kernel", elf]
    if icount:
        q[1:1] = ["-icount", "shift=5,sleep=off"]
    proc = subprocess.Popen(q, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, bufsize=0)
    rfd = proc.stdout.fileno()
    send = lambda b: (proc.stdin.write(b), proc.stdin.flush())

buf = bytearray()
MAXLOG = 64 << 20


def pump(t):
    r, _, _ = select.select([rfd], [], [], t)
    if not r:
        return False
    try:
        d = os.read(rfd, 65536)
    except OSError:
        d = b""
    if not d:
        time.sleep(0.05)
        return False
    if len(buf) < MAXLOG:
        buf.extend(d)
    raw.write(d); raw.flush()
    return True


def wait(pattern, t, start=0):
    end = time.time() + t
    rx = re.compile(pattern)
    while True:
        m = rx.search(buf, start)
        if m:
            return m
        if time.time() > end:
            return None
        pump(0.1)


def finish(rc):
    out.flush()
    if proc:
        try:
            proc.kill(); proc.wait(5)
        except Exception:
            pass
    sys.exit(rc)


# a board that is already up shows its prompt again for an empty line
for _ in range(60 if proc else 30):
    if wait(rb"hamsh\$ ", 2):
        break
    if not proc:
        send(b"\r")
else:
    out.write("NO PROMPT\n"); finish(2)
for _ in range(8): pump(0.1)
for _ in range(8):
    p0 = len(buf)
    send(b"echo PSREADY\r")
    if wait(rb"\nPSREADY", 4, p0): break
else:
    out.write("NO ANSWER\n"); finish(2)
for _ in range(5): pump(0.1)
for k, l in enumerate(setup):
    p0 = len(buf)
    send(l.encode() + b"\r")
    for _ in range(5): pump(0.1)
    send(b"echo PSSETUP-%d\r" % k)
    if not wait(rb"\nPSSETUP-%d" % k, 20, p0):
        out.write("setup line did not answer: %s\n" % l); finish(2)
for _ in range(5): pump(0.1)

done = 0
hangs = 0
t0 = time.time()
body = " ; ".join(c for c in cmds)
seq = 0
while done < count:
    if limit and time.time() - t0 > limit:
        break
    n = min(batch, count - done)
    seq += 1
    pos = len(buf)
    # the marks carry the loop's number, so a late mark of an earlier loop
    # is not counted again
    got = -1
    last = time.time()
    rx = re.compile(rb"PS-%d-([0-9]+)\r?\n" % seq)
    scan = pos
    if line:
        while got < n - 1:
            k = got + 1
            send(("%s\r" % body).encode())
            t1 = time.time()
            while time.time() - t1 < 0.03: pump(0.01)
            send(b"echo PS-%d-%d\r" % (seq, k))
            m = re.compile(rb"\nPS-%d-%d\r?\n" % (seq, k))
            while True:
                mm = m.search(buf, scan)
                if mm:
                    got = k; scan = mm.end(); last = time.time(); break
                if time.time() - last > stall:
                    break
                pump(0.05)
            if got != k:
                break
    else:
        send(("for i in range(%d) { %s ; echo PS-%d-$i }\r" % (n, body, seq)).encode())
    while got < n - 1:
        m = rx.search(buf, scan)
        if m:
            got = int(m.group(1)); scan = m.end(); last = time.time()
            continue
        if time.time() - last > stall:
            break
        pump(0.2)
    done += got + 1
    if got < n - 1:
        hangs += 1
        out.write("HANG after %d pipelines (loop %d, pipeline %d of it), %.0f s in\n" % (done, seq, got + 1, time.time() - t0))
        p0 = len(buf)
        send(b"\x1c")
        m = wait(rb"kdump end", 15, p0)
        for _ in range(5): pump(0.1)
        out.write(bytes(buf[p0:]).decode("latin-1").replace("\r", "") + "\n")
        out.flush()
        if not keep:
            out.write("RESULT %d pipelines, %d hang(s)\n" % (done, hangs)); finish(1)
        send(b"\x03"); pump(0.5); send(b"\x03\r")
        for _ in range(20): pump(0.1)
        p0 = len(buf)
        send(b"echo PSBACK\r")
        if not wait(rb"\nPSBACK", 20, p0):
            out.write("the shell did not come back after Ctrl-C\n")
            out.write("RESULT %d pipelines, %d hang(s)\n" % (done, hangs)); finish(1)
    else:
        # the prompt after the loop
        wait(rb"hamsh\$ ", stall, scan)
el = time.time() - t0
out.write("RESULT %d pipelines, %d hang(s), %.1f s\n" % (done, hangs, el))
print("pipestress: %d pipelines, %d hang(s), %.1f s" % (done, hangs, el))
finish(1 if hangs else 0)
