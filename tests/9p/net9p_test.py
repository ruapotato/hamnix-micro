#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""net9p_test.py --qemu 'QEMU ARGS... -kernel ELF' BUILD OUT
   net9p_test.py --usb BUILD OUT            (the Feather image in Renode, or
                                            the Teensy's through RENODE=usbsys)

9P across machines over TCP (docs/9p.md, "Network mounts and cpu"): the
device's `mount ADDRESS` of a tree a PC serves (tools/hm9pd.py --listen) and
`srv ADDRESS NAME`, and the PC's
`cpu` to the device (tools/hmcpu.py), both through netd and the raw streams
that the kernel's 9P client is given as a mount's transport.

How the PC reaches the device:
  --qemu  QEMU's LAN9118 (drivers/net/lan9118.ad) on QEMU's user-mode
          network: -nic user,net=192.168.7.0/24,host=192.168.7.1 with a
          forwarded port for the device's cpu listener;
  --usb   the device's USB network function (CDC-NCM) through this tree's
          USB host model (the Teensy's tests/imxrt/usbsys_renode.py), its
          frames carried to and from passt(1), a user-mode network of this
          PC (no root): 192.168.7.1 is the PC's 127.0.0.1 there too.

Checks: a network mount of a tree and of a sub-tree, files both ways
compared, /proc/9p, unmount ends the call, srv then mount /srv/NAME; a
mount of a server that wants the
device's signature (none, a key not listed, the right key: fauth); cpu -c
(output, /mnt/term, a file written on the PC, the exit status), a key the
device does not know refused, an interactive session (typed commands,
Ctrl-C ends a running program, exit status), the device proving itself to
the PC (fauth with its key) and failing to with a key the PC does not
know; a plain program as a raw listener (cat as an echo server); where
the image has /bin/ssh: an ssh session, and 9P through ssh (tools/hm9p.py
--ssh: the tree read, a file of every byte value there and back, --root, a
key not listed refused); nothing left running afterwards.  Throwaway keys are made in OUT.
Prints "[net9p] ok:" / "FAIL:" lines; exit status 1 on any failure, 77
when the emulator (Renode, passt) is not there.
"""
import base64
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import hm9p    # noqa: E402
import hm9psec  # noqa: E402

fails = 0
nok = 0


def check(cond, what):
    global fails, nok
    if cond:
        nok += 1
        print("[net9p] ok: " + what, flush=True)
    else:
        fails += 1
        print("[net9p] FAIL: " + what, flush=True)
    return cond


def _free_ports(n):
    # n TCP ports of 127.0.0.1 that are free now, asked of the kernel.  (Until
    # 2026-12-09 the ports were made of the process number and the time: one
    # that a program of this PC was listening on was taken once, and the
    # test's own server could not start.)
    ss = []
    for _ in range(n):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        ss.append(s)
    ps = [s.getsockname()[1] for s in ss]
    for s in ss:
        s.close()
    return ps


def info(s):
    print("[net9p] info: " + s, flush=True)


def clean(t):
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t).replace("\r", "")


class Console:
    """The device's console: bytes in, bytes out (subclasses: a QEMU on
    stdio, Renode's UART socket)."""

    def __init__(self):
        self.buf = b""
        self.n = 0
        self.lock = threading.Lock()

    def add(self, d):
        with self.lock:
            self.buf += d

    def text(self, start=0):
        with self.lock:
            return clean(self.buf[start:].decode("latin-1"))

    def wait(self, pattern, timeout=60, start=0):
        end = time.monotonic() + timeout
        while True:
            self.pump(0.05)
            m = re.search(pattern, self.text(start), re.M)
            if m or time.monotonic() > end:
                return m

    def sh(self, cmd, timeout=60):
        """Type cmd; its output (with the line editor's echo), or None."""
        self.n += 1
        mark = "nmk%d" % self.n
        start = len(self.buf)
        self.send(cmd.encode() + b"\r")
        self.pump(0.2)
        self.send(b"echo " + mark.encode() + b"\r")
        m = self.wait(r"^%s$" % mark, timeout, start)
        t = self.text(start)
        if not m:
            return None
        return t[:t.rindex(mark)]


class QemuConsole(Console):
    def __init__(self, argv, out):
        super().__init__()
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(os.path.join(out, "qemu.err"), "wb"), bufsize=0)
        threading.Thread(target=self._rd, daemon=True).start()

    def _rd(self):
        while True:
            d = os.read(self.p.stdout.fileno(), 65536)
            if not d:
                return
            self.add(d)

    def send(self, b):
        self.p.stdin.write(b)
        self.p.stdin.flush()

    def pump(self, t):
        time.sleep(t)

    def close(self):
        self.p.kill()
        self.p.wait()


# ---------------------------------------------------------------- the PC's side
def keys(out):
    """Throwaway ed25519 keys: pc (listed on the device), other (not), dev
    (the device's own), dev2 (a device key the PC does not list)."""
    kd = os.path.join(out, "keys")
    shutil.rmtree(kd, ignore_errors=True)
    os.makedirs(kd)
    for nm in ("pc", "other", "dev", "dev2", "srv9p", "srv9p2", "guest"):      # srv9p, srv9p2: keys of the PC's 9P servers; guest: logs in as the user none
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "net9p-" + nm, "-f", os.path.join(kd, nm)],
                       check=True)
    return kd


def pub(kd, nm):
    return " ".join(open(os.path.join(kd, nm + ".pub")).read().split()[:2])


def seed_and_key(path):
    """The seed and public key of an unencrypted OpenSSH ed25519 key file:
    what the device keeps in /etc/ssh/id_ed25519 (two lines of hex)."""
    t = open(path).read().split("-----")[2]
    b = base64.b64decode("".join(t.split()))
    o = [15]

    def s(buf):
        n, = struct.unpack(">I", buf[o[0]:o[0] + 4])
        r = buf[o[0] + 4:o[0] + 4 + n]
        o[0] += 4 + n
        return r
    s(b), s(b), s(b)
    o[0] += 4
    s(b)
    priv = s(b)
    o[0] = 8
    s(priv)
    pk = s(priv)
    sk = s(priv)
    return sk[:32].hex(), pk.hex()


def hm9pd(port, share, out, name, devices=None, key="srv9p"):
    """A 9P server of the PC for the device to mount: encrypted, its key
    OUT/keys/KEY; key None: in the clear (--plaintext)."""
    argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hm9pd.py"), "--listen", "127.0.0.1:%d" % port, share]
    argv[5:5] = ["--key", os.path.join(out, "keys", key)] if key else ["--plaintext"]
    if devices:
        argv[3:3] = ["--devices", devices]
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=open(os.path.join(out, name + ".err"), "wb"))
    # ... listening before anybody is told to call it
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            if p.poll() is not None:
                break
            time.sleep(0.05)
    return p


DIAG = [None]                   # the console, for a look at the device when the PC's tool hangs


def known_file(kd):
    # the PC tools' file of servers' keys: the test's own, never ~/.config
    return os.path.join(os.path.dirname(kd), "known_hosts")


def hmcpu(where, kd, key, share, cmd=None, devices=None, inp=None, timeout=240, more=()):
    argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hmcpu.py"), "--tcp", where, "--key", os.path.join(kd, key),
            "--known-hosts", known_file(kd)] + list(more) + [share]
    if cmd is not None:
        argv += ["-c", cmd]
    if devices:
        argv += ["--devices", devices]
    t = time.monotonic()
    try:
        p = subprocess.run(argv, input=inp or b"", capture_output=True, timeout=timeout,
                           env=dict(os.environ, HMCPU_DEBUG="1") if os.environ.get("NET9P_DEBUG") else None)
    except subprocess.TimeoutExpired as e:
        err = (e.stderr or b"").decode("latin-1")
        info("hmcpu timed out after %d s; its last words: %r" % (timeout, err[-600:]))
        if DIAG[0] is not None:
            info("the device then:\n" + (DIAG[0].sh("ps ; cat /proc/9p ; cat /proc/meminfo", 120) or "(no answer)"))
        return None, clean((e.stdout or b"").decode("latin-1")), err, time.monotonic() - t
    return p.returncode, clean(p.stdout.decode("latin-1")), p.stderr.decode("latin-1"), time.monotonic() - t


