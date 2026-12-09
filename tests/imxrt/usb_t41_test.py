#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""usb_t41_test.py BUILD_DIR OUT_DIR

What the Teensy 4.1's USB device driver (soc/imxrt1062/usbdc.ad) has of its
own, beyond the class tests in tests/usb/ (usb_test.py, usb_fn_test.py,
net_test.py, which tests/imxrt/usbsys.sh runs too).  Run by tests/imxrt/usbsys.sh with RENODE pointing at
tests/imxrt/usbsys_renode.py: the Teensy's system in QEMU, the driver against
the register model of the RT1062's USB controller
(tests/imxrt/models/usb_model.ad) with a host in Python on its bus.

  * full speed forced: the host offers high speed at every bus reset, the
    port comes up at full speed (PORTSC1.PFSC);
  * the serial number from the chip's OCOTP id;
  * mass storage on usbdisk's 64 KiB RAM disk: the whole disk read in one
    transfer (64 KiB: four 16 KiB dTDs), written in one and read back, a
    block at an odd place; the throughput the model gives;
  * a halt set by the host on the bulk IN endpoint: the host gets STALL,
    then CLEAR_FEATURE and the transfer under way goes on with DATA0;
  * CDC-NCM: an NTB of a whole number of packets is followed by an empty
    packet (the driver's own dTD for it);
  * a bus reset by the host in the middle of a 64 KiB transfer, and the
    cable pulled in the middle of one: enumerated again, usbdisk goes on;
  * the data toggles kept by the host (a wrong one is a BAD line), the
    model's rules, among them the data cache's maintenance on the program
    arena (cleaned before IN, cleaned and invalidated before OUT,
    invalidated after), each checked on the dTDs that used cached memory.
EMULATOR ONLY.
"""
import os, re, socket, struct, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RENODE = os.environ.get("RENODE", "")
BUILD, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
fails = 0
nok = 0


def check(cond, what):
    global fails, nok
    if cond:
        nok += 1
        print("[t41] ok: " + what, flush=True)
    else:
        fails += 1
        print("[t41] FAIL: " + what, flush=True)
    return cond


class Line:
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


if not RENODE or not os.access(RENODE, os.X_OK):
    print("[t41] SKIP: RENODE must name tests/imxrt/usbsys_renode.py (tests/imxrt/usbsys.sh sets it)")
    sys.exit(77)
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
rescf = os.path.join(OUT, "usb.resc")
open(rescf, "w").write('emulation CreateServerSocketTerminal %d "term" false\nemulation CreateServerSocketTerminal %d "usbterm" false\n' % (uport, hport))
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
    raise SystemExit("no monitor")
mbuf = b""


def mprompt(timeout=90, after=None):
    global mbuf
    end = time.monotonic() + timeout
    while True:
        clean = mbuf.replace(b"\r", b"")
        if re.search(rb"\(monitor\) $", clean) and (after is None or after in clean):
            break
        mon.settimeout(max(0.1, end - time.monotonic()))
        d = mon.recv(65536)
        if not d:
            raise SystemExit("the monitor went away (see %s)" % logf)
        mbuf += d
    mbuf = b""
    return clean


def cmd(text):
    mon.sendall(text.encode() + b"\n")
    out = mprompt(after=text.encode())
    out = out[out.rindex(text.encode()) + len(text):]
    return "\n".join(l for l in out.decode("ascii", "replace").split("\n") if l.strip() and not l.startswith("(")).strip()


def num(text):
    return int(cmd(text).split()[-1], 0)


def hostlog():
    return [l.split("HmNrfUsbd host: ", 1)[1].strip() for l in open(logf, errors="replace") if "HmNrfUsbd host: " in l]


def opens():
    return sum("the port is open" in l for l in hostlog())


def enumerated_again(before, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        uart.pump(0.3)
        if opens() > before:
            return True
    return False


class Host:
    def __init__(self, ein, eout):
        self.ein, self.eout = ein, eout
        self.pending = b""

    def send(self, data, zlp=False):
        cmd('sysbus.usbd %s %d "%s"' % ("HostSendZlp" if zlp else "HostSend", self.eout, data.hex() or "-"))

    def poll(self):
        r = cmd("sysbus.usbd HostRecv %d" % self.ein).split()[-1].strip('"')
        if r != "none":
            self.pending += bytes.fromhex(r)

    def read(self, n, timeout=30):
        end = time.monotonic() + timeout
        while len(self.pending) < n and time.monotonic() < end:
            self.poll()
            if len(self.pending) < n:
                time.sleep(0.05)
        d, self.pending = self.pending[:n], self.pending[n:]
        return d


def ctl(bm, req, val, idx, ln, data=b"", timeout=20):
    cmd('sysbus.usbd HostCtl %d %d %d %d %d "%s"' % (bm, req, val, idx, ln, data.hex() or "-"))
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = cmd("sysbus.usbd HostCtlResult").split()[-1].strip('"')
        if r != "pending":
            return None if r == "stall" else bytes.fromhex("" if r == "empty" else r)
        time.sleep(0.05)
    return "timeout"


def interfaces(cfg):
    ifs, i = [], 0
    while i + 1 < len(cfg) and cfg[i]:
        l, t = cfg[i], cfg[i + 1]
        if t == 4:
            ifs.append([cfg[i + 2], cfg[i + 3], cfg[i + 5], cfg[i + 6], cfg[i + 7], []])
        elif t == 5 and ifs:
            ifs[-1][5].append((cfg[i + 2], cfg[i + 3]))
        i += l
    return ifs


def bulk_eps(ifs, cls):
    for f in ifs:
        if f[2] == cls and any(t == 2 for _, t in f[5]):
            ein = [e & 7 for e, t in f[5] if t == 2 and e & 0x80][0]
            eout = [e for e, t in f[5] if t == 2 and not e & 0x80][0]
            return f[0], ein, eout
    return None, None, None


tagn = [0]


def cbw(cb, dlen, din):
    tagn[0] += 1
    return struct.pack("<IIIBBB", 0x43425355, tagn[0], dlen, 0x80 if din else 0, 0, len(cb)) + cb.ljust(16, b"\0")


def bot(h, cb, dlen, din, data=None, timeout=60):
    h.send(cbw(cb, dlen, din))
    if data is not None:
        h.send(data)
    got = h.read(dlen, timeout) if din else b""
    csw = h.read(13, timeout)
    if len(csw) < 13:
        return got, None, None
    sig, tag, res, st = struct.unpack("<IIIB", csw)
    if sig != 0x53425355 or tag != tagn[0]:
        return got, None, None
    return got, st, res


def rd10(lba, n):
    return bytes([0x28, 0]) + struct.pack(">I", lba) + bytes([0]) + struct.pack(">H", n) + bytes([0])


def wr10(lba, n):
    return bytes([0x2A, 0]) + struct.pack(">I", lba) + bytes([0]) + struct.pack(">H", n) + bytes([0])


def model_stats():
    r = cmd("sysbus.usbd ModelStats").split('"')
    v = [int(x) for x in r[1].split()] if len(r) > 1 and r[1] != "none" else []
    return v


def drive_setup():
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs = interfaces(cfg)
    msc_if, din, dout = bulk_eps(ifs, 8)
    return msc_if, din, dout


try:
    mprompt(120)
    cmd("start")
    uart = Line(uport, "uart")
    usb = Line(hport, "usb")
    check(uart.wait(r"hamsh\$ ", 120) is not None, "the system starts; a prompt on the UART")
    m = re.search(rb"delay_us\(50\) across its clock's wrap: (\d+) clock reads", uart.buf)
    check(m is not None and m.group(1) == b"52",
          "delay_us(50) across its reference clock's wrap (soc/imxrt/delay.ad): 52 clock reads (%s), not a wait for the clock to come round" % (m.group(1).decode() if m else "no line"))
    t0 = time.monotonic()
    while time.monotonic() - t0 < 30 and opens() == 0:
        uart.pump(0.2)
    h = hostlog()
    check(opens() == 1, "enumerated, the console's port opened")
    check("bus reset ended: full speed" in h and num("sysbus.usbd Speed") == 0,
          "full speed: the host offered high speed at the bus reset and the port came up at full speed (PORTSC1.PFSC)")
    m = [l for l in h if l.startswith("ok: string 3:")]
    check(m and '"64F00C112B1A5D8E"' in m[0], "the serial number is the chip's id from OCOTP CFG1, CFG0 (the model's: %s)" % (m[0] if m else "-"))
    t = uart.sh("cat /dev/usb/stats")
    check(t is not None and re.search(r"^ready_timeouts 0$", t, re.M), "/dev/usb/stats: PLL3 locked and the controller's reset ended (ready_timeouts 0)")
    # ---- mass storage: big transfers ----
    n0 = opens()
    t = uart.sh("usb set serial drive", 90)
    check(t is not None and "usb: drive: started /bin/usbdisk" in t and enumerated_again(n0), "usb set serial drive: usbdisk on its RAM disk")
    msc_if, din, dout = drive_setup()
    D = Host(din, dout)
    cap, st, _ = bot(D, bytes([0x25] + [0] * 9), 8, True)
    nblk = struct.unpack(">I", cap[:4])[0] + 1 if len(cap) == 8 else 0
    check(st == 0 and nblk == 128, "drive: READ CAPACITY: %d blocks of 512 (64 KiB)" % nblk)
    t1 = time.monotonic()
    whole, st, res = bot(D, rd10(0, 128), 65536, True, timeout=120)
    dt = time.monotonic() - t1
    b5, st2, _ = bot(D, rd10(5, 1), 512, True)
    check(st == 0 and res == 0 and len(whole) == 65536 and whole[510:512] == b"\x55\xaa" and whole[5 * 512:6 * 512] == b5,
          "drive: the whole disk in one READ (10) of 64 KiB (a transfer of four 16 KiB dTDs): the boot sector, and block 5 as read alone (%.2f s, %.0f KB/s in the model)" % (dt, 64 / dt if dt else 0))
    pat = bytes((i * 13 + (i >> 9)) & 0xFF for i in range(65536))
    t1 = time.monotonic()
    _, st, res = bot(D, wr10(0, 128), 65536, False, pat, timeout=120)
    dt2 = time.monotonic() - t1
    back, st2, _ = bot(D, rd10(0, 128), 65536, True, timeout=120)
    check(st == 0 and res == 0 and st2 == 0 and back == pat, "drive: 64 KiB written in one WRITE (10) and read back the same (%.2f s, %.0f KB/s in the model)" % (dt2, 64 / dt2 if dt2 else 0))
    odd = bytes(range(256)) * 2
    _, st, _ = bot(D, wr10(77, 1), 512, False, odd)
    b77, st2, _ = bot(D, rd10(77, 1), 512, True)
    check(st == 0 and st2 == 0 and b77 == odd, "drive: one block at block 77, written and read back")
    # ---- a halt the host sets, and clears ----
    s0 = num("sysbus.usbd StallIn %d" % din)
    r = ctl(0x02, 3, 0, 0x80 | din, 0)
    check(r == b"", "SET_FEATURE(ENDPOINT_HALT) on the bulk IN endpoint %02x: accepted" % (0x80 | din))
    D.send(cbw(rd10(3, 1), 512, True))
    time.sleep(1.0)
    D.poll()
    s1 = num("sysbus.usbd StallIn %d" % din)
    check(s1 > s0 and D.pending == b"", "... the host's IN tokens get STALL (%d), no data" % (s1 - s0))
    r = ctl(0x02, 1, 0, 0x80 | din, 0)
    got = D.read(512)
    csw = D.read(13)
    ok = r == b"" and len(got) == 512 and got == pat[3 * 512:4 * 512] and len(csw) == 13 and csw[12] == 0
    check(ok, "... CLEAR_FEATURE: the data under way comes, DATA0 first (the host checks the toggle), the command ends well (%r, %d bytes, CSW %s)" % (r, len(got), csw.hex()))
    # ---- a bus reset and a pulled cable in the middle of transfers ----
    st0 = uart.sh("cat /dev/usb/stats") or ""
    r0 = int((re.search(r"^bus_resets (\d+)$", st0, re.M) or [0, 0])[1])
    D.send(cbw(rd10(0, 128), 65536, True))
    time.sleep(0.3)
    n0 = opens()
    cmd("sysbus.usbd BusReset")
    check(enumerated_again(n0), "a bus reset by the host with 64 KiB of IN data under way: enumerated again")
    st1 = uart.sh("cat /dev/usb/stats ; ps") or ""
    r1 = int((re.search(r"^bus_resets (\d+)$", st1, re.M) or [0, 0])[1])
    msc_if, din, dout = drive_setup()
    D = Host(din, dout)
    inq, st, _ = bot(D, bytes([0x12, 0, 0, 0, 36, 0]), 36, True)
    check(r1 > r0 and "usbdisk" in st1 and st == 0 and inq[16:24] == b"RAM disk", "... the driver saw it (bus_resets %d -> %d), usbdisk went on, INQUIRY answered (%s, %r)" % (r0, r1, st, inq[:24]))
    D.send(cbw(rd10(0, 128), 65536, True))
    time.sleep(0.3)
    n0 = opens()
    cmd("sysbus.power Vbus false")
    time.sleep(1.0)
    t = uart.sh("cat /dev/usb/ctl")
    check(t is not None and "state off (no VBUS)" in t, "the cable pulled with 64 KiB of IN data under way: the controller off")
    cmd("sysbus.power Vbus true")
    ok = enumerated_again(n0)
    msc_if, din, dout = drive_setup()
    D = Host(din, dout)
    b5b, st, _ = bot(D, rd10(5, 1), 512, True)
    check(ok and st == 0 and b5b == back[5 * 512:6 * 512], "... plugged in again: enumerated, and the disk reads as before (%s, %s, %d bytes)" % (ok, st, len(b5b)))
    # ---- NCM: an empty packet after an NTB of whole packets ----
    n0 = opens()
    t = uart.sh("usb set serial net", 90)
    check(t is not None and "usb: net: started /bin/netd" in t and enumerated_again(n0), "usb set serial net: netd started (%r)" % (t or "")[-160:])
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs = interfaces(cfg)
    ncm_if = [f[0] for f in ifs if f[2] == 2 and f[3] == 13][0]
    r = ctl(0x01, 11, 1, ncm_if + 1, 0)
    ndi = [f for f in ifs if f[0] == ncm_if + 1 and f[1] == 1][0]
    nin = [e & 7 for e, t_ in ndi[5] if e & 0x80][0]
    nout = [e for e, t_ in ndi[5] if not e & 0x80][0]
    nif = [f for f in ifs if f[0] == ncm_if][0]
    note = Host([e & 7 for e, t_ in nif[5] if t_ == 3][0], 0)
    note.read(24, 10)
    t = uart.sh("cat /net/ether0/addr")
    mm = re.search(r"^(06[0-9a-f]{10})$", t or "", re.M)
    dmac = bytes.fromhex(mm.group(1)) if mm else b"\x06" + b"\0" * 5
    hmac = b"\x02" + dmac[1:]

    def csum(b):
        if len(b) % 2:
            b += b"\0"
        s = sum(struct.unpack("!%dH" % (len(b) // 2), b))
        while s >> 16:
            s = (s & 0xFFFF) + (s >> 16)
        return (~s) & 0xFFFF

    def ntb(frame, seq):
        ndp = struct.pack("<IHH", 0x304D434E, 16, 0) + struct.pack("<HHHH", 28, len(frame), 0, 0)
        return struct.pack("<IHHHH", 0x484D434E, 12, seq, 28 + len(frame), 12) + ndp + frame
    N = Host(nin, nout)
    z0 = num("sysbus.usbd ZlpIn %d" % nin)
    payload = b"z" * 58                       # NTB: 28 + 14 + 20 + 8 + 58 = 128 bytes, two whole packets
    icmp = struct.pack("!BBHHH", 8, 0, 0, 0x4242, 1) + payload
    icmp = icmp[:2] + struct.pack("!H", csum(icmp)) + icmp[4:]
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(icmp), 9, 0, 64, 1, 0, bytes([192, 168, 7, 1]), bytes([192, 168, 7, 2]))
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    arpq = b"\xff" * 6 + hmac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + hmac + bytes([192, 168, 7, 1]) + b"\0" * 6 + bytes([192, 168, 7, 2])
    N.send(ntb(arpq, 1))
    N.read(28 + 60, 10)                       # the reply: one NTB, the frame padded to 60 bytes
    N.pending = b""
    N.send(ntb(dmac + hmac + b"\x08\x00" + ip + icmp, 2), True)     # (whole packets: the host ends the NTB with an empty packet too)
    rep = N.read(128, 20)
    time.sleep(0.5)
    z1 = num("sysbus.usbd ZlpIn %d" % nin)
    check(len(rep) == 128 and rep[:4] == b"NCMH" and z1 > z0, "net: the echo reply's NTB is 128 bytes, two whole packets, and an empty packet follows it (%d; %d bytes: %s)" % (z1 - z0, len(rep), rep[:16].hex()))
    # ---- back to serial; the model's rules ----
    n0 = opens()
    uart.sh("usb set serial", 90)
    check(enumerated_again(n0), "usb set serial: the console alone again")
    usb.send(b"\r")
    t = usb.sh("echo t41-console-again")
    check(t is not None and "\nt41-console-again\n" in t, "the console on the USB line works")
    h = hostlog()
    bad = [l for l in h if l.startswith("BAD")]
    check(not bad, "host: no wrong answer, no wrong data toggle in the whole run (%s)" % (bad[:3] if bad else "%d lines" % len(h)))
    ms = model_stats()
    check(len(ms) == 6 and ms[0] == 0, "the model saw no broken rule: %s" % (ms[0] if ms else "?"))
    # (OUT straight into the program arena needs a buffer on a cache line,
    # which usbdisk's and mtpd's are not: they go through the bounce buffer;
    # tests/imxrt/usbdctest.sh checks that path at register level)
    check(len(ms) == 6 and ms[1] > 0 and ms[3] > 0,
          "... with the cache's maintenance checked on %d IN and %d OUT dTDs in the cached program arena (%d cache operations by address)" % (ms[1], ms[2], ms[3]) if len(ms) == 6 else "model stats")
    check(len(ms) == 6 and ms[4] == 0, "... and no dTD ended with an error (a packet longer than its dTD): %s" % (ms[4] if ms else "?"))
finally:
    try:
        mon.sendall(b"quit\n")
        proc.wait(timeout=15)
    except Exception:
        proc.kill()
    log.close()
print("[t41] %d checks, %d failures" % (nok + fails, fails))
sys.exit(1 if fails else 0)
