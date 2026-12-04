#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""net9p_usb.py BUILD_DIR OUT_DIR

tests/9p/net9p_test.py's checks (network mounts and cpu over TCP) on a board whose
network is its USB port: the Feather image in Renode with this tree's model
of the nRF52840's USB controller (tests/nrf52/renode/HmNrfUsbd.cs), or,
with RENODE pointing at tests/imxrt/usbsys_renode.py, the Teensy 4.1's
image and USB driver in QEMU (tests/imxrt/usbsys.sh).  The model's host
side is driven through Renode's monitor as tests/nrf52/net_test.py drives
it; here the CDC-NCM frames it carries are relayed to passt(1), a user-mode
network of this PC (no root, nothing changed on the PC): the device is
192.168.7.2, the PC's 127.0.0.1 is 192.168.7.1, and the device's ports
17013 (cpu) and 7007 are forwarded from ports of the PC's 127.0.0.1.
Exit status 0 when all passed; 77 when there is no Renode or no passt.
"""
import os
import re
import select
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import net9p_test as T    # noqa: E402

ROOT = T.ROOT
RENODE = os.environ.get("RENODE", "/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode")
PASST = os.environ.get("PASST", "passt")


class SockConsole(T.Console):
    """Renode's UART, a socket terminal."""

    def __init__(self, port):
        super().__init__()
        for _ in range(240):
            try:
                self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise SystemExit("no socket for the UART")
        self.s.setblocking(False)

    def pump(self, t=0.05):
        end = time.monotonic() + t
        while True:
            try:
                d = self.s.recv(65536)
                if d:
                    self.add(d)
                    continue
            except (BlockingIOError, socket.timeout):
                pass
            if time.monotonic() >= end:
                return
            time.sleep(0.01)

    def send(self, b):
        self.s.setblocking(True)
        self.s.sendall(b)
        self.s.setblocking(False)


class Monitor:
    def __init__(self, port, logf):
        self.mon = None
        self.logf = logf
        for _ in range(240):
            try:
                self.mon = socket.create_connection(("127.0.0.1", port), timeout=5)
                break
            except OSError:
                time.sleep(0.25)
        if self.mon is None:
            raise SystemExit("no Renode monitor")
        self.buf = b""
        self.lock = threading.Lock()

    def prompt(self, timeout=90, after=None):
        end = time.monotonic() + timeout
        while True:
            c = re.sub(rb"\x1b\[[0-9;]*m", b"", self.buf).replace(b"\r", b"")
            if re.search(rb"\((monitor|feather)\) $", c) and (after is None or after in c):
                break
            self.mon.settimeout(max(0.1, end - time.monotonic()))
            try:
                d = self.mon.recv(65536)
            except socket.timeout:
                raise SystemExit("Renode's monitor does not answer: %r" % self.buf[-400:])
            if not d:
                raise SystemExit("Renode went away (see %s)" % self.logf)
            self.buf += d
        self.buf = b""
        return c

    def cmd(self, text):
        with self.lock:
            self.mon.sendall(text.encode() + b"\n")
            out = self.prompt(after=text[:60].encode())
        out = out[out.rindex(text[:60].encode()) + min(60, len(text)):]
        if len(text) > 60:
            out = out[out.find(b"\n"):]
        return "\n".join(l for l in out.decode("ascii", "replace").split("\n")
                         if l.strip() and not l.startswith("(") and "Starting emulation" not in l).strip()


def interfaces(cfg):
    ifs, i = [], 0
    while i + 1 < len(cfg) and cfg[i]:
        l, t = cfg[i], cfg[i + 1]
        if t == 4:
            ifs.append([cfg[i + 2], cfg[i + 3], cfg[i + 5], cfg[i + 6], cfg[i + 7], []])
        elif t == 5 and ifs:
            ifs[-1][5].append((cfg[i + 2], cfg[i + 3]))
        i += l
    return ifs


