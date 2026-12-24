#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""tls_test.py BUILD_DIR MACHINE

TLS 1.3 (lib/tls; docs/net.md, "TLS"): hget https:// in the emulator against
OpenSSL's s_server on this PC (127.0.0.1, which the emulator's user-mode
network shows as 192.168.7.1), with certificates of the test's own made by
tests/net/tlspki.py.  Nothing leaves this PC.

  refused before any call: the clock not set; no roots file
  checked and fetched: a P-256 server certificate under an RSA intermediate,
           an RSA one (RSA-PSS signatures), P-384 under an RSA-4096 root,
           Ed25519; by address, by a name of /etc/ndb (the name sent and
           checked), by a wildcard; a server with AES-128-GCM only and one
           with ChaCha20-Poly1305 only; 200 KB the same as over http; a
           server that asks for a client certificate; a redirect from http
           to https
  refused, in words: a certificate for another name, one expired, one not
           yet valid, one from an unknown CA, one with a bad signature, one
           signed by a certificate that is not a CA, a server that speaks
           TLS 1.2 only, one without X25519, a name one label deeper than
           a wildcard

Exit status 0 if every check passed."""
import hashlib
import http.server
import os
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
import runlevel_card as rc  # noqa: E402

B, MACHINE = os.path.abspath(sys.argv[1]), sys.argv[2]
W = os.path.join(B, "tls-test")
rc.W = W
PKI = os.path.join(W, "pki")
fails = 0
procs = []


def check(cond, msg):
    global fails
    print(("[tls] ok: " if cond else "[tls] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def out(o):
    return [l for l in o.split("\n") if l and not l.startswith("hamsh$ ") and l != "0 0 0"]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def listening(pid, port):
    """Whether process pid itself listens on 127.0.0.1:port (its socket, in /proc/net/tcp, LISTEN)."""
    try:
        mine = set()
        for f in os.listdir("/proc/%d/fd" % pid):
            t = os.readlink("/proc/%d/fd/%s" % (pid, f))
            if t.startswith("socket:["):
                mine.add(t[8:-1])
        for l in open("/proc/net/tcp").readlines()[1:]:
            f = l.split()
            if f[1] == "0100007F:%04X" % port and f[3] == "0A" and f[9] in mine:
                return True
    except OSError:
        pass
    return False


def server(name, *more):
    """openssl s_server with NAME's key and chain on a port of its own.

    The port is a free one when looked for (free_port), but the server binds
    it a moment later: until 2026-12-16 two servers of this run, or one of
    the other lane's run of this test, now and then got the same port, the
    second's openssl ended, and the check talked to the first (gate of
    2026-12-16: the wildcard check got the "ec" certificate).  Now the
    server counts as started when it listens on the port itself; else
    another port is tried."""
    for _ in range(20):
        p = free_port()
        argv = ["openssl", "s_server", "-quiet", "-accept", "127.0.0.1:%d" % p, "-cert", name + ".pem", "-key", name + ".key"]
        if os.path.getsize(os.path.join(PKI, name + ".chain")):
            argv += ["-cert_chain", name + ".chain"]
        argv += list(more)
        if "-tls1_2" not in more:
            argv += ["-tls1_3"]
        if "-WWW" not in more:
            argv += ["-www"]
        sp = subprocess.Popen(argv, cwd=PKI, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0 = time.time()
        while time.time() - t0 < 10 and sp.poll() is None and not listening(sp.pid, p):
            time.sleep(0.05)
        if sp.poll() is None and listening(sp.pid, p):
            procs.append(sp)
            return p
        sp.kill()
        sp.wait()
    raise SystemExit("[tls] FAIL: openssl s_server did not start on a port of its own in 20 tries")


class Plain(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=PKI, **k)

    def do_GET(self):
        if self.path.startswith("/to-https/"):
            self.send_response(301)
            self.send_header("Location", "https://192.168.7.1:%s/%s" % tuple(self.path.split("/")[2:4]))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, *a):
        pass


class Splice:
    """A relay in front of one of the servers that adds handshake bytes
    behind the ServerHello, in the ServerHello's own unprotected record: the
    first bytes of a message that would go on under the handshake keys.
    RFC 8446 5.1: a handshake message must not span a key change, and what
    is left over at one is answered with the alert unexpected_message.
    seen: every byte the client sent."""

    def __init__(self, port):
        self.port, self.seen, self.done = port, bytearray(), False
        self.ls = socket.socket()
        self.ls.bind(("127.0.0.1", 0))
        self.ls.listen(4)
        self.lport = self.ls.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.ls.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        s = socket.create_connection(("127.0.0.1", self.port))

        def up():
            try:
                while True:
                    d = c.recv(65536)
                    if not d:
                        break
                    self.seen += d
                    s.sendall(d)
            except OSError:
                pass
            try:
                s.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        threading.Thread(target=up, daemon=True).start()
        buf, first = b"", True
        try:
            while True:
                d = s.recv(65536)
                if not d:
                    break
                buf += d
                if first:
                    if len(buf) < 5 or len(buf) < 5 + int.from_bytes(buf[3:5], "big"):
                        continue
                    n = int.from_bytes(buf[3:5], "big")
                    if buf[0] == 22 and buf[5] == 2:
                        # the ServerHello's record, 4 bytes longer: the head of an EncryptedExtensions
                        buf = buf[:3] + (n + 4).to_bytes(2, "big") + buf[5:5 + n] + b"\x08\x00\x00\x02" + buf[5 + n:]
                    first = False
                c.sendall(buf)
                buf = b""
        except OSError:
            pass
        self.done = True
        try:
            c.close()
        except OSError:
            pass


def main():
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(W)
    subprocess.run([sys.executable, "-I", os.path.join(HERE, "tlspki.py"), PKI], check=True, stdout=subprocess.DEVNULL)
    big = bytes((i * 7 + (i >> 9) * 31) & 255 for i in range(200000))
    open(os.path.join(PKI, "big.bin"), "wb").write(big)
    open(os.path.join(PKI, "page.txt"), "w").write("a page over TLS\n" * 20)
    ports = {}
    for n in ("ec", "rsa", "p384", "ed", "wrong", "expired", "future", "unknown", "badsig", "noca"):
        ports[n] = server(n)
    ports["aes"] = server("ec", "-WWW", "-ciphersuites", "TLS_AES_128_GCM_SHA256")
    ports["chacha"] = server("ec", "-WWW", "-ciphersuites", "TLS_CHACHA20_POLY1305_SHA256")
    ports["tls12"] = server("ec", "-tls1_2")
    ports["p256"] = server("ec", "-groups", "P-256")
    ports["creq"] = server("rsa", "-WWW", "-verify", "1")
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Plain)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    hp = httpd.server_address[1]
    time.sleep(1)

    nic = "user,net=192.168.7.0/24,host=192.168.7.1"
    r = rc.Run(os.path.join(B, "sd.img"), ["-nic", nic])

    def sh(cmd, timeout=180):
        return out(r.sh(cmd, timeout))
    sh("netd &")
    o = sh("mount -a /srv/net /net ; echo 'sys=tls.test ip=192.168.7.1' >> /etc/ndb ; echo 'sys=a.other.example ip=192.168.7.1' >> /etc/ndb ; "
           "echo 'sys=b.a.other.example ip=192.168.7.1' >> /etc/ndb ; echo n-$status")
    check(o[-1:] == ["n-0"], "netd runs; names for this PC in /etc/ndb (%r)" % o)
    U = "https://192.168.7.1:%d/" % ports["ec"]

    o = sh("cat /dev/time ; hget %s ; echo c-$status" % U)
    t = "\n".join(o)
    check(o[0].startswith("0 0") and "c-1" in o and "the clock is not set" in t,
          "with the clock not set, hget https refuses in words and makes no call (%r)" % o[1:])
    o = sh("echo %d > /dev/time ; hget %s ; echo r-$status" % (int(time.time()), U))
    t = "\n".join(o)
    check("r-1" in o and "no trust roots: /etc/ssl/cert.pem cannot be read" in t, "with the clock set but no /etc/ssl/cert.pem: refused, the file named (%r)" % o)
    o = sh("mkdir /etc/ssl ; hget http://192.168.7.1:%d/roots.pem -o /etc/ssl/cert.pem ; grep -c BEGIN /etc/ssl/cert.pem" % hp)
    check(o[-1:] == ["2"], "the test's two roots copied to /etc/ssl/cert.pem (%r)" % o)

    print("[tls] --- what is checked and fetched", flush=True)
    for n, what in (("ec", "a P-256 certificate under an RSA-2048 intermediate"), ("rsa", "an RSA-2048 certificate (RSA-PSS signature)"),
                    ("p384", "a P-384 certificate (SHA-384) under an RSA-4096 root"), ("ed", "an Ed25519 certificate")):
        o = sh("hget -v https://192.168.7.1:%d/ > /tmp/p.html ; echo s-$status ; grep -c s_server /tmp/p.html" % ports[n])
        t = "\n".join(o)
        check("s-0" in o and o[-1] != "0" and "hget: TLS 1.3, TLS_" in t and "checked against /etc/ssl/cert.pem" in t and "HTTP/1.0 200 ok" in t,
              "hget https: %s, checked, the page fetched (%s)" % (what, [l for l in o if l.startswith("hget: TLS")]))
    o = sh("hget https://tls.test:%d/ | grep -c s_server ; echo d-$status" % ports["ec"])
    check(o[-1:] == ["d-0"] and o[0] != "0", "by a name of /etc/ndb (the name checked against the certificate) (%r)" % o)
    o = sh("hget https://a.other.example:%d/ | grep -c s_server ; echo w-$status" % ports["wrong"])
    check(o[-1:] == ["w-0"] and o[0] != "0", "a wildcard certificate (*.other.example) for a.other.example (%r)" % o)
    for n, suite in (("aes", "TLS_AES_128_GCM_SHA256"), ("chacha", "TLS_CHACHA20_POLY1305_SHA256")):
        o = sh("hget -v https://192.168.7.1:%d/page.txt ; echo a-$status" % ports[n])
        hs = [l for l in o if l.startswith("hget: TLS")]
        check("a-0" in o and o.count("a page over TLS") == 20 and hs and suite in hs[0],
              "a server with %s only: the page whole (%r)" % (suite, hs))
        if n == "aes":
            print("[tls] info: %s" % hs, flush=True)
    t0 = time.time()
    o = sh("hget http://192.168.7.1:%d/big.bin -o /tmp/b1 ; hget https://192.168.7.1:%d/big.bin -o /tmp/b2 ; echo b-$status ; cmp /tmp/b1 /tmp/b2 ; echo m-$status ; wc -c /tmp/b2" % (hp, ports["aes"]), 600)
    dt = time.time() - t0
    check("b-0" in o and "m-0" in o and o[-1].split()[0] == "200000", "200 KB over AES-128-GCM, the same bytes as over http (%.0f s for both) (%r)" % (dt, o))
    o = sh("hget https://192.168.7.1:%d/big.bin -o /tmp/b3 ; cmp /tmp/b1 /tmp/b3 ; echo m-$status ; rm /tmp/b1 /tmp/b2 /tmp/b3" % ports["chacha"], 600)
    check("m-0" in o, "... and over ChaCha20-Poly1305 (%r)" % o)
    o = sh("hget https://192.168.7.1:%d/page.txt | wc -l ; echo q-$status" % ports["creq"])
    check(o[-1:] == ["q-0"] and o[0] == "20", "a server that asks for a client certificate gets none and answers (%r)" % o)
    o = sh("hget -v http://192.168.7.1:%d/to-https/%d/page.txt | wc -l ; echo h-$status" % (hp, ports["aes"]))
    check(o[-1:] == ["h-0"] and o[-2] == "20" and any("redirected to https://" in l for l in o), "a redirect from http to https is followed (%r)" % o)

    print("[tls] --- what is refused", flush=True)
    for n, host, want, what in (("wrong", "192.168.7.1", "the certificate is not for 192.168.7.1: it names other.example, *.other.example", "a certificate for another name"),
                                ("wrong", "b.a.other.example", "the certificate is not for b.a.other.example", "a name one label deeper than the wildcard"),
                                ("expired", "192.168.7.1", "expired.test's certificate expired on ", "an expired certificate"),
                                ("future", "192.168.7.1", "future.test's certificate is not valid before ", "a certificate not yet valid"),
                                ("unknown", "192.168.7.1", "unknown certificate authority: Unknown Root is not in /etc/ssl/cert.pem", "a certificate from an unknown CA"),
                                ("badsig", "192.168.7.1", "bad signature: ec.test's certificate is not signed by Test Intermediate", "a certificate with a bad signature"),
                                ("noca", "192.168.7.1", "Test Intermediate is not a certificate authority", "a certificate signed by one that is not a CA"),
                                ("tls12", "192.168.7.1", "TLS 1.3", "a server that speaks TLS 1.2 only"),
                                ("p256", "192.168.7.1", "handshake_failure", "a server without X25519 (P-256 only)")):
        o = sh("hget https://%s:%d/ > /tmp/x ; echo f-$status ; wc -c /tmp/x" % (host, ports[n]))
        t = "\n".join(o)
        check("f-1" in o and want in t and o[-1].split()[0] == "0", "refused: %s (%r)" % (what, [l for l in o if l.startswith("hget:")]))

    # handshake bytes left over at a key change (RFC 8446 5.1): refused,
    # and the server is told with the alert unexpected_message, sent in the
    # clear (the client has no key yet): record 21, fatal (2), 10
    sp = Splice(ports["ec"])
    o = sh("hget https://192.168.7.1:%d/ > /tmp/x ; echo f-$status ; wc -c /tmp/x" % sp.lport)
    t = "\n".join(o)
    t0 = time.time()
    while not sp.done and time.time() - t0 < 20:
        time.sleep(0.1)
    check("f-1" in o and "left over" in t and o[-1].split()[0] == "0" and bytes(sp.seen).endswith(b"\x15\x03\x03\x00\x02\x02\x0a"),
          "refused: handshake bytes behind the ServerHello in its record, before the keys change: the alert unexpected_message is sent (%r, the client's last bytes %s)"
          % ([l for l in o if l.startswith("hget:")], bytes(sp.seen)[-7:].hex()))
    sp.ls.close()

    o = sh("ps | grep -c hget")
    check(o == ["0"], "no hget left running (%r)" % o)
    r.end()
    httpd.shutdown()
    print("[tls] %d failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for p in procs + rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
