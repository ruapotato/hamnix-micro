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
know; a plain program as a raw listener (cat as an echo server); nothing
left running afterwards.  Throwaway keys are made in OUT.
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
    for nm in ("pc", "other", "dev", "dev2"):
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


def hm9pd(port, share, out, name, devices=None):
    argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hm9pd.py"), "--listen", "127.0.0.1:%d" % port, share]
    if devices:
        argv[3:3] = ["--devices", devices]
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=open(os.path.join(out, name + ".err"), "wb"))


DIAG = [None]                   # the console, for a look at the device when the PC's tool hangs


def hmcpu(where, kd, key, share, cmd=None, devices=None, inp=None, timeout=240):
    argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hmcpu.py"), "--tcp", where, "--key", os.path.join(kd, key), share]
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
def ssh_session(kd, port, slow):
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
        check(t is not None and "inside the sub-tree" in t, "mount pc:PORT /n/sub /sub: the host by name (/etc/ndb through /net/cs), the spec (the attach's tree name) a sub-tree of the PC's")
        nconn = re.search(r"connections (\d+) of", t or "")
        t = con.sh("unmount /n/sub ; unmount /n/pc ; cat /proc/9p ; ls /n/pc", 60)
        n2 = re.search(r"connections (\d+) of", t or "")
        check(nconn is not None and n2 is not None and int(n2.group(1)) == int(nconn.group(1)) - 2 and "readme" not in (t or "").split("ls /n/pc")[-1],
              "unmount: both connections closed (/proc/9p: %s -> %s)" % (nconn.group(1) if nconn else "?", n2.group(1) if n2 else "?"))
        # srv dials and posts; the shell's mount of /srv/NAME then attaches
        t = con.sh("srv '192.168.7.1:%d' pcsrv ; mount /srv/pcsrv /n/s2 ; cat /n/s2/readme ; unmount /n/s2 ; rm /srv/pcsrv" % p_open, 120 * slow)
        check(t is not None and "from the pc" in t, "srv ADDRESS NAME posts the call in /srv; mount /srv/NAME attaches it")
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
        argv = [sys.executable, "-I", os.path.join(ROOT, "tools/hmcpu.py"), "--tcp", cpu_where, "--key", os.path.join(kd, "pc"), share]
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
            ssh_session(kd, ssh_port, slow)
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
                c = hm9p.Client(tr)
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
            check(ok, "exportfs -r as a raw listener: the device's tree over TCP, and an attach of the sub-tree /proc (aname)")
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
    cpu_port, echo_port = _free_ports(2)
    nic = "user,net=192.168.7.0/24,host=192.168.7.1,hostfwd=tcp:127.0.0.1:%d-192.168.7.2:17013,hostfwd=tcp:127.0.0.1:%d-192.168.7.2:7007" % (cpu_port, echo_port)
    k = cmdline.index("-kernel")
    cmdline[k:k] = ["-nic", nic]
    con = QemuConsole(cmdline, out)
    try:
        check(con.wait(r"hamsh\$ ", 120) is not None, "the system starts")
        time.sleep(0.5)
        con.sh("netd &", 30)
        time.sleep(1)
        t = con.sh("mount -a /srv/net /net ; cat /net/ipifc ; cat /net/ether0/ctl", 60)
        check(t is not None and "listen tcp 17013 raw /bin/cpu -R" in t and "lan9118" in t,
              "netd on the LAN9118 (/net/ether0): its default listeners include cpu -R on 17013, a raw stream")
        # (no ssh session here: the QEMU boards' images have no /bin/ssh; the
        # Teensy's has, and net9p_usb.py passes a port for it)
        run_checks(con, "127.0.0.1:%d" % cpu_port, "127.0.0.1:%d" % echo_port, out, build)
    finally:
        open(os.path.join(out, "console.txt"), "wb").write(con.buf)
        con.close()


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
