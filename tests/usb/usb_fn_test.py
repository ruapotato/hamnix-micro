#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""usb_fn_test.py BUILD_DIR OUT_DIR

The USB functions (drivers/usb/, docs/usb.md) against a USB host model.
Written for the Feather nRF52840 in Renode (retired: tag feather-legacy);
the Teensy's USB test runs it (tests/imxrt/usbsys.sh: RENODE is the
stand-in tests/imxrt/usbsys_renode.py, the Teensy's image and its
controller's model in QEMU).  The model's host
enumerates whatever the device offers and takes the first CDC-ACM pair as
the console; this script plays the class drivers of a PC on the other
endpoints (sysbus.usbd HostSend / HostRecv / HostCtl).  EMULATOR ONLY: the
model is the same reading of the documents as the driver; the real Feather
runs are in docs/usb.md.

  * `usb set serial drive mtp net`: one composite device, the descriptors
    (interface association for the CDC pairs, the classes, the endpoints),
    the console still on the USB line, the programs started;
  * drive: usbdisk's RAM disk over bulk-only mass storage: GET_MAX_LUN,
    INQUIRY, READ CAPACITY, the FAT12 boot sector and README.TXT, a WRITE
    read back, an unknown command failing with the right sense, a failing
    read padded;
  * mtp: mtpd on /tmp: device info, storage, the objects of /tmp, a file
    read whole and in part, a folder of 500 files (every name, the same
    handles listed again, the first and last read, one deleted), a file
    sent and seen on the device, deleted; names sent of 243 characters
    (whole) and 251 (refused: the path), on norfs 63 and 64 (refused);
  * net: CDC-NCM parameters, the data interface's alternate setting 1, the
    link notifications, NTBs both ways: netd answers ARP, an IPv4 ping, an
    IPv6 neighbour solicitation and an IPv6 ping; /net/ether0's files;
  * `usb set serial 9p`: 9P over the second ACM line with exportfs on it
    (tools/hm9p.py's client through the model);
  * refusals (an unknown function, too many endpoints); `usb boot` with an
    /etc/usb.conf;
  * mtp /sd: MTP onto the card (T41USB_CARD, tests/imxrt/usbsys.sh): a file
    from the PC made there, names in UTF-8 and of 200 characters, a folder,
    read back, the card read on the PC (mtools, fsck.fat), all deleted;
  * back to `usb set serial`: the device of before, the programs ended.
Exit status 0 when all passed; 77 when there is no Renode.
"""
import os, re, socket, struct, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import hm9p  # noqa: E402

RENODE = os.environ.get("RENODE", os.path.join(ROOT, "tests/imxrt/usbsys_renode.py"))   # the USB host (tests/imxrt/usbsys.sh sets it)
BUILD, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
fails = 0
nok = 0


def check(cond, what):
    global fails, nok
    if cond:
        nok += 1
        print("[usbfn] ok: " + what, flush=True)
    else:
        fails += 1
        print("[usbfn] FAIL: " + what, flush=True)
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
    print("[usbfn] SKIP: no Renode at %s (set RENODE=)" % RENODE)
    sys.exit(77)
logf = os.path.join(OUT, "renode.log")
log = open(logf, "wb")
proc = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", RENODE, "--disable-gui", "--port", str(mport), "-e", "include @" + rescf],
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
    out = mprompt(after=text[:60].encode())
    out = out[out.rindex(text[:60].encode()) + min(60, len(text)):]
    if len(text) > 60:
        out = out[out.find(b"\n"):]
    return "\n".join(l for l in out.decode("ascii", "replace").split("\n")
                     if l.strip() and not l.startswith("(") and "Starting emulation" not in l).strip()


def num(text):
    r = cmd(text)
    return int(r.split()[-1], 0)


def hostlog():
    return [l.split("HmNrfUsbd host: ", 1)[1].strip() for l in open(logf, errors="replace") if "HmNrfUsbd host: " in l]


def opens():
    return sum("the port is open" in l for l in hostlog())


class Host:
    """The PC's side of one function's endpoints, through the model."""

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
                time.sleep(0.1)
        d, self.pending = self.pending[:n], self.pending[n:]
        return d


def ctl(bm, req, val, idx, ln, data=b"", timeout=20):
    cmd('sysbus.usbd HostCtl %d %d %d %d %d "%s"' % (bm, req, val, idx, ln, data.hex() or "-"))
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        r = cmd("sysbus.usbd HostCtlResult").split()[-1].strip('"')
        if r != "pending":
            return None if r == "stall" else bytes.fromhex("" if r == "empty" else r)
        time.sleep(0.1)
    return "timeout"


def interfaces(cfg):
    """[(number, alt, class, subclass, protocol, [endpoint addresses])] and the IADs."""
    ifs, iads, i = [], [], 0
    while i + 1 < len(cfg) and cfg[i]:
        l, t = cfg[i], cfg[i + 1]
        if t == 4:
            ifs.append([cfg[i + 2], cfg[i + 3], cfg[i + 5], cfg[i + 6], cfg[i + 7], []])
        elif t == 5 and ifs:
            ifs[-1][5].append((cfg[i + 2], cfg[i + 3]))
        elif t == 11:
            iads.append((cfg[i + 2], cfg[i + 3], cfg[i + 4], cfg[i + 5]))
        i += l
    return ifs, iads


def enumerated_again(before, timeout=60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        uart.pump(0.3)
        if opens() > before:
            return True
    return False


def bulk_eps(ifs, cls):
    for f in ifs:
        if f[2] == cls and any(t == 2 for _, t in f[5]):
            ein = [e & 7 for e, t in f[5] if t == 2 and e & 0x80][0]
            eout = [e for e, t in f[5] if t == 2 and not e & 0x80][0]
            return f[0], ein, eout
    return None, None, None


# ---- mass storage (bulk-only) ----
tagn = [0]


def bot(h, cb, dlen, din, data=None):
    tagn[0] += 1
    cbw = struct.pack("<IIIBBB", 0x43425355, tagn[0], dlen, 0x80 if din else 0, 0, len(cb)) + cb.ljust(16, b"\0")
    h.send(cbw)
    if data is not None:
        h.send(data)
    got = h.read(dlen) if din else b""
    csw = h.read(13)
    if len(csw) < 13:
        return got, None, None
    sig, tag, res, st = struct.unpack("<IIIB", csw)
    if sig != 0x53425355 or tag != tagn[0]:
        return got, None, None
    return got, st, res


# ---- MTP ----
mtid = [0]


def mtp(h, op, params=(), data=None):
    mtid[0] += 1
    h.send(struct.pack("<IHHI", 12 + 4 * len(params), 1, op, mtid[0]) + b"".join(struct.pack("<I", p) for p in params))
    if data is not None:
        h.send(struct.pack("<IHHI", 12 + len(data), 2, op, mtid[0]) + data, zlp=True)
    payload = None
    while True:
        hdr = h.read(12)
        if len(hdr) < 12:
            return payload, None, []
        ln, typ, code, tid = struct.unpack("<IHHI", hdr)
        body = h.read(ln - 12)
        if typ == 2:
            payload = body
            if ln % 64 == 0:
                pass                    # (the empty packet after it carries nothing)
            continue
        return payload, code, [struct.unpack_from("<I", body, 4 * k)[0] for k in range(len(body) // 4)]


def mtp_str(b, o):
    n = b[o]
    if n == 0:
        return "", o + 1
    s = b[o + 1:o + 1 + 2 * n].decode("utf-16-le").rstrip("\0")
    return s, o + 1 + 2 * n


def mtp_pstr(s):
    if not s:
        return b"\0"
    u = (s + "\0").encode("utf-16-le", "surrogatepass")     # (a character beyond U+FFFF is two units)
    return bytes([len(u) // 2]) + u


# ---- the card (mtp /sd) ----
def fat_entries(img, cluster=None):
    """A folder of a FAT32 image (the root, or the one at `cluster`): its
    8.3 entries, each {sfn, clu, long}: long the name its long-name slots
    give (checksums checked), decoded from UTF-16 here (as
    tests/sd/utf8_card.py reads them), or its 8.3 name."""
    d = open(img, "rb").read()
    spc, rsvd, nfats = d[13], struct.unpack_from("<H", d, 14)[0], d[16]
    spf, root = struct.unpack_from("<I", d, 36)[0], struct.unpack_from("<I", d, 44)[0]
    fat, data = rsvd * 512, (rsvd + nfats * spf) * 512
    c, out, run = cluster or root, [], []
    while 2 <= c < 0x0FFFFFF8:
        base = data + (c - 2) * spc * 512
        for i in range(spc * 16):
            e = d[base + 32 * i:base + 32 * i + 32]
            if e[0] == 0:
                return out
            if e[0] == 0xE5:
                run = []
            elif e[11] == 0x0F:
                run.append(e)
            elif not e[11] & 8:
                ck = 0
                for b in e[:11]:
                    ck = (((ck & 1) << 7) + (ck >> 1) + b) & 0xFF
                long = None
                if run and all(x[13] == ck for x in run):
                    u = b"".join(x[1:11] + x[14:26] + x[28:32] for x in reversed(run))
                    u = [struct.unpack_from("<H", u, 2 * k)[0] for k in range(len(u) // 2)]
                    u = u[:u.index(0)] if 0 in u else [x for x in u if x != 0xFFFF]
                    long = b"".join(struct.pack("<H", x) for x in u).decode("utf-16-le", "surrogatepass")
                if long is None:            # 8.3 alone: its case flags (lower-case base 0x08, extension 0x10)
                    b_, x_ = e[:8].decode("latin1").rstrip(), e[8:11].decode("latin1").rstrip()
                    long = (b_.lower() if e[12] & 8 else b_) + ("." + (x_.lower() if e[12] & 16 else x_) if x_ else "")
                if e[0] != 0x2E:
                    out.append({"sfn": e[:11], "clu": struct.unpack_from("<H", e, 20)[0] << 16 | struct.unpack_from("<H", e, 26)[0], "long": long})
                run = []
        c = struct.unpack_from("<I", d, fat + 4 * c)[0] & 0x0FFFFFFF
    return out


# ---- Ethernet in NTBs ----
def ntb(frame, seq=0):
    ndp = struct.pack("<IHH", 0x304D434E, 16, 0) + struct.pack("<HHHH", 28, len(frame), 0, 0)
    return struct.pack("<IHHHH", 0x484D434E, 12, seq, 28 + len(frame), 12) + ndp + frame


def ntb_frames(h, timeout=20):
    hdr = h.read(12, timeout)
    if len(hdr) < 12:
        return []
    sig, hl, seq, blk, ndp = struct.unpack("<IHHHH", hdr)
    rest = h.read(blk - 12, timeout)
    b = hdr + rest
    out = []
    if sig != 0x484D434E:
        return [b"BAD NTH " + b[:16]]
    while ndp:
        _, nl, nxt = struct.unpack_from("<IHH", b, ndp)
        for k in range((nl - 8) // 4):
            off, ln = struct.unpack_from("<HH", b, ndp + 8 + 4 * k)
            if off == 0 or ln == 0:
                break
            out.append(b[off:off + ln])
        ndp = nxt
    return out


def csum(b):
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack("!%dH" % (len(b) // 2), b))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


try:
    mprompt(120)
    cmd("logLevel 1 sysbus.usbd")
    cmd("start")
    uart = Line(uport, "uart")
    usb = Line(hport, "usb")
    check(uart.wait(r"hamsh\$ ", 120) is not None, "the system starts; a prompt on the UART")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 30 and opens() == 0:
        uart.pump(0.2)
    check(opens() == 1 and cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"').startswith("09024300"), "default: serial alone, the 67-byte device of before")
    t = uart.sh("cat /dev/usb/ctl")
    check(t is not None and "functions serial\n" in t and "state configured" in t and re.search(r"serial [0-9A-F]{16}", t), "/dev/usb/ctl: functions serial, configured, the serial number")
    # ---- serial drive mtp net ----
    uart.sh("echo hello from the device > /tmp/hello.txt")
    uart.sh("seq 1 300 > /tmp/numbers")
    # a folder of 500 files for MTP (mtpd showed a PC 96 objects until
    # 2026-12-17), in /tmp/many: the folder of an hmfs on the flash chip's
    # model (/tmp has 128 entries on the Teensy), bound there.  Empty but
    # the first and the last
    t = uart.sh('mkflashfs -t hmfs ; mkdir /n/flash/many ; for i in range(500): { f = open("/n/flash/many/f" + str(i) + ".txt", "wb") ; f.close() } ; '
                'echo 0 > /n/flash/many/f0.txt ; echo 499 > /n/flash/many/f499.txt ; mkdir /tmp/many ; bind /n/flash/many /tmp/many ; '
                "mkdir /tmp/nor ; bind '#n' /tmp/nor ; ls /tmp/many | wc -l", 900)
    check(t is not None and re.search(r"^\s*500\s*$", t, re.M) is not None, "mtp: 500 files made in /tmp/many (an hmfs folder bound there: %r)" % (t or "")[-200:])
    uart.sh("echo 'mtp /tmp' > /etc/usb.conf")
    n0 = opens()
    t = uart.sh("usb set serial drive mtp net", 90)
    check(t is not None and "usb: drive: started /bin/usbdisk" in t and "usb: mtp: started /bin/mtpd" in t and "usb: net: started /bin/netd" in t,
          "usb set serial drive mtp net: the programs started (usbdisk, mtpd, netd)")
    check(enumerated_again(n0), "... the device left the bus and was enumerated again, the console's port opened")
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs, iads = interfaces(cfg)
    classes = sorted(set((f[2], f[3], f[4]) for f in ifs))
    check(cfg[4] == 6 and len(cfg) == cfg[2] | cfg[3] << 8, "configuration: %d bytes, %d interfaces" % (len(cfg), cfg[4]))
    check((2, 2, 0) in classes and (8, 6, 0x50) in classes and (6, 1, 1) in classes and (2, 13, 0) in classes and (10, 0, 1) in classes,
          "interfaces: CDC-ACM, mass storage (SCSI, bulk-only), still image (MTP), CDC-NCM with its data interface (classes %s)" % classes)
    check(len(iads) == 2 and iads[0][:3] == (0, 2, 2) and iads[1][2] == 2, "interface associations for the two CDC pairs: %s" % iads)
    eps = [e for f in ifs for e, _ in f[5]]
    check(len(set(eps)) == len(eps) and len([e for e in eps if e & 0x80]) == 7 and len([e for e in eps if not e & 0x80]) == 4,
          "endpoints: 7 IN, 4 OUT, none used twice: %s" % " ".join("%02x" % e for e in eps))
    check(any('string 2: "Hamnix Micro"' in l for l in hostlog()[-30:]), "the product string of a composite device: Hamnix Micro")
    usb.send(b"\r")
    t = usb.sh("echo console-on-the-composite-device")
    check(t is not None and "\nconsole-on-the-composite-device\n" in t, "the console works on the USB line of the composite device")
    t = uart.sh("cat /dev/usb/ctl")
    check(t is not None and "functions serial drive mtp net" in t and t.count("program attached") == 3, "/dev/usb/ctl: the list, usbdisk, mtpd and netd attached")
    # ---- drive ----
    _, din, dout = bulk_eps(ifs, 8)
    msc_if = [f[0] for f in ifs if f[2] == 8][0]
    D = Host(din, dout)
    r = ctl(0xA1, 0xFE, 0, msc_if, 1)
    check(r == b"\x00", "drive: GET_MAX_LUN: one unit (%r)" % r)
    inq, st, res = bot(D, bytes([0x12, 0, 0, 0, 36, 0]), 36, True)
    check(st == 0 and inq[0] == 0 and inq[1] == 0x80 and inq[8:16] == b"Hamnix  " and inq[16:24] == b"RAM disk", "drive: INQUIRY: a removable direct-access device, Hamnix RAM disk (%r)" % inq[:32])
    cap, st, _ = bot(D, bytes([0x25] + [0] * 9), 8, True)
    nblk = struct.unpack(">II", cap)[0] + 1 if len(cap) == 8 else 0
    check(st == 0 and nblk in (48, 128) and cap[4:] == b"\0\0\x02\0", "drive: READ CAPACITY: %d blocks of 512 (USBDISK_KB: 24 KiB on the Feather, 64 on the Teensy)" % nblk)
    b0, st, _ = bot(D, bytes([0x28, 0, 0, 0, 0, 0, 0, 0, 1, 0]), 512, True)
    check(st == 0 and b0[510:512] == b"\x55\xaa" and b0[54:62] == b"FAT12   " and b0[43:53] == b"HAMNIX-RAM", "drive: READ (10) of block 0: a FAT12 boot sector, label HAMNIX-RAM")
    b2, st, _ = bot(D, bytes([0x28, 0, 0, 0, 0, 2, 0, 0, 2, 0]), 1024, True)
    check(st == 0 and b2[32:43] == b"README  TXT" and b2[512:530] == b"A RAM disk on Hamn", "drive: the root directory has README.TXT, and its data reads back (two blocks at once)")
    pat = bytes((i * 7 + 3) & 0xFF for i in range(1024))
    _, st, _ = bot(D, bytes([0x2A, 0, 0, 0, 0, 20, 0, 0, 2, 0]), 1024, False, pat)
    back, st2, _ = bot(D, bytes([0x28, 0, 0, 0, 0, 20, 0, 0, 2, 0]), 1024, True)
    check(st == 0 and st2 == 0 and back == pat, "drive: WRITE (10) of two blocks, READ (10) gives them back")
    # a WRITE (10) of one block whose data stage is longer than the block
    # (a host may say more than the command takes), and what follows the
    # block looks like a command block: a WRITE (10) of block 21.  The
    # block is written, the rest is read and dropped as the data it is
    # (the residue says 31), block 21 is as it was, and the next command
    # block is answered.  (Until 2026-12-24 the rest stayed unread and was
    # taken for the next command.)
    pat2 = bytes((i * 5 + 1) & 0xFF for i in range(512))
    fake = struct.pack("<IIIBBB", 0x43425355, 0x7777, 512, 0, 0, 10) + bytes([0x2A, 0, 0, 0, 0, 21, 0, 0, 1, 0]).ljust(16, b"\0")
    _, st, res = bot(D, bytes([0x2A, 0, 0, 0, 0, 20, 0, 0, 1, 0]), 512 + 31, False, pat2 + fake)
    back, st2, _ = bot(D, bytes([0x28, 0, 0, 0, 0, 20, 0, 0, 2, 0]), 1024, True)
    check(st == 0 and res == 31 and st2 == 0 and back == pat2 + pat[512:], "drive: a WRITE (10) whose data goes on past its block with what looks like a command: the block written, the rest dropped (residue 31), block 21 untouched, the next command answered (%r %r %r)" % (st, res, st2))
    _, st, _ = bot(D, bytes([0x00] + [0] * 5), 0, False)
    check(st == 0, "drive: TEST UNIT READY passes")
    _, st, _ = bot(D, bytes([0xA1] + [0] * 11), 0, False)
    sn, st2, _ = bot(D, bytes([0x03, 0, 0, 0, 18, 0]), 18, True)
    check(st == 1 and st2 == 0 and sn[2] == 5 and sn[12] == 0x20, "drive: an unknown command fails, REQUEST SENSE says ILLEGAL REQUEST / INVALID COMMAND OPERATION CODE")
    pad, st, res = bot(D, bytes([0x28, 0, 0, 0, 0, (nblk or 48) + 12, 0, 0, 1, 0]), 512, True)
    check(st == 1 and len(pad) == 512 and pad == b"\0" * 512 and res == 512, "drive: a READ past the end fails with its data stage filled with zeros (residue 512)")
    _, st, _ = bot(D, bytes([0x1A, 0, 0x3F, 0, 4, 0]), 4, True)
    check(st == 0, "drive: MODE SENSE (6) answered")
    # ---- mtp ----
    _, min_, mout = bulk_eps(ifs, 6)
    M = Host(min_, mout)
    di, code, _ = mtp(M, 0x1001)
    ok = code == 0x2001 and di is not None
    if ok:
        o = 8
        ext, o = mtp_str(di, o)
        o += 2
        nops = struct.unpack_from("<I", di, o)[0]
        opsl = struct.unpack_from("<%dH" % nops, di, o + 4)
        o += 4 + 2 * nops
        evl = struct.unpack_from("<%dH" % struct.unpack_from("<I", di, o)[0], di, o + 4)
    check(ok and "microsoft.com" in ext and 0x1009 in opsl and 0x100D in opsl, "mtp: GetDeviceInfo: Microsoft's extension, %d operations" % (nops if ok else -1))
    check(ok and sorted(evl) == [0x4002, 0x4003, 0x400A], "mtp: GetDeviceInfo: the events ObjectAdded, ObjectRemoved, StoreFull (%s)" % (" ".join("%04x" % e for e in evl) if ok else None))
    # the events: mtpd writes them to /dev/usb/mtpevent, the kernel sends
    # them on the interface's interrupt endpoint (16 bytes, then an empty
    # packet: a host reads them into a larger buffer)
    mif = [f for f in ifs if f[2] == 6][0]
    mev = [e & 7 for e, t in mif[5] if t == 3 and e & 0x80][0]
    E = Host(mev, 0)
    nev = [0]

    def events(n, timeout=10):
        d = E.read(16 * n, timeout)
        nev[0] += len(d) // 16
        return [struct.unpack_from("<IHHII", d, 16 * k) for k in range(len(d) // 16)]

    def is_ev(e, code, p):
        return e[0] == 16 and e[1] == 4 and e[2] == code and e[4] == p
    _, code, _ = mtp(M, 0x1002, (1,))
    check(code == 0x2001, "mtp: OpenSession")
    sids, code, _ = mtp(M, 0x1004)
    check(code == 0x2001 and sids == struct.pack("<II", 1, 0x10001), "mtp: GetStorageIDs: one storage")
    si, code, _ = mtp(M, 0x1005, (0x10001,))
    desc = mtp_str(si, 26)[0] if si else ""
    check(code == 0x2001 and desc == "tmp", "mtp: GetStorageInfo: read-write, the storage is named tmp (its directory's last name)")
    hd, code, _ = mtp(M, 0x1007, (0x10001, 0, 0xFFFFFFFF))
    handles = list(struct.unpack_from("<%dI" % struct.unpack_from("<I", hd)[0], hd, 4)) if hd else []
    names = {}
    for hnd in handles:
        oi, c2, _ = mtp(M, 0x1008, (hnd,))
        if c2 == 0x2001:
            names[mtp_str(oi, 52)[0]] = (hnd, struct.unpack_from("<I", oi, 8)[0], struct.unpack_from("<H", oi, 4)[0])
    check("hello.txt" in names and "numbers" in names and names["hello.txt"][2] == 0x3004, "mtp: GetObjectHandles and GetObjectInfo of /tmp: %s" % sorted(names))
    data, code, _ = mtp(M, 0x1009, (names.get("numbers", (0,))[0],))
    want = "".join("%d\n" % i for i in range(1, 301)).encode()
    check(code == 0x2001 and data == want, "mtp: GetObject of /tmp/numbers: %d bytes, the same as on the device" % len(data or b""))
    part, code, prm = mtp(M, 0x101B, (names.get("numbers", (0,))[0], 100, 50))
    check(code == 0x2001 and part == want[100:150] and prm[:1] == [50], "mtp: GetPartialObject: 50 bytes from offset 100")
    check(not any(n.startswith(".mtpd") for n in names), "mtp: mtpd's own list of objects (/tmp/.mtpd.*) is not shown")
    # a folder of 500 files: every name, the same handles when it is listed
    # again, the first and the last file read, one deleted
    t0 = time.monotonic()
    mh = names.get("many", (0,))[0]
    hd, code, _ = mtp(M, 0x1007, (0x10001, 0, mh))
    mhs = list(struct.unpack_from("<%dI" % struct.unpack_from("<I", hd)[0], hd, 4)) if hd else []
    many = {}
    for hnd in mhs:
        oi, c2, _ = mtp(M, 0x1008, (hnd,))
        if c2 == 0x2001:
            many[mtp_str(oi, 52)[0]] = (hnd, struct.unpack_from("<I", oi, 8)[0], struct.unpack_from("<I", oi, 38)[0])
    wantn = set("f%d.txt" % i for i in range(500))
    check(code == 0x2001 and len(mhs) == 500 and len(set(mhs)) == 500 and set(many) == wantn and all(v[2] == mh for v in many.values()),
          "mtp: GetObjectHandles of a folder of 500 files: %d handles, %d names, all of them, their parent the folder (%.0f s)" % (len(mhs), len(set(many) & wantn), time.monotonic() - t0))
    hd2, code, _ = mtp(M, 0x1007, (0x10001, 0, mh))
    mhs2 = list(struct.unpack_from("<%dI" % struct.unpack_from("<I", hd2)[0], hd2, 4)) if hd2 else []
    check(code == 0x2001 and mhs2 == mhs, "mtp: the folder listed again: the same 500 handles")
    d0, c0, _ = mtp(M, 0x1009, (many.get("f0.txt", (0,))[0],))
    d9, c9, _ = mtp(M, 0x1009, (many.get("f499.txt", (0,))[0],))
    check(c0 == 0x2001 and d0 == b"0\n" and c9 == 0x2001 and d9 == b"499\n", "mtp: GetObject of the first and the last of the 500 (%r, %r)" % (d0, d9))
    _, code, _ = mtp(M, 0x100B, (many.get("f250.txt", (0,))[0],))
    hd3, code3, _ = mtp(M, 0x1007, (0x10001, 0, mh))
    n3 = struct.unpack_from("<I", hd3)[0] if hd3 else -1
    t = uart.sh("ls /tmp/many | wc -l")
    check(code == 0x2001 and code3 == 0x2001 and n3 == 499 and many.get("f250.txt", (0,))[0] not in list(struct.unpack_from("<%dI" % max(n3, 0), hd3, 4)) and t is not None and re.search(r"^\s*499\s*$", t, re.M) is not None,
          "mtp: DeleteObject of one of the 500: 499 left on the device and in the folder's handles")
    ev = events(1)
    check(len(ev) == 1 and is_ev(ev[0], 0x4003, many.get("f250.txt", (0,))[0]), "mtp: ... and the event ObjectRemoved with its handle (%s)" % ev)
    body = b"sent over MTP\n" * 20
    info = struct.pack("<IHHIHIIIIIIIHII", 0x10001, 0x3000, 0, len(body), 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0) + mtp_pstr("frompc.txt") + b"\0\0\0"
    _, code, prm = mtp(M, 0x100C, (0x10001, 0xFFFFFFFF), info)
    newh = prm[2] if len(prm) >= 3 else 0
    _, code2, _ = mtp(M, 0x100D, (), body)
    t = uart.sh("cat /tmp/frompc.txt | wc")
    check(code == 0x2001 and code2 == 0x2001 and t is not None and "20 60 280" in t, "mtp: SendObjectInfo + SendObject: /tmp/frompc.txt on the device (wc: %r)" % (t or "").strip()[-30:])
    pv, code, _ = mtp(M, 0x9803, (newh, 0xDC07))
    check(code == 0x2001 and pv is not None and mtp_str(pv, 0)[0] == "frompc.txt", "mtp: GetObjectPropValue (file name) of the new object")
    _, code, _ = mtp(M, 0x100B, (newh,))
    t = uart.sh("ls /tmp")
    check(code == 0x2001 and t is not None and "frompc.txt" not in t, "mtp: DeleteObject: gone from /tmp")
    ev = events(2)
    check(len(ev) == 2 and is_ev(ev[0], 0x4002, newh) and is_ev(ev[1], 0x4003, newh) and ev[0][3] != ev[1][3],
          "mtp: events: ObjectAdded when its data was in, ObjectRemoved when it was deleted, each with its transaction (%s)" % ev)
    info = struct.pack("<IHHIHIIIIIIIHII", 0x10001, 0x3001, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0) + mtp_pstr("pcdir") + b"\0\0\0"
    _, code, prm = mtp(M, 0x100C, (0x10001, 0xFFFFFFFF), info)
    dh = prm[2] if len(prm) >= 3 else 0
    ev = events(1)
    _, code2, _ = mtp(M, 0x100B, (dh,))
    ev += events(1)
    check(code == 0x2001 and code2 == 0x2001 and len(ev) == 2 and is_ev(ev[0], 0x4002, dh) and is_ev(ev[1], 0x4003, dh),
          "mtp: a folder made by the PC: ObjectAdded at once, ObjectRemoved when deleted (%s)" % ev)
    # names from the PC up to what the file system takes, never cut (until
    # 2026-12-17 mtpd cut them to 63 characters): 243 in /tmp (a path of
    # 248 bytes: the system's paths are 255 bytes, a few less under a mount
    # point, handbook "How long a name may be"), 251 refused there (the
    # path would be 256); on norfs 63, and 64 refused, a folder too
    # (Invalid_Dataset, nothing made): the flash made norfs, which mtpd
    # sees at /tmp/nor (the flash's server, bound there before mtpd started:
    # a bind made now would be the shell's alone)

    def send_obj(par, name, body=b"x\n", fmt=0x3000):
        info = struct.pack("<IHHIHIIIIIIIHII", 0x10001, fmt, 0, len(body), 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0) + mtp_pstr(name) + mtp_pstr("20261217T120000") * 2 + b"\0"
        _, c1, prm = mtp(M, 0x100C, (0x10001, par), info)
        c2 = None
        if c1 == 0x2001 and fmt != 0x3001:
            _, c2, _ = mtp(M, 0x100D, (), body)
        return c1, c2, (prm[2] if len(prm) >= 3 else 0)
    l243 = "L" * 120 + "o" * 119 + ".txt"
    c1, c2, lh = send_obj(0xFFFFFFFF, l243, b"long\n")
    oi, c3, _ = mtp(M, 0x1008, (lh,))
    t = uart.sh("ls /tmp ; cat /tmp/" + l243)
    check(c1 == 0x2001 and c2 == 0x2001 and c3 == 0x2001 and mtp_str(oi, 52)[0] == l243 and t is not None and ("\n" + l243 + "\n") in t and "\nlong\n" in t,
          "mtp: a name of 243 characters from the PC: the file made with the whole name, its ObjectInfo gives it back (0x%04x 0x%04x)" % (c1 or 0, c2 or 0))
    _, code, _ = mtp(M, 0x100B, (lh,))
    c1, _, _ = send_obj(0xFFFFFFFF, "M" * 251)
    t = uart.sh("ls /tmp")
    check(c1 == 0xA806 and code == 0x2001 and t is not None and "MMMMMMMMMM" not in t and l243 not in t,
          "mtp: a name of 251 characters in /tmp (a path of 256 bytes): refused, Invalid_Dataset (0x%04x), nothing made" % (c1 or 0))
    t = uart.sh("unmount /tmp/many ; mkflashfs -f ; cat /dev/flashctl", 120)
    hd, code, _ = mtp(M, 0x1007, (0x10001, 0, 0xFFFFFFFF))
    nh = 0
    for hnd in (list(struct.unpack_from("<%dI" % struct.unpack_from("<I", hd)[0], hd, 4)) if hd else []):
        oi, c2, _ = mtp(M, 0x1008, (hnd,))
        if c2 == 0x2001 and mtp_str(oi, 52)[0] == "nor":
            nh = hnd
    n63, n64 = "n" * 59 + ".txt", "N" * 60 + ".txt"
    c1, c2, _ = send_obj(nh, n63, b"63\n")
    d1, _, _ = send_obj(nh, n64)
    e1, _, _ = send_obj(nh, "D" * 64, fmt=0x3001)
    t2 = uart.sh("ls /n/flash ; cat /n/flash/" + n63)
    ev = events(3)
    check(len(ev) == 3 and is_ev(ev[0], 0x4002, lh) and is_ev(ev[1], 0x4003, lh) and ev[2][2] == 0x4002,
          "mtp: events for the long names: the 243 made and deleted, the 63 made; none for those refused (%s)" % ev)
    ok = (t is not None and "norfs" in t and nh != 0 and c1 == 0x2001 and c2 == 0x2001 and d1 == 0xA806 and e1 == 0xA806 and t2 is not None
          and t2.count("mtpd: a name from the PC is too long for the file system here") == 2
          and ("\n" + n63 + "\n") in t2 and "\n63\n" in t2 and "NNNNNNNN" not in t2 and "DDDDDDDD" not in t2)
    check(ok, "mtp: on norfs (bound at /tmp/nor): a name of 63 characters made whole; 64, a file and a folder: refused, Invalid_Dataset (0x%04x 0x%04x), nothing made%s"
          % (d1 or 0, e1 or 0, "" if ok else " (handle %d: %r %r)" % (nh, (t or "")[-300:], (t2 or "")[-300:])))
    # names outside ASCII (2026-12-17; mtpd made each such character '_'
    # until then): MTP's UTF-16 is the system's UTF-8 both ways, a character
    # beyond U+FFFF (a surrogate pair) included; half a pair alone is
    # U+FFFD; a name of more than 255 bytes in UTF-8 is refused aloud
    # (Invalid_Dataset), never cut
    def utf(t):
        return t.encode("latin1").decode("utf-8", "replace") if t else ""
    uni = "Caf\u00e9 \u2013 \u00dcn\u00efc\u00f6d\u00e9 \u65e5\u672c \U0001F600.mp3"
    c1, c2, uh = send_obj(0xFFFFFFFF, uni, b"uni\n")
    oi, c3, _ = mtp(M, 0x1008, (uh,))
    pv, c4, _ = mtp(M, 0x9803, (uh, 0xDC07))
    t = utf(uart.sh("ls /tmp ; cat '/tmp/" + uni + "'"))
    check(c1 == 0x2001 and c2 == 0x2001 and c3 == 0x2001 and c4 == 0x2001 and mtp_str(oi, 52)[0] == uni and mtp_str(pv, 0)[0] == uni and ("\n" + uni + "\n") in t and "\nuni\n" in t,
          "mtp: a name with accents, a dash, CJK and an emoji (a surrogate pair) from the PC: made in UTF-8 on the device, its ObjectInfo and its file-name property give it back (0x%04x 0x%04x)" % (c1 or 0, c2 or 0))
    l80 = "\u65e5" * 80
    c1, c2, lh2 = send_obj(0xFFFFFFFF, l80 + ".txt", b"cjk\n")
    oi, c3, _ = mtp(M, 0x1008, (lh2,))
    d1, _, _ = send_obj(0xFFFFFFFF, "\u65e5" * 86)
    t = utf(uart.sh("ls /tmp"))
    check(c1 == 0x2001 and c2 == 0x2001 and mtp_str(oi, 52)[0] == l80 + ".txt" and ("\n" + l80 + ".txt\n") in t and d1 == 0xA806 and "\u65e5" * 81 not in t
          and "more than 255 bytes in UTF-8: refused" in t,
          "mtp: 80 CJK characters and .txt (244 bytes in UTF-8) made whole; 86 (258 bytes, 86 of MTP's 254) refused, Invalid_Dataset (0x%04x), mtpd says why, nothing made" % (d1 or 0))
    c1, c2, sh2 = send_obj(0xFFFFFFFF, "lone\ud800half.txt", b"x\n")
    t = utf(uart.sh("ls /tmp"))
    ev = events(3)
    check(c1 == 0x2001 and "\nlone\ufffdhalf.txt\n" in t, "mtp: a name with half a surrogate pair alone: made with U+FFFD in its place (0x%04x)" % (c1 or 0))
    uart.sh("echo dev > '/tmp/\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac \ud55c\uad6d\uc5b4 \U0001F3B5.txt'")
    hd, code, _ = mtp(M, 0x1007, (0x10001, 0, 0xFFFFFFFF))
    seen = {}
    for hnd in (list(struct.unpack_from("<%dI" % struct.unpack_from("<I", hd)[0], hd, 4)) if hd else []):
        oi, c2, _ = mtp(M, 0x1008, (hnd,))
        if c2 == 0x2001:
            seen[mtp_str(oi, 52)[0]] = hnd
    dn = "\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03ac \ud55c\uad6d\uc5b4 \U0001F3B5.txt"
    data, code, _ = mtp(M, 0x1009, (seen.get(dn, 0),))
    check(dn in seen and code == 0x2001 and data == b"dev\n", "mtp: a file the device made with Greek, Hangul and an emoji in its name: the PC lists it by that name and copies it (%r)" % sorted(k for k in seen if not k.isascii()))
    for hh in (uh, lh2, sh2, seen.get(dn, 0)):
        mtp(M, 0x100B, (hh,))
    t = utf(uart.sh("ls /tmp"))
    ev += events(4)
    check(uni not in t and l80 not in t and "lone" not in t and dn not in t and len(ev) == 7 and [e[2] for e in ev] == [0x4002] * 3 + [0x4003] * 4,
          "mtp: the four deleted by the PC, gone from the device; the events: 3 ObjectAdded, 4 ObjectRemoved (%s)" % [hex(e[2]) for e in ev])
    # more than /tmp can take: the host is told the store is full (not OK),
    # and no truncated file is left behind.  FileMax in /proc/meminfo is the
    # largest file there: the board's chunks (the Feather: 64 KB, so the
    # object is simply larger than a file may be), or the whole file-data
    # heap in PSRAM (the Teensy: about 1 MB here, more than the emulated link
    # carries in a test's time; there /tmp is first filled from the device
    # itself, copies of /bin/hamsh, each larger than the 256 KB a file was
    # cut at before 2026-12-04, until a copy finds no room, and the object
    # is 16 KB.  The first was a file of two copies until 2026-12-16, when
    # hamsh passed 490 KB and two of it no longer fitted the 1 MB)
    def meminfo(key):
        mm = re.search(key + r":\s+(\d+) kB", uart.sh("cat /proc/meminfo") or "")
        return int(mm.group(1)) * 1024 if mm else 0
    fmax = meminfo("FileMax")
    room = fmax
    bigfile = True
    # the object's ObjectInfo first, while /tmp has room for mtpd's record
    # of it in its index there and for the (empty) file: since 2026-12-17
    # SendObjectInfo makes the file; with /tmp full it would be refused
    # there (Store_Full too, but not the case under test), or not, as the
    # index's last page has room
    info = struct.pack("<IHHIHIIIIIIIHII", 0x10001, 0x3000, 0, 1000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0) + mtp_pstr("toobig.bin") + b"\0\0\0"
    _, code, prm = mtp(M, 0x100C, (0x10001, 0xFFFFFFFF), info)
    if fmax > 128 * 1024:
        t = uart.sh("cat /bin/hamsh > /tmp/fill0 ; wc -c /tmp/fill0 ; wc -c /bin/hamsh")
        sz = [int(x) for x in re.findall(r"^\s*(\d+)\s", t or "", re.M)]
        bigfile = len(sz) >= 2 and sz[0] == sz[1] and sz[0] > 256 * 1024
        k = 1
        while k < 12:                       # until a copy finds no room (the pool in PSRAM less the 32nd kept for the kernel; the on-chip heap takes no file data then, mm/slab.ad)
            t = uart.sh("cp /bin/hamsh /tmp/fill%d" % k, 60)
            k += 1
            if t is None or "short write" in t or "cannot" in t:
                break
        room = 0
    big = bytes(range(256)) * ((room + 16384) // 256)
    t0 = time.monotonic()
    mtid[0] += 1
    M.send(struct.pack("<IHHI", 12, 1, 0x100D, mtid[0]))
    whole = struct.pack("<IHHI", 12 + len(big), 2, 0x100D, mtid[0]) + big
    for k in range(0, len(whole), 16384):                # in pieces: one monitor line each
        M.send(whole[k:k + 16384], zlp=(k + 16384 >= len(whole)))
    hdr = M.read(12, 240)
    code2 = struct.unpack("<IHHI", hdr)[2] if len(hdr) == 12 else None
    if len(hdr) == 12:
        M.read(struct.unpack("<I", hdr[:4])[0] - 12)
    t = uart.sh("ls /tmp ; rm /tmp/fill0 /tmp/fill1 /tmp/fill2 /tmp/fill3 /tmp/fill4 /tmp/fill5 /tmp/fill6 /tmp/fill7 /tmp/fill8 /tmp/fill9 /tmp/fill10 /tmp/fill11", 60)
    check(code == 0x2001 and code2 == 0x200C and t is not None and "toobig.bin" not in t and bigfile,
          "mtp: SendObject of %d bytes, more than /tmp can take (FileMax %d kB, %d kB left): Store_Full (0x%04x), no truncated file left%s (%.0f s)"
          % (len(big), fmax // 1024, room // 1024, code2 or 0, "" if fmax <= 128 * 1024 else "; a copy of /bin/hamsh (more than 256 KB) was whole" if bigfile else "; a copy of /bin/hamsh (more than 256 KB) was CUT", time.monotonic() - t0))
    ev = events(2)
    check(len(ev) == 2 and is_ev(ev[0], 0x4003, prm[2] if len(prm) >= 3 else -1) and is_ev(ev[1], 0x400A, 0x10001),
          "mtp: ... and the events ObjectRemoved (the object SendObjectInfo made) and StoreFull (%s)" % ev)
    z = num("sysbus.usbd ZlpIn %d" % mev)
    check(z == nev[0], "mtp: each of the %d events (16 bytes, a whole packet) ended by an empty packet (%d)" % (nev[0], z))
    st = ctl(0xA1, 0x67, 0, [f[0] for f in ifs if f[2] == 6][0], 4)
    check(st == b"\x04\x00\x01\x20", "mtp: GET_DEVICE_STATUS: OK (%r)" % st)
    # ---- net ----
    ncm_if = [f[0] for f in ifs if f[2] == 2 and f[3] == 13][0]
    data_if = ncm_if + 1
    nt = ctl(0xA1, 0x80, 0, ncm_if, 28)
    check(nt is not None and nt != "timeout" and len(nt) == 28 and struct.unpack_from("<I", nt, 4)[0] == 2048 and struct.unpack_from("<H", nt, 26)[0] == 1,
          "net: GET_NTB_PARAMETERS: 16-bit NTBs of 2048 bytes, one datagram per NTB from the host")
    r = ctl(0x01, 11, 1, data_if, 0)
    check(r == b"", "net: SET_INTERFACE: data interface, alternate setting 1")
    nif = [f for f in ifs if f[0] == ncm_if][0]
    notep = [e & 7 for e, t in nif[5] if t == 3][0]
    N0 = Host(notep, 0)
    note = N0.read(24, 10)
    check(len(note) == 24 and note[1] == 0x2A and note[16 + 1] == 0x00 and note[16 + 2] == 1, "net: notifications: CONNECTION_SPEED_CHANGE, NETWORK_CONNECTION (connected)")
    ndi = [f for f in ifs if f[0] == data_if and f[1] == 1][0]
    nin = [e & 7 for e, t in ndi[5] if e & 0x80][0]
    nout = [e for e, t in ndi[5] if not e & 0x80][0]
    Nh = Host(nin, nout)
    t = uart.sh("cat /net/ether0/addr ; cat /net/ether0/ctl")
    m = re.search(r"^(06[0-9a-f]{10})$", t or "", re.M)
    check(m is not None and "link up, ncm" in t, "net: /net/ether0/addr (%s) and ctl: link up, ncm" % (m.group(1) if m else "?"))
    dmac = bytes.fromhex(m.group(1)) if m else b"\x06" + b"\0" * 5
    hmac = bytes.fromhex("02" + (m.group(1)[2:] if m else "0000000000"))
    arpq = b"\xff" * 6 + hmac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + hmac + bytes([192, 168, 7, 1]) + b"\0" * 6 + bytes([192, 168, 7, 2])
    Nh.send(ntb(arpq, 1))
    fr = ntb_frames(Nh)
    ok = len(fr) == 1 and fr[0][12:14] == b"\x08\x06" and fr[0][20:22] == b"\x00\x02" and fr[0][22:28] == dmac and fr[0][0:6] == hmac
    check(ok, "net: an ARP request for 192.168.7.2 in an NTB: netd's reply comes back in an NTB (is-at %s)" % (fr[0][22:28].hex() if fr else "-"))
    payload = b"hamnix-ping-" * 4
    icmp = struct.pack("!BBHHH", 8, 0, 0, 0x1234, 1) + payload
    icmp = icmp[:2] + struct.pack("!H", csum(icmp)) + icmp[4:]
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(icmp), 7, 0, 64, 1, 0, bytes([192, 168, 7, 1]), bytes([192, 168, 7, 2]))
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    Nh.send(ntb(dmac + hmac + b"\x08\x00" + ip + icmp, 2))
    fr = ntb_frames(Nh)
    ok = len(fr) == 1 and fr[0][23] == 1 and fr[0][34] == 0 and fr[0][42:] == payload and csum(fr[0][34:]) == 0 and csum(fr[0][14:34]) == 0
    check(ok, "net: an IPv4 ping to 192.168.7.2: an echo reply with the payload and right checksums")
    ll = bytes([0xfe, 0x80] + [0] * 6 + [dmac[0] ^ 2, dmac[1], dmac[2], 0xff, 0xfe, dmac[3], dmac[4], dmac[5]])
    hll = bytes([0xfe, 0x80] + [0] * 7) + b"\0\0\0\0\0\0\1"

    def icmp6(src, dst, body):
        ph = src + dst + struct.pack("!IxxxB", len(body), 58)
        body = body[:2] + struct.pack("!H", csum(ph + body)) + body[4:]
        return b"\x60\0\0\0" + struct.pack("!HBB", len(body), 58, 255) + src + dst + body
    snm = bytes([0xff, 0x02] + [0] * 9 + [1, 0xff]) + ll[13:]
    ns = icmp6(hll, snm, struct.pack("!BBHI", 135, 0, 0, 0) + ll + b"\x01\x01" + hmac)
    Nh.send(ntb(b"\x33\x33\xff" + ll[13:] + hmac + b"\x86\xdd" + ns, 3))
    fr = ntb_frames(Nh)
    ok = len(fr) == 1 and fr[0][12:14] == b"\x86\xdd" and fr[0][54] == 136 and fr[0][62:78] == ll and fr[0][80:86] == dmac
    if ok:
        p = fr[0][14:]
        ok = csum(p[8:40] + struct.pack("!IxxxB", len(p) - 40, 58) + p[40:]) == 0
    check(ok, "net: an IPv6 neighbour solicitation for fe80::%s: an advertisement with the MAC, right checksum" % ll[8:].hex())
    echo = icmp6(hll, ll, struct.pack("!BBHHH", 128, 0, 0, 7, 1) + payload)
    Nh.send(ntb(dmac + hmac + b"\x86\xdd" + echo, 4))
    fr = ntb_frames(Nh)
    ok = len(fr) == 1 and fr[0][54] == 129 and fr[0][62:] == payload
    if ok:
        p = fr[0][14:]
        ok = csum(p[8:40] + struct.pack("!IxxxB", len(p) - 40, 58) + p[40:]) == 0
    check(ok, "net: an IPv6 ping to the link-local address: an echo reply")
    t = uart.sh("cat /net/ether0/ctl")
    mi = re.search(r"^in_frames (\d+)$", t or "", re.M)
    mo = re.search(r"^out_frames (\d+)$", t or "", re.M)
    check(mi and mo and int(mi.group(1)) >= 4 and int(mo.group(1)) >= 4, "net: /net/ether0/ctl counts the frames both ways (in %s, out %s)" % (mi and mi.group(1), mo and mo.group(1)))
    t = uart.sh("cat /proc/self/ns")
    check(t is not None and "#c/net" in t and "/net" in t, "net: /net is bound in the namespace (#c/net)")
    # ---- refusals ----
    t = uart.sh("usb set serial floppy")
    check(t is not None and "functions are serial 9p drive mtp net ecm" in t, "usb set with an unknown function: refused, the list unchanged")
    t = uart.sh("usb set serial 9p drive mtp net")
    check(t is not None and "not enough endpoints" in t, "usb set with too many functions for 7 IN endpoints: refused")
    t = uart.sh("usb set serial net ecm")
    check(t is not None and "name one" in t, "usb set net ecm: refused (one /net/ether0)")
    # ---- 9p ----
    n0 = opens()
    t = uart.sh("usb set serial 9p", 90)
    check(t is not None and "usb: 9p: started /bin/exportfs" in t and enumerated_again(n0), "usb set serial 9p: re-enumerated, exportfs started on /dev/usb/9p")
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs, iads = interfaces(cfg)
    datas = [f for f in ifs if f[2] == 10]
    check(len(datas) == 2 and len(iads) == 2, "two CDC-ACM pairs, each with an interface association")
    pin = [e & 7 for e, t in datas[1][5] if e & 0x80][0]
    pout = [e for e, t in datas[1][5] if not e & 0x80][0]

    class P9Tr:
        def __init__(self):
            self.h = Host(pin, pout)

        def write(self, d):
            for k in range(0, len(d), 480):
                self.h.send(d[k:k + 480])

        def read_exact(self, n, timeout=30):
            d = self.h.read(n, timeout)
            if len(d) < n:
                raise hm9p.P9Error("timeout")
            return d
    try:
        c = hm9p.Client(P9Tr(), msize=8192)
        v = c.read("/proc/version")
        ls = c.ls("/bin")
        c.write("/tmp/via9p", b"written over the 9P line\n")
        t = uart.sh("cat /tmp/via9p")
        ok = b"Hamnix Micro" in v and "usb" in [e["name"] for e in ls] and t is not None and "written over the 9P line" in t
        check(ok, "9p: Tversion (msize %d), /proc/version read, /bin listed, a file written and read on the device" % c.msize)
    except Exception as e:
        check(False, "9p: a 9P session over the second ACM line: %s" % e)
    t = uart.sh("ps")
    check(t is not None and "exportfs" in t and "mtpd" not in t and "usbdisk" not in t and "netd" not in t, "the programs of functions no longer offered have ended (ps)")
    # ---- `exportfs DIR`: the 9P line as the default transport (docs/9p.md, "in one line") ----
    t = uart.sh("exportfs /")
    check(t is not None and "the USB port's 9P line is being served already" in t and "kill it" in t,
          "exportfs /: the line is served already (usb set's exportfs): it says so and how to take over")
    n0 = opens()
    uart.sh("usb set -n serial", 90)
    enumerated_again(n0)
    t = uart.sh("exportfs /tmp ; echo st=$status")
    check(t is not None and "the USB port does not offer its 9P line" in t and "usb set -n serial 9p" in t and "st=1" in t,
          "exportfs /tmp without the 9p function: status 1, and it says how to get the line (and the other ways)" + ("" if t and "st=1" in t else " %r" % t))
    n0 = opens()
    t = uart.sh("usb set -n serial 9p", 90)
    ok = enumerated_again(n0)
    uart.sh("mkdir /tmp/only ; echo mine > /tmp/only/f")
    t = uart.sh("ns { bind /tmp/only /etc ; exportfs / & }")
    t = (t or "") + (uart.sh("sleep 1") or "")          # (the server's line comes from the background)
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs, iads = interfaces(cfg)
    datas = [f for f in ifs if f[2] == 10]
    pin = [e & 7 for e, t_ in datas[1][5] if e & 0x80][0]
    pout = [e for e, t_ in datas[1][5] if not e & 0x80][0]
    try:
        time.sleep(1.0)
        c = hm9p.Client(P9Tr(), msize=8192)
        etc = sorted(e["name"] for e in c.ls("/etc"))
        root = [e["name"] for e in c.ls("/")]
        t2 = uart.sh("ls /etc")
        check(ok and t is not None and "of this shell's namespace on the USB port's 9P line" in t and "tools/hm9p.py ls /" in t
              and etc == ["f"] and c.read("/etc/f") == b"mine\n" and "bin" in root and t2 is not None and "passwd" in t2,
              "usb set -n serial 9p ; ns { bind /tmp/only /etc ; exportfs / & }: the PC has that shell's namespace (/etc holds only f; the console's /etc is its own)")
    except Exception as e:
        check(False, "exportfs / on the 9P line: %s" % e)
    # ---- /etc/usb.conf and `usb boot` (what init runs at start-up when the file is there) ----
    uart.sh("echo 'functions serial net' > /etc/usb.conf ; echo 'net none' >> /etc/usb.conf")
    n0 = opens()
    t = uart.sh("usb boot", 90)
    ok = enumerated_again(n0)
    t2 = uart.sh("cat /dev/usb/ctl ; ps")
    check(ok and t2 is not None and "functions serial net\n" in t2 and "netd" not in t2 and "exportfs" not in t2,
          "usb boot: /etc/usb.conf's functions set ('serial net'), 'net none' starts no netd, exportfs ended with the 9p function")
    uart.sh("rm /etc/usb.conf")
    # ---- mtp /sd: MTP onto the card (2026-12-17) ----
    # The card (tests/imxrt/usbsys.sh: FAT32, 2 MB, clusters of 512 bytes,
    # /music/Café – Ünïcödé.txt made on the PC by mtools) at /sd, `mtp /sd`
    # in /etc/usb.conf.  The PC makes a file across several clusters, one
    # with accents, CJK and an emoji in its name (a surrogate pair in MTP),
    # one of 200 characters, one of 70 CJK characters (214 bytes of UTF-8,
    # in a folder of its own); reads them back whole and in part; the card
    # as the device left it (CardSave) is read on the PC by mtools: the same
    # names and bytes, and fsck.fat finds nothing; then deletes them all.
    # (mtpd opened files read-write until 2026-12-17, which FAT refuses:
    # `mtp /sd` took no file from a PC, and no test had a card to find it.)
    uart.sh("echo 'mtp /sd' > /etc/usb.conf")
    n0 = opens()
    t = uart.sh("usb set serial mtp", 90)
    ok = t is not None and "usb: mtp: started /bin/mtpd" in t and enumerated_again(n0)
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs, iads = interfaces(cfg)
    _, min_, mout = bulk_eps(ifs, 6)
    M = Host(min_, mout)
    _, code, _ = mtp(M, 0x1002, (1,))
    si, code2, _ = mtp(M, 0x1005, (0x10001,))
    desc = mtp_str(si, 26)[0] if si else ""
    check(ok and code == 0x2001 and code2 == 0x2001 and desc == "sd", "mtp /sd: usb set serial mtp with 'mtp /sd' in /etc/usb.conf: mtpd started, a session, the storage is named sd (%r)" % desc)

    def listing(parent):
        hd, c, _ = mtp(M, 0x1007, (0x10001, 0, parent))
        got = {}
        for hnd in (list(struct.unpack_from("<%dI" % struct.unpack_from("<I", hd)[0], hd, 4)) if hd and c == 0x2001 else []):
            oi, c2, _ = mtp(M, 0x1008, (hnd,))
            if c2 == 0x2001:
                got[mtp_str(oi, 52)[0]] = (hnd, struct.unpack_from("<I", oi, 8)[0], struct.unpack_from("<H", oi, 4)[0])
        return got
    top = listing(0xFFFFFFFF)
    mus = listing(top["music"][0]) if "music" in top else {}
    pcn = "Café – Ünïcödé.txt"
    data, code, _ = mtp(M, 0x1009, (mus.get(pcn, (0,))[0],))
    check("music" in top and top["music"][2] == 0x3001 and pcn in mus and code == 0x2001 and data == b"made on the PC\n",
          "mtp /sd: the card's folder and the file a PC made there (mtools, UTF-8): listed by its name, copied whole (%r %r)" % (sorted(top), sorted(mus)))
    big = bytes((i * 7 + i // 256) & 255 for i in range(3000))           # six clusters
    c1, c2, bh = send_obj(0xFFFFFFFF, "frompc.bin", big)
    data, c3, _ = mtp(M, 0x1009, (bh,))
    part_, c4, prm = mtp(M, 0x101B, (bh, 1000, 1100))
    t = uart.sh("wc -c /sd/frompc.bin")
    check(c1 == 0x2001 and c2 == 0x2001 and c3 == 0x2001 and data == big and c4 == 0x2001 and part_ == big[1000:2100] and t is not None and re.search(r"^\s*3000\s", t, re.M) is not None,
          "mtp /sd: a file of 3000 bytes (six clusters) from the PC: made on the card, copied back whole and 1100 bytes from 1000 (GetPartialObject) the same (0x%04x 0x%04x 0x%04x 0x%04x)" % (c1 or 0, c2 or 0, c3 or 0, c4 or 0))
    uni = "Café – Ünïcödé 日本 \U0001F600.mp3"
    c1, c2, uh = send_obj(top.get("music", (0,))[0], uni, b"uni on the card\n")
    oi, c3, _ = mtp(M, 0x1008, (uh,))
    t = utf(uart.sh("ls /sd/music ; cat '/sd/music/" + uni + "'"))
    check(c1 == 0x2001 and c2 == 0x2001 and c3 == 0x2001 and mtp_str(oi, 52)[0] == uni and ("\n" + uni + "\n") in t and "\nuni on the card\n" in t,
          "mtp /sd: a name with accents, a dash, CJK and an emoji (a surrogate pair) from the PC into /sd/music: made in UTF-8 on the card, its ObjectInfo gives it back (0x%04x 0x%04x)" % (c1 or 0, c2 or 0))
    l200 = "A long name " + "x" * 184 + ".txt"
    c1, c2, lh = send_obj(0xFFFFFFFF, l200, b"two hundred\n")
    c3, _, dh = send_obj(0xFFFFFFFF, "日本", fmt=0x3001)
    l70 = "日" * 70 + ".txt"
    c4, c5, ch = send_obj(dh, l70, b"cjk on the card\n")
    t = utf(uart.sh("ls /sd ; cat '/sd/" + l200 + "' ; ls '/sd/日本' ; cat '/sd/日本/" + l70 + "'"))
    again = listing(dh)
    check(c1 == 0x2001 and c2 == 0x2001 and c3 == 0x2001 and c4 == 0x2001 and c5 == 0x2001 and ("\n" + l200 + "\n") in t and "\ntwo hundred\n" in t
          and ("\n" + l70 + "\n") in t and "\ncjk on the card\n" in t and list(again) == [l70],
          "mtp /sd: a name of 200 characters, a folder named in CJK and in it 70 CJK characters (214 bytes of UTF-8): made whole, read on the device, listed again (0x%04x 0x%04x 0x%04x 0x%04x)" % (c1 or 0, c2 or 0, c3 or 0, c4 or 0))
    # the card on the PC: what the device wrote, as mtools and fsck.fat read it
    img = os.path.abspath(os.path.join(OUT, "card-after.img"))
    sv = cmd("sysbus.usbd CardSave " + img)
    env = dict(os.environ, LC_ALL="C.UTF-8", MTOOLS_SKIP_CHECK="1")

    def mt(*a):
        p = subprocess.run(list(a), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    fk = "/usr/sbin/fsck.fat" if os.path.exists("/usr/sbin/fsck.fat") else "fsck.fat"
    if os.path.exists(img):
        # the names as the device wrote them in the folders' long-name slots
        # (UTF-16, the emoji a surrogate pair: mtools shows such a pair as
        # "__", so the names are read here), the bytes by mtools, the emoji's
        # file by its 8.3 alias
        r0 = fat_entries(img)
        rm = fat_entries(img, next((e["clu"] for e in r0 if e["long"] == "music"), 0))
        rj = fat_entries(img, next((e["clu"] for e in r0 if e["long"] == "\u65e5\u672c"), 0))
        got = sorted(["/" + (e["long"] or "") for e in r0] + ["/music/" + (e["long"] or "") for e in rm] + ["/\u65e5\u672c/" + (e["long"] or "") for e in rj])
        want = ["/frompc.bin", "/" + l200, "/music", "/\u65e5\u672c", "/music/" + pcn, "/music/" + uni, "/\u65e5\u672c/" + l70]
        ua = [e["sfn"] for e in rm if e["long"] == uni]
        alias = (ua[0][:8].decode("ascii", "replace").rstrip() + "." + ua[0][8:].decode("ascii", "replace").rstrip()) if ua else "?"
        _, b1 = mt("mtype", "-i", img, "::/music/" + alias)
        _, b2 = mt("mtype", "-i", img, "::/\u65e5\u672c/" + l70)
        p = subprocess.run(["mcopy", "-i", img, "::/frompc.bin", "-"], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ok = all(w in got for w in want) and b1 == "uni on the card\n" and b2 == "cjk on the card\n" and p.stdout == big
        check(ok, "mtp /sd: the card on the PC: the five names exactly in its long-name slots (the emoji a surrogate pair), the files' bytes by mtools (%s; %r)" % (sv, [w for w in want if w not in got] or "all"))
        c, o = mt(fk, "-n", img)
        bad_ = [l for l in o.split("\n") if l.strip() and not l.startswith("fsck.fat") and not (l.startswith(img) and "clusters" in l)
                and "Filesystem is FAT32 according to" not in l and "less than the required minimum" not in l and "This may lead to problems" not in l]
        check(c == 0 and not bad_, "mtp /sd: fsck.fat -n on the card the device wrote: status 0, not a word (%r)" % bad_)
    else:
        check(False, "mtp /sd: the card could not be saved from the emulator (%s)" % sv)
    codes = [mtp(M, 0x100B, (h_,))[1] for h_ in (bh, uh, lh, ch, dh)]
    t = utf(uart.sh("ls /sd ; ls /sd/music"))
    top2 = listing(0xFFFFFFFF)
    check(codes == [0x2001] * 5 and t is not None and "frompc" not in t and uni not in t and l200 not in t and "日本" not in t and pcn in t
          and sorted(top2) == sorted(top),
          "mtp /sd: DeleteObject of the four files and the folder: gone from the card and from the PC's list, the PC's own file kept (%s; %s)" % (["0x%04x" % (c_ or 0) for c_ in codes], sorted(top2)))
    img2 = os.path.abspath(os.path.join(OUT, "card-end.img"))
    cmd("sysbus.usbd CardSave " + img2)
    if os.path.exists(img2):
        c, o = mt(fk, "-n", img2)
        bad_ = [l for l in o.split("\n") if l.strip() and not l.startswith("fsck.fat") and not (l.startswith(img2) and "clusters" in l)
                and "Filesystem is FAT32 according to" not in l and "less than the required minimum" not in l and "This may lead to problems" not in l]
        d2 = sorted(e["long"] or "" for e in fat_entries(img2))
        check(c == 0 and not bad_ and d2 == sorted(top),
              "mtp /sd: after the deletes: the card's top folder as before (%s), fsck.fat -n finds nothing (%r)" % (" ".join(d2), bad_))
    else:
        check(False, "mtp /sd: the card could not be saved after the deletes")
    uart.sh("rm /etc/usb.conf")
    # ---- back to serial ----
    n0 = opens()
    t = uart.sh("usb set serial", 90)
    check(enumerated_again(n0) and cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"').startswith("09024300"), "usb set serial: the 67-byte device of before")
    usb.send(b"\r")
    t = usb.sh("echo back-to-serial")
    check(t is not None and "\nback-to-serial\n" in t, "the console on the USB line works")
    end = time.monotonic() + 30                  # it ends some time after its line went away
    t = uart.sh("ps")
    while time.monotonic() < end and t is not None and "exportfs" in t:
        uart.pump(0.3)
        t = uart.sh("ps")
    check(t is not None and "exportfs" not in t, "exportfs ended with its function")
    h = hostlog()
    bad = [l for l in h if l.startswith("BAD")]
    check(not bad, "host: no wrong answer in the whole run (%s)" % (bad[:3] if bad else "%d lines" % len(h)))
    rules = num("sysbus.usbd Rules")
    check(rules == 0, "the model saw no broken rule (one DMA transfer at a time, errata 199, buffers in RAM): %d" % rules)
finally:
    try:
        mon.sendall(b"quit\n")
        proc.wait(timeout=15)
    except Exception:
        proc.kill()
    log.close()
print("[usbfn] %d checks, %d failures" % (nok + fails, fails))
sys.exit(1 if fails else 0)
