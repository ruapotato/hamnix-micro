#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""fwupdate_test.py BUILD_DIR OUT_DIR [GROUP...]

The firmware self-update (docs/update.md) on the Feather nRF52840 image in
Renode: tools/hmflash.py at the emulated console UART, the flash behind
this tree's NVMC model (tests/nrf52/renode/HmNrfNvmc.cs: writes only
through the controller, bits only 1 -> 0, erase by page, time, a power cut
on request) and the watchdog model that runs on through a soft reset.
EMULATOR ONLY: the models are a reading of the product specification, and
what the real chip's stalled processor does to the UART is not in them.

Each group starts a fresh machine:
  install   an erased application area with only stage-0: the flasher
            waits; a full install; the trial start, the confirmation, the
            watchdog's restart; an update A -> B typed from the shell; the
            same image again (nothing written); a dry run; confirming
            when there is nothing to confirm; hmterm's shared mode
  refuse    addresses outside the allowed range, stage-0 without the
            unlock, a page of a valid image before its table is erased
  trouble   the host dies in mid-frame and another carries on; a page
            damaged on the line; half a frame; power cuts in an erase, in
            the middle of a page, in the table's page, at the 'tried'
            word, during the trial, at the 'confirmed' word, and before
            anything was written
  badimage  an image that hangs when started: the trial expires, the board
            is in its flasher, a good image is installed; an image that
            resets itself: the watchdog runs on, the flasher feeds it;
            stage-0 itself updated on request
  overflow  the overflow part at 0xAD000: the base alone; base and part in
            one run with the trial; a base-only update to another base
            (the part is ignored); the matching part alone (a trial of the
            base); a part of another build and a damaged one written past
            hmflash (ignored); erasing it; power cuts in its write (the
            base starts by itself and ignores it); a part with a broken
            program (the system stays usable); nothing from 0xEA000 on
