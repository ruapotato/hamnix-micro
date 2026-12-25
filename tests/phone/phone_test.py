#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""phone_test.py BUILD_DIR MACHINE

phoned in the system (docs/phone.md): the emulated modem (tests/phone/
modem.py) on the board's fourth UART (/dev/eia2), phoned started at the
shell, its files and the tools `phone` and `sms` used as a user uses them.
The modem is the generic one on the M7 board (make test) and Quectel's
EG25-G on the M4 board (make test-m4); PHONE_TEST_PROFILE names another.

  1  the build's card: the files of /phone; the status; messages coming in
     (plain, accents, UCS2, several parts) and going out (sms, a write to
     /phone/sms/send, a long one, one the network refuses); calls made,
     taken, missed, declined; /phone/event; marking and deleting; phoned
     killed and started again (its numbering goes on, a message that
     waited is sent); the modem restarting under it; what it costs
  2  a new emulator with that card: the messages and the call log are there

Exit status 0 if every check passed."""
import json
import os
import re
import shutil
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import runlevel_card as rc  # noqa: E402  (its Run: an emulator with a card and a shell)
from modem import Link  # noqa: E402

B = sys.argv[1]
W = os.path.join(B, "phone")
rc.W = W
BASE, SIZE = 0x20200000, 2 << 20
DEBUG = bool(os.environ.get("PHONE_TEST_DEBUG"))
PROFILE = os.environ.get("PHONE_TEST_PROFILE") or ("generic" if len(sys.argv) < 3 or sys.argv[2] == "mps2-an500" else "quectel")
Q = PROFILE == "quectel"
# /phone/status with nothing going on
STATUS = ["modem ready", "model Quectel, EG25" if Q else "model Emulated Modem, HM-AT1", "sim ready", "reg home", "operator T-Mobile", "signal 4 -73 dBm", "volte yes" if Q else "volte unknown",
          "battery 87 3950 mV", "airplane off", "store ok"] + (["profile Commercial-TMO_VoLTE", "pcm 3,0,0,4,0,0,1,1 next 1,0,0,4,0,0,1,1", "gps off"] if Q else []) + ["unread 0", "missed 0", "data off"]
fails = 0


def check(cond, msg):
    global fails
    print(("[phone] ok: " if cond else "[phone] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def out(o):
    return [l for l in o.split("\n") if l and "hamsh$ " not in l and l != "0 0 0"]


def stop(r, save=None):
    """The emulator stopped where it stands; the card's sectors saved."""
    q = socket.socket(socket.AF_UNIX)
    q.connect(r.sock)
    f = q.makefile("rw")
    f.readline()

    def cmd(c, **a):
        f.write(json.dumps({"execute": c, "arguments": a}) + "\n")
        f.flush()
        while True:
            x = json.loads(f.readline())
            if "return" in x or "error" in x:
                return x
    cmd("qmp_capabilities")
    cmd("stop")
    x = {"return": 0}
    if save:
        x = cmd("pmemsave", val=BASE, size=SIZE, filename=os.path.abspath(save))
    try:
        cmd("quit")
    except Exception:
        pass
    q.close()
    r.tr.proc.wait(timeout=20)
    return "return" in x


