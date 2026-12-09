#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""usbsys_renode.py --disable-gui --port MPORT -e "include @SCRIPT"

A stand-in for Renode that runs the Teensy 4.1's USB driver: the USB tests
written for the retired Feather's Renode model (tests/usb/usb_test.py,
usb_fn_test.py and net_test.py; the model itself is in the tag
feather-legacy) run with RENODE pointing here (tests/imxrt/usbsys.sh).  It

  * reads from SCRIPT (what those tests write for Renode) only the two
    socket terminals: the console UART ("term") and the USB host's console
    line ("usbterm");
  * starts QEMU (mps2-an500) with the image T41USB_ELF names: the Teensy's
    kernel, programs and USB driver (soc/imxrt1062/usbdc.ad) against the
    register model of the RT1062's USB controller
    (tests/imxrt/models/usb_model.ad), whose bus is QEMU's second UART;
  * is the HOST on that bus: a USB host written here, which enumerates the
    device, takes the first CDC-ACM pair as the console (the "usbterm"
    socket: what /dev/ttyACM0 is on a PC) and lets a test drive the other
    endpoints, with the same monitor commands, answers and log lines as
    the Feather's Renode model (tests/nrf52/renode/HmNrfUsbd.cs in the tag
    feather-legacy: "HmNrfUsbd host: ...", which the tests grep);
  * answers Renode's monitor on MPORT for the commands those tests use:
    start, quit, logLevel, sysbus.power Vbus, sysbus.usbd Dtr, Suspend [late],
    Resume, Probe, HostPacket, HostSend, HostSendZlp, HostRecv, HostCtl,
    HostCtlResult, ConfigDesc, Rules, Resets, Setups, BytesToDevice,
    BytesFromDevice, EmptyPackets; and, for tests/imxrt/usb_t41_test.py,
    Speed (0 full, 2 high), BusReset (a reset of the host's own and the
    enumeration again), ZlpIn EP, StallIn EP, StallOut EP (counts),
    ModelStats (the model's rules, IN and OUT dTDs on cached memory checked,
    cache operations seen, dTDs ended in error, frames from the host);
    and DeviceClock (the device's milliseconds and the frames it has seen,
    read from it: what a test waits in when the device must be left still),
    Stall echo | false and Stalled (a host that stops once its echo is out).

