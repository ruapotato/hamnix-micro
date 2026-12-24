#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""fuzz_console.py ELF [--machine M] [--only NAME]

Bytes at the console that nobody typed, and the shell afterwards.  Every
case starts the image in QEMU, lets the stream in, waits for the line to
be quiet, types Ctrl-C and `echo`, and wants: the answer, and exactly one
`hamsh` in `ps`.

  echo-N     a PC terminal line left in its default mode (`cat /dev/ttyACM0`
             from a script, a program that opens the port and sets
             nothing): the PC echoes back everything the device prints, as
             Linux's line discipline does it (CR as CR LF, a control
             character as ^X), and the shell would take its own output as
             commands.  This is what started a second shell on the real
             Feather (docs/usb.md).  N: what is typed to start it.
  mm         what ModemManager sends to a port it does not know: "AT\\r"
             (mm-port-probe.c, twenty times, three seconds apart there) and
             its QCDM probe 7E 00 78 F0 7E, twice.
  echo-late-enter  the same with a command whose Enter is typed after the
             line editor has begun to answer and before the echo comes back:
             the Enter is typed, the CR LF of the echo behind it is not.
             (The clocks of the echo rule run 50 times slower in the echo
             cases, `ecslow 50`: this program is not a terminal line, and
             on a busy PC it answers late.)
  echo-redraw  the same, started by one typed letter: the line editor redraws
             the line with a leading CR, and its echo comes back on the same
             line.  On one line a CR there counts as the Enter of what was
             typed (the letter may run); nothing the device printed may.  (With
             two lines the CR's echo on the other line is not Enter:
             tests/usb/usb_test.py.)
  unmute     after an echo the line is muted; Ctrl-Q makes it heard again
             at once, and a command typed then runs
  repeat     a typed line that begins with what a program just printed:
             input, not an echo
  switch     `echofilter off` and `on` written to /dev/consctl
  mux-*      the host tool's handshake cut short, and a whole handshake
             followed by bytes that are no frames.
  mux-leave  the host tool's handshake, then bytes that are no frame, one
             every 5 ms for a second: the first ends the shared mode, the
             rest must be dropped (none may reach the shell), also while the
             thread that ends the mode is slow (`muxleavedelay 300` written
             to /dev/consctl first: the window is 300 ms wide, so the case
             does not depend on luck).  mux_test.py once found a ')' of a
             broken frame at the start of the shell's next line.
  paste-big  120 command lines (4 KB) in one write while the receive
             interrupt is slow (`rxirqspin 3000` to /dev/consctl: the sender
             is always ahead of it): every line must run, nothing may be
             thrown away (/proc/console `dropped` 0).  A pasted block once
             lost about 1 KB in make test, a few runs in a hundred, because
             the interrupt kept draining past the point where the console
             had asked to be held off, until its ring overflowed.
  random-S   2,000 random bytes, seed S (no Ctrl-D: an empty line's Ctrl-D
             is the end of the shell's input and init starts another).
"""
import os, random, re, select, subprocess, sys, time

args = sys.argv[1:]
elf = args.pop(0)
machine, only = "mps2-an500", None
while args:
    o = args.pop(0)
    if o == "--machine": machine = args.pop(0)
    elif o == "--only": only = args.pop(0)
    else: sys.exit("fuzz_console.py: " + o + "?")


class Emu:
    def __init__(self):
        self.p = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", os.environ.get("QEMU", "qemu-system-arm"), "-M", machine, "-nographic",
                                   "-monitor", "none", "-serial", "stdio", "-no-reboot", "-kernel", elf],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        self.buf = bytearray()
        self.fd = self.p.stdout.fileno()

    def send(self, b):
        try:
            self.p.stdin.write(b); self.p.stdin.flush()
        except OSError:
            pass

    def pump(self, t):
        """Read for t seconds; returns what arrived."""
        got = bytearray()
        end = time.time() + t
        while True:
            left = end - time.time()
            if left <= 0: break
            if select.select([self.fd], [], [], min(left, 0.05))[0]:
                d = os.read(self.fd, 65536)
                if not d: break
                got += d
                if len(self.buf) < (4 << 20): self.buf += d
        return bytes(got)

    def wait(self, pat, limit, start=0):
        end = time.time() + limit
        while time.time() < end:
            if re.search(pat, self.buf[start:]): return True
            self.pump(0.1)
        return False

    def close(self):
        self.p.kill(); self.p.wait()


def tty_echo(b):
    """What a Linux terminal line in its default mode (icrnl echo echoctl
    onlcr) sends back for the bytes b it receives."""
    o = bytearray()
    for c in b:
        if c in (13, 10): o += b"\r\n"
        elif c == 9: o.append(9)
        elif c < 32: o += bytes([94, c ^ 64])
        elif c == 127: o += b"^?"
        else: o.append(c)
    return bytes(o)


def run_echo(e, first):
    # This program is the echoing PC, and on a busy PC it is given the
    # processor when it is given it: its echo came back 300 ms after the
    # output, or with a pause of a second in the middle, and then it was no
    # echo by the console's rules (200 ms after the output, no gap of 30 ms,
    # a muted line silent for 500 ms) but typed text: `ls /bin` ran again
    # and again (echo-command: 1 run in 6 with six of them on one
    # processor, the base of 2026-12-24 too).  A terminal line answers in
    # microseconds; what is tested here is the rule, not this program's
    # speed.  So the console's clocks for the rule run 50 times slower
    # (`ecslow 50` to /dev/consctl: 1.5 s for a gap, and 5 s, the console's
    # own cap, for the rest), and the line is left quiet for longer than
    # that first, so that nothing printed before is still remembered.
    p0 = len(e.buf)
    e.send(b"echo ecslow 50 > /dev/consctl\r")
    e.wait(rb"consctl\r?\n[^\n]*hamsh\$ ", 20, p0)
    e.pump(5.5)
    e.send(first)
    end = time.time() + 6
    n = 0
    while time.time() < end:
        d = e.pump(0.02)
        if d:
            back = tty_echo(d); n += len(back)
            e.send(back)
    return "%d bytes echoed back" % n


def run_echo_late_enter(e):
    # The order that was the emulator's luck in echo-command, made on
    # purpose: the command is typed without its Enter; when the line editor
    # has answered (its redraw begins with a CR, the first byte the console
    # remembers), the Enter is typed, and only then does the echo of
    # everything printed since come back.  The typed Enter runs the command;
    # the echo behind it is an echo.
    p0 = len(e.buf)
    e.send(b"echo ecslow 50 > /dev/consctl\r")
    e.wait(rb"consctl\r?\n[^\n]*hamsh\$ ", 20, p0)
    e.pump(5.5)
    p1 = len(e.buf)
    e.send(b"ls /bin")
    if not e.wait(rb"ls /bin", 4, p1):
        return "LATE-SETUP"
    e.send(b"\r")
    e.pump(0.3)
    back = tty_echo(bytes(e.buf[p1:])); n = len(back)
    e.send(back)
    end = time.time() + 6
    while time.time() < end:
        d = e.pump(0.02)
        if d:
            back = tty_echo(d); n += len(back)
            e.send(back)
    return "%d bytes echoed back" % n


def run_redraw(e):
    p0 = len(e.buf)
    r = run_echo(e, b"e")
    ran = re.findall(rb"(?:not found|cannot start): (\S+)", e.buf[p0:])
    if any(w != b"e" for w in ran):
        return "REDRAW-RAN"
    return r + ", nothing printed was run"


def run_unmute(e):
    run_echo(e, b"\r")
    e.send(b"\x11")                               # Ctrl-Q: heard again, no waiting
    p0 = len(e.buf)
    e.send(b"echo heard-again\r")
    if not e.wait(rb"\nheard-again\r?\n", 4, p0):
        return "UNMUTE-BAD"
    return "Ctrl-Q, then a command at once"


def run_mux_leave(e):
    p0 = len(e.buf)
    e.send(b"echo muxleavedelay 300 > /dev/consctl\r")
    if not e.wait(rb"hamsh\$ ", 5, p0 + 10):
        return "LEAVE-SETUP"
    e.pump(0.3)
    e.send(b"\x1eHMX1")
    e.pump(0.3)
    p1 = len(e.buf)
    for i in range(200):
        e.send(b")"); e.pump(0.005)
    e.pump(1.5)                                     # longer than the squelch
    e.send(b"echo muxleavedelay 0 > /dev/consctl ; echo leave-ok\r")
    if not e.wait(rb"\nleave-ok\r?\n", 5, p1):
        return "LEAVE-LEAK"
    out = bytes(e.buf[p1:])
    if re.search(rb"parse error|not found|cannot start|\)echo", out):
        return "LEAVE-LEAK"
    return "200 bytes after the handshake, the leaving thread 300 ms slow: none reached the shell"


def run_paste_big(e):
    p0 = len(e.buf)
    e.send(b"echo rxirqspin 3000 > /dev/consctl\r")
    if not e.wait(rb"hamsh\$ ", 5, p0 + 10):
        return "PASTE-SETUP"
    e.pump(0.5)
    p1 = len(e.buf)
    e.send(b"".join(b"echo paste line x%03d >> /tmp/pb\r" % i for i in range(1, 121)))
    e.send(b"echo rxirqspin 0 > /dev/consctl ; wc < /tmp/pb ; grep '^dropped' /proc/console\r")
    if not e.wait(rb"\ndropped: +\d+", 120, p1):
        return "PASTE-LOST"
    e.pump(0.3)
    t = bytes(e.buf[p1:])
    if not re.search(rb"\n120 360 1920\r?\n", t) or not re.search(rb"\ndropped: +0\r?\n", t):
        return "PASTE-LOST"
    return "120 lines in one write, a slow receive interrupt: every line ran, nothing dropped"


def run_mm(e):
    for i in range(20):
        e.send(b"AT\r"); e.pump(0.15)
        if i in (9, 19):
            e.send(b"\x7e\x00\x78\xf0\x7e"); e.pump(0.15)
            e.send(b"\x7e\x00\x78\xf0\x7e"); e.pump(0.15)
    return "20 AT, 4 QCDM"


def run_bytes(e, data, chunk=16):
    for i in range(0, len(data), chunk):
        e.send(data[i:i + chunk]); e.pump(0.01)
    return "%d bytes" % len(data)


def run_repeat(e):
    # A program prints a line after the console has been quiet, and a line
    # that begins with the same text is typed at once (within the 200 ms the
    # echo canceller remembers the output for): the shell must run it.
    # Seen in make test: `notetest catch &` typed just after notetest had
    # printed "notetest: note 'interrupt'" was dropped as an echo.
    for k in range(3):
        word = b"repeatline-%d-abcdef" % k
        e.send(b"sleep 1 ; echo " + word + b"\r")
        end = time.time() + 6
        p0 = len(e.buf)
        while time.time() < end and re.search(rb"\n" + word + rb"\r?\n", e.buf[p0:]) is None:
            e.pump(0.005)
        p1 = len(e.buf)
        e.send(word + b"x\r")                      # not a command: the shell must say so
        if not e.wait(rb"(not found|cannot start): " + word + b"x", 5, p1):
            return "REPEAT-LOST"
    return "a typed line that begins with the output just printed, 3 times"


def run_switch(e):
    # echofilter off / on through /dev/consctl, seen in /proc/console
    for word, want in ((b"off", b"0"), (b"on", b"1")):
        p0 = len(e.buf)
        e.send(b"echo echofilter " + word + b" > /dev/consctl ; echo sw-$status ; grep echo_filter /proc/console\r")
        if not e.wait(rb"sw-0\r?\n", 5, p0) or not e.wait(rb"echo_filter: +" + want, 5, p0):
            return "SWITCH-BAD"
    return "echofilter off and on"


def rnd(seed, n=2000):
    r = random.Random(seed)
    return bytes(x for x in (r.randrange(256) for _ in range(n)) if x != 4)


CASES = [
    ("echo-enter", lambda e: run_echo(e, b"\r")),
    ("echo-ctrl-c", lambda e: run_echo(e, b"\x03")),
    ("echo-command", lambda e: run_echo(e, b"ls /bin\r")),
    ("echo-late-enter", run_echo_late_enter),
    ("echo-redraw", run_redraw),
    ("unmute", run_unmute),
    ("mm", run_mm),
    # typed text that repeats what was just printed is input, not an echo:
    # the shell must run it (the echo canceller once dropped such a line)
    ("repeat", lambda e: run_repeat(e)),
    ("switch", lambda e: run_switch(e)),
    ("mux-short", lambda e: run_bytes(e, b"\x1eHMX" + b"ls\r" + b"\x1eHM" + b"\x1e\x1eHMXX\r")),
    ("mux-leave", run_mux_leave),
    ("paste-big", run_paste_big),
    ("mux-garbage", lambda e: run_bytes(e, b"\x1eHMX1" + bytes(range(256)) * 2 + b"\x7e\x00\x78\xf0\x7e" * 8)),
    ("random-1", lambda e: run_bytes(e, rnd(1))),
    ("random-2", lambda e: run_bytes(e, rnd(2))),
    ("random-3", lambda e: run_bytes(e, rnd(3))),
    ("random-ascii", lambda e: run_bytes(e, bytes(32 + (x % 95) if x % 11 else 13 for x in rnd(7, 3000)))),
]

bad = 0
for name, fn in CASES:
    if only and only != name:
        continue
    e = Emu()
    try:
        if not e.wait(rb"hamsh\$ ", 120):
            print("[fuzz] FAIL: %s: no prompt" % name); bad += 1; continue
        e.pump(1.0)
        what = fn(e)
        if what == "SWITCH-BAD":
            print("[fuzz] FAIL: %s: echofilter off/on through /dev/consctl not taken or not shown in /proc/console" % name); bad += 1
            continue
        if what == "LATE-SETUP":
            print("[fuzz] FAIL: %s: the typed command was not shown" % name); bad += 1
            continue
        if what == "REDRAW-RAN":
            print("[fuzz] FAIL: %s: the echo of the line editor's redraw ran something the device printed" % name); bad += 1
            continue
        if what == "UNMUTE-BAD":
            print("[fuzz] FAIL: %s: after Ctrl-Q a command typed at once did not run" % name); bad += 1
            continue
        if what in ("PASTE-LOST", "PASTE-SETUP"):
            print("[fuzz] FAIL: %s: a pasted block lost bytes (%s)" % (name, what)); bad += 1
            tail = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(e.buf[-300:]))
            print("        last output: %r" % tail)
            continue
        if what in ("LEAVE-LEAK", "LEAVE-SETUP"):
            print("[fuzz] FAIL: %s: bytes that ended the shared mode, or came after them, reached the shell (%s)" % (name, what)); bad += 1
            tail = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(e.buf[-300:]))
            print("        last output: %r" % tail)
            continue
        if what == "REPEAT-LOST":
            print("[fuzz] FAIL: %s: a typed line that repeats the output just printed was dropped" % name); bad += 1
            continue
        # the line quiet (longer than the console's squelch), then Ctrl-C
        # until the first shell answers: a stream may have left a quote or a
        # block open, an editor running, a program reading
        ok = False
        e.pump(1.5)
        for attempt in range(6):
            e.send(b"\x03"); e.pump(0.7)
            p0 = len(e.buf)
            e.send(b"echo fuzz-%d-ok\r" % attempt)
            if e.wait(rb"fuzz-%d-ok\r?\n" % attempt, 4, p0):
                ok = True; break
            e.send(b"\x1b:q!\r"); e.pump(0.3)          # vi, if the stream started it
            e.send(b"}\r"); e.pump(0.3)                 # an open block
        if not ok:
            print("[fuzz] FAIL: %s (%s): the shell does not answer `echo` any more" % (name, what)); bad += 1
            tail = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", bytes(e.buf[-400:]))
            print("        last output: %r" % tail)
            continue
        e.pump(0.5)
        p0 = len(e.buf)
        e.send(b"ps\r")
        e.wait(rb"PID +PPID[^\x00]*?\r?\n[^\n]*\bps\r?\n", 6, p0); e.pump(0.5)
        t = e.buf[p0:].decode("latin-1")
        shells = [l for l in t.replace("\r", "").split("\n") if re.search(r"\bproc\b.*\bhamsh$", l)]
        m = re.search(r"\n\s*(\d+)\s+\d+\s+\w+\s+\d+\s+proc\b.*\bps\r?\n", t)
        pspid = int(m.group(1)) if m else -1
        base = [int(l.split()[0]) for l in shells][0] if shells else 0
        # the echo cases: nothing may have been started but what was typed
        # (`ls` in one of them) and this `ps`
        limit = {"echo-enter": 1, "echo-ctrl-c": 1, "echo-command": 2, "echo-late-enter": 2, "echo-redraw": 2}.get(name)
        if limit is not None and len(shells) == 1 and pspid - base > limit:
            print("[fuzz] FAIL: %s (%s): %d processes were started (%d expected): the echo was taken as commands"
                  % (name, what, pspid - base, limit)); bad += 1
            continue
        if len(shells) != 1:
            print("[fuzz] FAIL: %s (%s): %d shells running afterwards" % (name, what, len(shells))); bad += 1
            for l in shells: print("        " + l)
        else:
            print("[fuzz] ok: %s (%s): the shell answers, one shell%s" % (name, what, "" if limit is None else ", %d processes started" % (pspid - base)))
    finally:
        e.close()
print("[fuzz] %d failures" % bad)
sys.exit(1 if bad else 0)
