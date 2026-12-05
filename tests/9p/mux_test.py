#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""mux_test.py (--unix PATH | --tcp HOST:PORT) BUILD_USER_DIR WORKDIR [--small] [--halt]

The console line shared (drivers/tty/conmux.ad, tools/hmterm.py): a running
Hamnix Micro whose console UART is on a socket that can be connected to
more than once (QEMU: -serial unix:PATH,server=on,wait=off; Renode: a TCP
server socket).  As the host tool's module first, then the tool itself as a
program:
  * the handshake; the shell through channel 0
  * a PC directory mounted on the device (channel 2, /srv/pc): listed,
    read, copied from, written to, a program in it run, a long read in the
    background while commands are typed
  * the device's tree from the host (channel 1, exportfs /dev/mux/export):
    /bin/hamsh fetched and compared with the build's while commands are
    typed and answered; a file put and read back
  * a damaged frame and a lost byte, in each direction: noticed, the plain
    console is back, the tool attaches again, the 9P server on the device
    is still there and a new client works
  * a host that falls silent: the plain console is back by itself
  * hmterm.py as a program: terminal on stdin/stdout, --share, --9p with
    hm9p.py --bridge as its client and a raw 9P2000 client of the kind
    Linux's v9fs is; then killed with SIGKILL: the plain console is back
  * hmterm.py with commands instead of a terminal; hmterm.py on a pty:
    Ctrl-C goes to the device, Ctrl-] leaves, the plain console is back at once
--small: sizes for the Feather's memory.  MUX_QUICK=1 in the environment:
short transfers, for trying a change (one check then fails by design).
Prints one "[mux] ok:" or "FAIL:" line per check; exit status = failures.
"""
import os
import signal
import socket
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "..", "..", "tools")
sys.path.insert(0, TOOLS)
import hm9p      # noqa: E402
import hm9pd     # noqa: E402
import hmterm    # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(("[mux] ok: " if cond else "[mux] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def connect(kind, where):
    return hm9pd.unix_transport(where) if kind == "--unix" else hm9p.Transport.tcp(where)


def plain_prompt(tr, tries=30):
    """A plain console: Enter until the shell's prompt comes."""
    for _ in range(tries):
        tr.write(b"\r")
        try:
            tr.read_until(b"hamsh$ ", 2.0)
            return True
        except hm9p.P9Error:
            pass
    return False


class Dev:
    """The link and what the console said."""

    def __init__(self, tr, logpath=None):
        self.txt = bytearray()
        self.notes = []
        self.log = open(logpath, "wb") if logpath else None     # everything the console said, for a post-mortem
        self.m = hmterm.Mux(tr, self.text, self.notes.append)

    def text(self, b):
        self.txt.extend(b)
        if self.log:
            self.log.write(b)
            self.log.flush()

    def sh(self, cmd, expect, timeout=30.0):
        """Type a command; True when `expect` appears in what the console prints after it."""
        del self.txt[:]
        self.m.keys(cmd.encode() + b"\r")
        return self.m.run(timeout, lambda: expect.encode() in self.txt)

    def tail(self):
        return bytes(self.txt[-300:])

    def settle(self):
        """Wait until the device's seconds are as long as this machine's.
        An emulator that fell behind while the device was busy catches up
        when it idles, by running faster than the clock: eight of its
        seconds can pass between two of the host's pings, and the six
        seconds a server waits for the host to come back can be over in
        one.  A board has no such thing.  Returns how many tries it took."""
        for n in range(1, 120):
            t0 = time.monotonic()
            if not self.sh("sleep 1 ; echo settled | tr a-z A-Z", "SETTLED\r", 30):
                break
            if time.monotonic() - t0 >= 0.9:
                return n
        return 0


