#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""The emulated modem's data side (docs/phone.md 10a): the multiplexer of
3GPP TS 27.010 (basic option), a PPP server on a channel that was dialed
with ATD*99#, and a small internet behind it.  tests/phone/modem.py hands
the line to a Mux here when it has said OK to AT+CMUX.

  Mux       frames in, frames out; channel 1 is the modem's AT interpreter
            as before (every unsolicited line comes out there), the other
            channels take AT, ATE0, AT+CGDCONT=1,"IP","APN", ATD*99#,
            ATD*99***1#, ATH, then PPP until the link is terminated
  Ppp       LCP (ACCM, magic number, the two header compressions, an
            authentication protocol if one is set), PAP or CHAP with MD5,
            IPCP (an address and two DNS servers for the caller), IP
  Net       what the packets reach: any address answers a ping; DNS_IP
            answers A questions from a table; port 123 of any address
            answers SNTP with this PC's clock; a TCP connection to an
            address and port of `tcp` is carried to a real socket of this
            PC (a web server of the test's own), everything else is reset

Scenario commands (Modem.command passes them on):
    ppp auth chap|pap|none      what the PPP server asks for (chap)
    ppp user NAME PASSWORD      what it takes (not set: anything)
    ppp drop                    the network ends the data connection (NO CARRIER)
    cmux refuse|accept          AT+CMUX answered ERROR, or taken

Written from TS 27.010, RFC 1661, 1662, 1332, 1334, 1877, 1994, 791, 792,
768, 793 and 1035; no code taken from anywhere."""
import hashlib
import os
import random
import socket
import struct
import time

FLAG = 0xF9
SABM, UA, DM, DISC, UIH = 0x2F, 0x63, 0x0F, 0x43, 0xEF
MY_IP = bytes([10, 64, 64, 64])         # the modem's end of the PPP link
DEV_IP = bytes([10, 20, 30, 40])        # the address the caller is given
DNS_IP = bytes([10, 64, 0, 53])
DNS2_IP = bytes([10, 64, 0, 54])


def fcs8(data):
    c = 0xFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xE0 if c & 1 else c >> 1
    return 0xFF - c


assert fcs8(bytes([0x03, 0x3F, 0x01])) == 0x1C      # SABM of channel 0, as every trace of GSM 07.10 has it


def frame(dlci, cr, ctl, info=b""):
    n = len(info)
    ln = bytes([(n << 1) | 1]) if n < 128 else bytes([(n << 1) & 0xFE, n >> 7])
    head = bytes([(dlci << 2) | (cr << 1) | 1, ctl]) + ln
    return bytes([FLAG]) + head + info + bytes([fcs8(head), FLAG])


def fcs16(data):
    c = 0xFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0x8408 if c & 1 else c >> 1
    return c ^ 0xFFFF


def csum(data):
    if len(data) & 1:
        data += b"\0"
    s = sum(struct.unpack(">%dH" % (len(data) // 2), data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


def ip_packet(proto, src, dst, payload, ident=0):
    h = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), ident & 0xFFFF, 0x4000, 64, proto, 0, src, dst)
    return h[:10] + struct.pack(">H", csum(h)) + h[12:] + payload


class Tcp:
    """One TCP connection of the caller's, carried to a real socket."""
    def __init__(self, net, key, seq, sock):
        self.net, self.key, self.sock = net, key, sock
        self.iss = random.randrange(1 << 32)
        self.snd_nxt = (self.iss + 1) & 0xFFFFFFFF
        self.snd_una = self.iss
        self.rcv_nxt = (seq + 1) & 0xFFFFFFFF
        self.wnd = 1024
        self.mss = 536
        self.out = b""                  # from the real socket, not yet sent
        self.eof = False                # the real socket ended
        self.fin_sent = False
        self.fin_rcvd = False
        self.dead = False

    def seg(self, flags, data=b"", seq=None):
        sip, sport, dip, dport = self.key
        seq = self.snd_nxt if seq is None else seq
        opt = struct.pack(">BBH", 2, 4, 1460) if flags & 2 else b""
        h = struct.pack(">HHIIBBHHH", dport, sport, seq, self.rcv_nxt, (5 + len(opt) // 4) << 4, flags, 8192, 0, 0) + opt
        ph = dip + sip + struct.pack(">BBH", 0, 6, len(h) + len(data))
        c = csum(ph + h + data)
        self.net.send(ip_packet(6, dip, sip, h[:16] + struct.pack(">H", c) + h[18:] + data))

    def pump(self):
        if self.dead:
            return
        if not self.eof:
            try:
                d = self.sock.recv(4096)
                if d:
                    self.out += d
                else:
                    self.eof = True
            except BlockingIOError:
                pass
            except OSError:
                self.eof = True
        inflight = (self.snd_nxt - self.snd_una) & 0xFFFFFFFF
        while self.out and inflight < self.wnd:
            n = min(len(self.out), self.mss, self.wnd - inflight)
            self.seg(0x18, self.out[:n])
            self.snd_nxt = (self.snd_nxt + n) & 0xFFFFFFFF
            self.out = self.out[n:]
            inflight += n
        if self.eof and not self.out and not self.fin_sent:
            self.seg(0x11)
            self.snd_nxt = (self.snd_nxt + 1) & 0xFFFFFFFF
            self.fin_sent = True

    def segment(self, seq, ack, flags, wnd, data):
        if flags & 4:
            self.close()
            return
        if flags & 0x10:
            self.snd_una = ack
        self.wnd = wnd
        if data:
            if seq == self.rcv_nxt:
                try:
                    self.sock.setblocking(True)
                    self.sock.sendall(data)
                    self.sock.setblocking(False)
                except OSError:
                    pass
                self.rcv_nxt = (self.rcv_nxt + len(data)) & 0xFFFFFFFF
            self.seg(0x10)
        if flags & 1 and ((seq + len(data)) & 0xFFFFFFFF) == self.rcv_nxt and not self.fin_rcvd:
            self.fin_rcvd = True
            self.rcv_nxt = (self.rcv_nxt + 1) & 0xFFFFFFFF
            try:
                self.sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            self.seg(0x10)
        if self.fin_sent and self.fin_rcvd and self.snd_una == self.snd_nxt:
            self.close()

    def close(self):
        self.dead = True
        try:
            self.sock.close()
        except OSError:
            pass


class Net:
    """The internet as the emulated modem has it."""
    def __init__(self, send, log):
        self.send, self.log = send, log
        self.names = {}                 # DNS: name -> a.b.c.d
        self.tcp = {}                   # (address bytes, port) -> (host, port) of this PC
        self.conns = {}
        self.ident = 1

    def packet(self, p):
        if len(p) < 20 or p[0] >> 4 != 4:
            return
        ihl = (p[0] & 15) * 4
        tl = struct.unpack_from(">H", p, 2)[0]
        if tl > len(p) or csum(p[:ihl]) != 0:
            self.log("ip bad header")
            return
        proto, src, dst, pl = p[9], p[12:16], p[16:20], p[ihl:tl]
        if proto == 1 and len(pl) >= 8 and pl[0] == 8:
            self.log("ip ping %s" % socket.inet_ntoa(dst))
            r = b"\0\0\0\0" + pl[4:]
            self.send(ip_packet(1, dst, src, r[:2] + struct.pack(">H", csum(r)) + r[4:]))
        elif proto == 17 and len(pl) >= 8:
            sp, dp, ul = struct.unpack_from(">HHH", pl, 0)
            self.udp(src, sp, dst, dp, pl[8:ul])
        elif proto == 6 and len(pl) >= 20:
            self.tcp_in(src, dst, pl)

    def udp_out(self, src, sp, dst, dp, data):
        h = struct.pack(">HHHH", sp, dp, 8 + len(data), 0)
        c = csum(src + dst + struct.pack(">BBH", 0, 17, 8 + len(data)) + h + data) or 0xFFFF
        self.send(ip_packet(17, src, dst, h[:6] + struct.pack(">H", c) + data))

    def udp(self, src, sp, dst, dp, d):
        if dp == 53 and dst in (DNS_IP, DNS2_IP) and len(d) >= 12:
            o, labels = 12, []
            while o < len(d) and d[o]:
                labels.append(d[o + 1:o + 1 + d[o]].decode("latin-1"))
                o += 1 + d[o]
            name = ".".join(labels).lower()
            q = d[12:o + 5]
            self.log("ip dns %s" % name)
            if name in self.names:
                a = b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton(self.names[name])
                r = d[:2] + struct.pack(">HHHHH", 0x8180, 1, 1, 0, 0) + q + a
            else:
                r = d[:2] + struct.pack(">HHHHH", 0x8183, 1, 0, 0, 0) + q
            self.udp_out(dst, 53, src, sp, r)
        elif dp == 123 and len(d) >= 48:
            self.log("ip sntp %s" % socket.inet_ntoa(dst))
            t = time.time() + 2208988800
            ts = struct.pack(">II", int(t), int((t % 1) * (1 << 32)))
            r = bytes([0x24, 2, 0, 0xEC]) + b"\0" * 12 + ts + d[40:48] + ts + ts
            self.udp_out(dst, 123, src, sp, r)

    def tcp_in(self, src, dst, pl):
        sp, dp, seq, ack, off, flags, wnd = struct.unpack_from(">HHIIBBH", pl, 0)
        data = pl[(off >> 4) * 4:]
        key = (src, sp, dst, dp)
        c = self.conns.get(key)
        if c is not None and c.dead:
            del self.conns[key]
            c = None
        if c is None:
            if flags & 4:
                return
            if (flags & 0x12) == 2 and (dst, dp) in self.tcp:
                try:
                    s = socket.create_connection(self.tcp[(dst, dp)], 5)
                    s.setblocking(False)
                except OSError:
                    s = None
                if s is not None:
                    c = self.conns[key] = Tcp(self, key, seq, s)
                    o = 20
                    while o + 3 < (off >> 4) * 4:           # the caller's MSS
                        if pl[o] == 2:
                            c.mss = struct.unpack_from(">H", pl, o + 2)[0]
                            break
                        if pl[o] in (0, 1):
                            o += 1
                        else:
                            o += max(2, pl[o + 1])
                    c.wnd = wnd
                    self.log("ip tcp %s:%d" % (socket.inet_ntoa(dst), dp))
                    c.seg(0x12, seq=c.iss)
                    return
            # nobody there: a reset
            h = struct.pack(">HHIIBBHHH", dp, sp, 0, (seq + len(data) + (1 if flags & 3 else 0)) & 0xFFFFFFFF, 0x50, 0x14, 0, 0, 0)
            cs = csum(dst + src + struct.pack(">BBH", 0, 6, 20) + h)
            self.send(ip_packet(6, dst, src, h[:16] + struct.pack(">H", cs) + h[18:]))
            return
        c.segment(seq, ack, flags, wnd, data)
        c.pump()

    def poll(self):
        for c in list(self.conns.values()):
            c.pump()

    def close(self):
        for c in self.conns.values():
            c.close()
        self.conns = {}


class Ppp:
    """The modem's PPP server on a data channel."""
    def __init__(self, mux, send):
        self.mux, self.send_raw = mux, send
        self.buf = bytearray()
        self.esc = False
        self.ident = 1
        self.magic = os.urandom(4)
        self.lcp_acked = self.lcp_ok = False
        self.acfc = self.pfc = False    # the caller may leave them out
        self.accm = 0xFFFFFFFF          # what must be escaped on the way to the caller
        self.authed = False
        self.challenge = os.urandom(16)
        self.ipcp_acked = self.ipcp_ok = False
        self.up = False
        self.user = ""
        self.send_lcp_request()

    def log(self, s):
        self.mux.modem.log(s)

    # ---- frames
    def put(self, proto, data, lcp=False):
        f = b"\xff\x03" + struct.pack(">H", proto) + data
        f += struct.pack("<H", fcs16(f))
        out = bytearray([0x7E])
        for b in f:
            if b in (0x7E, 0x7D) or (b < 0x20 and (lcp or (self.accm >> b) & 1)):
                out += bytes([0x7D, b ^ 0x20])
            else:
                out.append(b)
        out.append(0x7E)
        self.send_raw(bytes(out))

    def feed(self, data):
        for b in data:
            if b == 0x7E:
                if len(self.buf) >= 4:
                    self.frame(bytes(self.buf))
                self.buf = bytearray()
                self.esc = False
            elif b == 0x7D:
                self.esc = True
            else:
                self.buf.append(b ^ 0x20 if self.esc else b)
                self.esc = False
                if len(self.buf) > 4000:
                    self.buf = bytearray()

    def frame(self, f):
        if fcs16(f[:-2]) != struct.unpack("<H", f[-2:])[0]:
            self.log("ppp bad fcs")
            return
        f = f[:-2]
        if f[:2] == b"\xff\x03":
            f = f[2:]
        if f[0] & 1:
            proto, d = f[0], f[1:]
        else:
            proto, d = struct.unpack(">H", f[:2])[0], f[2:]
        if proto == 0xC021:
            self.lcp(d)
        elif proto == 0xC023 and self.lcp_ok:
            self.pap(d)
        elif proto == 0xC223 and self.lcp_ok:
            self.chap(d)
        elif proto == 0x8021 and self.lcp_ok and self.authed:
            self.ipcp(d)
        elif proto == 0x0021 and self.up:
            self.mux.net.packet(d)
        elif self.lcp_ok:
            self.put(0xC021, struct.pack(">BBH", 8, self.next_id(), 6 + len(d)) + struct.pack(">H", proto) + d)     # Protocol-Reject

    def next_id(self):
        self.ident = (self.ident + 1) & 255
        return self.ident

    @staticmethod
    def options(d):
        o, out = 0, []
        while o + 2 <= len(d) and d[o + 1] >= 2:
            out.append((d[o], d[o + 2:o + d[o + 1]]))
            o += d[o + 1]
        return out

    @staticmethod
    def pack(opts):
        return b"".join(bytes([t, 2 + len(v)]) + v for t, v in opts)

    # ---- LCP
    def send_lcp_request(self):
        opts = [(2, b"\0\0\0\0"), (5, self.magic), (7, b""), (8, b"")]
        a = self.mux.auth
        if a == "chap":
            opts.insert(1, (3, b"\xc2\x23\x05"))
        elif a == "pap":
            opts.insert(1, (3, b"\xc0\x23"))
        b = self.pack(opts)
        self.put(0xC021, struct.pack(">BBH", 1, self.next_id(), 4 + len(b)) + b, lcp=True)

    def lcp(self, d):
        code, ident, ln = struct.unpack_from(">BBH", d, 0)
        body = d[4:ln]
        if code == 1:
            bad = [(t, v) for t, v in self.options(body) if t not in (1, 2, 5, 7, 8)]
            if bad:
                b = self.pack(bad)
                self.put(0xC021, struct.pack(">BBH", 4, ident, 4 + len(b)) + b, lcp=True)
                return
            for t, v in self.options(body):
                if t == 2:
                    self.accm = struct.unpack(">I", v)[0]
                elif t == 7:
                    self.pfc = True
                elif t == 8:
                    self.acfc = True
                elif t == 1:
                    self.log("ppp mru %d" % struct.unpack(">H", v)[0])
            self.put(0xC021, struct.pack(">BBH", 2, ident, ln) + body, lcp=True)
            self.lcp_acked = True
        elif code == 2:
            self.lcp_ok = True
        elif code in (3, 4):
            self.mux.auth = "none" if code == 4 else self.mux.auth
            self.send_lcp_request()
        elif code == 5:
            self.put(0xC021, struct.pack(">BBH", 6, ident, 4), lcp=True)
            self.log("ppp terminated by the caller")
            self.mux.ppp_down(self, said=True)
            return
        elif code == 9:
            self.put(0xC021, struct.pack(">BBH", 10, ident, ln) + self.magic + body[4:])
        if self.lcp_ok and self.lcp_acked and not self.authed and not getattr(self, "asked", False):
            self.asked = True
            if self.mux.auth == "chap":
                nm = b"modem"
                self.put(0xC223, struct.pack(">BBHB", 1, self.next_id(), 5 + 16 + len(nm), 16) + self.challenge + nm)
            elif self.mux.auth == "none":
                self.authed = True

    def auth_result(self, user, ok, proto, ident):
        self.user = user
        self.log("ppp auth %s %s %s" % ("chap" if proto == 0xC223 else "pap", user, "ok" if ok else "refused"))
        if proto == 0xC223:
            self.put(proto, struct.pack(">BBH", 3 if ok else 4, ident, 4))
        else:
            self.put(proto, struct.pack(">BBHB", 2 if ok else 3, ident, 5, 0))
        self.authed = ok

    def pap(self, d):
        code, ident, ln = struct.unpack_from(">BBH", d, 0)
        if code != 1:
            return
        ul = d[4]
        user, pw = d[5:5 + ul], d[6 + ul:6 + ul + d[5 + ul]]
        want = self.mux.cred
        self.auth_result(user.decode("latin-1"), self.mux.auth == "pap" and (want is None or (user, pw) == want), 0xC023, ident)

    def chap(self, d):
        code, ident, ln = struct.unpack_from(">BBH", d, 0)
        if code != 2:
            return
        vs = d[4]
        val, user = d[5:5 + vs], d[5 + vs:ln]
        want = self.mux.cred
        ok = want is None or (user == want[0] and val == hashlib.md5(bytes([ident]) + want[1] + self.challenge).digest())
        self.auth_result(user.decode("latin-1"), ok, 0xC223, ident)

    # ---- IPCP
    def ipcp(self, d):
        code, ident, ln = struct.unpack_from(">BBH", d, 0)
        body = d[4:ln]
        if code == 1:
            opts = self.options(body)
            bad = [(t, v) for t, v in opts if t not in (3, 129, 131)]
            if bad:
                b = self.pack(bad)
                self.put(0x8021, struct.pack(">BBH", 4, ident, 4 + len(b)) + b)
                return
            want = {3: DEV_IP, 129: DNS_IP, 131: DNS2_IP}
            nak = [(t, want[t]) for t, v in opts if v != want[t]]
            if nak:
                b = self.pack(nak)
                self.put(0x8021, struct.pack(">BBH", 3, ident, 4 + len(b)) + b)
            else:
                self.put(0x8021, struct.pack(">BBH", 2, ident, ln) + body)
                self.ipcp_acked = True
            if not getattr(self, "ipcp_sent", False):
                self.ipcp_sent = True
                b = self.pack([(3, MY_IP)])
                self.put(0x8021, struct.pack(">BBH", 1, self.next_id(), 4 + len(b)) + b)
        elif code == 2:
            self.ipcp_ok = True
        if self.ipcp_ok and self.ipcp_acked and not self.up:
            self.up = True
            self.log("ppp up %s" % socket.inet_ntoa(DEV_IP))

    def ip_out(self, p):
        if self.up:
            self.put(0x0021, p)


class Chan:
    def __init__(self):
        self.open = False
        self.buf = bytearray()
        self.ppp = None


class Mux:
    """The modem's line once AT+CMUX has been answered."""
    N1 = 127

    def __init__(self, modem):
        self.modem = modem
        self.chans = {}
        self.inbuf = bytearray()
        self.apn = ""
        self.auth = modem.ppp_auth      # (taken again at each dial)
        self.net = modem.net
        self.net.send = self.ip_to_caller
        self.dialed = None              # the channel in data state

    def poll(self):
        if self.modem.mux is not self:
            return
        self.net.poll()
        self.modem.at(0.02, self.poll)

    @property
    def cred(self):
        return self.modem.ppp_cred

    def out(self, data):
        self.modem.send_raw(data)

    # ---- what the AT interpreter says: channel 1
    def at_out(self, data):
        self.data_out(1, data)

    def data_out(self, dlci, data):
        if dlci not in self.chans or not self.chans[dlci].open:
            return
        for o in range(0, len(data), self.N1):
            self.out(frame(dlci, 0, UIH, data[o:o + self.N1]))

    def ip_to_caller(self, p):
        if self.dialed is not None and self.chans[self.dialed].ppp is not None:
            self.chans[self.dialed].ppp.ip_out(p)

    # ---- the line
    def feed(self, data):
        self.inbuf += data
        while True:
            b = self.inbuf
            while b and b[0] != FLAG:           # between frames only flags
                del b[0]
            while len(b) > 1 and b[1] == FLAG:
                del b[0]
            if len(b) < 6:
                return
            n, hl = b[3] >> 1, 4
            if not b[3] & 1:
                n |= b[4] << 7
                hl = 5
            if len(b) < hl + n + 2:
                return
            f = bytes(b[:hl + n + 2])
            if f[-1] != FLAG or fcs8(f[1:hl]) != f[-2]:
                self.modem.log("cmux bad frame")
                del b[0]
                continue
            del b[:hl + n + 1]                  # (its closing flag may open the next)
            self.frame_in(f[1] >> 2, f[2] & 0xEF, f[hl:hl + n])

    def frame_in(self, dlci, ctl, info):
        ch = self.chans.setdefault(dlci, Chan())
        if ctl == SABM:
            ch.open = True
            self.modem.log("cmux open %d" % dlci)
            self.out(frame(dlci, 1, UA | 0x10))
        elif ctl == DISC:
            self.out(frame(dlci, 1, (UA if ch.open else DM) | 0x10))
            ch.open = False
            self.modem.log("cmux close %d" % dlci)
            if dlci == self.dialed:
                self.ppp_down(ch.ppp, said=False)
            if dlci == 0:
                self.leave()
        elif ctl == UIH:
            if not ch.open:
                self.out(frame(dlci, 1, DM | 0x10))
            elif dlci == 0:
                self.control(info)
            elif dlci == 1:
                self.modem.feed_at(info)
            elif ch.ppp is not None:
                ch.ppp.feed(info)
            else:
                self.data_at(dlci, ch, info)

    def control(self, info):
        if len(info) < 2:
            return
        typ, cmd = info[0] >> 2, (info[0] >> 1) & 1
        if not cmd:
            return
        if typ == 0x38:                         # MSC: a channel's lines; answered with the same
            self.modem.log("cmux msc %d %02x" % (info[2] >> 2, info[3] if len(info) > 3 else 0))
            self.out(frame(0, 0, UIH, bytes([info[0] & 0xFD]) + info[1:]))
        elif typ == 0x30:                       # CLD: the multiplexer closes
            self.out(frame(0, 0, UIH, bytes([info[0] & 0xFD]) + info[1:]))
            self.modem.log("cmux closed")
            self.leave()
        else:                                   # not supported: NSC
            self.out(frame(0, 0, UIH, bytes([(0x04 << 2) | 1, 3, info[0]])))

    def leave(self):
        if self.dialed is not None:
            self.ppp_down(self.chans[self.dialed].ppp, said=False)
        self.modem.mux = None

    # ---- a data channel in command state
    def data_at(self, dlci, ch, data):
        for b in data:
            if b != 13:
                if b != 10:
                    ch.buf.append(b)
                continue
            ln = ch.buf.decode("latin-1").strip()
            ch.buf = bytearray()
            if not ln:
                continue
            u = ln.upper()
            self.modem.log("data cmd %s" % ln)
            if u in ("AT", "ATE0", "ATH", "AT&D2", "AT&D1"):
                self.say(dlci, "OK")
            elif u.startswith("AT+CGDCONT="):
                a = ln.split("=", 1)[1].split(",")
                self.apn = a[2].strip('"') if len(a) > 2 else ""
                self.say(dlci, "OK")
            elif u.startswith("ATD*99"):
                m = self.modem
                if self.dialed is not None or m.stat not in (1, 5) or m.sim != "ready" or not self.apn:
                    self.say(dlci, "NO CARRIER")
                    continue
                self.modem.log("data dial %s" % self.apn)
                self.say(dlci, "CONNECT 150000000")
                self.dialed = dlci
                self.auth = self.modem.ppp_auth
                ch.ppp = Ppp(self, lambda d, n=dlci: self.data_out(n, d))
            else:
                self.say(dlci, "ERROR")

    def say(self, dlci, text):
        self.data_out(dlci, b"\r\n" + text.encode() + b"\r\n")

    def ppp_down(self, ppp, said):
        d = self.dialed
        if d is None:
            return
        self.dialed = None
        self.chans[d].ppp = None
        self.net.close()
        self.modem.log("ppp down")
        self.say(d, "NO CARRIER")

    def command(self, words):
        """A scenario command for the data side (ppp ...)."""
        if words[:2] == ["ppp", "drop"]:
            if self.dialed is not None:
                self.ppp_down(self.chans[self.dialed].ppp, said=False)
