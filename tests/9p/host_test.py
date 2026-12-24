#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""host_test.py (--cmd 'EMULATOR ARGS...' | --tcp HOST:PORT) HELLO [--halt]

The device's own tree, exported over its console serial line, used from the
host: starts `exportfs /dev/console` at the shell of a running Hamnix Micro
(an emulator on stdio, or on a TCP socket) and checks, as a 9P2000 client
(tools/hm9p.py, Python standard library only): the root directory, /proc,
/dev, a file written in pieces and read back, every byte value both ways
(the console must pass Ctrl-C, XON/XOFF, CR and LF untouched), a binary
compared with the build's (HELLO = the build's user/hello), create, mkdir,
remove, an error string, that the shell has its console back afterwards, and
authentication (exportfs -a: no key, a key not listed, a listed key).
Prints one "[9p-host] ok:" or "FAIL:" line per check; exit status = failures.
"""
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import hm9p  # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(("[9p-host] ok: " if cond else "[9p-host] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def main(argv):
    if len(argv) < 3 or argv[0] not in ("--cmd", "--tcp"):
        raise SystemExit(__doc__)
    hello = open(argv[2], "rb").read()
    tr = hm9p.Transport.command(argv[1].split()) if argv[0] == "--cmd" else hm9p.Transport.tcp(argv[1])
    halt = "--halt" in argv[3:]
    tcp = argv[0] == "--tcp"
    try:
        tr.read_until(b"hamsh$ ", 90)
        time.sleep(0.5)
        s = hm9p.Session(tr)
        t0 = time.monotonic()
        c = s.start("/")
        check(True, "`exportfs /dev/console` typed at the shell: Tversion and Tattach answered, msize %d" % c.msize)
        names = sorted(e["name"] for e in c.ls("/"))
        check(all(n in names for n in ("bin", "dev", "proc", "tmp", "srv", "fd")),
              "the root directory lists bin dev proc tmp srv fd (%s)" % " ".join(names))
        v = c.read("/proc/version").decode()
        check(v.startswith("Hamnix Micro "), "/proc/version: %s" % v.strip())
        dev = [e["name"] for e in c.ls("/dev")]
        check("console" in dev and "gpio" in dev and "consctl" in dev, "/dev lists the drivers' files (%s)" % " ".join(dev))
        ns = c.read("/proc/self/ns").decode()
        check("bind '#c' /dev" in ns, "/proc/self/ns read from the host is the server's namespace (%d lines)" % ns.count("\n"))
        blob = bytes((i * 7 + 3) & 255 for i in range(1000))
        c.write("/tmp/h9", blob)
        check(c.read("/tmp/h9") == blob, "1000 bytes written in %d-byte requests and read back" % (c.msize - 24))
        check(c.stat("/tmp/h9")["length"] == 1000, "Tstat gives its length")
        every = bytes(range(256)) * 2
        c.write("/tmp/h9b", every)
        check(c.read("/tmp/h9b") == every, "every byte value twice, both ways: Ctrl-C, XON, XOFF, CR, LF and NUL pass the console untouched")
        got = c.read("/bin/hello")
        check(got == hello, "/bin/hello read through 9P is the build's file (%d bytes)" % len(hello))
        c.mkdir("/tmp/hd")
        c.write("/tmp/hd/inner", b"inside\n")
        e = {x["name"]: x for x in c.ls("/tmp")}
        check("hd" in e and e["hd"]["dir"] and e["h9"]["length"] == 1000, "mkdir; the directory listing has it, and the file with its length")
        check(c.read("/tmp/hd/inner") == b"inside\n", "a file created in the new directory")
        m = (e["hd"]["mode"] & 0o777, e["h9"]["mode"] & 0o777, c.stat("/bin/hello")["mode"] & 0o777)
        check(m == (0o777, 0o666, 0o555), "modes: group and others as the owner, so a client that checks them itself lets its users write (directory %o, file %o, /bin/hello %o)" % m)
        c.remove("/tmp/hd/inner")
        c.remove("/tmp/hd")
        c.remove("/tmp/h9")
        c.remove("/tmp/h9b")
        left = [x["name"] for x in c.ls("/tmp")]
        check("hd" not in left and "h9" not in left and "h9b" not in left, "Tremove: file, then directory")
        try:
            c.read("/tmp/no-such-file")
            check(False, "a missing file is an error")
        except hm9p.P9Error as ex:
            check("does not exist" in str(ex), "a missing file is refused (%s)" % ex)
        gp = [x["name"] for x in c.ls("/dev/gpio")]
        pin = "blue" if "blue" in gp else "2"
        c.write("/dev/gpio/" + pin, b"1\n")
        one = c.read("/dev/gpio/" + pin)
        c.write("/dev/gpio/" + pin, b"0\n")
        zero = c.read("/dev/gpio/" + pin)
        check(one == b"1\n" and zero == b"0\n", "a pin switched from the host: /dev/gpio/%s written 1 then 0, read back each time" % pin)
        # a burst: the largest request the server accepts, four times, each
        # in one write to the line; then the console's own counters, read
        # through the same connection
        big = bytes((i * 11 + 5) & 255 for i in range(4 * (c.msize - 24)))
        c.write("/tmp/h9big", big)
        back = c.read("/tmp/h9big")
        c.remove("/tmp/h9big")
        st = dict(l.split(":") for l in c.read("/proc/console").decode().splitlines())
        st = {k: int(v) for k, v in st.items()}
        check(back == big and st["dropped"] == 0 and st["uart_overruns"] == 0,
              "four requests of %d bytes, each sent as one burst: read back intact; /proc/console: ring peak %d, dropped %d, UART overruns %d"
              % (c.msize, st["ring_peak"], st["dropped"], st["uart_overruns"]))
        dt = time.monotonic() - t0
        s.end()
        check(True, "four zero bytes end the session (%d requests in %.1f s)" % (c.calls, dt))
        tr.write(b"echo shell-is-back | wc\r")
        tr.read_until(b"1 1 14", 20)
        check(True, "the shell has its console back: a pipeline typed afterwards runs")

        # --- messages during a session: a background job prints a line 4 s
        # of the DEVICE's time from now and faults 0.3 s later (the kernel
        # reports that).  The device's time, not this host's: an emulator
        # that fell behind during the transfers above catches up while the
        # device idles, so seconds here can be shorter there.  The requests
        # go on until the console says it is holding the messages back.
        tr.write(b"ptest late fa0 &\r")
        time.sleep(0.3)
        c = s.start("/")
        t0 = time.monotonic()
        n, good, held = 0, True, 0
        # The stream has no gap: the next request leaves when the answer is
        # here, and exportfs (and the shell, which polls beside it) is ready
        # all the time.  The fault report and the release of the job's
        # memory are the kernel's reaper thread's, which waits at priority
        # 6, below every process: until 2026-12-11 it did not run while such
        # a stream lasted (the job `ended`, its block held, the reaper
        # `ready`, for as long as the requests came; with three test suites
        # side by side a run of test-m4 failed here after 20 s).  Work now
        # raises the reaper above the processes (kernel/sched/core.ad,
        # _reaper_kick).  The wait is counted on the device's clock
        # (/dev/ticks, through the same session; the read of a device file
        # also starts exportfs's worker thread, with which the kernel
        # before did not once print the report in 12 s): the job speaks 4 s
        # after its start and faults 0.3 s later, so 6 s is the bound.
        def ticks():
            return int(c.read("/dev/ticks").decode().split()[0])
        tk0 = tk = ticks()
        before = c.read("/proc/blocks").decode()
        while tk - tk0 < 12000 and time.monotonic() - t0 < 240.0 and held <= 60:
            good = good and c.read("/proc/version").decode().startswith("Hamnix Micro ")
            n += 1
            if n % 8 == 0:
                st = dict(l.split(":") for l in c.read("/proc/console").decode().splitlines())
                held = int(st["held_bytes"])
                tk = ticks()
        dev = (tk - tk0) / 1000.0
        # ... and it goes on: the job's memory is back while it does
        blocks = c.read("/proc/blocks").decode()
        row = [l.split() for l in c.read("/proc/tasks").decode().splitlines() if l.endswith(" ptest")]
        for i in range(8):
            good = good and c.read("/proc/version").decode().startswith("Hamnix Micro ")
        st = dict(l.split(":") for l in c.read("/proc/console").decode().splitlines())
        held = int(st["held_bytes"])
        check(good and held > 60, "%d requests without a gap over %.1f s while a background job printed and then faulted: every reply intact, %d bytes held back" % (n + 8, time.monotonic() - t0, held))
        check(held > 60 and dev < 6.0, "... the fault report within %.1f s of the device's clock (the job faults about 4 s after the clock was first read): the reaper runs although the 9P server is never idle" % dev)
        check(" ptest" in before and " ptest" not in blocks and (not row or row[0][2] == "ended"),
              "... and the dead job is reaped while the stream goes on: its memory block is in /proc/blocks before and gone after (%s)" % (row[0][2] if row else "no row"))
        tail = s.end().decode("utf-8", "replace")
        check("late line from a background job" in tail and "ended: unprivileged access violation" in tail,
              "... and both the job's line and the kernel's fault report are printed when the session ends")
        check(tail.index("late line") < tail.index("console is a console again"), "... before exportfs gives the console back")

        # --- silence: the host stops talking in the middle of a session
        tr.write(b"\r")
        time.sleep(0.3)
        c = s.start("/", idle=2)
        c.read("/proc/version")
        tr.write(b"\x20\x00\x00")                 # the start of a request that never comes
        t0 = time.monotonic()
        tr.read_until(b"the 9P session is over", 15)
        dt = time.monotonic() - t0
        tr.read_until(hm9p.ENDED, 5)
        s.active = False
        check(1.5 <= dt <= 6.0, "exportfs -t 2: after %.1f s without a byte from the host the console takes its line back and exportfs ends" % dt)
        tr.write(b"echo after-silence | wc\r")
        tr.read_until(b"1 1 14", 20)
        check(True, "... and the shell works again, with no reset")

        # --- the server itself is killed while the line is in wire mode
        tr.write(b"\r")
        time.sleep(0.3)
        c = s.start("/", idle=0)
        pid = [l.split()[0] for l in c.read("/proc/tasks").decode().splitlines() if l.endswith(" exportfs")][0]
        fid, _ = c.walk("/proc/%s/note" % pid)
        c._rpc(hm9p.TOPEN, hm9p.struct.pack("<IB", fid, 1))
        tr.write(hm9p.struct.pack("<IBH", 7 + 4 + 8 + 4 + 4, hm9p.TWRITE, 1) + hm9p.struct.pack("<IQI", fid, 0, 4) + b"kill")
        s.active = False
        tr.read_until(b"ended without leaving wire mode", 15)
        tr.write(b"echo after-a-kill | wc\r")
        tr.read_until(b"1 1 13", 20)
        check(True, "the server killed in mid-session (a note written through its own connection): the console is a console again")
        # --- a host that answers the banner at once, in two pieces: the
        # console's echo filter remembers the first bytes printed after a
        # quiet moment (here " x", so a space) and holds a received byte that
        # matches them.  Until 2026-12-13 exportfs printed its whole banner
        # before switching the line to a wire, so the start of a Tversion
        # could come in raw mode, its 0x20 (msize 8192) was held, and the
        # rest, in wire mode, passed it: exportfs read the version string
        # one byte short and answered "unknown" (tests/flash/session.py
        # failed so under load, one run in 30 or so).  Here it failed 7 runs
        # in 8.  Now the banner's line end comes after "wireon", and the
        # console never lets a later byte pass a held one.
        tr.write(b"\r")
        time.sleep(0.3)
        tr.write(b"sleep 1 ; printf ' x' ; exportfs /dev/console /\r")
        tr.read_until(hm9p.BANNER, 20)
        tr.read_until(b"\n", 5)
        m = hm9p.struct.pack("<IBHI", 19, hm9p.TVERSION, 0xFFFF, 8192) + hm9p.struct.pack("<H", 6) + b"9P2000"
        s.active = True
        tr.write(m[:9])
        time.sleep(0.02)
        tr.write(m[9:])
        size, t, tag = hm9p.struct.unpack("<IBH", tr.read_exact(7, 10))
        body = tr.read_exact(size - 7, 10)
        s.end()
        check(t == hm9p.TVERSION + 1 and body.endswith(b"9P2000"), "a Tversion sent in two pieces the moment the banner's line ends, after a space was printed: answered 9P2000 (%r)" % body[6:])
        # --- a directory exported: the client stays inside it.  A name in a
        # Twalk or a Tcreate is one path element (9P2000: no slash in it);
        # until 2026-12-24 exportfs put it into the path as it came, so one
        # element "../outside" walked out of the exported directory, and a
        # Tcreate of "../made" made a file beside it.
        tr.write(b"\r")
        time.sleep(0.3)
        tr.write(b"mkdir /tmp/jail ; echo secret > /tmp/outside ; echo in > /tmp/jail/inside ; echo jail-made | wc\r")
        tr.read_until(b"1 1 10", 20)
        c = s.start("/tmp/jail")

        def refused(t, body):
            try:
                c._rpc(t, body)
                return ""
            except hm9p.P9Error as ex:
                return str(ex) or "refused"
        w0 = refused(hm9p.TWALK, hm9p.struct.pack("<IIH", 0, 40, 1) + hm9p._s(b"inside"))
        w1 = refused(hm9p.TWALK, hm9p.struct.pack("<IIH", 0, 41, 1) + hm9p._s(b"../outside"))
        # (".." at the exported directory stays there, as in any root: the
        # walk's second name is then not found, one qid comes back)
        w2 = hm9p.struct.unpack_from("<H", c._rpc(hm9p.TWALK, hm9p.struct.pack("<IIH", 0, 42, 2) + hm9p._s(b"..") + hm9p._s(b"outside")), 0)[0]
        w3 = refused(hm9p.TWALK, hm9p.struct.pack("<IIH", 0, 43, 1) + hm9p._s(b"inside/../../outside"))
        check(w0 == "" and w1 and w2 == 1 and w3,
              "exportfs /tmp/jail: a walk to a name inside works; '..' then 'outside' stays inside (%d of 2 names found); one element '../outside' or 'inside/../../outside' is refused (%r %r)" % (w2, w1, w3))
        c._rpc(hm9p.TWALK, hm9p.struct.pack("<IIH", 0, 44, 0))
        w4 = refused(hm9p.TCREATE, hm9p.struct.pack("<I", 44) + hm9p._s(b"../made") + hm9p.struct.pack("<IB", 0o644, 1))
        # --- a Twrite whose count says more than the message holds: 23 +
        # count was added in 32 bits, so a count near 2^32 passed the check
        # and exportfs wrote from beyond its request buffer (on an auth fid:
        # looked for a signature there).  Refused now, the server lives on.
        c._rpc(hm9p.TWALK, hm9p.struct.pack("<IIH", 0, 45, 1) + hm9p._s(b"inside"))
        c._rpc(hm9p.TOPEN, hm9p.struct.pack("<IB", 45, 1))
        w5 = refused(hm9p.TWRITE, hm9p.struct.pack("<IQI", 45, 0, 0xFFFFFFF0))
        w6 = refused(hm9p.TWRITE, hm9p.struct.pack("<IQI", 45, 0, 0xFFFFFFE9) + b"x")
        c._rpc(hm9p.TCLUNK, hm9p.struct.pack("<I", 45))
        alive = c.read("/inside")
        check(w5 == "bad write" and w6 == "bad write" and alive == b"in\n",
              "exportfs: a Twrite with a count of 0xFFFFFFF0 (more than the message holds) is refused, the file is as it was (%r %r %r)" % (w5, w6, alive))
        s.end()
        tr.write(b"cat /tmp/outside ; cat /tmp/made ; echo made-st-$status ; echo jail-seen | wc\r")
        seen = tr.read_until(b"1 1 10", 20).decode("utf-8", "replace")
        check(w4 != "" and "secret" in seen and "made-st-0" not in seen and "made-st-" in seen,
              "exportfs /tmp/jail: a Tcreate of '../made' is refused and nothing is made outside the directory (%r)" % w4)
        tr.write(b"rm /tmp/made /tmp/outside /tmp/jail/inside ; rmdir /tmp/jail\r")
        time.sleep(0.5)
        # --- authentication (exportfs -a, lib/auth9p.ad): the keys listed in
        # /etc/ssh/authorized_keys; throwaway keys made here, in the build
        # directory, and removed afterwards (with the device's file)
        kd = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(argv[2]))), "9p-auth-keys")
        shutil.rmtree(kd, ignore_errors=True)
        os.makedirs(kd)
        try:
            for nm in ("good", "other"):
                subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "hm9p-test", "-f", os.path.join(kd, nm)], check=True)
            pub = open(os.path.join(kd, "good.pub")).read().split()
            tr.write(b"mkdir /etc/ssh\r")
            time.sleep(0.3)
            tr.write(("echo '%s %s' > /etc/ssh/authorized_keys ; echo keys-in | wc\r" % (pub[0], pub[1])).encode())
            tr.read_until(b"1 1 8", 20)

            def attempt(key):
                try:
                    c = s.start("/", auth=True, key=key)
                    v = c.read("/proc/version").decode()
                    s.end()
                    return "ok " + v
                except hm9p.P9Error as e:
                    s.end()
                    return str(e)
            r0 = attempt(None)
            check("authentication required" in r0, "exportfs -a: attaching without authenticating is refused (%s)" % r0)
            r1 = attempt(os.path.join(kd, "other"))
            check("not in /etc/ssh/authorized_keys" in r1, "exportfs -a: a key that is not in authorized_keys is refused (%s)" % r1)
            r2 = attempt(os.path.join(kd, "good"))
            check(r2.startswith("ok Hamnix Micro"), "exportfs -a: the challenge signed with a listed ed25519 key (ssh-keygen -Y sign): attached, /proc/version read")
            # the same count on an auth fid, before any key was shown: the
            # signature was then parsed with that length, far beyond the
            # request (exportfs ended with a fault: anybody could end a
            # server that others use)
            tr.write(b"exportfs -a /dev/console /\r")
            tr.read_until(hm9p.BANNER, 20)
            tr.read_until(b"\n", 20)
            s.active = True
            rc_ = hm9p.Client.__new__(hm9p.Client)
            rc_.tr, rc_.calls = tr, 0
            rc_._rpc(hm9p.TVERSION, hm9p.struct.pack("<I", 8192) + hm9p._s(b"9P2000"), tag=0xFFFF)
            rc_._rpc(hm9p.TAUTH, hm9p.struct.pack("<I", 77) + hm9p._s(b"pc") + hm9p._s(b""), timeout=60.0)
            try:
                rc_._rpc(hm9p.TWRITE, hm9p.struct.pack("<IQI", 77, 0, 0xFFFFFFF0) + b"SSHSIG" + hm9p.struct.pack(">II", 1, 0x7FFFFF00), timeout=20.0)
                r3 = "accepted"
            except hm9p.P9Error as e:
                r3 = str(e)
            try:
                rc_._rpc(hm9p.TVERSION, hm9p.struct.pack("<I", 8192) + hm9p._s(b"9P2000"), tag=0xFFFF)
                r4 = "alive"
                s.end()
            except hm9p.P9Error as e:
                r4 = str(e)
                s.active = False
            check(r3 == "bad write" and r4 == "alive", "exportfs -a: a signature written with a count of 0xFFFFFFF0 is refused and the server goes on (%r, %r)" % (r3, r4))
            tr.write(b"\r")
            time.sleep(0.3)
            tr.write(b"rm /etc/ssh/authorized_keys ; echo keys-out | wc\r")
            tr.read_until(b"1 1 9", 20)
        finally:
            shutil.rmtree(kd, ignore_errors=True)
        if tcp:
            # --- the host program dies: its socket closes without the escape
            c = s.start("/", idle=2)
            c.read("/proc/version")
            tr.close()
            time.sleep(4.0)
            tr = hm9p.Transport.tcp(argv[1])
            s = hm9p.Session(tr)
            tr.write(b"echo host-came-back | wc\r")
            tr.read_until(b"1 1 15", 20)
            check(True, "the host program gone without the escape (socket closed), a new one 4 s later finds the shell")
        if halt:
            tr.write(b"halt 0\r")
            tr.read_until(b"exit status 0", 20)
    except hm9p.P9Error as ex:
        check(False, "the session broke: %s" % ex)
        sys.stderr.write(repr(bytes(tr.log[-200:])) + "\n" + repr(bytes(tr.pending[-300:])) + "\n")
    finally:
        if tr.proc is not None:
            tr.proc.kill()
        tr.close()
    print("[9p-host] %d checks, %d failed" % (checks, fails))
    return fails


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
