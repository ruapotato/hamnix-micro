#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hmcpu.py -- Plan 9's cpu(1) to a Hamnix Micro device: a shell on the
device, with this PC's files at /mnt/term and this terminal as its console.
Python standard library only (and OpenSSH's ssh-keygen for the signatures).

    hmcpu.py --tcp 192.168.7.2[:17013] --key ~/.ssh/id_ed25519 [DIR]
    hmcpu.py --tcp ADDR --key KEY [DIR] -c 'ls /mnt/term; uname -a'
    hm9p.py --tcp ADDR --key KEY cpu [DIR] [-c CMD]        (the same)

The device runs `cpu -R` for each call to its port 17013 (netd's default
listener; user/progs/cpu.ad, docs/9p.md "Network mounts and cpu").  This program
proves that it holds KEY (an ed25519 key listed in the device's
/etc/ssh/authorized_keys: `ssh-keygen -Y sign -n hamnix-9p`, a key file or
a .pub whose key is in ssh-agent), then serves DIR (default: the current
directory) over the same connection with 9P2000, plus two files of its own:

    /dev/cons      what is typed here is read there; what is written there
                   is printed here
    /dev/cpunote   a read is answered "interrupt" when Ctrl-C is typed (the
                   device interrupts what its shell runs), or "tick" after a
                   second without one; the device writes "exit N" when the
                   shell ends

The device mounts the tree at /mnt/term and starts hamsh there, in
/mnt/term, with /mnt/term/dev/cons as its standard input, output and error.
On a terminal this program puts it in raw mode (the shell edits the line
itself, as over ssh); Ctrl-] leaves at once.  With -c the device runs
`hamsh -c CMD` and this program ends with its exit status.

--devices FILE   the device must prove itself too, with its own key
                 (/etc/ssh/id_ed25519 there, `ssh -k` makes it) listed in
                 FILE (authorized_keys lines); without it the device is
                 not asked, and whoever answers at ADDR sees DIR
