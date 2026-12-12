#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hmfuse.py -- a Hamnix Micro device's files as a directory of the PC,
without root: a FUSE file system whose every operation is a 9P request of
tools/hm9p.py's client.  Python standard library only; it speaks the
kernel's FUSE protocol itself (/dev/fuse, mounted by fusermount3 or
fusermount, which every Linux desktop has setuid).

Not run directly: `tools/hm9p.py [TRANSPORT] mount DIR` (docs/9p.md).

    serve(client, mountpoint)     runs until the directory is unmounted
                                  (`fusermount3 -u DIR`) or a signal

What it is: one request at a time over the one 9P connection, so a read
that waits on the device (a console, a pipe) holds every other user of the
mount until it is answered or, after 10 seconds (HMFUSE_TIMEOUT), given up:
the request is flushed and fails with ETIMEDOUT, and the mount goes on.  Files are
opened "direct": nothing is cached on the PC, and a file whose length the
device reports as 0 (/proc, /dev) is read to its end all the same.
Renames within a directory only; no links, no modes or times (the device
has none); a file can be cut to any length the device's server takes.
"""
import array
import errno
import os
import shutil
import signal
import socket
import stat as st
import struct
import subprocess
import sys

# tools/hm9p.py, as the program that uses this has it (run as a script it is
# __main__, and its P9Error is that module's)
hm9p = sys.modules.get("hm9p") or sys.modules["__main__"]

(LOOKUP, FORGET, GETATTR, SETATTR, MKDIR, UNLINK, RMDIR, RENAME, OPEN, READ, WRITE, STATFS, RELEASE, FSYNC, FLUSH, INIT,
 OPENDIR, READDIR, RELEASEDIR, FSYNCDIR, ACCESS, CREATE, INTERRUPT, DESTROY, BATCH_FORGET, RENAME2) = \
    (1, 2, 3, 4, 9, 10, 11, 12, 14, 15, 16, 17, 18, 20, 25, 26, 27, 28, 29, 30, 34, 35, 36, 38, 42, 45)
FOPEN_DIRECT_IO = 1
FATTR_SIZE = 1 << 3
IN_HDR = struct.Struct("<IIQQIIII")             # len opcode unique nodeid uid gid pid padding
OUT_HDR = struct.Struct("<IiQ")                 # len error unique
ATTR = struct.Struct("<QQQQQQIIIIIIIIII")       # ino size blocks atime mtime ctime (nsec x3) mode nlink uid gid rdev blksize flags
OTRUNC = 0x10


def fusermount():
    return shutil.which("fusermount3") or shutil.which("fusermount")


def available():
    """None if a mount can be tried here, else why not."""
    if not fusermount():
        return "no fusermount3 or fusermount on this PC (the package fuse3)"
    if not os.access("/dev/fuse", os.R_OK | os.W_OK):
        return "/dev/fuse cannot be opened by this user"
    return None


def mount(mountpoint):
    """Mount an empty FUSE file system at `mountpoint`; the /dev/fuse descriptor."""
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    env = dict(os.environ, _FUSE_COMMFD=str(b.fileno()))
    p = subprocess.Popen([fusermount(), "-o", "rw,nosuid,nodev,fsname=hm9p,subtype=hm9p", "--", mountpoint],
                         env=env, pass_fds=[b.fileno()], stderr=subprocess.PIPE)
    b.close()
    fds = array.array("i")
    try:
        a.settimeout(10)
        _, anc, _, _ = a.recvmsg(1, socket.CMSG_SPACE(4))
        for lvl, typ, data in anc:
            if lvl == socket.SOL_SOCKET and typ == socket.SCM_RIGHTS:
                fds.frombytes(data[:4])
    except OSError:
        pass
    err = p.stderr.read().decode("utf-8", "replace").strip()
    p.wait()
    a.close()
    if not fds:
        raise hm9p.P9Error("mount: %s" % (err or "fusermount gave no descriptor"))
    return fds[0]


def unmount(mountpoint):
    subprocess.run([fusermount(), "-u", "-z", "--", mountpoint], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def errno_of(e):
    m = str(e).lower()
    for words, no in ((("does not exist", "no such", "not found"), errno.ENOENT), (("exists",), errno.EEXIST),
                      (("read-only", "forbids"), errno.EROFS), (("permission", "not allowed", "refused"), errno.EACCES),
                      (("is a directory",), errno.EISDIR), (("not a directory",), errno.ENOTDIR),
                      (("not empty",), errno.ENOTEMPTY), (("busy", "in use"), errno.EBUSY),
                      (("no space", "full", "no memory"), errno.ENOSPC), (("interrupted",), errno.EINTR)):
        if any(w in m for w in words):
            return no
    return errno.EIO


def patient(client, limit):
    """Give `client` a request function fit for a mount that lives long:
    every request has a tag of its own; one that is not answered within
    `limit` seconds (a read that waits on the device: a console, a pipe) is
    flushed (Tflush, so the device stops waiting too) and fails with
    ETIMEDOUT; an answer that comes late is dropped when it comes.  The
    client's own function has one tag and no flush: after a time-out the
    next reply it read would be the old request's."""
    state = {"tag": 1}

    def answer(tag, t, timeout):
        tr = client.tr
        while True:
            size, rt, rtag = struct.unpack("<IBH", tr.read_exact(7, timeout))
            if size < 7 or size > 65536:
                raise hm9p.P9Error("a reply of %d bytes: not 9P" % size)
            r = tr.read_exact(size - 7, 30.0)
            if rtag != tag:
                continue                            # the late answer to a request given up on
            if rt == hm9p.RERROR:
                n, = struct.unpack_from("<H", r, 0)
                raise hm9p.P9Error(r[2:2 + n].decode("utf-8", "replace"))
            if rt != t + 1:
                raise hm9p.P9Error("reply type %d to request type %d" % (rt, t))
            return r

    def newtag():
        state["tag"] = state["tag"] % 0xFFF0 + 1
        return state["tag"]

    def rpc(t, body, tag=1, timeout=None):
        tag = newtag()
        client.tr.write(struct.pack("<IBH", 7 + len(body), t, tag) + body)
        client.calls += 1
        try:
            return answer(tag, t, limit)
        except hm9p.P9Error as e:
            if not str(e).startswith("timeout"):
                raise
        ftag = newtag()
        client.tr.write(struct.pack("<IBHH", 9, hm9p.TFLUSH, ftag, tag))
        try:
            answer(ftag, hm9p.TFLUSH, 10.0)
        except hm9p.P9Error:
            pass
        raise OSError(errno.ETIMEDOUT, "the device did not answer")
    client._rpc = rpc