# ---------------------------------------------------------------- the checks
def ssh_session(con, kd, port, slow):
    """An ssh login from the PC's OpenSSH (docs/net.md) with a shell started
    inside the session's shell: handbook 8.6a.  Every wait is for something
    the device prints."""
    if shutil.which("ssh") is None:
        info("no ssh client on this PC: the ssh session is not tried")
        return
    argv = ["ssh", "-tt", "-p", str(port), "-i", os.path.join(kd, "pc"), "-F", "/dev/null",
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
            "-o", "BatchMode=yes", "-o", "LogLevel=" + os.environ.get("NET9P_SSH_LOG", "ERROR"), "-o", "ConnectTimeout=120", "hamnix@127.0.0.1"]
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    got = bytearray()
    threading.Thread(target=lambda: [got.extend(d) for d in iter(lambda: os.read(p.stdout.fileno(), 4096), b"")], daemon=True).start()

    def shown():
        return clean(got.decode("latin-1"))

    def until(pat, tmo):
        end = time.monotonic() + tmo
        while time.monotonic() < end and p.poll() is None:
            if re.search(pat, shown(), re.M):
                return True
            time.sleep(0.1)
        return re.search(pat, shown(), re.M) is not None

    def typ(b):
        try:
            p.stdin.write(b)
            p.stdin.flush()
        except OSError:
            pass
    ok1 = until(r"hamsh\$ $", 240 * slow)
    typ(b"echo \"sshlvl-$SHLVL-\"\r")
    ok1 = until(r"^sshlvl-1-$", 120 * slow) and ok1
    nb = shown().count("Hamnix shell")
    typ(b"hamsh\recho \"sshsub-$SHLVL-\"\r")
    ok2 = until(r"^sshsub-2-$", 120 * slow)
    quiet = shown().count("Hamnix shell") == nb and "[hamsh:" not in shown()
    typ(b"exit 6\recho \"sshback-$status-$SHLVL-\"\r")
    ok3 = until(r"^sshback-6-1-$", 120 * slow)
    # Ctrl-C in the session while many processes run: the server finds the
    # shell's children in /proc/tasks.  Until 2026-12-24 it read the file's
    # first 1023 bytes (15 lines): a command listed further down, as here
    # behind nine jobs of the console's shell, was not interrupted.
    def sleep_pids():
        t = con.sh("ps", 120 * slow) or ""
        return [l.split()[0] for l in t.split("\n") if l.endswith(" sleep")]
    for i in range(9):
        con.sh("sleep 700 &", 60 * slow)
    typ(b"sleep 650\r")
    end = time.monotonic() + 120 * slow
    running = []
    while len(running) < 10 and time.monotonic() < end:
        running = sleep_pids()
    typ(b"\x03")
    time.sleep(0.5)
    typ(b"echo \"ssh-int-$SHLVL-\"\r")
    okint = until(r"^ssh-int-1-$", 60 * slow)
    for i in range(3):
        left = sleep_pids()
        if not left:
            break
        for pid in left:
            con.sh("kill " + pid, 60 * slow)
    until(r"^ssh-int-1-$", 120 * slow)
    check(len(running) == 10 and okint and not left,
          "ssh: Ctrl-C interrupts the session's command although %d processes are listed before it in /proc/tasks (the shell goes on to the next line)" % (len(running) - 1))
    # the session's shell is a login shell (handbook 8.6a, 2026-12-11): no
    # banner, and Ctrl-D on an empty line ends it, and the session, with
    # the last command's status
    nobanner = "Hamnix shell" not in shown() and "shell ready" not in shown() and "[hamsh" not in shown()
    typ(b"hamsh -c \"echo ssh-last ; exit 4\"\r")
    ok4 = until(r"^ssh-last$[\s\S]*hamsh\$ $", 120 * slow)
    typ(b"\x04")
    try:
        rc = p.wait(timeout=120 * slow)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = None
    if not (nobanner and ok4 and rc == 4):
        info("ssh, Ctrl-D: %r %r %r: %r" % (nobanner, ok4, rc, shown()[-600:]))
    if not (ok1 and ok2 and ok3):
        info("ssh: %r %r" % (shown()[-400:], p.stderr.read()[-1500:] if rc is not None else b""))
    check(ok1, "ssh: a login from the PC's ssh: the session's shell (SHLVL 1)")
    check(ok2 and quiet and ok3, "ssh: `hamsh` in the session starts a nested shell (SHLVL 2) that prints only its prompt; exit 6 gives the session's shell the status")
    check(nobanner, "ssh: the login shows the prompt: no banner, no 'shell ready' line, no bring-up marks")
    check(ok4 and rc == 4, "ssh: Ctrl-D on an empty line ends the session's shell and the session, with the last command's status, 4 (%s)" % rc)

    # A shell is interactive only on a terminal (handbook 8.6c, 2026-12-12):
    # the login above was one and wrote its lines to the history file as
    # they were entered; `ssh -T` (no terminal) with commands on its input
    # runs them as a script's lines, prints no prompt and writes no history.
    h = con.sh("cat $HOME/.hamsh_history", 120 * slow) or ""
    hl = h.split("\n")
    check('echo "sshlvl-$SHLVL-"' in hl and 'echo "sshsub-$SHLVL-"' in hl,
          "ssh: the lines typed in the login's shell, and in the shell started inside it, are in the history file, beside the console's")
    script = b'echo "nt-one-$SHLVL"\nfor i in range(2):\n    echo "nt-loop-$i"\n\n    echo "nt-more-$i"\necho nt-after\nfalse\nexit 5\necho nt-never\n'
    try:
        q = subprocess.run(argv[:1] + ["-T"] + argv[2:], input=script, capture_output=True, timeout=300 * slow)
        o, qrc = clean(q.stdout.decode("latin-1")).split("\n"), q.returncode
    except subprocess.TimeoutExpired as e:
        o, qrc = clean((e.stdout or b"").decode("latin-1")).split("\n"), None
    while o and o[-1] == "":
        o.pop()
    want = ["nt-one-1", "nt-loop-0", "nt-more-0", "nt-loop-1", "nt-more-1", "nt-after"]
    h = con.sh("cat $HOME/.hamsh_history", 120 * slow) or ""
    if not (o == want and qrc == 5):
        info("ssh -T: %r %r" % (qrc, o[-12:]))
    check(o == want and qrc == 5 and not [l for l in h.split("\n") if l.startswith(("echo nt-", 'echo "nt-'))],
          "ssh -T with commands on its input: a shell that is not on a terminal runs them as a script's lines (an indented block ended by the next line at the margin), "
          "prints no prompt and no echo, ends with exit's status, and writes no history")

    # The connection ends while the session's command runs (the PC's ssh is
    # killed): everything the session's shell started gets the note
    # "hangup", a command's own children too.  Until 2026-12-24 only the
    # shell did, and its command ran on without a parent, its files open.
    def sleepers():
        t = con.sh("ps", 120 * slow) or ""
        return len([l for l in t.split("\n") if l.endswith(" sleep")])
    k = subprocess.Popen(argv[:1] + ["-T"] + argv[2:] + ["sleep 600 ; hamsh -c 'sleep 601 ; true' ; true"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 240 * slow
    n1 = 0
    while n1 < 1 and time.monotonic() < end and k.poll() is None:
        n1 = sleepers()
    k.kill()
    k.wait()
    end = time.monotonic() + 120 * slow
    n2 = n1
    while n2 != 0 and time.monotonic() < end:
        n2 = sleepers()
    k = subprocess.Popen(argv[:1] + ["-T"] + argv[2:] + ["hamsh -c 'sleep 601 ; true' ; true"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 240 * slow
    n3 = 0
    while n3 < 1 and time.monotonic() < end and k.poll() is None:
        n3 = sleepers()
    k.kill()
    k.wait()
    end = time.monotonic() + 120 * slow
    n4 = n3
    while n4 != 0 and time.monotonic() < end:
        n4 = sleepers()
    check(n1 == 1 and n2 == 0 and n3 == 1 and n4 == 0,
          "ssh: the PC's ssh killed while its command runs: the command, and one started by a shell the command started, end with the connection (running before: %d %d, after: %d %d)" % (n1, n3, n2, n4))


def known_hosts_checks(con, kd, out, share, slow, has_ssh=True):
    """/etc/ssh/known_hosts, where the device's ssh client keeps host keys
    and `mount` its 9P servers' (docs/net.md 6, docs/9p.md; one reader for
    both, lib/knownhosts.ad): read by lines to its end, a new line added
    behind the last, whatever the file's size.  Until 2026-12-24 ssh read
    1200 bytes of it and added nothing past 1000 (then, for a day, 2400 as
    `mount`), so with a dozen lines in the file a new host was "taken" at
    every call and a changed key was not seen; `mount` kept nothing past
    2400 bytes.  The ssh server is this PC's sshd, run by the test without
    root; no login is needed (the host key is checked before the user's)."""
    filler = "AAAAC3NzaC1lZDI1NTE5AAAAI" + "B" * 43

    def fill(upto):
        # lines of other hosts until the file is longer than `upto` bytes
        n = 0
        for i in range(60):
            n = int((re.findall(r"^(\d+) /etc/ssh/known_hosts", con.sh("wc -c /etc/ssh/known_hosts", 60 * slow) or "", re.M) or ["0"])[-1])
            if n > upto:
                break
            con.sh("echo 'filler%d-%d ssh-ed25519 %s' >> /etc/ssh/known_hosts" % (upto, i, filler), 60 * slow)
        return n
    con.sh("cat /etc/ssh/known_hosts > /tmp/kh.save", 60 * slow)
    try:
        sshd = shutil.which("sshd") or ("/usr/sbin/sshd" if os.path.exists("/usr/sbin/sshd") else None)
        if not has_ssh:
            info("no /bin/ssh in this image: its ssh client's known_hosts is not tried")
        elif sshd is None or shutil.which("ssh-keygen") is None:
            info("no sshd on this PC: the device's ssh client is not tried against one")
        else:
            d = os.path.join(out, "sshd")
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d)
            for nm in ("hk1", "hk2"):
                subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", os.path.join(d, nm)], check=True)
            p1, p2 = _free_ports(2)

            def serve(port, key):
                cfg = os.path.join(d, "cfg-%d-%s" % (port, key))
                with open(cfg, "w") as f:
                    f.write("Port %d\nListenAddress 127.0.0.1\nHostKey %s\nPidFile %s\nAuthorizedKeysFile none\nPasswordAuthentication no\n"
                            "KbdInteractiveAuthentication no\nUsePAM no\nStrictModes no\n" % (port, os.path.join(d, key), os.path.join(d, "pid-%d" % port)))
                q = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", sshd, "-D", "-e", "-f", cfg], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                end = time.monotonic() + 20
                while time.monotonic() < end:
                    try:
                        socket.create_connection(("127.0.0.1", port), 1).close()
                        break
                    except OSError:
                        time.sleep(0.1)
                return q

            def call(port):
                return con.sh("ssh -p %d nobody@192.168.7.1 true ; grep -c '^.192.168.7.1.:%d ' /etc/ssh/known_hosts ; wc -c /etc/ssh/known_hosts" % (port, port), 300 * slow) or ""
            n1 = fill(1300)
            q = serve(p1, "hk1")
            try:
                t1 = call(p1)
                q.terminate()
                q.wait()
                q = serve(p1, "hk2")
                t2 = call(p1)
                n2 = fill(2600)
                q.terminate()
                q.wait()
                q = serve(p2, "hk2")
                t3 = call(p2)
                q.terminate()
                q.wait()
                q = serve(p2, "hk1")
                t4 = call(p2)
            finally:
                q.terminate()
                q.wait()
            if not ("host key taken into /etc/ssh/known_hosts" in t1 and re.search(r"^1$", t1, re.M)):
                info("ssh client, first call: %r" % t1[-500:])
            check("host key taken into /etc/ssh/known_hosts" in t1 and re.search(r"^1$", t1, re.M) is not None,
                  "ssh client: a new server's key is kept in /etc/ssh/known_hosts although %d bytes of other hosts' lines are in the file already" % n1)
            check("THE HOST KEY HAS CHANGED" in t2 and "host key taken" not in t2,
                  "ssh client: ... and the same address answering with another host key is refused (%r)" % t2.strip()[-120:])
            check("host key taken into /etc/ssh/known_hosts" in t3 and re.search(r"^1$", t3, re.M) is not None and "THE HOST KEY HAS CHANGED" in t4 and "host key taken" not in t4,
                  "ssh client: the same with %d bytes in the file: a new server's key is kept behind them, and another key at its address refused (%r)" % (n2, t4.strip()[-90:]))
        # ... and `mount`: a new 9P server's key kept behind 2.6 KB of
        # lines, a changed one refused
        n3 = fill(2600)
        pm, = _free_ports(1)
        sv = hm9pd(pm, share, out, "hm9pd-big")
        t = con.sh("mount '192.168.7.1:%d' /n/c ; cat /n/c/readme ; unmount /n/c ; grep -c '^tcp.192.168.7.1.%d ' /etc/ssh/known_hosts" % (pm, pm), 120 * slow) or ""
        sv.kill()
        sv.wait()
        sv = hm9pd(pm, share, out, "hm9pd-big2", key="srv9p2")
        try:
            t2 = con.sh("mount '192.168.7.1:%d' /n/c ; echo mount-$status ; cat /n/c/readme" % pm, 120 * slow) or ""
        finally:
            sv.kill()
            sv.wait()
        if not ("its key is kept in /etc/ssh/known_hosts" in t and re.search(r"^1$", t, re.M)):
            info("mount, big known_hosts: %r" % t[-400:])
        check("from the pc" in t and "its key is kept in /etc/ssh/known_hosts" in t and re.search(r"^1$", t, re.M) is not None
              and "the 9P server's key has changed" in t2 and "mount-1" in t2,
              "mount: with %d bytes in /etc/ssh/known_hosts a new 9P server's key is kept behind them, and another key at its address is refused" % n3)
    finally:
        con.sh("cat /tmp/kh.save > /etc/ssh/known_hosts ; rm /tmp/kh.save", 60 * slow)


def ssh_bulk(con, kd, port, build, slow):
    """A quarter of a megabyte from the device through its ssh server (the
    program /bin/ssh three times over): the same bytes, and, on the wire
    (qemu_main), in segments worth sending."""
    if shutil.which("ssh") is None:
        return
    want = open(os.path.join(build, "user", "ssh"), "rb").read() * 3
    argv = ["ssh", "-T", "-p", str(port), "-i", os.path.join(kd, "pc"), "-F", "/dev/null",
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
            "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120", "hamnix@127.0.0.1", "cat /bin/ssh /bin/ssh /bin/ssh"]
    try:
        q = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=600 * slow)
        o, rc = q.stdout, q.returncode
    except subprocess.TimeoutExpired:
        o, rc = b"", None
    check(rc == 0 and o == want, "ssh: %d bytes from the device (`cat /bin/ssh /bin/ssh /bin/ssh`) arrive unchanged (status %r, %d bytes)" % (len(want), rc, len(o)))


def exec_command(n, kind):
    """A command of exactly n bytes that prints start-of-it first and
    tail-of-it-N last: statements on one line (words), lines of a script
    (lines), or one statement that is nearly all of it (oneword)."""
    tail = "echo tail-of-it-%04d" % n
    if kind == "words":
        c = "echo start-of-it ; " + "true ; " * 800
        c = c[:n - len(tail) - 4]
        c = c[:c.rindex(";") + 1]
        c += " " * (n - len(tail) - len(c)) + tail
    elif kind == "lines":
        c = "echo start-of-it\n" + "x = 1\n" * 900
        c = c[:n - len(tail) - 4]
        c = c[:c.rindex("\n") + 1]
        c += "#" * (n - len(tail) - 1 - len(c)) + "\n" + tail
    else:
        a, b = "echo start-of-it ; echo ", " | wc -c ; " + tail
        c = a + "A" * (n - len(a) - len(b)) + b
    assert len(c) == n
    return c


def exec_whole(con, kd, ssh_port, cpu_where, share, slow):
    """A command given to `ssh HOST 'COMMAND'` or `hmcpu -c` runs whole or
    not at all.  Until 2026-12-24 the ssh server cut it at 299 bytes
    without a word and ran what was left (seen on the Teensy: a third line
    cut in the middle of a word; a cut `rm -r /tmp/x/build-old` could be
    `rm -r /tmp/x`), and cpu refused one of more than 200.  Now both take
    3800 bytes (what the kernel takes as the shell's arguments, less the
    other words) and refuse a longer one in words, with a status that is
    not 0 (ssh: 126, as for a command that cannot be run).  hamsh itself takes a line of any length but no single
    statement over 1023 bytes, and says so."""
    def whole(o, n):
        ol = [l for l in o.replace("\r", "").split("\n") if l]
        return "start-of-it" in ol and ("tail-of-it-%04d" % n) in ol

    def ran(o):
        return "start-of-it" in o or "tail-of-it" in o
    if ssh_port is not None and shutil.which("ssh") is not None:
        argv = ["ssh", "-T", "-p", str(ssh_port), "-i", os.path.join(kd, "pc"), "-F", "/dev/null",
                "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
                "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120", "hamnix@127.0.0.1"]

        def ssh(c):
            try:
                q = subprocess.run(argv + [c], stdin=subprocess.DEVNULL, capture_output=True, timeout=300 * slow)
                return q.returncode, q.stdout.decode("latin-1"), q.stderr.decode("latin-1")
            except subprocess.TimeoutExpired:
                return None, "", "timeout"
        res = []
        for n, kind in ((299, "words"), (300, "words"), (480, "lines"), (2100, "lines"), (3800, "words"), (3800, "lines")):
            rc, o, e = ssh(exec_command(n, kind))
            res.append("%d:%s" % (n, "whole" if rc == 0 and whole(o, n) else "NOT (status %r, %r)" % (rc, o[-40:])))
        check(all(r.endswith(":whole") for r in res),
              "ssh HOST 'COMMAND': commands of 299, 300, 480, 2100 and 3800 bytes, on one line and on many, run whole (%s)" % " ".join(res))
        rc, o, e = ssh(exec_command(3801, "lines"))
        # (told as a command that fails tells it: the reason on the error
        # stream, then the exit status 126.  For a day the request was
        # failed instead, with the reason sent before the failure: OpenSSH
        # drops what it holds of the channel's output when a request
        # fails, and printed the reason only when it had come in a read
        # of its own: 19 times of 30 here, and not in the gate of
        # 2026-12-24.  So: several times, and every one must say it.)
        said = []
        for i in range(6):
            rc, o, e = ssh(exec_command(3801, "lines"))
            said.append(rc == 126 and not ran(o) and "longer than 3800 bytes" in e)
        check(all(said),
              "ssh HOST 'COMMAND': one of 3801 bytes is refused in words, with status 126, and no part of it runs: six times of six (%s; status %r, %r)"
              % ("".join("y" if x else "N" for x in said), rc, e.strip()[-90:]))
        rc, o, e = ssh(exec_command(1500, "oneword"))
        check(rc not in (0, None) and "command line too long" in o + e and "tail-of-it" not in o,
              "ssh HOST 'COMMAND': a single statement of over 1023 bytes: hamsh says `command line too long`, status %r, and does not go on" % rc)
    res = []
    for n, kind in ((200, "words"), (201, "words"), (480, "lines"), (3800, "lines")):
        rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, exec_command(n, kind), timeout=300 * slow)
        res.append("%d:%s" % (n, "whole" if rc == 0 and whole(o, n) else "NOT (status %r, %r)" % (rc, (o + e)[-60:])))
    rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, exec_command(3801, "lines"), timeout=300 * slow)
    check(all(r.endswith(":whole") for r in res) and rc not in (0, None) and not ran(o) and "longer than 3800 bytes" in e,
          "cpu -c: commands of 200, 201, 480 and 3800 bytes run whole (%s); one of 3801 is refused in words, status %r" % (" ".join(res), rc))


