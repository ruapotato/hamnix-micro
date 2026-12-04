#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hm9pd.py -- serve a directory of this PC to a Hamnix Micro device over a
serial line, with 9P2000.  Python standard library only.

    hm9pd.py --tty /dev/ttyUSB1 DIR          a serial port wired to the device
    hm9pd.py --unix PATH DIR                 a Unix socket (an emulator's port)
    hm9pd.py --tcp HOST:PORT DIR             a TCP socket
    hm9pd.py --listen [ADDR:]PORT DIR        wait for TCP calls (each served on
                                             its own, until Ctrl-C): a device's import

On the device, with that line as a device file (/dev/eia1 on the QEMU
boards; docs/9p.md):

    hamsh$ srv /dev/eia1 pc
    hamsh$ mount /srv/pc /n/pc
    hamsh$ ls /n/pc

or over the network (the device's netd; the PC is 192.168.7.1 on the USB
link):

    pc$ tools/hm9pd.py --listen 192.168.7.1:5640 ~/shared
    hamsh$ import 192.168.7.1!5640 / /n/pc          (or a sub-tree: import ... /notes /n/notes)

One request at a time per client; files and directories below DIR only (a
name that would lead outside it does not exist); the attach's tree name
(aname) is a directory below DIR.  --read-only refuses every change.
--devices FILE: the client must authenticate (docs/9p.md,
"Authentication": the device signs with /etc/ssh/id_ed25519) with a key
listed in FILE (authorized_keys lines: ssh-ed25519 AAAA... comment); the
signature is checked by `ssh-keygen -Y verify`.  Without it Tauth is
answered "authentication is not required".  Runs until the line closes or
Ctrl-C (--listen: until Ctrl-C).
"""
import base64
import os
import stat as st
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hm9p  # noqa: E402

QTDIR = 0x80
DMDIR = 0x80000000


def _s(b):
    return struct.pack("<H", len(b)) + b


class Fid:
    def __init__(self, path):
        self.path = path
        self.f = None           # an open file object
        self.dirdata = None     # an open directory's stat records, read so far up to:
        self.dirnext = 0        # ... this record
        self.diroff = 0         # ... which is this offset


def armour(blob):
    """The SSHSIG blob as `ssh-keygen -Y sign` writes it."""
    b = base64.b64encode(blob).decode()
    return "-----BEGIN SSH SIGNATURE-----\n" + "\n".join(b[i:i + 70] for i in range(0, len(b), 70)) \
        + "\n-----END SSH SIGNATURE-----\n"


def verify_sshsig(keys_file, msg, blob, ns="hamnix-9p"):
    """Is blob an OpenSSH signature (namespace ns) of msg by a key listed in
    keys_file (authorized_keys lines)?  Checked by ssh-keygen -Y verify."""
    with tempfile.TemporaryDirectory() as d:
        signers = os.path.join(d, "allowed")
        with open(keys_file) as f, open(signers, "w") as o:
            for line in f:
                w = line.split()
                if len(w) >= 2 and w[0].startswith("ssh-"):
                    o.write("* %s %s\n" % (w[0], w[1]))
        sig = os.path.join(d, "sig")
        with open(sig, "w") as o:
            o.write(armour(blob))
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", signers, "-I", "device", "-n", ns, "-s", sig],
                           input=msg, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return p.returncode == 0


class Auth:
    """An auth fid: its nonce, uname, aname, and whether it was signed."""

    def __init__(self, uname, aname):
        self.uname, self.aname = uname, aname
        self.nonce = os.urandom(32).hex().encode()
        self.ok = False


class Server:
    def __init__(self, tr, root, readonly=False, msize=8192, devices=None):
        self.tr = tr
        self.root = os.path.realpath(root)
        self.readonly = readonly
        self.maxmsize = msize
        self.msize = msize
        self.fids = {}
        self.auths = {}
        self.devices = devices          # authorized_keys file the client's key must be in, or None
        self.requests = 0

    # ---- names and stat records
    def _inside(self, path):
        rp = os.path.realpath(path)
        return rp == self.root or rp.startswith(self.root + os.sep)

    @staticmethod
    def _qid(s):
        return struct.pack("<BIQ", QTDIR if st.S_ISDIR(s.st_mode) else 0, int(s.st_mtime) & 0xFFFFFFFF, s.st_ino)

    def _stat(self, path):
        s = os.stat(path)
        name = b"/" if os.path.realpath(path) == self.root else os.path.basename(path).encode()
        mode = (s.st_mode & 0o777) | (DMDIR if st.S_ISDIR(s.st_mode) else 0)
        length = 0 if st.S_ISDIR(s.st_mode) else s.st_size
        body = struct.pack("<HI", 0, 0) + self._qid(s) + struct.pack("<IIIQ", mode, int(s.st_atime), int(s.st_mtime), length) \
            + _s(name) + _s(b"pc") + _s(b"pc") + _s(b"pc")
        return struct.pack("<H", len(body)) + body

    # ---- requests: each returns the reply's type and body, or raises
    def t_version(self, b):
        msize, = struct.unpack_from("<I", b, 0)
        self.msize = min(msize, self.maxmsize)
        for f in self.fids.values():
            if f.f:
                f.f.close()
        self.fids = {}
        self.auths = {}
        return struct.pack("<I", self.msize) + _s(b"9P2000")

    @staticmethod
    def _str(b, o):
        n, = struct.unpack_from("<H", b, o)
        return b[o + 2:o + 2 + n], o + 2 + n

    def t_auth(self, b):
        if not self.devices:
            raise OSError("authentication is not required")
        afid, = struct.unpack_from("<I", b, 0)
        uname, o = self._str(b, 4)
        aname, o = self._str(b, o)
        if afid in self.fids or afid in self.auths:
            raise OSError("fid in use")
        self.auths[afid] = Auth(uname, aname)
        return struct.pack("<BIQ", 0x08, 0, 0xA9000000 + afid)

    def auth_io(self, t, b):
        fid, off, count = struct.unpack_from("<IQI", b, 0)
        a = self.auths[fid]
        if t == 116:
            ch = b"hamnix-9p ed25519 v1 " + a.nonce + b"\n"
            d = ch[off:off + count]
            return struct.pack("<I", len(d)) + d
        msg = b"hamnix-9p auth v1\n" + a.nonce + b"\n" + a.uname + b"\n" + a.aname + b"\n"
        a.ok = verify_sshsig(self.devices, msg, b[16:16 + count])
        if not a.ok:
            raise OSError("auth: the key is not one of the allowed devices, or the signature does not match")
        return struct.pack("<I", count)

    def t_attach(self, b):
        fid, afid = struct.unpack_from("<II", b, 0)
        uname, o = self._str(b, 8)
        aname, o = self._str(b, o)
        if self.devices:
            a = self.auths.get(afid)
            if a is None or not a.ok or a.uname != uname or a.aname != aname:
                raise OSError("authentication required")
            a.ok = False                # good for one attach
        path = self.root
        for n in aname.decode("utf-8", "replace").split("/"):
            if n in ("", "."):
                continue
            if n == "..":
                raise OSError("attach: no .. in the tree's name")
            path = os.path.join(path, n)
        if not os.path.isdir(path) or not self._inside(path):
            raise OSError("attach: no such tree")
        self.fids[fid] = Fid(path)
        return self._qid(os.stat(path))

    def t_walk(self, b):
        fid, newfid, n = struct.unpack_from("<IIH", b, 0)
        path = self.fids[fid].path
        o, qids = 10, []
        for _ in range(n):
            l, = struct.unpack_from("<H", b, o)
            name = b[o + 2:o + 2 + l].decode("utf-8", "replace")
            o += 2 + l
            if name == "..":
                nxt = path if path == self.root else os.path.dirname(path)
            elif "/" in name or name == "":
                nxt = None
            else:
                nxt = path if name == "." else os.path.join(path, name)
            if nxt is None or not os.path.lexists(nxt) or not self._inside(nxt):
                if not qids:
                    raise OSError("file does not exist")
                break
            path = nxt
            qids.append(self._qid(os.stat(path)))
        if len(qids) == n:
            self.fids[newfid] = Fid(path)
        return struct.pack("<H", len(qids)) + b"".join(qids)

    def _open(self, f, mode):
        if os.path.isdir(f.path):
            if mode & 3:
                raise OSError("is a directory")
            f.dirdata = []
        else:
            if (mode & 3 or mode & 0x10) and self.readonly:
                raise OSError("permission denied: read-only export")
            f.f = open(f.path, {0: "rb", 1: "r+b", 2: "r+b", 3: "rb"}[mode & 3])
            if mode & 0x10:
                f.f.truncate(0)

    def t_open(self, b):
        fid, mode = struct.unpack_from("<IB", b, 0)
        f = self.fids[fid]
        self._open(f, mode)
        return self._qid(os.stat(f.path)) + struct.pack("<I", self.msize - 24)

    def t_create(self, b):
        fid, l = struct.unpack_from("<IH", b, 0)
        name = b[6:6 + l].decode("utf-8", "replace")
        perm, mode = struct.unpack_from("<IB", b, 6 + l)
        f = self.fids[fid]
        if self.readonly:
            raise OSError("permission denied: read-only export")
        if "/" in name or name in ("", ".", ".."):
            raise OSError("bad name")
        path = os.path.join(f.path, name)
        if os.path.lexists(path):
            raise OSError("file exists")
        if perm & DMDIR:
            os.mkdir(path)
            f.path = path
            f.dirdata = []
        else:
            open(path, "xb").close()
            f.path = path
            f.f = open(path, "r+b")
        return self._qid(os.stat(path)) + struct.pack("<I", self.msize - 24)

    def t_read(self, b):
        fid, off, count = struct.unpack_from("<IQI", b, 0)
        f = self.fids[fid]
        count = min(count, self.msize - 24)
        if f.dirdata is not None:
            if off == 0:
                f.dirdata = self._dir_records(f.path)
                f.diroff = 0
                f.dirnext = 0
            elif off != f.diroff:
                raise OSError("a directory is read from its start or from where the last read ended")
            out = b""
            while f.dirnext < len(f.dirdata) and len(out) + len(f.dirdata[f.dirnext]) <= count:
                out += f.dirdata[f.dirnext]
                f.dirnext += 1
            f.diroff += len(out)
            return struct.pack("<I", len(out)) + out
        if f.f is None:
            raise OSError("fid is not open")
        f.f.seek(off)
        data = f.f.read(count)
        return struct.pack("<I", len(data)) + data

    def _dir_records(self, path):
        """A directory's stat records, in order."""
        return [self._stat(os.path.join(path, n)) for n in sorted(os.listdir(path))
                if os.path.exists(os.path.join(path, n))]

    def t_write(self, b):
        fid, off, count = struct.unpack_from("<IQI", b, 0)
        f = self.fids[fid]
        if f.f is None or self.readonly:
            raise OSError("fid is not open for writing")
        f.f.seek(off)
        f.f.write(b[16:16 + count])
        f.f.flush()
        return struct.pack("<I", count)

    def t_clunk(self, b):
        fid, = struct.unpack_from("<I", b, 0)
        if fid in self.auths:
            del self.auths[fid]
            return b""
        f = self.fids.pop(fid)
        if f.f:
            f.f.close()
        return b""

    def t_remove(self, b):
        fid, = struct.unpack_from("<I", b, 0)
        f = self.fids.pop(fid)
        if f.f:
            f.f.close()
        if self.readonly or f.path == self.root:
            raise OSError("permission denied")
        if os.path.isdir(f.path):
            os.rmdir(f.path)
        else:
            os.remove(f.path)
        return b""

    def t_stat(self, b):
        fid, = struct.unpack_from("<I", b, 0)
        s = self._stat(self.fids[fid].path)
        return struct.pack("<H", len(s)) + s

    def handle(self, t, tag, body):
        """One request; returns the whole reply message."""
        table = {100: self.t_version, 102: self.t_auth, 104: self.t_attach, 110: self.t_walk, 112: self.t_open,
                 114: self.t_create, 116: self.t_read, 118: self.t_write, 120: self.t_clunk, 122: self.t_remove,
                 124: self.t_stat}
        self.requests += 1
        try:
            if t == 108:
                rt, rb = 109, b""           # Tflush: nothing is ever pending
            elif t in (116, 118) and len(body) >= 4 and struct.unpack_from("<I", body, 0)[0] in self.auths:
                rt, rb = t + 1, self.auth_io(t, body)
            elif t in table:
                rt, rb = t + 1, table[t](body)
            else:
                raise OSError("not supported" if t == 126 else "not a 9P2000 request")
        except KeyError:
            rt, rb = 107, _s(b"unknown fid")
        except FileExistsError:
            rt, rb = 107, _s(b"file exists")
        except FileNotFoundError:
            rt, rb = 107, _s(b"file does not exist")
        except PermissionError:
            rt, rb = 107, _s(b"permission denied")
        except (OSError, struct.error) as e:
            rt, rb = 107, _s(str(e.args[-1] if e.args else e).encode()[:120])
        return struct.pack("<IBH", 7 + len(rb), rt, tag) + rb

    def serve(self):
        """Until the line closes.  Returns the number of requests served."""
        while True:
            try:
                size, t, tag = struct.unpack("<IBH", self.tr.read_exact(7, 1e9))
                if size < 7 or size > 65536:
                    continue                    # noise on the line: look for the next header
                body = self.tr.read_exact(size - 7, 30)
            except hm9p.P9Error:
                return self.requests
            self.tr.write(self.handle(t, tag, body))


def unix_transport(path):
    import socket
    import time
    for _ in range(200):
        try:
            sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sk.connect(path)
            break
        except OSError:
            sk.close()
            time.sleep(0.25)
    else:
        raise hm9p.P9Error("cannot connect to %s" % path)
    t = hm9p.Transport(sk.fileno(), sk.fileno())
    t.sock = sk
    return t


def listen_tcp(where):
    """A listening socket for --listen [ADDR:]PORT (ADDR defaults to 127.0.0.1)."""
    import socket
    host, _, port = where.rpartition(":")
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind((host or "127.0.0.1", int(port)))
    ls.listen(4)
    return ls


def main(argv):
    ro = "--read-only" in argv
    argv = [a for a in argv if a != "--read-only"]
    devices = None
    if "--devices" in argv:
        i = argv.index("--devices")
        devices = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) != 3 or argv[0] not in ("--tty", "--unix", "--tcp", "--listen") or not os.path.isdir(argv[2]):
        raise SystemExit(__doc__)
    if argv[0] == "--listen":
        import threading
        ls = listen_tcp(argv[1])
        served = [0]

        def one(sk):
            tr = hm9p.Transport(sk.fileno(), sk.fileno())
            tr.sock = sk
            served[0] += Server(tr, argv[2], ro, devices=devices).serve()
            tr.close()
        try:
            while True:
                sk, peer = ls.accept()
                threading.Thread(target=one, args=(sk,), daemon=True).start()
        except KeyboardInterrupt:
            pass
        sys.stderr.write("hm9pd: %d requests served\n" % served[0])
        return 0
    try:
        if argv[0] == "--tty":
            tr = hm9p.Transport.tty(argv[1])
        elif argv[0] == "--unix":
            tr = unix_transport(argv[1])
        else:
            tr = hm9p.Transport.tcp(argv[1])
    except (OSError, hm9p.P9Error) as e:
        raise SystemExit("hm9pd: %s" % e)
    srv = Server(tr, argv[2], ro, devices=devices)
    try:
        n = srv.serve()
    except KeyboardInterrupt:
        n = srv.requests
    sys.stderr.write("hm9pd: %d requests served\n" % n)
    tr.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
