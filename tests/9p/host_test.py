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
        # The fault report is printed by the kernel's reaper thread, whose
        # priority (6) is below every process's: it runs when no process is
        # ready.  A stream of requests without a gap keeps exportfs ready,
        # and the report waits as long as the stream lasts (seen 2026-12-11:
        # the job ended, 32 bytes held, the reaper `ready` for 12 s of the
        # device's clock; with three test suites side by side one run of
        # test-m4 had no gap in 20 s and failed here).  So once the job's
        # line is held, the stream pauses for a fifth of a second after
        # every eighth request: the gap the reaper needs.
        while time.monotonic() - t0 < 60.0 and held <= 60:
            good = good and c.read("/proc/version").decode().startswith("Hamnix Micro ")
            n += 1
            if n % 8 == 0:
                st = dict(l.split(":") for l in c.read("/proc/console").decode().splitlines())
                held = int(st["held_bytes"])
                if held > 0:
                    time.sleep(0.2)
        for i in range(8):
            good = good and c.read("/proc/version").decode().startswith("Hamnix Micro ")
        st = dict(l.split(":") for l in c.read("/proc/console").decode().splitlines())
        held = int(st["held_bytes"])
        check(good and held > 60, "%d requests over %.1f s while a background job printed and then faulted: every reply intact, %d bytes held back" % (n + 8, time.monotonic() - t0, held))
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