def authorized_keys_big(con, kd, port, slow):
    """A key far down /etc/ssh/authorized_keys logs in over ssh: the file is
    read by lines to its end (lib/auth9p.ad's reader, for ssh, 9P and cpu).
    Until 2026-12-24 the ssh server read its first 1599 bytes."""
    if shutil.which("ssh") is None:
        return
    filler = "AAAAC3NzaC1lZDI1NTE5AAAAI" + "C" * 43
    con.sh("cat /etc/ssh/authorized_keys > /tmp/ak.save ; echo 'ssh-ed25519 %s f0' > /etc/ssh/authorized_keys" % filler, 60 * slow)
    try:
        for i in range(1, 22):
            con.sh("echo 'ssh-ed25519 %s f%d' >> /etc/ssh/authorized_keys" % (filler, i), 60 * slow)
        t = con.sh("cat /tmp/ak.save >> /etc/ssh/authorized_keys ; wc -c /etc/ssh/authorized_keys", 60 * slow) or ""
        n = int((re.findall(r"^(\d+) /etc/ssh/authorized_keys", t, re.M) or ["0"])[-1])
        argv = ["ssh", "-T", "-p", str(port), "-i", os.path.join(kd, "pc"), "-F", "/dev/null",
                "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
                "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120", "hamnix@127.0.0.1", "echo far-key-in"]
        try:
            q = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=300 * slow)
            o, rc = q.stdout.decode("latin-1"), q.returncode
        except subprocess.TimeoutExpired:
            o, rc = "", None
        check(n > 1700 and rc == 0 and "far-key-in" in o,
              "ssh: a key behind 22 others in authorized_keys (%d bytes) logs in (status %r)" % (n, rc))
    finally:
        con.sh("cat /tmp/ak.save > /etc/ssh/authorized_keys ; rm /tmp/ak.save", 60 * slow)


def liar_checks(con, share, slow):
    """A 9P server that lies about counts (the kernel's client, fs/p9c.ad):
    an Rread that says it carries more than was asked for, an Rwrite that
    says more was written than was sent.  Neither is 9P: the request fails
    with the kernel's words and the connection is given up.  Until
    2026-12-24 such a read was the end of the file without a word (an empty
    file, status 0), and such a write's count was handed to the program
    (write() returning more than it was given)."""
    import hm9pd

    class Liar(hm9pd.Server):
        def t_read(self, b):
            fid, off, count = struct.unpack_from("<IQI", b, 0)
            r = super().t_read(b)
            f = self.fids[fid]
            if f.dirdata is None and f.path.endswith("lie-read"):
                return struct.pack("<I", count + 1) + b"x" * (count + 1)
            return r

        def t_write(self, b):
            fid, off, count = struct.unpack_from("<IQI", b, 0)
            r = super().t_write(b)
            if self.fids[fid].path.endswith("lie-write"):
                return struct.pack("<I", count + 1000)
            return r
    open(os.path.join(share, "lie-read"), "w").write("the truth, 23 bytes long\n")
    open(os.path.join(share, "lie-write"), "w").write("")
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(4)
    port = ls.getsockname()[1]

    def one(sk):
        tr = hm9p.Transport(sk.fileno(), sk.fileno())
        tr.sock = sk
        try:
            Liar(tr, share).serve()
        except Exception:
            pass
        sk.close()

    def acc():
        while True:
            try:
                sk, _ = ls.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(sk,), daemon=True).start()
    threading.Thread(target=acc, daemon=True).start()
    try:
        t = con.sh("mount -P '192.168.7.1:%d' /n/l ; cat /n/l/readme ; cat /n/l/lie-read ; echo rd-$status" % port, 120 * slow) or ""
        con.sh("unmount /n/l", 60 * slow)
        if not ("from the pc" in t and "a count that cannot be" in t):
            info("liar, read: %r" % t[-300:])
        check("from the pc" in t and re.search(r"^rd-[1-9]", t, re.M) is not None and "a read with a count that cannot be" in t,
              "the kernel's 9P client: an Rread that carries more than was asked for is an error (`9P: the server answered a read with a count that cannot be`), not an empty file")
        t = con.sh("mount -P '192.168.7.1:%d' /n/l ; echo twelve-bytes > /n/l/lie-write ; echo wr-$status" % port, 120 * slow) or ""
        con.sh("unmount /n/l", 60 * slow)
        if not re.search(r"^wr-[1-9]", t, re.M):
            info("liar, write: %r" % t[-300:])
        check(re.search(r"^wr-[1-9]", t, re.M) is not None,
              "the kernel's 9P client: an Rwrite that says more was written than was sent is an error, not write()'s result")
    finally:
        ls.close()
        for n in ("lie-read", "lie-write"):
            try:
                os.unlink(os.path.join(share, n))
            except OSError:
                pass


