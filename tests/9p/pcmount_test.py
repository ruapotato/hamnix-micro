#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""pcmount_test.py 'EMULATOR ARGS...' HELLO WORKDIR

"Your device's files on your PC in one line" (docs/9p.md), the PC's side:

  * tools/hm9p.py with no transport looks for the device's USB 9P line (the
    serial port whose USB interface is named "Hamnix Micro 9P"): tried
    against made-up /sys/class/tty trees (HM9P_SYS_TTY), never the PC's own;
  * `tools/hm9p.py ... mount DIR`, run as a user runs it, against the
    emulator's console line: the device's tree as a directory of this PC
    through FUSE (tools/hmfuse.py, fusermount3, no root), used with the
    PC's own programs and system calls: ls, cat, a file written, appended
    to, read back, a binary copied both ways and compared, mkdir, rename,
    truncate, rm, /proc files (length 0 in stat) read whole, errors, a read
    the device never answers; then
    `fusermount3 -u`, after which the tool ends and nothing is mounted;
  * the namespace served is the exporting shell's: `ns { bind ... ;
    exportfs /dev/console / }` shows the PC the changed tree and the shell
    outside keeps its own.

Where this PC cannot mount with FUSE (no fusermount3, no /dev/fuse) the
mount checks are replaced by one line, "[pcmount] skipped: REASON".
Prints "[pcmount] ok:" or "FAIL:" per check; exit status = failures.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "..", "..", "tools")
sys.path.insert(0, TOOLS)
import hm9p  # noqa: E402
import hmfuse  # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(("[pcmount] ok: " if cond else "[pcmount] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def fake_sys(base, ports):
    """A made-up /sys/class/tty: {name: interface string or None}."""
    subprocess.run(["rm", "-rf", base])
    for name, iface in ports.items():
        os.makedirs(os.path.join(base, name, "device"))
        if iface is not None:
            open(os.path.join(base, name, "device", "interface"), "w").write(iface + "\n")
    return base


def tool(args, env=None, timeout=60):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run([sys.executable, "-I", os.path.join(TOOLS, "hm9p.py")] + args, capture_output=True, text=True, env=e, timeout=timeout)


def mounted(d):
    return any(l.split()[1] == d for l in open("/proc/mounts"))


def main(argv):
    if len(argv) != 3:
        raise SystemExit(__doc__)
    emu, hello_path, work = argv[0], argv[1], os.path.abspath(argv[2])
    hello = open(hello_path, "rb").read()
    os.makedirs(work, exist_ok=True)

    # ---- finding the port
    s0 = fake_sys(os.path.join(work, "sys0"), {"ttyACM0": "Hamnix Micro", "ttyS0": None, "ttyUSB0": "Hamnix Micro 9P"})
    s1 = fake_sys(os.path.join(work, "sys1"), {"ttyACM0": "Hamnix Micro", "ttyACM1": "Hamnix Micro 9P", "ttyACM2": "Some Modem"})
    s2 = fake_sys(os.path.join(work, "sys2"), {"ttyACM1": "Hamnix Micro 9P", "ttyACM3": "Hamnix Micro 9P"})
    check(hm9p.find_9p_port(s0) == [] and hm9p.find_9p_port(s1) == ["/dev/ttyACM1"] and hm9p.find_9p_port(s2) == ["/dev/ttyACM1", "/dev/ttyACM3"],
          "the 9P port is the ttyACM whose USB interface is named \"Hamnix Micro 9P\" (made-up /sys trees: none, one, two)")
    r = tool(["ls", "/"], {"HM9P_SYS_TTY": s0})
    check(r.returncode == 2 and "no Hamnix Micro 9P port" in r.stderr and "usb set serial 9p" in r.stderr and "exportfs / &" in r.stderr,
          "`hm9p.py ls /` with no such port: status 2, and it says what to type on the device")
    r = tool(["ls", "/"], {"HM9P_SYS_TTY": s2})
    check(r.returncode == 2 and "several" in r.stderr and "/dev/ttyACM1 /dev/ttyACM3" in r.stderr, "... with two: it names them and asks for --tty")
    r = tool([], {"HM9P_SYS_TTY": s1})
    check(r.returncode != 0 and "hm9p.py ls /" in (r.stderr + r.stdout), "... with no command at all: the usage")

    # ---- the mount
    why = hmfuse.available()
    mnt = os.path.join(work, "mnt")
    os.makedirs(mnt, exist_ok=True)
    if why:
        print("[pcmount] skipped: the FUSE mount (%s)" % why, flush=True)
    elif mounted(mnt):
        check(False, "%s is mounted already (a run that was killed?): fusermount3 -u it" % mnt)
    else:
        log = open(os.path.join(work, "mount.log"), "w")
        p = subprocess.Popen([sys.executable, "-I", os.path.join(TOOLS, "hm9p.py"), "--cmd", emu, "mount", mnt],
                             stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=dict(os.environ, HMFUSE_TIMEOUT="3"))
        try:
            t0 = time.time()
            while time.time() - t0 < 120 and not mounted(mnt) and p.poll() is None:
                time.sleep(0.2)
            check(mounted(mnt), "`hm9p.py --cmd EMULATOR mount DIR`: DIR is a FUSE mount (no root: %s)" % os.path.basename(hmfuse.fusermount()))
            j = lambda *a: os.path.join(mnt, *a)        # noqa: E731
            names = sorted(os.listdir(mnt))
            check(all(n in names for n in ("bin", "dev", "proc", "tmp", "srv")), "os.listdir(DIR): the device's root (%s)" % " ".join(names))
            v = open(j("proc", "version")).read()
            m = open(j("proc", "meminfo")).read()
            check(v.startswith("Hamnix Micro ") and "MemTotal" in m and os.stat(j("proc", "version")).st_size == 0,
                  "/proc/version and /proc/meminfo read whole, though their length is 0 in stat (opened direct)")
            r = subprocess.run(["ls", "-l", j("bin")], capture_output=True, text=True)
            check(r.returncode == 0 and " hello" in r.stdout and " hamsh" in r.stdout and os.stat(j("bin", "hello")).st_size == len(hello),
                  "ls -l DIR/bin lists the programs; stat gives hello's size (%d)" % len(hello))
            check(open(j("bin", "hello"), "rb").read() == hello, "DIR/bin/hello read with the PC's own read(): the build's file")
            with open(j("tmp", "pc1"), "w") as f:
                f.write("written from the PC\n")
            with open(j("tmp", "pc1"), "a") as f:
                f.write("appended\n")
            check(open(j("tmp", "pc1")).read() == "written from the PC\nappended\n", "a file created, written, appended to and read back")
            os.mkdir(j("tmp", "pcd"))
            r = subprocess.run(["cp", hello_path, j("tmp", "pcd", "h2")])
            check(r.returncode == 0 and open(j("tmp", "pcd", "h2"), "rb").read() == hello and sorted(os.listdir(j("tmp", "pcd"))) == ["h2"],
                  "mkdir, then cp of a binary into it: the same bytes back")
            os.rename(j("tmp", "pc1"), j("tmp", "pc2"))
            os.truncate(j("tmp", "pc2"), 7)
            t = sorted(os.listdir(j("tmp")))
            check("pc2" in t and "pc1" not in t and open(j("tmp", "pc2")).read() == "written", "rename within a directory; truncate to 7 bytes")
            with open(j("tmp", "pc2"), "r+") as f:
                f.seek(3)
                f.write("TTEN")
                f.seek(0)
                back = f.read()
            check(back == "wriTTEN", "a file opened for reading and writing: a write in the middle, read back")
            os.remove(j("tmp", "pc2"))
            os.remove(j("tmp", "pcd", "h2"))
            os.rmdir(j("tmp", "pcd"))
            check(not [n for n in os.listdir(j("tmp")) if n.startswith("pc")], "rm and rmdir")
            errs = []
            for f_, a in ((open, (j("nonesuch"),)), (os.mkdir, (j("proc", "x"),)), (os.rename, (j("bin", "hello"), j("tmp", "moved")))):
                try:
                    f_(*a)
                    errs.append("no error")
                except OSError as e:
                    errs.append(e.strerror)
            check(errs[0] == "No such file or directory" and "no error" not in errs,
                  "errors arrive as errors: a missing file, mkdir in /proc, a rename to another directory (%s)" % "; ".join(errs))
            if os.path.exists(j("dev", "eia1")):
                # a read that waits for ever (the second UART: nothing is sent to it)
                t1 = time.time()
                try:
                    open(j("dev", "eia1"), "rb").read(1)
                    err = "no error"
                except OSError as e:
                    err = e.strerror
                dt = time.time() - t1
                after = open(j("proc", "version")).read()
                check(err == "Connection timed out" and 2.5 <= dt <= 12 and after.startswith("Hamnix Micro "),
                      "a read that the device never answers (/dev/eia1) is given up after %.1f s (%s), flushed, and the mount goes on" % (dt, err))
            else:
                check(False, "no /dev/eia1 on this board to wait on")
            subprocess.run([hmfuse.fusermount(), "-u", mnt])
            try:
                rc = p.wait(timeout=40)
            except subprocess.TimeoutExpired:
                rc = None
            check(rc == 0 and not mounted(mnt), "fusermount3 -u DIR: the tool gives the console back and ends with status 0; nothing is mounted")
        finally:
            if p.poll() is None:
                p.kill()
            if mounted(mnt):
                hmfuse.unmount(mnt)

    # ---- whose namespace
    tr = hm9p.Transport.command(emu.split())
    try:
        tr.read_until(b"hamsh$ ", 90)
        time.sleep(0.5)
        tr.write(b"mkdir /tmp/only ; echo mine > /tmp/only/f\r")
        tr.read_until(b"hamsh$ ", 20)
        tr.write(b"ns { bind /tmp/only /etc ; exportfs /dev/console / }\r")
        s = hm9p.Session(tr)
        c = s.start("/", type_command=False)
        seen = sorted(e["name"] for e in c.ls("/etc"))
        got = c.read("/etc/f")
        s.end()
        tr.read_until(b"hamsh$ ", 20)
        tr.write(b"ls /etc ; echo after-ns\r")
        out = tr.read_until(b"after-ns\r\n", 20).decode("latin-1").replace("\r", "").split("\n")
        check(seen == ["f"] and got == b"mine\n" and "passwd" in out and "f" not in out,
              "`ns { bind /tmp/only /etc ; exportfs /dev/console / }`: the PC sees that namespace (/etc holds only f); the shell outside has its own /etc")
        tr.write(b"halt 0\r")
        tr.read_until(b"exit status 0", 20)
    except (hm9p.P9Error, OSError) as ex:
        check(False, "the namespace session broke: %s" % ex)
    finally:
        if tr.proc is not None:
            tr.proc.kill()
        tr.close()
    print("[pcmount] %d checks, %d failed" % (checks, fails))
    return fails


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
