#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hmterm.py -- a terminal on a Hamnix Micro device's console line that
shares the line with 9P in both directions.  Python standard library only.

    hmterm.py --tty /dev/ttyUSB0
        the shell, as picocom would show it.  Ctrl-] leaves.
    hmterm.py --tty /dev/ttyUSB0 --share ~/shared
        ... and the device can mount that directory:
            hamsh$ mount /srv/pc /n/pc
    hmterm.py --tty /dev/ttyUSB0 --9p /tmp/hm.sock          (or --9p tcp:5640)
        ... and the device's files are served on that socket as 9P2000,
        while the shell goes on.  From another terminal:
            tools/hm9p.py --bridge /tmp/hm.sock ls /dev
            tools/hm9p.py --bridge /tmp/hm.sock get /tmp/notes notes.txt
        and Linux can mount the device (docs/9p.md has the exact commands).
    hmterm.py --tty /dev/ttyUSB0 ls /proc -- cat /proc/version
        no terminal: hm9p.py's commands (ls cat write put get rm mkdir stat),
        then leave.

How: the tool sends a five-byte handshake; the device's console then puts
everything in small checked frames (drivers/tty/conmux.ad): channel 0 the
console's text, channel 1 9P served by the device (`exportfs
/dev/mux/export`, which this tool types at the shell prompt when --9p or a
command needs it), channel 2 9P served by this tool (--share).  Leaving,
being killed, or pulling the cable gives the device its plain console
back (at once; after 8 s of silence when the tool died).  A damaged frame
does the same, and the tool attaches again by itself.

--tty DEV [--baud N]    a serial port (115200)
--tcp HOST:PORT         a TCP socket that carries the line (an emulator)
--unix PATH             a Unix socket that carries the line (an emulator)
--cmd 'PROG ARGS'       start PROG and use its stdin/stdout as the line
--share DIR             serve DIR to the device on channel 2 (--read-only)
--9p PATH | tcp:PORT    listen there (PORT on 127.0.0.1 only) and relay
                        9P2000 to the device, one client at a time
--root DIR              what the device exports (default /)
--no-start              do not type the exportfs command (it runs already)
--idle N                seconds of silence after which the device takes its
                        plain console back (8)
--quiet                 no "[hmterm: ...]" lines

As a module: Mux(transport) is the link (attach(), step(), keys(), text
callback, export_transport() for hm9p.Client); tests/9p/mux_test.py uses it.
"""
import binascii
import os
import select
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hm9p    # noqa: E402
import hm9pd   # noqa: E402

MAGIC = b"\x1eHMX1"
SOF = 0x7E
CTL = 15
REASONS = {1: "asked to", 2: "host silent", 3: "a byte outside a frame", 4: "bad frame header", 5: "bad frame check",
           6: "a frame is missing", 7: "window overrun", 8: "half a frame", 9: "this side saw a bad frame"}


def frame(seq, ch, payload):
    head = bytes(((seq << 4) | ch, len(payload)))
    c = binascii.crc_hqx(head, 0xFFFF)
    crc = binascii.crc_hqx(payload, c)
    return bytes((SOF,)) + head + bytes(((c ^ (c >> 8)) & 255,)) + payload + bytes((crc & 255, crc >> 8))


class Messages:
    """Cuts a byte stream into 9P messages."""

    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf += data
        out = []
        while len(self.buf) >= 7:
            size, = struct.unpack_from("<I", self.buf, 0)
            if size < 7 or size > 1 << 20:
                raise hm9p.P9Error("not 9P: a message of %d bytes" % size)
            if len(self.buf) < size:
                break
            out.append(bytes(self.buf[:size]))
            del self.buf[:size]
        return out


class Mux:
    """The framed link.  One thread: step() does everything that is due."""

    def __init__(self, tr, text=None, note=None):
        self.tr = tr
        self.text = text or (lambda b: None)        # console text from the device
        self.note = note or (lambda s: None)        # what this side has to say
        self.up = False
        self.end_reason = None                      # why the last session ended (a number, or a word)
        self.sessions = 0
        self.share = None                           # hm9pd.Server
        self.share_msgs = Messages()
        self.on_export = None                       # bytes from channel 1
        self.export_rx = bytearray()
        self.idle = None
        self.errors = 0
        self.fds = {}                               # other descriptors to watch: fd -> function
        self.tx_filter = None                       # tests: what a damaged line does to the bytes
        self.rx_filter = None
        self._reset()

    def _reset(self):
        self.rx = bytearray()
        self.rx_since = 0.0
        self.rx_seq = 0
        self.tx_seq = 0
        self.win = 256
        self.maxp = 120
        self.sent = [0, 0, 0]
        self.acked = [0, 0, 0]
        self.q = [bytearray(), bytearray(), bytearray()]
        self.flags = 0
        self.pongs = 0
        self.last_rx = time.monotonic()
        self.last_tx = 0.0
        self.closing = 0.0

    # ---- sending
    def _frame_out(self, ch, payload):
        f = frame(self.tx_seq, ch, payload)
        self.tr.write(self.tx_filter(f) if self.tx_filter else f)
        self.tx_seq = (self.tx_seq + 1) & 15
        self.last_tx = time.monotonic()

    def ctl(self, payload):
        if self.up:
            self._frame_out(CTL, payload)

    def send(self, ch, data):
        self.q[ch] += data

    def keys(self, data):
        if b"\x03" in data and len(self.q[0]) + self.sent[0] - self.acked[0] >= self.win:
            # nothing is taking keys there: Ctrl-C goes ahead of what waits
            self.q[0].clear()
            if self.up:
                self._frame_out(0, b"\x03")
            data = data[data.rindex(b"\x03") + 1:]
        self.q[0] += data

    def _flush(self):
        """One frame per channel with room in its window."""
        busy = False
        if not self.up or self.closing:
            return busy
        for ch in (0, 2, 1):
            room = self.win - (self.sent[ch] - self.acked[ch])
            n = min(len(self.q[ch]), room, self.maxp)
            if n > 0:
                self._frame_out(ch, bytes(self.q[ch][:n]))
                del self.q[ch][:n]
                self.sent[ch] += n
                busy = busy or bool(self.q[ch])
        return busy

    # ---- receiving
    def _down(self, why):
        if self.up:
            self.up = False
            self.end_reason = why
        self.closing = 0.0

    def _broken(self, what):
        """This side saw something wrong: ask the device to leave, and wait for its goodbye."""
        self.errors += 1
        if self.up and not self.closing:
            self.note("%s: leaving the shared mode to start again" % what)
            self._frame_out(CTL, b"R")
            self.closing = time.monotonic()
            self.end_reason = what

    def _frame_in(self, ch, p):
        if not self.up:
            if ch == CTL and p[:1] == b"H" and len(p) >= 6:
                self.maxp = p[2]
                self.win = p[3] | (p[4] << 8)
                self.flags = p[5]
                self.up = True
                self.sessions += 1
            return
        if ch == 0:
            self.text(p)
        elif ch == 1:
            if self.on_export:
                self.on_export(p)
            else:
                self.export_rx += p
        elif ch == 2:
            if self.share is not None:
                try:
                    for m in self.share_msgs.feed(p):
                        size, t, tag = struct.unpack_from("<IBH", m, 0)
                        self.send(2, self.share.handle(t, tag, m[7:]))
                except hm9p.P9Error as e:
                    self.share_msgs = Messages()
                    self._broken(str(e))
        elif ch == CTL and p:
            if p[:1] == b"A" and len(p) >= 6 and p[1] < 3:
                self.acked[p[1]] = struct.unpack_from("<I", p, 2)[0]
            elif p[:1] == b"p" and len(p) >= 2:
                self.flags = p[1]
                self.pongs += 1
            elif p[:1] == b"B":
                r = p[1] if len(p) > 1 else 0
                if not self.closing or r not in (1, 9):
                    self.end_reason = r
                self.up = False
                self.closing = 0.0

    def _feed(self, data):
        now = time.monotonic()
        if not self.rx:
            self.rx_since = now
        self.rx += data
        self.last_rx = now
        plain = bytearray()
        while self.rx:
            if self.rx[0] != SOF:
                i = self.rx.find(bytes((SOF,)))
                i = len(self.rx) if i < 0 else i
                plain += self.rx[:i]
                del self.rx[:i]
                continue
            if len(self.rx) < 4:
                break
            b1, n = self.rx[1], self.rx[2]
            c = binascii.crc_hqx(bytes(self.rx[1:3]), 0xFFFF)
            if n > 120 or self.rx[3] != (c ^ (c >> 8)) & 255:
                plain.append(self.rx[0])
                del self.rx[:1]
                continue
            if len(self.rx) < 6 + n:
                break
            p = bytes(self.rx[4:4 + n])
            if binascii.crc_hqx(p, c) != self.rx[4 + n] | (self.rx[5 + n] << 8):
                bad = bytes(self.rx[:6 + n + 16]).hex()
                plain.append(self.rx[0])
                del self.rx[:1]
                if self.up:
                    self._broken("a frame from the device failed its check (%d bytes, then 16 more: %s)" % (6 + n, bad))
                continue
            del self.rx[:6 + n]
            self.rx_since = now
            if plain:
                self._plain(bytes(plain))
                plain = bytearray()
            if self.up and (b1 >> 4) != self.rx_seq:
                self.rx_seq = ((b1 >> 4) + 1) & 15
                self._broken("a frame from the device is missing")
                continue
            self.rx_seq = ((b1 >> 4) + 1) & 15
            self._frame_in(b1 & 15, p)
        if plain:
            self._plain(bytes(plain))

    def _plain(self, data):
        """Bytes outside any frame: the device is talking as a plain console."""
        self.text(data)
        if self.up:
            self._broken("text outside a frame")

    def step(self, timeout=0.05):
        """Send what is due, wait up to `timeout` for anything, handle it."""
        now = time.monotonic()
        if self.up and not self.closing:
            if self._flush():
                timeout = 0
            if now - self.last_tx >= 2.0:
                self._frame_out(CTL, b"P")
            if now - self.last_rx > 7.0:
                self.note("the device has been silent for 7 s")
                self._down("device silent")
        if self.closing and now - self.closing > 1.5:
            self._down(self.end_reason)                 # no goodbye came
        if self.rx and now - self.rx_since > 1.0:
            self._plain(bytes(self.rx[:1]))             # half a frame that never ended
            del self.rx[:1]
            self._feed(b"")
        try:
            r, _, _ = select.select([self.tr.rfd] + list(self.fds), [], [], timeout)
        except InterruptedError:
            return
        for fd in r:
            if fd == self.tr.rfd:
                d = os.read(fd, 4096)
                if not d:
                    raise hm9p.P9Error("the line was closed")
                self.tr.log += d
                if len(self.tr.log) > 1 << 17:
                    del self.tr.log[:-65536]
                self._feed(self.rx_filter(d) if self.rx_filter else d)
            elif fd in self.fds:
                self.fds[fd]()

    def run(self, seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if until is not None and until():
                return True
            self.step(min(0.05, max(0.0, end - time.monotonic())))
        return until is not None and until()

    # ---- sessions
    def attach(self, tries=6, wait=1.6):
        """The handshake.  Raises P9Error when the device does not answer."""
        for _ in range(tries):
            self._reset()
            self.up = False
            self.tr.write(MAGIC)
            if self.run(wait, lambda: self.up):
                self.share_msgs = Messages()
                self.export_rx = bytearray()
                if self.idle is not None:
                    self.ctl(bytes((ord("T"), self.idle)))
                if self.share is not None:
                    self.ctl(b"S")
                self.ping()
                return
        raise hm9p.P9Error("the device does not answer the handshake (is it Hamnix Micro 0.8 or later, at 115200?)")

    def reattach(self):
        """After the link went down: quiet for a moment (the device drops input until then), then attach."""
        self.run(0.9)
        self.attach()

    def detach(self):
        """Give the device its plain console back."""
        if self.up:
            self._frame_out(CTL, b"Q")
            self.closing = time.monotonic()
            self.end_reason = 1
            self.run(2.0, lambda: not self.up)
            self.run(0.2)

    def ping(self, timeout=3.0):
        """Ask for the device's flags (bit 0: a server reads /dev/mux/export; bit 1: /srv/pc is posted)."""
        n = self.pongs
        self.ctl(b"P")
        if not self.run(timeout, lambda: self.pongs != n or not self.up) or not self.up:
            raise hm9p.P9Error("no answer to a ping")
        return self.flags

    def start_export(self, root="/", timeout=8.0):
        """Type the exportfs command at the shell prompt unless a server is there already."""
        if self.ping() & 1:
            return True
        seen = bytearray()
        old = self.text

        def tap(b):
            seen.extend(b)
            old(b)
        self.text = tap
        try:
            self.keys(b"\r")
            if not self.run(3.0, lambda: b"hamsh$ " in seen):
                return False
            self.keys(b"exportfs /dev/mux/export %s &\r" % root.encode())
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if self.ping() & 1:
                    return True
                self.run(0.2)
            return False
        finally:
            self.text = old

    def export_transport(self, tick=None):
        return MuxTransport(self, tick)


class MuxTransport:
    """Channel 1 as hm9p.Client wants its transport (blocking, with timeouts)."""

    def __init__(self, mux, tick=None):
        self.mux = mux
        self.tick = tick
        self.proc = None
        self.log = mux.tr.log
        self.pending = b""

    def write(self, data):
        self.mux.send(1, data)

    def read_exact(self, n, timeout=10.0):
        end = time.monotonic() + timeout
        m = self.mux
        while len(m.export_rx) < n:
            if not m.up:
                raise hm9p.P9Error("the link to the device went down")
            if time.monotonic() > end:
                raise hm9p.P9Error("timeout: wanted %d bytes, have %d" % (n, len(m.export_rx)))
            m.step(0.05)
            if self.tick:
                self.tick()
        d = bytes(m.export_rx[:n])
        del m.export_rx[:n]
        return d

    def close(self):
        pass


class Bridge:
    """A listening socket whose clients speak 9P2000 with the device's server on channel 1.

    Messages are relayed whole and unchanged, with one exception.  Linux's
    9P client refuses a server whose message size is below 4096, and a
    small board's is (the Feather's exportfs: 1048).  Such an Rversion goes
    to the client as 4096; the board's Ropen and Rcreate still carry its
    real I/O unit, which every client keeps its reads and writes to, and a
    request that is too long for the board all the same is answered here
    with an error instead of being sent."""

    def __init__(self, mux, where, note):
        self.mux, self.note = mux, note
        if where.startswith("tcp:"):
            self.ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.ls.bind(("127.0.0.1", int(where[4:])))
            self.path = None
        else:
            if os.path.exists(where):
                os.unlink(where)
            self.ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.ls.bind(where)
            os.chmod(where, 0o600)
            self.path = where
        self.ls.listen(4)
        self.client = None
        self.owed = set()               # tags of requests the device has not answered
        self.to_dev = Messages()
        self.from_dev = Messages()
        self.dropped = 0.0
        self.dev_msize = 1 << 20        # the device's, once its Rversion has passed
        mux.on_export = self._from_device

    def tick(self):
        """Call often: takes the next client when the last one is done with."""
        if self.owed and self.client is None and time.monotonic() - self.dropped > 10.0:
            self.note("9P socket: the device never answered %d requests of a client that left" % len(self.owed))
            self.owed.clear()
        free = self.client is None and not self.owed and self.mux.up
        if free:
            self.mux.fds[self.ls.fileno()] = self._accept
        else:
            self.mux.fds.pop(self.ls.fileno(), None)     # one at a time; the next waits in the listen queue

    def _accept(self):
        self.client, _ = self.ls.accept()
        self.to_dev = Messages()
        self.mux.fds[self.client.fileno()] = self._from_client
        self.mux.fds.pop(self.ls.fileno(), None)

    def _drop(self):
        if self.client is not None:
            del self.mux.fds[self.client.fileno()]
            self.client.close()
            self.client = None
            self.dropped = time.monotonic()

    def _from_client(self):
        if len(self.mux.q[1]) > 8192:
            return                      # the line is slower than the socket: let the client wait
        try:
            d = self.client.recv(4096)
        except OSError:
            d = b""
        if not d:
            self._drop()
            return
        try:
            for m in self.to_dev.feed(d):
                if m[4] == 100:
                    self.dev_msize = 1 << 20
                elif len(m) > self.dev_msize:
                    e = b"the message is longer than this device takes"
                    self.client.sendall(struct.pack("<IBHH", 9 + len(e), 107, struct.unpack_from("<H", m, 5)[0], len(e)) + e)
                    continue
                self.owed.add(struct.unpack_from("<H", m, 5)[0])
                self.mux.send(1, m)
        except hm9p.P9Error as e:
            self.note("9P socket: %s" % e)
            self._drop()

    def _from_device(self, p):
        try:
            msgs = self.from_dev.feed(p)
        except hm9p.P9Error:
            self.from_dev = Messages()
            self.mux._broken("the device's 9P channel is out of step")
            return
        for m in msgs:
            self.owed.discard(struct.unpack_from("<H", m, 5)[0])
            if m[4] == 101 and len(m) >= 11:
                self.dev_msize, = struct.unpack_from("<I", m, 7)
                if self.dev_msize < 4096:
                    m = m[:7] + struct.pack("<I", 4096) + m[11:]
            if self.client is not None:
                try:
                    self.client.sendall(m)
                except OSError:
                    self._drop()

    def link_down(self):
        """The session ended: a client's requests will never be answered."""
        self._drop()
        self.owed.clear()
        self.from_dev = Messages()

    def close(self):
        self._drop()
        self.mux.fds.pop(self.ls.fileno(), None)
        self.ls.close()
        if self.path:
            try:
                os.unlink(self.path)
            except OSError:
                pass


def main(argv):
    tty = cmd = tcp = unix = share = ninep = None
    baud, root, start, idle, ro, quiet = 115200, "/", True, None, False, False
    i = 0
    while i < len(argv) and argv[i].startswith("--") and argv[i] != "--":
        a = argv[i]
        if a in ("--no-start", "--read-only", "--quiet"):
            start, ro, quiet = start and a != "--no-start", ro or a == "--read-only", quiet or a == "--quiet"
            i += 1
            continue
        if i + 1 >= len(argv):
            raise SystemExit(__doc__)
        v = argv[i + 1]
        if a == "--tty":
            tty = v
        elif a == "--baud":
            baud = int(v)
        elif a == "--cmd":
            cmd = v.split()
        elif a == "--tcp":
            tcp = v
        elif a == "--unix":
            unix = v
        elif a == "--share":
            share = v
        elif a == "--9p":
            ninep = v
        elif a == "--root":
            root = v
        elif a == "--idle":
            idle = int(v)
        else:
            raise SystemExit(__doc__)
        i += 2
    words = argv[i:]
    if [tty, cmd, tcp, unix].count(None) != 3 or (share and not os.path.isdir(share)):
        raise SystemExit(__doc__)
    try:
        tr = hm9p.Transport.tty(tty, baud) if tty else hm9p.Transport.command(cmd) if cmd else \
            hm9p.Transport.tcp(tcp) if tcp else hm9pd.unix_transport(unix)
    except (OSError, hm9p.P9Error) as e:
        raise SystemExit("hmterm: %s" % e)
    out = sys.stdout.buffer
    interactive = not words
    saved = None

    def text(b):
        if interactive:
            out.write(b)
            out.flush()

    def note(s):
        if not quiet:
            sys.stderr.write("\r\n[hmterm: %s]\r\n" % s)
            sys.stderr.flush()

    m = Mux(tr, text, note)
    m.idle = idle
    if share:
        m.share = hm9pd.Server(None, share, ro)
    bridge = None
    rc = 0
    stdin_fd = sys.stdin.fileno()
    done = []

    def from_stdin():
        try:
            d = os.read(stdin_fd, 1024)
        except OSError:
            d = b""
        if not d:
            del m.fds[stdin_fd]         # no more keys; the rest goes on
            return
        if saved is not None and b"\x1d" in d:
            m.keys(d[:d.index(b"\x1d")])
            done.append(1)
            return
        m.keys(d)

    def session_start():
        if (ninep or words) and start and not m.start_export(root):
            note("no shell prompt, or exportfs did not start: type `exportfs /dev/mux/export &` there for 9P")
            return False
        return True

    try:
        if cmd:
            tr.read_until(b"hamsh$ ", 60)
            time.sleep(0.5)
        m.attach()
        if words:
            if not session_start():
                raise hm9p.P9Error("the device's 9P server is not running")
            try:
                hm9p.run_commands(hm9p.Client(m.export_transport()), words)
            except hm9p.P9Error as e:
                sys.stderr.write("hmterm: %s\n" % e)
                rc = 1
        else:
            if ninep:
                bridge = Bridge(m, ninep, note)
            session_start()
            if os.isatty(stdin_fd):
                import termios
                import tty as ttymod
                saved = termios.tcgetattr(stdin_fd)
                ttymod.setraw(stdin_fd)
                note("attached%s%s; Ctrl-] leaves" % ("; sharing %s as /srv/pc" % share if share else "",
                                                      "; 9P on %s" % ninep if ninep else ""))
            m.fds[stdin_fd] = from_stdin
            while not done:
                m.step(0.05)
                if bridge:
                    bridge.tick()
                if not m.up:
                    why = m.end_reason
                    note("the shared mode ended (%s); attaching again" % REASONS.get(why, why))
                    if bridge:
                        bridge.link_down()
                    while not done:
                        try:
                            m.reattach()
                            session_start()
                            break
                        except hm9p.P9Error:
                            note("no answer; trying again (Ctrl-] leaves)")
        m.detach()
    except hm9p.P9Error as e:
        sys.stderr.write("\r\nhmterm: %s\r\n" % e)
        rc = 2
    except KeyboardInterrupt:
        rc = 130
    finally:
        try:
            m.detach()
        except (OSError, hm9p.P9Error):
            pass
        if saved is not None:
            import termios
            termios.tcsetattr(stdin_fd, termios.TCSANOW, saved)
        if bridge:
            bridge.close()
        tr.close()
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