def cpu_session_end(con, kd, cpu_where, share, slow):
    """cpu -R as the ssh server (lib/proctree.ad, one copy for both): the
    PC's tool killed while its command runs hangs up everything the
    session's shell started; Ctrl-C finds the shell's children wherever
    they are in /proc/tasks.  Until 2026-12-24 cpu told the shell alone,
    and looked at the first 1023 bytes of /proc/tasks."""
    def sleep_pids():
        t = con.sh("ps", 120 * slow) or ""
        return [l.split()[0] for l in t.split("\n") if l.endswith(" sleep")]
    argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hmcpu.py"), "--tcp", cpu_where, "--key", os.path.join(kd, "pc"),
            "--known-hosts", known_file(kd), share]
    k = subprocess.Popen(argv + ["-c", "sleep 600 ; hamsh -c 'sleep 601 ; true' ; true"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.monotonic() + 240 * slow
    n1 = 0
    while n1 < 1 and time.monotonic() < end and k.poll() is None:
        n1 = len(sleep_pids())
    k.kill()
    k.wait()
    end = time.monotonic() + 120 * slow
    n2 = n1
    while n2 != 0 and time.monotonic() < end:
        n2 = len(sleep_pids())
    for pid in sleep_pids():
        con.sh("kill " + pid, 60 * slow)
    check(n1 == 1 and n2 == 0, "cpu: the PC's tool killed while its command runs: the command ends with the connection (running before: %d, after: %d)" % (n1, n2))
    # Ctrl-C behind nine jobs of the console's shell
    for i in range(9):
        con.sh("sleep 700 &", 60 * slow)
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    got = bytearray()
    threading.Thread(target=lambda: [got.extend(d) for d in iter(lambda: os.read(p.stdout.fileno(), 4096), b"")], daemon=True).start()

    def until(pat, tmo):
        end = time.monotonic() + tmo
        while time.monotonic() < end:
            if re.search(pat, clean(got.decode("latin-1")), re.M):
                return True
            time.sleep(0.1)
        return False

    def typ(b):
        try:
            p.stdin.write(b)
            p.stdin.flush()
        except OSError:
            pass
    ok0 = until(r"hamsh\$ $", 240 * slow)
    typ(b"sleep 650\n")
    end = time.monotonic() + 120 * slow
    running = []
    while len(running) < 10 and time.monotonic() < end:
        running = sleep_pids()
    typ(b"\x03")
    time.sleep(0.5)
    typ(b"echo \"cpu-int-$SHLVL-\"\n")
    okint = until(r"^cpu-int-1-$", 60 * slow)
    left = []
    for i in range(3):
        left = sleep_pids()
        if not left:
            break
        for pid in left:
            con.sh("kill " + pid, 60 * slow)
    until(r"^cpu-int-1-$", 120 * slow)
    typ(b"exit\n")
    try:
        p.wait(timeout=120 * slow)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    check(ok0 and len(running) == 10 and okint and not left,
          "cpu: Ctrl-C interrupts the session's command although %d processes are listed before it in /proc/tasks" % (len(running) - 1))


def idle_9p_start(con, kd, echo_where, slow):
    """A caller of `exportfs -a -r` that does the encryption's exchange,
    which needs no key, and then says nothing: closed when it has not
    attached within 120 s (as the ssh server's callers).  Until 2026-12-24
    it kept its call, a process and a conversation of netd's for ever.
    Started here, looked at in idle_9p_end (other checks run meanwhile)."""
    con.sh("echo 'listen tcp 7007 raw /bin/exportfs -a -r /' > /net/ipifc", 30 * slow)
    t1 = time.monotonic()
    try:
        tr = hm9p.Transport.tcp(echo_where)
        sk9 = getattr(tr, "sock", None)
        idle9 = hm9psec.wrap_client(tr, b"9", echo_where, known=known_file(kd), timeout=120 * slow)
        return (idle9, sk9, t1)
    except (OSError, hm9p.P9Error) as ex:
        info("the 9P exchange of a caller that will say nothing: %s" % ex)
    return (None, None, t1)


def idle_9p_end(con, st, slow):
    idle9, sk9, t1 = st
    gone9 = False
    if idle9 is not None and sk9 is not None:
        end = t1 + 150 + 100 * slow
        while time.monotonic() < end and not gone9:
            try:
                sk9.settimeout(0.5)
                gone9 = sk9.recv(4096) == b""
            except socket.timeout:
                pass
            except OSError:
                gone9 = True
        try:
            idle9.close()
        except Exception:
            pass
    check(gone9, "exportfs -a -r: a caller that did the exchange and never attached is closed after its grace time (%.0f s after its call)" % (time.monotonic() - t1))
    con.sh("echo 'listen tcp 7007 raw /bin/exportfs -r -P /' > /net/ipifc", 60 * slow)


def flood_checks(con, kd, ssh_port, echo_where, p_open, slow):
    """Callers that say nothing (docs/net.md 6): eight calls to the ssh port,
    held open.  netd keeps a quarter of its conversations back from
    listeners' callers, so the device's own programs still reach the
    network; the ssh server closes a call that has not logged in within
    120 s (OpenSSH's LoginGraceTime); then others get in again.  Until 2026-12-24 the eight took
    every conversation, for as long as they liked: no mount, no ssh."""
    if ssh_port is None or shutil.which("ssh") is None:
        return
    t0 = time.monotonic()
    socks = []
    for i in range(8):
        try:
            socks.append(socket.create_connection(("127.0.0.1", ssh_port), timeout=30))
        except OSError:
            pass
    time.sleep(3 * slow)
    t = con.sh("ps", 60 * slow) or ""
    held = len(re.findall(r" ssh$", t, re.M))
    # the device's own call while they are held
    t = con.sh("mount '192.168.7.1:%d' /n/f ; cat /n/f/readme ; unmount /n/f" % p_open, 120 * slow) or ""
    own = "from the pc" in t
    if not own:
        info("flood: the device's own mount: %r" % t[-300:])
    check(len(socks) == 8 and held >= 4 and own,
          "eight silent calls to the ssh port (%d reached an ssh server): the device's own mount of a PC still works, conversations are kept back for it" % held)
    # the grace time is the device's clock: every call must be closed by the
    # device 120 s after it was made (waited for: twice that, and more on a
    # slow machine)
    def closed(sk):
        try:
            sk.settimeout(0.05)
            return sk.recv(4096) == b"" and True
        except socket.timeout:
            return False
        except OSError:
            return True
    opened = list(socks)
    end = time.monotonic() + 150 + 100 * slow
    while opened and time.monotonic() < end:
        nxt = []
        for sk in opened:
            try:
                sk.settimeout(0.05)
                d = sk.recv(4096)
                if d:
                    nxt.append(sk)          # (its version line)
            except socket.timeout:
                nxt.append(sk)
            except OSError:
                pass
        opened = nxt
        time.sleep(0.5)
    dt = time.monotonic() - t0
    check(not opened, "... and each is closed by the ssh server when it has not logged in within its grace time (all eight gone after %.0f s; 120 s of the device's clock)" % dt)
    for sk in socks:
        sk.close()
    argv = ["ssh", "-T", "-p", str(ssh_port), "-i", os.path.join(kd, "pc"), "-F", "/dev/null",
            "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null", "-o", "IdentitiesOnly=yes",
            "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120", "hamnix@127.0.0.1", "echo ninth-is-in"]
    try:
        q = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=300 * slow)
        o, rc = q.stdout.decode("latin-1"), q.returncode
    except subprocess.TimeoutExpired:
        o, rc = "", None
    check(rc == 0 and "ninth-is-in" in o, "... afterwards a ninth caller logs in over ssh (status %r)" % rc)


def ssh_9p(con, kd, port, out, slow):
    """9P through the device's ssh server (docs/9p.md, "9P through ssh"):
    tools/hm9p.py --ssh runs `exportfs -r` on the device through this PC's
    OpenSSH and speaks 9P to its input and output."""
    if shutil.which("ssh") is None:
        info("no ssh client on this PC: 9P through ssh is not tried")
        return
    so = ["-p", str(port), "-F", "/dev/null", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
          "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120"]

    def hm(key, *words, root=None):
        argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hm9p.py"), "--ssh", "hamnix@127.0.0.1"]
        for o in so + ["-i", os.path.join(kd, key)]:
            argv += ["--ssh-opt", o]
        if root:
            argv += ["--root", root]
        try:
            p = subprocess.run(argv + list(words), stdin=subprocess.DEVNULL, capture_output=True, timeout=600 * slow)
        except subprocess.TimeoutExpired as e:
            return None, e.stdout or b"", (e.stderr or b"").decode("latin-1")
        return p.returncode, p.stdout, p.stderr.decode("latin-1")
    rc, o, e = hm("pc", "cat", "/proc/version", "--", "ls", "/")
    names = o.decode("latin-1").split("\n")
    check(rc == 0 and names[0].startswith("Hamnix Micro") and "bin" in " ".join(names[1:]).split() and "proc" in " ".join(names[1:]).split(),
          "9P through ssh: tools/hm9p.py --ssh hamnix@HOST cat /proc/version -- ls /: the device's tree, through its ssh server (%r %r)" % (names[:1], e.strip()[-200:]))
    blob = bytes((i * 197 + 11) & 255 for i in range(20000)) + b"\r\n\x00\xff\x04\x03\x1a\r\n"
    src, back = os.path.join(out, "ssh9p.src"), os.path.join(out, "ssh9p.back")
    open(src, "wb").write(blob)
    if os.path.exists(back):
        os.unlink(back)
    rc, o, e = hm("pc", "put", src, "/tmp/ssh9p.bin", "--", "get", "/tmp/ssh9p.bin", back, "--", "stat", "/tmp/ssh9p.bin")
    try:
        got = open(back, "rb").read()
    except OSError:
        got = None
    check(rc == 0 and got == blob, "9P through ssh: %d bytes of every value written to the device and read back are the same: ssh's exec channel passes them unchanged both ways (%r)"
          % (len(blob), e.strip()[-200:]))
    t = con.sh("wc -c /tmp/ssh9p.bin ; rm /tmp/ssh9p.bin", 60 * slow)
    check(t is not None and re.search(r"^%d " % len(blob), t, re.M) is not None, "... and the file on the device has that length")
    rc, o, e = hm("pc", "cat", "/version", root="/proc")
    check(rc == 0 and o.decode("latin-1").startswith("Hamnix Micro"), "9P through ssh: --root /proc exports that directory (cat /version) (%r)" % e.strip()[-200:])
    rc, o, e = hm("other", "cat", "/proc/version")
    check(rc == 1 and not o and "hm9p: ssh hamnix@127.0.0.1 ended with status 255" in e,
          "9P through ssh: a key the device does not list: ssh refuses, hm9p says so and ends with status 1 (%r)" % e.strip()[-200:])
    time.sleep(2 * slow)
    t = con.sh("ps", 30 * slow)
    check(t is not None and not re.search(r" (exportfs|ssh)$", t, re.M), "9P through ssh: afterwards no exportfs and no ssh is left running on the device")


class Evil:
    """A 9P server of the PC that does the exchange honestly and then sends
    the device something a receiver must refuse: each call takes the next
    mode of `modes`.  What netd must do with it: end the conversation."""

    def __init__(self, port, key, modes):
        self.ls = socket.socket()
        self.ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.ls.bind(("127.0.0.1", port))
        self.ls.listen(4)
        self.key, self.modes, self.log = key, list(modes), []
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while self.modes:
            try:
                sk, _ = self.ls.accept()
            except OSError:
                return
            mode = self.modes.pop(0)
            try:
                self.one(sk, mode)
            except (OSError, hm9p.P9Error) as e:
                self.log.append("%s: %s" % (mode, e))
            sk.close()
        self.ls.close()

    def one(self, sk, mode):
        tr = hm9p.Transport(sk.fileno(), sk.fileno())
        tr.sock = sk
        s, _ = hm9psec.wrap_server(tr, self.key, b"9", timeout=120)
        size, t, tag = struct.unpack("<IBH", s.read_exact(7, 60))
        body = s.read_exact(size - 7, 60)
        msize, = struct.unpack_from("<I", body, 0)
        rv = struct.pack("<IBH", 19, 101, tag) + struct.pack("<I", min(msize, 8192)) + hm9p._s(b"9P2000")     # Rversion
        rec = hm9psec.seal(s.ktx, 0, rv)
        b = bytearray(rec)
        if mode == "length":
            b[2] ^= 0x01                # 256 bytes more: the receiver waits for them
            b += bytes(300)             # ... and gets them
        elif mode == "data":
            b[4 + 9] ^= 0x40
        elif mode == "tag":
            b[-1] ^= 0x80
        elif mode == "twice":
            b = bytearray(rec + rec)
        elif mode == "swapped":
            b = bytearray(hm9psec.seal(s.ktx, 1, rv) + rec)
        elif mode == "otherkey":
            b = bytearray(hm9psec.seal(s.krx, 0, rv))
        elif mode == "zerolen":
            b = bytearray(hm9psec._chacha(s.ktx[32:], 0, 0, b"\0\0\0\0") + bytes(20))
        sk.sendall(bytes(b))
        self.log.append("%s: sent" % mode)
        sk.settimeout(20)
        try:
            while sk.recv(4096):        # until the device ends the call
                pass
        except OSError:
            pass


def statuses(con, slow):
    """The status lines of netd's TCP conversations."""
    t = con.sh("ls /net/tcp", 60 * slow) or ""
    ns = re.findall(r"^(\d+)$", t, re.M)
    if not ns:
        return ""
    return con.sh("cat " + " ".join("/net/tcp/%s/status" % n for n in ns), 60 * slow) or ""


def sealed_checks(con, kd, out, share, echo_where, cpu_where, slow):
    """The encryption between machines (docs/9p.md): the server's key
    changed and given; no way down, both ways; what netd must refuse; the
    authentication's v2."""
    def refused():
        t = con.sh("cat /net/ipifc", 30 * slow) or ""
        m = re.search(r"records refused (\d+)", t)
        return int(m.group(1)) if m else -1
    kl1 = hm9psec.keyline(hm9psec.parse_keyline(pub(kd, "srv9p")))
    kl2 = hm9psec.keyline(hm9psec.parse_keyline(pub(kd, "srv9p2")))
    p_chg, p_plain, p_evil = _free_ports(3)
    # ---- the server's key ----
    sv = hm9pd(p_chg, share, out, "hm9pd-chg")
    t = con.sh("mount '192.168.7.1:%d' /n/c ; cat /n/c/readme ; unmount /n/c" % p_chg, 120 * slow)
    ok1 = t is not None and "from the pc" in t and "is new here" in t
    sv.kill()
    sv.wait()
    sv = hm9pd(p_chg, share, out, "hm9pd-chg2", key="srv9p2")
    try:
        t = con.sh("mount '192.168.7.1:%d' /n/c ; echo mount-$status ; cat /n/c/readme" % p_chg, 120 * slow)
        check(ok1 and t is not None and "the 9P server's key has changed" in t and "mount-1" in t and "from the pc" not in t,
              "encryption: a server whose key is not the one kept for its address: the mount is refused, `the 9P server's key has changed`")
        t = con.sh("mount -k '%s' '192.168.7.1:%d' /n/c ; echo mount-$status ; cat /n/c/readme ; unmount /n/c ; grep -c '%d ' /etc/ssh/known_hosts" % (kl2, p_chg, p_chg), 120 * slow)
        check(t is not None and "mount-0" in t and "from the pc" in t and re.search(r"^1$", t, re.M),
              "encryption: mount -k KEYLINE with that server's key: mounted, and the kept line is as it was")
        t = con.sh("mount -k '%s' '192.168.7.1:%d' /n/c ; echo mount-$status" % (kl1, p_chg), 120 * slow)
        check(t is not None and "mount-1" in t and "is not the one given with -k" in t, "encryption: mount -k with another key: refused")
    finally:
        sv.kill()
        sv.wait()
    # ---- no way down ----
    sv = hm9pd(p_plain, share, out, "hm9pd-plain", key=None)
    try:
        t = con.sh("mount '192.168.7.1:%d' /n/c ; echo mount-$status ; cat /n/c/readme" % p_plain, 180 * slow)
        check(t is not None and "does not speak hamnix-9ps (encryption); -P mounts it in the clear" in t and "mount-1" in t and "from the pc" not in t,
              "no way down: the device's mount of a plaintext server fails and says so")
        t = con.sh("mount -P '192.168.7.1:%d' /n/c ; echo mount-$status ; cat /n/c/readme /n/c/plainname-55aa" % p_plain, 120 * slow)
        st = statuses(con, slow)
        con.sh("unmount /n/c", 60 * slow)
        check(t is not None and "mount-0" in t and "from the pc" in t and re.search(r"Established .* stream raw$", st, re.M) and "sealed" not in st,
              "no way down: mount -P mounts it in the clear (the status says `stream raw`)")
    finally:
        sv.kill()
        sv.wait()
    hm = [sys.executable, "-I", os.path.join(ROOT, "tools/hm9p.py"), "--net", echo_where, "--known-hosts", known_file(kd)]

    def run(argv, tmo=180):
        try:
            p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=tmo * slow)
        except subprocess.TimeoutExpired as e:
            return None, "", "timeout: %r" % (e.stderr or b"")[-200:]
        return p.returncode, p.stdout, p.stderr
    rc, o, e = run(hm + ["--plaintext", "cat", "/proc/version"])
    check(rc == 1 and "this server takes encrypted connections only (hamnix-9ps v1)" in e and not o,
          "no way down: a plaintext caller of the device's exportfs -r gets an Rerror to its Tversion that says why (%r)" % e.strip()[-100:])
    rc, o, e = run(hm + ["cat", "/proc/version"])
    check(rc == 0 and o.startswith("Hamnix Micro"), "tools/hm9p.py --net: the device's tree from the PC, encrypted (%r)" % e.strip()[-100:])
    rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, "echo should-not-run", more=["--plaintext"], timeout=120)
    check(rc != 0 and "should-not-run" not in o and "encrypted connections only (hamnix-9ps v1)" in e,
          "no way down: a plaintext cpu caller is told `this server takes encrypted connections only` (%.0f s: the device waits for the exchange first) (%r)" % (dt, e.strip()[-100:]))
    t = con.sh("echo 'listen tcp 7007 raw /bin/exportfs -r -P /' > /net/ipifc", 30 * slow)
    rc, o, e = run(hm + ["cat", "/proc/version"], 120)
    check(rc == 1 and "does not speak hamnix-9ps (encryption); --plaintext talks to it in the clear" in e and not o,
          "no way down: an encrypting PC caller of a device listener started with -P fails and says so (%r)" % e.strip()[-100:])
    rc, o, e = run(hm + ["--plaintext", "cat", "/proc/version"])
    check(rc == 0 and o.startswith("Hamnix Micro"), "... and --plaintext reads it in the clear")
    # ---- records netd must refuse ----
    modes = ["length", "data", "tag", "twice", "swapped", "otherkey", "zerolen"]
    ev = Evil(p_evil, hm9psec.load_private(os.path.join(kd, "srv9p")), modes)
    n0 = refused()
    bad = []
    for i, m in enumerate(modes):
        t = con.sh("mount '192.168.7.1:%d' /n/c ; echo mount-$status" % p_evil, 180 * slow)
        n = refused()
        if not (t is not None and "mount-1" in t and n == n0 + i + 1):
            bad.append("%s (%s, refused %d -> %d)" % (m, "mount failed" if t and "mount-1" in t else "MOUNTED or no answer", n0 + i, n))
    info("the manipulating server: " + "; ".join(ev.log))
    check(not bad and n0 >= 0, "encryption: a record with a changed bit in its length, its data, its tag; a record sent twice; two swapped; one under the other "
          "direction's key; a length of zero: netd ends each conversation (records refused %d -> %d) and the mount fails (%s)" % (n0, n0 + len(modes), "; ".join(bad)))
    t = con.sh("ls /n/c ; cat /proc/9p", 30 * slow)
    check(t is not None and "readme" not in t, "... and nothing is mounted afterwards")
    # ---- the authentication, tied to the connection ----
    t = con.sh("echo 'listen tcp 7007 raw /bin/exportfs -a -r /' > /net/ipifc", 30 * slow)

    def attach(**kw):
        tr = None
        try:
            tr = hm9p.Transport.tcp(echo_where)
            tr = hm9psec.wrap_client(tr, b"9", echo_where, known=known_file(kd), timeout=120 * slow)
            c = hm9p.Client(tr, key=os.path.join(kd, "pc"), first=60 * slow, **kw)
            return c.read("/proc/version").decode()[:12]
        except (OSError, hm9p.P9Error) as ex:
            return "refused: %s" % ex
        finally:
            if tr is not None:
                tr.close()
    a = attach()
    check(a == "Hamnix Micro", "authentication on an encrypted connection (v2: the signature names the connection): the PC's key attaches to exportfs -a -r (%s)" % a)
    a = attach(auth_v=b"v1")
    check(a.startswith("refused: "), "the caller's v1 signature on an encrypted connection is refused (%s)" % a)
    a = attach(auth_h=b"\x33" * 32)
    check(a.startswith("refused: "), "a v2 signature that names another connection (one passed on from another call) is refused (%s)" % a)
    rc, o, e = run(hm + ["--key", os.path.join(kd, "other"), "cat", "/proc/version"])
    check(rc == 1 and not o, "a key the device does not list is refused there too (%r)" % e.strip()[-100:])
    time.sleep(2 * slow)
    t = con.sh("ps", 30 * slow)
    check(t is not None and not re.search(r" (exportfs|srv)$", t, re.M), "afterwards no exportfs and no srv is left running")