def damage_once(kind, least=40, at=30):
    """A filter that flips a bit in, or drops, one byte: byte number `at` of
    the first frame of `least` payload bytes or more that begins after it is armed (a
    read from the line may hold part of a frame or several: the filter
    follows the frames through the stream)."""
    state = {"done": False, "skip": 0, "left": -1, "head": b""}

    def f(data):
        if state["done"]:
            return data
        out = bytearray()
        for b in data:
            if state["left"] >= 0:                  # inside the frame chosen
                if state["left"] == 0:
                    state["done"] = True
                    state["left"] = -2
                    if kind == "flip":
                        out.append(b ^ 0x10)
                    continue
                state["left"] -= 1
            elif state["left"] == -1:
                if state["skip"]:                   # inside a frame that is passed over
                    state["skip"] -= 1
                else:
                    state["head"] += bytes((b,))
                    if state["head"][0] != 0x7E:
                        state["head"] = b""         # not in step yet (armed in the middle of a frame)
                    elif len(state["head"]) == 3:
                        n = state["head"][2]
                        state["head"] = b""
                        if n >= least:
                            state["left"] = at - 3
                        else:
                            state["skip"] = n + 3
            out.append(b)
        return bytes(out)
    f.state = state
    return f


def main(argv):
    if len(argv) < 4 or argv[0] not in ("--unix", "--tcp"):
        raise SystemExit(__doc__)
    kind, where, udir, work = argv[:4]
    small = "--small" in argv[4:]
    halt = "--halt" in argv[4:]
    hamsh = open(os.path.join(udir, "hamsh"), "rb").read()
    pc = os.path.join(work, "pc")
    os.makedirs(os.path.join(pc, "sub"), exist_ok=True)
    for f in os.listdir(pc):
        if os.path.isfile(os.path.join(pc, f)):
            os.unlink(os.path.join(pc, f))
    open(os.path.join(pc, "readme"), "w").write("a file on the PC\n")
    exact = bytes((i * 13 + 7) & 255 for i in range(1500 if small else 9000))
    open(os.path.join(pc, "exact.bin"), "wb").write(exact)
    nlines = 2500 if small else 12000
    if os.environ.get("MUX_QUICK"):
        nlines = 100
        hamsh = open(os.path.join(udir, "wc"), "rb").read()
    open(os.path.join(pc, "long.txt"), "w").write("".join("line %06d of the long file\n" % i for i in range(nlines)))
    longsize = os.path.getsize(os.path.join(pc, "long.txt"))
    open(os.path.join(pc, "pchello"), "wb").write(open(os.path.join(udir, "hello"), "rb").read())

    tr = connect(kind, where)
    try:
        if not check(plain_prompt(tr), "a plain console first: Enter gives the shell's prompt"):
            return 1
        time.sleep(0.5)
        d = Dev(tr, os.path.join(work, "console.log"))
        m = d.m
        m.share = hm9pd.Server(None, pc)
        t0 = time.monotonic()
        m.attach()
        check(m.up and m.win >= 128 and m.maxp >= 32,
              "the handshake (5 bytes) is answered with a hello frame in %.2f s: window %d, %d-byte frames"
              % (time.monotonic() - t0, m.win, m.maxp))
        check(d.sh("echo through-channel-0 | tr a-z A-Z", "THROUGH-CHANNEL-0"), "the shell through channel 0: a pipeline typed and answered in frames")

        # ---- channel 2: the PC's directory on the device
        check(m.ping() & 2, "the host said it shares a directory: /srv/pc is posted (the device's flags)")
        check(d.sh("ls /srv", "pc"), "ls /srv shows pc")
        check(d.sh("mount /srv/pc /n/pc ; ls /n/pc | tr a-z A-Z", "README"), "mount /srv/pc /n/pc ; ls /n/pc: the PC's files")
        check(d.sh("cat /n/pc/readme | tr a-z A-Z", "A FILE ON THE PC") and
              d.sh("cat /proc/self/ns | grep pc | tr a-z A-Z", "MOUNT /SRV/PC /N/PC\r"),
              "cat /n/pc/readme; /proc/self/ns shows the mount as the command that made it (mount /srv/pc /n/pc)")
        check(d.sh("cp /n/pc/exact.bin /tmp/exact ; echo cp-done | tr a-z A-Z", "CP-DONE\r", 60),
              "cp /n/pc/exact.bin /tmp/exact (%d bytes, every byte value)" % len(exact))
        check(d.sh("echo made-on-the-device > /n/pc/note ; echo wrote | tr a-z A-Z", "WROTE") and
              open(os.path.join(pc, "note")).read() == "made-on-the-device\n", "echo ... > /n/pc/note: the file is on the PC")
        # a program that is a file on the PC: loaded through the mount into
        # the program arena and run; then the PC's directory as part of /bin
        ran = d.sh("/n/pc/pchello with two ; echo pc-prog $status | tr a-z A-Z", "PC-PROG 3\r", 60)
        bound = d.sh("bind -a /n/pc /bin ; pchello a b c d ; echo bound-prog $status | tr a-z A-Z", "BOUND-PROG 5\r", 60)
        d.sh("unmount /n/pc /bin ; echo ub | tr a-z A-Z", "UB\r")
        check(ran and bound, "a program stored on the PC runs on the device: /n/pc/pchello (its exit status is its argument count), and by name after bind -a /n/pc /bin")
        # a long read in the background, commands meanwhile
        r0 = m.share.requests
        want = b" %d\r" % longsize
        m.keys(b"wc < /n/pc/long.txt > /tmp/wc.out &\r")
        m.run(1.0)
        during, n, ok = 0, 0, False
        t0 = time.monotonic()
        while time.monotonic() - t0 < 240 and not ok:
            n += 1
            if not d.sh("cat /tmp/wc.out ; echo mark-%d | tr a-z A-Z" % n, "MARK-%d\r" % n, 60):
                break
            if want in d.txt:
                ok = True                       # wc has written its counts: it is done
            else:
                during += 1
        dt = time.monotonic() - t0
        check(ok and during >= 2,
              "wc < /n/pc/long.txt in the background (%d bytes, %d requests to the PC, %.1f s): %d commands typed and answered while it ran; its count is right"
              % (longsize, m.share.requests - r0, dt, during))

        # ---- channel 1: the device's tree from the host
        check(m.start_export("/"), "`exportfs /dev/mux/export &` typed at the prompt; the device reports a server reading the channel")
        # ---- both directions at once, and programs started beside them.  On the
        # real Feather (version 0.8) this is where `cp` could not be loaded:
        # exportfs running, /srv/pc mounted, and a shell of 112 KB.
        hello = open(os.path.join(udir, "hello"), "rb").read()
        cp_ok = d.sh("cp /bin/hello /n/pc/hello-copy ; echo cp-both $status | tr a-z A-Z", "CP-BOTH 0\r", 90)
        try:
            same = open(os.path.join(pc, "hello-copy"), "rb").read() == hello
        except OSError:
            same = False
        check(cp_ok and same, "exportfs serving and /srv/pc mounted at once: cp /bin/hello /n/pc/hello-copy starts and the PC has the file (%d bytes, identical)" % len(hello))
        nh = len([f for f in os.listdir(udir) if "." not in f and "h" in f])
        check(d.sh("ls /bin | grep h | wc ; echo pipe-both $status | tr a-z A-Z", "PIPE-BOTH 0\r", 90) and (b"%d %d " % (nh, nh)) in d.txt,
              "... and a pipeline of three programs beside them: ls /bin | grep h | wc counts %d names" % nh)
        marks = {"sent": 0, "seen": 0, "busy": False}

        def tick():
            # one command at a time while the transfer runs
            if marks["busy"]:
                if (b"TICK-%d\r" % marks["sent"]) in d.txt:
                    marks["seen"] += 1
                    marks["busy"] = False
            else:
                marks["sent"] += 1
                marks["busy"] = True
                del d.txt[:]
                m.keys(b"echo tick-%d | tr a-z A-Z\r" % marks["sent"])
        c = hm9p.Client(m.export_transport(tick))
        t0 = time.monotonic()
        got = c.read("/bin/wc" if os.environ.get("MUX_QUICK") else "/bin/hamsh")
        dt = time.monotonic() - t0
        seen = marks["seen"]
        check(got == hamsh and seen >= 3,
              "/bin/hamsh fetched over channel 1 (%d bytes in %.1f s, msize %d) is the build's file; %d commands typed and answered meanwhile"
              % (len(got), dt, c.msize, seen))
        c.tr.tick = None
        m.run(3.0, lambda: (b"TICK-%d\r" % marks["sent"]) in d.txt)
        check(c.read("/tmp/exact") == exact, "the file the device copied from /n/pc, read back over channel 1: identical")
        blob = bytes((i * 7 + 3) & 255 for i in range(3000 if small else 20000))
        marks.update(sent=100, seen=0, busy=False)
        c.tr.tick = tick
        c.write("/tmp/put", blob)
        back = c.read("/tmp/put")
        c.tr.tick = None
        m.run(3.0, lambda: (b"TICK-%d\r" % marks["sent"]) in d.txt)
        check(back == blob and marks["seen"] >= 1,
              "%d bytes put and read back while %d more commands were answered" % (len(blob), marks["seen"]))
        c.remove("/tmp/put")
        c.remove("/tmp/exact")
        st = dict(l.split(":") for l in c.read("/proc/console").decode().splitlines())
        check(int(st["mux_on"]) == 1 and int(st["mux_errors"]) == 0 and int(st["dropped"]) == 0 and int(st["uart_overruns"]) == 0,
              "/proc/console: %s frames in, %s out, no error, nothing dropped, ring peak %s"
              % (st["mux_frames_in"].strip(), st["mux_frames_out"].strip(), st["ring_peak"].strip()))

        # ---- a line that damages bytes
        m.ctl(b"T\x3c")              # 60 s of silence allowed while this goes on (see settle)
        for direction, how, what in (("tx", "flip", "a bit flipped in a frame to the device"),
                                     ("tx", "drop", "a byte lost from a frame to the device"),
                                     ("rx", "flip", "a bit flipped in a frame from the device"),
                                     ("rx", "drop", "a byte lost from a frame from the device")):
            f = damage_once(how, 20, 12) if direction == "tx" else damage_once(how)
            d.settle()
            del d.txt[:]
            if direction == "tx":
                m.tx_filter = f
            else:
                m.rx_filter = f
            try:
                c.read("/bin/hello")
                broke = False
            except hm9p.P9Error:
                broke = True
            m.tx_filter = m.rx_filter = None
            m.run(3.0, lambda: not m.up)
            why = m.end_reason
            down = not m.up
            m.run(0.3)
            t0 = time.monotonic()
            try:
                m.idle = 60
                m.reattach()
            except hm9p.P9Error as e:
                check(False, "%s: attaching again failed: %s" % (what, e))
                break
            shell = d.sh("echo back-again | tr a-z A-Z", "BACK-AGAIN")
            srv = m.ping() & 1
            try:
                c = hm9p.Client(m.export_transport())
                good = c.read("/bin/hello") == open(os.path.join(udir, "hello"), "rb").read()
            except hm9p.P9Error as e:
                good = False
                why = "%s; then: %s" % (why, e)
            if not (f.state["done"] and broke and down and shell and srv and good):
                sys.stderr.write("damaged %s, request failed %s, down %s, shell %s, server %s, new client %s\n%r\n%r\n"
                                 % (f.state["done"], broke, down, shell, srv, good, d.notes[-4:], d.tail()))
            check(f.state["done"] and broke and down and shell and srv and good,
                  "%s: noticed (%s), the request fails, the mode ends; attached again %.1f s later: the shell answers, exportfs is still there, a new client reads /bin/hello intact"
                  % (what, hmterm.REASONS.get(why, why), time.monotonic() - t0))
        # the mount from before the errors is dead; a new one works
        dead = d.sh("cat /n/pc/readme ; echo x-done | tr a-z A-Z", "X-DONE\r", 20) and b"server has gone" in d.txt
        again = d.sh("unmount /n/pc ; mount /srv/pc /n/pc ; cat /n/pc/readme | tr a-z A-Z", "A FILE ON THE PC", 20)
        check(dead and again, "the mount of /srv/pc from the broken session says \"9P: the server has gone\"; unmount and mount again: it works")
        d.sh("unmount /n/pc ; echo um | tr a-z A-Z", "UM")

        # ---- the host falls silent
        d.settle()
        m.ctl(b"T\x02")
        m.run(0.5)
        t0 = time.monotonic()
        try:
            said = tr.read_until(b"a plain console again", 15)
        except hm9p.P9Error:
            said = b""
        dt = time.monotonic() - t0
        check(b"nothing from the host tool" in said, "the host silent (limit set to 2 s): after %.1f s the device says so in plain text" % dt)
        tr.write(b"echo plain-console | tr a-z A-Z\r")
        try:
            tr.read_until(b"PLAIN-CONSOLE\r", 20)
            plain = True
        except hm9p.P9Error:
            plain = False
        tr.write(b"cat /proc/tasks | grep exportfs ; echo tasks-end\r")
        try:
            got = tr.read_until(b"\r\ntasks-end", 20).decode("latin1").replace("\r", "")
            rows = [l for l in got.split("\n") if l.endswith(" exportfs")]
            if rows:
                print("[mux] info: exportfs rows left: %r" % rows, flush=True)
        except hm9p.P9Error:
            pass
        tr.write(b"cat /proc/tasks | grep -c exportfs\r")
        try:
            tr.read_until(b"\r\n0\r\n", 20)
            gone = True
        except hm9p.P9Error:
            gone = False
        check(plain and gone, "... and the console is plain again: a pipeline typed bare runs; exportfs has ended with the session")
        for _ in range(60):             # as Dev.settle, on the plain console
            t0 = time.monotonic()
            tr.write(b"sleep 1 ; echo settled | tr a-z A-Z\r")
            tr.read_until(b"SETTLED\r", 30)
            if time.monotonic() - t0 >= 0.9:
                break
        tr.close()

        # ---- the tool itself
        sock = os.path.join(work, "9p.sock")
        args = [sys.executable, "-I", os.path.join(TOOLS, "hmterm.py"), kind, where, "--share", pc, "--9p", sock, "--quiet", "--idle", "20"]
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        out = bytearray()
        os.set_blocking(p.stdout.fileno(), False)

        def term(expect, timeout=30.0):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                try:
                    b = os.read(p.stdout.fileno(), 4096)
                    if b:
                        out.extend(b)
                except BlockingIOError:
                    time.sleep(0.05)
                if expect in out:
                    return True
            return False
        ok = term(b"exportfs /dev/mux/export", 30) and term(b"hamsh$ ", 10)
        time.sleep(1.0)
        del out[:]
        p.stdin.write(b"mount /srv/pc /n/pc ; cat /n/pc/readme | tr a-z A-Z\r")
        ok = ok and term(b"A FILE ON THE PC")
        check(ok, "hmterm.py --share DIR --9p SOCK as a program: its terminal (stdin/stdout) runs a command that reads the shared directory")
        r = subprocess.run([sys.executable, "-I", os.path.join(TOOLS, "hm9p.py"), "--bridge", sock, "cat", "/proc/version", "--", "ls", "/dev/mux"],
                           capture_output=True, timeout=60)
        o = r.stdout.decode()
        if r.returncode != 0:
            sys.stderr.write(r.stderr.decode())
        check(r.returncode == 0 and "Hamnix Micro" in o and "export" in o,
              "hm9p.py --bridge SOCK cat /proc/version -- ls /dev/mux, as a second program while the terminal is attached: the device's files")
        del out[:]
        p.stdin.write(b"echo still-here | tr a-z A-Z\r")
        check(term(b"STILL-HERE"), "... and the terminal still answers")
        # the way Linux's 9P client (v9fs, 9p2000) talks: a large msize, an
        # attach with a user name and no afid, a clone, requests with other tags
        sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sk.connect(sock)
        vt = hm9p.Transport(sk.fileno(), sk.fileno())
        vt.sock = sk
        try:
            v = V9(vt)
            check(v.linux_like(os.path.join(udir, "hello")), "a raw 9P2000 client on the socket doing what Linux's v9fs does: %s" % v.did)
        except (hm9p.P9Error, struct.error) as e:
            check(False, "the v9fs-like client: %s" % e)
        vt.close()
        del out[:]
        p.stdin.write(b"unmount /n/pc ; echo um | tr a-z A-Z\r")
        term(b"UM")
        p.send_signal(signal.SIGKILL)
        p.wait()
        t0 = time.monotonic()
        tr = connect(kind, where)
        try:
            said = tr.read_until(b"a plain console again", 60)
        except hm9p.P9Error:
            said = b""
        dt = time.monotonic() - t0
        ok = b"nothing from the host tool for 20 s" in said and plain_prompt(tr, 5)
        tr.write(b"echo after-the-kill | tr a-z A-Z\r")
        try:
            tr.read_until(b"AFTER-THE-KILL\r", 20)
        except hm9p.P9Error:
            ok = False
        check(ok, "hmterm.py (--idle 20) killed with SIGKILL: %.1f s later the device says that nothing came for 20 s, and a plain console answers" % dt)
        # ---- the tool without a terminal, and with a real one (a pty)
        tr.close()
        r = subprocess.run([sys.executable, "-I", os.path.join(TOOLS, "hmterm.py"), kind, where, "--quiet",
                            "cat", "/proc/version", "--", "stat", "/bin/hello"], capture_output=True, timeout=120)
        o = r.stdout.decode()
        check(r.returncode == 0 and "Hamnix Micro" in o and "hello mode" in o,
              "hmterm.py cat /proc/version -- stat /bin/hello: no terminal, the commands' output, exit status 0")
        import pty
        master, slave = pty.openpty()
        p = subprocess.Popen([sys.executable, "-I", os.path.join(TOOLS, "hmterm.py"), kind, where], stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        os.set_blocking(master, False)
        seen = bytearray()

        def ptyterm(expect, timeout=30.0):
            end = time.monotonic() + timeout
            while time.monotonic() < end and expect not in seen:
                try:
                    seen.extend(os.read(master, 4096))
                except BlockingIOError:
                    time.sleep(0.05)
                except OSError:
                    break
            return expect in seen
        ok = ptyterm(b"Ctrl-] leaves")
        os.write(master, b"echo on-a-pty | tr a-z A-Z\r")
        ok = ok and ptyterm(b"ON-A-PTY\r")
        os.write(master, b"\x03")                 # raw mode: Ctrl-C goes to the device, it does not end the tool
        time.sleep(0.5)
        alive = p.poll() is None
        os.write(master, b"\x1d")
        try:
            rc = p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
            rc = -1
        os.close(master)
        t0 = time.monotonic()
        tr = connect(kind, where)
        back = plain_prompt(tr, 3)
        check(ok and alive and rc == 0 and back,
              "hmterm.py on a terminal (a pty): it says it is attached, a command typed there runs, Ctrl-C does not end the tool, Ctrl-] does (status 0), and the plain console answers %.1f s later"
              % (time.monotonic() - t0))
        # the watchdog that ended those sessions runs on the reaper's stack
        tr.write(b"cat /proc/stacks\r")
        try:
            st = tr.read_until(b" reaper\r", 20).decode("latin1").splitlines()[-1].split()
            print("[mux] info: the reaper thread's stack after all of this: %s of %s bytes used" % (st[1], st[2]), flush=True)
            check(int(st[1]) + 200 <= int(st[2]), "the reaper thread, which ends a silent session, has stack to spare (%s of %s bytes used)" % (st[1], st[2]))
        except (hm9p.P9Error, ValueError, IndexError):
            check(False, "/proc/stacks has no line for the reaper thread")
        if halt:
            tr.write(b"halt 0\r")
            tr.read_until(b"exit status 0", 20)
    except hm9p.P9Error as ex:
        check(False, "the session broke: %s" % ex)
        sys.stderr.write(repr(bytes(tr.log[-400:])) + "\n")
        try:
            for n in d.notes:                 # what the host tool saw go wrong
                print("[mux] note: %s" % n)
        except NameError:
            pass
        try:                                  # the device's counters, over the plain console it fell back to
            time.sleep(2.0)
            tr.write(b"\rcat /dev/usb/stats ; echo stats-end\r")
            got = tr.read_until(b"stats-end\r\n", 20)
            print("[mux] info: device after the break: %r" % got[-700:])
        except Exception as ex2:             # (a post-mortem only)
            print("[mux] info: no counters: %s" % ex2)
    finally:
        try:
            tr.close()
        except OSError:
            pass
    print("[mux] %d checks, %d failed" % (checks, fails))
    return fails


class V9:
    """9P2000 the way Linux's client uses it (net/9p, fs/9p with version=9p2000)."""

    def __init__(self, tr):
        self.tr = tr
        self.tag = 0
        self.did = ""

    def rpc(self, t, body, tag=None):
        if tag is None:
            self.tag = (self.tag + 1) % 16      # v9fs takes tags from a pool
            tag = self.tag
        self.tr.write(struct.pack("<IBH", 7 + len(body), t, tag) + body)
        size, rt, rtag = struct.unpack("<IBH", self.tr.read_exact(7, 20))
        r = self.tr.read_exact(size - 7, 20)
        if rtag != tag:
            raise hm9p.P9Error("tag %d answered with tag %d" % (tag, rtag))
        if rt == 107:
            raise hm9p.P9Error(r[2:].decode("utf-8", "replace"))
        if rt != t + 1:
            raise hm9p.P9Error("type %d answered with %d" % (t, rt))
        return r

    def linux_like(self, hello_path):
        s = hm9p._s
        r = self.rpc(100, struct.pack("<I", 8192) + s(b"9P2000"), tag=0xFFFF)
        msize, = struct.unpack_from("<I", r, 0)
        self.rpc(104, struct.pack("<II", 0, hm9p.NOFID) + s(b"nobody") + s(b""))
        self.rpc(110, struct.pack("<IIH", 0, 1, 0))                                # clone the root
        r = self.rpc(124, struct.pack("<I", 1))                                    # stat it
        root_is_dir = bool(r[4 + 2 + 4] & 0x80)
        r = self.rpc(110, struct.pack("<IIH", 1, 2, 2) + s(b"bin") + s(b"hello"))  # walk two names
        nq, = struct.unpack_from("<H", r, 0)
        self.rpc(110, struct.pack("<IIH", 2, 3, 0))                                # clone before open, as v9fs does
        r = self.rpc(112, struct.pack("<IB", 3, 0))
        iounit, = struct.unpack_from("<I", r, 13)
        data, off = b"", 0
        while True:
            r = self.rpc(116, struct.pack("<IQI", 3, off, min(iounit, msize - 24)))    # as p9_client_read does
            n, = struct.unpack_from("<I", r, 0)
            if n == 0:
                break
            data += r[4:4 + n]
            off += n
        same = data == open(hello_path, "rb").read()
        self.rpc(120, struct.pack("<I", 3))
        # a directory read in pieces of any size, continued at the offsets returned
        self.rpc(110, struct.pack("<IIH", 1, 4, 1) + s(b"bin"))
        self.rpc(112, struct.pack("<IB", 4, 0))
        names, off = [], 0
        while True:
            r = self.rpc(116, struct.pack("<IQI", 4, off, 200))
            n, = struct.unpack_from("<I", r, 0)
            if n == 0:
                break
            o = 4
            while o < 4 + n:
                sz, = struct.unpack_from("<H", r, o)
                nl, = struct.unpack_from("<H", r, o + 2 + 39)
                names.append(r[o + 2 + 41:o + 2 + 41 + nl].decode())
                o += 2 + sz
            off += n
        # re-read from offset 0 (rewinddir), then from the same later offset again (v9fs keeps a buffer and may ask twice)
        r = self.rpc(116, struct.pack("<IQI", 4, 0, 200))
        first, = struct.unpack_from("<I", r, 0)
        r2 = self.rpc(116, struct.pack("<IQI", 4, first, 200))
        r3 = self.rpc(116, struct.pack("<IQI", 4, first, 200))
        self.rpc(120, struct.pack("<I", 4))
        # create, write, fsync (a wstat that changes nothing), truncate (wstat length), rename (wstat name), remove
        self.rpc(110, struct.pack("<IIH", 1, 5, 1) + s(b"tmp"))
        self.rpc(114, struct.pack("<I", 5) + s(b"v9-a") + struct.pack("<IB", 0o644, 1))
        self.rpc(118, struct.pack("<IQI", 5, 0, 10) + b"0123456789")
        nochange = struct.pack("<HIBIQIIIQ", 0xFFFF, 0xFFFFFFFF, 0xFF, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF,
                               0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF) + s(b"") * 4

        def wstat(fid, st):
            st = struct.pack("<H", len(st)) + st
            self.rpc(126, struct.pack("<IH", fid, len(st)) + st)
        wstat(5, nochange)
        trunc = bytearray(nochange)
        struct.pack_into("<Q", trunc, 31, 4)
        wstat(5, bytes(trunc))
        self.rpc(120, struct.pack("<I", 5))
        self.rpc(110, struct.pack("<IIH", 1, 6, 2) + s(b"tmp") + s(b"v9-a"))
        r = self.rpc(124, struct.pack("<I", 6))
        length, = struct.unpack_from("<Q", r, 4 + 2 + 4 + 13 + 12)
        wstat(6, nochange[:39] + s(b"v9-b") + s(b"") * 3)
        r = self.rpc(110, struct.pack("<IIH", 1, 7, 2) + s(b"tmp") + s(b"v9-b"))
        renamed = struct.unpack_from("<H", r, 0)[0] == 2
        self.rpc(109 - 1, struct.pack("<H", 3))                                    # Tflush of a tag
        self.rpc(122, struct.pack("<I", 7))                                        # Tremove
        self.rpc(120, struct.pack("<I", 6))
        try:
            self.rpc(102, struct.pack("<I", 9) + s(b"nobody") + s(b""))            # Tauth: refused is the legal answer
            auth = "accepted"
        except hm9p.P9Error:
            auth = "refused"
        self.did = ("msize %d of 8192 asked (I/O unit %d), attach as nobody with no afid, a 0-name walk (clone), Tstat, a 2-name walk, /bin/hello read (%d bytes, %s), "
                    "/bin listed in 200-byte reads (%d names), re-read from 0 and twice from one later offset (%s), create, write, wstat no-change (fsync), "
                    "wstat length 4 (stat says %d), wstat name (rename %s), Tflush, Tremove, Tauth %s"
                    % (msize, iounit, len(data), "identical" if same else "DIFFERENT", len(names), "same bytes" if r2 == r3 else "DIFFERENT",
                       length, "found" if renamed else "NOT found", auth))
        return (root_is_dir and nq == 2 and same and len(names) > 10 and "hamsh" in names and r2 == r3 and length == 4 and renamed
                and auth == "refused" and msize >= 4096 and 0 < iounit <= msize - 24)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