Prints one line per check, "[fwupdate] ok: ..." or "[fwupdate] FAIL: ...";
exit status = number of failures.
"""
import os
import re
import socket
import struct
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import hm9p         # noqa: E402
import hmflash      # noqa: E402
import hmterm       # noqa: E402

RENODE = os.environ.get("RENODE", "/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode")
fails = 0
checks = 0
VERSION = ""


def check(cond, msg):
    global fails, checks
    checks += 1
    print("[fwupdate] %s: %s" % ("ok" if cond else "FAIL", msg), flush=True)
    if not cond:
        fails += 1
    return cond


def quiet(s):
    print("    " + s, flush=True)


class Machine:
    """A Renode process: its monitor on one socket, the UART on another."""

    def __init__(self, out, name, image, ovf=None):
        self.out = out
        self.mport = 20000 + (os.getpid() * 7 + len(name) * 131 + int(time.time())) % 20000
        self.uport = self.mport + 1
        env = dict(os.environ, MONITOR_ONLY="1", XONXOFF="0", FW_IMAGE=image, NVMC_STRICT=os.environ.get("NVMC_STRICT", "true"))
        if ovf is not None:
            env["OVF_IMAGE"] = ovf          # else the build's hmicro-overflow.bin (renode_resc.sh)
        resc = subprocess.run(["bash", "tests/nrf52/renode_resc.sh", os.path.join(BUILD, "hmicro.elf"), str(self.uport)],
                              cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
        self.resc = os.path.join(out, name + ".resc")
        open(self.resc, "w").write(resc)
        self.log = open(os.path.join(out, name + ".renode.log"), "wb")
        self.proc = subprocess.Popen([RENODE, "--disable-gui", "--port", str(self.mport), "-e", "include @" + self.resc],
                                     stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(240):
            try:
                self.mon = socket.create_connection(("127.0.0.1", self.mport), timeout=5)
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise SystemExit("no Renode monitor")
        self.mbuf = b""
        self._prompt(90)
        # Fewer emulated instructions per second of emulated time: the
        # flasher polls in a tight loop, and at Renode's default the
        # emulation runs several times slower than the clock.  Nothing in
        # the design depends on the processor's speed (the flasher's
        # timeouts are counted in polls and only have to be long enough).
        self.cmd("cpu PerformanceInMips %s" % os.environ.get("FW_MIPS", "10"))
        self.cmd("start")

    def _prompt(self, timeout=30, after=None):
        """Reads until the monitor's prompt is the last thing received
        (and, with `after`, until the echo of that command came before it:
        the monitor also prints things of its own accord)."""
        end = time.monotonic() + timeout
        while True:
            clean = re.sub(rb"\x1b\[[0-9;]*m", b"", self.mbuf).replace(b"\r", b"")
            if re.search(rb"\((monitor|feather)\) $", clean) and (after is None or after in clean):
                break
            self.mon.settimeout(max(0.1, end - time.monotonic()))
            try:
                d = self.mon.recv(65536)
            except socket.timeout:
                raise SystemExit("Renode's monitor does not answer: %r" % self.mbuf[-300:])
            if not d:
                raise SystemExit("Renode went away")
            self.mbuf += d
        self.mbuf = b""
        return clean

    def cmd(self, text):
        self.mon.sendall(text.encode() + b"\n")
        out = self._prompt(after=text.encode())
        out = out[out.rindex(text.encode()) + len(text):]
        lines = [l for l in out.decode("ascii", "replace").split("\n")
                 if l.strip() and not l.startswith("(") and "Starting emulation" not in l]
        return "\n".join(lines).strip()

    def num(self, text):
        r = self.cmd(text)
        try:
            return int(r.split()[-1], 0)
        except (ValueError, IndexError):
            raise SystemExit("Renode: %s -> %r" % (text, r))

    def crc(self, addr, length):
        return self.num("sysbus.nvmc Crc 0x%x 0x%x" % (addr, length))

    def counters(self):
        return {k: self.num("sysbus.nvmc " + k) for k in
                ("WritesRefused", "Busy", "OutOfRange", "Unaligned", "Overwrites", "WordsWritten", "PagesErased", "PowerCuts")}

    def line(self):
        return hm9p.Transport.tcp("127.0.0.1:%d" % self.uport)

    def close(self):
        try:
            self.mon.sendall(b"quit\n")
            self.proc.wait(timeout=15)
        except Exception:
            self.proc.kill()
        self.log.close()


def variant(base, name, banner=None, gap_pages=0, hang=False, s0_spare=None, reset_loop=False):
    """A copy of the built image with: another version text in its banner,
    marks in `gap_pages` pages of the unused space between the kernel and
    /bin, its reset handler replaced by a loop, a word of stage-0's table
    changed, its reset handler replaced by a soft reset.  The CRC is made
    right again."""
    img = hmflash.Image(base.base, base.data, name)
    d = img.data
    if banner:
        old = b"Hamnix Micro " + VERSION.encode()
        assert len(banner) == len(VERSION) and d.find(old) > 0, "version text not found"
        i = d.find(old)
        while i >= 0:
            d[i + 13:i + 13 + len(banner)] = banner
            i = d.find(old)
    # `gap_pages` pages with a mark each, appended behind the image (the
    # image's length grows; the base has room up to 0xAD000, and nothing
    # reads the bytes behind .data's values).  They used to be the unused
    # pages below /bin, which kernel growth keeps eating.
    if gap_pages:
        d += b"\xff" * ((-len(d)) % 0x1000)
        for k in range(gap_pages):
            pg = bytearray(b"\xff" * 0x1000)
            struct.pack_into("<2I", pg, 16, 0x4D415247, k)
            d += pg
        img.length = len(d) - img.s0_size
        struct.pack_into("<I", d, img.s0_size + hmflash.HDR_OFF + 4 * hmflash.W_LEN, img.length)
        assert img.end() <= hmflash.BASE_END
    if hang:
        reset = struct.unpack_from("<I", d, img.s0_size + 4)[0] & ~1
        struct.pack_into("<H", d, reset - img.base, 0xE7FE)        # b .
    if reset_loop:
        # ldr r0, =AIRCR; ldr r1, =VECTKEY|SYSRESETREQ; str r1, [r0]; b .
        reset = (struct.unpack_from("<I", d, img.s0_size + 4)[0] & ~1) - img.base
        if reset & 2:
            struct.pack_into("<H", d, reset, 0xBF00)                # nop: the literals must be word-aligned
            reset += 2
        struct.pack_into("<4H2I", d, reset, 0x4801, 0x4902, 0x6001, 0xE7FE, 0xE000ED0C, 0x05FA0004)
    if s0_spare is not None:
        struct.pack_into("<I", d, hmflash.S0_OFF + 4 * 12, s0_spare)
    img.fix_crc()
    return img


def flash_is(m, img, state, what):
    """The system image in flash is `img` with `state`, bit for bit, and
    everything behind it up to the limit is erased."""
    want = bytearray(img.data[img.s0_size:])
    struct.pack_into("<2I", want, hmflash.HDR_OFF + 16, *hmflash.STATE_WORDS[state])
    ok = m.crc(img.main, len(want)) == zlib.crc32(bytes(want))
    end = (img.end() + 0xFFF) & ~0xFFF
    ok2 = m.crc(end, img.limit - end) == zlib.crc32(b"\xff" * (img.limit - end))
    return check(ok and ok2, "%s: flash holds exactly that image (state %s) and nothing behind it" % (what, hmflash.STATES.get(state, hex(state))))


def clean(m, what, cuts=0):
    c = m.counters()
    return check(c["WritesRefused"] == 0 and c["Busy"] == 0 and c["OutOfRange"] == 0 and c["Unaligned"] == 0 and c["Overwrites"] == 0
                 and c["PowerCuts"] == cuts,
                 "%s: the flash controller saw no write without WEN, none while busy, none outside 0x26000..0xEA000, no word written a "
                 "third time (%d words, %d page erases so far)" % (what, c["WordsWritten"], c["PagesErased"]))


def run_update(m, img, what, expect_ok=True, **kw):
    tr = m.line()
    try:
        res = hmflash.update(tr, img, say=quiet, **kw)
        return res
    except hmflash.FlashError as e:
        if expect_ok:
            check(False, "%s: hmflash failed: %s" % (what, e))
        return e
    finally:
        tr.close()


def virtual_seconds(m):
    t = re.search(r"Elapsed Virtual Time: (\d+):(\d+):(\d+)", m.cmd("machine GetTimeSourceInfo"))
    return int(t.group(1)) * 3600 + int(t.group(2)) * 60 + int(t.group(3))


def prompt(m, timeout=60.0):
    """True when a shell answers a new line on a fresh connection."""
    tr = m.line()
    try:
        link = hmflash.Link(tr)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            tr.write(b"\r")
            k, _ = link.wait_text([hmflash.PROMPT], 2.0)
            if k == 0:
                return True
        return False
    finally:
        tr.close()


def reset_and_see(m, *commands):
    """Resets the board (monitor commands) with the console line already
    open, so that nothing it prints is missed.  Returns (0, hello's
    answer) when the flasher's text comes, (1, None) for a shell prompt,
    (-1, None) for neither in 30 s."""
    tr = m.line()
    try:
        link = hmflash.Link(tr)
        link.drain(0.3)
        del link.text[:]
        for c in commands:
            m.cmd(c)
        k, _ = link.wait_text([hmflash.FLASHER_TEXT, hmflash.PROMPT], 30.0)
        return k, (link.hello() if k == 0 else None)
    finally:
        tr.close()


def shell(m, command, marker, timeout=30.0):
    tr = m.line()
    try:
        link = hmflash.Link(tr)
        link.drain(0.3)
        del link.text[:]
        tr.write(command.encode() + b"\r")
        k, text = link.wait_text([marker.encode()], timeout)
        return text.decode("ascii", "replace") if k == 0 else None
    finally:
        tr.close()


# ---------------------------------------------------------------------------
def group_install(A, B):
    s0only = os.path.join(OUT, "stage0only.bin")
    open(s0only, "wb").write(bytes(A.data[:A.s0_size]))
    m = Machine(OUT, "install", s0only, "none")
    try:
        s0crc = m.crc(A.base, A.s0_size)
        check(s0crc == zlib.crc32(bytes(A.data[:A.s0_size])), "stage-0 alone in an otherwise erased flash")
        tr = m.line()
        link = hmflash.Link(tr)
        k, text = link.wait_text([b"[fw] flasher waiting"], 30.0)
        info = link.hello()
        tr.close()
        check(k == 0 and info["reason"] == 2 and info["image"] == 1 and info["wdt"] == 0,
              "with no system image the board waits in its flasher and says so in text every few seconds (hello: %s; %s)"
              % (hmflash.WHY[info["reason"]], info["note"]))
        t0 = time.monotonic()
        res = run_update(m, A, "full install")
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro " + VERSION) and not res["trial"],
              "full install into the empty area: %s pages sent, trial start, confirmed, restarted by the watchdog, at its prompt: %s (%.0f s)"
              % (res.get("written") if isinstance(res, dict) else "?", res.get("version") if isinstance(res, dict) else res, time.monotonic() - t0))
        flash_is(m, A, hmflash.CONFIRMED, "after the install")
        check(m.num("sysbus.wdt Starts") == 1 and m.num("sysbus.wdt Bites") == 1 and m.cmd("sysbus.wdt Running") == "False",
              "the trial's watchdog was started once, reset the board once after the confirmation, and is off now")
        clean(m, "full install")
        check(m.crc(A.base, A.s0_size) == s0crc, "stage-0 is bit for bit what it was")

        words0 = m.counters()["WordsWritten"]
        res = run_update(m, B, "update A -> B")
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.9") and 1 <= res["written"] <= 12
              and not res["trial"], "update A -> B from the shell prompt (hmflash typed `halt fwupdate`): %s pages written, B runs, confirmed: %s"
              % (res.get("written") if isinstance(res, dict) else "?", res.get("version") if isinstance(res, dict) else res))
        flash_is(m, B, hmflash.CONFIRMED, "after A -> B")
        c = m.counters()
        check(c["WordsWritten"] > words0 + 1000 and c["PagesErased"] >= 2,
              "the flash model saw those writes too (after resets: %d more words, %d erases)" % (c["WordsWritten"] - words0, c["PagesErased"]))
        check(m.num("sysbus.wdt Bites") == 2 and m.cmd("sysbus.wdt Running") == "False", "second trial, second watchdog restart, watchdog off")
        v = shell(m, "cat /proc/version", "Hamnix Micro 9.9")
        check(v is not None, "/proc/version of the running system is B's")

        before = m.counters()
        res = run_update(m, B, "the same image again")
        after = m.counters()
        check(isinstance(res, dict) and res["written"] == 0 and before == after and not res["trial"],
              "the same image again: every page skipped, not one word written, no erase; the board is back at B's prompt, confirmed")
        check(m.num("sysbus.wdt Bites") == 2, "... and without a trial (no watchdog)")

        res = run_update(m, A, "dry run", dry_run=True)
        after2 = m.counters()
        p = res.get("plan") if isinstance(res, dict) else None
        check(p is not None and after2 == after and 1 <= len(p["pages"]) <= 12 and p["head"] and len(p["blank"]) == 5,
              "--dry-run against A: reports %s differing pages plus the table's page, and B's 5 marked pages behind A's end to erase; writes nothing"
              % (len(p["pages"]) if p else "?"))
        flash_is(m, B, hmflash.CONFIRMED, "after the dry run")
        check(prompt(m), "... and the board is at its prompt again")

        # the program itself, as a person would start it
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", "hmflash.py"), "--tcp", "127.0.0.1:%d" % m.uport, "--dry-run",
                            os.path.join(BUILD, "hmicro.uf2")], capture_output=True, text=True, timeout=300)
        check(r.returncode == 0 and "differs: 0x" in r.stdout and "the board is starting its system again" in r.stdout and m.counters() == after,
              "tools/hmflash.py --tcp HOST:PORT --dry-run hmicro.uf2 as a command: status 0, the differing pages listed, nothing written")
        check(prompt(m), "... prompt")

        t = shell(m, "halt fwconfirm", "this image is confirmed already")
        check(t is not None and prompt(m), "`halt fwconfirm` outside a trial: says so, restarts at once, prompt")
        check(m.counters() == after, "... without writing")

        # hmterm's shared-line mode, then hmflash on the same line
        tr = m.line()
        mux = hmterm.Mux(tr)
        mux.attach()
        ok = mux.up
        tr.close()
        res = run_update(m, A, "from the shared-line mode", trial=False)
        check(ok and isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro " + VERSION),
              "the console left in hmterm's shared mode: hmflash gets the plain console back and installs A (--no-trial)")
        flash_is(m, A, hmflash.CONFIRMED, "after B -> A without a trial")
        check(m.num("sysbus.wdt Starts") == 2, "... and no watchdog was started for it")
        clean(m, "group install")
        check(m.crc(A.base, A.s0_size) == s0crc, "stage-0 is bit for bit what it was after four updates")
    finally:
        m.close()


def group_refuse(A, B):
    m = Machine(OUT, "refuse", os.path.join(BUILD, "hmicro.bin"))
    try:
        check(prompt(m), "the built image starts through stage-0 (confirmed as built: no trial)")
        whole = m.crc(0, 0x100000)
        tr = m.line()
        link = hmflash.Link(tr)
        info, typed = hmflash.find_device(link, quiet)
        data = bytes(range(256)) * 16
        bad = [0, 0x1000, 0x25000, 0xEA000, 0xEB000, 0xF3000, 0xF4000, 0xFE000, 0xFF000, 0x100000, 0x10001000, 0x20000000, 0xFFFFF000, 0x28800, 0x28001,
               0xAD800, 0xE9FFC]
        st = []
        for a in bad:
            st.append(link.request(hmflash.PAGE_CMD, a, data)[0])
            st.append(link.request(hmflash.ERASE, a)[0])
        check(all(s == hmflash.E_RANGE for s in st), "PAGE and ERASE for %d addresses outside the area (MBR, SoftDevice, the Arduino data area at the bound 0xEA000, bootloader, "
              "settings, UICR, RAM, unaligned): all refused with 'range'" % len(bad))
        st = [link.request(hmflash.PAGE_CMD, a, data)[0] for a in (0x26000, 0x27000)] + [link.request(hmflash.ERASE, a)[0] for a in (0x26000, 0x27000)]
        check(all(s == hmflash.E_RANGE for s in st), "stage-0's two pages without the unlock: refused")
        check(link.request(hmflash.UNLOCK, 0x12345678)[0] == hmflash.E_KEY and link.request(hmflash.PAGE_CMD, 0x26000, data)[0] == hmflash.E_RANGE,
              "a wrong unlock key: refused, and stage-0 stays locked")
        check(link.request(hmflash.CRCS, 0xEA000, struct.pack("<I", 1))[0] == hmflash.E_RANGE
              and link.request(hmflash.CRCS, 0xE9000, struct.pack("<I", 2))[0] == hmflash.E_RANGE
              and link.request(hmflash.READ, 0xEA000, struct.pack("<I", 4))[0] == hmflash.E_RANGE
              and link.request(hmflash.CRCS, 0x25000, struct.pack("<I", 1))[0] == hmflash.E_RANGE, "page CRCs outside the area: refused")
        st = [link.request(hmflash.PAGE_CMD, 0x60000, data)[0], link.request(hmflash.ERASE, 0x60000)[0], link.request(hmflash.PAGE_CMD, 0xAC000, data)[0]]
        check(all(s == hmflash.E_ORDER for s in st), "pages of the image while its table is valid: refused with 'order' (the table must go first)")
        st = [link.request(hmflash.PAGE_CMD, 0xAE000, data)[0], link.request(hmflash.ERASE, 0xB0000)[0], link.request(hmflash.PAGE_CMD, 0xE9000, data)[0]]
        check(all(s == hmflash.E_ORDER for s in st), "pages of the overflow part while its header is valid: refused with 'order' (the header must go first)")
        check(link.request(hmflash.PAGE_CMD, 0x60000, data[:100])[0] == hmflash.E_CMD and link.request(99, 0)[0] == hmflash.E_CMD,
              "a short page and an unknown command: refused")
        check(link.request(hmflash.BOOT, 0x12345678)[0] == hmflash.E_IMAGE, "BOOT with another CRC than the image's: refused")
        c = m.counters()
        check(c["WordsWritten"] == 0 and c["PagesErased"] == 0 and m.crc(0, 0x100000) == whole,
              "after all of that: no word written, no page erased, the whole 1 MB of flash bit for bit unchanged")
        link.boot(A.crc)
        tr.close()
        check(prompt(m), "BOOT with the right CRC: the old system starts again")
        clean(m, "group refuse")
    finally:
        m.close()


class Died(Exception):
    pass


def group_trouble(A, B):
    m = Machine(OUT, "trouble", os.path.join(BUILD, "hmicro.bin"))
    try:
        check(prompt(m), "the built image at its prompt")
        s0crc = m.crc(A.base, A.s0_size)
        C = variant(A, "C", b"9.1", gap_pages=5)    # more than the 4 the host dies after
        D = variant(A, "D", b"9.2", gap_pages=4)

        # the host dies in the middle of a frame
        tr = m.line()
        link_box = []

        def die(done, total, what, addr, how):
            if done == 4:
                f = hmflash.frame(hmflash.PAGE_CMD, 77, addr + 0x1000, C.page(addr + 0x1000))
                tr.write(f[:1500])
                raise Died()
        try:
            hmflash.update(tr, C, trial=False, say=quiet, progress=die)
            check(False, "the host was to die")
        except Died:
            pass
        tr.close()
        tr = m.line()
        link = hmflash.Link(tr)
        time.sleep(0.5)
        info = link.hello()
        tr.close()
        check(info["image"] != 0 and info["reason"] == 1, "host gone after 4 pages and half a frame: the board is in its flasher, no valid image (%s)"
              % hmflash.BAD[info["image"]])
        k, info = reset_and_see(m, "sysbus.nvmc PowerCut")
        check(k == 0 and info["reason"] == 2, "... a power cycle in that state ends in the flasher again, not in half an image")
        res = run_update(m, C, "resume", trial=False)
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.1") and res["written"] < 12,
              "another hmflash carries on (%s pages left to write) and C runs" % (res.get("written") if isinstance(res, dict) else "?"))
        flash_is(m, C, hmflash.CONFIRMED, "after the resumed update")
        clean(m, "host died and resumed", cuts=1)

        # a page damaged on the line, and half a frame
        tr = m.line()
        seen = [0, 0]

        def damage(f):
            if len(f) > 4000:
                seen[0] += 1
                if seen[0] == 2:
                    seen[1] += 1
                    return f[:2000] + bytes((f[2000] ^ 0x40,)) + f[2001:]
                if seen[0] == 4:
                    seen[1] += 1
                    return f[:3000]
            return f
        orig = hmflash.Link.__init__

        def patched(self, tr_, note=None):
            orig(self, tr_, note)
            self.tx_filter = damage
        hmflash.Link.__init__ = patched
        try:
            res = hmflash.update(tr, D, trial=False, say=quiet)
        except hmflash.FlashError as e:
            res = e
        hmflash.Link.__init__ = orig
        tr.close()
        check(isinstance(res, dict) and seen[1] == 2 and res["retries"] >= 2 and (res.get("version") or "").startswith("Hamnix Micro 9.2"),
              "one page frame with a flipped bit and one cut short on the line: the flasher acts on neither, hmflash sends them again "
              "(%s repeats), D runs" % (res["retries"] if isinstance(res, dict) else res))
        flash_is(m, D, hmflash.CONFIRMED, "after the damaged transfer")
        clean(m, "damaged frames", cuts=1)

        # power cuts
        cuts = 1
        seq = [("in the erase of the table's page (the first erase)", "CutAfterErases 1", C),
               ("in the erase of a later page", "CutAfterErases 3", D),
               ("in the middle of writing a page (word 700)", "CutAfterWrites 700", C),
               ("in the middle of the second page written (word 1500)", "CutAfterWrites 1500", D)]
        for what, arm, img in seq:
            tr = m.line()
            link = hmflash.Link(tr)
            info, typed = hmflash.find_device(link, quiet)
            m.cmd("sysbus.nvmc " + arm)
            tr.close()
            res = run_update(m, img, what, trial=False)
            cuts += 1
            ok = isinstance(res, dict) and m.num("sysbus.nvmc PowerCuts") == cuts
            check(ok and res["retries"] >= 1 and (res.get("version") or "").startswith(img.name == "C" and "Hamnix Micro 9.1" or "Hamnix Micro 9.2"),
                  "power cut %s: the board comes back in its flasher, hmflash repeats the request and finishes; %s runs"
                  % (what, img.name))
            flash_is(m, img, hmflash.CONFIRMED, "after the cut " + what)

        # ... in the table's page: armed when only that page is left
        tr = m.line()
        state = {}

        def arm_last(done, total, what, addr, how):
            if done == total - 1:
                m.cmd("sysbus.nvmc CutAfterWrites 60")
                state["armed"] = True
        try:
            res = hmflash.update(tr, C, trial=False, say=quiet, progress=arm_last)
        except hmflash.FlashError as e:
            res = e
        tr.close()
        cuts += 1
        check(state.get("armed") and isinstance(res, dict) and m.num("sysbus.nvmc PowerCuts") == cuts and (res.get("version") or "").startswith("Hamnix Micro 9.1"),
              "power cut after 60 words of the table's page (its magic word is written last): flasher, repeated, C runs")
        flash_is(m, C, hmflash.CONFIRMED, "after the cut in the table's page")

        # ... at the word that marks a fresh image as tried (stage-0's own write)
        tr = m.line()

        def arm_mark(done, total, what, addr, how):
            if done == total:
                m.cmd("sysbus.nvmc CutAfterWrites 1")
        try:
            res = hmflash.update(tr, D, say=quiet, progress=arm_mark)
        except hmflash.FlashError as e:
            res = e
        tr.close()
        cuts += 1
        check(isinstance(res, dict) and m.num("sysbus.nvmc PowerCuts") == cuts and (res.get("version") or "").startswith("Hamnix Micro 9.2") and not res["trial"],
              "power cut in stage-0's write of the 'tried' mark: the image is still fresh at the next start, the trial runs, D is confirmed")
        flash_is(m, D, hmflash.CONFIRMED, "after the cut at the mark")

        # ... during the trial, before the confirmation
        res = run_update(m, C, "trial without confirmation", confirm=False)
        check(isinstance(res, dict) and res["trial"], "C installed and left on trial")
        t = shell(m, "cat /proc/version", "Hamnix Micro 9.1")
        k, info = reset_and_see(m, "sysbus.nvmc PowerCut")
        cuts += 1
        check(t is not None and k == 0 and info["reason"] == 3 and info["image"] == 0 and info["state"] == hmflash.TRYING and info["wdt"] == 0,
              "power cut during the trial: the board is in its flasher (%s); the image is intact but was not confirmed" % hmflash.WHY[info["reason"]])
        res = run_update(m, C, "after the cut in the trial")
        check(isinstance(res, dict) and res["written"] == 1 and not res["trial"] and (res.get("version") or "").startswith("Hamnix Micro 9.1"),
              "hmflash again: only the table's page is rewritten, a new trial, confirmed")
        flash_is(m, C, hmflash.CONFIRMED, "after the repeated trial")

        # ... in the write of the 'confirmed' word
        res = run_update(m, D, "trial without confirmation", confirm=False)
        m.cmd("sysbus.nvmc CutAfterWrites 1")
        t = shell(m, "halt fwconfirm", "[fw] Hamnix Micro stage-0 flasher: the new image was started once", timeout=30.0)
        cuts += 1
        tr = m.line()
        link = hmflash.Link(tr)
        info = link.hello()
        tr.close()
        check(isinstance(res, dict) and res["trial"] and m.num("sysbus.nvmc PowerCuts") == cuts and t is not None and "confirm:" not in t and info["reason"] == 3
              and info["state"] == hmflash.TRYING and info["image"] == 0,
              "power cut in the write of the 'confirmed' word: the image is still 'tried': flasher, not a half-confirmed system")
        res = run_update(m, D, "after the cut at the confirmation")
        check(isinstance(res, dict) and not res["trial"] and (res.get("version") or "").startswith("Hamnix Micro 9.2"), "hmflash again: a new trial, D confirmed")
        flash_is(m, D, hmflash.CONFIRMED, "after the cut at the confirmation")
        res = run_update(m, C, "back to C", trial=False)

        # ... before anything was written
        tr = m.line()
        link = hmflash.Link(tr)
        info, typed = hmflash.find_device(link, quiet)
        link.crcs(info["app"], 16)
        tr.close()
        m.cmd("sysbus.nvmc PowerCut")
        cuts += 1
        check(prompt(m) and shell(m, "cat /proc/version", "Hamnix Micro 9.1") is not None,
              "power cut in the flasher before anything was erased: the old system starts")
        clean(m, "group trouble", cuts=cuts)
        check(m.crc(A.base, A.s0_size) == s0crc, "stage-0 is bit for bit what it was after %d power cuts" % cuts)
    finally:
        m.close()


def group_badimage(A, B):
    m = Machine(OUT, "badimage", os.path.join(BUILD, "hmicro.bin"))
    try:
        check(prompt(m), "the built image at its prompt")
        s0crc = m.crc(A.base, A.s0_size)
        H = variant(A, "H", b"6.6", hang=True)
        t0 = time.monotonic()
        res = run_update(m, H, "an image that hangs", expect_ok=False)
        check(isinstance(res, hmflash.FlashError) and res.status == 3 and "back in its flasher" in str(res),
              "an image whose reset handler is a loop: hmflash reports failure with status 3 after %.0f s (%s)" % (time.monotonic() - t0, res))
        check(m.num("sysbus.wdt Bites") == 1 and m.cmd("sysbus.wdt Running") == "False", "the trial's watchdog reset the board")
        tr = m.line()
        link = hmflash.Link(tr)
        info = link.hello()
        tr.close()
        check(info["reason"] == 3 and info["image"] == 0 and info["state"] == hmflash.TRYING,
              "the board is in its flasher: %s (the image's CRC is right; it is not started a second time)" % hmflash.WHY[info["reason"]])
        k, info = reset_and_see(m, "machine Reset", "start")
        check(k == 0 and info["reason"] == 3, "... also after another reset")
        res = run_update(m, B, "a good image after the bad one")
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.9") and not res["trial"],
              "a good image installed from there: trial, confirmed, B runs")
        flash_is(m, B, hmflash.CONFIRMED, "after the recovery")
        check(m.crc(A.base, A.s0_size) == s0crc, "stage-0 is bit for bit what it was")
        clean(m, "bad image and recovery")

        # an image that resets itself at once: the watchdog runs on through
        # the soft reset, and the flasher has to live with it
        R = variant(A, "R", b"6.7", reset_loop=True)
        bites = m.num("sysbus.wdt Bites")
        starts = m.num("sysbus.wdt Starts")
        t0 = time.monotonic()
        res = run_update(m, R, "an image that resets itself", expect_ok=False)
        check(isinstance(res, hmflash.FlashError) and res.status == 3 and time.monotonic() - t0 < 14 and m.cmd("sysbus.wdt Running") == "True"
              and m.num("sysbus.wdt Bites") == bites,
              "an image whose reset handler is a soft reset: back in the flasher at once (%.0f s), status 3; the trial's watchdog is still running"
              % (time.monotonic() - t0))
        v0 = virtual_seconds(m)
        tr = m.line()
        link = hmflash.Link(tr)
        info = link.hello()
        while virtual_seconds(m) < v0 + 25:
            time.sleep(1)
        info2 = link.hello()
        tr.close()
        check(info["wdt"] == 1 and info["reason"] == 3 and info2["wdt"] == 1 and m.num("sysbus.wdt Bites") == bites and m.num("sysbus.wdt Feeds") > 10,
              "the flasher feeds it: 25 s (emulated) later it still runs, has not struck, and the flasher answers (%d feeds)" % m.num("sysbus.wdt Feeds"))
        res = run_update(m, B, "a good image with the watchdog already running")
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.9") and not res["trial"]
              and m.num("sysbus.wdt Starts") == starts + 1 and m.num("sysbus.wdt Bites") == bites + 1 and m.cmd("sysbus.wdt Running") == "False",
              "a good image installed with that watchdog running: trial, confirmed, the same watchdog ends the trial, and is off afterwards")
        flash_is(m, B, hmflash.CONFIRMED, "after the second recovery")
        clean(m, "reset loop and recovery")

        # stage-0 itself, on request only
        S = variant(B, "S", s0_spare=0x600DF00D)
        want = zlib.crc32(bytes(S.data[:S.s0_size]))
        res = run_update(m, S, "an image with another stage-0, without the option", trial=False)
        check(isinstance(res, dict) and res["written"] == 0 and m.crc(A.base, A.s0_size) == s0crc and len(res["plan"]["stage0"]) == 1,
              "a file whose stage-0 differs: reported, NOT written without --update-stage0")
        res = run_update(m, S, "stage-0 update", trial=False, stage0=True)
        check(isinstance(res, dict) and res["written"] == 1 and m.crc(A.base, A.s0_size) == want and want != s0crc,
              "with --update-stage0: the differing stage-0 page is written (unlock, erase, write) and the board starts through the new stage-0")
        check(prompt(m), "... prompt")
        c = m.counters()
        check(c["OutOfRange"] == 0 and c["WritesRefused"] == 0 and c["Busy"] == 0, "nothing outside the area, even then")
    finally:
        m.close()


# ---------------------------------------------------------------------------
# The overflow part (docs/update.md, "The overflow part").
def ovf_is(m, ovf, what):
    """Flash from 0xAD000 holds exactly `ovf` (None: nothing), erased behind it up to 0xEA000."""
    if ovf is None:
        ok = m.crc(hmflash.OVF_START, hmflash.WRITE_END - hmflash.OVF_START) == zlib.crc32(b"\xff" * (hmflash.WRITE_END - hmflash.OVF_START))
        return check(ok, "%s: the overflow area 0xAD000..0xEA000 is erased" % what)
    end = (ovf.end() + 0xFFF) & ~0xFFF
    ok = m.crc(hmflash.OVF_START, len(ovf.data)) == zlib.crc32(bytes(ovf.data))
    ok2 = m.crc(end, hmflash.WRITE_END - end) == zlib.crc32(b"\xff" * (hmflash.WRITE_END - end))
    return check(ok and ok2, "%s: flash holds exactly that overflow part (0x%x..0x%x) and nothing behind it" % (what, hmflash.OVF_START, ovf.end()))


def proc_overflow(m):
    tr = m.line()
    try:
        link = hmflash.Link(tr)
        link.drain(0.3)
        del link.text[:]
        tr.write(b"cat /proc/overflow\r")
        k, t = link.wait_text([b"used: "], 30.0)
        k2, t2 = link.wait_text([b"\n"], 5.0)
        if k != 0:
            return {}
        t = (t + t2).decode("ascii", "replace")
    finally:
        tr.close()
    d = {}
    for line in t.replace("\r", "").split("\n"):
        if ": " in line and not line.startswith("hamsh"):
            k, v = line.split(": ", 1)
            d[k.strip()] = v.strip()
    return d


def moved_program(m):
    """'ran' when /bin/seq (a program of the overflow part) runs, 'absent'
    when the shell does not find it, else what came."""
    tr = m.line()
    try:
        link = hmflash.Link(tr)
        link.drain(0.3)
        del link.text[:]
        tr.write(b"seq 7 9\r")
        k, text = link.wait_text([b"8\r\n9", b"command not found: seq"], 30.0)
        return "ran" if k == 0 else "absent" if k == 1 else text[-200:]
    finally:
        tr.close()


def raw_overflow(m, ovf):
    """Writes `ovf` (an Overflow, possibly patched without its CRC fixed)
    with the protocol directly, past hmflash.update's checks, and restarts
    the system."""
    tr = m.line()
    try:
        link = hmflash.Link(tr)
        info, typed = hmflash.find_device(link, quiet)
        dev = link.crcs(info["app"], (hmflash.WRITE_END - info["app"]) // hmflash.PAGE)
        op = hmflash.plan_overflow(ovf, info, dev)
        hmflash.install(link, None, info, None, quiet, False, None, ovf, op)
        link.boot(info["crc"])
    finally:
        tr.close()
    return prompt(m)


def patched_program(ovf, name, fill):
    """A copy of `ovf` whose program `name` has its code segment overwritten
    with `fill` (2 bytes), the CRC made right again: a part that passes
    every check and holds a broken program."""
    o = hmflash.Overflow(ovf.data, ovf.name + "-bad")
    for i in range(o.count):
        na, da, sz, _ = struct.unpack_from("<4I", o.data, o.table + 16 * i)
        nm = bytes(o.data[na - hmflash.OVF_START:o.data.index(b"\0", na - hmflash.OVF_START)]).decode()
        if nm != name:
            continue
        e = da - hmflash.OVF_START
        phoff, = struct.unpack_from("<I", o.data, e + 28)
        phnum, = struct.unpack_from("<H", o.data, e + 44)
        for k in range(phnum):
            ptype, poff, _, _, pfs = struct.unpack_from("<5I", o.data, e + phoff + 32 * k)
            if ptype == 1:
                o.data[e + poff:e + poff + pfs] = fill * (pfs // 2) + fill[:pfs % 2]
                break
    o.fix_crc()
    return o


def group_overflow(A, B):
    O = hmflash.load_overflow(os.path.join(BUILD, "hmicro-overflow.bin"))
    OB = O.for_base(B.crc, B.length, "OB")
    m = Machine(OUT, "overflow", os.path.join(BUILD, "hmicro.bin"), "none")
    try:
        s0crc = m.crc(A.base, A.s0_size)
        check(prompt(m), "the base image alone (the overflow area erased, as after a first UF2 copy) starts and reaches its prompt")
        po = proc_overflow(m)
        check(po.get("state") == "none" and po.get("used") == "0" and po.get("base_programs") == "13" and moved_program(m) == "absent",
              "/proc/overflow: state none (%s); /bin has the base's 13 programs (exportfs among them since 2026-12-03, import, cpu, usb and netd since 2026-12-04), and seq (a program of the overflow part) is not found"
              % po.get("reason"))
        t = shell(m, "ls /bin", "kill")
        check(t is not None and shell(m, "cat /proc/version", "Hamnix Micro " + VERSION) is not None,
              "... the base system alone is usable: ls, cat, the shell")

        # both parts, from the shell, with the trial
        res = run_update(m, B, "base and overflow", overflow=OB)
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.9") and not res["trial"]
              and res["overflow"] == ("ok", OB.crc) and res["plan"]["head"] and res["oplan"]["head"],
              "base B and its overflow part in one run: the part first, then the base; trial, confirmed; the system reports the part taken (%s)"
              % (str(res.get("overflow")) if isinstance(res, dict) else res))
        flash_is(m, B, hmflash.CONFIRMED, "after base + overflow")
        ovf_is(m, OB, "after base + overflow")
        po = proc_overflow(m)
        check(po.get("state") == "ok" and po.get("crc") == "%08x" % OB.crc and po.get("base_crc") == "%08x" % B.crc and po.get("programs") == str(O.count)
              and moved_program(m) == "ran",
              "/proc/overflow: ok, CRC %08x, for base %08x, %s programs; seq runs (in place, from 0xAD000 on)" % (OB.crc, B.crc, po.get("programs")))
        check(m.num("sysbus.wdt Bites") == 1, "... one trial, one watchdog restart")
        clean(m, "base + overflow")

        # the same again: nothing
        before = m.counters()
        res = run_update(m, B, "both again", overflow=OB)
        check(isinstance(res, dict) and res["written"] == 0 and m.counters() == before and not res["trial"] and res["overflow"] == ("ok", OB.crc),
              "both parts again: nothing written, no trial")

        # a base-only update to another base (as a UF2 copy would do): the
        # part in flash belongs to B and is ignored
        C = variant(A, "C", b"9.1", gap_pages=3)
        res = run_update(m, C, "base only, C")
        po = proc_overflow(m)
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.1") and res["overflow"][0] == "ignored"
              and po.get("state") == "ignored" and po.get("reason") == "built for another base image" and po.get("base_crc") == "%08x" % B.crc
              and po.get("this_base_crc") == "%08x" % C.crc and moved_program(m) == "absent",
              "base C alone over B + B's part: C runs; the part is ignored, /proc/overflow says why (built for base %s, this base %s); seq is not found"
              % (po.get("base_crc"), po.get("this_base_crc")))
        ovf_is(m, OB, "the base-only update left the overflow area alone")
        check(prompt(m), "... and the base system is at its prompt")

        # the matching part alone: a trial of the base it belongs to
        OC = O.for_base(C.crc, C.length, "OC")
        bites = m.num("sysbus.wdt Bites")
        res = run_update(m, None, "overflow alone", overflow=OC)
        check(isinstance(res, dict) and res["overflow"] == ("ok", OC.crc) and not res["trial"] and m.num("sysbus.wdt Bites") == bites + 1
              and moved_program(m) == "ran",
              "C's overflow part alone: written, the base's table page read back and rewritten fresh, trial, confirmed; seq runs (%s pages)"
              % (res.get("written") if isinstance(res, dict) else res))
        flash_is(m, C, hmflash.CONFIRMED, "after the overflow alone")
        ovf_is(m, OC, "after the overflow alone")
        res = run_update(m, None, "an overflow of another build alone", expect_ok=False, overflow=OB)
        check(isinstance(res, hmflash.FlashError) and res.status == 1 and prompt(m), "B's part alone on C: refused before anything is written; C runs on")

        # a mismatched part written past hmflash's checks: ignored, base fine
        check(raw_overflow(m, OB), "B's part written into the area by the protocol directly")
        po = proc_overflow(m)
        check(po.get("state") == "ignored" and po.get("reason") == "built for another base image" and moved_program(m) == "absent",
              "... C ignores it (/proc/overflow: %s) and runs without it" % po.get("reason"))
        # a damaged one: the right base, a wrong CRC
        Obad = O.for_base(C.crc, C.length, "Obad")
        Obad.data[len(Obad.data) // 2] ^= 0x10
        check(raw_overflow(m, Obad), "C's part with one flipped bit (its CRC no longer right) written the same way")
        po = proc_overflow(m)
        check(po.get("state") == "ignored" and po.get("reason", "").startswith("CRC mismatch") and po.get("crc_found") != po.get("crc") and moved_program(m) == "absent",
              "... ignored: %s" % po.get("reason"))

        # erase it
        res = run_update(m, None, "erase the overflow", erase_overflow=True)
        po = proc_overflow(m)
        check(isinstance(res, dict) and res["overflow"][0] == "none" and po.get("state") == "none" and moved_program(m) == "absent",
              "hmflash --erase-overflow: the area erased, the system reports none, the base runs")
        ovf_is(m, None, "after the erase")
        flash_is(m, C, hmflash.CONFIRMED, "after the erase")

        # power cuts while the part is written: the base starts, the part is ignored
        nw = lambda pg: sum(1 for k in range(0, hmflash.PAGE, 4) if pg[k:k + 4] != b"\xff" * 4)
        body = sum(nw(OC.page(a)) for a in range(hmflash.OVF_START + hmflash.PAGE, OC.end(), hmflash.PAGE))
        hdr = nw(OC.page(hmflash.OVF_START))
        cuts = 0
        for what, arm, pre in (("in the middle of the part (word 3000)", "CutAfterWrites 3000", None),
                               ("in its last page", "CutAfterWrites %d" % (body - 20), None),
                               ("in the header's page, at its magic word (written last)", "CutAfterWrites %d" % (body + hdr), None),
                               ("in the erase of the header's page", "CutAfterErases 1", OB)):
            if pre is not None:
                raw_overflow(m, pre)
            else:
                run_update(m, None, "erase", erase_overflow=True)
            tr = m.line()
            link = hmflash.Link(tr)
            hmflash.find_device(link, quiet)
            m.cmd("sysbus.nvmc " + arm)
            tr.close()
            res = run_update(m, None, "overflow, cut " + what, expect_ok=False, overflow=OC)
            cuts += 1
            ok = isinstance(res, hmflash.FlashError) and m.num("sysbus.nvmc PowerCuts") == cuts
            up = prompt(m)
            po = proc_overflow(m)
            check(ok and up and po.get("state") in ("none", "ignored") and moved_program(m) == "absent",
                  "power cut %s: the board starts the base system by itself (no host), which ignores the part: %s (%s)"
                  % (what, po.get("state"), po.get("reason")))
            flash_is(m, C, hmflash.CONFIRMED, "the base after the cut " + what)
        res = run_update(m, None, "after the cuts", overflow=OC)
        check(isinstance(res, dict) and res["overflow"] == ("ok", OC.crc) and moved_program(m) == "ran", "hmflash again after the cuts: the part complete, taken")
        ovf_is(m, OC, "after the cuts")
        clean(m, "overflow cuts", cuts=cuts)

        # a part that passes every check and holds a broken program: the
        # trial still ends in a working, confirmed system
        D = variant(A, "D", b"9.2", gap_pages=2)
        OD = patched_program(O.for_base(D.crc, D.length), "seq", b"\xde\xde")
        res = run_update(m, D, "base + a part with a broken program", overflow=OD)
        check(isinstance(res, dict) and (res.get("version") or "").startswith("Hamnix Micro 9.2") and not res["trial"] and res["overflow"] == ("ok", OD.crc),
              "base D with a part whose seq is all undefined instructions: trial, confirmed (the shell is in the base)")
        r = moved_program(m)
        check(r != "ran" and shell(m, "cat /proc/version", "Hamnix Micro 9.2") is not None and prompt(m),
              "running that seq faults the program, not the system: the shell and cat go on")
        res = run_update(m, None, "the good part for D", overflow=O.for_base(D.crc, D.length))
        check(isinstance(res, dict) and moved_program(m) == "ran", "the good part installed over it, seq runs")
        check(m.crc(A.base, A.s0_size) == s0crc and m.crc(hmflash.WRITE_END, 0x100000 - hmflash.WRITE_END) == zlib.crc32(b"\xff" * (0x100000 - hmflash.WRITE_END)),
              "stage-0 bit for bit as it was; nothing from 0xEA000 on was ever written (still erased)")
        clean(m, "group overflow", cuts=cuts)
    finally:
        m.close()


def main():
    global BUILD, OUT
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    BUILD, OUT = sys.argv[1], sys.argv[2]
    os.makedirs(OUT, exist_ok=True)
    if not os.access(RENODE, os.X_OK):
        print("[fwupdate] SKIP: no Renode at %s (set RENODE=)" % RENODE)
        sys.exit(77)
    A = hmflash.load_image(os.path.join(BUILD, "hmicro.bin"))
    A.name = "A"
    global VERSION
    VERSION = re.search(rb"Hamnix Micro (\d+\.\d+) \(", bytes(A.data)).group(1).decode()
    for ext in ("hex", "uf2"):
        X = hmflash.load_image(os.path.join(BUILD, "hmicro." + ext))
        check(X.base == A.base and X.data == A.data, "hmicro.%s holds the same bytes at the same addresses as hmicro.bin" % ext)
    B = variant(A, "B", b"9.9", gap_pages=5)
    groups = {"install": group_install, "refuse": group_refuse, "trouble": group_trouble, "badimage": group_badimage, "overflow": group_overflow}
    for g in (sys.argv[3:] or list(groups)):
        t0 = time.monotonic()
        try:
            groups[g](A, B)
        except (hmflash.FlashError, hm9p.P9Error, OSError) as e:
            check(False, "group %s stopped: %s: %s" % (g, type(e).__name__, e))
        print("[fwupdate] group %s: %.0f s" % (g, time.monotonic() - t0), flush=True)
    print("[fwupdate] %d checks, %d failures" % (checks, fails))
    sys.exit(min(fails, 100))


if __name__ == "__main__":
    main()
