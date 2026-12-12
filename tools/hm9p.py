#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hm9p.py -- reach a Hamnix Micro device's files from a PC with 9P2000:
over the USB port's 9P line, or its console serial line.  Python standard
library only.

    hm9p.py ls /                        the device's files, in one line
    hm9p.py mount ~/hm                  ... as a directory of this PC (FUSE, no root)

With no --tty, --cmd, --tcp or --bridge the device is looked for: the
serial port of a plugged-in Hamnix Micro whose USB interface is named
"Hamnix Micro 9P", which is there when the device's USB port offers its 9P
line (on the device: `usb set serial 9p`, which serves /; or `exportfs
DIR &` in a shell, which serves that shell's namespace: docs/9p.md).  It
is used as `--tty PORT --raw`.

    hm9p.py --tty /dev/ttyUSB0 ls /dev
    hm9p.py --tty /dev/ttyUSB0 cat /proc/version
    hm9p.py --tty /dev/ttyUSB0 write /dev/gpio/47 1        (text + newline)
    hm9p.py --tty /dev/ttyUSB0 put local.txt /tmp/remote.txt
    hm9p.py --tty /dev/ttyUSB0 get /tmp/remote.txt local.txt
    hm9p.py --tty /dev/ttyUSB0 rm /tmp/remote.txt
    hm9p.py --tty /dev/ttyUSB0 mkdir /tmp/d
    hm9p.py --tty /dev/ttyUSB0 stat /bin/hamsh

The device must be at its shell prompt.  The tool types `exportfs
/dev/console` there, which turns the console line into a 9P connection
(user/progs/exportfs.ad, docs/9p.md), does what was asked, and ends the
session with four zero bytes, after which the shell has its console back.
Several commands can be given in one session, separated by a lone `--`.

--root DIR     export DIR of the device instead of /
--baud N       line speed for --tty (115200)
--cmd 'PROG ARGS...'   instead of --tty: start PROG and talk to its standard
               input and output (an emulator whose serial port is on stdio)
--tcp HOST:PORT        instead of --tty: a TCP socket that carries the serial
               line (an emulator's, or a serial-to-network bridge)
--bridge PATH | tcp:PORT
               instead of --tty: the 9P socket of a running tools/hmterm.py
               (`hmterm.py --tty ... --9p PATH`), which shares the console
               line between its terminal and this: nothing is typed, the
               shell there is not disturbed.
--no-start     exportfs is already serving (do not type the command)
--raw          the line carries nothing but 9P: the USB port's 9P line of a
               device whose USB functions include 9p (`usb set serial 9p`;
               exportfs serves on /dev/usb/9p, docs/usb.md):
                   hm9p.py --tty /dev/ttyACM1 --raw ls /dev
               (which ttyACM is it: the second, or the one whose interface
               string is "Hamnix Micro 9P": ls /dev/serial/by-id/)
--listen tcp:PORT | PATH
               with --raw: no commands; relay 9P between the line and the
               clients of a socket, one at a time, for Linux's own 9P client:
                   hm9p.py --tty /dev/ttyACM1 --raw --listen tcp:5640 &
                   mount -t 9p -o trans=tcp,port=5640,version=9p2000,msize=8192,cache=none,access=any 127.0.0.1 /mnt/hm
               (mount needs root.)  A device whose server takes messages
               shorter than 4096 bytes (the Feather's: 1048) is announced
               as 4096, which Linux insists on; its I/O unit in Ropen keeps
               the client's reads and writes short enough.
--idle N       seconds this program may stay silent before the device takes
               its console back (exportfs -t N; the device's default is 30,
               0 = no limit)
--key PATH     authenticate with this ed25519 key (OpenSSH's private key
               file, or its .pub with the key in ssh-agent): the device runs
               `exportfs -a`, which takes keys listed in its
               /etc/ssh/authorized_keys.  The signature is made by
               `ssh-keygen -Y sign -n hamnix-9p` (docs/9p.md, "Authentication")

mount DIR      (a command, alone) the device's tree at the directory DIR of
               this PC until Ctrl-C or `fusermount3 -u DIR`: a FUSE file
               system (tools/hmfuse.py; fusermount3 or fusermount, no
               root).  ls, cat, cp, an editor, a file manager work there;
               one request at a time; nothing is cached.  On the console
               line (--tty without --raw) the console is the mount's for
               as long as it lasts.

cpu [DIR] [-c CMD]
               with --tcp ADDR[:17013] --key KEY: a shell on the device with
               DIR (default .) at /mnt/term and this terminal as its console
               (Plan 9's cpu; tools/hmcpu.py, docs/9p.md "Network mounts and cpu")

If this program is interrupted or fails, it still sends the four zero bytes
on its way out; if it is killed outright (or the cable is pulled), the
device notices the silence after the idle time and its console is a
console again.

As a module: Session(transport) gives a 9P client (class Client) after
start(); tests/9p/host_test.py uses it.
"""
import base64
import os
import select
import struct
import subprocess
import sys
import time

TVERSION, TAUTH, TATTACH, RERROR, TFLUSH, TWALK, TOPEN, TCREATE, TREAD, TWRITE, TCLUNK, TREMOVE, TSTAT = \
    100, 102, 104, 107, 108, 110, 112, 114, 116, 118, 120, 122, 124
AUTH_NS = "hamnix-9p"           # lib/auth9p.ad: the signature's namespace
NOFID = 0xFFFFFFFF
DMDIR = 0x80000000
BANNER = b"until four zero bytes arrive"
ENDED = b"the console is a console again"


class P9Error(Exception):
    pass


class Transport:
    """Bytes both ways with a timeout: a tty, or a child process's stdio."""

    def __init__(self, rfd, wfd, proc=None):
        self.rfd, self.wfd, self.proc = rfd, wfd, proc
        self.pending = b""
        self.log = bytearray()          # everything received, for diagnosis

    @classmethod
    def tty(cls, path, baud=115200):
        import termios
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY)
        a = termios.tcgetattr(fd)
        speed = getattr(termios, "B%d" % baud)
        a[0] = 0                                        # iflag: no translation, no XON/XOFF
        a[1] = 0                                        # oflag
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[3] = 0                                        # lflag: raw
        a[4] = a[5] = speed
        a[6][termios.VMIN] = 1
        a[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, a)
        return cls(fd, fd)

    @classmethod
    def tcp(cls, hostport):
        import socket
        host, port = hostport.rsplit(":", 1)
        for _ in range(200):                            # an emulator may still be starting
            try:
                sk = socket.create_connection((host, int(port)), timeout=5)
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise P9Error("cannot connect to %s" % hostport)
        sk.setblocking(True)
        t = cls(sk.fileno(), sk.fileno())
        t.sock = sk                                     # keeps the descriptor open
        return t

    @classmethod
    def command(cls, argv):
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, bufsize=0)
        return cls(p.stdout.fileno(), p.stdin.fileno(), p)

    def write(self, data):
        while data:
            n = os.write(self.wfd, data)
            data = data[n:]

    def _fill(self, timeout):
        r, _, _ = select.select([self.rfd], [], [], timeout)
        if not r:
            return False
        d = os.read(self.rfd, 4096)
        if not d:
            raise P9Error("the line was closed")
        self.pending += d
        self.log += d
        return True

    def read_exact(self, n, timeout=10.0):
        end = time.monotonic() + timeout
        while len(self.pending) < n:
            left = end - time.monotonic()
            if left <= 0 or not self._fill(left):
                raise P9Error("timeout: wanted %d bytes, have %d" % (n, len(self.pending)))
        d, self.pending = self.pending[:n], self.pending[n:]
        return d

    def read_until(self, marker, timeout=20.0):
        end = time.monotonic() + timeout
        while marker not in self.pending:
            left = end - time.monotonic()
            if left <= 0 or not self._fill(left):
                raise P9Error("timeout waiting for %r; last received: %r" % (marker, bytes(self.pending[-200:])))
        i = self.pending.index(marker) + len(marker)
        d, self.pending = self.pending[:i], self.pending[i:]
        return d

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        elif hasattr(self, "sock"):
            self.sock.close()
        else:
            os.close(self.rfd)


def _s(b):
    return struct.pack("<H", len(b)) + b


def sshsig(key, msg):
    """An OpenSSH signature (the binary SSHSIG blob) of msg with key, made by
    ssh-keygen -Y sign: a key file, or a .pub whose key is in ssh-agent."""
    p = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", key, "-n", AUTH_NS, "-q"],
                       input=msg, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise P9Error("ssh-keygen -Y sign: " + p.stderr.decode("utf-8", "replace").strip())
    arm = p.stdout.decode().splitlines()
    return base64.b64decode("".join(l for l in arm if l and not l.startswith("-----")))


class Client:
    """A 9P2000 client: one request at a time, tag 1.  With `key`, it
    authenticates first (Tauth, the device's challenge signed with the key:
    lib/auth9p.ad)."""

    def __init__(self, tr, msize=8192, key=None, uname=b"pc"):
        self.tr = tr
        self.nextfid = 1
        self.calls = 0
        self.iounit = 0                 # of the last open or create (0: msize - 24)
        r = self._rpc(TVERSION, struct.pack("<I", msize) + _s(b"9P2000"), tag=0xFFFF)
        self.msize, = struct.unpack_from("<I", r, 0)
        vl, = struct.unpack_from("<H", r, 4)
        if r[6:6 + vl] != b"9P2000":
            raise P9Error("the server speaks %r" % r[6:6 + vl])
        afid = NOFID
        if key:
            afid = 0x7FFFFFF0
            # the device's first nonce seeds its random generator, and a
            # signature takes it over a second to check: more than the
            # usual 10 s may pass in an emulator
            self._rpc(TAUTH, struct.pack("<I", afid) + _s(uname) + _s(b""), timeout=60.0)
            r = self._rpc(TREAD, struct.pack("<IQI", afid, 0, 128))
            n, = struct.unpack_from("<I", r, 0)
            ch = r[4:4 + n]
            pre = b"hamnix-9p ed25519 v1 "
            if not ch.startswith(pre) or len(ch) < len(pre) + 64:
                raise P9Error("auth: the server's challenge is %r" % ch[:40])
            nonce = ch[len(pre):len(pre) + 64]
            sig = sshsig(key, b"hamnix-9p auth v1\n" + nonce + b"\n" + uname + b"\n" + b"\n")
            self._rpc(TWRITE, struct.pack("<IQI", afid, 0, len(sig)) + sig, timeout=60.0)
        try:
            self._rpc(TATTACH, struct.pack("<II", 0, afid) + _s(uname) + _s(b""))
        finally:
            if key:
                self._rpc(TCLUNK, struct.pack("<I", afid))

    def _rpc(self, t, body, tag=1, timeout=10.0):
        msg = struct.pack("<IBH", 7 + len(body), t, tag) + body
        self.tr.write(msg)
        self.calls += 1
        size, rt, rtag = struct.unpack("<IBH", self.tr.read_exact(7, timeout))
        if size < 7 or size > 65536:
            raise P9Error("a reply of %d bytes: not 9P" % size)
        r = self.tr.read_exact(size - 7, timeout)
        if rt == RERROR:
            n, = struct.unpack_from("<H", r, 0)
            raise P9Error(r[2:2 + n].decode("utf-8", "replace"))
        if rt != t + 1 or rtag != tag:
            raise P9Error("reply type %d tag %d to request type %d" % (rt, rtag, t))
        return r

    def walk(self, path):
        """A new fid for `path`; returns (fid, qid type of the last element)."""
        names = [n.encode() for n in path.split("/") if n]
        fid = self.nextfid
        self.nextfid += 1
        r = self._rpc(TWALK, struct.pack("<IIH", 0, fid, len(names)) + b"".join(_s(n) for n in names))
        nq, = struct.unpack_from("<H", r, 0)
        if nq != len(names):
            raise P9Error("%s: file does not exist" % path)
        qt = 0x80 if nq == 0 else r[2 + 13 * (nq - 1)]
        return fid, qt

    def clunk(self, fid):
        self._rpc(TCLUNK, struct.pack("<I", fid))

    def _io(self, r):
        """The most one read or write may move: the I/O unit the open (or create) reply `r` gave, if it gave one."""
        u, = struct.unpack_from("<I", r, 13)
        self.iounit = min(u, self.msize - 24) if u else self.msize - 24
        return self.iounit

    def _read_fid(self, fid, unit=None):
        out = b""
        unit = unit or self.msize - 24
        while True:
            r = self._rpc(TREAD, struct.pack("<IQI", fid, len(out), unit))
            n, = struct.unpack_from("<I", r, 0)
            if n == 0:
                return out
            out += r[4:4 + n]

    def read(self, path):
        fid, qt = self.walk(path)
        try:
            return self._read_fid(fid, self._io(self._rpc(TOPEN, struct.pack("<IB", fid, 0))))
        finally:
            self.clunk(fid)

    @staticmethod
    def _stat(b):
        """One stat record (after its size[2]) as a dict."""
        typ, dev, qt, qv, qp, mode, atime, mtime, length = struct.unpack_from("<HIBIQIIIQ", b, 0)
        nl, = struct.unpack_from("<H", b, 39)
        return {"name": b[41:41 + nl].decode("utf-8", "replace"), "mode": mode, "length": length,
                "qtype": qt, "qpath": qp, "dir": bool(mode & DMDIR)}

    def ls(self, path):
        """The stat records of a directory's entries."""
        data = self.read(path)
        out, o = [], 0
        while o + 2 <= len(data):
            sz, = struct.unpack_from("<H", data, o)
            out.append(self._stat(data[o + 2:o + 2 + sz]))
            o += 2 + sz
        return out

    def stat(self, path):
        fid, _ = self.walk(path)
        try:
            r = self._rpc(TSTAT, struct.pack("<I", fid))
            return self._stat(r[4:])
        finally:
            self.clunk(fid)

    def write(self, path, data, create=True):
        """Replace the contents of `path` (created if missing)."""
        try:
            fid, _ = self.walk(path)
            unit = self._io(self._rpc(TOPEN, struct.pack("<IB", fid, 1 | 0x10)))
        except P9Error:
            if not create:
                raise
            d, _, name = path.rstrip("/").rpartition("/")
            fid, _ = self.walk(d)
            unit = self._io(self._rpc(TCREATE, struct.pack("<I", fid) + _s(name.encode()) + struct.pack("<IB", 0o644, 1)))
        try:
            off = 0
            while off < len(data):
                chunk = data[off:off + unit]
                r = self._rpc(TWRITE, struct.pack("<IQI", fid, off, len(chunk)) + chunk)
                n, = struct.unpack_from("<I", r, 0)
                if n == 0:
                    raise P9Error("%s: nothing written" % path)
                off += n
        finally:
            self.clunk(fid)

    def mkdir(self, path):
        d, _, name = path.rstrip("/").rpartition("/")
        fid, _ = self.walk(d)
        try:
            self._rpc(TCREATE, struct.pack("<I", fid) + _s(name.encode()) + struct.pack("<IB", DMDIR | 0o755, 0))
        finally:
            self.clunk(fid)

    def remove(self, path):
        fid, _ = self.walk(path)
        self._rpc(TREMOVE, struct.pack("<I", fid))


class Session:
    """exportfs on the device's console, from its start to its end."""

    def __init__(self, tr):
        self.tr = tr
        self.client = None

    def start(self, root="/", type_command=True, timeout=20.0, idle=None, key=None, auth=False):
        """`auth` (or a key): the device runs `exportfs -a`; `key` signs."""
        if type_command:
            opt = b"" if idle is None else b"-t %d " % idle
            if auth or key:
                opt = b"-a " + opt
            self.tr.write(b"exportfs %s/dev/console %s\r" % (opt, root.encode()))
        self.tr.read_until(BANNER, timeout)
        self.tr.read_until(b"\n", timeout)
        self.active = True
        self.client = Client(self.tr, key=key)
        return self.client

    def end(self, timeout=10.0):
        """Give the console back to the shell.  Returns what the console
        printed up to and including exportfs's last line (messages the
        device held back during the session come out here)."""
        self.tr.write(b"\0\0\0\0")
        self.active = False
        return self.tr.read_until(ENDED, timeout)

    def abort(self):
        """On the way out after a failure: the escape, without waiting."""
        if getattr(self, "active", False):
            self.active = False
            try:
                self.tr.write(b"\0\0\0\0")
            except OSError:
                pass


def find_9p_port(sysdir=None):
    """The serial ports whose USB interface is named "Hamnix Micro 9P" (the
    9p function's first interface, drivers/usb/usb.ad), as /dev names."""
    sysdir = sysdir or os.environ.get("HM9P_SYS_TTY", "/sys/class/tty")
    found = []
    try:
        names = sorted(os.listdir(sysdir))
    except OSError:
        return found
    for n in names:
        if not n.startswith("ttyACM"):
            continue
        try:
            with open(os.path.join(sysdir, n, "device", "interface")) as f:
                if f.read().strip() == "Hamnix Micro 9P":
                    found.append("/dev/" + n)
        except OSError:
            pass
    return found


NO_PORT = """hm9p: no Hamnix Micro 9P port on this PC.
  On the device, once:   usb set serial 9p        (its USB port then has a second serial line, with / served on it)
  or in a shell there:   exportfs / &             (serves that shell's namespace; says what is missing)
  Without the 9P line:   hm9p.py --tty /dev/ttyACM0 ls /     (borrows the console line; the device must be at its prompt)
"""


def mount_command(c, words):
    """`mount DIR`: serve the client's tree there until unmounted."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import hmfuse
    if len(words) != 2:
        raise P9Error("mount takes one directory, and is the only command")
    hmfuse.serve(c, words[1], p9=sys.modules[__name__], ready=lambda: sys.stderr.write(
        "hm9p: the device's files are at %s until Ctrl-C (or: fusermount3 -u %s)\n" % (words[1], words[1])))


def run_commands(c, words, out=sys.stdout):
    """The command-line commands, `--` between them."""
    if words and words[0] == "mount":
        return mount_command(c, words)
    cmds, cur = [], []
    for w in words:
        if w == "--":
            cmds.append(cur)
            cur = []
        else:
            cur.append(w)
    cmds.append(cur)
    for cmd in cmds:
        if not cmd:
            continue
        op, args = cmd[0], cmd[1:]
        if op == "ls":
            for e in c.ls(args[0] if args else "/"):
                out.write("%s %8d %s\n" % ("d" if e["dir"] else "-", e["length"], e["name"]))
        elif op == "cat":
            out.write(c.read(args[0]).decode("utf-8", "replace"))
        elif op == "write":
            c.write(args[0], (" ".join(args[1:]) + "\n").encode())
        elif op == "put":
            with open(args[0], "rb") as f:
                c.write(args[1], f.read())
        elif op == "get":
            with open(args[1], "wb") as f:
                f.write(c.read(args[0]))
        elif op == "rm":
            c.remove(args[0])
        elif op == "mkdir":
            c.mkdir(args[0])
        elif op == "stat":
            e = c.stat(args[0])
            out.write("%s mode %o length %d qid.path %#x%s\n" % (e["name"], e["mode"] & 0o777, e["length"], e["qpath"],
                                                              " directory" if e["dir"] else ""))
        else:
            raise SystemExit("hm9p: unknown command %r (ls cat write put get rm mkdir stat)" % op)


def listen(tr, where):
    """Relay 9P between the transport and a socket's clients, one at a time
    (--raw --listen): whole messages, the device's message size shown as at
    least 4096 (Linux's 9P client refuses less), a request too long for the
    device answered here with an error."""
    import socket
    if where.startswith("tcp:"):
        ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ls.bind(("127.0.0.1", int(where[4:])))
    else:
        if os.path.exists(where):
            os.unlink(where)
        ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        ls.bind(where)
        os.chmod(where, 0o600)
    ls.listen(4)
    dev_msize = 1 << 20
    while True:
        cl, _ = ls.accept()
        sys.stderr.write("hm9p: a 9P client connected\n")
        cbuf = b""
        while True:
            r, _, _ = select.select([cl, tr.rfd], [], [], 1.0)
            if cl in r:
                d = cl.recv(65536)
                if not d:
                    break
                cbuf += d
                while len(cbuf) >= 7 and len(cbuf) >= struct.unpack_from("<I", cbuf)[0]:
                    n = struct.unpack_from("<I", cbuf)[0]
                    m, cbuf = cbuf[:n], cbuf[n:]
                    if m[4] == TVERSION:
                        dev_msize = 1 << 20
                    elif n > dev_msize:
                        e = b"the message is longer than this device takes"
                        cl.sendall(struct.pack("<IBHH", 9 + len(e), RERROR, struct.unpack_from("<H", m, 5)[0], len(e)) + e)
                        continue
                    tr.write(m)
            if tr.rfd in r:
                tr._fill(0)
                while len(tr.pending) >= 7 and len(tr.pending) >= struct.unpack_from("<I", tr.pending)[0]:
                    n = struct.unpack_from("<I", tr.pending)[0]
                    m, tr.pending = tr.pending[:n], tr.pending[n:]
                    if m[4] == TVERSION + 1 and n >= 11:
                        dev_msize, = struct.unpack_from("<I", m, 7)
                        if dev_msize < 4096:
                            m = m[:7] + struct.pack("<I", 4096) + m[11:]
                    try:
                        cl.sendall(m)
                    except OSError:
                        break
        cl.close()
        sys.stderr.write("hm9p: the client left\n")


def main(argv):
    tty = cmd = tcp = unix = where = key = None
    baud, root, start, idle, raw = 115200, "/", True, None, False
    i = 0
    while i < len(argv) and argv[i].startswith("--") and argv[i] != "--":
        if argv[i] == "--tty":
            tty = argv[i + 1]
            i += 2
        elif argv[i] == "--baud":
            baud = int(argv[i + 1])
            i += 2
        elif argv[i] == "--cmd":
            cmd = argv[i + 1].split()
            i += 2
        elif argv[i] == "--tcp":
            tcp = argv[i + 1]
            i += 2
        elif argv[i] == "--bridge":
            unix = argv[i + 1]
            i += 2
        elif argv[i] == "--root":
            root = argv[i + 1]
            i += 2
        elif argv[i] == "--no-start":
            start = False
            i += 1
        elif argv[i] == "--idle":
            idle = int(argv[i + 1])
            i += 2
        elif argv[i] == "--key":
            key = argv[i + 1]
            i += 2
        elif argv[i] == "--raw":
            raw = True
            i += 1
        elif argv[i] == "--listen":
            where = argv[i + 1]
            i += 2
        else:
            raise SystemExit(__doc__)
    if i < len(argv) and argv[i] == "cpu":
        # Plan 9's cpu to the device over TCP: tools/hmcpu.py
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import hmcpu
        return hmcpu.main(argv[i + 1:], where=tcp, key=key)
    if [tty, cmd, tcp, unix].count(None) == 4 and (i < len(argv) or where):
        # no transport named: the plugged-in device's USB 9P line
        ports = find_9p_port()
        if len(ports) != 1:
            sys.stderr.write(NO_PORT if not ports else "hm9p: several Hamnix Micro 9P ports (%s): name one with --tty PORT --raw\n" % " ".join(ports))
            return 2
        tty, raw = ports[0], True
    if [tty, cmd, tcp, unix].count(None) != 3 or (i >= len(argv) and not where) or (where and not raw):
        raise SystemExit(__doc__)
    if i < len(argv) and argv[i] == "mount" and idle is None:
        idle = 0                        # on the console line: no silence limit while the mount lasts
    if raw:
        # nothing but 9P on the line (the USB port's 9P line): no session to start or end
        try:
            tr = Transport.tty(tty, baud) if tty else Transport.command(cmd) if cmd else Transport.tcp(tcp)
            if where:
                listen(tr, where)
                return 0
            run_commands(Client(tr, key=key), argv[i:])
            tr.close()
            return 0
        except (OSError, P9Error) as e:
            sys.stderr.write("hm9p: %s\n" % e)
            return 1
        except KeyboardInterrupt:
            return 130
    if unix:
        # a 9P server is at the other end already (hmterm.py's socket)
        try:
            if not unix.startswith("tcp:"):
                import socket
                sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sk.connect(unix)
                tr = Transport(sk.fileno(), sk.fileno())
                tr.sock = sk
            else:
                tr = Transport.tcp("127.0.0.1:" + unix[4:])
            run_commands(Client(tr, key=key), argv[i:])
            tr.close()
            return 0
        except (OSError, P9Error) as e:
            sys.stderr.write("hm9p: %s\n" % e)
            return 1
    try:
        tr = Transport.tty(tty, baud) if tty else Transport.command(cmd) if cmd else Transport.tcp(tcp)
    except (OSError, P9Error) as e:
        raise SystemExit("hm9p: %s" % e)
    s = Session(tr)
    rc = 0
    try:
        if cmd:
            tr.read_until(b"hamsh$ ", 60)
            time.sleep(0.5)             # the shell drops what is typed while it starts
        elif start:
            tr.write(b"\r")             # is a shell listening?
            tr.read_until(b"hamsh$ ", 5)
        c = s.start(root, start, idle=idle, key=key)
        try:
            run_commands(c, argv[i:])
        except P9Error as e:
            sys.stderr.write("hm9p: %s\n" % e)
            rc = 1
        s.end()
    except P9Error as e:
        sys.stderr.write("hm9p: %s\n" % e)
        rc = 2
    except KeyboardInterrupt:
        sys.stderr.write("hm9p: interrupted\n")
        rc = 130
    finally:
        s.abort()
        tr.close()
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
