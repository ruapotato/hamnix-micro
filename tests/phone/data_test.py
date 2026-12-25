#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""data_test.py BUILD_DIR MACHINE

Mobile data in the system (docs/phone.md 10a): the emulated EG25-G
(tests/phone/modem.py, with its multiplexer, PPP server and small internet
of tests/phone/modemdata.py) on /dev/eia2, phoned, pppd and netd started
as a user starts them, and no Ethernet in the machine: what reaches the
network goes through the modem.

  off until asked; no APN: refused in words
  data on: AT+CMUX, the three channels, the APN, ATD*99***1#, CONNECT,
           pppd: LCP, CHAP, IPCP; /phone/status says `data up ADDRESS`,
           netd (started by pppd: there was none) has the interface
  ping of an address; a name looked up by the network's DNS server; a web
           page of 20 KB fetched by name with hget, the same bytes; sntp
  the AT channel while data is up: the status asked, a call that comes in
           and is answered and hung up, a message that arrives and one sent
  data off: the link down, netd's interface gone, hget fails in words;
           on again: up again; the network ends it (NO CARRIER): dialed
           again by itself; a name and password (PAP) taken, wrong ones
           refused in words; a modem that refuses AT+CMUX: said

Exit status 0 if every check passed.  Emulator only."""
import hashlib
import http.server
import os
import re
import shutil
import socketserver
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import runlevel_card as rc  # noqa: E402
from modem import Link  # noqa: E402

B = sys.argv[1]
W = os.path.join(B, "phone-data")
rc.W = W
DEBUG = bool(os.environ.get("PHONE_TEST_DEBUG"))
fails = 0
PAGE = b"".join(b"line %05d of a page that came over the cellular network\n" % i for i in range(380))


def check(cond, msg):
    global fails
    print(("[data] ok: " if cond else "[data] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def out(o):
    return [l for l in o.split("\n") if l and "hamsh$ " not in l and l != "0 0 0"]


class Web(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGE if self.path == "/page.txt" else b"not here\n"
        self.send_response(200 if self.path == "/page.txt" else 404)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(W, exist_ok=True)
    sock = os.path.join(W, "modem.sock")
    web = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Web)
    web.daemon_threads = True
    threading.Thread(target=web.serve_forever, daemon=True).start()
    link = Link(sock, listen=True, profile="quectel", ring_every=2.0, log=open(os.path.join(W, "modem.log"), "w"))
    link.command("net name web.test 203.0.113.80")
    link.command("net tcp 203.0.113.80 80 %d" % web.server_address[1])
    r = rc.Run(os.path.join(B, "sd.img"), ["-serial", "null", "-serial", "null", "-serial", "unix:" + sock])

    def sh(cmd, timeout=120):
        o = out(r.sh(cmd, timeout))
        if DEBUG:
            print("    $ %s\n    %r" % (cmd, o), flush=True)
        return o

    def until(cmd, pred, timeout=60.0):
        end = time.time() + timeout
        while True:
            o = sh(cmd)
            if pred(o) or time.time() > end:
                return o
            time.sleep(0.5)

    def events():
        return link.events()

    def phoned_again(conf):
        """phoned ended (by its process number) and started with these settings."""
        for l in sh("ps"):
            if l.endswith(" phoned") and " proc " in l:
                sh("kill " + l.split()[0])
        until("ps", lambda o: not any(l.endswith(" phoned") for l in o), 20)
        sh("echo '%s' > /etc/phone.conf" % conf[0])
        for c in conf[1:]:
            sh("echo '%s' >> /etc/phone.conf" % c)
        sh("phoned -w 6000 &")

    sh("phoned -w 6000 &")
    until("mkdir /phone ; mount /srv/phone /phone ; cat /phone/status", lambda o: "modem ready" in o and "reg home" in o)
    o = sh("cat /phone/status ; echo data on > /phone/ctl ; echo st-$status ; ls /srv")
    check("data off" in o and "st-1" in o and any("no APN" in l for l in o) and "net" not in o and not any("AT+CMUX" in e for e in events()),
          "off until asked, and no netd runs; `data on` without an APN is refused in words, nothing is sent to the modem (%r)" % [l for l in o if "APN" in l][:1])

    # ---- on
    phoned_again(["apn fast.t-mobile.com"])
    until("mount /srv/phone /phone ; cat /phone/status", lambda o: "modem ready" in o and "reg home" in o)
    t0 = time.time()
    sh("echo data on > /phone/ctl")
    o = until("cat /phone/status", lambda o: any(l.startswith("data up ") for l in o), 90)
    dt = time.time() - t0
    ev = events()
    order = [e for e in ev if e.startswith(("cmd AT+CMUX", "cmux o", "data cmd", "data dial", "ppp auth", "ppp up", "ppp mru"))]
    check("data up 10.20.30.40 dns 10.64.0.53 10.64.0.54" in o
          and order[:1] == ["cmd AT+CMUX=0,0,5,127,10,3,30,10,2"] and "cmux open 0" in order and "cmux open 1" in order and "cmux open 2" in order
          and 'data cmd AT+CGDCONT=1,"IP","fast.t-mobile.com"' in order and "data cmd ATD*99***1#" in order and "ppp mru 1024" in order
          and "ppp auth chap hmicro ok" in order and "ppp up 10.20.30.40" in order,
          "data on: the multiplexer, three channels, the APN, the call, PPP (a receive unit of 1024, CHAP), an address and two DNS servers: /phone/status says %r (%.0f s)"
          % ([l for l in o if l.startswith("data")], dt))
    o = sh("mount -a /srv/net /net ; cat /net/ipifc ; ps")
    check(any(l.startswith("pkt 10.20.30.40 peer 10.64.64.64 mtu 1024") for l in o) and any(l.startswith("dns 10.64.0.53") for l in o)
          and any(l.endswith(" netd") for l in o) and any(l.endswith(" pppd") for l in o),
          "netd was started by pppd (there is no Ethernet in this machine) and has the packet interface, with the network's DNS server (%r)" % [l for l in o if l.startswith(("pkt", "dns"))])

    # ---- the network
    o = sh("ping -c 3 198.51.100.7 ; echo st-$status")
    check("st-0" in o and len([l for l in o if "bytes from 198.51.100.7" in l]) == 3, "ping of an address out there: three answers (%r)" % o[-2:])
    o = sh("hget http://web.test/page.txt > /tmp/page.txt ; echo st-$status ; wc -c /tmp/page.txt")
    got = sh("cat /tmp/page.txt | head -2 ; tail -1 /tmp/page.txt")
    check("st-0" in o and o[-1].split()[:1] == [str(len(PAGE))] and got[:1] == ["line 00000 of a page that came over the cellular network"] and got[-1:] == ["line 00379 of a page that came over the cellular network"]
          and "ip dns web.test" in events() and "ip tcp 203.0.113.80:80" in events(),
          "hget http://web.test/page.txt: the name by the network's DNS server, %d bytes of a page fetched whole (%r)" % (len(PAGE), o[-2:]))
    o = sh("hget http://nosuch.test/ ; echo st-$status")
    check("st-1" in o and any("does not exist" in l for l in o), "a name that is not there: said (%r)" % o[:1])
    o = sh("sntp -q 198.51.100.9 ; echo st-$status")
    check("st-0" in o and any(l.startswith("sntp: 198.51.100.9: 20") for l in o), "sntp -q of a server out there: the time (%r)" % o[:1])

    # ---- the AT channel while data is up
    link.command("ring +15551112222")
    o = until("cat /phone/call", lambda o: any("ringing" in l or "incoming" in l for l in o), 30)
    sh("phone answer")
    o2 = until("cat /phone/call", lambda o: any("active" in l for l in o), 30)
    sh("phone hangup")
    link.command("sms +15553334444 arrives while data is up")
    o3 = until("sms", lambda o: any("arrives while data is up" in l for l in o), 40)
    sh("sms +15553334444 sent while data is up")
    sent = link.wait_event(lambda e: e.startswith("sent +15553334444 sent while data is up"), 40)
    o4 = sh("ping -c 1 198.51.100.7 ; echo st-$status ; cat /phone/status")
    check(any("active" in l for l in o2) and any("arrives while data is up" in l for l in o3) and sent is not None and "st-0" in o4 and "signal 4 -73 dBm" in o4
          and any(l.startswith("data up") for l in o4),
          "while data is up: a call comes in, is answered and hung up, a message arrives and one is sent, the status is asked: the AT channel beside the data, which goes on")

    # ---- off, on, the network ending it
    sh("echo data off > /phone/ctl")
    o = until("cat /phone/status ; cat /net/ipifc ; ps", lambda o: "data off" in o and not any(l.endswith(" pppd") for l in o), 30)
    o2 = sh("hget http://web.test/page.txt ; echo st-$status")
    check("data off" in o and not any(l.endswith(" pppd") for l in o) and not any(l.startswith("pkt 10.") for l in o) and "st-1" in o2 and "ppp down" in events(),
          "data off: the link is hung up, pppd ends, netd's interface is gone, hget fails (%r)" % o2[:1])
    sh("echo data on > /phone/ctl")
    o = until("cat /phone/status", lambda o: any(l.startswith("data up ") for l in o), 90)
    o2 = sh("ping -c 1 198.51.100.7 ; echo st-$status")
    if not any(l.startswith("data up") for l in o):
        print("[data] info: %r" % sh("ps ; cat /net/ipifc"), flush=True)
    check(any(l.startswith("data up 10.20.30.40") for l in o) and "st-0" in o2, "data on again: up again, a ping answered")
    n0 = len([e for e in events() if e.startswith("data dial")])
    link.command("ppp drop")
    until("cat /phone/status", lambda o: not any(l.startswith("data up ") for l in o), 30)
    o = until("cat /phone/status", lambda o: any(l.startswith("data up ") for l in o), 120)
    n1 = len([e for e in events() if e.startswith("data dial")])
    o2 = sh("ping -c 1 198.51.100.7 ; echo st-$status")
    check(n1 == n0 + 1 and any(l.startswith("data up ") for l in o) and "st-0" in o2,
          "the network ends the connection (NO CARRIER): dialed again by itself, up again, a ping answered")

    # ---- a name and a password
    sh("echo data off > /phone/ctl")
    until("cat /phone/status", lambda o: "data off" in o, 30)
    link.command("ppp auth pap")
    link.command("ppp user alice wonder")
    phoned_again(["apn fast.t-mobile.com", "apnuser alice", "apnpass wonder", "data on"])
    o = until("mount /srv/phone /phone ; cat /phone/status", lambda o: any(l.startswith("data up ") for l in o), 120)
    check(any(l.startswith("data up ") for l in o) and "ppp auth pap alice ok" in events(),
          "phoned ended while the line carried frames and started again: it finds the modem (the multiplexer's close-down); apnuser, apnpass and `data on` in /etc/phone.conf, a network that asks for PAP: up, with that name")
    link.command("ppp user alice other")
    sh("echo data off > /phone/ctl")
    until("cat /phone/status", lambda o: "data off" in o, 30)
    sh("echo data on > /phone/ctl")
    said = None
    end = time.time() + 60
    while time.time() < end and "ppp auth pap alice refused" not in events():
        time.sleep(0.5)
    o = sh("cat /phone/status")
    check("ppp auth pap alice refused" in events() and not any(l.startswith("data up") for l in o),
          "a password the network does not take: no link (%r)" % [l for l in o if l.startswith("data")])

    # ---- a modem without the multiplexer
    sh("echo data off > /phone/ctl")
    link.command("ppp user")
    link.command("reset")
    link.command("cmux refuse")
    o = until("cat /phone/status", lambda o: "modem starting" in o or "modem absent" in o, 30)
    seen = "modem starting" in o or "modem absent" in o
    until("cat /phone/status", lambda o: "modem ready" in o and "reg home" in o, 90)
    sh("echo data on > /phone/ctl")
    o = until("cat /phone/status", lambda o: any("refused AT+CMUX" in l for l in o), 60)
    o2 = sh("phone at AT+CSQ ; cat /phone/at")
    check(seen and any(l == "data failed: the modem refused AT+CMUX (the multiplexer)" for l in o) and any("+CSQ: 20,99" in l for l in o2),
          "the modem restarts while the line carries frames: phoned sees its plain text and sets it up again; it now refuses AT+CMUX: /phone/status says so, and the AT commands go on as before (%r)"
          % [l for l in o if l.startswith("data")])
    o = sh("cat /proc/meminfo | head -3 ; ps")
    print("[data] info: %s" % " | ".join(l for l in o if l.endswith((" phoned", " netd", " pppd"))), flush=True)
    r.tr.proc.kill()
    link.stop()
    print("[data] %d failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
