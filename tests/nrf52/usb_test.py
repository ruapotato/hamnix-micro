#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""usb_test.py BUILD_DIR OUT_DIR

The Feather image's USB serial line (soc/nrf52/usbd.ad) in Renode, against
this tree's own model of the nRF52840's USB controller with a host on its
bus (tests/nrf52/renode/HmNrfUsbd.cs).  EMULATOR ONLY, AND LESS: the model
is the same reading of Nordic's and the USB documents as the driver; what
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
RENODE = os.environ.get("RENODE", "/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode")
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


mport = 20000 + (os.getpid() * 7 + int(time.time())) % 20000
uport, hport = mport + 1, mport + 2
repl = open(os.path.join(ROOT, "tests/nrf52/feather_nrf52840.repl")).read()
a = repl.index("clock: Miscellaneous.NRF_CLOCK")
b = repl.index("\n\n", a)
repl = repl[:a] + ("power: UART.HmNrfPower @ sysbus 0x40000000\n    -> nvic@0\n\n"
                   "usbd: UART.HmNrfUsbd @ sysbus 0x40027000\n    power: power\n    -> nvic@39") + repl[b:]
replf = os.path.join(OUT, "feather_usb.repl")
open(replf, "w").write(repl)
env = dict(os.environ, MONITOR_ONLY="1", XONXOFF="0")
resc = subprocess.run(["bash", "tests/nrf52/renode_resc.sh", os.path.join(BUILD, "hmicro.elf"), str(uport), os.path.relpath(replf, ROOT)],
                      cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
resc = "include @%s/tests/nrf52/renode/HmNrfUsbd.cs\n" % ROOT + resc
resc += 'emulation CreateServerSocketTerminal %d "usbterm" false\nconnector Connect sysbus.usbd usbterm\n' % hport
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


def typed(line, other, cmd, echo_other, timeout=60):
    """Type cmd on `line` a key at a time (as a person does: the line editor
    redraws after every key), then a marker; while waiting, the `other`
    line's host echoes back whatever it receives if echo_other.  Returns
    the output between the command and the marker."""
    line.n += 1
    mark = "%s-mark-%d" % (line.name, line.n)
    line.pump(0.3); other.pump(0.0)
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
    quiet, last, end = time.monotonic(), len(line.buf), time.monotonic() + timeout
    while time.monotonic() - quiet < 0.5 and time.monotonic() < end:     # until the command's output has stopped
        pump()
        if len(line.buf) != last:
            last, quiet = len(line.buf), time.monotonic()
    cut = len(line.buf)
    line.send(b"echo " + mark.encode() + b"\r")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pump()
        if re.search(r"^%s$" % mark, line.text(start), re.M):
            break
    if mark not in line.text(start):
        return None
    return line.buf[start:cut]           # the bytes the line got for the command: its echo, redraws and output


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
    uart.pump(0.3)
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
    # empty one, or a host's read waits.  Which line length makes the last
    # packet full depends on what was already on its way, so several are tried.
    e0 = num("sysbus.usbd EmptyPackets")
    good = True
    for k in range(57, 66):
        t = usb.sh("echo " + "z" * k + " ; sleep 0.3")     # nothing follows the line for a while
        if t is None or ("\n" + "z" * k + "\n") not in t:
            print("[usb] info: the line of %d characters: %r" % (k, t[-300:] if t else t), flush=True)
            good = False
    usb.pump(0.5)
    e1 = num("sysbus.usbd EmptyPackets")
    check(good and e1 > e0, "USB line: lines of 57 to 65 characters arrive whole, and a full last packet was followed by an empty one (%d times)" % (e1 - e0))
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
    # ---- the port closed: nobody waits for a host that does not read ----
    cmd("sysbus.usbd Dtr false")
    uart.pump(1.0)
    t1 = time.monotonic()
    t = uart.sh("seq 1 300", 120)
    check(t is not None and "\n300\n" in t, "port closed: 300 lines of output on the UART are not held up by the USB line (%.1f s)" % (time.monotonic() - t1))
    f = usbfile(uart)
    m = re.search(r"^dropped_out (\d+)$", f, re.M)
    check("port_open 0" in f and m and int(m.group(1)) > 1000, "... /dev/usb/ctl, stats: the port closed, the output for it dropped and counted (%s bytes)" % (m.group(1) if m else "?"))
    cmd("sysbus.usbd Dtr true")
    uart.pump(1.0)
    t = usb.sh("echo after-reopen")
    check(t is not None and "\nafter-reopen\n" in t, "port opened again: the USB line works")
    # ---- a host that echoes: the line it is on is muted, the other one works as if it were not there ----
    session = ["echo during-echo", "ls /bin | wc", "seq 1 12", "echo a \"quoted\" word", "x = 6 ; echo $x"]
    cmd("sysbus.usbd Dtr false")
    uart.pump(1.0)
    ref = [typed(uart, usb, c, False) for c in session]
    cmd("sysbus.usbd Dtr true")
    uart.pump(1.0); usb.pump(0.5)
    p0 = len(usb.buf)
    got = [typed(uart, usb, c, True) for c in session]
    echoed = len(usb.buf) - p0
    same = all(r is not None for r in ref) and got == ref
    check(same, "USB host echoing everything back (a port in its default mode): the UART session answers byte for byte as with the port closed (%d commands)" % len(session))
    if not same:
        for r, g in zip(ref, got):
            if r != g:
                print("    with the port closed: %r\n    with it echoing:      %r" % (r, g))
    f = usbfile(uart)
    check(re.search(r"^console_muted 1$", f, re.M) is not None, "... /dev/usb/ctl, stats: the echoing line is muted (it got %d bytes before that)" % echoed)
    pc = uart.sh("cat /proc/console") or ""
    check(re.search(r"^echo_muted_usb:\s+1$", pc, re.M) is not None and re.search(r"^echo_muted_uart:\s+0$", pc, re.M) is not None,
          "... /proc/console: the USB line muted, the UART not")
    t = uart.sh("ps")
    check(t is not None and len(re.findall(r"\bproc\b.*\bhamsh$", t, re.M)) == 1, "... one shell: nothing printed was run")
    # the host opens the port again, raw this time (DTR 0 then 1)
    cmd("sysbus.usbd Dtr false")
    cmd("sysbus.usbd Dtr true")
    uart.pump(1.5)
    t = usb.sh("echo heard-again-after-reopen")
    check(t is not None and "\nheard-again-after-reopen\n" in t, "the port opened afresh: the USB line is heard again and gets output")
    f = usbfile(uart)
    check(re.search(r"^console_muted 0$", f, re.M) is not None, "... /dev/usb/ctl, stats: not muted")
    # the other way round: the UART's host echoes, commands are typed on USB
    ref = [typed(usb, uart, c, False) for c in session]
    uart.pump(1.0)
    got = [typed(usb, uart, c, True) for c in session]
    same = all(r is not None for r in ref) and got == ref
    check(same, "UART host echoing everything back: the USB session answers byte for byte as without it (%d commands)" % len(session))
    if not same:
        for r, g in zip(ref, got):
            if r != g:
                print("    without the echo: %r\n    with it:          %r" % (r, g))
    pc = usb.sh("cat /proc/console") or ""
    check(re.search(r"^echo_muted_uart:\s+1$", pc, re.M) is not None, "... /proc/console: the UART muted")
    # the UART has no 'opened afresh' signal: after half a second of silence a typed byte is input
    uart.pump(1.0)
    t = uart.sh("echo uart-heard-again")
    check(t is not None and "\nuart-heard-again\n" in t, "the UART silent for a while, then typed on: heard again")
    t = usb.sh("ps")
    check(t is not None and len(re.findall(r"\bproc\b.*\bhamsh$", t, re.M)) == 1, "... one shell")
    # ---- the cable pulled ----
    opened_before = sum("the port is open" in l for l in hostlog())
    cmd("sysbus.power Vbus false")
    uart.pump(1.0)
    f = usbfile(uart)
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
    usb.s.close()
    uart.s.close()
    # ---- the host tool on the USB line: the shared console and 9P ----
    if os.environ.get("USB_NO_MUX", "0") != "1":
        r = subprocess.run([sys.executable, "-I", "tests/9p/mux_test.py", "--tcp", "127.0.0.1:%d" % hport,
                            os.path.join(BUILD, "user"), os.path.join(OUT, "mux"), "--small", "--halt"],
                           cwd=ROOT, capture_output=True, text=True)
        open(os.path.join(OUT, "mux.out"), "w").write(r.stdout + r.stderr)
        oks = len(re.findall(r"^\[mux\] ok: ", r.stdout, re.M))
        bad = [l for l in r.stdout.split("\n") if "FAIL" in l]
        for l in bad[:8]:
            print("    " + l[:200])
        check(r.returncode == 0 and oks >= 30, "tests/9p/mux_test.py with the host tool on the USB line: %d checks passed, status %d" % (oks, r.returncode))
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