Besides what the C# model's host does, this host keeps data toggles both
ways (a wrong one is a BAD line), offers high speed at every bus reset (the
driver must force full speed: the speed is logged), and logs every rule the
model saw broken ("HmNrfUsbd: RULE ...").  T41USB_QEMU names qemu-system-arm.
EMULATOR ONLY: the model is the same reading of NXP's manual as the driver.
"""
import os, re, select, socket, subprocess, sys, time

A5 = 0xA5
F_AHEAD = 2                          # 'F' frames (10 ms of frames each) on the link at most


def log(s):
    sys.stdout.write("%s [INFO] usbd: %s\n" % (time.strftime("%H:%M:%S"), s))
    sys.stdout.flush()


class Ctl:
    def __init__(self, name, bm, req, val, idx, ln, then=None, out=None, want_stall=False):
        self.name, self.bm, self.req, self.val, self.idx, self.ln = name, bm, req, val, idx, ln
        self.then, self.out, self.want_stall = then, out, want_stall
        self.inp = bytearray()
        self.stalled = False
        self.stage = 0
        self.sent = 0
        self.t0 = time.monotonic()
        self.f0 = 0
        self.tog = 1


class Xfer:
    def __init__(self, data, zlp):
        self.data, self.zlp, self.sent = data, zlp, 0


def tty_echo(b):
    """What a Linux terminal line in its default mode (icrnl echo echoctl
    onlcr) sends back for the bytes b it receives."""
    o = bytearray()
    for c in b:
        if c in (13, 10):
            o += b"\r\n"
        elif c == 9:
            o.append(9)
        elif c < 32:
            o += bytes([94, c ^ 64])
        elif c == 127:
            o += b"^?"
        else:
            o.append(c)
    return bytes(o)


def hx(b):
    return " ".join("%02x" % x for x in b)


class Host:
    def __init__(self, link_send):
        self.send = link_send
        self.rules = 0
        self.resets = self.setups = 0
        self.bytes_to = self.bytes_from = self.empty = 0
        self.host_packet = 64
        # The link to the device is QEMU's second UART, about 4 KB/s, and slower
        # when the PC is loaded; a host that wrote a frame's tokens every
        # millisecond regardless queued seconds of them in front of a SETUP or a
        # data packet, and told the device of frames it had not yet seen.  So
        # the frames are paced by the device: each 'F' is answered with 'f' when
        # the model takes it, and a frame happens only while at most F_AHEAD of
        # them (F_AHEAD * 10 ms of tokens) are on their way.  A host whose frames
        # come late is what a loaded PC is; the device waits for those in their
        # own count (drivers/usb/acm.ad _host_wait).
        self.in_reset = False
        self.stale = 0                   # packets the device sent before it saw a reset, dropped
        self.f_sent = 0
        self.f_acked = 0
        self.last_mask = 0
        self.frames = 0                  # frames that happened (a control request's time limit counts these)
        self.tty_echo = False            # TtyEcho: the console's port echoes what it gets, as Linux's line discipline does
        self.tty_echo_stall = 0.0        # TtyEcho true MS: this host's USB side stops MS ms (no frames, nothing sent) before each echo
        self.stall = 0                   # Stall echo: 1 = stop (no frames, nothing sent) once the echo queued has all been sent and taken;
                                         # 2 = stopped, until Stall false
        self.frozen_until = 0.0          # ... until when (the UART goes on)
        self.hold_in = False             # HoldIn: the console's IN endpoint not polled (what the device writes stays in its ring)
        self.sof = 0                     # frames not yet told to the device ('F')
        self.dtr = True
        self.cfg = b""
        self.ctl_result = ""
        self.hostTx = [[] for _ in range(8)]
        self.hostRx = [bytearray() for _ in range(8)]
        self.hostOut = bytearray()        # console bytes to the device
        self.cons_rx = bytearray()        # console bytes from the device (to usbterm)
        self.vbus = True
        self.zlp_in = [0] * 8             # empty packets seen per IN endpoint
        self.stall_in = [0] * 8           # STALLs to IN tokens per endpoint
        self.stall_out = [0] * 8
        self.detach_state()

    def detach_state(self):
        self.present = False
        self.in_reset = True             # packets still on the link from before are not taken (until 'P')
        self.state = 0
        self.settle = 0
        self.queue = []
        self.cur = None
        self.configured = False
        self.port_open = False
        self.suspended = False
        self.addr = 0
        self.consIf, self.consIn, self.consOut = -1, 0, 0
        self.cfg_total = -1
        self.epin = 0
        self.epout = 0
        self.armed = [False] * 8
        self.tog_in = [0] * 8
        self.tog_out = [0] * 8
        self.out_busy = [None] * 8        # the packet waiting for its handshake
        self.out_wait_y = [False] * 8     # NAKed: wait until the endpoint is primed
        self.out_stalled = [False] * 8
        self.ifeps = {}                   # (interface, alt) -> [endpoint addresses]
        self.speed = None
        self.addr_seen = None
        self.out_retry_at = {}
        self.out_pending_retry = {}

    def say(self, what):
        log("HmNrfUsbd host: " + what)

    def detach(self, why):
        if self.state != 0:
            self.say("the device is gone from the bus (" + why + ")")
        self.detach_state()
        self.drop_data()

    def drop_data(self):
        """What a PC's drivers lose with the device: transfers under way."""
        self.hostTx = [[] for _ in range(8)]
        self.hostRx = [bytearray() for _ in range(8)]

    # ---- link frames ----
    def frame(self, t, ep, payload=b""):
        self.send(bytes([A5, ord(t), ep, self.addr, len(payload) & 0xFF, len(payload) >> 8]) + payload)

    def arm(self, ep, on):
        self.armed[ep] = on              # IN tokens for ep go out with the next frame

    def on_frame(self, t, ep, p):
        t = chr(t)
        if t == "E":
            self.rules += 1
            log("HmNrfUsbd: RULE " + p.decode("latin1"))
            return
        if t == "L":
            w = [int.from_bytes(p[i:i + 4], "little") for i in range(0, len(p) - 3, 4)]
            what = {1: "a SETUP taken: USBSTS %x USBINTR %x dQH0 caps %x", 2: "endpoint 0 IN primed: %d bytes, ENDPTSTAT %x %x",
                    3: "ENDPTSETUPSTAT cleared by the driver: %x, left %x %x"}.get(w[0], "?%x %x %x")
            log("HmNrfUsbd: model: " + (what % tuple(w[1:4])) + " FRINDEX %x" % w[4])
            return
        if t == "f":
            self.f_acked += 1                     # the model has taken one of our 'F' frames
            return
        if t == "C":
            if p[0]:
                if not self.present:
                    self.present = True
                    self.state = 0
                    self.settle = 0
            else:
                self.detach("no pull-up")
            return
        if t == "M":
            self.epin, self.epout = p[0], p[1]
            return
        if t == "P":
            self.in_reset = False
            self.speed = p[0]
            self.say("bus reset ended: %s speed" % ("high" if p[0] == 2 else "full"))
            return
        if t == "Z":
            import struct
            self.model_stats = struct.unpack("<6I", p[:24])
            self.dev_clock = struct.unpack("<2I", p[24:32]) if len(p) >= 32 else (0, 0)
            return
        if t == "Q":
            self.addr_seen = p[0]
            c = self.cur
            if c is not None and getattr(c, "wait_q", False):
                self.addr = c.val
                self.finish(False)
            return
        if t == "Y":
            self.out_wait_y[ep & 7] = False
            return
        if t == "D":
            if self.in_reset:
                # sent before the device saw our reset, still on the slow link
                # when the reset began: on a bus no packet crosses a reset
                self.stale += 1
                return
            self.on_in(ep & 7, p[0], bytes(p[1:]))
            return
        if t == "T" and (ep & 0x80):
            self.stall_in[ep & 7] += 1
            # (an answer to a token sent before the SETUP was taken belongs to
            # the request before: the model answers in the order sent)
            if (ep & 7) == 0 and self.cur is not None and self.cur.stage != 0:
                self.finish(True)
            return
        if t in "KNTX":
            self.on_hs(ep & 7, t)

    # ---- IN data ----
    def on_in(self, n, pid, data):
        if pid != self.tog_in[n]:
            self.say("BAD: data toggle of IN endpoint %d: DATA%d, expected DATA%d (%d bytes dropped)" % (n, pid, self.tog_in[n], len(data)))
            return
        self.tog_in[n] ^= 1
        if not data:
            self.zlp_in[n] += 1
        if n == 0:
            c = self.cur
            if c is not None and c.stage == 0:
                return                            # an answer to a token of the request before
            if c is None or c.stage not in (1, 4):
                self.say("BAD: endpoint 0 sent data nobody asked for: " + hx(data[:16]))
                return
            if c.stage == 4:                      # the status stage of a request
                if data:
                    self.say("BAD: %s: data in the status stage" % c.name)
                self.arm(0, False)
                if c.bm == 0 and c.req == 5:
                    c.wait_q = True               # done when the controller says the address took effect
                    return
                self.finish(False)
                return
            c.inp += data
            if len(c.inp) > c.ln:
                self.say("BAD: " + c.name + ": more data than asked for")
            if len(data) < 64 or len(c.inp) >= c.ln:
                self.arm(0, False)
                c.stage = 3                       # status from the host
                c.tog = 1
                self.out_ctl_status(c)
            return
        if n == self.consIn and self.consIn:
            self.cons_rx += data
            if self.tty_echo:
                if self.tty_echo_stall and data:
                    # a USB host stalled between taking the packet and
                    # echoing it: the device's time goes on, the host's
                    # frames do not (tick); the echo goes when it is over
                    self.frozen_until = time.monotonic() + self.tty_echo_stall
                self.hostOut += tty_echo(data)    # a PC port in its default mode: the kernel echoes at once
            self.bytes_from += len(data)
            if not data:
                self.empty += 1
            return
        self.hostRx[n] += data

    def out_ctl_status(self, c):
        self.frame("O", 0, bytes([1]))
        c.outstanding = True

    # ---- handshakes of OUT / SETUP ----
    def on_hs(self, n, t):
        if n == 0 and self.cur is not None:
            c = self.cur
            if t == "X":
                self.say("BAD: " + c.name + ": no answer from the device (stage %d)" % c.stage)
                self.cur = None
                return
            if t == "T":
                self.finish(True)
                return
            if c.stage == 0:                      # the SETUP was taken
                if c.ln == 0:
                    c.stage = 4
                    self.tog_in[0] = 1
                    self.arm(0, True)
                elif c.bm & 0x80:
                    c.stage = 1
                    self.tog_in[0] = 1
                    self.arm(0, True)
                else:
                    c.stage = 2
                    c.tog = 1
                    self.ctl_out_next(c)
                return
            if c.stage == 2:
                if t == "N":
                    c.retry_at = time.monotonic() + 0.002
                    return
                c.sent += c.last
                c.tog ^= 1
                if c.sent >= len(c.out):
                    c.stage = 4
                    self.tog_in[0] = 1
                    self.arm(0, True)
                else:
                    self.ctl_out_next(c)
                return
            if c.stage == 3:
                if t == "N":
                    c.retry_at = time.monotonic() + 0.002
                    return
                self.finish(False)
                return
            return
        pk = self.out_busy[n]
        if pk is None:
            return
        self.out_busy[n] = None
        if t == "N":
            self.out_wait_y[n] = True
            self.out_retry_at[n] = time.monotonic() + 0.01
            self.out_pending_retry[n] = pk
            return
        if t == "T":
            self.stall_out[n] += 1
            self.out_stalled[n] = True
            self.out_pending_retry[n] = pk
            return
        if t == "X":
            self.say("BAD: OUT endpoint %d: no answer" % n)
            return
        self.tog_out[n] ^= 1
        pk[2]()                                   # commit

    def ctl_out_next(self, c):
        k = min(64, len(c.out) - c.sent)
        c.last = k
        c.retry_at = None
        self.frame("O", 0, bytes([c.tog]) + bytes(c.out[c.sent:c.sent + k]))

    def finish(self, stalled):
        c = self.cur
        if c is None:
            return
        self.cur = None
        self.arm(0, False)
        c.stalled = stalled
        if stalled and not c.want_stall:
            self.say("BAD: " + c.name + ": stalled")
        if not stalled:
            self.after_request(c)
        if c.then:
            c.then(c)

    def after_request(self, c):
        """What a host's own state does after a request went through: toggles."""
        if c.bm == 0 and c.req == 9:
            self.tog_in = [0] * 8
            self.tog_out = [0] * 8
        if c.bm == 1 and c.req == 11:
            for e in self.ifeps.get((c.idx, c.val), []):
                if e & 0x80:
                    self.tog_in[e & 7] = 0
                else:
                    self.tog_out[e & 7] = 0
        if c.bm == 2 and c.req == 1 and c.val == 0:
            e = c.idx
            if e & 0x80:
                self.tog_in[e & 7] = 0
            else:
                self.tog_out[e & 7] = 0
                self.out_stalled[e & 7] = False

    def add(self, name, bm, req, val, idx, ln, then=None, data=None, stall=False):
        self.queue.append(Ctl(name, bm, req, val, idx, ln, then, data, stall))

    # ---- enumeration (the C# model's, step for step) ----
    def enumerate(self):
        def devd(c):
            d = c.inp
            ok = len(d) == 18 and d[0] == 18 and d[1] == 1 and d[7] == 64 and d[17] == 1
            self.say(("ok" if ok else "BAD") + ": device descriptor: %d bytes, class %d, %s, ep0 %d" % (
                len(d), d[4] if len(d) > 4 else 0, ("%04x:%04x" % (d[9] << 8 | d[8], d[11] << 8 | d[10])) if len(d) > 11 else "?", d[7] if len(d) > 7 else 0))
        self.add("GET_DESCRIPTOR device, 64 asked", 0x80, 6, 0x0100, 0, 64, devd)
        self.add("SET_ADDRESS 7", 0x00, 5, 7, 0, 0, lambda c: self.say(("ok" if self.addr == 7 and self.addr_seen == 7 else "BAD") + ": address 7 set by the controller itself"))
        self.add("GET_DESCRIPTOR device, 18 asked", 0x80, 6, 0x0100, 0, 18, lambda c: self.say(("ok" if len(c.inp) == 18 else "BAD") + ": device descriptor again at the new address: %d bytes" % len(c.inp)))

        def cfg9(c):
            self.cfg_total = (c.inp[2] | c.inp[3] << 8) if len(c.inp) == 9 else -1
            self.say(("ok" if len(c.inp) == 9 and self.cfg_total >= 9 else "BAD") + ": configuration descriptor header: %d bytes, total length %d" % (len(c.inp), self.cfg_total))
            if self.cfg_total > 255:
                self.queue.insert(0, Ctl("GET_DESCRIPTOR configuration, all", 0x80, 6, 0x0200, 0, self.cfg_total, lambda d: self.check_config(d.inp)))
        self.add("GET_DESCRIPTOR configuration, 9 asked", 0x80, 6, 0x0200, 0, 9, cfg9)
        self.add("GET_DESCRIPTOR configuration, 255 asked", 0x80, 6, 0x0200, 0, 255, lambda c: self.check_config(c.inp) if self.cfg_total <= 255 else None)
        self.add("GET_DESCRIPTOR string 0", 0x80, 6, 0x0300, 0, 255, lambda c: self.say(("ok" if len(c.inp) == 4 and c.inp[2] == 9 and c.inp[3] == 4 else "BAD") + ": language ids: " + hx(c.inp)))
        for k in (1, 2, 3):
            def strd(c, k=k):
                s = "".join(chr(c.inp[j] | c.inp[j + 1] << 8) for j in range(2, len(c.inp) - 1, 2))
                ok = len(c.inp) >= 4 and c.inp[0] == len(c.inp) and c.inp[1] == 3
                self.say(("ok" if ok else "BAD") + ': string %d: "%s"' % (k, s))
            self.add("GET_DESCRIPTOR string %d" % k, 0x80, 6, 0x0300 | k, 0x0409, 255, strd)
        self.add("GET_DESCRIPTOR device qualifier", 0x80, 6, 0x0600, 0, 10, lambda c: self.say(("ok" if c.stalled else "BAD") + ": device qualifier: " + ("stalled, as a full-speed device must" if c.stalled else "%d bytes" % len(c.inp))), None, True)

        def setcfg(c):
            self.configured = not c.stalled
            need = ((self.epin >> self.consIn) & 1 and (self.epout >> self.consOut) & 1) if self.consIn else True
            self.say(("ok" if self.configured and need else "BAD") + ": configuration 1 set; EPINEN %x, EPOUTEN %x" % (self.epin, self.epout))
            if not self.consIn:
                return
            self.queue.append(Ctl("SET_LINE_CODING 115200 8N1", 0x21, 0x20, 0, self.consIf, 7, lambda d: self.say(("BAD" if d.stalled else "ok") + ": line coding set"), bytes([0x00, 0xC2, 0x01, 0x00, 0x00, 0x00, 0x08])))
            self.queue.append(Ctl("GET_LINE_CODING", 0xA1, 0x21, 0, self.consIf, 7, lambda d: self.say(("ok" if hx(d.inp) == "00 c2 01 00 00 00 08" else "BAD") + ": line coding read back: " + hx(d.inp))))
            if self.dtr:
                self.open_port(True)
        self.add("SET_CONFIGURATION 1", 0x00, 9, 1, 0, 0, setcfg)

    def open_port(self, on):
        if not self.consIn:
            return

        def done(c):
            self.port_open = on and not c.stalled
            self.say(("BAD" if c.stalled else "ok") + ": the port is " + ("open" if on else "closed"))
        self.add("SET_CONTROL_LINE_STATE " + ("DTR RTS" if on else "none"), 0x21, 0x22, 3 if on else 0, self.consIf, 0, done)

    def check_config(self, d):
        d = bytes(d)
        eps, ifs, cdc = [], 0, 0
        ok = len(d) == self.cfg_total
        self.cfg = d
        self.consIf, self.consIn, self.consOut = -1, 0, 0
        self.ifeps = {}
        acm, in_acm_data, cur = -1, False, None
        i = 0
        while i + 1 < len(d) and d[i]:
            if d[i + 1] == 4 and i + 7 < len(d):
                ifs += 1
                cur = (d[i + 2], d[i + 3])
                self.ifeps[cur] = []
                if d[i + 5] == 2 and d[i + 6] == 2 and self.consIf < 0:
                    acm = d[i + 2]
                in_acm_data = d[i + 5] == 0x0A and acm >= 0 and self.consIf < 0 and d[i + 4] == 2
                if in_acm_data:
                    self.consIf = acm
            if d[i + 1] == 0x24:
                cdc += 1
            if d[i + 1] == 5 and i + 6 < len(d):
                eps.append("%02x%s%d" % (d[i + 2], " bulk " if d[i + 3] == 2 else " interrupt " if d[i + 3] == 3 else " ? ", d[i + 4] | d[i + 5] << 8))
                if cur is not None:
                    self.ifeps[cur].append(d[i + 2])
                if in_acm_data and d[i + 3] == 2:
                    if d[i + 2] & 0x80:
                        self.consIn = d[i + 2] & 7
                    else:
                        self.consOut = d[i + 2] & 7
            if i + d[i] > len(d):
                ok = False
            i += d[i]
        if len(d) == 67:
            ok = ok and ifs == 2 and cdc == 4 and len(eps) == 3 and "01 bulk 64" in eps and "81 bulk 64" in eps and "82 interrupt 8" in eps
        self.say(("ok" if ok else "BAD") + ": configuration descriptor: %d bytes, %d interfaces, %d CDC descriptors, endpoints %s" % (len(d), ifs, cdc, ", ".join(eps)))
        self.say("console: " + ("interface %d, IN %d, OUT %d" % (self.consIf, self.consIn, self.consOut) if self.consIn else "none"))

    # ---- the commands of the C# model ----
    def probe(self):
        self.add("GET_STATUS device", 0x80, 0, 0, 0, 2, lambda c: self.say(("ok" if hx(c.inp) == "00 00" else "BAD") + ": device status: " + hx(c.inp)))
        self.add("GET_CONFIGURATION", 0x80, 8, 0, 0, 1, lambda c: self.say(("ok" if hx(c.inp) == "01" else "BAD") + ": configuration read back: " + hx(c.inp)))
        self.add("GET_DESCRIPTOR configuration, 3 asked", 0x80, 6, 0x0200, 0, 3, lambda c: self.say(("ok" if hx(c.inp) == "09 02 43" else "BAD") + ": a descriptor cut to 3 bytes: " + hx(c.inp)))
        self.add("CLEAR_FEATURE halt, endpoint 81", 0x02, 1, 0, 0x81, 0, lambda c: self.say(("BAD" if c.stalled else "ok") + ": halt cleared on the bulk IN endpoint"))
        self.add("a vendor request", 0xC0, 0x55, 0, 0, 4, lambda c: self.say(("ok" if c.stalled else "BAD") + ": an unknown request: " + ("stalled" if c.stalled else "answered")), None, True)
        self.add("GET_LINE_CODING after the stall", 0xA1, 0x21, 0, 0, 7, lambda c: self.say(("ok" if hx(c.inp) == "00 c2 01 00 00 00 08" else "BAD") + ": the next request after a stall is answered: " + hx(c.inp)))

    def host_ctl(self, bm, req, val, idx, ln, data):
        self.ctl_result = "pending"

        def done(c):
            self.ctl_result = "stall" if c.stalled else c.inp.hex()
        self.queue.append(Ctl("test request %02x" % req, bm, req, val, idx, ln, done, data, True))

    def set_vbus(self, on):
        self.vbus = on
        self.frame("V", 0, bytes([1 if on else 0]))
        if not on:
            self.detach("the cable was pulled")

    def bus_reset(self):
        """A bus reset of the host's own, whatever is under way, and the
        enumeration again (as a hub port reset)."""
        if self.state != 2:
            return
        self.say("the host resets the bus")
        keep = self.dtr
        self.detach_state()
        self.drop_data()
        self.in_reset = True
        self.dtr = keep
        self.present = True
        self.state = 0
        self.settle = 19

    def suspend(self, late=False):
        if self.state != 2:
            return
        self.suspended = True
        if late and self.consIn:
            # the console's IN tokens of a last frame taken and the bus
            # suspended, before the device's driver runs (the model does both)
            self.frame("U", 0, bytes([2, self.consIn]))
        else:
            self.frame("U", 0, b"\x01")
        self.say("the bus is suspended")

    def resume(self):
        if not self.suspended:
            return
        self.suspended = False
        self.frame("U", 0, b"\x00")
        self.say("the bus is resumed")

    def set_dtr(self, on):
        self.dtr = on
        if self.state == 2 and self.configured:
            self.open_port(on)

    # ---- one millisecond of the host ----
    def tick(self):
        if not self.present:
            return
        if self.state == 0:
            self.settle += 1
            if self.settle < 20:
                return
            self.addr = 0
            self.tog_in = [0] * 8
            self.tog_out = [0] * 8
            self.frame("R", 0, b"\x01")            # a bus reset; this host could do high speed
            self.in_reset = True                   # until the device says it saw it ('P')
            self.resets += 1
            self.say("a device appeared: bus reset")
            self.state, self.settle = 1, 0
            return
        if self.state == 1:
            self.settle += 1
            if self.settle < 10:
                return
            self.state = 2
            self.enumerate()
        if self.suspended:
            return
        if self.frozen_until and time.monotonic() < self.frozen_until:
            return                                # stalled (TtyEcho true MS): no frame, no packet
        if self.stall == 1 and self.bytes_to > self.stall_from and not self.hostOut and all(x is None for x in self.out_busy) and not self.out_pending_retry:
            self.stall = 2                        # the echo has gone and was taken: stopped from here (Stall echo)
        if self.stall == 2:
            return
        if self.f_sent - self.f_acked >= F_AHEAD:
            return                                # the link is full: this frame does not happen yet
        self.frames += 1
        # start-of-frame: the device's FRINDEX, its clock for waiting on us,
        # told every 10 frames with how many passed (one link frame a
        # millisecond more would crowd the emulated UART)
        self.sof += 1
        if self.sof >= 10:
            self.frame("F", 0, bytes([self.sof]))
            self.f_sent += 1
            self.sof = 0
        now = time.monotonic()
        if self.cur is None and self.queue:
            self.cur = self.queue.pop(0)
            self.cur.t0 = now
            self.cur.f0 = self.frames
            self.setups += 1
            c = self.cur
            self.frame("S", 0, bytes([c.bm, c.req, c.val & 0xFF, c.val >> 8, c.idx & 0xFF, c.idx >> 8, c.ln & 0xFF, c.ln >> 8]))
        if self.cur is not None:
            c = self.cur
            if self.frames - c.f0 > 3000:              # 3 s of frames that happened
                self.say("BAD: %s: no answer in 3 s (stage %d)" % (c.name, c.stage))
                self.cur = None
                self.arm(0, False)
                return
            if self.armed[0]:
                self.frame("I", 0, bytes([1, 1]))  # one control stage a frame
            if getattr(c, "retry_at", None) and now >= c.retry_at:
                c.retry_at = None
                if c.stage == 2:
                    self.ctl_out_next(c)
                elif c.stage == 3:
                    self.out_ctl_status(c)
            return
        if not self.configured:
            return
        ci, co = self.consIn, self.consOut
        mask = 0
        for e in range(1, 8):
            want = bool((self.epin >> e) & 1)
            if e == ci and ci:
                want = want and self.port_open and not self.hold_in
            if want:
                mask |= 1 << e
        if mask or self.last_mask:
            self.frame("I", 0, bytes([mask, 8]))  # up to eight packets an endpoint a frame (and once with
                                                  # none: the model forgets the tokens of the last one)
        self.last_mask = mask
        retry = self.out_pending_retry
        for e in range(1, 8):
            if self.out_busy[e] is not None or self.out_stalled[e] or not (self.epout >> e) & 1:
                continue
            if e in retry:
                if self.out_wait_y[e] and now < self.out_retry_at.get(e, 0):
                    continue
                pk = retry.pop(e)
                self.out_wait_y[e] = False
                self.send_out(e, pk)
                continue
            if e == co and ci and self.hostOut:
                n = min(len(self.hostOut), 64, max(1, self.host_packet))
                data = bytes(self.hostOut[:n])

                def commit(n=n):
                    del self.hostOut[:n]
                    self.bytes_to += n
                self.send_out(e, [e, data, commit])
                continue
            if e != co and self.hostTx[e]:
                x = self.hostTx[e][0]
                n = min(len(x.data) - x.sent, 64)
                data = x.data[x.sent:x.sent + n]

                def commit(x=x, n=n, e=e):
                    x.sent += n
                    if x.sent >= len(x.data) and (n < 64 or not x.zlp or len(x.data) == 0 or n == 0):
                        self.hostTx[e].pop(0)
                self.send_out(e, [e, data, commit])

    def send_out(self, e, pk):
        self.out_busy[e] = pk
        self.frame("O", e, bytes([self.tog_out[e]]) + pk[1])


