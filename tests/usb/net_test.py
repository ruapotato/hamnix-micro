#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""net_test.py BUILD_DIR OUT_DIR

netd, the TCP/IP stack (user/progs/netd.ad, docs/net.md), frames in and
frames out through a USB host model with CDC-NCM (written for the retired
Feather in Renode, tag feather-legacy; run on the Teensy's image by
tests/imxrt/usbsys.sh with the stand-in tests/imxrt/usbsys_renode.py):
this script is the PC, with a small IPv4/TCP/UDP of its own written here.
EMULATOR ONLY; the real Feather runs are in docs/net.md.

  * `usb set serial net` starts netd; /net mounted from /srv/net: the tree,
    /net/ipifc;
  * ARP, ping, DHCP (an offer and an ack of 192.168.7.1 with a mask and no
    router), a reset for a closed port;
  * two calls at once into `nc -l` (port 7000 and 7001), the PC's segments
    with one lost and two in the wrong order: the files on the device are
    what was sent;
  * a call out of the device (`nc -t`) to the PC with a small window and
    MSS, the PC not acknowledging a segment: the retransmission, the bytes
    in order, FIN both ways;
  * UDP both ways (nc -u), ping from the device (the PC answers);
  * /net/tcp/N/status, local and remote of a live conversation;
  * names: /etc/ndb, /net/cs and /net/dns with this script as the DNS
    server on 192.168.7.1 (A answers, NXDOMAIN, no answer at all, the
    cache), csquery, dnsquery, nc and ping given names.
Exit status 0 when all passed; 77 when there is no Renode.
"""
import os, re, socket, struct, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RENODE = os.environ.get("RENODE", os.path.join(ROOT, "tests/imxrt/usbsys_renode.py"))   # the USB host (tests/imxrt/usbsys.sh sets it)
BUILD, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)
fails = 0
nok = 0


def check(cond, what):
    global fails, nok
    if cond:
        nok += 1
        print("[net] ok: " + what, flush=True)
    else:
        fails += 1
        print("[net] FAIL: " + what, flush=True)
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
        return self.buf[start:].decode("latin-1").replace("\r", "")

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
rescf = os.path.join(OUT, "net.resc")
open(rescf, "w").write(resc)
if not os.access(RENODE, os.X_OK):
    print("[net] SKIP: no Renode at %s (set RENODE=)" % RENODE)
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
    out = mprompt(after=text[:60].encode())
    out = out[out.rindex(text[:60].encode()) + min(60, len(text)):]
    if len(text) > 60:
        out = out[out.find(b"\n"):]
    return "\n".join(l for l in out.decode("ascii", "replace").split("\n")
                     if l.strip() and not l.startswith("(") and "Starting emulation" not in l).strip()


def hostlog():
    return [l.split("HmNrfUsbd host: ", 1)[1].strip() for l in open(logf, errors="replace") if "HmNrfUsbd host: " in l]


def opens():
    return sum("the port is open" in l for l in hostlog())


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
    ifs, i = [], 0
    while i + 1 < len(cfg) and cfg[i]:
        l, t = cfg[i], cfg[i + 1]
        if t == 4:
            ifs.append([cfg[i + 2], cfg[i + 3], cfg[i + 5], cfg[i + 6], cfg[i + 7], []])
        elif t == 5 and ifs:
            ifs[-1][5].append((cfg[i + 2], cfg[i + 3]))
        i += l
    return ifs


def listening(uart, proto, port, timeout=30):
    """Until netd has a conversation of proto (tcp, udp) bound to port
    (/net/PROTO/N/local, and for TCP status Listen): a program started in the
    background listens some time later, which a loaded PC makes longer than
    any fixed wait.  True when it does."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        t = uart.sh("ls /net/%s" % proto) or ""
        ns = [n for n in re.findall(r"^(\d+)$", t, re.M)]
        if ns:
            q = " ".join("/net/%s/%s/local" % (proto, n) + (" /net/%s/%s/status" % (proto, n) if proto == "tcp" else "") for n in ns)
            t = uart.sh("cat " + q) or ""
            lines = t.split("\n")
            for i, l in enumerate(lines):
                if re.search(r"!%d$" % port, l.strip()):
                    if proto != "tcp" or (i + 1 < len(lines) and lines[i + 1].strip().startswith("Listen")):
                        return True
        time.sleep(0.2)
    return False