class Bridge:
    """CDC-NCM transfers of the model's host <-> passt's frames (qemu's
    framing on its Unix socket: a 4-byte big-endian length, the frame)."""

    def __init__(self, mon, ein, eout, sock):
        self.m, self.ein, self.eout, self.sk = mon, ein, eout, sock
        self.raw = b""
        self.seq = 10
        self.prx = b""
        self.stop = False
        self.frames_in = self.frames_out = 0

    def to_device(self, frame):
        self.seq += 1
        ndp = struct.pack("<IHH", 0x304D434E, 16, 0) + struct.pack("<HHHH", 28, len(frame), 0, 0)
        ntb = struct.pack("<IHHHH", 0x484D434E, 12, self.seq & 0xFFFF, 28 + len(frame), 12) + ndp + frame
        self.m.cmd('sysbus.usbd HostSend %d "%s"' % (self.eout, ntb.hex()))
        self.frames_in += 1

    def from_device(self):
        r = self.m.cmd("sysbus.usbd HostRecv %d" % self.ein).split()[-1].strip('"')
        got = 0
        if r != "none":
            self.raw += bytes.fromhex(r)
        while len(self.raw) >= 12:
            sig, hl, seq, blk, ndp = struct.unpack_from("<IHHHH", self.raw)
            if sig != 0x484D434E:
                self.raw = b""
                break
            if len(self.raw) < blk:
                break
            b, self.raw = self.raw[:blk], self.raw[blk:]
            while ndp:
                _, nl, nxt = struct.unpack_from("<IHH", b, ndp)
                for k in range((nl - 8) // 4):
                    off, ln = struct.unpack_from("<HH", b, ndp + 8 + 4 * k)
                    if off == 0 or ln == 0:
                        break
                    self.sk.sendall(struct.pack(">I", ln) + b[off:off + ln])
                    self.frames_out += 1
                    got += 1
                ndp = nxt
        return got

    def run(self):
        while not self.stop:
            busy = self.from_device()
            r, _, _ = select.select([self.sk], [], [], 0)
            if r:
                d = self.sk.recv(65536)
                if not d:
                    return
                self.prx += d
                busy += 1
            while len(self.prx) >= 4:
                n, = struct.unpack(">I", self.prx[:4])
                if len(self.prx) < 4 + n:
                    break
                f, self.prx = self.prx[4:4 + n], self.prx[4 + n:]
                self.to_device(f)
            if not busy:
                time.sleep(0.005)


def main(build, out, mod=None):
    os.makedirs(out, exist_ok=True)
    if not os.access(RENODE, os.X_OK):
        print("[net9p] SKIP: no Renode at %s (set RENODE=)" % RENODE)
        sys.exit(77)
    try:
        subprocess.run([PASST, "--version"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        print("[net9p] SKIP: no passt (the PC's user-mode network for the frames)")
        sys.exit(77)
    mport = 20000 + (os.getpid() * 11 + int(time.time())) % 20000
    uport, hport = mport + 1, mport + 2
    cpu_port, echo_port = mport + 3, mport + 4
    repl = open(os.path.join(ROOT, "tests/nrf52/feather_nrf52840.repl")).read()
    a = repl.index("clock: Miscellaneous.NRF_CLOCK")
    b = repl.index("\n\n", a)
    repl = repl[:a] + ("power: UART.HmNrfPower @ sysbus 0x40000000\n    -> nvic@0\n\n"
                       "usbd: UART.HmNrfUsbd @ sysbus 0x40027000\n    power: power\n    -> nvic@39") + repl[b:]
    replf = os.path.join(out, "feather_usb.repl")
    open(replf, "w").write(repl)
    env = dict(os.environ, MONITOR_ONLY="1", XONXOFF="0")
    resc = subprocess.run(["bash", "tests/nrf52/renode_resc.sh", os.path.join(build, "hmicro.elf"), str(uport), os.path.relpath(replf, ROOT)],
                          cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    resc = "include @%s/tests/nrf52/renode/HmNrfUsbd.cs\n" % ROOT + resc
    resc += 'emulation CreateServerSocketTerminal %d "usbterm" false\nconnector Connect sysbus.usbd usbterm\n' % hport
    rescf = os.path.join(out, "net9p.resc")
    open(rescf, "w").write(resc)
    logf = os.path.join(out, "renode.log")
    log = open(logf, "wb")
    proc = subprocess.Popen([RENODE, "--disable-gui", "--port", str(mport), "-e", "include @" + rescf],
                            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    pdir = tempfile.mkdtemp(prefix="hm-net9p-", dir="/tmp")    # passt's socket: AppArmor lets it under /tmp only
    psock = os.path.join(pdir, "passt.sock")
    passt = None
    br = None
    con = None
    m = Monitor(mport, logf)
    try:
        m.prompt(120)
        m.cmd("logLevel 1 sysbus.usbd")
        m.cmd("start")
        con = SockConsole(uport)
        T.check(con.wait(r"hamsh\$ ", 120) is not None, "the system starts; a prompt on the UART")

        def opens():
            return sum("the port is open" in l for l in open(logf, errors="replace") if "HmNrfUsbd host: " in l)
        t0 = time.monotonic()
        while time.monotonic() - t0 < 30 and opens() == 0:
            con.pump(0.2)
        n0 = opens()
        t = con.sh("usb set serial net", 90)
        T.check(t is not None and "usb: net: started /bin/netd" in t, "usb set serial net: netd started")
        end = time.monotonic() + 60
        while time.monotonic() < end and opens() <= n0:
            con.pump(0.3)
        ifs = interfaces(bytes.fromhex(m.cmd("sysbus.usbd ConfigDesc").split()[-1].strip('"')))
        ncm_if = [f[0] for f in ifs if f[2] == 2 and f[3] == 13][0]
        data_if = ncm_if + 1
        m.cmd('sysbus.usbd HostCtl %d %d %d %d %d "-"' % (0x01, 11, 1, data_if, 0))
        time.sleep(1)
        ndi = [f for f in ifs if f[0] == data_if and f[1] == 1][0]
        nin = [e & 7 for e, t2 in ndi[5] if e & 0x80][0]
        nout = [e for e, t2 in ndi[5] if not e & 0x80][0]
        passt = subprocess.Popen([PASST, "-f", "-1", "-q", "--socket", psock, "-4", "-a", "192.168.7.2", "-n", "24",
                                  "-g", "192.168.7.1", "--no-dhcp", "--no-ndp", "--no-ra", "--no-dhcpv6",
                                  "-t", "127.0.0.1/%d:17013" % cpu_port, "-t", "127.0.0.1/%d:7007" % echo_port,
                                  "-u", "none"],
                                 stdout=open(os.path.join(out, "passt.log"), "wb"), stderr=subprocess.STDOUT)
        sk = None
        for _ in range(100):
            try:
                sk = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sk.connect(psock)
                break
            except OSError:
                sk.close()
                sk = None
                time.sleep(0.1)
        if not T.check(sk is not None, "passt: the PC's user-mode network for the frames"):
            return
        br = Bridge(m, nin, nout, sk)
        threading.Thread(target=br.run, daemon=True).start()
        t = con.sh("mount -a /srv/net /net ; cat /net/ipifc", 60)
        T.check(t is not None and "listen tcp 17013 raw /bin/cpu -R" in t,
                "netd on the USB link: its default listeners include cpu -R on 17013, a raw stream")
        T.run_checks(con, "127.0.0.1:%d" % cpu_port, "127.0.0.1:%d" % echo_port, out, build, slow=3.0)
        T.info("frames relayed: %d to the device, %d from it" % (br.frames_in, br.frames_out))
    finally:
        if br is not None:
            br.stop = True
        if con is not None:
            try:
                open(os.path.join(out, "uart.txt"), "wb").write(con.buf)
            except Exception:
                pass
        if passt is not None:
            passt.kill()
            passt.wait()
        try:
            os.unlink(psock)
        except OSError:
            pass
        try:
            os.rmdir(pdir)
        except OSError:
            pass
        try:
            m.mon.sendall(b"quit\n")
            proc.wait(timeout=15)
        except Exception:
            proc.kill()
        log.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
    print("[net9p] %d checks, %d failures" % (T.nok + T.fails, T.fails))
    sys.exit(1 if T.fails else 0)
