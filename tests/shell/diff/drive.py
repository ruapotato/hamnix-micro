#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""drive.py [--tcp HOST:PORT | --qemu ELF [--machine M]] SESSION OUT

Types a session at the shell, one command at a time, and writes what each
command printed and the status it left, as blocks:

    === the command
    its output
    --- status N

After every command the driver types `echo QQQ-K $status` and waits for the
answer, so the output of command K is what the console printed between
answer K-1 and answer K.  Session lines:

    COMMAND            typed, then the mark
    !nowait COMMAND    typed without a mark (a line of a multi-line block)
    !keys TEXT         bytes without Enter; \\xNN, \\r, \\n, \\t, \\e escapes
                       (when the line before ended, sent once the prompt is back)
    !sleep SECONDS     the PC's time: only where nothing can be typed at
                       the shell (a program in the foreground reads the keys)
    !gsleep SECONDS    the board's time: the shell itself sleeps (a line of
                       the language, no process, $status as it was) and the
                       driver waits for the answer to a mark typed after it;
                       neither is recorded (they are two lines of the
                       shell's history, though: not before a command that
                       prints history numbers).  For work the board does in the
                       background after a command has returned (a process
                       ending, the supervisor's turn): however slow the PC
                       is, the board has had that long
    !limit SECONDS     how long the following commands may take (default 20)
    !mask              the next command's output with every number as N
                       (memory sizes, process numbers, times)
    !nout              the next command's output left out (status only)
    !unnest            type `exit` until the first shell answers again
    # comment

A command that does not answer in time is recorded as `--- TIMEOUT`; the
driver then types Ctrl-C, waits for the mark typed ahead to be answered and
the prompt to come back, and types Enter; if the mark is not answered in 5 s,
Ctrl-C and Enter.  What the console prints after the timeout is the next
command's.  Exit status 0 always (the comparison
is compare.py's); 2 when the shell never showed its first prompt."""
import os, re, select, socket, subprocess, sys, time

args = sys.argv[1:]
tcp = elf = None
machine = "mps2-an500"
while args and args[0].startswith("--"):
    o = args.pop(0)
    if o == "--tcp": tcp = args.pop(0)
    elif o == "--qemu": elf = args.pop(0)
    elif o == "--machine": machine = args.pop(0)
    else: sys.exit("drive.py: option " + o + "?")
session, outpath = args
MAXLOG = 8 << 20          # a console that prints without end is cut here

if tcp:
    host, port = tcp.rsplit(":", 1)
    for _ in range(240):
        try:
            s = socket.create_connection((host, int(port)), timeout=5); break
        except OSError:
            time.sleep(0.25)
    else:
        sys.exit("drive.py: cannot connect")
    rfd = wfd = s.fileno()
    send = s.sendall
    proc = None
else:
    proc = subprocess.Popen([os.environ.get("QEMU", "qemu-system-arm"), "-M", machine, "-nographic",
                             "-monitor", "none", "-serial", "stdio", "-no-reboot", "-kernel", elf],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    rfd = proc.stdout.fileno()
    send = lambda b: (proc.stdin.write(b), proc.stdin.flush())

buf = bytearray()
raw = open(outpath + ".raw", "wb")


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
        buf.extend(d); raw.write(d); raw.flush()
    return True


def wait(pattern, limit, start=0):
    end = time.time() + limit
    rx = re.compile(pattern)
    while True:
        m = rx.search(buf, start)
        if m:
            return m
        if time.time() > end:
            return None
        pump(0.1)


def unescape(t):
    t = t.replace("\\e", "\x1b").replace("\\r", "\r").replace("\\n", "\n").replace("\\t", "\t")
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), t).encode("latin-1")


def clean(b):
    t = b.decode("latin-1")
    t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)
    lines = []
    for l in t.replace("\r\n", "\n").split("\n"):
        segs = [x for x in l.split("\r") if x]
        l = segs[-1] if segs else ""
        while "\b" in l:
            l = re.sub(r"[^\b]?\b", "", l, count=1)
        lines.append(l.rstrip())
    return [l for l in lines if "echo QQQ-" not in l and "LVL[" not in l and "GGG-" not in l and '__import__("time").sleep(' not in l]


out = open(outpath, "w")
if not wait(rb"hamsh\$ ", 120):
    out.write("--- NO PROMPT\n"); sys.exit(2)
for _ in range(10): pump(0.1)
# Bytes typed while the shell starts can be lost, all or some of them: a
# line that came through in part was a history entry of its own, so the
# history numbers of the session (shell.ses: `history | tail -3`) depended
# on how the start went.  First wait until the line editor echoes what is
# typed, without Enter, and kill that line (Ctrl-U: not recorded).
for _ in range(40):
    p0 = len(buf)
    send(b"zq")
    if wait(rb"zq", 1, p0): break
    send(b"\x15")