def csum(b):
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack("!%dH" % (len(b) // 2), b))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


PC = bytes([192, 168, 7, 1])
DEV = bytes([192, 168, 7, 2])


class Eth:
    """The PC's end of the NCM link: frames in NTBs both ways."""

    def __init__(self, ein, eout, dmac, hmac):
        self.ein, self.eout, self.dmac, self.hmac = ein, eout, dmac, hmac
        self.raw = b""
        self.q = []
        self.seq = 10
        self.ipid = 100

    def send(self, frame):
        self.seq += 1
        ndp = struct.pack("<IHH", 0x304D434E, 16, 0) + struct.pack("<HHHH", 28, len(frame), 0, 0)
        ntb = struct.pack("<IHHHH", 0x484D434E, 12, self.seq & 0xFFFF, 28 + len(frame), 12) + ndp + frame
        cmd('sysbus.usbd HostSend %d "%s"' % (self.eout, ntb.hex()))

    def poll(self):
        r = cmd("sysbus.usbd HostRecv %d" % self.ein).split()[-1].strip('"')
        if r != "none":
            self.raw += bytes.fromhex(r)
        while len(self.raw) >= 12:
            sig, hl, seq, blk, ndp = struct.unpack_from("<IHHHH", self.raw)
            if sig != 0x484D434E or len(self.raw) < blk:
                if sig != 0x484D434E:
                    self.q.append(b"BAD")
                    self.raw = b""
                break
            b = self.raw[:blk]
            self.raw = self.raw[blk:]
            while ndp:
                _, nl, nxt = struct.unpack_from("<IHH", b, ndp)
                for k in range((nl - 8) // 4):
                    off, ln = struct.unpack_from("<HH", b, ndp + 8 + 4 * k)
                    if off == 0 or ln == 0:
                        break
                    self.q.append(b[off:off + ln])
                ndp = nxt

    def frames(self, timeout=5.0, want=None):
        """Frames received; with want (a predicate), the first that matches."""
        end = time.monotonic() + timeout
        while True:
            self.poll()
            if want is None and self.q:
                out, self.q = self.q, []
                return out
            if want is not None:
                for i, f in enumerate(self.q):
                    if want(f):
                        del self.q[i]
                        return f
            if time.monotonic() > end:
                return [] if want is None else None
            time.sleep(0.05)

    def ip(self, proto, payload, src=PC, dst=DEV, dmac=None):
        self.ipid += 1
        h = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), self.ipid, 0x4000, 64, proto, 0, src, dst)
        h = h[:10] + struct.pack("!H", csum(h)) + h[12:]
        self.send((dmac or self.dmac) + self.hmac + b"\x08\x00" + h + payload)


def l4sum(src, dst, proto, seg):
    return csum(src + dst + struct.pack("!BBH", 0, proto, len(seg)) + seg)


def tcpseg(sp, dp, seq, ack, fl, win=8192, data=b"", opts=b"", src=PC):
    hl = 20 + len(opts)
    s = struct.pack("!HHIIBBHHH", sp, dp, seq & 0xFFFFFFFF, ack & 0xFFFFFFFF, (hl // 4) << 4, fl, win, 0, 0) + opts + data
    return s[:16] + struct.pack("!H", l4sum(src, DEV, 6, s)) + s[18:]


def udpdg(sp, dp, data, src=PC, dst=DEV):
    s = struct.pack("!HHHH", sp, dp, 8 + len(data), 0) + data
    c = l4sum(src, dst, 17, s) or 0xFFFF
    return s[:6] + struct.pack("!H", c) + s[8:]


def tcp_of(f):
    """(sport, dport, seq, ack, flags, win, data, opts, ok) of a TCP frame from the device, or None."""
    if len(f) < 54 or f[12:14] != b"\x08\x00" or f[23] != 6:
        return None
    ihl = (f[14] & 15) * 4
    tl = struct.unpack("!H", f[16:18])[0]
    s = f[14 + ihl:14 + tl]
    sp, dp, seq, ack, off, fl, win = struct.unpack("!HHIIBBH", s[:16])
    hl = (off >> 4) * 4
    ok = csum(f[14:14 + ihl]) == 0 and l4sum(f[26:30], f[30:34], 6, s) == 0
    return sp, dp, seq, ack, fl, win, s[hl:], s[20:hl], ok


FIN, SYN, RST, PSH, ACK = 1, 2, 4, 8, 16


class Call:
    """One TCP conversation, the PC's end."""

    def __init__(self, eth, lport, rport):
        self.e, self.lp, self.rp = eth, lport, rport
        self.snd = 1000 + lport * 7919
        self.rcv = 0
        self.got = b""
        self.peer_fin = False
        self.win = 2048

    def mine(self, f):
        t = tcp_of(f)
        return t is not None and t[0] == self.rp and t[1] == self.lp

    def tx(self, fl, data=b"", seq=None, win=8192, opts=b""):
        self.e.ip(6, tcpseg(self.lp, self.rp, self.snd if seq is None else seq, self.rcv, fl, win, data, opts))

    def rx(self, timeout=5.0):
        f = self.e.frames(timeout, self.mine)
        return tcp_of(f) if f else None


def reassemble_into(c, t):
    """Take the device's segment t in order (acknowledge what came)."""
    sp, dp, seq, ack, fl, win, data, opts, ok = t
    if seq == c.rcv and data:
        c.got += data
        c.rcv = (c.rcv + len(data)) & 0xFFFFFFFF
    if fl & FIN and seq + len(data) == c.rcv:
        c.rcv = (c.rcv + 1) & 0xFFFFFFFF
        c.peer_fin = True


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
    n0 = opens()
    t = uart.sh("usb set serial net", 90)
    check(t is not None and "usb: net: started /bin/netd" in t, "usb set serial net: netd started")
    end = time.monotonic() + 60
    while time.monotonic() < end and opens() <= n0:
        uart.pump(0.3)
    cfg = bytes.fromhex(cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"'))
    ifs = interfaces(cfg)
    ncm_if = [f[0] for f in ifs if f[2] == 2 and f[3] == 13][0]
    data_if = ncm_if + 1
    check(ctl(0x01, 11, 1, data_if, 0) == b"", "NCM: data interface, alternate setting 1")
    ndi = [f for f in ifs if f[0] == data_if and f[1] == 1][0]
    nin = [e & 7 for e, t in ndi[5] if e & 0x80][0]
    nout = [e for e, t in ndi[5] if not e & 0x80][0]
    t = uart.sh("cat /net/ether0/addr")
    m = re.search(r"^(06[0-9a-f]{10})$", t or "", re.M)
    dmac = bytes.fromhex(m.group(1)) if m else b"\x06" + b"\0" * 5
    hmac = bytes.fromhex("02" + (m.group(1)[2:] if m else "0000000000"))
    E = Eth(nin, nout, dmac, hmac)
    t = uart.sh("ps")
    check(t is not None and re.search(r" proc .* netd", t) and re.search(r" thr .* netd", t) and "netrx" not in t,
          "ps: netd runs with its reader thread (thr), no netrx process")
    t = uart.sh("mount -a /srv/net /net ; ls /net ; cat /net/ipifc")
    check(t is not None and all(w in t for w in ("ether0", "ipifc", "tcp", "udp", "icmp")), "/net: #c/net's ether0 and netd's ipifc, tcp, udp, icmp in one union")
    check(t is not None and "addr 192.168.7.2/24" in t and "host 192.168.7.1" in t and "dhcp on" in t and "listen tcp 22 /bin/ssh -D" in t,
          "/net/ipifc: the address, the PC's address, DHCP on, the ssh listener")
    # ---- ARP, ping ----
    arpq = b"\xff" * 6 + hmac + b"\x08\x06" + struct.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + hmac + PC + b"\0" * 6 + DEV
    E.send(arpq)
    f = E.frames(5, lambda f: f[12:14] == b"\x08\x06")
    check(f is not None and f[20:22] == b"\x00\x02" and f[22:28] == dmac and f[28:32] == DEV and f[32:38] == hmac, "ARP: who-has 192.168.7.2 is answered with the device's MAC")
    payload = b"netd-ping" * 7
    ic = struct.pack("!BBHHH", 8, 0, 0, 0x4242, 3) + payload
    ic = ic[:2] + struct.pack("!H", csum(ic)) + ic[4:]
    E.ip(1, ic)
    f = E.frames(5, lambda f: f[12:14] == b"\x08\x00" and f[23] == 1)
    check(f is not None and f[34] == 0 and f[38:40] == b"\x42\x42" and f[42:] == payload and csum(f[34:]) == 0 and csum(f[14:34]) == 0,
          "ping 192.168.7.2: the echo reply, its data and checksums")
    # two NTBs in one transfer: the first of whole packets (128 bytes) and no
    # empty packet after it, the second sent at once (the device takes the
    # frames of both: until 2026-12-05 the second was lost)
    got = []
    for seq, pl in ((11, b"w" * 58), (12, b"x" * 20)):
        ic = struct.pack("!BBHHH", 8, 0, 0, 0x4343, seq) + pl
        ic = ic[:2] + struct.pack("!H", csum(ic)) + ic[4:]
        E.ip(1, ic)
    for _ in range(2):
        f = E.frames(5, lambda f: f[12:14] == b"\x08\x00" and f[23] == 1 and f[38:40] == b"\x43\x43")
        if f is not None:
            got.append(struct.unpack("!H", f[40:42])[0])
    check(sorted(got) == [11, 12], "two NTBs back to back, the first 128 bytes with no empty packet after it: both pings answered (%s)" % got)
    # ---- DHCP ----
    xid = 0x1234abcd

    def dhcp(mt, req=None):
        bo = struct.pack("!BBBBIHH4s4s4s4s16s64s128s", 1, 1, 6, 0, xid, 0, 0x8000, b"\0" * 4, b"\0" * 4, b"\0" * 4, b"\0" * 4,
                         hmac + b"\0" * 10, b"\0" * 64, b"\0" * 128) + b"\x63\x82\x53\x63" + bytes([53, 1, mt])
        if req:
            bo += bytes([50, 4]) + req + bytes([54, 4]) + DEV
        bo += b"\xff"
        E.ip(17, udpdg(68, 67, bo, b"\0\0\0\0", b"\xff" * 4), b"\0\0\0\0", b"\xff" * 4, b"\xff" * 6)

    def dhcp_reply():
        f = E.frames(5, lambda f: f[12:14] == b"\x08\x00" and f[23] == 17 and f[36:38] == b"\x00\x44")
        if f is None:
            return None
        u = f[34:]
        bo = u[8:]
        opts, i = {}, 240
        while i < len(bo) and bo[i] != 255:
            if bo[i] == 0:
                i += 1
                continue
            opts[bo[i]] = bo[i + 2:i + 2 + bo[i + 1]]
            i += 2 + bo[i + 1]
        return bo, opts, l4sum(f[26:30], f[30:34], 17, u[:struct.unpack("!H", u[4:6])[0]]) == 0
    dhcp(1)
    r = dhcp_reply()
    check(r is not None and r[0][16:20] == PC and r[1].get(53) == b"\x02" and r[1].get(54) == DEV and r[1].get(1) == b"\xff\xff\xff\x00" and 3 not in r[1] and 6 not in r[1] and r[2],
          "DHCP: DISCOVER -> OFFER of 192.168.7.1/24 from 192.168.7.2, no router, no DNS server")
    dhcp(3, PC)
    r = dhcp_reply()
    check(r is not None and r[0][16:20] == PC and r[1].get(53) == b"\x05" and struct.unpack("!I", r[1].get(51, b"\0\0\0\0"))[0] > 0,
          "DHCP: REQUEST -> ACK, with a lease time")
    # ---- a closed port ----
    c = Call(E, 40000, 1234)
    c.tx(SYN)
    t = c.rx()
    check(t is not None and t[4] & RST and t[4] & ACK and t[3] == (c.snd + 1) & 0xFFFFFFFF and t[8], "TCP: a SYN to a closed port: RST+ACK, acknowledging the SYN")
    # ---- two calls into nc -l, with loss and reordering ----
    # files in / take the kernel's heap, of which the Feather has little
    # with netd and two calls up: call 0 is small and kept in /tmp/rx0 to
    # be compared, call 1 larger and counted by nc -v
    uart.sh("nc -l 7000 < /dev/null > /tmp/rx0 &")
    uart.sh("nc -v -l 7001 < /dev/null > /dev/null 2> /tmp/rx1 &")
    listening(uart, "tcp", 7000); listening(uart, "tcp", 7001)
    texts = []
    calls = []
    for k in range(2):
        body = "".join("call %d line %04d the quick brown fox jumps over the lazy dog\n" % (k, i) for i in range((20, 90)[k])).encode()
        texts.append(body)
        c = Call(E, 41000 + k, 7000 + k)
        c.tx(SYN, opts=b"\x02\x04\x05\xb4")
        t = c.rx()
        ok = t is not None and t[4] & (SYN | ACK) == (SYN | ACK) and t[3] == (c.snd + 1) & 0xFFFFFFFF and t[7][:4] == b"\x02\x04\x05\xb4" and t[8]
        check(ok, "TCP: SYN to nc -l on %d: SYN+ACK, MSS 1460, window %s" % (7000 + k, t[5] if t else "-"))
        if t:
            c.rcv = (t[2] + 1) & 0xFFFFFFFF
            c.snd += 1
            c.win = t[5]
            c.tx(ACK)
        calls.append(c)
    # send both bodies interleaved, call 0 in segments of 300 bytes, call 1
    # of 700; segment 1 of call 0 is lost once, segments 4 and 5 of call 1
    # go out of order
    MSSP = [300, 700]
    base = [c.snd for c in calls]
    acked = [c.snd for c in calls]
    lost_once = set([(0, 1)])
    swapped = False
    deadline = time.monotonic() + 120
    last_progress = time.monotonic()
    nxt = [0, 0]
    dupacks = [0, 0]
    dupseen = [0, 0]
    while time.monotonic() < deadline and any(acked[k] - base[k] < len(texts[k]) for k in range(2)):
        for k in range(2):
            c = calls[k]
            while nxt[k] < len(texts[k]) and nxt[k] - (acked[k] - base[k]) < c.win:
                seg = nxt[k] // MSSP[k]
                n = min(MSSP[k], len(texts[k]) - nxt[k], c.win - (nxt[k] - (acked[k] - base[k])))
                if n <= 0:
                    break
                data = texts[k][nxt[k]:nxt[k] + n]
                if (k, seg) in lost_once:
                    lost_once.discard((k, seg))            # this one is "lost"
                elif k == 1 and seg == 4 and not swapped:
                    swapped = True
                    n2 = min(MSSP[k], len(texts[k]) - nxt[k] - n)
                    c.tx(ACK | PSH, texts[k][nxt[k] + n:nxt[k] + n + n2], base[k] + nxt[k] + n)   # 5 before 4
                    c.tx(ACK | PSH, data, base[k] + nxt[k])
                    nxt[k] += n + n2
                    continue
                else:
                    c.tx(ACK | PSH, data, base[k] + nxt[k])
                nxt[k] += n
        for f in E.frames(0.5):
            t = tcp_of(f)
            if t is None:
                continue
            for k in range(2):
                c = calls[k]
                if t[0] == c.rp and t[1] == c.lp and t[4] & ACK:
                    a_ = (t[3] - base[k]) & 0xFFFFFFFF
                    if a_ > acked[k] - base[k] and a_ <= len(texts[k]):
                        acked[k] = base[k] + a_
                        c.win = t[5]
                        last_progress = time.monotonic()
                        dupacks[k] = 0
                    elif a_ == acked[k] - base[k]:
                        dupacks[k] += 1
                    if a_ == acked[k] - base[k] and len(t[6]) == 0:
                        dupseen[k] += 1
                        c.win = t[5]
        if time.monotonic() - last_progress > 1.5:
            for k in range(2):                              # no progress: resend from the first byte not acknowledged
                nxt[k] = acked[k] - base[k]
            last_progress = time.monotonic()
    for k in range(2):
        check(acked[k] - base[k] == len(texts[k]), "TCP: call %d: all %d bytes acknowledged (despite a lost segment and two out of order)" % (k, len(texts[k])))
    check(dupseen[0] > 0, "TCP: the device asked again for the lost segment (duplicate ACKs: %d)" % dupseen[0])
    for k in range(2):
        c = calls[k]
        c.snd = acked[k]
        c.tx(FIN | ACK)
    finok = [False, False]
    end = time.monotonic() + 20
    while time.monotonic() < end and not all(finok):
        for f in E.frames(0.5):
            t = tcp_of(f)
            for k in range(2):
                c = calls[k]
                if t and t[0] == c.rp and t[1] == c.lp and t[4] & FIN:
                    c.rcv = (t[2] + 1) & 0xFFFFFFFF
                    c.snd = (acked[k] + 1) & 0xFFFFFFFF
                    c.tx(ACK)
                    finok[k] = True
    check(all(finok), "TCP: after the PC's FIN, nc ends and the device closes too (FIN)")
    end = time.monotonic() + 30                  # both nc ended (their files written), not a guessed second
    while time.monotonic() < end and re.search(r"\bnc$", uart.sh("ps") or "", re.M):
        time.sleep(0.2)
    t = uart.sh("cat /tmp/rx0 /tmp/rx1", 60)
    check(t is not None and texts[0].decode() in t, "TCP: call 0: /tmp/rx0 on the device is the %d bytes that were sent, in order" % len(texts[0]))
    check(t is not None and re.search(r"^nc: 0 bytes sent, %d received" % len(texts[1]), t, re.M), "TCP: call 1: nc -v counted the %d bytes" % len(texts[1]))
    # ---- a call out of the device, the PC not acknowledging a segment ----
    start = len(uart.buf)
    uart.send(b"nc -v -t 5000 192.168.7.1 9000\r")
    f = E.frames(20, lambda f: tcp_of(f) is not None and tcp_of(f)[1] == 9000 and tcp_of(f)[4] & SYN)
    t = tcp_of(f) if f else None
    check(t is not None and t[4] == SYN and t[7][:2] == b"\x02\x04" and t[8], "TCP: nc -t calls 192.168.7.1:9000: a SYN with an MSS option, right checksums")
    if t:
        c = Call(E, 9000, t[0])
        c.rcv = (t[2] + 1) & 0xFFFFFFFF
        c.snd = 777000
        c.tx(SYN | ACK, win=1500, opts=b"\x02\x04\x02\x00")      # MSS 512, window 1500
        c.snd += 1
        isn_dev = t[2] + 1
        held = False
        end = time.monotonic() + 120
        maxseg = 0
        rtx_seen = False
        hole = None
        while time.monotonic() < end and not c.peer_fin:
            for f in E.frames(0.5):
                t = tcp_of(f)
                if t is None or t[1] != 9000:
                    continue
                maxseg = max(maxseg, len(t[6]))
                if not held and len(c.got) >= 1024 and t[2] == c.rcv and t[6]:
                    held = True                                   # this segment is "lost"
                    hole = t[2]
                    c.tx(ACK, win=1500)
                    continue
                if hole is not None and t[2] == hole and t[6]:
                    rtx_seen = True
                reassemble_into(c, t)
                c.tx(ACK, win=1500)
        check(maxseg > 0 and maxseg <= 512, "TCP: the device's segments respect the PC's MSS of 512 (largest %d)" % maxseg)
        check(rtx_seen, "TCP: the segment the PC did not acknowledge came again (retransmission)")
        exp = bytes(97 + i % 26 for i in range(5000))
        check(c.got == exp, "TCP: the PC received the 5000 bytes of the pattern in order (%d)" % len(c.got))
        check(c.peer_fin, "TCP: then the device's FIN")
        c.tx(FIN | ACK, win=1500)
        f = E.frames(10, c.mine)
        t = tcp_of(f) if f else None
        check(t is not None and t[4] & ACK and t[3] == (c.snd + 1) & 0xFFFFFFFF, "TCP: the device acknowledges the PC's FIN")
        m = uart.wait(r"nc: 5000 bytes sent", 20, start)
        check(m is not None, "nc -v reports 5000 bytes sent")
    # ---- UDP both ways ----
    uart.sh("nc -u -l 5000 < /dev/null &")
    listening(uart, "udp", 5000)
    start = len(uart.buf)
    E.ip(17, udpdg(5555, 5000, b"hello over udp\n"))
    check(uart.wait(r"hello over udp", 20, start) is not None, "UDP: a datagram to nc -u -l 5000 is printed on the device")
    uart.send(b"echo from-the-device | nc -u 192.168.7.1 6000\r")
    f = E.frames(20, lambda f: f[12:14] == b"\x08\x00" and f[23] == 17 and f[36:38] == b"\x17\x70")
    ok = f is not None and f[42:42 + 16] == b"from-the-device\n" and l4sum(f[26:30], f[30:34], 17, f[34:34 + struct.unpack("!H", f[38:40])[0]]) == 0
    check(ok, "UDP: echo | nc -u 192.168.7.1 6000: the datagram reaches the PC, right checksum")
    # ---- ping from the device ----
    start = len(uart.buf)
    uart.send(b"ping -c 2 -i 200 192.168.7.1\r")
    answered = 0
    end = time.monotonic() + 30
    while time.monotonic() < end and answered < 2:
        f = E.frames(1, lambda f: f[12:14] == b"\x08\x00" and f[23] == 1 and f[34] == 8)
        if f:
            ic = bytearray(f[34:14 + struct.unpack("!H", f[16:18])[0]])
            ic[0] = 0
            ic[2:4] = b"\0\0"
            ic[2:4] = struct.pack("!H", csum(bytes(ic)))
            E.ip(1, bytes(ic))
            answered += 1
    m = uart.wait(r"2 packets transmitted, 2 received", 20, start)
    check(answered == 2 and m is not None, "ping -c 2 192.168.7.1 from the device: 2 sent, 2 received")
    # ---- status of a live conversation ----
    uart.sh("nc -l 7100 < /dev/null > /dev/null &")
    listening(uart, "tcp", 7100)
    c = Call(E, 42000, 7100)
    c.tx(SYN)
    t = c.rx()
    if t:
        c.rcv = (t[2] + 1) & 0xFFFFFFFF
        c.snd += 1
        c.tx(ACK)
    t = uart.sh("ls /net/tcp ; cat /net/tcp/0/status /net/tcp/0/remote /net/tcp/1/status /net/tcp/1/remote /net/tcp/2/status /net/tcp/2/remote /net/tcp/3/status /net/tcp/3/remote")
    check(t is not None and "clone" in t and re.search(r"Established .* stream", t) and "192.168.7.1!42000" in t,
          "/net/tcp: the live call is Established, has a stream, its remote is 192.168.7.1!42000")
    c.tx(RST | ACK)
    t = uart.sh("cat /net/ipifc")
    check(t is not None and re.search(r"frames in \d+ out \d+ bad 0", t), "/net/ipifc: frames counted, none bad")
    # ---- names: /etc/ndb, /net/cs, /net/dns; this script is the DNS server (192.168.7.1:53) ----
    ZONE = {"files.test": [b"\x0a\x09\x08\x07", b"\x0a\x09\x08\x06"], "far.test": [PC], "new.test": [b"\x0a\x01\x02\x03"]}
    dnsq = []

    def dns_serve(f):
        """Answer f if it is a DNS query to 192.168.7.1:53 (silent.test gets nothing); True if it was one."""
        if len(f) < 42 or f[12:14] != b"\x08\x00" or f[23] != 17 or f[30:34] != PC or f[36:38] != b"\x00\x35":
            return False
        ihl = (f[14] & 15) * 4
        u = f[14 + ihl:14 + struct.unpack("!H", f[16:18])[0]]
        q = u[8:]
        qid, fl, qd = struct.unpack("!HHH", q[:6])
        i, labels = 12, []
        while q[i]:
            labels.append(q[i + 1:i + 1 + q[i]].decode("latin-1"))
            i += 1 + q[i]
        qtype, qclass = struct.unpack("!HH", q[i + 1:i + 5])
        name = ".".join(labels)
        ok = l4sum(f[26:30], f[30:34], 17, u) == 0
        dnsq.append((name, qtype, qclass, fl, ok))
        if name == "silent.test":
            return True
        ans = ZONE.get(name)
        rr = b"".join(b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 300, 4) + a for a in (ans or []))
        msg = struct.pack("!HHHHHH", qid, 0x8180 if ans else 0x8183, 1, len(ans or []), 0, 0) + q[12:i + 5] + rr
        E.ip(17, udpdg(53, struct.unpack("!H", u[0:2])[0], msg))
        return True

    def sh_dns(command, timeout=60, keep=None):
        """A command at the shell while this script answers DNS; (its output, the frames keep() wanted)."""
        uart.n += 1
        mark = "uart-mark-%d" % uart.n
        start = len(uart.buf)
        uart.send(command.encode() + b"\r")
        uart.pump(0.2)
        uart.send(b"echo " + mark.encode() + b"\r")
        kept = []
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for f in E.frames(0.3):
                if not dns_serve(f) and keep and keep(f):
                    kept.append(f)
            uart.pump(0.05)
            if re.search(r"^%s$" % mark, uart.text(start), re.M):
                t = uart.text(start)
                return t[:t.rindex(mark)], kept
        return None, kept

    for line in ("sys=pc", "  dom=pc.test ip=192.168.7.1", "tcp=hm-echo port=7300", "dns=192.168.7.1  # this script"):
        uart.sh("echo '%s' >> /etc/ndb" % line)
    t, _ = sh_dns("ls /net ; csquery 'tcp!pc!ssh'")
    check(t is not None and re.search(r"^cs$", t, re.M) and re.search(r"^dns$", t, re.M), "/net: netd's cs and dns files")
    check(t is not None and "/net/tcp/clone 192.168.7.1!22" in t, "csquery tcp!pc!ssh: sys=pc in /etc/ndb, ssh the well-known port")
    t, _ = sh_dns("csquery 'tcp!pc.test!hm-echo' 'net!192.168.7.1!9fs' 'udp!PC!domain' 'icmp!pc' 'tcp!*!ssh' '$dns'")
    check(t is not None and "/net/tcp/clone 192.168.7.1!7300" in t, "csquery tcp!pc.test!hm-echo: dom= and a service of /etc/ndb")
    check(t is not None and all(w in t for w in ("/net/tcp/clone 192.168.7.1!564", "/net/udp/clone 192.168.7.1!53", "/net/icmp/clone 192.168.7.1\n", "/net/tcp/clone *!22")),
          "csquery: net! is tcp, udp!PC (any case), icmp without a port, *!ssh for an announce")
    check(t is not None and "$dns: cs: want net!host!service" in t, "csquery $dns alone: refused with the reason")
    check(not dnsq, "no DNS query for names /etc/ndb knows (%s)" % dnsq)
    t, _ = sh_dns("csquery 'tcp!files.test!80'")
    check(t is not None and "/net/tcp/clone 10.9.8.7!80" in t and "/net/tcp/clone 10.9.8.6!80" in t, "csquery tcp!files.test!80: both A records of the DNS answer")
    check(len(dnsq) == 1 and dnsq[0][:3] == ("files.test", 1, 1) and dnsq[0][3] & 0x0100 and dnsq[0][4],
          "DNS: one query to 192.168.7.1:53, type A, class IN, recursion desired, right UDP checksum (%s)" % dnsq)
    t, _ = sh_dns("csquery 'tcp!FILES.test!http' ; dnsquery far.test nosuch.test")
    check(t is not None and "/net/tcp/clone 10.9.8.7!80" in t and len([q for q in dnsq if q[0] == "files.test"]) == 1, "the second question is answered from the cache: no query")
    check(t is not None and "far.test ip 192.168.7.1" in t, "dnsquery far.test: far.test ip 192.168.7.1")
    check(t is not None and "nosuch.test: dns: name does not exist" in t, "dnsquery nosuch.test: dns: name does not exist (NXDOMAIN)")
    t, _ = sh_dns("csquery 'tcp!pc!nosuchservice' 'tcp!nosuch.test!22' 'il!pc!ssh'")
    check(t is not None and "cs: can't translate service" in t and "nosuch.test!22: dns: name does not exist" in t and "cs: unknown protocol" in t,
          "csquery: an unknown service, a name that does not exist (remembered: %d queries for it), an unknown protocol" % len([q for q in dnsq if q[0] == "nosuch.test"]))
    n0 = len(dnsq)
    t0 = time.monotonic()
    t, _ = sh_dns("dnsquery silent.test", 40)
    dt = time.monotonic() - t0
    check(t is not None and "silent.test: dns: no answer from the server" in t and len(dnsq) - n0 == 3,
          "a server that does not answer: three queries, then the reason (%d queries, %.1f s)" % (len(dnsq) - n0, dt))
    # names through dial: nc and ping
    syn = []

    def refuse(f):
        """A SYN to 10.1.2.3:7300: refused at once (a RST from 10.1.2.3)."""
        t = tcp_of(f)
        if t is None or not t[4] & SYN or f[30:34] != b"\x0a\x01\x02\x03" or t[1] != 7300:
            return False
        syn.append(f)
        E.ip(6, tcpseg(7300, t[0], 0, t[2] + 1, RST | ACK, src=b"\x0a\x01\x02\x03"), src=b"\x0a\x01\x02\x03")
        return True
    t, _ = sh_dns("nc -t 100 new.test hm-echo", 60, refuse)
    check(syn != [], "nc new.test hm-echo: a SYN to 10.1.2.3:7300 (DNS for the name, /etc/ndb for the service)")
    check(t is not None and "nc: connection refused" in t, "nc: the RST from 10.1.2.3 ends it: connection refused")
    start = len(uart.buf)
    uart.send(b"ping -c 1 pc\r")
    end = time.monotonic() + 30
    answered = 0
    while time.monotonic() < end and not answered:
        f = E.frames(1, lambda f: f[12:14] == b"\x08\x00" and f[23] == 1 and f[34] == 8 and f[30:34] == PC)
        if f:
            ic = bytearray(f[34:14 + struct.unpack("!H", f[16:18])[0]])
            ic[0] = 0
            ic[2:4] = b"\0\0"
            ic[2:4] = struct.pack("!H", csum(bytes(ic)))
            E.ip(1, bytes(ic))
            answered = 1
    check(answered and uart.wait(r"1 packets transmitted, 1 received", 20, start) is not None, "ping -c 1 pc: the name from /etc/ndb, 1 sent, 1 received")
    t = uart.sh("cat /net/ipifc")
    check(t is not None and re.search(r"^dns 192\.168\.7\.1 queries %d$" % len(dnsq), t, re.M), "/net/ipifc: the DNS server and the queries sent (%d)" % len(dnsq))
    t = uart.sh("ps")
    m = re.search(r"^\s*(\d+)\s+\d+\s+\S+\s+\d+ proc\s+(\d+)\s+(\d+)\s+(\d+)\s+\d+ netd", t or "", re.M)
    if m:
        print("[net] info: netd after the run: a %s KB block, kernel stack %s, main stack %s bytes used" % (m.group(2), m.group(3), m.group(4)), flush=True)
        t2 = uart.sh("cat /proc/%s/threads" % m.group(1))
        print("[net] info: its threads:\n" + "\n".join(l for l in (t2 or "").splitlines() if re.match(r"^\s*(TID|\d+) ", l)), flush=True)
    check(m is not None, "ps: netd still runs after the traffic")
    h = hostlog()
    bad = [l for l in h if l.startswith("BAD")]
    check(not bad, "host: no wrong answer in the whole run (%s)" % (bad[:3] if bad else "%d lines" % len(h)))
    rules = int(cmd("sysbus.usbd Rules").split()[-1], 0)
    check(rules == 0, "the model saw no broken rule: %d" % rules)
finally:
    try:
        open(os.path.join(OUT, "uart.txt"), "wb").write(uart.buf)
    except Exception:
        pass
    try:
        mon.sendall(b"quit\n")
        proc.wait(timeout=15)
    except Exception:
        proc.kill()
    log.close()
print("[net] %d checks, %d failures" % (nok + fails, fails))
sys.exit(1 if fails else 0)
