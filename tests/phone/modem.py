#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""An emulated LTE modem for the phone tests (docs/phone.md).

It speaks the AT commands of 3GPP TS 27.007 (calls, registration, clock,
battery) and TS 27.005 (SMS, text and PDU mode) that the SIMCom SIM7600
family and Quectel's EG25-G share, on a byte stream: a QEMU serial port
(a Unix socket), or, in the tests of the AT engine on the PC, straight
into the engine.  The few vendor commands the phone software uses are in
PROFILES, one table a vendor, so the chosen module's quirks go in one
place.  It is no radio: calls and messages come from a script.

    modem.py --unix PATH [--listen] [--profile simcom] [--ctl FIFO] [--log FILE] [--lines]

--ctl names a FIFO (made if missing) that takes one scenario command a
line (below; stdin takes them too when it is a terminal or --stdin is
given); --log gets a line for everything the phone side did ("dial N",
"answer", "hangup", "sent NUMBER TEXT", "cmd AT...").

--lines: the wire also carries the modem's reset line, supply and DTR, as
the byte 0xFF and a letter (R: the reset line was pulsed; P, p: the supply
on, off; D, d: DTR on, off): what the kit's emulator sends when the
Teensy's driver moves those lines (tests/imxrt/kitsys/devices.ad).  The log
gets "line reset", "line power 0|1", "line dtr 0|1".  The other way, 0xFF
and A or a: the modem's PCM clock starts or stops (a call is connected,
or no longer, and AT+QDAI makes the module the master of the PCM clock:
its second field 0); the kit's model of the PCM pins then sends and takes
frames (docs/audio.md A.13).  Log: "pcm clock 1|0".