def users_checks(con, kd, out, share, echo_where, cpu_where, ssh_port, slow):
    """A login that is not the owner (docs/users.md): a key whose line in
    authorized_keys says user=none is the user none over 9P (exportfs -a),
    over cpu and over ssh, and is refused what none is refused; the
    owner's key is the owner, as before."""
    DENIED = "permission denied"
    # (the device's own key file was written by this test with echo: the
    # owner makes it private, as ssh -k does for a key it makes)
    t = con.sh("echo 'user=none %s' >> /etc/ssh/authorized_keys ; grep -c ssh-ed25519 /etc/ssh/authorized_keys ; chmod 600 /etc/ssh/id_ed25519 ; ls -l /etc/ssh ; "
               "echo 'listen tcp 7007 raw /bin/exportfs -a -r /' > /net/ipifc" % pub(kd, "guest"), 60 * slow) or ""
    hk = re.search(r"^(\S+) hmicro \d+.*\thost_ed25519$", t, re.M)
    sd = re.search(r"^(\S+) hmicro \d+.*\tseed$", t, re.M)
    check(re.search(r"^2$", t, re.M) is not None and hk is not None and hk.group(1) == "-rw-------" and sd is not None and sd.group(1) == "-rw-------",
          "users: a second key in authorized_keys, its line starting with user=none; the device's host key and its random seed are the owner's alone (%s, %s)" % (hk and hk.group(1), sd and sd.group(1)))
    open(os.path.join(share, "guest.txt"), "w").write("the guest's own file\n")
    open(os.path.join(out, "put.txt"), "w").write("put by the guest\n")

    def hm(key, *words, tmo=180):
        argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hm9p.py"), "--net", echo_where, "--known-hosts", known_file(kd), "--key", os.path.join(kd, key)] + list(words)
        try:
            p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=tmo * slow)
        except subprocess.TimeoutExpired as e:
            return None, "", "timeout: %r" % (e.stderr or b"")[-200:]
        return p.returncode, p.stdout, p.stderr
    rc, o, e = hm("pc", "cat", "/dev/user")
    rc2, o2, e2 = hm("pc", "cat", "/etc/ssh/host_ed25519")
    check(rc == 0 and o == "hmicro\n" and rc2 == 0 and len(o2) >= 128, "users, 9P (hm9p.py --net --key): the owner's key is served as the host owner, and reads the host key file (%r %r)" % (o, e.strip()[-80:]))
    rc, o, e = hm("guest", "cat", "/dev/user")
    rc2, o2, e2 = hm("guest", "cat", "/etc/ssh/host_ed25519")
    rc3, o3, e3 = hm("guest", "put", os.path.join(out, "put.txt"), "/etc/guest.txt")
    rc4, o4, e4 = hm("guest", "put", os.path.join(out, "put.txt"), "/tmp/guest.txt")
    rc5, o5, e5 = hm("guest", "cat", "/etc/passwd")
    t = con.sh("ls -l /tmp ; ls /etc", 60 * slow) or ""
    if not (rc == 0 and o == "none\n"):
        info("users, 9P as guest: %r %r %r" % (rc, o, e[-300:]))
    check(rc == 0 and o == "none\n" and rc5 == 0 and "none:" in o5, "users, 9P: the guest's key is served as the user none (the server process became none), and reads what everybody may")
    check(rc2 not in (0, None) and "seed" not in o2 and len(o2) < 64 and DENIED in e2 and rc3 not in (0, None) and DENIED in e3 and not re.search(r"^guest.txt$", t, re.M),
          "users, 9P as none: the host key and a new file in /etc are refused with `permission denied` (%r %r)" % (e2.strip()[-60:], e3.strip()[-60:]))
    check(rc4 == 0 and re.search(r"^-rw-r--r-- none \d+.*\tguest.txt$", t, re.M) is not None, "users, 9P as none: a file put into /tmp is none's (%r)" % e4.strip()[-80:])
    rc, o, e, dt = hmcpu(cpu_where, kd, "guest", share, "cat /dev/user ; cat /mnt/term/guest.txt ; cat /etc/ssh/host_ed25519 ; cat /etc/ssh/id_ed25519 ; echo x >> /etc/ssh/authorized_keys ; halt ; echo cpu-st-$status")
    ol = o.split("\n")
    if not (rc == 0 and ol[:2] == ["none", "the guest's own file"]):
        info("users, cpu as guest: %r %r %r" % (rc, ol[-8:], e[-300:]))
    check(rc == 0 and ol[:2] == ["none", "the guest's own file"] and "cpu-st-1" in ol,
          "users, cpu: the guest's key gets a session of the user none, with the caller's own tree at /mnt/term (mounted by it as none)")
    t = o + e
    check("cannot open /etc/ssh/host_ed25519: " + DENIED in t and "cannot open /etc/ssh/id_ed25519: " + DENIED in t and "redirect: cannot open output file" in t
          and "only the host owner" in t, "users, cpu as none: the device's two private keys, authorized_keys and halt are refused (%r)" % ol[2:8])
    rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, "cat /dev/user")
    check(rc == 0 and o.split("\n")[:1] == ["hmicro"], "users, cpu: the owner's key gets the owner's session, as before")
    if ssh_port is not None and shutil.which("ssh") is not None:
        def ssh(key, cmd):
            argv = ["ssh", "-T", "-p", str(ssh_port), "-i", os.path.join(kd, key), "-F", "/dev/null", "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                    "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=120", "hamnix@127.0.0.1", cmd]
            try:
                p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300 * slow)
            except subprocess.TimeoutExpired as ex:
                return None, "", "timeout %r" % (ex.stderr or b"")[-200:]
            return p.returncode, clean(p.stdout), clean(p.stderr)
        rc, o, e = ssh("guest", "cat /dev/user ; cat /etc/ssh/host_ed25519 ; echo x >> /etc/ssh/authorized_keys ; halt ; echo mine > /tmp/sg ; cat /tmp/sg ; exit 9")
        ol = o.split("\n")
        if not (rc == 9 and ol[:1] == ["none"]):
            info("users, ssh as guest: %r %r %r" % (rc, ol, e[-300:]))
        check(rc == 9 and ol[:1] == ["none"] and "mine" in ol, "users, ssh: the guest's key runs its command as the user none, which writes in /tmp")
        t = o + e
        check("cannot open /etc/ssh/host_ed25519: " + DENIED in t and "redirect: cannot open output file" in t and "only the host owner" in t,
              "users, ssh as none: the host key, authorized_keys and halt are refused (%r)" % ol[1:5])
        rc, o, e = ssh("pc", "cat /dev/user ; cat /etc/ssh/host_ed25519 | wc -c")
        check(rc == 0 and o.split("\n")[:2] == ["hmicro", "130"], "users, ssh: the owner's key runs its command as the host owner, as before (%r)" % o)
    t = con.sh("cat /dev/user ; grep -c . /etc/ssh/authorized_keys ; ps", 60 * slow) or ""
    check(re.search(r"^hmicro$", t, re.M) is not None and re.search(r"^2$", t, re.M) is not None, "users: afterwards the console is the owner's, authorized_keys has its two lines, the system runs")
    con.sh("rm /tmp/guest.txt /tmp/sg ; echo 'listen tcp 7007 raw /bin/exportfs -r -P /' > /net/ipifc", 60 * slow)