send(b"\x15")
for _ in range(3): pump(0.1)
# the first line typed can be lost while the shell starts: say who the
# first shell is until it answers
for _ in range(8):
    p0 = len(buf)
    send(b'parentmark = "p"\r')
    for _ in range(3): pump(0.1)
    send(b'echo "LVL[$parentmark]"\r')
    if wait(rb"LVL\[p\]\r?\n", 4, p0): break
else:
    out.write("--- NO ANSWER FROM THE FIRST SHELL\n"); sys.exit(2)
for _ in range(3): pump(0.1)
pos = len(buf)
limit = 20.0
mode = ""
k = 0
g = 0
pending = []
keys_fresh = True          # the shell is at the start of a line (for !keys)
for line in open(session):
    line = line.rstrip("\n")
    if not line.strip() or line.startswith("#"):
        continue
    if line.startswith("!sleep "):
        t = time.time() + float(line[7:])
        while time.time() < t: pump(0.05)
        continue
    if line.startswith("!gsleep "):
        g += 1
        p0 = len(buf)
        send(b'__import__("time").sleep(%s)\r' % line[8:].strip().encode())
        send(b"echo GGG-%d\r" % g)
        wait(rb"\nGGG-%d\r?\n" % g, 60, p0)
        # (what the shell printed meanwhile, a job's "Done" line, is the
        # next command's output as before; the two typed lines and the
        # mark's answer are left out by clean())
        continue
    if line.startswith("!limit "):
        limit = float(line[7:]); continue
    if line == "!unnest":
        # leave shells started inside the first one (a script without an
        # `exit`, `newshell`): only the first shell has $parentmark
        for _ in range(4):
            p0 = len(buf)
            send(b'echo "LVL[$parentmark]"\r')
            m = wait(rb"LVL\[(p?)\]\r?\n", 8, p0)
            if not m:
                send(b"\x03"); pump(0.5); continue
            if m.group(1): break
            send(b"exit\r")
            for _ in range(10): pump(0.1)
        pending.append(line); continue
    if line in ("!mask", "!nout"):
        mode = line; continue
    if line.startswith("!keys "):
        keys = unescape(line[6:])
        if keys_fresh:
            # the line before ended: wait (5 s at most) for the prompt, so
            # that what is typed next reaches the line editor and not the
            # line still running (a Ctrl-C typed ahead interrupted it,
            # shell.ses #232, when the shell was slow)
            t = time.time() + 5
            while time.time() < t and not re.search(rb"\$ $", bytes(buf[-8:])):
                pump(0.05)
        send(keys); pending.append(line); pump(0.15)
        keys_fresh = keys[-1:] in (b"\r", b"\x15", b"\x03")
        continue
    if line.startswith("!nowait "):
        send(line[8:].encode() + b"\r"); pending.append(line); pump(0.15); keys_fresh = True; continue
    k += 1
    keys_fresh = True
    send(line.encode() + b"\r")
    # the mark goes only when the line's own echo has come back: a program
    # that reads the console must not get the mark as its input
    t0 = time.time()
    while time.time() - t0 < 0.05: pump(0.02)
    send(b"echo QQQ-%d $status\r" % k)
    m = wait(rb"QQQ-%d (-?[0-9]+)\r?\n" % k, limit, pos)
    for p in pending: out.write("=== " + p + "\n")
    pending = []
    out.write("=== " + line + "\n")
    if m:
        for l in clean(bytes(buf[pos:m.start()])):
            if mode == "!mask":
                l = re.sub(r"0x[0-9a-fA-F]+", "N", l)
                l = re.sub(r"-?[0-9]+(\.[0-9]+)?", "N", l)
                l = re.sub(r"\s+", " ", l).strip()
                # The reaper thread runs below every process and is woken
                # by every process's end (to give back its kernel stack)
                # and once a second: whether it has had its turn when ps
                # looks is timing, not an answer (README.md).
                l = re.sub(r"^N N ready (N kern N N N N reaper)$", r"N N wait \1", l)
            if l and mode != "!nout": out.write(l + "\n")
        mode = ""
        out.write("--- status %s\n" % m.group(1).decode())
        pos = m.end()
    else:
        for l in clean(bytes(buf[pos:])):
            if l: out.write(l + "\n")
        out.write("--- TIMEOUT\n")
        # What the console prints from here on belongs to the next command:
        # Ctrl-C (the kernel's "^C"), the answer to the mark typed ahead,
        # the prompt, and an empty line's prompt.  A second Ctrl-C (with
        # Enter, for a program that reads the console) only when the shell
        # has not answered the mark within 5 s: it used to follow the first
        # after whatever output came first, and then found the shell at the
        # prompt, or still finishing the interrupted line (tools.ses,
        # ptest block).
        pos = len(buf)
        send(b"\x03")
        m2 = wait(rb"QQQ-%d (-?[0-9]+)\r?\n[^\n]*\$ " % k, 5, pos)
        if m2:
            send(b"\r")
            wait(rb"\n[^\n]*\$ ", 5, m2.end())
        else:
            send(b"\x03\r"); pump(0.5)
    out.flush()
if proc:
    proc.kill(); proc.wait()