Scenario commands (Modem.command):
    ring NUMBER             an incoming call (no number: withheld)
    remote hangup           the other side ends the call, or stops ringing
    remote alerting|answer|busy|noanswer     the progress of an outgoing call
    auto MS|off             an outgoing call alerts after MS and is answered after 2 MS
    sms NUMBER TEXT         an incoming message (\\n \\\\ \\uXXXX escapes); in as many parts as it needs
    smsparts ORDER NUMBER TEXT   the same, its parts in ORDER ("2,1,3": a late first part)
    smsraw HEX              an incoming message, the PDU given
    urc LINE                any unsolicited line
    garbage HEX             raw bytes
    remote giveup           the caller that waits (a second call) gives up
    csreg STAT|same         +CREG's own answer (circuit-switched service), apart from +CEREG's
    nitz on|off             the network has said the time, or not yet
    storecap N              the message store holds N messages
    reset                   the modem restarts: banner, echo on, settings gone
    hang                    it takes nothing and says nothing until it is reset (the scenario's, or the line's)
    off / on                power lost / back (silent, then the banner)
    sim absent|ready|pin    the SIM
    gps fix LAT LON ALT     where Quectel's satellite receiver is (degrees, metres), once it is on;
    gps nofix               ... or that it has no fix (+CME ERROR: 516); gps raw TEXT: +QGPSLOC's line as given
    reg STAT [OPERATOR]     registration (0 none, 1 home, 2 searching, 3 denied, 5 roaming)
    signal N                +CSQ's value (0..31, 99)
    battery PCT MV
    slow MS                 every answer MS late
    drop N                  the next N command lines are not answered
    fragment on|off         output a byte at a time
    fuzz SEED PER_MILLE     unsolicited lines and noise between the lines of answers
    smsfail N               the next N +CMGS fail (+CMS ERROR: 500)
    ims 0|1                 VoLTE registered or not (vendor commands)
    qdai lock|unlock        AT+QDAI= refused with ERROR (the AT manual's note 7 on R07 firmware), or taken
    profile NAME            generic, simcom, quectel
    quit

Written from the specifications and the vendors' AT manuals as cited in
docs/phone.md; no code taken from anywhere."""
import argparse
import datetime
import heapq
import os
import random
import select
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modemdata    # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smspdu  # noqa: E402

# What differs by vendor.  Everything here is to be confirmed against the
# real module (docs/phone.md, "What the real modem must confirm").
PROFILES = {
    "generic": {
        "ati": ["Emulated Modem", "HM-AT1", "Revision: 0.1"],
        "banner": ["RDY"],
        "cbc": "std",                   # +CBC: bcs,bcl,mV
        "vendor": {},
        "call_urc": False,
        "poweroff": None,
    },
    # SIMCom SIM7600 family (SIM7500_SIM7600 Series AT Command Manual)
    "simcom": {
        "ati": ["Manufacturer: SIMCOM INCORPORATED", "Model: SIMCOM_SIM7600G-H", "Revision: SIM7600M22_V2.0.1", "IMEI: 867584030000000", "+GCAP: +CGSM"],
        "banner": ["RDY", "+CPIN: READY", "SMS DONE", "PB DONE"],
        "cbc": "volts",                 # +CBC: 3.950V
        "vendor": {"+CPCMREG": 0, "+CSDVC": 1, "+CNMP": 2, "+CSCLK": 0, "+CLVL": 4, "+AUTOCSQ": "0,0"},
        "call_urc": True,               # VOICE CALL: BEGIN / VOICE CALL: END: 000012
        "poweroff": "+CPOF",
    },
    # Quectel EG25-G: "EC2x&EG9x&EG2x-G&EM05 Series AT Commands Manual" V2.0
    # (2021-02-24) and "... QCFG AT Commands Manual" V1.0; the sections are
    # named where each command is answered (Modem.quectel).  The lines after
    # RDY are those of its table 24 ("Summary of URC"); how long after one
    # another they come is a guess (seconds on the module, shortened here).
    "quectel": {
        "ati": ["Quectel", "EG25", "Revision: EG25GGBR07A08M2G"],
        "banner": ["RDY", (0.3, "+CFUN: 1"), (0.6, "+CPIN: READY"), (0.7, "+QUSIM: 1"), (2.0, "+QIND: SMS DONE"), (3.0, "+QIND: PB DONE")],
        "boot": 1.0,                    # silent for this long after a restart (about 12 s on the module)
        "sms_gate": True,               # the SMS commands are refused until SMS DONE
        "cbc": "std",
        "vendor": {"+QAUDMOD": 0, "+QSIDET": 0, "+QMIC": "24384,24384", "+CLVL": 3, "+QSIMDET": "0,0", "+QEEC": 0, "+CVHU": 0, "+COLP": 0},
        "call_urc": False,
        "poweroff": "+QPOWD",
        "store": 255,                   # "ME" (its manual's example of +CPMS?)
    },
}
MBN = ["ROW_Generic_3GPP", "Commercial-TMO_VoLTE", "Volte_OpenMkt-Commercial-CMCC", "hVoLTE-Verizon", "VoLTE-ATT"]
NOISE_URCS = ["+CGEV: NW DETACH", "*PSUTTZ: 26,12,14,16,30,00,\"-28\",0", "+QIND: \"csq\",20,99", "+CTZV: -28", "+CIEV: 2,3", "+CGREG: 1"]


def esc(text):
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def unesc(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            n = s[i + 1]
            if n == "n":
                out.append("\n")
                i += 2
                continue
            if n == "u" and i + 5 < len(s) + 0:
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            if n == "U":
                out.append(chr(int(s[i + 2:i + 10], 16)))
                i += 10
                continue
            out.append(n)
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


class Call:
    def __init__(self, idx, direction, stat, number):
        self.idx, self.dir, self.stat, self.number = idx, direction, stat, number
        self.t0 = 0.0


class Modem:
    def __init__(self, send, profile="generic", log=None, ring_every=3.0):
        self.send_raw = send
        self.logf = log
        self.events = []                # everything the phone side did, as the log's lines
        self.now = 0.0
        self.q = []                     # (due, seq, fn)
        self.seq = 0
        self.ring_every = ring_every
        self.profile_name = profile
        self.p = PROFILES[profile]
        self.powered = True
        self.supplied = True            # the supply switch (--lines)
        self.hung = False               # takes and says nothing until it is reset (scenario: hang)
        self.dtr = True
        self.sim = "ready"
        self.pin = "1234"
        self.stat = 1
        self.operator = "T-Mobile"
        self.act = 7
        self.csq = 20
        self.batt = (87, 3950)
        self.ims = 1
        self.cs_stat = None             # +CREG's stat when it is not +CEREG's (scenario: csreg)
        self.nitz = True
        self.store_cap = self.p.get("store", 50)
        self.full_said = False
        self.booting = False
        # what the module keeps over a restart (Quectel: "saved automatically")
        self.nvm = {"urcport": "usbat", "ims": 0, "mbn": 1, "autosel": 1, "qdai": "3,0,0,4,0,0,1,1", "qsimstat": 0, "ctzu": 0, "qcfg": {}}
        self.qdai_locked = False
        self.live_ims = 0               # +QCFG "ims" and the profile as they were at the last start
        self.live_mbn = 1
        self.clock_off = 0.0            # +CCLK = host clock + this (seconds), or fixed below
        self.fixed_clock = datetime.datetime(2026, 12, 14, 9, 30, 0)
        self.tz = -28
        self.store = {}                 # index -> [stat, pdu bytes]
        self.gnss = 0                   # the satellite receiver runs (AT+QGPS)
        self.gnss_fix = None            # (latitude, longitude, altitude) or None: not fixed
        self.gnss_raw = None            # what +QGPSLOC says after its colon, as it is (a test's)
        self.gnss_utc = ("063416.400", "110620")    # +QGPSLOC's <UTC> and <date>
        self.sent = []                  # (number, text) of every message sent, whole
        self.parts = {}                 # (number, ref) -> {seq: text}
        self.mr = 0
        self.ref = 40
        self.calls = []
        self.slow = 0.0
        self.drop = 0
        self.fragment = False
        self.fuzz = None
        self.fuzz_rate = 0
        self.smsfail = 0
        self.auto = None
        self.ncmd = 0
        self.answer_due = 0.0           # a late answer is on its way until then
        self.gen = 0                    # restarts
        self.reset_settings()
        self.sms_ready = True           # (it has been up for a while: only a restart makes the SMS commands wait)
        self.buf = bytearray()
        self.entry = None               # (kind, arg) while a +CMGS body is typed
        # mobile data (modemdata.py; docs/phone.md 10a): the multiplexer once AT+CMUX was taken
        self.mux = None
        self.mux_next = False
        self.cmux_refuse = False
        self.ppp_auth = "chap"
        self.ppp_cred = None
        self.net = modemdata.Net(lambda p: None, self.log)

    # ---- settings a restart loses
    def reset_settings(self):
        self.echo = True
        self.cmee = 0
        self.cmgf = 0
        self.cnmi = [0, 0, 0, 0, 0]
        self.clip = 0
        self.creg = 0
        self.cereg = 0
        self.cscs = "GSM"
        self.mute = 0
        self.cfun = 1
        self.cops_fmt = 0
        self.vend = dict(self.p["vendor"])
        self.ccwa = 0
        self.dsci = 0
        self.qind = {"all": 1, "csq": 0, "smsfull": 0, "ring": 1, "smsincoming": 1, "act": 0, "ccinfo": 0}
        self.qsclk = 0
        self.sms_ready = not self.p.get("sms_gate", False)
        self.live_ims = self.nvm["ims"]
        self.live_mbn = self.nvm["mbn"]

    # ---- time
    def at(self, delay, fn):
        self.seq += 1
        heapq.heappush(self.q, (self.now + delay, self.seq, fn))

    def advance(self, now):
        """Run what is due up to `now` (seconds)."""
        while self.q and self.q[0][0] <= now:
            due, _, fn = heapq.heappop(self.q)
            self.now = max(self.now, due)
            fn()
        self.now = max(self.now, now)

    def next_due(self):
        return self.q[0][0] if self.q else None

    # ---- output
    def log(self, line):
        self.events.append(line)
        if self.logf:
            self.logf.write(line + "\n")
            self.logf.flush()

    def raw(self, data):
        if not self.powered or self.hung or self.booting:
            return
        if self.mux is not None:
            self.mux.at_out(data)       # in a frame of channel 1
        elif self.fragment:
            for i in range(len(data)):
                self.send_raw(data[i:i + 1])
        else:
            self.send_raw(data)

    def line(self, text):
        self.raw(b"\r\n" + text.encode("latin-1", "replace") + b"\r\n")

    def urc(self, text):
        """An unsolicited line: now (they come between the lines of an answer, never inside one)."""
        if self.profile_name == "quectel" and self.nvm["urcport"] not in ("uart1", "all"):
            return                      # its manual 2.25, 2.26 note 1: they go to the USB AT port until told otherwise
        self.line(text)

    def asleep(self):
        """Quectel's manual 13.5: low power mode on and DTR high: the UART takes nothing."""
        return self.qsclk == 1 and not self.dtr

    def noise(self):
        if self.fuzz is None or self.fuzz.randrange(1000) >= self.fuzz_rate:
            return
        k = self.fuzz.randrange(4)
        if k == 0:
            self.line(self.fuzz.choice(NOISE_URCS))
        elif k == 1:
            self.raw(bytes(self.fuzz.choice(b"~#$%&*!?^0123456789\x00\xff\x80") for _ in range(self.fuzz.randrange(1, 12))))
        elif k == 2:
            self.raw(b"\r\n")
        else:
            self.line("+CREG: %d" % self.stat) if self.creg else self.line("+CGEV: ME PDN ACT 1")

    def answer(self, lines, final="OK"):
        """The information lines and the final result of a command."""
        for ln in lines:
            self.noise()
            self.line(ln)
        self.noise()
        if final is not None:
            self.line(final)
        self.noise()

    def err(self, cme=None, cms=None):
        if cms is not None:
            return "+CMS ERROR: %d" % cms if self.cmee else "ERROR"
        if cme is not None and self.cmee:
            return "+CME ERROR: %d" % cme
        return "ERROR"

    # ---- input from the phone side
    def feed(self, data):
        if not self.powered or self.hung or self.booting:
            return
        if self.asleep():
            self.log("asleep: %d bytes not taken" % len(data))
            return
        if self.mux is not None:
            self.mux.feed(data)         # frames: channel 1's bytes come back to feed_at
            return
        self.feed_at(data)

    def feed_at(self, data):
        for b in data:
            if self.entry is not None:
                if self.echo:
                    self.raw(bytes([b]))
                if b == 0x1A:
                    kind, arg = self.entry
                    self.entry = None
                    body = bytes(self.buf)
                    self.buf = bytearray()
                    self.later(lambda k=kind, a=arg, bd=body: self.sms_body(k, a, bd))
                elif b == 0x1B:
                    self.entry = None
                    self.buf = bytearray()
                    self.answer([], "OK")
                else:
                    self.buf.append(b)
                continue
            if self.echo:
                self.raw(bytes([b]))
            if b == 13:
                ln = self.buf.decode("latin-1").strip()
                self.buf = bytearray()
                if ln:
                    self.later(lambda x=ln: self.command_line(x))
            elif b == 10:
                pass
            elif b == 8:
                del self.buf[-1:]
            else:
                self.buf.append(b)
                if len(self.buf) > 600:
                    self.buf = bytearray()

    def later(self, fn):
        """A command is worked on `slow` after it came (and in the order they came)."""
        if self.slow or self.answer_due > self.now:
            self.answer_due = max(self.answer_due, self.now + self.slow)
            g = self.gen
            self.at(self.answer_due - self.now, lambda: fn() if g == self.gen else None)     # (a restart forgets it)
        else:
            fn()

    def command_line(self, ln):
        self.ncmd += 1
        self.log("cmd " + ln)
        if self.drop > 0:
            self.drop -= 1
            return
        u = ln.upper()
        if not u.startswith("AT"):
            self.answer([], "ERROR")
            return
        rest = ln[2:]
        lines = []
        final = "OK"
        while rest:
            if rest[0] == ";":
                rest = rest[1:]
                continue
            if rest[0] in "+*^$":
                j = rest.find(";")
                # a string may hold a ';'
                k, inq = 0, False
                j = len(rest)
                while k < len(rest):
                    if rest[k] == '"':
                        inq = not inq
                    elif rest[k] == ";" and not inq:
                        j = k
                        break
                    k += 1
                cmd, rest = rest[:j], rest[j + 1:]
                r = self.extended(cmd, lines)
            elif rest[0].upper() == "D":
                r = self.dial(rest[1:])
                rest = ""
            else:
                j = 1
                if rest[0] == "&" and len(rest) > 1:
                    j = 2
                while j < len(rest) and rest[j].isdigit():
                    j += 1
                cmd, rest = rest[:j], rest[j:]
                r = self.basic(cmd.upper(), lines)
            if r == "PROMPT":
                return
            if r == "SILENT":
                return
            if r is not None:
                final = r
                break
        self.answer(lines, final)
        if self.mux_next:
            # the OK to AT+CMUX went out as it is; from here on the line carries frames
            self.mux_next = False
            if final == "OK":
                self.mux = modemdata.Mux(self)
                self.mux.poll()
                self.log("cmux on")

    def basic(self, c, lines):
        n = int(c[1:]) if c[1:].isdigit() else 0
        if c[0] == "E":
            self.echo = n != 0
        elif c[0] in "VQXSL M":
            pass
        elif c[0] == "Z" or c[:2] == "&F":
            self.reset_settings()
        elif c[0] == "&":
            pass
        elif c[0] == "I":
            lines += self.p["ati"]
        elif c[0] == "A":
            return self.answer_call()
        elif c[0] == "H":
            self.hangup_all("hangup")
        else:
            return "ERROR"
        return None

    def split(self, s):
        out, cur, inq = [], "", False
        for ch in s:
            if ch == '"':
                inq = not inq
                cur += ch
            elif ch == "," and not inq:
                out.append(cur)
                cur = ""
            else:
                cur += ch
        out.append(cur)
        return [x.strip() for x in out]

    def extended(self, cmd, lines):
        name, op, arg = cmd, "", ""
        for i, ch in enumerate(cmd):
            if ch in "=?":
                name, op, arg = cmd[:i], cmd[i:i + 1], cmd[i + 1:]
                if op == "=" and arg == "?":
                    op, arg = "=?", ""
                break
        name = name.upper()
        a = self.split(arg) if arg else []

        def num(i, d=0):
            try:
                return int(a[i])
            except (IndexError, ValueError):
                return d

        def s(i):
            return a[i].strip('"') if i < len(a) else ""
        if op == "=?":
            lines.append("%s: (0-1)" % name)
            return None
        if name in ("+CPMS", "+CNMI", "+CMGL", "+CMGR", "+CMGD", "+CMGS") and not self.sms_ready:
            return self.err(cms=314)    # the SIM's messages are not ready yet (until SMS DONE): a guess at what the module says
        if name == "+CMUX":
            # TS 27.007 5.7: mode 0 (basic) only, as the EC21 says of itself (docs/phone.md 10a)
            if op != "=" or self.cmux_refuse or self.mux is not None or (a and a[0].strip() != "0"):
                return self.err(cme=3)
            self.mux_next = True
        elif name == "+CMEE":
            if op == "=":
                self.cmee = num(0)
            else:
                lines.append("+CMEE: %d" % self.cmee)
        elif name in ("+CGMI", "+GMI"):
            lines.append(self.p["ati"][0].replace("Manufacturer: ", ""))
        elif name in ("+CGMM", "+GMM"):
            lines.append(self.p["ati"][1].replace("Model: ", ""))
        elif name in ("+CGMR", "+GMR"):
            lines.append(self.p["ati"][2])
        elif name in ("+CGSN", "+GSN"):
            lines.append("867584030000000")
        elif name == "+CIMI":
            if self.sim != "ready":
                return self.err(cme=10 if self.sim == "absent" else 11)
            lines.append("310260000000000")
        elif name == "+CNUM":
            if self.sim == "ready":
                lines.append('+CNUM: "","+15550001111",145')
        elif name == "+CPIN":
            if op == "?":
                if self.sim == "absent":
                    return self.err(cme=10)
                lines.append("+CPIN: READY" if self.sim == "ready" else "+CPIN: SIM PIN")
            else:
                if self.sim == "pin" and s(0) == self.pin:
                    self.sim = "ready"
                    self.set_reg(1)
                elif self.sim == "pin":
                    return self.err(cme=16)
        elif name == "+CSQ":
            lines.append("+CSQ: %d,99" % (self.csq if self.stat in (1, 5) else 99))
        elif name in ("+CREG", "+CEREG", "+CGREG"):
            attr = name[1:].lower()
            if op == "=":
                setattr(self, attr, num(0))
            else:
                lines.append("%s: %d,%d" % (name, getattr(self, attr, 0), self.cs() if name == "+CREG" else self.stat))
        elif name == "+COPS":
            if op == "=":
                if num(0) == 3:
                    self.cops_fmt = num(1)
            elif self.stat in (1, 5):
                lines.append('+COPS: 0,%d,"%s",%d' % (self.cops_fmt, self.operator if self.cops_fmt != 2 else "310260", self.act))
            else:
                lines.append("+COPS: 0")
        elif name == "+CLIP":
            if op == "=":
                self.clip = num(0)
            else:
                lines.append("+CLIP: %d,1" % self.clip)
        elif name == "+CHUP":
            self.hangup_all("hangup")
        elif name == "+CLCC":
            if op == "":
                if self.pscall():
                    lines.append('+CLCC: 1,0,0,1,0,"",128')     # Quectel's manual 7.16: "PS call in LTE mode"
                for c in self.calls:
                    lines.append('+CLCC: %d,%d,%d,0,0,"%s",%d' % (c.idx, c.dir, c.stat, c.number, 145 if c.number.startswith("+") else 129))
        elif name == "+VTS":
            if self.profile_name == "quectel" and not (arg.startswith('"') and arg.endswith('"')):
                return self.err(cme=3)  # its manual 12.4: "The string should be enclosed in quotation marks"
            self.log("dtmf " + arg.strip('"'))
        elif name == "+CCWA":
            if op == "=":
                self.ccwa = num(0)      # (the network is asked nothing unless a mode is given)
            else:
                lines.append("+CCWA: %d" % self.ccwa)
        elif name == "+CHLD":
            r = self.chld(arg.strip())
            if r is not None:
                return r
        elif name == "+CMUT":
            if op == "=":
                self.mute = num(0)
                self.log("mute %d" % self.mute)
            else:
                lines.append("+CMUT: %d" % self.mute)
        elif name == "+CMGF":
            if op == "=":
                self.cmgf = num(0)
            else:
                lines.append("+CMGF: %d" % self.cmgf)
        elif name == "+CSCS":
            if op == "=":
                self.cscs = s(0)
            else:
                lines.append('+CSCS: "%s"' % self.cscs)
        elif name == "+CNMI":
            if op == "=":
                for i in range(5):
                    if i < len(a) and a[i] != "":
                        self.cnmi[i] = num(i)
            else:
                lines.append("+CNMI: %d,%d,%d,%d,%d" % tuple(self.cnmi))
        elif name == "+CPMS":
            n, cap = len(self.store), self.store_cap
            mem = "ME" if self.profile_name == "quectel" else "SM"
            lines.append('+CPMS: "%s",%d,%d,"%s",%d,%d,"%s",%d,%d' % (mem, n, cap, mem, n, cap, mem, n, cap) if op == "?" else "+CPMS: %d,%d,%d,%d,%d,%d" % (n, cap, n, cap, n, cap))
        elif name in ("+CSCA", "+CSMS", "+CSMP", "+CGDCONT", "+CGATT", "+CTZU", "+CTZR", "+CVHU", "+CRC", "+CGEREP", "+CSDH", "+CNMA", "+IPR", "+IFC"):
            if op == "?":
                lines.append('%s: %s' % (name, '"+12063130004",145' if name == "+CSCA" else "0"))
        elif name == "+CMGS":
            if self.sim != "ready":
                return self.err(cms=310)
            self.entry = ("pdu", num(0)) if self.cmgf == 0 else ("text", s(0))
            self.raw(b"\r\n> ")
            return "PROMPT"
        elif name == "+CMGL":
            want = arg.strip('"').upper()
            for i in sorted(self.store):
                st, pdu = self.store[i]
                if want in ("4", "ALL", "") or (want in ("0", "REC UNREAD") and st == 0) or (want in ("1", "REC READ") and st == 1):
                    lines += self.fmt_stored("+CMGL", i, st, pdu)
                    if st == 0:
                        self.store[i][0] = 1
        elif name == "+CMGR":
            i = num(0, -1)
            if i not in self.store:
                return self.err(cms=321)
            st, pdu = self.store[i]
            lines += self.fmt_stored("+CMGR", None, st, pdu)
            self.store[i][0] = 1
        elif name == "+CMGD":
            i, flag = num(0, -1), num(1, 0)
            if flag == 4:
                self.store.clear()
            elif flag in (1, 2, 3):
                for k in [k for k, v in self.store.items() if v[0] == 1]:
                    del self.store[k]
            elif i in self.store:
                del self.store[i]
            else:
                return self.err(cms=321)
            self.log("cmgd %d %d" % (i, flag))
            self.full_said = False
        elif name == "+CUSD":
            if op == "=" and len(a) > 1:
                code = s(1)
                self.log("ussd " + code)
                self.at(0.3, lambda: self.urc('+CUSD: 0,"Balance: 12.34 (%s)",15' % code))
        elif name == "+CCLK":
            if op == "?":
                t = self.fixed_clock + datetime.timedelta(seconds=int(self.now))
                lines.append('+CCLK: "%s%+03d"' % (t.strftime("%y/%m/%d,%H:%M:%S"), self.tz))
        elif name == "+CBC":
            if self.p["cbc"] == "volts":
                lines.append("+CBC: %d.%03dV" % (self.batt[1] // 1000, self.batt[1] % 1000))
            else:
                lines.append("+CBC: 0,%d,%d" % self.batt)
        elif name == "+CFUN":
            if op == "?":
                lines.append("+CFUN: %d" % self.cfun)
            elif num(1) == 1:
                self.at(0.2, self.restart)
            else:
                self.cfun = num(0)
                if self.cfun != 1:
                    self.hangup_all(None)
                    self.set_reg(0)
                elif self.sim == "ready":
                    self.at(0.5, lambda: self.set_reg(1))
        elif name == "+CIREG" and self.profile_name != "generic":
            # TS 27.007 8.71: IMS registration
            if op == "?":
                lines.append("+CIREG: 0,%d" % self.ims)
        elif self.profile_name == "quectel" and (name.startswith("+Q") or name == "^DSCI"):
            r = self.quectel(name, op, a, arg, lines, num, s)
            if r is not None:
                return r
        elif name == "+AUTOCSQ" and self.profile_name == "simcom":
            if op == "=":
                self.vend[name] = arg
            else:
                lines.append("+AUTOCSQ: %s" % self.vend[name])
        elif self.p["poweroff"] == name:
            return self.power_down()
        elif name in self.vend:
            if op == "=":
                self.vend[name] = arg
                self.log("vendor %s=%s" % (name, arg))
            else:
                lines.append("%s: %s" % (name, self.vend[name]))
        else:
            return "ERROR"
        return None

    # ---- calls
    def pscall(self):
        return self.profile_name == "quectel" and self.live_volte() and self.stat in (1, 5)

    def new_idx(self):
        i = 2 if self.pscall() else 1
        while any(c.idx == i for c in self.calls):
            i += 1
        return i

    def call_urc(self, c, stat):
        """Quectel's own reports of a call's change: ^DSCI (its manual 7.23: 1 hold, 2 original, 3
        connect, 4 incoming, 5 waiting, 6 end, 7 alerting) and +QIND: "ccinfo" (4.3; its states are
        +CLCC's, and -1 for a call that ended is NOT in the manual: as other Quectel papers have it)."""
        if self.profile_name != "quectel":
            return
        ty = 145 if c.number.startswith("+") else 129
        if self.dsci:
            self.urc("^DSCI: %d,%d,%d,0,%s,%d,0" % (c.idx, c.dir, stat, c.number, ty))
        if self.qind["ccinfo"]:
            cc = {1: 1, 2: 2, 3: 0, 4: 4, 5: 5, 6: -1, 7: 3}[stat]
            self.urc('+QIND: "ccinfo",%d,%d,%d,0,0,"%s",%d' % (c.idx, c.dir, cc, c.number, ty))

    def main_call(self):
        for c in self.calls:
            if c.stat != 5:
                return c
        return None

    def waiting(self):
        for c in self.calls:
            if c.stat == 5:
                return c
        return None

    def call_drop(self, c, said=True):
        """Call c is over.  The one that waited beside it, if any, now rings as a call does."""
        if c not in self.calls:
            return
        active = c.stat == 0
        self.calls.remove(c)
        if said:
            self.call_urc(c, 6)
        if active and self.p["call_urc"]:
            self.urc("VOICE CALL: END: 000012")
        w = self.waiting()
        if w is not None and self.main_call() is None:
            w.stat = 4
            self.ring_on(w)

    def dial(self, rest):
        number = rest.rstrip(";").strip()
        if not rest.endswith(";"):
            return "NO CARRIER"             # a data call: not here
        if self.sim != "ready":
            return self.err(cme=10)
        if self.stat not in (1, 5):
            return "NO CARRIER"
        if self.calls:
            return self.err(cme=3)
        c = Call(self.new_idx(), 0, 2, number)
        self.calls.append(c)
        self.log("dial " + number)
        self.at(0.01, lambda: self.call_urc(c, 2) if c in self.calls else None)
        if self.auto is not None:
            self.at(self.auto, lambda: self.remote("alerting"))
            self.at(self.auto * 2, lambda: self.remote("answer"))
        return None

    def answer_call(self):
        for c in self.calls:
            if c.dir == 1 and c.stat == 4:
                c.stat = 0
                self.log("answer")
                self.at(0.02, lambda: self.call_urc(c, 3) if c in self.calls else None)
                if self.p["call_urc"]:
                    self.at(0.05, lambda: self.urc("VOICE CALL: BEGIN"))
                return None
        return "NO CARRIER"

    def hangup_all(self, why):
        if self.calls and why:
            self.log(why)
        had = [c for c in self.calls if c.stat == 0]
        gone = list(self.calls)
        self.calls = []
        for c in gone:
            self.call_urc(c, 6)
        if had and self.p["call_urc"]:
            self.urc("VOICE CALL: END: 000012")

    def chld(self, arg):
        """TS 27.007 7.13 as far as a phone that holds no call needs it (Quectel's manual 11.3)."""
        self.log("chld " + arg)
        m, w = self.main_call(), self.waiting()
        if arg == "0":
            if w is None:
                return self.err(cme=3)
            self.call_drop(w)
        elif arg == "1":
            if w is None:
                return self.err(cme=3)
            if m is not None:
                self.calls.remove(m)
                self.call_urc(m, 6)
            w.stat = 0
            self.call_urc(w, 3)
        elif len(arg) == 2 and arg[0] == "1" and arg[1].isdigit():
            c = [x for x in self.calls if x.idx == int(arg[1])]
            if not c:
                return self.err(cme=3)
            self.call_drop(c[0])
        elif arg == "2":
            if w is None:
                return self.err(cme=3)
            if m is not None:
                m.stat = 1
                self.call_urc(m, 1)
            w.stat = 0
            self.call_urc(w, 3)
        else:
            return self.err(cme=3)
        return None

    def ring_on(self, c):
        number = c.number

        def again():
            if c in self.calls and c.stat == 4:
                if self.profile_name != "quectel" or self.qind["ring"]:
                    self.urc("RING")
                if self.clip:
                    self.urc('+CLIP: "%s",%d,"",0,"",0' % (number, 145 if number.startswith("+") else (129 if number else 128)))
                self.at(self.ring_every, again)
        again()

    def ring(self, number):
        if self.stat not in (1, 5) or not self.powered or self.cfun != 1:
            return
        if self.calls:
            # a second call while one is up: it waits (never a third)
            if self.waiting() is not None or self.main_call() is None or self.main_call().stat == 4:
                return
            c = Call(self.new_idx(), 1, 5, number)
            self.calls.append(c)
            if self.ccwa:
                self.urc('+CCWA: "%s",%d,1' % (number, 145 if number.startswith("+") else 129))
            self.call_urc(c, 5)
            return
        c = Call(self.new_idx(), 1, 4, number)
        self.calls.append(c)
        self.call_urc(c, 4)
        self.ring_on(c)

    def remote(self, what):
        if not self.calls:
            return
        if self.now < self.answer_due:
            # a modem says what became of a call after it has answered the
            # command that made it, not before
            self.at(self.answer_due - self.now + 0.001, lambda: self.remote(what))
            return
        if what == "giveup":
            w = self.waiting()
            if w is not None:
                self.call_drop(w)
            return
        c = self.main_call()
        if c is None:
            return
        if what == "alerting" and c.dir == 0 and c.stat == 2:
            c.stat = 3
            self.call_urc(c, 7)
        elif what == "answer" and c.dir == 0 and c.stat in (2, 3):
            c.stat = 0
            self.call_urc(c, 3)
            if self.p["call_urc"]:
                self.urc("VOICE CALL: BEGIN")
        elif what in ("hangup", "busy", "noanswer"):
            self.call_drop(c)
            self.urc({"hangup": "NO CARRIER", "busy": "BUSY", "noanswer": "NO ANSWER"}[what])

    # ---- registration
    def cs(self):
        return self.stat if self.cs_stat is None else self.cs_stat

    def live_volte(self):
        """VoLTE as the module would have it now: the setting and profile of its last start, and the network."""
        on = self.live_ims == 1 or (self.live_ims == 0 and "VoLTE" in MBN[self.live_mbn])
        return bool(on and self.ims)

    def set_reg(self, stat, operator=None):
        if operator:
            self.operator = operator
        if stat == self.stat:
            return
        cs0 = self.cs()
        self.stat = stat
        if stat not in (1, 5) and self.calls:
            gone = list(self.calls)
            self.calls = []
            for c in gone:
                self.call_urc(c, 6)
            self.urc("NO CARRIER")
        if self.creg and self.cs() != cs0:
            self.urc("+CREG: %d" % self.cs())
        if self.cereg:
            self.urc("+CEREG: %d" % stat)

    def set_signal(self, v):
        if v == self.csq:
            return
        self.csq = v
        if self.profile_name == "quectel" and self.qind["csq"]:
            self.urc('+QIND: "csq",%d,99' % v)      # its manual 4.3
        elif self.profile_name == "simcom" and str(self.vend.get("+AUTOCSQ", "0")).startswith("1"):
            self.urc("+CSQ: %d,99" % v)             # SIMCom's manual 3.2.9

    def power_down(self):
        """Quectel's manual 13.1 and 1.8: OK at once, POWERED DOWN when it has left the network."""
        self.log("poweroff")
        self.answer([], "OK")

        def off():
            if self.profile_name == "quectel":
                self.line("POWERED DOWN")
            self.powered = False
            self.calls = []
        self.at(0.5, off)
        return "SILENT"

    def quectel(self, name, op, a, arg, lines, num, s):
        """Quectel's own commands, by its AT commands manual V2.0 (sections named) and QCFG manual V1.0."""
        if name == "+QURCCFG":                      # 2.25
            if s(0).lower() != "urcport":
                return self.err(cme=3)
            if len(a) == 1:
                lines.append('+QURCCFG: "urcport","%s"' % self.nvm["urcport"])
            elif s(1) in ("usbat", "usbmodem", "uart1", "uart2", "all"):
                self.nvm["urcport"] = s(1)
            else:
                return self.err(cme=3)
        elif name == "+QINDCFG":                    # 4.3
            k = s(0).lower()
            if k not in self.qind:
                return self.err(cme=3)
            if len(a) == 1:
                lines.append('+QINDCFG: "%s",%d' % (k, self.qind[k]))
            else:
                self.qind[k] = num(1)
        elif name == "+QGPS":                       # its GNSS application note V1.3, 2.4: not kept over a restart
            if op == "?":
                lines.append("+QGPS: %d" % self.gnss)
            elif op == "=?":
                lines.append("+QGPS: (1-4),(1-255),(0-1000),(0-1000),(1-65535)")
            elif not (1 <= num(0, 0) <= 4):
                return self.err(cme=501)
            elif self.gnss:
                return self.err(cme=504)    # chapter 4: session is ongoing
            else:
                self.gnss = 1
                self.log("gnss 1")
        elif name == "+QGPSEND":                    # 2.5
            if not self.gnss:
                return self.err(cme=505)    # session not active
            self.gnss = 0
            self.log("gnss 0")
        elif name == "+QGPSLOC":                    # 2.6
            if op == "=?":
                lines.append("+QGPSLOC: <UTC>,<latitude>,<longitude>,<HDOP>,<altitude>,<fix>,<COG>,<spkm>,<spkn>,<date>,<nsat>")
            elif not self.gnss:
                return self.err(cme=505)
            elif self.gnss_raw is not None:
                lines.append("+QGPSLOC: " + self.gnss_raw)
            elif self.gnss_fix is None:
                return self.err(cme=516)    # not fixed now
            else:
                lat, lon, alt = self.gnss_fix
                mode = num(0, 0)
                if mode == 2:
                    la, lo = "%.5f" % lat, "%.5f" % lon
                else:
                    def dm(v, w, pos, neg, digits):
                        d = int(abs(v))
                        m = (abs(v) - d) * 60
                        return ("%0*d" % (w, d)) + ("%0*.*f" % (digits + 3, digits, m)) + ("," if mode == 1 else "") + (pos if v >= 0 else neg)
                    la, lo = dm(lat, 2, "N", "S", 4 if mode == 0 else 6), dm(lon, 3, "E", "W", 4 if mode == 0 else 6)
                lines.append("+QGPSLOC: %s,%s,%s,0.6,%.1f,3,162.57,17.6,9.5,%s,07" % (self.gnss_utc[0], la, lo, alt, self.gnss_utc[1]))
        elif name == "+QGPSCFG":                    # 2.2.1 (the one item phone.md names)
            if s(0).lower() != "outport":
                return self.err(cme=501)
            if len(a) == 1:
                lines.append('+QGPSCFG: "outport","%s"' % self.nvm.get("gpsoutport", "usbnmea"))
            elif s(1) in ("none", "usbnmea", "uartdebug"):
                self.nvm["gpsoutport"] = s(1)
            else:
                return self.err(cme=501)
        elif name == "^DSCI":                       # 7.23
            if op == "=":
                self.dsci = num(0)
            else:
                lines.append("^DSCI: %d" % self.dsci)
        elif name == "+QMBNCFG":                    # 4.4
            k = s(0).lower()
            if k == "list":
                for i, n in enumerate(MBN):
                    lines.append('+QMBNCFG: "List",%d,%d,%d,"%s",0x0501081F,201901141' % (i, self.nvm["mbn"] == i, self.live_mbn == i, n))
            elif k == "select" and s(1) in MBN:
                self.nvm["mbn"] = MBN.index(s(1))
            elif k == "deactivate":
                self.nvm["mbn"] = 0
            elif k == "autosel":
                if len(a) == 1:
                    lines.append('+QMBNCFG: "AutoSel",%d' % self.nvm["autosel"])
                else:
                    self.nvm["autosel"] = num(1)
            else:
                return self.err(cme=3)
            self.log("mbn " + arg)
        elif name == "+QCFG":                       # the QCFG manual
            k = s(0).lower()
            if k == "ims":                          # its 7.6: +QCFG: "ims",<ims_conf>,<volte_cap>; in force after a restart
                if len(a) == 1:
                    lines.append('+QCFG: "ims",%d,%d' % (self.nvm["ims"], self.live_volte() and self.stat in (1, 5)))
                elif num(1) in (0, 1, 2):
                    self.nvm["ims"] = num(1)
                    self.log("ims %d" % num(1))
                else:
                    return self.err(cme=3)
            elif k in ("urc/ri/ring", "urc/ri/smsincoming", "urc/ri/other", "risignaltype", "urc/delay", "apready", "urc/cache", "usbnet", "usbcfg", "nwscanmode", "volte_disable", "pcmclk"):
                d = {"urc/ri/ring": '"pulse",120,1000,5000,"off",1', "urc/ri/smsincoming": '"pulse",120,1', "urc/ri/other": '"pulse",120,1', "risignaltype": '"respective"',
                     "urc/delay": "0", "apready": "0,0,500"}
                if len(a) == 1:
                    lines.append('+QCFG: "%s",%s' % (k, self.nvm["qcfg"].get(k, d.get(k, "0"))))
                else:
                    self.nvm["qcfg"][k] = arg.split(",", 1)[1]
            else:
                return self.err(cme=3)
        elif name == "+QLTS":                       # 6.8
            if not self.nitz or self.stat not in (1, 5):
                lines.append('+QLTS: ""')
            else:
                mode = num(0) if op == "=" else 0
                t = self.fixed_clock + datetime.timedelta(seconds=int(self.now) if mode else 0)     # local, as +CCLK
                if mode != 2:
                    t -= datetime.timedelta(minutes=15 * self.tz)       # mode 0 and 1: GMT
                lines.append('+QLTS: "%s%+03d,0"' % (t.strftime("%Y/%m/%d,%H:%M:%S"), self.tz))
        elif name == "+QDAI":                       # 12.7: in force after a restart
            if op == "?":
                lines.append("+QDAI: %s" % self.nvm["qdai"])
            elif self.qdai_locked:                  # its note 7: "Project software versions with R07 ... you cannot configure"
                return self.err(cme=3)
            else:
                self.nvm["qdai_next"] = arg
                self.log("qdai " + arg)
        elif name == "+QSCLK":                      # 13.5
            if op == "=":
                self.qsclk = num(0)
                self.log("qsclk %d" % self.qsclk)
            else:
                lines.append("+QSCLK: %d" % self.qsclk)
        elif name == "+QSIMSTAT":                   # 5.11
            if op == "=":
                self.nvm["qsimstat"] = num(0)
            else:
                lines.append("+QSIMSTAT: %d,%d" % (self.nvm["qsimstat"], self.sim != "absent"))
        elif name == "+QPOWD":                     # 13.1
            return self.power_down()
        elif name == "+QGMR":
            lines.append("EG25GGBR07A08M2G_30.202.30.202")
        elif name == "+QCCID":                      # 5.7
            if self.sim == "absent":
                return self.err(cme=10)
            lines.append("+QCCID: 8901260000000000000F")
        elif name == "+QNWINFO":                    # 6.9
            lines.append('+QNWINFO: "FDD LTE","310260","LTE BAND 2",1123' if self.stat in (1, 5) else "+QNWINFO: No Service")
        elif name == "+QSPN":
            lines.append('+QSPN: "%s","%s","",0,"310260"' % (self.operator, self.operator))
        elif name == "+QINISTAT":
            lines.append("+QINISTAT: %d" % (7 if self.sms_ready else 1))
        elif name == "+QPCMV":
            if op == "?":
                lines.append("%s: 0" % name)
        elif name in self.vend:
            if op == "=":
                self.vend[name] = arg
                self.log("vendor %s=%s" % (name, arg))
            else:
                lines.append("%s: %s" % (name, self.vend[name]))
        else:
            return self.err(cme=3)
        return None

    # The module drives the PCM clock and sync (master: AT+QDAI's second
    # field 0) while a call is connected.  (Whether the real one clocks
    # between calls too is not in the manuals: docs/phone.md 13.)
    def pcm_clock(self):
        f = self.nvm["qdai"].split(",")
        return self.powered and len(f) > 1 and f[1] == "0" and any(c.stat == 0 for c in self.calls)

    def restart(self):
        self.log("restart")
        if "qdai_next" in self.nvm:
            self.nvm["qdai"] = self.nvm.pop("qdai_next")
        self.gen += 1
        g = self.gen
        self.answer_due = 0.0
        self.calls = []
        self.entry = None
        self.buf = bytearray()
        if self.mux is not None:
            self.mux.leave()            # a restart ends the multiplexer: the line is plain again
        self.mux = None
        self.reset_settings()
        self.powered = True
        self.full_said = False
        self.gnss = 0
        boot = self.p.get("boot", 0.0)

        def say(b):
            if g != self.gen or not self.powered:
                return
            if b == "+CPIN: READY" and self.sim != "ready":
                if self.sim == "absent" and self.profile_name == "quectel":
                    self.urc("+CPIN: NOT INSERTED")
                return
            if "SMS DONE" in b:
                if self.sim != "ready":
                    return
                self.sms_ready = True
            self.urc(b)

        def up():
            if g != self.gen:
                return
            self.booting = False
            for b in self.p["banner"]:
                if isinstance(b, tuple):
                    self.at(b[0], lambda x=b[1]: say(x))
                else:
                    say(b)
        if boot:
            self.booting = True
            self.at(boot, up)
        else:
            up()

    # ---- the lines beside RX and TX (Link, --lines)
    def line_change(self, c):
        if c == "R":
            self.log("line reset")
            if self.supplied:
                self.hung = False
                self.restart()
        elif c in "Pp":
            self.log("line power %d" % (c == "P"))
            self.supplied = c == "P"
            if self.supplied:
                self.hung = False
                self.restart()
            else:
                self.powered = False
                self.calls = []
        elif c in "Dd":
            self.dtr = c == "D"
            self.log("line dtr %d" % self.dtr)

    # ---- SMS
    def fmt_stored(self, name, idx, st, pdu):
        pre = "%s: " % name + ("%d," % idx if idx is not None else "")
        if self.cmgf == 0:      # one piece: nothing comes between the line and its PDU
            return ["%s%d,,%d\r\n%s" % (pre, st, len(pdu) - pdu[0] - 1, pdu.hex().upper())]
        d = smspdu.decode_deliver(pdu)
        t = datetime.datetime.fromtimestamp(d["time"] + d["zone"] * 900, datetime.timezone.utc)
        text = d["text"]
        if d["alphabet"] == "ucs2" or self.cscs == "UCS2":
            text = text.encode("utf-16-be").hex().upper()
        return ['%s"%s","%s",,"%s%+03d"\r\n%s' % (pre, "REC READ" if st else "REC UNREAD", d["sender"], t.strftime("%y/%m/%d,%H:%M:%S"), d["zone"], text)]

    def sms_body(self, kind, arg, body):
        if self.smsfail > 0:
            self.smsfail -= 1
            self.answer([], self.err(cms=500))
            return
        if self.stat not in (1, 5):
            self.answer([], self.err(cms=331))
            return
        try:
            if kind == "pdu":
                pdu = bytes.fromhex(body.decode("ascii").strip())
                d = smspdu.decode_submit(pdu)
                if d["tpdu_len"] != arg or d["mti"] != 1:
                    raise ValueError("length %d, +CMGS said %d" % (d["tpdu_len"], arg))
                number, text, concat = d["dest"], d["text"], d["concat"]
            else:
                number, concat = arg, None
                text = body.decode("latin-1")
                if self.cscs == "UCS2":
                    text = bytes.fromhex(text).decode("utf-16-be")
                    number = bytes.fromhex(number).decode("utf-16-be")
        except Exception as e:      # a PDU that does not parse
            self.log("badpdu %s (%s)" % (body.decode("latin-1"), e))
            self.answer([], self.err(cms=304))
            return
        self.mr = (self.mr + 1) & 255
        self.log("sentpart %s %s %s" % (number, "%d/%d/%d" % concat if concat else "-", esc(text)))
        if concat:
            k = (number, concat[0])
            self.parts.setdefault(k, {})[concat[2]] = text
            if len(self.parts[k]) == concat[1]:
                whole = "".join(self.parts[k][i] for i in sorted(self.parts[k]))
                del self.parts[k]
                self.sent.append((number, whole))
                self.log("sent %s %s" % (number, esc(whole)))
        else:
            self.sent.append((number, text))
            self.log("sent %s %s" % (number, esc(text)))
        self.answer(["+CMGS: %d" % self.mr], "OK")

    def deliver(self, pdu):
        """A message arrives: stored and announced, or handed over, as +CNMI says."""
        if not self.powered or self.stat not in (1, 5):
            self.at(1.0, lambda: self.deliver(pdu))     # the network keeps it
            return
        mt = self.cnmi[1]
        if mt == 2:
            if self.cmgf == 0:
                self.raw(("\r\n+CMT: ,%d\r\n%s\r\n" % (len(pdu) - pdu[0] - 1, pdu.hex().upper())).encode())
            else:
                ls = self.fmt_stored("+CMT", None, 0, pdu)
                self.raw(("\r\n" + ls[0].replace('"REC UNREAD",', "") + "\r\n").encode("latin-1", "replace"))
            return
        if len(self.store) >= self.store_cap:
            # no room: the network keeps it and tries again (Quectel says so once: its manual 4.3)
            if not self.full_said:
                self.full_said = True
                if self.profile_name == "quectel" and self.qind["smsfull"]:
                    self.urc('+QIND: "smsfull","ME"')
            self.at(1.0, lambda: self.deliver(pdu))
            return
        i = 0
        while i in self.store:
            i += 1
        self.store[i] = [0, pdu]
        if mt == 1 and (self.profile_name != "quectel" or self.qind["smsincoming"]):
            self.urc('+CMTI: "%s",%d' % ("ME" if self.profile_name == "quectel" else "SM", i))

    def incoming_sms(self, sender, text, order=None, ref16=False):
        self.ref = (self.ref + 1) & 255
        t = self.fixed_clock + datetime.timedelta(seconds=int(self.now))
        pdus = smspdu.encode_deliver(sender, text, when=t, tz_quarters=self.tz, smsc="+12063130004", ref=self.ref, ref16=ref16)
        idx = order or list(range(1, len(pdus) + 1))
        for k, n in enumerate(idx):
            if 1 <= n <= len(pdus):
                self.at(0.05 * k, lambda p=pdus[n - 1]: self.deliver(p))
        return len(pdus)

    # ---- the script
    def command(self, line):
        w = line.strip().split(" ", 1)
        if not w or not w[0]:
            return
        c, rest = w[0], (w[1] if len(w) > 1 else "")
        if c == "ring":
            self.ring(rest.strip())
        elif c == "remote":
            self.remote(rest.strip())
        elif c == "auto":
            self.auto = None if rest.strip() == "off" else int(rest) / 1000.0
        elif c == "sms":
            n, _, t = rest.partition(" ")
            self.incoming_sms(n, unesc(t))
        elif c == "smsparts":
            o, _, r2 = rest.partition(" ")
            n, _, t = r2.partition(" ")
            self.incoming_sms(n, unesc(t), [int(x) for x in o.split(",")])
        elif c == "smsraw":
            self.deliver(bytes.fromhex(rest.strip()))
        elif c == "urc":
            self.urc(rest)
        elif c == "garbage":
            self.raw(bytes.fromhex(rest.strip()))
        elif c == "gps":
            # gps fix LAT LON ALT | gps nofix | gps raw LINE (what +QGPSLOC then says, as it is)
            w2 = rest.split()
            self.gnss_raw = None
            if w2 and w2[0] == "raw":
                self.gnss_raw = rest.split(" ", 1)[1] if " " in rest else ""
            elif w2 and w2[0] == "fix":
                self.gnss_fix = (float(w2[1]), float(w2[2]), float(w2[3]))
            else:
                self.gnss_fix = None
        elif c == "reset":
            self.hung = False
            self.restart()
        elif c == "hang":
            self.hung = True
        elif c == "off":
            self.powered = False
            self.calls = []
        elif c == "on":
            self.restart()
        elif c == "sim":
            was = self.sim
            self.sim = rest.strip()
            if self.profile_name == "quectel" and self.nvm["qsimstat"] and (was == "absent") != (self.sim == "absent"):
                self.urc("+QSIMSTAT: 1,%d" % (self.sim != "absent"))       # its manual 5.11, with the +CPIN line of its example
                self.urc("+CPIN: READY" if self.sim == "ready" else "+CPIN: NOT READY")
            if self.sim != "ready":
                self.set_reg(0)
            else:
                self.set_reg(1)
        elif c == "csreg":
            cs0 = self.cs()
            self.cs_stat = None if rest.strip() == "same" else int(rest)
            if self.creg and self.cs() != cs0:
                self.urc("+CREG: %d" % self.cs())
        elif c == "nitz":
            self.nitz = rest.strip() == "on"
        elif c == "storecap":
            self.store_cap = int(rest)
        elif c == "reg":
            a = rest.split(" ", 1)
            self.set_reg(int(a[0]), a[1] if len(a) > 1 else None)
        elif c == "signal":
            self.set_signal(int(rest))
        elif c == "battery":
            a = rest.split()
            self.batt = (int(a[0]), int(a[1]))
        elif c == "slow":
            self.slow = int(rest) / 1000.0
        elif c == "drop":
            self.drop = int(rest)
        elif c == "fragment":
            self.fragment = rest.strip() == "on"
        elif c == "fuzz":
            a = rest.split()
            self.fuzz = random.Random(int(a[0])) if a and a[0] != "off" else None
            self.fuzz_rate = int(a[1]) if len(a) > 1 else 300
        elif c == "smsfail":
            self.smsfail = int(rest)
        elif c == "ims":
            self.ims = int(rest)
        elif c == "qdai":
            self.qdai_locked = rest.strip() == "lock"
        elif c == "ppp":
            a = rest.split()
            if a[:1] == ["auth"]:
                self.ppp_auth = a[1]
            elif a[:1] == ["user"]:
                self.ppp_cred = (a[1].encode(), a[2].encode()) if len(a) > 2 else None
            elif self.mux is not None:
                self.mux.command(["ppp"] + a)
        elif c == "cmux":
            self.cmux_refuse = rest.strip() == "refuse"
        elif c == "net":
            # net name NAME A.B.C.D: a DNS answer; net tcp A.B.C.D PORT HOSTPORT: a TCP
            # address carried to 127.0.0.1:HOSTPORT of this PC
            a = rest.split()
            if a[0] == "name":
                self.net.names[a[1].lower()] = a[2]
            elif a[0] == "tcp":
                self.net.tcp[(socket.inet_aton(a[1]), int(a[2]))] = ("127.0.0.1", int(a[3]))
        elif c == "profile":
            self.profile_name = rest.strip()
            self.p = PROFILES[self.profile_name]
            self.vend = dict(self.p["vendor"])
        else:
            raise ValueError("modem: unknown scenario command: " + line)


class Link:
    """A Modem on a Unix socket, in real time, in a thread of its own."""
    def __init__(self, path, listen=True, profile="generic", log=None, ring_every=3.0, lines=False):
        self.path = path
        self.lines = lines
        self.esc = False                # the last byte was 0xFF (--lines)
        self.pcm = False                # the PCM clock as last said (--lines)
        self.lock = threading.RLock()
        self.conn = None
        self.srv = None
        self.stopped = False
        self.t0 = time.monotonic()
        self.modem = Modem(self._send, profile, log, ring_every)
        self.wake_r, self.wake_w = os.pipe()
        if listen:
            if os.path.exists(path):
                os.unlink(path)
            self.srv = socket.socket(socket.AF_UNIX)
            self.srv.bind(path)
            self.srv.listen(1)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _send(self, data):
        if self.conn is not None:
            try:
                self.conn.sendall(data)
            except OSError:
                pass

    def command(self, line):
        with self.lock:
            self.modem.advance(time.monotonic() - self.t0)
            self.modem.command(line)
        os.write(self.wake_w, b"x")

    def events(self):
        with self.lock:
            return list(self.modem.events)

    def wait_event(self, pred, timeout=30.0):
        """The first logged line pred(line) is true for, or None."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for e in self.events():
                if pred(e):
                    return e
            time.sleep(0.05)
        return None

    def stop(self):
        self.stopped = True
        os.write(self.wake_w, b"x")
        self.thread.join(3)

    def _run(self):
        while not self.stopped:
            if self.conn is None and self.srv is None:
                try:
                    c = socket.socket(socket.AF_UNIX)
                    c.connect(self.path)
                    self.conn = c
                except OSError:
                    time.sleep(0.1)
                    continue
            with self.lock:
                self.modem.advance(time.monotonic() - self.t0)
                due = self.modem.next_due()
                if self.lines and self.conn is not None and self.modem.pcm_clock() != self.pcm:
                    self.pcm = not self.pcm
                    self._send(b"\xffA" if self.pcm else b"\xffa")
                    self.modem.log("pcm clock %d" % self.pcm)
            to = 0.2 if due is None else max(0.0, min(0.2, due - (time.monotonic() - self.t0)))
            rl = [self.wake_r] + ([self.conn] if self.conn is not None else [self.srv])
            r, _, _ = select.select(rl, [], [], to)
            if self.wake_r in r:
                os.read(self.wake_r, 64)
            if self.srv is not None and self.srv in r and self.conn is None:
                self.conn, _ = self.srv.accept()
            elif self.conn is not None and self.conn in r:
                try:
                    data = self.conn.recv(4096)
                except OSError:
                    data = b""
                if not data:
                    self.conn.close()
                    self.conn = None
                    if self.srv is None:
                        return
                    continue
                with self.lock:
                    self.modem.advance(time.monotonic() - self.t0)
                    if self.lines:
                        data = self._lines(data)
                    if data:
                        self.modem.feed(data)

    def _lines(self, data):
        """Take the line changes (0xFF and a letter) out of the bytes; the rest."""
        out = bytearray()
        for b in data:
            if self.esc:
                self.esc = False
                if out:
                    self.modem.feed(bytes(out))
                out = bytearray()
                self.modem.line_change(chr(b))
            elif b == 0xFF:
                self.esc = True
            else:
                out.append(b)
        return bytes(out)


def main():
    ap = argparse.ArgumentParser(description="an emulated LTE modem on a Unix socket (docs/phone.md)")
    ap.add_argument("--unix", required=True)
    ap.add_argument("--listen", action="store_true", help="listen on the socket (else connect to it)")
    ap.add_argument("--profile", default="generic", choices=sorted(PROFILES))
    ap.add_argument("--ctl", help="a FIFO of scenario commands")
    ap.add_argument("--log")
    ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--ring-every", type=float, default=3.0)
    ap.add_argument("--lines", action="store_true", help="0xFF and a letter on the wire are the reset line, the supply and DTR")
    a = ap.parse_args()
    log = open(a.log, "w") if a.log else None
    link = Link(a.unix, a.listen, a.profile, log, a.ring_every, a.lines)

    def take(f):
        for ln in f:
            ln = ln.rstrip("\n")
            if ln == "quit":
                return True
            try:
                link.command(ln)
            except Exception as e:      # a bad line in the script: said, not fatal
                print("modem: %s" % e, file=sys.stderr, flush=True)
        return False
    if a.ctl:
        if not os.path.exists(a.ctl):
            os.mkfifo(a.ctl)
        while True:
            with open(a.ctl) as f:      # until every writer has closed it; then again
                if take(f):
                    break
    elif a.stdin or sys.stdin.isatty():
        take(sys.stdin)
    else:
        while link.thread.is_alive():
            time.sleep(0.5)
    link.stop()


if __name__ == "__main__":
    main()