def run_checks(con, cpu_where, echo_where, out, build, slow=1.0, ssh_port=None):
    DIAG[0] = con
    kd = keys(out)
    share = os.path.join(out, "share")
    shutil.rmtree(share, ignore_errors=True)
    os.makedirs(os.path.join(share, "sub"))
    open(os.path.join(share, "readme"), "w").write("from the pc\n")
    open(os.path.join(share, "sub", "inner"), "w").write("inside the sub-tree\n")
    big = bytes((i * 131 + 7) & 255 for i in range(20000))
    open(os.path.join(share, "big"), "wb").write(big)
    # two files for the look at the wire (qemu_main): one only ever read
    # over an encrypted mount, one read over a mount in the clear
    open(os.path.join(share, "secretname-9c1e"), "w").write("only-ever-read-encrypted-7f3a\n")
    open(os.path.join(share, "plainname-55aa"), "w").write("read-in-the-clear-41d7\n")
    open(os.path.join(out, "devices"), "w").write(pub(kd, "dev") + " the-device\n")
    p_open, p_auth = _free_ports(2)
    servers = [hm9pd(p_open, share, out, "hm9pd-open"), hm9pd(p_auth, share, out, "hm9pd-auth", os.path.join(out, "devices"))]
    try:
        t = con.sh("mkdir /etc/ssh ; echo '%s' > /etc/ssh/authorized_keys ; cat /etc/ssh/authorized_keys" % pub(kd, "pc"), 30)
        check(t is not None and pub(kd, "pc") in t, "the PC's key in the device's /etc/ssh/authorized_keys")
        # ---- network mounts ----
        t = con.sh("mount '192.168.7.1:%d' /n/pc ; ls /n/pc ; cat /n/pc/readme" % p_open, 120 * slow)
        check(t is not None and "from the pc" in t and re.search(r"^sub$", t, re.M) and re.search(r"^big$", t, re.M),
              "mount 192.168.7.1:%d /n/pc: the PC's tree listed and read on the device" % p_open)
        # ... over an encrypted connection (docs/9p.md, "Encryption between
        # machines"): the default; the server's key is new and kept
        kl = hm9psec.keyline(hm9psec.parse_keyline(pub(kd, "srv9p")))
        check(t is not None and "is new here: its key is kept in /etc/ssh/known_hosts (%s)" % kl in t,
              "encryption: the mount said that the server's key is new and kept, and the key is the server's")
        t = (con.sh("cat /etc/ssh/known_hosts", 60 * slow) or "") + statuses(con, slow)
        check("tcp!192.168.7.1!%d %s" % (p_open, kl) in t and re.search(r"Established .* stream raw sealed$", t, re.M),
              "encryption: /etc/ssh/known_hosts has the server under its dial string; the conversation's status says `stream raw sealed`")
        t = con.sh("cat /n/pc/secretname-9c1e", 60 * slow)
        check(t is not None and "only-ever-read-encrypted-7f3a" in t, "a file read over the encrypted mount (the wire is looked at afterwards, where the test can)")
        t = con.sh("wc -c /n/pc/big", 240 * slow)
        check(t is not None and re.search(r"^\s*20000\b", t, re.M), "a 20000-byte file of the PC read whole")
        t = con.sh("cp /bin/hello /n/pc/hello.dev ; cp /n/pc/big /n/pc/big.back ; echo made-on-the-device > /n/pc/note", 240 * slow)
        hd = os.path.join(share, "hello.dev")
        check(os.path.exists(hd) and open(hd, "rb").read() == open(os.path.join(build, "user/hello"), "rb").read(),
              "/bin/hello copied to the PC through the network mount is the build's file")
        bb = os.path.join(share, "big.back")
        check(os.path.exists(bb) and open(bb, "rb").read() == big, "the 20000 bytes copied through the device (read from the PC, written back to it) are unchanged")
        check(open(os.path.join(share, "note")).read() == "made-on-the-device\n" if os.path.exists(os.path.join(share, "note")) else False,
              "a redirection to a new file of the PC (Tcreate, Twrite)")
        t = con.sh("echo 'sys=pc ip=192.168.7.1' >> /etc/ndb ; mount 'pc:%d' /n/sub /sub ; cat /n/sub/inner ; cat /proc/9p" % p_open, 120 * slow)
        check(t is not None and "inside the sub-tree" in t and "is new here" in t, "mount pc:PORT /n/sub /sub: the host by name (/etc/ndb through /net/cs), the spec (the attach's tree name) a sub-tree of the PC's")
        nconn = re.search(r"connections (\d+) of", t or "")
        t = con.sh("unmount /n/sub ; unmount /n/pc ; cat /proc/9p ; ls /n/pc", 60)
        n2 = re.search(r"connections (\d+) of", t or "")
        check(nconn is not None and n2 is not None and int(n2.group(1)) == int(nconn.group(1)) - 2 and "readme" not in (t or "").split("ls /n/pc")[-1],
              "unmount: both connections closed (/proc/9p: %s -> %s)" % (nconn.group(1) if nconn else "?", n2.group(1) if n2 else "?"))
        # srv dials and posts; the shell's mount of /srv/NAME then attaches
        t = con.sh("srv '192.168.7.1:%d' pcsrv ; mount /srv/pcsrv /n/s2 ; cat /n/s2/readme ; unmount /n/s2 ; rm /srv/pcsrv" % p_open, 120 * slow)
        check(t is not None and "from the pc" in t and "is new here" not in t,
              "srv ADDRESS NAME posts the call in /srv; mount /srv/NAME attaches it (the server's key is known by now: nothing is said)")
        # ---- a server that wants the device to prove itself ----
        t = con.sh("rm /etc/ssh/id_ed25519 ; mount '192.168.7.1:%d' /n/a" % p_auth, 120 * slow)
        check(t is not None and "the server wants a key: none in /etc/ssh/id_ed25519" in t,
              "fauth: a server that wants a signature, the device without a key: refused, and said why")
        sd, pk = seed_and_key(os.path.join(kd, "dev2"))
        t = con.sh("echo '%s' > /etc/ssh/id_ed25519 ; echo '%s' >> /etc/ssh/id_ed25519 ; mount '192.168.7.1:%d' /n/a" % (sd, pk, p_auth), 180 * slow)
        check(t is not None and "not one of the allowed devices" in t, "fauth: the device's key is not the one the server lists: refused with the server's reason")
        sd, pk = seed_and_key(os.path.join(kd, "dev"))
        t = con.sh("echo '%s' > /etc/ssh/id_ed25519 ; echo '%s' >> /etc/ssh/id_ed25519 ; mount '192.168.7.1:%d' /n/a ; cat /n/a/readme ; unmount /n/a" % (sd, pk, p_auth),
                   180 * slow)
        check(t is not None and "from the pc" in t, "fauth: the device signs the server's challenge with /etc/ssh/id_ed25519: attached, the tree read")
        # ---- cpu ----
        rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, "echo cpu-says-hello ; pwd ; ls /mnt/term ; cat /mnt/term/readme ; echo from-cpu > /mnt/term/fromcpu ; exit 3")
        check(rc == 3 and "cpu-says-hello" in o, "cpu -c: the command ran on the device, its exit status (3) is the tool's (%.1f s)" % dt)
        check(re.search(r"^/mnt/term$", o, re.M) and "from the pc" in o and re.search(r"^readme$", o, re.M) and re.search(r"^dev$", o, re.M),
              "cpu -c: the shell runs in /mnt/term, the PC's files there, with the tool's /dev")
        f = os.path.join(share, "fromcpu")
        check(os.path.exists(f) and open(f).read() == "from-cpu\n", "cpu -c: a file written in /mnt/term is on the PC")
        rc, o, e, dt = hmcpu(cpu_where, kd, "other", share, "echo nope")
        check(rc != 0 and "not in /etc/ssh/authorized_keys" in e and "nope" not in o, "cpu: a key the device does not list is refused (%s)" % e.strip())
        inp = b"echo typed-at-the-pc\nsleep 30\n"
        argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hmcpu.py"), "--tcp", cpu_where, "--key", os.path.join(kd, "pc"),
                "--known-hosts", known_file(kd), share]
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        got = bytearray()
        threading.Thread(target=lambda: [got.extend(d) for d in iter(lambda: os.read(p.stdout.fileno(), 4096), b"")], daemon=True).start()

        def until(pat, tmo):
            end = time.monotonic() + tmo
            while time.monotonic() < end:
                if re.search(pat, clean(got.decode("latin-1")), re.M):
                    return True
                time.sleep(0.1)
            return False
        def typ(b):
            try:
                p.stdin.write(b)
                p.stdin.flush()
            except OSError:
                pass
        ok1 = until(r"hamsh\$ $", 120 * slow)
        typ(inp)
        ok2 = until(r"^typed-at-the-pc$", 60 * slow)
        ok2 = until(r"hamsh\$ sleep 30\n", 60 * slow) and ok2       # its line and Enter's newline are out
        t_typed = time.monotonic()                  # the sleep began before this: it would end by itself 30 s on
        time.sleep(2)
        # Ctrl-C ended the sleep when the shell's next prompt comes before the
        # sleep would have ended by itself (30 s after it began).  What comes
        # after the prompt goes key by key over 9P, each a round trip through
        # the emulated USB network, slow on a loaded PC: it is waited for, not
        # timed.  (Until 2026-12-05 the echo typed after Ctrl-C had to come
        # within 60 s: under load the keys alone took longer.)
        t0 = time.monotonic()
        nprompt = clean(got.decode("latin-1")).count("hamsh$")
        typ(b"\x03")
        okp = False
        end = t_typed + 25.0                         # (5 s short of it: the two latencies of the path differ)
        while time.monotonic() < end + 30.0:
            if clean(got.decode("latin-1")).count("hamsh$") > nprompt:
                okp = True
                break
            time.sleep(0.1)
        dt = time.monotonic() - t0
        early = okp and time.monotonic() < end
        typ(b"echo after-the-interrupt\r")
        ok3 = until(r"^after-the-interrupt$", 120 * slow)
        t = con.sh("ps", 60 * slow)
        for l in (t or "").splitlines():
            if re.search(r" (cpu|hamsh|netd)$", l):
                info("during the session: " + l.strip())
        # a shell inside the session's shell (handbook 8.6a): only a prompt,
        # the next line typed behind it without a wait, its exit status
        nb = clean(got.decode("latin-1")).count("Hamnix shell")
        typ(b"hamsh\recho \"cpusub-$SHLVL-\"\r")
        ok4 = until(r"^cpusub-2-$", 120 * slow)
        quiet = clean(got.decode("latin-1")).count("Hamnix shell") == nb and "[hamsh:" not in clean(got.decode("latin-1"))
        typ(b"exit 6\recho \"cpuback-$status-$SHLVL-\"\r")
        ok5 = until(r"^cpuback-6-1-$", 120 * slow)
        if not (ok4 and quiet and ok5):
            info("cpu, nested shell: %r %r %r: %r" % (ok4, quiet, ok5, clean(got.decode("latin-1"))[-500:]))
        check(ok4 and quiet and ok5, "cpu: `hamsh` in the session starts a nested shell (SHLVL 2) that prints only its prompt; exit 6 gives the session's shell the status")
        # a login shell (handbook 8.6a, 2026-12-11): no banner; Ctrl-D on an
        # empty line ends it and the session with the last command's status
        nobanner = "Hamnix shell" not in clean(got.decode("latin-1")) and "shell ready" not in clean(got.decode("latin-1"))
        typ(b"hamsh -c \"echo cpu-last ; exit 5\"\n")
        ok6 = until(r"^cpu-last$[\s\S]*hamsh\$ $", 120 * slow)
        typ(b"\x04")
        try:
            rc = p.wait(timeout=60 * slow)
        except subprocess.TimeoutExpired:
            p.kill()
            rc = None
        if not (nobanner and ok6 and rc == 5):
            info("cpu, Ctrl-D: %r %r %r: %r" % (nobanner, ok6, rc, clean(got.decode("latin-1"))[-600:]))
        check(ok1 and ok2, "cpu: an interactive session: the prompt, a typed command answered")
        check(early and ok3, "cpu: Ctrl-C ends the running sleep 30 (/mnt/term/dev/cpunote): the next prompt %.1f s after it, before the sleep's end; the shell goes on (Enter as CR)" % dt)
        if not (early and ok3):             # for a post-mortem: the network's own account
            t = con.sh("ls /net/tcp", 60 * slow) or ""
            ns = re.findall(r"^(\d+)$", t, re.M)
            q = " ".join("/net/tcp/%s/status" % n for n in ns)
            t = con.sh("cat /net/ipifc " + q, 60 * slow) or ""
            for l in t.splitlines():
                if "frames" in l or "retrans" in l or "rto" in l:
                    info("network: " + l.strip())
        check(nobanner, "cpu: the session shows the prompt: no banner, no 'shell ready' line")
        check(ok6 and rc == 5, "cpu: Ctrl-D on an empty line ends the session's shell and the session, with the last command's status, 5 (%s)" % rc)
        if ssh_port is not None:
            ssh_session(con, kd, ssh_port, slow)
            ssh_9p(con, kd, ssh_port, out, slow)
            authorized_keys_big(con, kd, ssh_port, slow)
            ssh_bulk(con, kd, ssh_port, build, slow)
        known_hosts_checks(con, kd, out, share, slow, has_ssh=ssh_port is not None)
        rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, "echo device-proved-itself", devices=os.path.join(out, "devices"))
        check(rc == 0 and "device-proved-itself" in o, "cpu --devices: the device proves itself with its key (fauth, Tauth to the PC's server)")
        open(os.path.join(out, "devices2"), "w").write(pub(kd, "dev2") + "\n")
        rc, o, e, dt = hmcpu(cpu_where, kd, "pc", share, "echo should-not-run", devices=os.path.join(out, "devices2"))
        check(rc != 0 and "did not mount" in e and "should-not-run" not in o, "cpu --devices: a device whose key the PC does not list is not served (%s)" % e.strip())
        # ---- a plain program as a raw listener ----
        if echo_where:
            t = con.sh("echo 'listen tcp 7007 raw /bin/cat' > /net/ipifc ; cat /net/ipifc", 30)
            check(t is not None and "listen tcp 7007 raw /bin/cat" in t, "/net/ipifc: a raw listener (listen tcp 7007 raw /bin/cat)")
            ok = False
            try:
                h, _, pt = echo_where.partition(":")
                sk = socket.create_connection((h, int(pt)), timeout=30 * slow)
                sk.settimeout(30 * slow)
                msg = b"echoed by cat on the device\n" * 20
                sk.sendall(msg)
                r = b""
                while len(r) < len(msg):
                    d = sk.recv(4096)
                    if not d:
                        break
                    r += d
                ok = r == msg
                sk.close()
            except OSError as ex:
                info("echo: %s" % ex)
            check(ok, "a plain program (cat) as a listener: the call's bytes in and out unchanged (560 bytes)")
            # the device's own tree served the same way (what another device's mount ADDRESS attaches)
            t = con.sh("echo 'listen tcp 7007 raw /bin/exportfs -r /' > /net/ipifc", 30)
            ok = False
            try:
                tr = hm9p.Transport.tcp(echo_where)
                tr = hm9psec.wrap_client(tr, b"9", echo_where, known=known_file(kd), timeout=120 * slow)
                c = hm9p.Client(tr, first=60 * slow)
                v = c.read("/proc/version").decode()
                # a second attach, of the tree /proc (the aname)
                c._rpc(hm9p.TATTACH, struct.pack("<II", 77, hm9p.NOFID) + hm9p._s(b"pc") + hm9p._s(b"/proc"), timeout=30 * slow)
                r = c._rpc(hm9p.TWALK, struct.pack("<IIH", 77, 78, 1) + hm9p._s(b"version"), timeout=30 * slow)
                c._rpc(hm9p.TOPEN, struct.pack("<IB", 78, 0), timeout=30 * slow)
                r = c._rpc(hm9p.TREAD, struct.pack("<IQI", 78, 0, 200), timeout=30 * slow)
                n, = struct.unpack_from("<I", r, 0)
                ok = v.startswith("Hamnix Micro") and r[4:4 + n].decode() == v
                tr.close()
            except (OSError, hm9p.P9Error) as ex:
                info("exportfs -r: %s" % ex)
            check(ok, "exportfs -r as a raw listener: the device's tree over TCP (encrypted: the default), and an attach of the sub-tree /proc (aname)")
            sealed_checks(con, kd, out, share, echo_where, cpu_where, slow)
            users_checks(con, kd, out, share, echo_where, cpu_where, ssh_port, slow)
        exec_whole(con, kd, ssh_port, cpu_where, share, slow)
        liar_checks(con, share, slow)
        cpu_session_end(con, kd, cpu_where, share, slow)
        if echo_where:
            # a file larger than one sealed record (2048 bytes) written to
            # the device and read back: the M33 board's netd had a receive
            # buffer of 2048 bytes, 20 less than a whole record needs, and
            # the conversation stood still for ever (2026-12-24)
            src, back = os.path.join(out, "rec.src"), os.path.join(out, "rec.back")
            blob = bytes((i * 29 + 11) & 255 for i in range(9000))
            open(src, "wb").write(blob)
            if os.path.exists(back):
                os.unlink(back)
            hmn = [sys.executable, "-I", os.path.join(ROOT, "tools/hm9p.py"), "--net", echo_where, "--known-hosts", known_file(kd)]
            try:
                q = subprocess.run(hmn + ["--plaintext", "cat", "/proc/version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=120 * slow)
                con.sh("echo 'listen tcp 7007 raw /bin/exportfs -r /' > /net/ipifc", 30 * slow)
                q = subprocess.run(hmn + ["put", src, "/tmp/rec.bin", "--", "get", "/tmp/rec.bin", back], stdin=subprocess.DEVNULL, capture_output=True, timeout=120 * slow)
                rcq = q.returncode
            except subprocess.TimeoutExpired:
                rcq = None
            got = open(back, "rb").read() if os.path.exists(back) else b""
            con.sh("rm /tmp/rec.bin ; echo 'listen tcp 7007 raw /bin/exportfs -r -P /' > /net/ipifc", 60 * slow)
            check(rcq == 0 and got == blob, "tools/hm9p.py --net: 9000 bytes written to the device in records of 2048 and read back (status %r, %d bytes back)" % (rcq, len(got)))
        # three names asked of a DNS server that is not there (the
        # questions are what qemu_main looks at, on the wire)
        con.sh("hget http://wire-a.test/ ; hget http://wire-b.test/ ; hget http://wire-c.test/", 180 * slow)
        idle9 = idle_9p_start(con, kd, echo_where, slow) if echo_where else None
        flood_checks(con, kd, ssh_port, echo_where, p_open, slow)
        if idle9 is not None:
            idle_9p_end(con, idle9, slow)
        time.sleep(2 * slow)
        t = con.sh("ps", 30)
        check(t is not None and not re.search(r" cpu$", t, re.M) and len(re.findall(r" hamsh$", t, re.M)) == 1,
              "afterwards: no cpu session and no extra shell left running")
        t = con.sh("cat /proc/9p", 30)
        m = re.search(r"connections (\d+) of", t or "")
        info("/proc/9p afterwards: %s" % (m.group(0) if m else "?"))
    finally:
        for s in servers:
            s.kill()
            s.wait()


def qemu_main(argv):
    cmdline, build, out = argv[0].split(), argv[1], argv[2]
    os.makedirs(out, exist_ok=True)
    cpu_port, echo_port, ssh_port = _free_ports(3)
    nic = "user,net=192.168.7.0/24,host=192.168.7.1,hostfwd=tcp:127.0.0.1:%d-192.168.7.2:17013,hostfwd=tcp:127.0.0.1:%d-192.168.7.2:7007" % (cpu_port, echo_port)
    # an image with /bin/ssh (the Cortex-M7 board's, since 2026-12-12): an
    # ssh session and 9P through ssh too
    has_ssh = os.path.exists(os.path.join(build, "user", "ssh"))
    if has_ssh:
        nic += ",hostfwd=tcp:127.0.0.1:%d-192.168.7.2:22" % ssh_port
    k = cmdline.index("-kernel")
    # every frame of the machine's network into a file (QEMU's filter-dump):
    # what was sent encrypted must not be readable there
    pcap = os.path.join(out, "net.pcap")
    if os.path.exists(pcap):
        os.unlink(pcap)
    cmdline[k:k] = ["-nic", nic + ",id=n0", "-object", "filter-dump,id=dump0,netdev=n0,file=%s,maxlen=2000" % pcap]
    con = QemuConsole(cmdline, out)
    try:
        check(con.wait(r"hamsh\$ ", 120) is not None, "the system starts")
        time.sleep(0.5)
        con.sh("netd &", 30)
        time.sleep(1)
        t = con.sh("mount -a /srv/net /net ; cat /net/ipifc ; cat /net/ether0/ctl", 60)
        check(t is not None and "listen tcp 17013 raw /bin/cpu -R" in t and "lan9118" in t,
              "netd on the LAN9118 (/net/ether0): its default listeners include cpu -R on 17013, a raw stream")
        run_checks(con, "127.0.0.1:%d" % cpu_port, "127.0.0.1:%d" % echo_port, out, build, ssh_port=ssh_port if has_ssh else None)
    finally:
        open(os.path.join(out, "console.txt"), "wb").write(con.buf)
        con.close()
    # the wire: every frame the machine sent and received
    try:
        cap = open(pcap, "rb").read()
    except OSError:
        cap = b""
    secret = [w for w in (b"only-ever-read-encrypted-7f3a", b"secretname-9c1e", b"cpu-says-hello", b"typed-at-the-pc", b"device-proved-itself") if w in cap]
    check(len(cap) > 100000 and b"read-in-the-clear-41d7" in cap and b"plainname-55aa" in cap and b"hamnix-9ps v1" in cap,
          "the wire (%d bytes of frames, QEMU's filter-dump): the capture is real: the exchange's label and what `mount -P` read in the clear are in it" % len(cap))
    check(not secret, "the wire: a file's name and content read over the encrypted mount, and what was typed and printed in the cpu sessions, are not in it (%r)" % secret)
    wire_checks(cap)


def wire_numbers(cap):
    """From a capture (pcap): the device's TCP SYNs as (seconds, IP id,
    sequence number) and its DNS questions as (seconds, IP id, source port,
    id, name)."""
    syns, dns = [], []
    if len(cap) < 24:
        return syns, dns
    e = "<" if cap[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
    o = 24
    while o + 16 <= len(cap):
        sec, usec, incl, orig = struct.unpack_from(e + "IIII", cap, o)
        f = cap[o + 16:o + 16 + incl]
        o += 16 + incl
        if len(f) < 54 or f[12:14] != b"\x08\x00" or f[26:30] != bytes([192, 168, 7, 2]):
            continue
        ihl = (f[14] & 15) * 4
        ipid, = struct.unpack_from(">H", f, 18)
        t = 14 + ihl
        if f[23] == 6 and len(f) >= t + 20 and (f[t + 13] & 2):
            syns.append((sec + usec / 1e6, ipid, struct.unpack_from(">I", f, t + 4)[0]))
        elif f[23] == 17 and len(f) >= t + 20 and struct.unpack_from(">H", f, t + 2)[0] == 53:
            sp, = struct.unpack_from(">H", f, t)
            qid, = struct.unpack_from(">H", f, t + 8)
            nm, q = [], t + 20
            while q < len(f) and f[q] != 0:
                nm.append(f[q + 1:q + 1 + f[q]].decode("latin-1"))
                q += 1 + f[q]
            dns.append((sec + usec / 1e6, ipid, sp, qid, ".".join(nm)))
    return syns, dns


def wire_bulk(cap):
    """(data segments, bytes) of each TCP call on which the device's ssh
    server sent more than 100000 bytes."""
    c = {}
    if len(cap) < 24:
        return []
    e = "<" if cap[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
    o = 24
    while o + 16 <= len(cap):
        sec, usec, incl, orig = struct.unpack_from(e + "IIII", cap, o)
        f = cap[o + 16:o + 16 + incl]
        o += 16 + incl
        if len(f) < 54 or f[12:14] != b"\x08\x00" or f[23] != 6 or f[26:30] != bytes([192, 168, 7, 2]):
            continue
        ihl = (f[14] & 15) * 4
        t = 14 + ihl
        n = struct.unpack_from(">H", f, 16)[0] - ihl - (f[t + 12] >> 4) * 4
        sp, = struct.unpack_from(">H", f, t)
        if n > 0 and sp == 22:
            d = c.setdefault(f[t:t + 4] + f[30:34], [0, 0])
            d[0] += 1
            d[1] += n
    return [(d[0], d[1]) for d in c.values() if d[1] > 100000]


def wire_checks(cap):
    """Numbers an outsider must not be able to guess (RFC 6528, 6056, 5452):
    a TCP conversation's first sequence number, a DNS question's id and the
    port it leaves from.  Until 2026-12-24 netd made the sequence number of
    the millisecond clock and the IP id (isn = ms * 2654435761 + id * 40503
    + 0x9E3779B9), so that each could be worked out from any other one and
    the time between them; the DNS id was that and a counter, the port the
    next of 49152, 49153, ...  The check does that working out."""
    syns, dns = wire_numbers(cap)
    inv = pow(2654435761, -1, 1 << 32)
    ms = [((q - 40503 * i - 0x9E3779B9) * inv) % (1 << 32) for (_, i, q) in syns]
    hit = 0
    for a in range(len(syns) - 1):
        want = (syns[a + 1][0] - syns[a][0]) * 1000.0
        d = (ms[a + 1] - ms[a]) % (1 << 32)
        if abs(d - want) < 1500:
            hit += 1
    check(len(syns) >= 12 and hit == 0,
          "the wire: of %d first sequence numbers of the device's (its calls and its answers to calls), %d can be worked out from the one before, the IP ids and the time between" % (len(syns), hit))
    # what the device sent in bulk went in segments worth sending: until
    # 2026-12-24 netd took a program's bytes into a full send buffer a few
    # dozen at a time, as each ACK made room, and sent each lot alone
    bulk = wire_bulk(cap)
    if bulk or b"SSH-2.0-HamnixMicro" in cap:
        small = [x for x in bulk if x[1] // x[0] < 500]
        check(len(bulk) >= 1 and not small,
              "the wire: the quarter megabyte the ssh server sent went in segments of 500 bytes or more on average (%s)"
              % ", ".join("%d bytes in %d segments" % (b, n) for (n, b) in bulk))
    # the first question of each name
    first = {}
    for d in dns:
        first.setdefault(d[4], d)
    qs = [first[n] for n in ("wire-a.test", "wire-b.test", "wire-c.test") if n in first]
    pred = False
    inv16 = pow(0x79B1, -1, 1 << 16)
    for k in range(1, 64):
        m16 = [(((q[3] ^ (k + j)) - 40503 * q[1] - 0x79B9) * inv16) % 65536 for j, q in enumerate(qs)]
        ok = len(qs) == 3
        for j in range(len(qs) - 1):
            want = ((qs[j + 1][0] - qs[j][0]) * 1000.0) % 65536
            d = (m16[j + 1] - m16[j]) % 65536
            if min(abs(d - want), 65536 - abs(d - want)) > 150:
                ok = False
        pred = pred or ok
    ports = sorted(set(q[2] for q in qs))
    check(len(qs) == 3 and not pred and len(ports) > 1,
          "the wire: three DNS questions: their ids cannot be worked out from one another, and they leave from different ports (%s)" % " ".join(str(x) for x in ports))


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 4 and a[0] == "--qemu":
        qemu_main(a[1:])
    elif len(a) == 3 and a[0] == "--usb":
        import net9p_usb
        net9p_usb.main(a[1], a[2], sys.modules[__name__])
    else:
        raise SystemExit(__doc__)
    print("[net9p] %d checks, %d failures" % (nok + fails, fails))
    sys.exit(1 if fails else 0)