--read-only      the device cannot change DIR
"""
import os
import select
import socket
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hm9p    # noqa: E402
import hm9pd   # noqa: E402

PORT = 17013
VDEV = "\0dev"                  # the paths of the files this program makes
VCONS = "\0dev/cons"
VNOTE = "\0dev/cpunote"
QT = {VDEV: 0x80, VCONS: 0, VNOTE: 0}
QPATH = {VDEV: 0xC0000001, VCONS: 0xC0000002, VNOTE: 0xC0000003}


def _s(b):
    return struct.pack("<H", len(b)) + b


class CpuServer(hm9pd.Server):
    """hm9pd's server with /dev/cons and /dev/cpunote of its own, and reads
    of those answered later (when there is input, or Ctrl-C): requests are
    read by one thread and answered by whoever has the answer."""

    def __init__(self, tr, root, out, readonly=False, devices=None):
        super().__init__(tr, root, readonly, devices=devices)
        self.out = out                  # function(bytes): the device's output
        self.wlock = threading.Lock()
        self.lock = threading.Lock()
        self.pending = []               # [tag, kind ("cons"/"note"), count, since]
        self.input = bytearray()
        self.notes = []
        self.eof = False
        self.exitcode = None
        self.attached = False
        self.auth_error = None

    # ---- the files of this program
    @staticmethod
    def _vqid(p):
        return struct.pack("<BIQ", QT[p], 0, QPATH[p])

    def _vstat(self, p):
        name = {VDEV: b"dev", VCONS: b"cons", VNOTE: b"cpunote"}[p]
        mode = 0x80000000 | 0o555 if p == VDEV else 0o666
        body = struct.pack("<HI", 0, 0) + self._vqid(p) + struct.pack("<IIIQ", mode, int(time.time()),
                                                                      int(time.time()), 0) \
            + _s(name) + _s(b"pc") + _s(b"pc") + _s(b"pc")
        return struct.pack("<H", len(body)) + body

    def _dir_records(self, path):
        if path == VDEV:
            return [self._vstat(VCONS), self._vstat(VNOTE)]
        r = super()._dir_records(path)
        if os.path.realpath(path) == self.root:
            # the PC's own dev, if DIR has one, is hidden by this program's
            r = [self._vstat(VDEV)] + [x for x in r if x[41:46] != b"\x03\x00dev"]
        return r

    def t_walk(self, b):
        fid, newfid, n = struct.unpack_from("<IIH", b, 0)
        path = self.fids[fid].path
        if not path.startswith("\0") and n > 0:
            # a walk that starts in the tree: the first name may lead into dev
            l, = struct.unpack_from("<H", b, 10)
            if not (os.path.realpath(path) == self.root and b[12:12 + l] == b"dev"):
                return super().t_walk(b)
        o, qids = 10, []
        for _ in range(n):
            l, = struct.unpack_from("<H", b, o)
            name = b[o + 2:o + 2 + l].decode("utf-8", "replace")
            o += 2 + l
            nxt = None
            if path == VDEV:
                nxt = {"..": self.root, ".": VDEV, "cons": VCONS, "cpunote": VNOTE}.get(name)
            elif path in (VCONS, VNOTE):
                nxt = None
            elif os.path.realpath(path) == self.root and name == "dev":
                nxt = VDEV
            elif name not in ("..", ".", "") and "/" not in name and os.path.lexists(os.path.join(path, name)):
                nxt = os.path.join(path, name)
            elif name == "..":
                nxt = path if os.path.realpath(path) == self.root else os.path.dirname(path)
            if nxt is None:
                if not qids:
                    raise OSError("file does not exist")
                break
            path = nxt
            qids.append(self._vqid(path) if path.startswith("\0") else self._qid(os.stat(path)))
        if len(qids) == n:
            self.fids[newfid] = hm9pd.Fid(path)
        return struct.pack("<H", len(qids)) + b"".join(qids)

    def t_open(self, b):
        fid, mode = struct.unpack_from("<IB", b, 0)
        f = self.fids[fid]
        if not f.path.startswith("\0"):
            return super().t_open(b)
        if f.path == VDEV:
            if mode & 3:
                raise OSError("is a directory")
            f.dirdata = []
        return self._vqid(f.path) + struct.pack("<I", self.msize - 24)

    def t_stat(self, b):
        fid, = struct.unpack_from("<I", b, 0)
        p = self.fids[fid].path
        if not p.startswith("\0"):
            return super().t_stat(b)
        s = self._vstat(p)
        return struct.pack("<H", len(s)) + s

    def t_write(self, b):
        fid, off, count = struct.unpack_from("<IQI", b, 0)
        p = self.fids[fid].path
        if p == VCONS:
            self.out(b[16:16 + count])
            return struct.pack("<I", count)
        if p == VNOTE:
            w = b[16:16 + count].split()
            if len(w) == 2 and w[0] == b"exit" and w[1].isdigit():
                self.exitcode = int(w[1])
            return struct.pack("<I", count)
        if p == VDEV:
            raise OSError("is a directory")
        return super().t_write(b)

    def t_create(self, b):
        fid, = struct.unpack_from("<I", b, 0)
        if self.fids[fid].path.startswith("\0"):
            raise OSError("permission denied")
        return super().t_create(b)

    def t_remove(self, b):
        fid, = struct.unpack_from("<I", b, 0)
        if self.fids[fid].path.startswith("\0"):
            self.fids.pop(fid)
            raise OSError("permission denied")
        return super().t_remove(b)

    def t_attach(self, b):
        r = super().t_attach(b)
        self.attached = True
        return r

    def auth_io(self, t, b):
        try:
            return super().auth_io(t, b)
        except OSError as e:
            self.auth_error = str(e)
            raise

    # ---- reads answered later
    def _answer(self, tag, data):
        msg = struct.pack("<IBH", 11 + len(data), 117, tag) + struct.pack("<I", len(data)) + data
        with self.wlock:
            self.tr.write(msg)

    def _serve_pending(self):
        """Answer what can be answered now.  self.lock is held."""
        for p in list(self.pending):
            tag, kind, count, since = p
            if kind == "cons" and (self.input or self.eof):
                d = bytes(self.input[:count])
                del self.input[:len(d)]
                self.pending.remove(p)
                self._answer(tag, d)
            elif kind == "note" and self.notes:
                self.pending.remove(p)
                self._answer(tag, self.notes.pop(0))
            elif kind == "note" and time.monotonic() - since >= 1.0:
                self.pending.remove(p)
                self._answer(tag, b"tick")      # the device looks whether its shell has ended

    def typed(self, data):
        with self.lock:
            self.input += data
            self._serve_pending()

    def note(self, text):
        with self.lock:
            self.notes.append(text)
            self._serve_pending()

    def tick(self):
        with self.lock:
            self._serve_pending()

    def end_of_input(self):
        with self.lock:
            self.eof = True
            self._serve_pending()

    def request(self, t, tag, body):
        """One request: its reply, or None when it is answered later."""
        if os.environ.get("HMCPU_DEBUG"):
            f = self.fids.get(struct.unpack_from("<I", body, 0)[0]) if len(body) >= 4 else None
            sys.stderr.write("[9p] t%d tag %d %r %r\n" % (t, tag, f.path if f else None, body[:24]))
        if t == 108:                    # Tflush: a read waiting here is dropped
            old, = struct.unpack_from("<H", body, 0)
            with self.lock:
                self.pending = [p for p in self.pending if p[0] != old]
            return struct.pack("<IBH", 7, 109, tag)
        if t == 116 and len(body) >= 16:
            fid, off, count = struct.unpack_from("<IQI", body, 0)
            f = self.fids.get(fid)
            if f is not None and f.path in (VCONS, VNOTE):
                with self.lock:
                    self.pending.append([tag, "cons" if f.path == VCONS else "note",
                                         min(count, self.msize - 24), time.monotonic()])
                    self._serve_pending()
                return None
        return self.handle(t, tag, body)

    def serve(self):
        while True:
            try:
                size, t, tag = struct.unpack("<IBH", self.tr.read_exact(7, 1e9))
                if size < 7 or size > 65536:
                    return self.requests
                body = self.tr.read_exact(size - 7, 30)
            except hm9p.P9Error:
                return self.requests
            r = self.request(t, tag, body)
            if r is not None:
                with self.wlock:
                    self.tr.write(r)


def connect(where, key, cmd, timeout=60.0):
    """The call and its authentication; returns the socket, ready for 9P."""
    host, _, port = where.partition(":")
    sk = socket.create_connection((host, int(port or PORT)), timeout=timeout)
    buf = b""
    while not buf.endswith(b"\n"):
        d = sk.recv(1)
        if not d:
            raise hm9p.P9Error("the device closed the call (is cpu -R its listener on that port?)")
        buf += d
        if len(buf) > 200:
            raise hm9p.P9Error("the device's greeting is not cpu's: %r" % buf[:60])
    pre = b"hamnix-cpu ed25519 v1 "
    if not buf.startswith(pre) or len(buf) != len(pre) + 65:
        raise hm9p.P9Error("the device's greeting is not cpu's: %r" % buf[:60])
    nonce = buf[len(pre):len(pre) + 64]
    sig = hm9p.sshsig(key, b"hamnix-cpu auth v1\n" + nonce + b"\ncpu\n" + cmd + b"\n")
    sk.sendall(struct.pack(">H", len(sig)) + sig + struct.pack(">H", len(cmd)) + cmd)
    buf = b""
    while not buf.endswith(b"\n"):
        d = sk.recv(1)                  # the device takes over a second to check a signature
        if not d:
            raise hm9p.P9Error("the device closed the call")
        buf += d
    if buf != b"OK\n":
        raise hm9p.P9Error(buf.decode("utf-8", "replace").strip().replace("ERR ", "refused: ", 1))
    sk.settimeout(None)
    return sk


def run(where, key, root=".", cmd=b"", devices=None, readonly=False, stdin=None, stdout=None):
    """A cpu session; returns the shell's exit status (or 1 when the device
    said nothing about it)."""
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer
    if not os.path.isdir(root):
        raise hm9p.P9Error("%s: not a directory" % root)
    sk = connect(where, key, cmd)
    tr = hm9p.Transport(sk.fileno(), sk.fileno())
    tr.sock = sk
    ifd = stdin.fileno()
    tty = os.isatty(ifd)
    saved = None
    if tty:
        import termios
        import tty as ttymod
        saved = termios.tcgetattr(ifd)
        ttymod.setraw(ifd)

    def out(d):
        if tty:
            d = d.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        stdout.write(d)
        stdout.flush()

    srv = CpuServer(tr, root, out, readonly, devices)
    stop = threading.Event()

    def keys():
        while not stop.is_set():
            r, _, _ = select.select([ifd], [], [], 0.2)
            if not r:
                continue
            d = os.read(ifd, 1024)
            if not d:
                srv.end_of_input()
                return
            if b"\x1d" in d and tty:            # Ctrl-]: leave
                sk.shutdown(socket.SHUT_RDWR)
                return
            if b"\x03" in d:                    # Ctrl-C: the device interrupts what its shell runs
                srv.note(b"interrupt")
                d = d.replace(b"\x03", b"")
            if d:
                srv.typed(d)
    th = threading.Thread(target=keys, daemon=True)
    th.start()

    def ticks():
        while not stop.is_set():
            time.sleep(0.25)
            srv.tick()
    threading.Thread(target=ticks, daemon=True).start()
    try:
        srv.serve()
    finally:
        stop.set()
        if saved is not None:
            import termios
            termios.tcsetattr(ifd, termios.TCSADRAIN, saved)
        tr.close()
    if not srv.attached:
        why = srv.auth_error or ("it did not authenticate itself (has it a key, /etc/ssh/id_ed25519, "
                                 "listed in %s?)" % devices if devices else "the call ended")
        raise hm9p.P9Error("the device did not mount this PC's tree: " + why)
    return srv.exitcode if srv.exitcode is not None else 1


def main(argv, where=None, key=None):
    root, cmd, devices, ro = ".", b"", None, False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--tcp":
            where = argv[i + 1]
            i += 2
        elif a == "--key":
            key = argv[i + 1]
            i += 2
        elif a == "--devices":
            devices = argv[i + 1]
            i += 2
        elif a == "--read-only":
            ro = True
            i += 1
        elif a == "-c":
            cmd = argv[i + 1].encode()
            i += 2
        elif not a.startswith("-"):
            root = a
            i += 1
        else:
            raise SystemExit(__doc__)
    if not where or not key:
        raise SystemExit(__doc__)
    try:
        return run(where, key, root, cmd, devices, ro)
    except (OSError, hm9p.P9Error) as e:
        sys.stderr.write("hmcpu: %s\n" % e)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