class Fs:
    def __init__(self, client, fd):
        self.c, self.fd = client, fd
        self.path = {1: "/"}            # nodeid -> the device's path
        self.node = {"/": 1}
        self.nextnode = 2
        self.fh = {}                    # handle -> (9P fid, I/O unit) or the list of a directory's records
        self.nextfh = 1
        self.uid, self.gid = os.getuid(), os.getgid()

    # ---- 9P
    def child(self, nodeid, name):
        p = self.path[nodeid]
        return (p if p.endswith("/") else p + "/") + name.decode("utf-8", "surrogateescape")

    def nodeid(self, path):
        if path not in self.node:
            self.node[path] = self.nextnode
            self.path[self.nextnode] = path
            self.nextnode += 1
        return self.node[path]

    def attr(self, nodeid, s):
        mode = (st.S_IFDIR | 0o755) if s["dir"] else (st.S_IFREG | (s["mode"] & 0o777))
        return ATTR.pack(nodeid, s["length"], (s["length"] + 511) // 512, 0, 0, 0, 0, 0, 0, mode, 2 if s["dir"] else 1,
                         self.uid, self.gid, 0, 4096, 0)

    def entry(self, path):
        s = self.c.stat(path)
        n = self.nodeid(path)
        return struct.pack("<QQQQII", n, 0, 0, 0, 0, 0) + self.attr(n, s)

    def open9(self, path, mode):
        fid, _ = self.c.walk(path)
        try:
            unit = self.c._io(self.c._rpc(hm9p.TOPEN, struct.pack("<IB", fid, mode)))
        except hm9p.P9Error:
            self.c.clunk(fid)
            raise
        return fid, unit

    def newfh(self, v):
        h = self.nextfh
        self.nextfh += 1
        self.fh[h] = v
        return h

    # ---- the requests
    def handle(self, op, nodeid, body):
        c = self.c
        if op == LOOKUP:
            return self.entry(self.child(nodeid, body.rstrip(b"\0")))
        if op == GETATTR:
            return struct.pack("<QII", 0, 0, 0) + self.attr(nodeid, c.stat(self.path[nodeid]))
        if op == SETATTR:
            valid, = struct.unpack_from("<I", body, 0)
            size, = struct.unpack_from("<Q", body, 16)
            path = self.path[nodeid]
            if valid & FATTR_SIZE:
                if size == 0:
                    fid, _ = self.open9(path, 1 | OTRUNC)
                    c.clunk(fid)
                else:
                    fid, _ = c.walk(path)
                    try:            # Twstat: every field "don't touch" but the length
                        rec = struct.pack("<HIBIQIIIQ", 0xFFFF, 0xFFFFFFFF, 0xFF, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF,
                                          0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, size) + b"\0\0" * 4
                        c._rpc(hm9p.TSTAT + 2, struct.pack("<IHH", fid, len(rec) + 2, len(rec)) + rec)
                    finally:
                        c.clunk(fid)
            return struct.pack("<QII", 0, 0, 0) + self.attr(nodeid, c.stat(path))
        if op == OPENDIR:
            return struct.pack("<QII", self.newfh(c.ls(self.path[nodeid])), 0, 0)
        if op == READDIR:
            fh, off, size = struct.unpack_from("<QQI", body, 0)
            out = b""
            recs = self.fh[fh]
            base = self.path[nodeid]
            for i in range(off, len(recs)):
                name = recs[i]["name"].encode("utf-8", "surrogateescape")
                ino = self.nodeid((base if base.endswith("/") else base + "/") + recs[i]["name"])
                d = struct.pack("<QQII", ino, i + 1, len(name), 4 if recs[i]["dir"] else 8) + name
                d += b"\0" * (-len(d) % 8)
                if len(out) + len(d) > size:
                    break
                out += d
            return out
        if op == RELEASEDIR:
            self.fh.pop(struct.unpack_from("<Q", body, 0)[0], None)
            return b""
        if op == OPEN:
            flags, = struct.unpack_from("<I", body, 0)
            mode = flags & 3                                # O_RDONLY, O_WRONLY, O_RDWR are 9P's 0, 1, 2
            if flags & os.O_TRUNC:
                mode |= OTRUNC
            try:
                h = self.newfh(self.open9(self.path[nodeid], mode))
            except hm9p.P9Error:
                if mode != 2:
                    raise
                h = self.newfh(self.open9(self.path[nodeid], 0))    # a file the device opens one way only
            return struct.pack("<QII", h, FOPEN_DIRECT_IO, 0)
        if op == CREATE:
            flags, mode = struct.unpack_from("<II", body, 0)
            name = body[16:].rstrip(b"\0")
            path = self.child(nodeid, name)
            fid, _ = c.walk(self.path[nodeid])
            try:
                unit = c._io(c._rpc(hm9p.TCREATE, struct.pack("<I", fid) + hm9p._s(name) + struct.pack("<IB", mode & 0o777, flags & 3)))
            except hm9p.P9Error:
                c.clunk(fid)
                raise
            return self.entry(path) + struct.pack("<QII", self.newfh((fid, unit)), FOPEN_DIRECT_IO, 0)
        if op == READ:
            fh, off, size = struct.unpack_from("<QQI", body, 0)
            fid, unit = self.fh[fh]
            out = b""
            while len(out) < size:
                want = min(unit, size - len(out))
                r = c._rpc(hm9p.TREAD, struct.pack("<IQI", fid, off + len(out), want))
                n, = struct.unpack_from("<I", r, 0)
                out += r[4:4 + n]
                if n < want:
                    break
            return out
        if op == WRITE:
            fh, off, size = struct.unpack_from("<QQI", body, 0)
            data = body[40:40 + size]
            fid, unit = self.fh[fh]
            done = 0
            while done < len(data):
                chunk = data[done:done + unit]
                r = c._rpc(hm9p.TWRITE, struct.pack("<IQI", fid, off + done, len(chunk)) + chunk)
                n, = struct.unpack_from("<I", r, 0)
                if n == 0:
                    break
                done += n
            if done == 0 and data:
                raise OSError(errno.EIO, "nothing written")
            return struct.pack("<II", done, 0)
        if op == RELEASE:
            v = self.fh.pop(struct.unpack_from("<Q", body, 0)[0], None)
            if v:
                c.clunk(v[0])
            return b""
        if op == MKDIR:
            path = self.child(nodeid, body[8:].rstrip(b"\0"))
            c.mkdir(path)
            return self.entry(path)
        if op in (UNLINK, RMDIR):
            path = self.child(nodeid, body.rstrip(b"\0"))
            c.remove(path)
            return b""
        if op in (RENAME, RENAME2):
            newdir, = struct.unpack_from("<Q", body, 0)
            old, new = body[8 if op == RENAME else 16:].split(b"\0")[:2]
            if newdir != nodeid:
                raise OSError(errno.EXDEV, "another directory")
            fid, _ = c.walk(self.child(nodeid, old))
            try:                    # Twstat: only the name
                rec = struct.pack("<HIBIQIIIQ", 0xFFFF, 0xFFFFFFFF, 0xFF, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF,
                                  0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF) + hm9p._s(new) + b"\0\0" * 3
                c._rpc(hm9p.TSTAT + 2, struct.pack("<IHH", fid, len(rec) + 2, len(rec)) + rec)
            finally:
                c.clunk(fid)
            return b""
        if op == STATFS:
            return struct.pack("<QQQQQIIII", 0, 0, 0, 0, 0, 4096, 255, 4096, 0) + b"\0" * 24
        if op in (FLUSH, FSYNC, FSYNCDIR, ACCESS):
            return b""
        raise OSError(errno.ENOSYS, "not implemented")

    def loop(self):
        while True:
            try:
                req = os.read(self.fd, 1 << 20)
            except InterruptedError:
                continue
            except OSError as e:
                if e.errno == errno.ENODEV:         # unmounted
                    return
                if e.errno in (errno.EINTR, errno.EAGAIN, errno.ENOENT):
                    continue
                raise
            if len(req) < IN_HDR.size:
                return
            _, op, unique, nodeid, _, _, _, _ = IN_HDR.unpack_from(req, 0)
            body = req[IN_HDR.size:]
            if op in (FORGET, BATCH_FORGET, INTERRUPT):
                continue                            # no reply (an interrupted request is answered when it is done)
            if op == INIT:
                major, minor, readahead = struct.unpack_from("<III", body, 0)
                if major < 7:
                    self.reply(unique, -errno.EPROTO)
                    continue
                # protocol 7.31 or the kernel's, if older: no flags; writes of at most 64 KB (cut to the device's unit here)
                self.reply(unique, 0, struct.pack("<IIIIHHIIHHI", 7, min(minor, 31), readahead, 0, 12, 9, 65536, 1, 0, 0, 0) + b"\0" * 28)
                continue
            if op == DESTROY:
                self.reply(unique, 0)
                return
            try:
                self.reply(unique, 0, self.handle(op, nodeid, body))
            except hm9p.P9Error as e:
                self.reply(unique, -errno_of(e))
            except OSError as e:
                self.reply(unique, -(e.errno or errno.EIO))
            except KeyError:
                self.reply(unique, -errno.ESTALE)

    def reply(self, unique, error, data=b""):
        try:
            os.write(self.fd, OUT_HDR.pack(OUT_HDR.size + len(data), error, unique) + data)
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.ENODEV):     # the request was interrupted, or the mount has gone
                raise


def serve(client, mountpoint, ready=None, p9=None):
    """Mount the client's tree at `mountpoint` and serve it until it is
    unmounted or SIGINT/SIGTERM arrives.  `ready()` is called once mounted.
    `p9`: the hm9p module the client is of."""
    global hm9p
    if p9 is not None:
        hm9p = p9
    why = available()
    if why:
        raise hm9p.P9Error("mount: " + why)
    if not os.path.isdir(mountpoint):
        raise hm9p.P9Error("mount: %s is not a directory" % mountpoint)
    patient(client, float(os.environ.get("HMFUSE_TIMEOUT", "10")))
    fd = mount(mountpoint)

    def stop(*_):
        unmount(mountpoint)             # the read in the loop then ends with ENODEV
    import threading
    sigs = (signal.SIGINT, signal.SIGTERM) if threading.current_thread() is threading.main_thread() else ()
    old = [signal.signal(s, stop) for s in sigs]
    try:
        if ready:
            ready()
        Fs(client, fd).loop()
    finally:
        for s, h in zip(sigs, old):
            signal.signal(s, h)
        unmount(mountpoint)
        os.close(fd)
