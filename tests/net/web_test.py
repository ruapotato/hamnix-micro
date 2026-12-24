#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""web_test.py BUILD_DIR MACHINE

Moving files and talking to the web (docs/net.md): hget, httpd, and scp
and sftp from a stock OpenSSH client.  One emulator on QEMU's user-mode
network; every server and client of the test is on 127.0.0.1, nothing
leaves this PC.

  hget     against a server of the test's own (raw sockets, so that every
           byte of an answer is the test's): a body with a length, a
           chunked one (extensions, a trailer), one that ends with the
           call, 204; redirects by full URL (with a name from /etc/ndb),
           by path and by a relative name; a loop of redirects; a redirect
           to https (followed; TLS itself is tests/net/tls_test.py's); 404;
           a body cut short; the Host header and the request line it sends;
           -o FILE with every byte value
  httpd    off until a listen line; then from this PC through a forwarded
           port: a file (length, type, the bytes), HEAD, a directory
           without its slash, with an index.html, a listing (names with
           spaces and markup, no dot files); ../ in every spelling stays
           inside the directory; a dot file, POST, a bad request line, a
           head that is too long, one that never ends; it runs as the user
           none (a private file is 403) unless -o
  scp, sftp (an image with /bin/ssh, a PC with OpenSSH): files copied both
           ways and compared, a directory with -r, sftp's ls, mkdir,
           rename, rm, rmdir; with a key that logs in as none: /tmp only

Exit status 0 if every check passed."""
import hashlib
import http.client
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
import runlevel_card as rc  # noqa: E402

B, MACHINE = os.path.abspath(sys.argv[1]), sys.argv[2]
W = os.path.join(B, "web-test")
rc.W = W
fails = 0
BIN = bytes((i * 7 + (i >> 8) * 13) & 255 for i in range(6000))      # every byte value, many times


def check(cond, msg):
    global fails
    print(("[web] ok: " if cond else "[web] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def out(o):
    # (without the ssh server's lines on the console: "sshd: ... logged in", "... has ended")
    return [l for l in o.split("\n") if l and not l.startswith("hamsh$ ") and l != "0 0 0" and not l.startswith("sshd: ")]


def free_ports(n):
    ss = []
    for _ in range(n):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        ss.append(s)
    ps = [s.getsockname()[1] for s in ss]
    for s in ss:
        s.close()
    return ps


class Web(threading.Thread):
    """The test's web server: one answer for each call, byte for byte."""

    def __init__(self):
        super().__init__(daemon=True)
        self.s = socket.socket()
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(16)
        self.port = self.s.getsockname()[1]
        self.seen = []                  # (request line, Host header) of each call
        self.start()

    def run(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        try:
            c.settimeout(20)
            d = b""
            while b"\r\n\r\n" not in d:
                x = c.recv(4096)
                if not x:
                    return
                d += x
            lines = d.split(b"\r\n")
            host = [l.split(b":", 1)[1].strip().decode() for l in lines if l.lower().startswith(b"host:")]
            self.seen.append((lines[0].decode(), host[0] if host else None, d))
            path = lines[0].split(b" ")[1].decode()
            p = self.port
            if path == "/plain":
                body = b"".join(b"line %04d of the plain page\n" % i for i in range(200))
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            elif path == "/bin":
                c.sendall(b"HTTP/1.1 200 OK\r\ncontent-length: %d\r\n\r\n" % len(BIN) + BIN)
            elif path == "/chunked":
                c.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                for piece in (b"first chunk\n", b"x" * 0x1A3 + b"\n", b"the last chunk\n"):
                    c.sendall(b"%X;ext=1\r\n" % len(piece) + piece + b"\r\n")
                    time.sleep(0.05)
                c.sendall(b"0\r\nX-Trailer: yes\r\n\r\n")
            elif path == "/close":
                c.sendall(b"HTTP/1.0 200 OK\r\n\r\nuntil the call ends\n" + b"y" * 3000 + b"\nend\n")
            elif path == "/continue":
                c.sendall(b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nafter\n")
            elif path == "/empty":
                c.sendall(b"HTTP/1.1 204 No Content\r\n\r\n")
            elif path == "/redir1":
                c.sendall(b"HTTP/1.1 302 Found\r\nLocation: /redir2\r\nContent-Length: 0\r\n\r\n")
            elif path == "/redir2":
                c.sendall(b"HTTP/1.1 301 Moved Permanently\r\nLOCATION:   http://webpc:%d/sub/rel?q=1\r\nContent-Length: 5\r\n\r\ngone\n" % p)
            elif path == "/sub/rel?q=1":
                c.sendall(b"HTTP/1.1 307 Temporary Redirect\r\nLocation: final.txt\r\n\r\n")
            elif path == "/sub/final.txt":
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 20\r\n\r\nthe end of the road\n")
            elif path == "/loop":
                c.sendall(b"HTTP/1.1 302 Found\r\nLocation: /loop\r\n\r\n")
            elif path == "/tohttps":
                c.sendall(b"HTTP/1.1 301 Moved Permanently\r\nLocation: https://192.168.7.1:1/secure\r\n\r\n")
            elif path == "/short":
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nonly forty bytes of the hundred promised")
            elif path == "/garbage":
                c.sendall(b"SSH-2.0-not-a-web-server\r\n")
            else:
                c.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 10\r\n\r\nnot here.\n")
        except OSError:
            pass
        finally:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()


def raw(port, data, wait=20, hold=False):
    """Bytes sent to the device's web server; everything it answers."""
    s = socket.create_connection(("127.0.0.1", port), timeout=30)
    s.sendall(data)
    s.settimeout(wait)
    got = b""
    try:
        while True:
            x = s.recv(65536)
            if not x:
                break
            got += x
    except OSError:
        pass
    s.close()
    return got


def get(port, path, method="GET"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    c.request(method, path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, dict((k.lower(), v) for k, v in r.getheaders()), body


def main():
    shutil.rmtree(W, ignore_errors=True)
    os.makedirs(W)
    web = Web()
    hport, sport = free_ports(2)
    has_ssh = os.path.exists(os.path.join(B, "user", "ssh")) and shutil.which("scp") and shutil.which("sftp") and shutil.which("ssh-keygen")
    nic = "user,net=192.168.7.0/24,host=192.168.7.1,hostfwd=tcp:127.0.0.1:%d-192.168.7.2:8080" % hport
    if has_ssh:
        nic += ",hostfwd=tcp:127.0.0.1:%d-192.168.7.2:22" % sport
    r = rc.Run(os.path.join(B, "sd.img"), ["-nic", nic])

    def sh(cmd, timeout=120):
        return out(r.sh(cmd, timeout))
    sh("netd &")
    o = sh("mount -a /srv/net /net ; echo 'sys=webpc ip=192.168.7.1' >> /etc/ndb ; echo n-$status")
    check(o[-1:] == ["n-0"], "netd runs; a name for this PC in /etc/ndb (%r)" % o)
    U = "http://192.168.7.1:%d" % web.port

    print("[web] --- hget", flush=True)
    o = sh("hget %s/plain | wc ; hget %s/plain | tail -1 ; echo p-$status" % (U, U))
    check(o == ["200 1200 5600", "line 0199 of the plain page", "p-0"], "hget: a page with a Content-Length, whole, on standard output (%r)" % o)
    req = web.seen[0] if web.seen else ("", "", b"")
    check(req[0] == "GET /plain HTTP/1.1" and req[1] == "192.168.7.1:%d" % web.port and b"Connection: close" in req[2],
          "... its request: `GET /plain HTTP/1.1`, Host with the port, Connection: close (%r)" % (req[:2],))
    o = sh("hget %s/chunked | wc ; hget %s/chunked -o /tmp/ch ; head -1 /tmp/ch ; tail -1 /tmp/ch" % (U, U))
    check(o == ["3 6 447", "first chunk", "the last chunk"], "hget: a chunked body (chunk extensions, a trailer): the chunks' data and nothing else (%r)" % o)
    o = sh("hget %s/close | wc -c ; hget %s/close | tail -1 ; hget %s/continue ; hget %s/empty ; echo e-$status" % (U, U, U, U))
    check(o == ["3025", "end", "after", "e-0"], "hget: a body that ends with the call; an answer after `100 Continue`; 204 (%r)" % o)
    n0 = len(web.seen)
    o = sh("hget -v %s/redir1 ; echo r-$status" % U)
    hops = [s[0].split(" ")[1] for s in web.seen[n0:]]
    o = [l for l in o if not re.match(r"hget: \d+ bytes in \d+ ms$", l)]      # -v's last line (2026-12-13)
    check(o[-2:] == ["the end of the road", "r-0"] and hops == ["/redir1", "/redir2", "/sub/rel?q=1", "/sub/final.txt"] and web.seen[-1][1] == "webpc:%d" % web.port,
          "hget: three redirects followed: a path, a full URL whose host is a name of /etc/ndb (through /net/cs), a name beside the page (%r, Host %r)" % (hops, web.seen[-1][1]))
    n0 = len(web.seen)
    o = sh("hget %s/loop ; echo l-$status" % U)
    check(o[-1] == "l-1" and "more than five redirects" in o[0] and len(web.seen) - n0 == 6, "hget: a redirect to itself is given up after five (%r, %d calls)" % (o, len(web.seen) - n0))
    n0 = len(web.seen)
    o = sh("hget -v %s/tohttps ; echo h1-$status ; hget ftp://192.168.7.1/x ; echo h3-$status" % U)
    t = "\n".join(o)
    check("h1-1" in o and "h3-1" in o and "redirected to https://192.168.7.1:1/secure" in t and "the clock is not set" in t and "not an http:// or https:// URL" in t
          and len(web.seen) - n0 == 1, "hget: a redirect to https is followed (since 2026-12-13 there is TLS: tests/net/tls_test.py; refused here only because this emulator's clock is not set); another scheme is refused (%r)" % o[-4:])
    o = sh("hget %s/nothing ; echo a-$status ; hget %s/short | wc -c ; hget %s/short > /dev/null ; echo s-$status ; hget %s/garbage ; echo g-$status ; hget http://192.168.7.1:1/ ; echo c-$status ; hget http://nosuchname/ ; echo d-$status"
           % (U, U, U, U), 240)
    t = "\n".join(o)
    check("hget: %s/nothing: 404 Not Found" % U in o and "a-1" in o and "hget: 192.168.7.1: connection refused" in o and "40" in o and "s-1" in o and "ended before its announced length" in t and "g-1" in o and "not HTTP/1.x" in t and "c-1" in o and "d-1" in o,
          "hget: 404 (its status line, no body, status 1), a body cut short (said, status 1), an answer that is not HTTP, a port nobody listens on, a name nobody knows (%r)" % o)
    o = sh("mkdir /tmp/web ; hget %s/bin -o /tmp/web/bin.dat ; echo o-$status ; wc -c /tmp/web/bin.dat" % U)
    check(o[:1] == ["o-0"] and o[-1].split()[0] == "6000", "hget -o FILE: 6000 bytes of every value written to a file (%r)" % o)

    print("[web] --- httpd", flush=True)
    try:
        s = socket.create_connection(("127.0.0.1", hport), timeout=10)
        s.settimeout(10)
        first = s.recv(100)
        s.close()
    except OSError:
        first = b""
    check(first == b"", "httpd is off by default: a call to port 8080 gets nothing")
    sh("echo '<h1>index of sub</h1>' > /tmp/web/page.html ; mkdir /tmp/web/sub /tmp/web/plain ; echo '<p>the index</p>' > /tmp/web/sub/index.html ; echo inner > /tmp/web/sub/in.txt")
    sh("echo spaced > '/tmp/web/plain/a name with spaces.txt' ; echo markup > '/tmp/web/plain/a<b>&c.txt' ; echo hidden > /tmp/web/.secret ; echo hidden > /tmp/web/plain/.dot ; mkdir /tmp/web/plain/deeper")
    o = sh("echo 'listen tcp 8080 raw /bin/httpd /tmp/web' > /net/ipifc ; echo l-$status")
    check(o == ["l-0"], "a listen line written to /net/ipifc starts the service (%r)" % o)
    st, h, body = get(hport, "/bin.dat")
    check(st == 200 and body == BIN and h.get("content-length") == "6000" and h.get("content-type") == "application/octet-stream" and h.get("connection") == "close",
          "httpd: the file hget fetched, read back from this PC: the 6000 bytes, their length, a type (%s, %d bytes, %r)" % (st, len(body), h.get("content-type")))
    st, h, body = get(hport, "/page.html", "HEAD")
    st2, h2, body2 = get(hport, "/page.html")
    check(st == 200 and body == b"" and h.get("content-length") == "22" and h.get("content-type") == "text/html; charset=utf-8" and body2 == b"<h1>index of sub</h1>\n",
          "httpd: HEAD gives the headers alone (length 22, text/html), GET the page (%s %r %r)" % (st, h.get("content-length"), body2))
    st, h, body = get(hport, "/sub")
    st2, h2, body2 = get(hport, "/sub/")
    check(st == 301 and h.get("location") == "/sub/" and st2 == 200 and body2 == b"<p>the index</p>\n", "httpd: a directory without its slash is redirected to it; with an index.html it sends that (%s %r %s)" % (st, h.get("location"), st2))
    st, h, body = get(hport, "/plain/")
    t = body.decode("utf-8", "replace")
    names = re.findall(r'<li><a href="([^"]*)">([^<]*(?:&[a-z]+;[^<]*)*)</a></li>', t)
    check(st == 200 and h.get("content-type") == "text/html; charset=utf-8" and sorted(names) == sorted([("../", "../"), ("a%20name%20with%20spaces.txt", "a name with spaces.txt"),
          ("a%3Cb%3E%26c.txt", "a&lt;b&gt;&amp;c.txt"), ("deeper/", "deeper/")]) and ".dot" not in t,
          "httpd: a directory without an index is listed: names escaped in the text and in the links, a directory with its slash, no dot file (%r)" % names)
    st, h, body = get(hport, "/plain/a%20name%20with%20spaces.txt")
    st2, h2, body2 = get(hport, "/plain/a%3Cb%3E%26c.txt?x=1")
    check(st == 200 and body == b"spaced\n" and h.get("content-type") == "text/plain; charset=utf-8" and st2 == 200 and body2 == b"markup\n", "httpd: the listing's links work (%XX decoded; a query is ignored)")
    st, h, body = get(hport, "/")
    check(st == 200 and b"bin.dat" in body and b".secret" not in body and b"../" not in body, "httpd: the root's listing has no ../ and no dot file")
    # nothing above the directory: /etc/passwd in every spelling
    esc = ["/../etc/passwd", "/../../../etc/passwd", "/sub/../../etc/passwd", "/%2e%2e/etc/passwd", "/%2E%2E/%2e%2e/etc/passwd", "/sub/..%2f..%2fetc/passwd",
           "/..%2fetc%2fpasswd", "//etc/passwd", "/./.././etc/passwd", "/sub/%2e%2e/%2e%2e/%2e%2e/etc/passwd", "/..", "/sub/../..",
           "http://x/../etc/passwd", "http://x/%2e%2e/%2e%2e/etc/passwd", "http://x//etc/passwd", "/sub/.%2e/.%2E/etc/passwd"]
    leaks = []
    codes = []
    for p in esc:
        got = raw(hport, b"GET %s HTTP/1.1\r\nHost: x\r\n\r\n" % p.encode())
        codes.append(got[9:12].decode("latin-1"))
        if b"live:" in got or b"none:x" in got or not got.startswith(b"HTTP/1.1 "):
            leaks.append(p)
    check(not leaks and all(c in ("404", "200", "301") for c in codes) and codes[0] == "404",
          "httpd: ../ in sixteen spellings (plain, %%2e%%2e, %%2f, doubled slashes, the absolute form http://host/...) never leaves the directory: no /etc/passwd, answers %r" % sorted(set(codes)))
    got = [raw(hport, b"GET /.secret HTTP/1.1\r\n\r\n")[:12], raw(hport, b"GET /plain/.dot HTTP/1.1\r\n\r\n")[:12], raw(hport, b"GET /nothing HTTP/1.1\r\n\r\n")[:12],
           raw(hport, b"GET /page.html/ HTTP/1.1\r\n\r\n")[:12], raw(hport, b"GET /sub/%00 HTTP/1.1\r\n\r\n")[:12]]
    check(got == [b"HTTP/1.1 404"] * 4 + [b"HTTP/1.1 400"], "httpd: a dot file, a name that is not there and a file with a slash behind it are 404; %%00 is 400 (%r)" % got)
    p1 = raw(hport, b"POST /page.html HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc")
    p2 = raw(hport, b"PUT /new.txt HTTP/1.1\r\nContent-Length: 3\r\n\r\nabc")
    p3 = raw(hport, b"DELETE /page.html HTTP/1.1\r\n\r\n")
    o = sh("ls /tmp/web | grep -c . ; cat /tmp/web/page.html")
    check(all(x.startswith(b"HTTP/1.1 405") and b"Allow: GET, HEAD" in x for x in (p1, p2, p3)) and o == ["4", "<h1>index of sub</h1>"],
          "httpd: POST, PUT and DELETE are 405 with Allow: GET, HEAD; nothing was made, changed or removed")
    b1 = raw(hport, b"hello\r\n\r\n")
    b2 = raw(hport, b"GET /page.html\r\n\r\n")
    b3 = raw(hport, b"GET /page.html HTTP/1.1\r\nX-Long: " + b"a" * 3000 + b"\r\n\r\n")
    t0 = time.monotonic()
    b4 = raw(hport, b"GET /page.html HTTP/1.1\r\nHost: never-finished", wait=40)
    dt = time.monotonic() - t0
    check(b1.startswith(b"HTTP/1.1 400") and b2.startswith(b"HTTP/1.1 400") and b3.startswith(b"HTTP/1.1 431") and b4.startswith(b"HTTP/1.1 408") and dt < 35,
          "httpd: not a request and a request without its version are 400, a head over 2 KB is 431, one that never ends is 408 after its 10 s (%.0f s here) (%r)" % (dt, [x[9:12] for x in (b1, b2, b3, b4)]))
    # whom it runs as: none unless -o
    o = sh("echo private > /tmp/web/own.txt ; chmod 600 /tmp/web/own.txt ; echo n-$status")
    st, h, body = get(hport, "/own.txt")
    o2 = sh("echo 'unlisten 8080' > /net/ipifc ; echo 'listen tcp 8080 raw /bin/httpd -o /tmp/web' > /net/ipifc ; echo o-$status")
    st2, h2, body2 = get(hport, "/own.txt")
    check(o == ["n-0"] and st == 403 and b"private" not in body and o2 == ["o-0"] and st2 == 200 and body2 == b"private\n",
          "httpd runs as the user none: a file of the owner's that others may not read is 403; httpd -o (the host owner) serves it (%s %s)" % (st, st2))
    o = sh("echo 'unlisten 8080' > /net/ipifc ; echo u-$status ; ps | grep -c httpd")
    try:
        s = socket.create_connection(("127.0.0.1", hport), timeout=10)
        s.settimeout(10)
        s.sendall(b"GET / HTTP/1.1\r\n\r\n")
        after = s.recv(100)
        s.close()
    except OSError:
        after = b""
    check(o[:1] == ["u-0"] and o[-1] == "0" and after == b"", "unlisten: the service is off again, no httpd is left running (%r)" % o)

    if not has_ssh:
        print("[web] info: no /bin/ssh in this image, or no scp, sftp and ssh-keygen on this PC: scp and sftp are not tried", flush=True)
    else:
        print("[web] --- scp and sftp from this PC's OpenSSH", flush=True)
        kd = os.path.join(W, "keys")
        os.makedirs(kd)
        for nm in ("pc", "guest"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "web-" + nm, "-f", os.path.join(kd, nm)], check=True)

        def pub(nm):
            return " ".join(open(os.path.join(kd, nm + ".pub")).read().split()[:2])
        o = sh("mkdir /etc/ssh ; echo '%s' > /etc/ssh/authorized_keys ; echo 'user=none %s' >> /etc/ssh/authorized_keys ; grep -c ssh-ed25519 /etc/ssh/authorized_keys" % (pub("pc"), pub("guest")))
        check(o[-1:] == ["2"], "two keys in authorized_keys: the owner's and one that logs in as none")
        opts = ["-F", "/dev/null", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
                "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120"]
        loc = os.path.join(W, "pc")
        os.makedirs(os.path.join(loc, "tree", "inner"))
        big = bytes((i * 31 + (i >> 7)) & 255 for i in range(70001))
        open(os.path.join(loc, "big.bin"), "wb").write(big)
        open(os.path.join(loc, "empty"), "wb").close()
        open(os.path.join(loc, "tree", "one.txt"), "w").write("one\n")
        open(os.path.join(loc, "tree", "inner", "two.txt"), "w").write("two\n" * 500)
        open(os.path.join(loc, "tree", "inner", "A long name, with a comma.text"), "w").write("long\n")
        # modes of their own (scp gives a new file and directory the mode of
        # its source; this PC's umask is not the test's business)
        for d, ds, fs in os.walk(loc):
            for x in ds:
                os.chmod(os.path.join(d, x), 0o755)
            for x in fs:
                os.chmod(os.path.join(d, x), 0o644)

        # OpenSSH sees a home of the test's own: nothing of this PC's ~/.ssh
        # is read or written
        env = dict(os.environ, HOME=os.path.join(W, "home"))
        os.makedirs(env["HOME"])

        def run(prog, key, *words, inp=None, tmo=600):
            argv = [prog, "-P", str(sport), "-i", os.path.join(kd, key)] + opts + list(words)
            try:
                p = subprocess.run(argv, input=inp, capture_output=True, timeout=tmo, cwd=loc, env=env)
            except subprocess.TimeoutExpired as e:
                return None, (e.stdout or b"").decode("latin-1"), "timeout " + (e.stderr or b"").decode("latin-1")[-300:]
            return p.returncode, p.stdout.decode("latin-1"), p.stderr.decode("latin-1")
        H = "hamnix@127.0.0.1"
        t0 = time.monotonic()
        rc1, o1, e1 = run("scp", "pc", "big.bin", "empty", H + ":/tmp/")
        dt = time.monotonic() - t0
        o = sh("wc -c /tmp/big.bin /tmp/empty ; ls -l /tmp/big.bin")
        if rc1 != 0:
            print("[web] info: scp to the device: %r %r" % (rc1, e1[-400:]), flush=True)
        check(rc1 == 0 and o[0].split()[0] == "70001" and o[1].split()[0] == "0" and " hmicro " in o[-1],
              "scp (stock OpenSSH: the sftp protocol) copies two files to the device: 70001 bytes and none, the owner's (%.0f s) (%r)" % (dt, o[:2]))
        rc0, o0, e0 = run("scp", "pc", "-O", "empty", H + ":/tmp/old-protocol")
        o = sh("ls /tmp | grep -c old-protocol")
        check(rc0 not in (0, None) and o == ["0"], "scp -O (the old protocol, a program scp on the device) is not taken: status %r, %r" % (rc0, e0.strip()[-120:]))
        rc2, o2, e2 = run("scp", "pc", H + ":/tmp/big.bin", "back.bin")
        try:
            back = open(os.path.join(loc, "back.bin"), "rb").read()
        except OSError:
            back = b""
        if rc2 != 0:
            print("[web] info: scp from the device: %r %r" % (rc2, e2[-400:]), flush=True)
        check(rc2 == 0 and back == big, "scp copies it back: the 70001 bytes are the same (sha256 %s)" % hashlib.sha256(back).hexdigest()[:16])
        rc3, o3, e3 = run("scp", "pc", "-r", "tree", H + ":/tmp/")
        rc4, o4, e4 = run("scp", "pc", "-r", H + ":/tmp/tree", "tree-back")
        same = True
        for d, _, fs in os.walk(os.path.join(loc, "tree")):
            for f in fs:
                a = os.path.join(d, f)
                bpath = os.path.join(loc, "tree-back", os.path.relpath(a, os.path.join(loc, "tree")))
                same = same and os.path.exists(bpath) and open(a, "rb").read() == open(bpath, "rb").read()
        o = sh("ls /tmp/tree /tmp/tree/inner")
        if not (rc3 == 0 and rc4 == 0):
            print("[web] info: scp -r: %r %r %r %r" % (rc3, e3[-300:], rc4, e4[-300:]), flush=True)
        check(rc3 == 0 and rc4 == 0 and same and "A long name, with a comma.text" in o, "scp -r: a directory with a directory in it, there and back, every file the same (%r)" % o)
        batch = b"pwd\nls -l /tmp/tree\nmkdir /tmp/made\nput big.bin /tmp/made/b.bin\nrename /tmp/made/b.bin /tmp/made/c.bin\nget /tmp/made/c.bin got.bin\nls /tmp/made\nrm /tmp/made/c.bin\nrmdir /tmp/made\nls /tmp/made\n"
        rc5, o5, e5 = run("sftp", "pc", "-b", "-", H, inp=batch)
        try:
            got = open(os.path.join(loc, "got.bin"), "rb").read()
        except OSError:
            got = b""
        o = sh("ls /tmp | grep -c made")
        if got != big or rc5 is None:
            print("[web] info: sftp -b: %r %r got %d bytes" % (rc5, e5[-400:], len(got)), flush=True)
        check("Remote working directory: /home" in o5 and re.search(r"^-rw-r--r-- .* one.txt$", o5, re.M) and re.search(r"^drwxr-xr-x .* inner$", o5, re.M) and "/tmp/made/c.bin" in o5
              and got == big and o == ["0"],
              "sftp -b: pwd (the home directory), ls -l, mkdir, put, rename, get (the same bytes), rm, rmdir; the directory is gone afterwards (%r)" % o5.split("\n"))
        # a listing longer than one answer (readdir answers in parts)
        sh("mkdir /tmp/many ; for i in range(90) { touch /tmp/many/f$i }")
        rc13, o13, e13 = run("sftp", "pc", "-b", "-", H, inp=b"ls -1 /tmp/many\n")
        seen = sorted(set(re.findall(r"\bf(\d+)\b", o13)), key=int)
        check(rc13 == 0 and seen == [str(i) for i in range(90)], "sftp: a directory of 90 names is listed whole (%r, %d names)" % (rc13, len(seen)))
        # the user none
        rc6, o6, e6 = run("scp", "guest", "tree/one.txt", H + ":/tmp/from-guest.txt")
        rc7, o7, e7 = run("scp", "guest", "tree/one.txt", H + ":/etc/from-guest.txt")
        rc8, o8, e8 = run("scp", "guest", H + ":/etc/ssh/authorized_keys", "ak-copy")
        rc9, o9, e9 = run("scp", "guest", "tree/one.txt", H + ":/tmp/big.bin")
        rc10, o10, e10 = run("scp", "guest", H + ":/tmp/big.bin", "guest-big.bin")
        rc11, o11, e11 = run("sftp", "guest", "-b", "-", H, inp=b"pwd\nrm /tmp/big.bin\n")
        o = sh("ls -l /tmp/from-guest.txt ; ls /etc | grep -c guest ; wc -c /tmp/big.bin ; chmod 600 /etc/ssh/authorized_keys")
        check(rc6 == 0 and " none " in o[0] and o[1] == "0" and o[2].split()[0] == "70001" and rc7 not in (0, None) and rc9 not in (0, None) and rc11 not in (0, None)
              and "ermission denied" in (e7 + e9 + e11) and "Remote working directory: /tmp" in o11 and rc10 == 0,
              "scp and sftp with the key that logs in as none: a file copied into /tmp is none's; /etc, writing over and removing the owner's file are refused "
              "(`Permission denied`); what everybody may read is copied out; its home is /tmp (%r)" % o[:3])
        rc12, o12, e12 = run("scp", "guest", H + ":/etc/ssh/authorized_keys", "ak-copy2")
        check(rc8 == 0 and rc12 not in (0, None) and not os.path.exists(os.path.join(loc, "ak-copy2")),
              "... and a file the owner then makes private (chmod 600) is no longer copied out by none (before: status %r; after: %r)" % (rc8, rc12))
    o = sh("ps | grep -c -e sftpd -e httpd -e ' ssh$' ; cat /dev/user")
    check(o == ["0", "hmicro"], "afterwards no sftpd, httpd or ssh session is left running (%r)" % o)
    # 9P by hand on netd's connection (p9test -x: messages the kernel's client never sends), as phone_test.py
    # does to phoned: netd's request code was the same.  Last: the connection is the one every mount of
    # /srv/net shares, and p9test's closing Tversion drops their fids (/net is of no use afterwards).
    o = sh("p9test -x net ipifc ; ps | grep ' netd$' | grep -c ' proc '")
    check("p9x walk: Rerror bad 9P message" in o and "p9x write: Rerror bad 9P message" in o and "p9x after: Rversion" in o and o[-1] == "1",
          "9P written by hand to /srv/net: a Twalk of 200 names and a Twrite of 22 bytes are answered with an error, and netd still answers (%r)" % o[-4:])
    r.end()
    print("[web] %d failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