class Fake:
    def __init__(self):
        a = sys.argv[1:]
        self.mport = int(a[a.index("--port") + 1])
        script = a[a.index("-e") + 1]
        path = script.split("@", 1)[1].strip()
        text = open(path).read()
        m = re.search(r'CreateServerSocketTerminal (\d+) "term"', text)
        self.uport = int(m.group(1))
        m = re.search(r'CreateServerSocketTerminal (\d+) "usbterm"', text)
        self.hport = int(m.group(1)) if m else None
        self.elf = os.environ["T41USB_ELF"]
        self.qemu = os.environ.get("T41USB_QEMU", "qemu-system-arm")
        self.socks = {}
        self.uart_echo = False           # sysbus.uart0 TtyEcho
        self.listen = {}
        for name, port in (("mon", self.mport), ("term", self.uport), ("usbterm", self.hport), ("qcons", 0), ("qlink", 0)):
            if port is None:
                continue
            s = socket.socket()
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
            s.listen(1)
            self.listen[name] = s
        self.conn = {}
        self.pend = {"term": bytearray(), "usbterm": bytearray()}
        self.monbuf = b""
        self.linkbuf = bytearray()
        self.host = Host(self.link_send)
        self.proc = None
        self.running = True

    def link_send(self, b):
        s = self.conn.get("qlink")
        if s is not None:
            try:
                s.sendall(b)
            except OSError:
                pass

    def mon_out(self, text):
        s = self.conn.get("mon")
        if s is not None:
            try:
                s.sendall(text.encode())
            except OSError:
                pass

    def start_qemu(self):
        cport = self.listen["qcons"].getsockname()[1]
        lport = self.listen["qlink"].getsockname()[1]
        self.qmon = os.path.join(os.path.dirname(os.path.abspath(self.elf)), "qemu-monitor.%d.sock" % os.getpid())
        self.proc = subprocess.Popen([self.qemu, "-M", "mps2-an500", "-nographic", "-monitor", "unix:%s,server=on,wait=off" % self.qmon, "-no-reboot",
                                      "-serial", "tcp:127.0.0.1:%d" % cport, "-serial", "tcp:127.0.0.1:%d" % lport,
                                      "-kernel", self.elf], stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=sys.stdout)

    def command(self, line):
        h = self.host
        w = line.split()
        out = ""
        if not w:
            pass
        elif w[0] == "start":
            out = "Starting emulation..."
            if self.proc is None:
                self.start_qemu()
        elif w[0] == "quit":
            self.running = False
        elif w[0] == "sysbus.uart0" and len(w) >= 3 and w[1] == "TtyEcho":
            self.uart_echo = w[2] == "true"      # the UART's PC side echoes what it gets, at once
        elif w[0] == "sysbus.power" and len(w) >= 3 and w[1] == "Vbus":
            h.set_vbus(w[2] == "true")
        elif w[0] == "sysbus.usbd" and len(w) >= 2:
            c = w[1]
            if c == "Dtr":
                h.set_dtr(w[2] == "true")
            elif c == "Suspend":
                h.suspend(len(w) >= 3 and w[2] == "late")
            elif c == "Resume":
                h.resume()
            elif c == "Probe":
                h.probe()
            elif c == "Stall" and len(w) >= 3:
                # Stall echo: this host stops (no frames, nothing sent) as soon
                # as what it has queued for the console (its echo) has been
                # sent and taken, however long that takes; Stall false: it
                # goes on.  What the test sends on the USB line meanwhile is
                # queued, and reaches the device late in the device's time and
                # at once in this host's frames, whatever the PC's load.
                h.stall = 1 if w[2] == "echo" else 0
                h.stall_from = h.bytes_to
            elif c == "Stalled":
                out = str(1 if h.stall == 2 else 0)
            elif c == "TtyEcho" and len(w) >= 3:
                h.tty_echo = w[2] == "true"
                h.tty_echo_stall = int(w[3]) / 1000.0 if len(w) >= 4 else 0.0
            elif c == "QemuRegs":
                out = '"%s"' % self.qemu_regs().replace("\n", " ; ")
            elif c == "HostPending":
                out = str(len(h.hostOut) + sum(1 for x in h.out_busy if x is not None))
            elif c == "HoldIn" and len(w) >= 3:
                h.hold_in = w[2] == "true"       # no IN tokens to the console's endpoint meanwhile
            elif c == "HostPacket" and len(w) >= 3:
                h.host_packet = int(w[2], 0)
            elif c == "HostPacket":
                out = str(h.host_packet)
            elif c in ("HostSend", "HostSendZlp"):
                data = bytes.fromhex(w[3].strip('"').replace("-", ""))
                h.hostTx[int(w[2]) & 7].append(Xfer(data, c == "HostSendZlp"))
            elif c == "HostRecv":
                e = int(w[2]) & 7
                r = h.hostRx[e].hex()
                h.hostRx[e] = bytearray()
                out = '"%s"' % (r or "none")
            elif c == "HostCtl":
                bm, req, val, idx, ln = (int(x) for x in w[2:7])
                hexs = w[7].strip('"') if len(w) > 7 else "-"
                h.host_ctl(bm, req, val, idx, ln, bytes.fromhex(hexs) if hexs not in ("", "-") else None)
            elif c == "HostCtlResult":
                out = '"%s"' % (h.ctl_result or "empty")
            elif c == "ConfigDesc":
                out = '"%s"' % h.cfg.hex()
            elif c in ("Rules", "Resets", "Setups", "BytesToDevice", "BytesFromDevice", "EmptyPackets"):
                out = str({"Rules": h.rules, "Resets": h.resets, "Setups": h.setups, "BytesToDevice": h.bytes_to,
                           "BytesFromDevice": h.bytes_from, "EmptyPackets": h.empty}[c])
            elif c == "Speed":
                out = str(h.speed if h.speed is not None else -1)
            elif c in ("ModelStats", "DeviceClock"):
                h.model_stats = None
                h.frame("Z", 0, b"")
                end = time.monotonic() + (5 if c == "ModelStats" else 60)
                while h.model_stats is None and time.monotonic() < end:
                    q = self.conn.get("qlink")
                    if q is None:
                        break
                    rr, _, _ = select.select([q], [], [], 0.05)
                    if rr:
                        d = q.recv(65536)
                        if not d:
                            break
                        self.linkbuf += d
                        self.parse_link()
                if c == "ModelStats":
                    out = '"%s"' % (" ".join(str(x) for x in h.model_stats) if h.model_stats else "none")
                else:
                    # the device's own clocks, read from it: its milliseconds and
                    # the frames it has seen of ours.  A test that must leave the
                    # console's lines still for the echo filter's window waits in
                    # these: the PC's time says little about either on a loaded
                    # PC (frames are paced by the device and come as this process
                    # gets to run: under load a few hundred a second).
                    out = "%d %d" % h.dev_clock if h.model_stats else "none"
            elif c == "BusReset":
                h.bus_reset()
            elif c in ("ZlpIn", "StallIn", "StallOut") and len(w) >= 3:
                out = str({"ZlpIn": h.zlp_in, "StallIn": h.stall_in, "StallOut": h.stall_out}[c][int(w[2]) & 7])
        self.mon_out(line + "\r\n" + (out + "\r\n" if out else "") + "(monitor) ")

    def run(self):
        last = time.monotonic()
        # T41USB_STALL=MS: the host stops for MS milliseconds every 200 ms,
        # as a Python process on a loaded PC does (its frames come late, a
        # whole burst of them at once); to check that the device waits for
        # the host in the host's own time (drivers/usb/acm.ad _host_wait)
        stall = int(os.environ.get("T41USB_STALL", "0") or 0) / 1000.0
        next_stall = last + 0.2
        while self.running:
            if stall and time.monotonic() >= next_stall:
                time.sleep(stall)
                next_stall = time.monotonic() + 0.2
            rl = list(self.listen.values()) + list(self.conn.values())
            try:
                r, _, _ = select.select(rl, [], [], 0.001)
            except (OSError, ValueError):
                r = []
            for s in r:
                name = [k for k, v in self.listen.items() if v is s]
                if name:
                    c, _ = s.accept()
                    c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    if name[0] in ("term", "usbterm"):
                        c.setblocking(False)          # (to/flush: never wait for a client)
                    old = self.conn.get(name[0])
                    if old is not None:
                        old.close()              # a client that went away and came back before its end was read
                    self.conn[name[0]] = c
                    if name[0] == "mon":
                        self.mon_out("Renode stand-in for the Teensy USB test (tests/imxrt/usbsys_renode.py)\r\n(monitor) ")
                    self.flush()
                    continue
                name = [k for k, v in self.conn.items() if v is s]
                if not name:
                    continue                     # closed above: replaced by a new client in this round
                name = name[0]
                try:
                    # (never waited for: a monitor command handled earlier in
                    # this round may have read what select saw on the link --
                    # ModelStats and DeviceClock wait for the model's answer
                    # there -- and a read that waits then stops this host for
                    # good when the device has nothing more to say: "the
                    # monitor does not answer")
                    d = s.recv(65536, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    continue
                except OSError:
                    d = b""
                if not d:
                    del self.conn[name]
                    s.close()
                    if name == "qcons":
                        self.running = self.running and self.proc is not None and self.proc.poll() is None
                    continue
                if name == "mon":
                    self.monbuf += d
                    while b"\n" in self.monbuf or b"\r" in self.monbuf:
                        k = min(i for i in (self.monbuf.find(b"\n"), self.monbuf.find(b"\r")) if i >= 0)
                        line, self.monbuf = self.monbuf[:k], self.monbuf[k + 1:]
                        line = line.decode("latin1").strip()
                        if line:
                            self.command(line)
                elif name == "term":
                    q = self.conn.get("qcons")
                    if q is not None:
                        q.sendall(d)
                elif name == "usbterm":
                    self.host.hostOut += d
                elif name == "qcons":
                    self.to("term", d)
                    if self.uart_echo:
                        s.sendall(tty_echo(d))
                elif name == "qlink":
                    self.linkbuf += d
                    self.parse_link()
            if self.host.cons_rx:
                self.to("usbterm", bytes(self.host.cons_rx))
                self.host.cons_rx = bytearray()
            self.flush()
            now = time.monotonic()
            while now - last >= 0.001:
                last += 0.001
                if now - last > 0.05:
                    last = now
                self.host.tick()
            if self.proc is not None and self.proc.poll() is not None and "qcons" not in self.conn:
                pass
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def qemu_regs(self):
        """QEMU's 'info registers' (where the processor is: for a run that hung)."""
        try:
            m = socket.socket(socket.AF_UNIX)
            m.settimeout(3)
            m.connect(self.qmon)
            m.sendall(b"info registers\n")
            got = b""
            end = time.monotonic() + 3
            while time.monotonic() < end and b"PSP" not in got:
                try:
                    got += m.recv(65536)
                except socket.timeout:
                    break
            m.close()
            t = got.decode("latin1")
            return " ".join(w for w in re.findall(r"R1[45]=[0-9a-f]+|PC=[0-9a-f]+|XPSR=[0-9a-f]+|MSP=[0-9a-f]+|PSP=[0-9a-f]+|PRIMASK [0-9]|BASEPRI [0-9a-f]+", t)) or t[-300:]
        except OSError as ex:
            return "no QEMU monitor: %s" % ex

    def to(self, name, d):
        """Bytes for a client (the console lines): queued, and sent as the
        client takes them (flush).  A blocking send to a test that is busy
        waiting for this monitor's answer stopped both: "the monitor does
        not answer" on a loaded PC with a lot of console output."""
        self.pend[name] += d
        self.flush()

    def flush(self):
        for name in ("term", "usbterm"):
            c = self.conn.get(name)
            if c is None or not self.pend[name]:
                continue
            try:
                n = c.send(bytes(self.pend[name][:65536]))
                del self.pend[name][:n]
            except BlockingIOError:
                pass
            except OSError:
                self.pend[name] = bytearray()

    def parse_link(self):
        b = self.linkbuf
        while True:
            k = b.find(bytes([A5]))
            if k < 0:
                b.clear()
                return
            if k:
                del b[:k]
            if len(b) < 6:
                return
            n = b[4] | b[5] << 8
            if len(b) < 6 + n:
                return
            t, ep, p = b[1], b[2], bytes(b[6:6 + n])
            del b[:6 + n]
            if t == ord("B"):
                # the image's last word before its reset (usb_model.ad
                # ub_bye_start): everything before it has been read; pass the
                # console's bytes on, then say so
                if self.host.cons_rx:
                    self.to("usbterm", bytes(self.host.cons_rx))
                    self.host.cons_rx = bytearray()
                self.host.frame("b", 0, b"")
                continue
            self.host.on_frame(t, ep, p)


if __name__ == "__main__":
    Fake().run()