def main():
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(W, exist_ok=True)
    sock = os.path.join(W, "modem.sock")
    card1 = os.path.join(W, "card-after-run1.img")
    more = ["-serial", "null", "-serial", "null", "-serial", "unix:" + sock]

    print("[phone] --- run 1", flush=True)
    print("[phone] the modem: %s" % PROFILE, flush=True)
    link = Link(sock, listen=True, profile=PROFILE, ring_every=2.0, log=open(os.path.join(W, "modem.log"), "w"))
    m = link.modem
    r = rc.Run(os.path.join(B, "sd.img"), more)

    def sh(cmd, timeout=90):
        o = out(r.sh(cmd, timeout))
        if DEBUG:
            print("    $ %s\n    %r" % (cmd, o), flush=True)
        return o

    def until(cmd, pred, timeout=30.0):
        """cmd at the shell again and again until pred(its lines); the lines."""
        end = time.time() + timeout
        while True:
            o = sh(cmd)
            if pred(o) or time.time() > end:
                return o
            time.sleep(0.3)

    o = sh("phone ; echo st-$status ; ls /dev | grep -c eia2")
    check("phone: phoned is not running (no /srv/phone)" in o and "st-1" in o and "1" in o, "before phoned runs: `phone` says that phoned is not running, status 1; /dev/eia2 is there (%r)" % o)
    o = sh("phoned -d /dev/nothing ; echo st-$status")
    check("phoned: no /dev/nothing (the modem's serial line)" in o and "st-1" in o, "phoned -d with a line that is not there: said, status 1")
    o = sh("phoned -w 6000 &")
    pid = re.search(r"\] (\d+)", "\n".join(o))
    o = until("mkdir /phone ; mount /srv/phone /phone ; cat /phone/status", lambda o: "modem ready" in o and "reg home" in o)
    o = until("cat /phone/status", lambda o: o[-len(STATUS):] == STATUS, 20)
    check(o[-len(STATUS):] == STATUS, "phoned started, /srv/phone mounted at /phone: /phone/status is %r" % o[-len(STATUS):])
    o = sh("ls -l /phone /phone/sms")
    # (ls sorts the names since 2026-12-15)
    want = ["/phone:", "-rw-rw-rw- phone 0\tat", "-r--r--r-- phone 0\tcall", "-rw-rw-rw- phone 0\tctl", "-rw------- phone 0\tdata", "-r--r--r-- phone 0\tevent", "-r--r--r-- phone 0\tgps", "-r--r--r-- phone 0\tlog",
            "dr-xr-xr-x phone 0\tsms", "-r--r--r-- phone 0\tstatus", "/phone/sms:", "--w--w--w- phone 0\tctl", "-r--r--r-- phone 0\tlog", "--w--w--w- phone 0\tsend", "-rw-rw-rw- phone 0\tthread", "-r--r--r-- phone 0\tthreads"]
    check(o == want, "ls -l /phone /phone/sms: ctl, status, call, event, gps, log, at, sms/ctl, sms/log, sms/send, sms/threads, sms/thread (%r)" % o)
    o = sh("phone ; cat /phone/call ; cat /phone/ctl")
    n = len(STATUS)
    check(o[:n] == STATUS and o[n] == "state idle" and o[n + 1] == "state idle" and o[n + 2].startswith("dial N | answer | hangup | decline") and "airplane on|off" in o[n + 2],
          "`phone` alone prints the status and the call; /phone/ctl read lists its commands")
    # the clock: not set on this board until the network's time came
    tl = lambda o: [l for l in o if re.match(r"^\d+ \d+ \d+ \d+$", l)]
    o = tl(until("cat /dev/time", lambda o: tl(o) and not tl(o)[0].startswith("0 "), 30))
    tnow = int(o[0].split()[0]) if o else 0
    check(abs(tnow - 1797265800) < 600, "the system's clock was not set: phoned set it from the network's time (%s; 2026-12-14 16:30 UTC is 1797265800; %s)"
          % (tnow, "AT+QLTS=1" if Q else "AT+CCLK?"))
    o = sh("phone at 'AT+CSQ' ; echo st-$status ; phone at ATI | head -2 ; phone at ls ; echo st-$status")
    check(o[:3] == ["+CSQ: 20,99", "OK", "st-0"] and o[3] == ("Quectel" if Q else "Emulated Modem") and o[-2:] == ["phone: an AT command, 120 characters at most", "st-1"],
          "phone at 'AT+CSQ' prints the modem's own answer; what is no AT command is refused (%r)" % o)
    sh("cat /phone/event > /tmp/events &")

    # messages coming in
    link.command("sms +15551112222 Hello from the network")
    o = until("cat /phone/sms/log", lambda o: len(o) >= 1)
    check(o == ["000001 u 1797265800 +15551112222 Hello from the network"] or (len(o) == 1 and re.match(r"^000001 u 17972658\d\d \+15551112222 Hello from the network$", o[0])),
          "a message arrives: /phone/sms/log has its line, ID 1, unread, the service centre's time, the sender (%r)" % o)
    link.command("sms +15551112222 caf\\u00e9 \\u20ac5 [ok]\\nsecond line \\\\ end")
    link.command("sms +15553334444 \\u4f60\\u597d \\U0001F600")
    long_in = " ".join("part %d of a long message that needs more than one SMS." % i for i in range(9))
    link.command("smsparts 3,1,4,2 +15553334444 " + long_in)
    o = until("cat /phone/sms/log", lambda o: len(o) >= 4)
    t = [l.split(" ", 4) for l in o]
    check(len(o) == 4 and t[1][4] == "café €5 [ok]\\nsecond line \\\\ end".encode("utf-8").decode("latin-1") and t[1][3] == "+15551112222",
          "accents, the euro sign and brackets arrive as UTF-8; a newline is \\n in the line and a backslash \\\\ (%r)" % (t[1][4] if len(t) > 1 else o))
    check(len(o) == 4 and t[2][4] == "你好 \U0001F600".encode("utf-8").decode("latin-1"), "a UCS2 message with a character outside the BMP arrives as UTF-8")
    check(len(o) == 4 and t[3][4] == long_in and [x[0] for x in t] == ["000001", "000002", "000003", "000004"], "four parts that arrive as 3, 1, 4, 2 are one message, one line (%d characters)" % (len(t[3][4]) if len(t) > 3 else 0))
    o = sh("grep unread /phone/status ; sms")
    check(o[0] == "unread 4" and o[1] == "1 *< +15551112222 Hello from the network" and o[3].startswith("3 *< +15553334444 ") and len(o) == 5, "/phone/status: unread 4; `sms` lists them, new ones marked * (%r)" % o[:2])
    check(until("grep -c . /phone/sms/log", lambda o: not m.store, 10) is not None and not m.store, "the modem's store is empty again: every message was removed once it was kept")
    o = sh("cat /home/phone/sms.log | wc -l ; ls /home/phone")
    check(o[0].strip() == "4" and "sms.log" in o, "the messages are the file /home/phone/sms.log (on the card: /sd/home)")

    # messages going out
    o = sh("sms +15553334444 hi there, this is a test ; echo st-$status")
    check(o == ["sent", "st-0"] and m.sent == [("+15553334444", "hi there, this is a test")], "sms NUMBER TEXT: sent, status 0; the modem got it in PDU mode (%r, %r)" % (o, m.sent))
    o = sh("printf 'to 5550100\\nfirst line\\nsecond' > /phone/sms/send ; echo st-$status")
    check(o == ["st-0"] and link.wait_event(lambda e: e == "sent 5550100 first line\\nsecond", 20) is not None, "a write of \"to NUMBER\\nTEXT\" to /phone/sms/send sends it too, with its newline")
    piece = "A sentence of a message that is long. "
    long_out = piece * 9
    sh("rm -f /tmp/m ; " + " ; ".join(["printf '%s' >> /tmp/m" % (piece * 3)] * 3))
    o = sh("sms +15553334444 < /tmp/m ; echo st-$status", 120)
    check(o == ["sent", "st-0"] and m.sent[-1] == ("+15553334444", long_out) and len([e for e in link.events() if e.startswith("sentpart +15553334444 ") and "/3/" in e]) == 3,
          "sms NUMBER < FILE: a message of %d characters (more than a command line may carry) goes out as 3 parts; the other side puts it together (%r)" % (len(long_out), o))
    link.command("smsfail 1")
    o = sh("sms +15553334444 this one fails ; echo st-$status")
    check(o == ["sms: not sent: the network refused it: +CMS ERROR 500", "st-1"], "a message the network refuses: sms says why, status 1 (%r)" % o)
    o = sh("echo hello > /phone/sms/send ; echo st-$status ; sms abc hello ; echo st-$status ; sms ; cat /phone/sms/log | tail -4")
    check("st-1" in o[:3] and any("to NUMBER, a newline, the text" in l for l in o) and any("not a number to send to" in l for l in o), "a write without \"to NUMBER\" and a number with letters are refused with the reason")
    lg = [l for l in o if re.match(r"^\d{6} ", l)]
    check([l[7] for l in lg] == ["s", "s", "s", "f"] and "5  > +15553334444 hi there, this is a test" in o and "8  ! +15553334444 this one fails" in o and "6  > 5550100 first line\\nsecond" in o,
          "the log has them: flag s sent, f failed; `sms` shows > and ! (%r)" % [l[:9] for l in lg])

    # calls
    o = sh("phone dial +15551234567 ; echo st-$status")
    check(o == ["st-0"] and link.wait_event(lambda e: e == "dial +15551234567", 10) is not None, "phone dial NUMBER -> ATD+15551234567;")
    o = sh("cat /phone/call")
    check(o[:3] == ["state dialing", "number +15551234567", "dir out"], "/phone/call: dialing, the number, out (%r)" % o[:3])
    link.command("remote alerting")
    o = until("cat /phone/call", lambda o: "state alerting" in o)
    link.command("remote answer")
    o2 = until("cat /phone/call", lambda o: "state active" in o)
    check("state alerting" in o and "state active" in o2, "the other side rings, then answers: alerting, active")
    o = sh("phone mute on ; phone speaker on ; phone dtmf '12#' ; sleep 2 ; cat /phone/call")
    check("mute on" in o and "speaker on" in o and "mute 1" in link.events() and [e for e in link.events() if e.startswith("dtmf")] == ["dtmf 1", "dtmf 2", "dtmf #"],
          "mute, speaker, dtmf 12#: AT+CMUT=1, AT+VTS three times; /phone/call says mute on, speaker on (%r)" % [e for e in link.events() if e.startswith("dtmf") or e.startswith("mute")])
    o = sh("phone dial 5550000 ; echo st-$status ; phone bogus ; echo st-$status")
    check(o == ["phone: a call is up", "st-1", "phone: phone: unknown command", "st-1"], "a second dial and an unknown command are refused with phoned's words, status 1 (%r)" % o)
    o = sh("sleep 3 ; phone hangup ; sleep 1 ; cat /phone/call ; phone log")
    check(o[0] == "state idle" and o[1] == "last hung up" and re.match(r"^17972\d{5} out \+15551234567 ([4-9]|1\d)$", o[2] or ""), "phone hangup: idle, last hung up; phone log: when (the clock is set now), out, the number, the seconds it was up (%r)" % o)
    link.command("ring +15557654321")
    o = until("cat /phone/call", lambda o: "number +15557654321" in o)
    check(o[:3] == ["state ringing", "number +15557654321", "dir in"], "a call comes in: ringing, the caller's number, in")
    o = sh("phone answer ; sleep 3 ; cat /phone/call")
    check("state active" in o and "answer" in link.events(), "phone answer -> ATA -> active")
    link.command("remote hangup")
    o = until("cat /phone/call", lambda o: "state idle" in o)
    check(o == ["state idle", "last ended"], "the caller hangs up: idle, last ended")
    link.command("ring +15550002222")
    until("cat /phone/call", lambda o: "state ringing" in o)
    link.command("remote hangup")
    until("cat /phone/call", lambda o: "state idle" in o)
    link.command("ring +15550003333")
    until("cat /phone/call", lambda o: "number +15550003333" in o)
    o = sh("phone hangup ; sleep 1 ; phone hangup ; echo st-$status ; phone log")
    check(o[0] == "phone: no call" and o[1] == "st-1", "hangup with no call: \"phone: no call\", status 1")
    lg = [l.split(" ") for l in o[2:]]
    check([l[1:3] for l in lg] == [["out", "+15551234567"], ["in", "+15557654321"], ["missed", "+15550002222"], ["declined", "+15550003333"]] and int(lg[1][3]) >= 2 and all(re.match(r"^17972\d{5}$", l[0]) for l in lg),
          "the call log: out, in (with its seconds), missed, declined (%r)" % [" ".join(l[1:]) for l in lg])
    o = sh("grep missed /phone/status ; echo seen > /phone/ctl ; grep missed /phone/status ; phone log | tail -1")
    check(o[0] == "missed 1" and o[1] == "missed 0" and re.match(r"^\d{10} seen - 0$", o[2] if len(o) > 2 else ""),
          "/phone/status: missed 1; `seen` written to /phone/ctl: missed 0, and a line of the call log says when (%r)" % o)
    # a second call while one is up: it waits; decline sends it away
    sh("phone dial 5550111")
    until("cat /phone/call", lambda o: "state dialing" in o)
    link.command("remote answer")
    until("cat /phone/call", lambda o: "state active" in o)
    link.command("ring +15558887777")
    o = until("cat /phone/call", lambda o: "waiting +15558887777" in o)
    check("state active" in o and "number 5550111" in o and "waiting +15558887777" in o, "a second call during a call: /phone/call has the line waiting +15558887777, the call goes on")
    o = sh("phone decline ; sleep 2 ; cat /phone/call ; phone hangup ; sleep 2 ; phone log | tail -2")
    check("chld 0" in link.events() and "state active" in o and not any(l.startswith("waiting") for l in o) and re.match(r"^\d{10} declined \+15558887777 0$", o[-2]) and re.match(r"^\d{10} out 5550111 \d+$", o[-1]),
          "phone decline -> AT+CHLD=0: the call that waited is logged declined, the other goes on and is logged when it ends (%r)" % o[-2:])
    # airplane mode
    o = sh("phone airplane on ; sleep 2 ; grep -e airplane -e reg /phone/status ; phone dial 1 ; phone airplane off")
    o2 = until("grep -e airplane -e reg /phone/status", lambda o: "reg home" in o, 30)
    check(o[:3] == ["reg none", "airplane on", "phone: no service"] and o2 == ["reg home", "airplane off"] and "cmd AT+CFUN=4" in link.events(), "phone airplane on -> AT+CFUN=4: not registered, no call; off: home again (%r)" % o[:3])
    o = sh("phone ussd '*100#' ; sleep 2 ; cat /tmp/events")
    ev = "\n".join(o)
    check("call dialing +15551234567" in o and "call active +15551234567" in o and "call idle +15551234567" in o and "call ringing +15557654321" in o and "ussd Balance: 12.34 (*100#)" in o
          and "sms in 1 +15551112222" in o and "sms sent 5" in o and "sms queued 5 +15553334444" in o and any(l.startswith("sms failed 8 ") for l in o),
          "/phone/event, read by a cat since the start, has it all in lines: calls, messages in and out, the answer to a USSD code (%d lines)" % len(o))
    check("call waiting +15558887777" in o and o.index("call waiting +15558887777") < len(o) - 1 and "status" in o, "... and the call that waited, and that /phone/status changed (%r)" % [l for l in o if "wait" in l])

    # marking and deleting
    o = sh("sms -r 1 ; echo 'seen +15553334444' > /phone/sms/ctl ; grep unread /phone/status ; sms -d 2 ; echo 'forget 5550100' > /phone/sms/ctl ; sms -d 99 ; echo st-$status ; sms")
    check(o[0] == "unread 1" and o[1] == "sms: no message has that number" and o[2] == "st-1" and o[3] == "1  < +15551112222 Hello from the network"
          and not any(l.startswith("2 ") or " 5550100 " in l for l in o[3:]) and len(o[3:]) == 6, "sms -r ID, seen NUMBER, sms -d ID, forget NUMBER: the flags change in place; deleted ones are not listed (%r)" % o[:3])

    # where the tablet is (docs/phone.md 2 and 8): the EG25-G's satellite receiver; the generic modem has none
    if Q:
        o = sh("cat /phone/gps ; phone gps on ; sleep 1 ; grep gps /phone/status ; phone gps")
        check(o == ["off", "gps on", "nofix"] and "gnss 1" in link.events() and "cmd AT+QGPSLOC=2" in link.events(),
              "/phone/gps: off; `phone gps on` -> AT+QGPS=1, gps on in the status; read: the modem is asked (AT+QGPSLOC=2) and has no fix: nofix (%r)" % o)
        link.command("gps fix 47.60621 -122.33207 56.4")
        n0 = link.events().count("cmd AT+QGPSLOC=2")
        o = sh("sleep 5 ; cat /phone/gps ; cat /phone/gps ; phone gps")
        n1 = link.events().count("cmd AT+QGPSLOC=2")
        o2 = sh("sleep 5 ; cat /phone/gps ; phone gps off ; sleep 1 ; cat /phone/gps ; grep gps /phone/status")
        n2 = link.events().count("cmd AT+QGPSLOC=2")
        check(o == ["fix 47.60621 -122.33207 56.4 0.6 1591857256"] * 3 and n1 == n0 + 1 and o2 == ["fix 47.60621 -122.33207 56.4 0.6 1591857256", "off", "gps off"] and n2 == n1 + 1 and "gnss 0" in link.events(),
              "a fix: three reads in a row give the line and ask the modem once; 5 s later a read asks again; `phone gps off` -> AT+QGPSEND: off, and nothing more is asked (%r, %r; asked %d, %d)" % (o, o2, n1 - n0, n2 - n1))
    else:
        o = sh("cat /phone/gps ; phone gps on ; echo st-$status ; phone gps ; grep -c gps /phone/status")
        check(o == ["off", "phone: this modem has no satellite receiver that phoned knows", "st-1", "off", "0"], "/phone/gps with a modem that has no satellite receiver phoned knows: off; `phone gps on` is refused with the reason (%r)" % o)
        o = sh("ls /phone ; grep -c 'gps on|off' /phone/ctl")
        check("gps" in o and o[-1] == "1" and not any(e.startswith("cmd AT+QGPS") for e in link.events()), "... the file is listed, the word is in /phone/ctl's list, and the modem was asked nothing")

    # what it costs
    o = sh("cat /proc/blocks ; ps")
    blk = [l for l in o if l.endswith(" phoned") and "ram" in l]
    # (112 KB since 2026-12-24: the satellite receiver's 3.2 KB of code took the M4 build, 95.8 KB with its
    # 4 KB stack, over a 16 KB step of the arena; the M7 build is still 96 KB.  On the Teensy the code stays
    # in flash: docs/phone.md 11)
    check(len(blk) == 1 and int(blk[0].split()[2]) <= 112 * 1024, "phoned's memory here (a board that copies programs to RAM: code, data, stack): %s bytes" % (blk[0].split()[2] if blk else "?"))
    o = sh("sleep 7 ; idlestat")
    wk = re.search(r"wake-ups from sleep:\s+([\d.]+) per second", "\n".join(o))
    check(wk is not None and float(wk.group(1)) < 400, "an idle system with phoned waiting on the modem's line: %s processor wake-ups a second (the QEMU boards' UART is polled: 5 ms a look at a silent line, 1 ms before)"
          % (wk.group(1) if wk else "?"))

    # phoned ends and starts again
    link.command("off")
    o = sh("sms -q +15559998888 waits for the modem ; echo st-$status ; sleep 1 ; sms | tail -1")
    check(o == ["st-0", "9  . +15559998888 waits for the modem"], "sms -q with the modem gone: queued (.), the shell does not wait")
    o = sh("kill %s ; sleep 1 ; cat /phone/status ; echo st-$status" % (pid.group(1) if pid else "0"))
    check("cat: cannot open /phone/status: 9P: the server has gone" in o and "st-1" in o, "phoned killed: /phone/status cannot be read: \"9P: the server has gone\"")
    link.command("on")
    sh("unmount /phone ; phoned &")
    # (Both in one reading: the status is read first and the list after it, and phoned sends what waited the
    # moment the modem is ready, so a reading can have "modem starting" above a list that already says ">".
    # The wait ended on such a one, by the list alone, and the check below then missed "modem ready": a way
    # this check can fail with phoned doing right (the other: the 60 s running out on a slow PC).  It failed
    # once, in a gate's make test-m4 on a busy PC, 2026-12-15; what it had read was not printed, and 8 runs
    # with busy loops beside did not fail again, so which it was is not known.  The wait is for both now, and
    # a failure prints what was read.)
    o = until("mount /srv/phone /phone ; cat /phone/status ; sms | tail -1",
              lambda o: "modem ready" in o and "9  > +15559998888 waits for the modem" in o, 60)
    ok_ = "modem ready" in o and o[-1] == "9  > +15559998888 waits for the modem" and m.sent[-1] == ("+15559998888", "waits for the modem")
    check(ok_, "phoned started again: the message that waited in the log is sent (>)")
    if not ok_:
        print("[phone]   read: %r; the modem's last messages: %r" % (o, m.sent[-3:]), flush=True)
    link.command("sms +15551112222 after the restart")
    o = until("cat /phone/sms/log | tail -1", lambda o: "after the restart" in "".join(o))
    check(o and o[-1].startswith("000010 u "), "... and the numbering goes on: the next message is 10 (%r)" % (o[-1][:9] if o else o))
    link.command("reset")
    time.sleep(1.0)
    link.command("sms +15551112222 after the modem restarted")
    o = until("cat /phone/sms/log | tail -1", lambda o: "after the modem restarted" in "".join(o), 60)
    check(o and "after the modem restarted" in o[-1] and m.echo is False and m.cnmi[1] == 1, "the modem restarts (RDY): phoned sets it up again and the next message arrives")
    o = sh("cat /phone/sms/log ; phone log")
    keep = [l for l in o]
    check(stop(r, card1), "the emulator stopped; the card's sectors saved")
    link.stop()

    print("[phone] --- run 2: a new emulator with that card", flush=True)
    link = Link(sock, listen=True, profile=PROFILE, ring_every=2.0)
    r = rc.Run(card1, more)
    sh("phoned &")
    o = until("mkdir /phone ; mount /srv/phone /phone ; cat /phone/sms/log ; phone log", lambda o: len(o) >= len(keep), 60)
    check(o[-len(keep):] == keep and len(keep) >= 15, "after a restart of the whole system: the %d lines of the messages and the call log are as they were" % len(keep))
    link.command("sms +15551112222 run two")
    o = until("cat /phone/sms/log | tail -1", lambda o: "run two" in "".join(o))
    check(o and o[-1].startswith("000012 u "), "... and the next message is 12")

    # the system asleep (suspend, docs/power.md): a call ends the sleep, and so does a message; neither is
    # lost.  (The modem acts 2 s after the command is typed: by then the system sleeps.  A line the modem
    # says by itself meanwhile ends the sleep too, with the same words: what is checked is that the sleep
    # ended for the modem and that the call, the message, is there.)
    threading.Timer(2.0, lambda: link.command("ring +15554443333")).start()
    o = sh("suspend 30 -n ; cat /phone/call")
    o2 = until("cat /phone/call", lambda o: "number +15554443333" in o)
    check(any(re.match(r"^woke: ring after \d+ ms, ", l) for l in o) and o2[:3] == ["state ringing", "number +15554443333", "dir in"],
          "suspend 30 -n, and a call comes in 2 s later: the sleep ends (woke: ring), the call rings with its number (%r)" % [l for l in o if l.startswith("woke")])
    link.command("remote hangup")
    until("cat /phone/call", lambda o: "state idle" in o)
    threading.Timer(2.0, lambda: link.command("sms +15551112222 while it slept")).start()
    o = sh("suspend 30 -n")
    o2 = until("cat /phone/sms/log | tail -1", lambda o: "while it slept" in "".join(o))
    check(any(re.match(r"^woke: ring after \d+ ms, ", l) for l in o) and o2 and o2[-1].endswith(" +15551112222 while it slept"),
          "... and a message: the sleep ends, the message is in the log (%r)" % [l for l in o if l.startswith("woke")])
    # ... and when the sleep begins while the modem is in the middle of a line (700 characters: most of a
    # second on this board's line): the byte that is in the UART already has had its interrupt's moment, and
    # the sleep ends at once for it; it is not slept through, nor what the modem says 2 s later
    kinds = []
    for k in range(6):
        link.command("urc +CGEV: " + "X" * 700)
        time.sleep(0.02 * k)
        threading.Timer(2.0, lambda: link.command("urc +CGEV: LATER")).start()
        o = sh("suspend 6 -n")
        kinds += re.findall(r"^woke: (\w+) after \d+ ms, ", "\n".join(o), re.M) or ["nothing"]
        time.sleep(2.2)
    check(kinds == ["ring"] * 6, "suspend begun six times while the modem is in the middle of a long line: every one ended by the modem, none slept its 6 s through (%r)" % kinds)
    # 9P by hand on phoned's connection (p9test -x: messages the kernel's client never sends): a walk of
    # 200 names and a write cut off before its count are refused, and phoned serves on
    o = sh("unmount /phone ; p9test -x phone ctl ; mount /srv/phone /phone ; cat /phone/status | head -1 ; ps | grep ' phoned$' | grep -c ' proc '")
    check("p9x walk: Rerror bad 9P message" in o and "p9x write: Rerror bad 9P message" in o and "p9x after: Rversion" in o and "modem ready" in o and o[-1] == "1",
          "9P written by hand to /srv/phone: a Twalk of 200 names and a Twrite of 22 bytes are answered with an error; phoned is still there and /phone mounts and reads (%r)" % [l for l in o if l.startswith("p9x") or "phoned" in l][:4])
    r.tr.write(b"halt\r")
    r.tr.read_until(b"[hmicro] exit status 0", 30)
    r.tr.proc.kill()
    link.stop()
    print("[phone] %d failed" % fails, flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
