#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""usb_test.py BUILD_DIR OUT_DIR

The USB serial line of a board's image against a USB host model.  Written
for the Feather nRF52840 in Renode (retired: tag feather-legacy); since
then the Teensy 4.1's (tests/imxrt/usbsys.sh: RENODE is the stand-in
tests/imxrt/usbsys_renode.py, the Teensy's image and its controller's
model in QEMU, speaking Renode's monitor protocol).  EMULATOR ONLY, AND
LESS: the model is the same reading of the documents as the driver; what
passes here shows that the two agree and that the driver's logic holds.

Three sockets: Renode's monitor, the UART console, and the model's host
side (what /dev/ttyACM0 would be).  What is checked:
  * the host's enumeration: descriptors, address, configuration, line coding;
  * the console on the USB line: typed commands, long output, a pasted block
    (the controller's flow control: no byte lost), short packets;
  * both lines at once: output on both, input from either;
  * more requests, one that must stall and the one after it;
  * suspend and resume; the port closed (output is dropped, nobody waits)
    and opened again; the cable pulled (the controller off, its memory
    given back) and plugged in again;
  * the model saw no broken rule (one DMA transfer at a time, ...);
  * then tests/9p/mux_test.py with the host tool on the USB line: the shared
    console and 9P both ways, as on the UART.
Exit status 0 when all passed; 77 when there is no Renode.
"""
import os, re, socket, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RENODE = os.environ.get("RENODE", os.path.join(ROOT, "tests/imxrt/usbsys_renode.py"))   # the USB host (tests/imxrt/usbsys.sh sets it)
BUILD, OUT = sys.argv[1], sys.argv[2]
# the programs in /bin, what `ls /bin | wc` counts
NPROG = len([f for f in os.listdir(os.path.join(BUILD, "user")) if "." not in f])
os.makedirs(OUT, exist_ok=True)
fails = 0
nok = 0


def check(cond, what):
    global fails, nok
    if cond:
        nok += 1
        print("[usb] ok: " + what, flush=True)
    else:
        fails += 1
        print("[usb] FAIL: " + what, flush=True)
    return cond


class Line:
    """A console line on a TCP socket: everything received is kept."""

    def __init__(self, port, name):
        for _ in range(120):
            try:
                self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise SystemExit("no socket for " + name)
        self.s.setblocking(False)
        self.buf = b""
        self.name = name
        self.n = 0

    def pump(self, t=0.05):
        end = time.monotonic() + t
        while True:
            try:
                d = self.s.recv(65536)
                if d:
                    self.buf += d
                    continue
            except (BlockingIOError, socket.timeout):
                pass
            if time.monotonic() >= end:
                return
            time.sleep(0.01)

    def text(self, start=0):
        t = self.buf[start:].decode("latin1")
        t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)
        return t.replace("\r\n", "\n").replace("\r", "\n")

    def send(self, b):
        self.s.setblocking(True)
        self.s.sendall(b)
        self.s.setblocking(False)

    def wait(self, pattern, timeout=60, start=0):
        end = time.monotonic() + timeout
        while True:
            self.pump(0.05)
            m = re.search(pattern, self.text(start), re.M)
            if m or time.monotonic() > end:
                return m

    def sh(self, cmd, timeout=60):
        """Type a command and a marker; returns what was printed in between."""
        self.n += 1
        mark = "%s-mark-%d" % (self.name, self.n)
        start = len(self.buf)
        self.send(cmd.encode() + b"\r")
        self.pump(0.2)
        self.send(b"echo " + mark.encode() + b"\r")
        m = self.wait(r"^%s$" % mark, timeout, start)
        t = self.text(start)
        if not m:
            return None
        return t[:t.rindex(mark)]


def _free_ports(n):
    # n TCP ports of 127.0.0.1 that are free now, asked of the kernel.  (Until
    # 2026-12-09 the ports were made of the process number and the time: one
    # that a program of this PC was listening on was taken once, and the
    # test's own server could not start.)
    ss = []
    for _ in range(n):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        ss.append(s)
    ps = [s.getsockname()[1] for s in ss]
    for s in ss:
        s.close()
    return ps


mport, uport, hport = _free_ports(3)
# The host's script: the USB host (tests/imxrt/usbsys_renode.py, which
# speaks Renode's monitor protocol) reads only its two terminals from it.
resc = 'emulation CreateServerSocketTerminal %d "term" false\nemulation CreateServerSocketTerminal %d "usbterm" false\n' % (uport, hport)
rescf = os.path.join(OUT, "usb.resc")
open(rescf, "w").write(resc)
if not os.access(RENODE, os.X_OK):
    print("[usb] SKIP: no Renode at %s (set RENODE=)" % RENODE)
    sys.exit(77)
logf = os.path.join(OUT, "renode.log")
log = open(logf, "wb")
proc = subprocess.Popen([RENODE, "--disable-gui", "--port", str(mport), "-e", "include @" + rescf],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
mon = None
for _ in range(240):
    try:
        mon = socket.create_connection(("127.0.0.1", mport), timeout=5)
        break
    except OSError:
        time.sleep(0.25)
if mon is None:
    raise SystemExit("no Renode monitor")
mbuf = b""


def mprompt(timeout=90, after=None):
    global mbuf
    end = time.monotonic() + timeout
    while True:
        clean = re.sub(rb"\x1b\[[0-9;]*m", b"", mbuf).replace(b"\r", b"")
        if re.search(rb"\((monitor|feather)\) $", clean) and (after is None or after in clean):
            break
        mon.settimeout(max(0.1, end - time.monotonic()))
        try:
            d = mon.recv(65536)
        except socket.timeout:
            raise SystemExit("Renode's monitor does not answer: %r" % mbuf[-400:])
        if not d:
            raise SystemExit("Renode went away (see %s)" % logf)
        mbuf += d
    mbuf = b""
    return clean


def cmd(text):
    mon.sendall(text.encode() + b"\n")
    out = mprompt(after=text.encode())
    out = out[out.rindex(text.encode()) + len(text):]
    return "\n".join(l for l in out.decode("ascii", "replace").split("\n")
                     if l.strip() and not l.startswith("(") and "Starting emulation" not in l).strip()


def num(text):
    r = cmd(text)
    try:
        return int(r.split()[-1], 0)
    except (ValueError, IndexError):
        raise SystemExit("Renode: %s -> %r" % (text, r))


def hostlog():
    return [l.split("HmNrfUsbd host: ", 1)[1].strip() for l in open(logf, errors="replace") if "HmNrfUsbd host: " in l]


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


def dev_clock():
    """The device's own clocks, read from it (the model, over the link):
    its milliseconds and the host's frames it has seen."""
    r = cmd("sysbus.usbd DeviceClock").split()
    try:
        return int(r[-2]), int(r[-1])
    except (ValueError, IndexError):
        raise SystemExit("Renode: sysbus.usbd DeviceClock -> %r" % r)


def still(a, b, need=300, timeout=120, each=None):
    """Until neither line has got a byte while `need` of the device's
    milliseconds AND `need` of the frames it has seen went by: the console's
    echo filter counts the UART in the one and the USB line in the other
    (drivers/tty/console.ad: EC_WINDOW 200 of each), and what was printed
    before is forgotten only when both are over.  Not the PC's time: on a
    loaded PC half a second of it was fewer than 200 frames (they are paced
    by the device and come as the host's process gets to run), the last
    command's output was still the remembered head when the echo went on,
    and the echo of what came next was taken as typed (the 300 ms check: 8
    runs in 96 at load 40).  `each` is called between looks.  False after
    timeout seconds of the PC's."""
    end = time.monotonic() + timeout
    na, nb = len(a.buf), len(b.buf)
    m0, f0 = dev_clock()
    while time.monotonic() < end:
        a.pump(0.05); b.pump(0.05)
        if each is not None:
            each()
        m, f = dev_clock()                # read first: a byte that comes after it is seen in the next round
        a.pump(0.0); b.pump(0.0)
        if len(a.buf) != na or len(b.buf) != nb:
            na, nb, m0, f0 = len(a.buf), len(b.buf), m, f
            continue
        if m - m0 >= need and f - f0 >= need:
            return True
    print("[usb] info: the lines were not still for %d ms and frames of the device in %d s" % (need, timeout), flush=True)
    return False


def at_prompt(line, timeout=30):
    """Until the last thing the line got is the shell's prompt (a marker's
    line is seen before the prompt that follows it)."""
    end = time.monotonic() + timeout
    while not line.buf.endswith(b"hamsh$ ") and time.monotonic() < end:
        line.pump(0.05)
    return line.buf.endswith(b"hamsh$ ")


PROMPT_AFTER_ENTER = re.compile(rb"\r\r\n(?:.*\r\n)?hamsh\$ $", re.S)


def typed(line, other, cmd, echo_other, timeout=60):
    """Type cmd on `line` a key at a time (as a person does: the line editor
    redraws after every key), then a marker; while waiting, the `other`
    line's host echoes back whatever it receives if echo_other.  Returns
    the bytes the line got for the command: from its first key to the
    prompt after it and whatever followed while both lines were then left
    still for half a second of the device's time (still()).  Every wait is
    for an event of the device or in its clocks: until 2026-12-08 the end
    was "nothing for 0.5 s of the PC's time", which on a loaded PC came in
    the middle of the typing (the reference session ended at `x = 6 ; e`,
    1 run in 60 at load 40), and the start was 0.3 s after the marker of the
    command before, whose prompt could still be on its way."""
    line.n += 1
    mark = "%s-mark-%d" % (line.name, line.n)
    at_prompt(line); other.pump(0.0)
    seen = len(other.buf)
    start = len(line.buf)

    def pump():
        nonlocal seen
        line.pump(0.02); other.pump(0.0)
        if len(other.buf) > seen:
            if echo_other:
                other.send(tty_echo(other.buf[seen:]))
            seen = len(other.buf)
    for ch in cmd.encode() + b"\r":
        line.send(bytes([ch]))
        for _ in range(2):
            pump()
    end = time.monotonic() + timeout
    while time.monotonic() < end and not PROMPT_AFTER_ENTER.search(line.buf, start):   # the command has ended: its prompt
        pump()
    still(line, other, 500, timeout, pump)       # ... and what an echo taken as typed would still add
    cut = len(line.buf)
    line.send(b"echo " + mark.encode() + b"\r")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pump()
        if re.search(r"^%s\nhamsh\$ $" % mark, line.text(start), re.M):   # the marker and the prompt after it
            break
    if mark not in line.text(start):
        return None
    return line.buf[start:cut]           # the bytes the line got for the command: its echo, redraws and output


def host_drained(uart, usb, timeout=20):
    """Until the host has nothing left to send the device (echoes queued
    while the device held it off arrive late otherwise: after the port was
    opened afresh, as input)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end and num("sysbus.usbd HostPending") != 0:
        uart.pump(0.1); usb.pump(0.05)


def usbfile(line):
    t = line.sh("cat /dev/usb/ctl /dev/usb/stats")
    return t or ""


def usbfile_until(line, pattern, timeout=10):
    """/dev/usb/ctl and stats once they say pattern (an event the host has
    just sent reaches the driver some time later: on a loaded PC the
    emulated link is slow), or as they are after timeout seconds."""
    end = time.monotonic() + timeout
    while True:
        f = usbfile(line)
        if re.search(pattern, f, re.M) or time.monotonic() > end:
            return f
        time.sleep(0.2)


try:
    mprompt(120)
    cmd("logLevel 1 sysbus.usbd")
    cmd("start")
    uart = Line(uport, "uart")
    usb = Line(hport, "usb")
    check(uart.wait(r"hamsh\$ ", 120) is not None, "the system starts with the USB models in the platform: a prompt on the UART")
    boot = uart.text()
    check("usb: VBUS is there" in boot, "boot: the kernel found VBUS and switched the controller on")
    # ---- enumeration ----
    t0 = time.monotonic()
    while time.monotonic() - t0 < 30 and not any("the port is open" in l for l in hostlog()):
        uart.pump(0.2); usb.pump(0.05)
    h = hostlog()
    for want in ("ok: device descriptor: 18 bytes, class 2, 1209:0001, ep0 64",
                 "ok: address 7 set by the controller itself",
                 "ok: device descriptor again at the new address: 18 bytes",
                 "ok: configuration descriptor header: 9 bytes, total length 67",
                 "ok: configuration descriptor: 67 bytes, 2 interfaces, 4 CDC descriptors, endpoints 82 interrupt 8, 01 bulk 64, 81 bulk 64",
                 "ok: language ids: 04 03 09 04",
                 'ok: string 1: "Hamnix Micro"',
                 'ok: string 2: "Hamnix Micro console"',
                 "ok: device qualifier: stalled, as a full-speed device must",
                 "ok: configuration 1 set; EPINEN 7, EPOUTEN 3",
                 "ok: line coding set",
                 "ok: line coding read back: 00 c2 01 00 00 00 08",
                 "ok: the port is open"):
        check(want in h, "host: " + want[4:])
    check(any(re.match(r'ok: string 3: "[0-9A-F]{16}"$', l) for l in h), "host: string 3 is a serial number of 16 hex digits")
    check(not any(l.startswith("BAD") for l in h), "host: nothing it asked was answered wrongly")
    # ---- the console on the USB line ----
    usb.send(b"\r")
    check(usb.wait(r"hamsh\$ ", 30) is not None, "USB line: Enter gets a prompt")
    t = usb.sh("echo typed-on-the-usb-line")
    check(t is not None and "\ntyped-on-the-usb-line\n" in t, "USB line: a command typed there runs and prints there")
    u0 = len(uart.buf)
    t = usb.sh("ls /bin | wc")
    check(t is not None and re.search(r"^%d %d \d+$" % (NPROG, NPROG), t, re.M), "USB line: a pipeline")
    uart.wait(r"^%d %d \d+$" % (NPROG, NPROG), 30, u0)      # (it comes when it comes: not "within 0.3 s of the PC's")
    check("%d %d" % (NPROG, NPROG) in uart.text(u0), "... and the same output is on the UART: the console has two lines")
    t = uart.sh("echo typed-on-the-uart")
    check(t is not None and "\ntyped-on-the-uart\n" in t, "UART line: still a console (input from either line)")
    t = usb.sh("seq 1 400", 120)
    nums = re.findall(r"^(\d+)$", t or "", re.M)
    check(nums == [str(i) for i in range(1, 401)], "USB line: 400 lines of output, every one there and in order (%d seen)" % len(nums))
    f = usbfile(uart)
    check("state configured" in f and "port_open 1" in f and re.search(r"^dropped_out 0$", f, re.M), "/dev/usb/ctl, stats: configured, the port open, no output dropped")
    # a pasted block: 40 lines in one write; the console's ring is 1 KiB
    block = b"".join(b"echo pasted-%d\r" % i for i in range(1, 41))
    s0 = len(usb.buf)
    usb.send(block)
    usb.wait(r"^pasted-40$", 120, s0)
    got = re.findall(r"^pasted-(\d+)$", usb.text(s0), re.M)
    check(got == [str(i) for i in range(1, 41)], "USB line: a pasted block of 40 commands (%d bytes at once): every one ran, in order (%d)" % (len(block), len(got)))
    f = usbfile(uart)
    check(re.search(r"^dropped:\s+0$", uart.sh("cat /proc/console") or "", re.M) is not None, "... and the console dropped no input byte (the host was held off by the controller)")
    # output that ends with a full 64-byte packet must be followed by an
    # empty one, or a host's read waits.  The full last packet is made
    # certain, not left to timing: the line is written while the host does
    # not poll the console's endpoint (HoldIn), so it lies whole in the
    # device's ring.  Its first byte went out alone (the endpoint was idle:
    # drivers/usb/acm.ad starts a transfer at once), so with 63 characters
    # the other 62 and CR LF are one packet of 64 with nothing after it for a
    # second; 62 is tried too in case the first byte did not go alone.  Each
    # step waits for what it needs (the typed line's echo gone out on USB,
    # the line seen on the UART), so a stalled host or a loaded PC changes
    # nothing.  (Until 2026-12-05 nine lengths were typed and one was hoped
    # to end on a packet boundary: under load none did.)
    e0 = num("sysbus.usbd EmptyPackets")
    good = True
    for k in (63, 62):
        zl = "z" * k
        for attempt in range(3):
            s0, u0 = len(usb.buf), len(uart.buf)
            usb.send(("sleep 3 ; echo %s ; sleep 1\r" % zl).encode())
            usb.wait(r"echo %s ; sleep 1\n" % zl, 20, s0)      # the typed line, and Enter's newline, out on USB
            usb.pump(0.3)
            cmd("sysbus.usbd HoldIn true")
            early = re.search(r"^%s$" % zl, usb.text(s0), re.M) is not None
            uart.wait(r"^%s$" % zl, 30, u0)                     # written: in the USB ring too
            cmd("sysbus.usbd HoldIn false")
            m = usb.wait(r"^%s$" % zl, 30, s0)
            usb.pump(1.5)                                        # the second's sleep and the prompt
            if not early:
                break
            print("[usb] info: the line of %d characters came out before the host held off; again" % k, flush=True)
        if not m:
            print("[usb] info: the line of %d characters: %r" % (k, usb.text(s0)[-300:]), flush=True)
            good = False
    usb.pump(0.5)
    e1 = num("sysbus.usbd EmptyPackets")
    check(good and e1 > e0, "USB line: lines of 62 and 63 characters arrive whole, and a full last packet was followed by an empty one (%d times)" % (e1 - e0))
    cmd("sysbus.usbd HostPacket 7")
    t = usb.sh("echo short-packets-of-seven-bytes-work")
    check(t is not None and "\nshort-packets-of-seven-bytes-work\n" in t, "USB line: the host sends packets of 7 bytes")
    cmd("sysbus.usbd HostPacket 64")
    # ---- more requests ----
    cmd("sysbus.usbd Probe")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 20 and not any("the next request after a stall" in l for l in hostlog()):
        uart.pump(0.2); usb.pump(0.05)
    h = hostlog()
    for want in ("ok: device status: 00 00", "ok: configuration read back: 01", "ok: a descriptor cut to 3 bytes: 09 02 43",
                 "ok: halt cleared on the bulk IN endpoint", "ok: an unknown request: stalled",
                 "ok: the next request after a stall is answered: 00 c2 01 00 00 00 08"):
        check(want in h, "host: " + want[4:])
    t = usb.sh("echo after-the-requests")
    check(t is not None and "\nafter-the-requests\n" in t, "USB line: works after them (the halt was cleared with data toggles reset)")
    # ---- suspend, resume ----
    cmd("sysbus.usbd Suspend")
    f = usbfile_until(uart, r"^suspended 1$")
    check(re.search(r"^suspended 1$", f, re.M) is not None, "suspend: the driver saw it (/dev/usb), the UART console goes on")
    cmd("sysbus.usbd Resume")
    f = usbfile_until(uart, r"^suspended 0$")
    check(re.search(r"^suspended 0$", f, re.M) is not None, "resume: seen")
    t = usb.sh("echo after-resume")
    check(t is not None and "\nafter-resume\n" in t, "USB line: works after the resume")
    # A suspend in the same poll as a transfer done (the model does both
    # before the driver runs: a driver that polls late on a real bus sees
    # the same), the ring full and the writer given up on the host: after
    # the resume what the ring holds goes and the line works.  (Until
    # 2026-12-05 nothing started the ring again: the line was dead until a
    # replug, every byte dropped.)
    g0 = re.search(r"^gave_up (\d+)$", usbfile(uart), re.M)
    cmd("sysbus.usbd HoldIn true")
    uart.sh("seq 1 120", 120)
    f = usbfile_until(uart, r"^gave_up %d$" % (int(g0.group(1)) + 1 if g0 else -1))
    g1 = re.search(r"^gave_up (\d+)$", f, re.M)
    cmd("sysbus.usbd Suspend late")
    usbfile_until(uart, r"^suspended 1$")
    cmd("sysbus.usbd HoldIn false")
    cmd("sysbus.usbd Resume")
    f = usbfile_until(uart, r"^suspended 0$")
    t = usb.sh("echo after-a-late-suspend")
    check(g0 and g1 and int(g1.group(1)) > int(g0.group(1)) and t is not None and "\nafter-a-late-suspend\n" in t,
          "a transfer done and the bus suspended in one poll, the ring full: after the resume the USB line works (the writer had given up: %s -> %s)"
          % (g0.group(1) if g0 else "?", g1.group(1) if g1 else "?"))
    # ---- the port closed: nobody waits for a host that does not read ----
    cmd("sysbus.usbd Dtr false")
    usbfile_until(uart, r"^port_open 0$")
    t1 = time.monotonic()
    t = uart.sh("seq 1 300", 120)
    check(t is not None and "\n300\n" in t, "port closed: 300 lines of output on the UART are not held up by the USB line (%.1f s)" % (time.monotonic() - t1))
    f = usbfile(uart)
    m = re.search(r"^dropped_out (\d+)$", f, re.M)
    check("port_open 0" in f and m and int(m.group(1)) > 1000, "... /dev/usb/ctl, stats: the port closed, the output for it dropped and counted (%s bytes)" % (m.group(1) if m else "?"))
    cmd("sysbus.usbd Dtr true")
    usbfile_until(uart, r"^port_open 1$")
    t = usb.sh("echo after-reopen")
    check(t is not None and "\nafter-reopen\n" in t, "port opened again: the USB line works")
    # ---- a host that echoes: the line it is on is muted, the other one works as if it were not there ----
    session = ["echo during-echo", "ls /bin | wc", "seq 1 12", "echo a \"quoted\" word", "x = 6 ; echo $x"]
    cmd("sysbus.usbd Dtr false")
    usbfile_until(uart, r"^port_open 0$")
    ref = [typed(uart, usb, c, False) for c in session]
    cmd("sysbus.usbd Dtr true")
    usbfile_until(uart, r"^port_open 1$")
    at_prompt(uart)
    still(uart, usb)                     # what was printed last is no head any more: the first key's redraw is
    p0 = len(usb.buf)
    # The echo is the host's own (TtyEcho: what a Linux port in its default
    # mode does, in the kernel, at once), not this script's: an echo that
    # goes through this script on a loaded PC can come later than any real
    # one, and the console's filter looks for it in the first 200 ms
    # (drivers/tty/console.ad EC_WINDOW).  (Until 2026-12-05 this script
    # echoed: under load the echo was late, not recognised, and taken as
    # typed input.)  And the host stalls 300 ms before each echo (no
    # frames meanwhile): the echo comes 300 ms of the device's time late but
    # at once in the host's, the clock the filter counts the USB line in
    # (its frames).  (Until 2026-12-05 it counted our milliseconds: the
    # echo of a redraw's CR came after the window and ran the line typed.)
    cmd("sysbus.usbd TtyEcho true 300")
    got = [typed(uart, usb, c, False) for c in session]
    cmd("sysbus.usbd TtyEcho false")
    host_drained(uart, usb)
    echoed = len(usb.buf) - p0
    same = all(r is not None for r in ref) and got == ref
    check(same, "USB host echoing everything back (a port in its default mode), 300 ms late in our time (a stalled host): the UART session answers byte for byte as with the port closed (%d commands)" % len(session))
    if not same:
        for r, g in zip(ref, got):
            if r != g:
                print("    with the port closed: %r\n    with it echoing:      %r" % (r, g))
        print("[usb] info: /proc/console: " + " ".join(l.strip() for l in (uart.sh("cat /proc/console") or "").splitlines() if re.search(r"echo|squelch|held|overflow|mute", l)), flush=True)
        print("[usb] info: /dev/usb/stats: " + " ".join(l.strip() for l in usbfile(uart).splitlines()), flush=True)
    f = usbfile(uart)
    check(re.search(r"^console_muted 1$", f, re.M) is not None, "... /dev/usb/ctl, stats: the echoing line is muted (it got %d bytes before that)" % echoed)
    pc = uart.sh("cat /proc/console") or ""
    check(re.search(r"^echo_muted_usb:\s+1$", pc, re.M) is not None and re.search(r"^echo_muted_uart:\s+0$", pc, re.M) is not None,
          "... /proc/console: the USB line muted, the UART not")
    t = uart.sh("ps")
    check(t is not None and len(re.findall(r"\bproc\b.*\bhamsh$", t, re.M)) == 1, "... one shell: nothing printed was run")
    # the host opens the port again, raw this time (DTR 0 then 1)
    m = re.search(r"^port_opens (\d+)$", usbfile(uart), re.M)
    opens = int(m.group(1)) if m else 0
    cmd("sysbus.usbd Dtr false")
    cmd("sysbus.usbd Dtr true")
    usbfile_until(uart, r"^port_opens (?!%d$)\d+$" % opens)          # the driver saw it opened afresh
    t = usb.sh("echo heard-again-after-reopen")
    check(t is not None and "\nheard-again-after-reopen\n" in t, "the port opened afresh: the USB line is heard again and gets output")
    f = usbfile(uart)
    check(re.search(r"^console_muted 0$", f, re.M) is not None, "... /dev/usb/ctl, stats: not muted")
    # One burst of output (a command's answer, then silence) echoed by a
    # USB host that stalls 1 s before each echo:
    # late in the device's time, at once in the host's frames, which the
    # filter counts this line in.  (Until 2026-12-05 the window was 200 of
    # the device's milliseconds: the echo came after it and was typed in.)
    # The line is typed and entered with the echo off (its redraws would
    # start heads of their own); the echo goes on once the USB host has the
    # whole line, while the command waits: the answer is the only burst.
    # What it waits for is this script's word, not a time: a loop that ends
    # when the device has seen one more SETUP (/dev/usb/stats), which the
    # host sends (GET_LINE_CODING) once the echo is on and both lines have
    # been still for the filter's window in the device's clocks, so the
    # burst is a head of its own.  (Until 2026-12-08 it was `sleep 5`, and
    # the echo had to go on within those 5 s of the device: this script, on
    # a loaded PC, could come later, with part of the burst out already and
    # the rest echoed as what no head begins with.)
    def uptime():
        t = uart.sh("cat /proc/uptime /proc/console") or ""
        m = re.search(r"^(\d+\.\d+) ", t, re.M)
        c = re.search(r"^echo_clock_usb:\s+(\d+)", t, re.M)
        clocks.append(c.group(1) if c else "?")
        return float(m.group(1)) if m else 0.0
    clocks = []
    up0, w0 = uptime(), time.monotonic()
    m = re.search(r"^setups (\d+)$", usbfile(uart), re.M)
    setups = int(m.group(1)) if m else -1
    at_prompt(uart)
    u0 = len(uart.buf)
    s0 = len(usb.buf)
    uart.send(b'while "setups %d\\n" in open("/dev/usb/stats").read() { __import__("time").sleep(0.1) } ; echo one-burst-then-silence\r' % setups)
    end = time.monotonic() + 60
    while time.monotonic() < end and not (b"\r\r\n" in usb.buf[s0:]                  # Enter's newline, the last thing printed: all in
                                          and re.search(r"sleep\(0\.1\) \} ; echo one-burst-then-silence\s*\n", usb.text(s0))):
        uart.pump(0.05); usb.pump(0.05)
    cmd("sysbus.usbd TtyEcho true 1000")
    cmd("sysbus.usbd Stall echo")        # ... and once its echo is out the host stops altogether (below)
    waited = still(uart, usb)
    early = re.search(r"^one-burst-then-silence\s*$", uart.text(u0), re.M) is not None    # (never: the loop has not been let go)
    cmd("sysbus.usbd HostCtl 161 33 0 0 7 -")            # GET_LINE_CODING: one more SETUP, the loop's end
    end = time.monotonic() + 60
    while time.monotonic() < end and not re.search(r"^one-burst-then-silence\s*$", uart.text(u0), re.M):
        uart.pump(0.05); usb.pump(0.05)
    t = uart.text(u0)
    # The host has sent its echo (1 s after the last packet it took) and
    # stopped (Stall echo): no frames.  What it sends when it goes on, 600
    # of the device's milliseconds later, is what the echo of output it took
    # before the line was muted would be (the prompt after the burst, when
    # that came in a later packet: seen on a loaded PC): late in our time,
    # at once in the host's.  A muted line drops it; until 2026-12-08 the
    # line's silence was counted in our milliseconds, this was "a byte
    # after the silence", and it was typed in and run.
    end = time.monotonic() + 60
    while time.monotonic() < end and num("sysbus.usbd Stalled") != 1:
        uart.pump(0.05); usb.pump(0.05)
    stalled = num("sysbus.usbd Stalled") == 1
    m0, f0 = dev_clock()
    m1, f1 = m0, f0
    while time.monotonic() < end and m1 - m0 < 600:
        uart.pump(0.05); usb.pump(0.05)
        m1, f1 = dev_clock()
    usb.send(b"echo late-echo-ran\r")
    cmd("sysbus.usbd Stall false")
    host_drained(uart, usb, 30)
    m2 = dev_clock()[0]
    still(uart, usb, 500)                # ... and the device has had its time with it
    cmd("sysbus.usbd TtyEcho false")
    f = usbfile(uart)
    after = uart.text(u0)
    ps = uart.sh("ps") or ""
    up1, w1 = uptime(), time.monotonic()
    print("[usb] info: the device's clock ran %.1f s in %.1f s of this PC's; the USB line's (frames): %s" % (up1 - up0, w1 - w0, " ".join(clocks)), flush=True)
    check(waited and not early and re.search(r"^one-burst-then-silence\s*$", t, re.M) is not None and re.search(r"^console_muted 1$", f, re.M) is not None
          and "not a variable or command" not in after and len(re.findall(r"\bproc\b.*\bhamsh$", ps, re.M)) == 1,
          "a USB host echoing one burst of output 1 s late in our time (stalled, no frames): recognised, the line muted, nothing run")
    check(stalled and m1 - m0 >= 600 and f1 - f0 < 100 and m2 - m0 < 4500 and "late-echo" not in after and re.search(r"^console_muted 1$", f, re.M) is not None,
          "... and what the host, stopped meanwhile, sends %d ms of ours and %d of its frames later (the echo of what it took before the line was muted comes so): dropped, not typed, the line still muted (sent after %d ms)"
          % (m1 - m0, f1 - f0, m2 - m0))
    if re.search(r"^console_muted 1$", f, re.M) is None or "not a variable or command" in after or "late-echo" in after:
        print("[usb] info: the UART after it: %r" % after[:1500], flush=True)
        print("[usb] info: the USB line after it: %r" % usb.text(s0)[-600:], flush=True)
        print("[usb] info: /proc/console: " + " ".join(l.strip() for l in (uart.sh("cat /proc/console") or "").splitlines() if re.search(r"echo|squelch|held|overflow|mute", l)), flush=True)
        print("[usb] info: /dev/usb/stats: " + " ".join(l.strip() for l in f.splitlines()), flush=True)
    m = re.search(r"^port_opens (\d+)$", f, re.M)
    opens = int(m.group(1)) if m else 0
    cmd("sysbus.usbd Dtr false")
    cmd("sysbus.usbd Dtr true")
    usbfile_until(uart, r"^port_opens (?!%d$)\d+$" % opens)
    t = usb.sh("echo heard-after-the-burst")
    check(t is not None and "\nheard-after-the-burst\n" in t, "... the port opened afresh: heard again")
    # the other way round: the UART's host echoes, commands are typed on USB
    ref = [typed(usb, uart, c, False) for c in session]
    at_prompt(usb)
    still(usb, uart)                     # (as before the USB host's echo above)
    cmd("sysbus.uart0 TtyEcho true")
    got = [typed(usb, uart, c, False) for c in session]
    cmd("sysbus.uart0 TtyEcho false")
    same = all(r is not None for r in ref) and got == ref
    check(same, "UART host echoing everything back: the USB session answers byte for byte as without it (%d commands)" % len(session))
    if not same:
        for r, g in zip(ref, got):
            if r != g:
                print("    without the echo: %r\n    with it:          %r" % (r, g))
    pc = usb.sh("cat /proc/console") or ""
    check(re.search(r"^echo_muted_uart:\s+1$", pc, re.M) is not None, "... /proc/console: the UART muted")
    # the UART has no 'opened afresh' signal: after half a second of silence a typed byte is input.
    # The second of silence is the device's (a sleep there), not this script's, which a loaded
    # PC may not give the device.
    usb.sh("sleep 1")
    t = uart.sh("echo uart-heard-again")
    check(t is not None and "\nuart-heard-again\n" in t, "the UART silent for a while, then typed on: heard again")
    t = usb.sh("ps")
    check(t is not None and len(re.findall(r"\bproc\b.*\bhamsh$", t, re.M)) == 1, "... one shell")
    # ---- the cable pulled ----
    opened_before = sum("the port is open" in l for l in hostlog())
    cmd("sysbus.power Vbus false")
    f = usbfile_until(uart, r"state off")
    check("state off (no VBUS)" in f, "cable pulled: the controller is off")
    t = uart.sh("ls /bin | wc")
    check(t is not None and re.search(r"^%d %d \d+$" % (NPROG, NPROG), t, re.M), "... and the UART console goes on")
    cmd("sysbus.power Vbus true")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 30 and sum("the port is open" in l for l in hostlog()) <= opened_before:
        uart.pump(0.2); usb.pump(0.05)
    f = usbfile(uart)
    check("state configured" in f and re.search(r"^attaches 2$", f, re.M), "cable in again: enumerated and configured a second time")
    t = usb.sh("echo after-replug")
    check(t is not None and "\nafter-replug\n" in t, "USB line: works after the replug")
    h = hostlog()
    check(not any(l.startswith("BAD") for l in h), "host: no wrong answer in the whole run (%d lines of its log)" % len(h))
    rules = num("sysbus.usbd Rules")
    check(rules == 0, "the model saw no broken rule (one DMA transfer at a time, errata 199, buffers in RAM): %d" % rules)
    print("[usb] host to device %d bytes, device to host %d bytes, %d empty packets, %d setups, %d bus resets" % (
        num("sysbus.usbd BytesToDevice"), num("sysbus.usbd BytesFromDevice"), num("sysbus.usbd EmptyPackets"),
        num("sysbus.usbd Setups"), num("sysbus.usbd Resets")), flush=True)
    # ---- the host tool on the USB line: the shared console and 9P ----
    if os.environ.get("USB_NO_MUX", "0") != "1":
        print("[usb] info: before the host tool: " + " ".join(re.findall(r"^(?:dropped_out|gave_up\w*|lost_open) \d+$", usbfile(uart), re.M)), flush=True)
        usb.s.close()
        uart.s.close()
        r = subprocess.run([sys.executable, "-I", "tests/9p/mux_test.py", "--tcp", "127.0.0.1:%d" % hport,
                            os.path.join(BUILD, "user"), os.path.join(OUT, "mux"), "--small", "--halt"],
                           cwd=ROOT, capture_output=True, text=True)
        open(os.path.join(OUT, "mux.out"), "w").write(r.stdout + r.stderr)
        oks = len(re.findall(r"^\[mux\] ok: ", r.stdout, re.M))
        bad = [l for l in r.stdout.split("\n") if "FAIL" in l]
        for l in bad[:8]:
            print("    " + l[:200])
        check(r.returncode == 0 and oks >= 30, "tests/9p/mux_test.py with the host tool on the USB line: %d checks passed, status %d" % (oks, r.returncode))
        if r.returncode != 0:
            for _ in range(3):                # where the processor is (a hang), three times a second apart
                print("[usb] info: QEMU: " + cmd("sysbus.usbd QemuRegs"), flush=True)
                time.sleep(1)
            try:                              # the device's own counters, for a post-mortem
                u2 = Line(uport, "uart2")
                u2.send(b"\r")
                print("[usb] info: after the host tool: " + (u2.sh("cat /dev/usb/stats /proc/console", 30) or "").replace("\n", " | ")[:1500], flush=True)
            except (OSError, SystemExit) as ex:
                print("[usb] info: no counters after the host tool: %s" % ex, flush=True)
        rules = num("sysbus.usbd Rules")
        check(rules == 0, "... and still no broken rule: %d" % rules)
finally:
    try:
        mon.sendall(b"quit\n")
        proc.wait(timeout=15)
    except Exception:
        proc.kill()
    log.close()
print("[usb] %d checks, %d failures" % (nok + fails, fails))
sys.exit(1 if fails else 0)
