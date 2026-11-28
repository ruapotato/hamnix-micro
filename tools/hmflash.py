#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hmflash.py -- install a Hamnix Micro system image over the console line
of a board that has a stage-0 (the Feather nRF52840; docs/update.md), and
restart the board into it.  Nobody has to press a button.  Python standard
library only.

    hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2
    hmflash.py --tty /dev/ttyUSB0 --dry-run build/feather-nrf52840/hmicro.hex

IMAGE is the build's hmicro.uf2, hmicro.hex (both carry their addresses) or
hmicro.bin (accepted because it begins with stage-0, whose table says
where it belongs).  All three hold stage-0 and the system image; only the
system image is installed unless --update-stage0 is given.

What it does:
  1. finds out where the board is: at a shell prompt (then it types
     `halt fwupdate`), or in the flasher already (after an interrupted
     update, a failed trial, or with nothing bootable in flash);
  2. asks the flasher for the CRC of every page and sends only the pages
     that differ: first the page with the image's table is erased (from
     then on a reset stays in the flasher), then the other pages, last the
     table's page; every page is checked by the flasher against the CRC it
     came with and read back from flash after writing;
  3. tells the flasher to check the whole image and reset;
  4. waits for the new system's prompt, checks that the image CRC it
     reports is the file's, and types `halt fwconfirm`: the new system was
     started ON TRIAL, and without this confirmation the next reset (the
     trial's watchdog, 15 s) would end in the flasher again;
  5. waits for the restart that ends the trial, and for the prompt.
Run it again after anything went wrong: it carries on where the flash is.

--tty DEV [--baud N]    a serial port (115200)
--tcp HOST:PORT         a TCP socket that carries the line (an emulator)
--cmd 'PROG ARGS'       start PROG and use its stdin/stdout as the line
--dry-run               report which pages differ, write nothing, and let
                        the board start its system again
--no-trial              install the image as confirmed: no trial start, no
                        watchdog, no confirmation (and no way back if it
                        does not start, short of running this again)
--no-confirm            stop after the new system's first prompt and leave
                        it on trial (for tests)
--no-wait               stop after the flasher has accepted the image and
                        reset (do not wait for the system)
--update-stage0         also write stage-0 where it differs.  NOT SAFE
                        AGAINST A POWER CUT: a cut in those seconds leaves
                        a board that needs the bootloader's drive
--quiet                 only problems and the result

Exit status: 0 the board runs the image (or, for --dry-run, was read);
1 a problem with the arguments or the file; 2 the board did not answer;
3 the update or the trial failed (the board is in its flasher, or still
runs its old system: the message says which).

As a module: load_image(path) -> Image; Link(transport) speaks the
protocol (hello, crcs, page, erase, boot, unlock); tests/nrf52/fwhost/ and
tests/nrf52/fwupdate_test.py use both.
"""
import os
import re
import struct
import sys
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hm9p    # noqa: E402  (the transports: a tty, a TCP socket, a command)

# boot/nrf52/fwimage.h
PAGE = 4096
S0_OFF, S0_MAGIC = 0x40, 0x30534D48
HDR_OFF, HDR_MAGIC, HDR_VERSION = 0x100, 0x57464D48, 1
W_LEN, W_CRC, W_TRIED, W_CONFIRMED = 2, 3, 4, 5
FRESH, TRYING, CONFIRMED = 0xFFFFFFFF, 0xFFFF0000, 0       # an image's state, as HELLO reports it
STATE_WORDS = {FRESH: (0xFFFFFFFF, 0xFFFFFFFF), TRYING: (0, 0xFFFFFFFF), CONFIRMED: (0, 0)}    # (tried, confirmed) in the table
PROTO = 1
SYNC_HOST, SYNC_DEV = b"\xa5HF\x5a", b"\xa5hf\x5a"
MAX_PAYLOAD = 4096
HELLO, CRCS, PAGE_CMD, ERASE, BOOT, UNLOCK = 1, 2, 3, 4, 5, 6
MAX_CRCS = 256
UNLOCK_KEY = 0x53304B59
OK, E_CRC, E_CMD, E_RANGE, E_ORDER, E_ERASE, E_VERIFY, E_NVMC, E_IMAGE, E_KEY = range(10)
ERRORS = {E_CRC: "the frame arrived damaged", E_CMD: "command not understood", E_RANGE: "address outside what the flasher may touch",
          E_ORDER: "the image's table must be erased first", E_ERASE: "the page did not erase", E_VERIFY: "the page did not read back as sent",
          E_NVMC: "the flash controller did not become ready", E_IMAGE: "the image in flash does not pass its check", E_KEY: "wrong unlock key"}
DONE = {1: "same", 2: "written", 3: "erased"}
BAD = {0: "valid", 1: "no image table", 2: "bad length", 3: "CRC mismatch", 4: "bad vector table"}
WHY = {1: "the system asked for an update", 2: "no valid system image in flash", 3: "the image was started on trial and did not confirm",
       4: "the image could not be marked as tried"}
STATES = {FRESH: "fresh", TRYING: "tried, not confirmed", CONFIRMED: "confirmed"}
HI = ("proto", "s0ver", "page", "app", "main", "limit", "maxp", "reason", "image", "state", "len", "crc", "wdt", "unlocked", "rxerr", "spare")
PROMPT = b"hamsh$ "
FLASHER_TEXT = b"[fw] Hamnix Micro stage-0 flasher: "
BLANK_CRC = zlib.crc32(b"\xff" * PAGE)


class FlashError(Exception):
    def __init__(self, msg, status=3):
        Exception.__init__(self, msg)
        self.status = status


# ---- the image file ---------------------------------------------------------
def _read_hex(path):
    mem, base = {}, 0
    for n, line in enumerate(open(path), 1):
        line = line.strip()
        if not line:
            continue
        if line[0] != ":":
            raise FlashError("%s:%d: not an Intel HEX record" % (path, n), 1)
        rec = bytes.fromhex(line[1:])
        if sum(rec) & 0xFF or len(rec) != rec[0] + 5:
            raise FlashError("%s:%d: damaged record" % (path, n), 1)
        addr, typ, data = (rec[1] << 8) | rec[2], rec[3], rec[4:-1]
        if typ == 0:
            for i, b in enumerate(data):
                mem[base + addr + i] = b
        elif typ == 1:
            break
        elif typ == 2:
            base = int.from_bytes(data, "big") << 4
        elif typ == 4:
            base = int.from_bytes(data, "big") << 16
    return mem


def _read_uf2(path):
    d = open(path, "rb").read()
    if len(d) % 512 or not d:
        raise FlashError("%s: not a UF2 file (its size is not a multiple of 512)" % path, 1)
    mem = {}
    for i in range(0, len(d), 512):
        m0, m1, flags, addr, size, bno, nblk, fam = struct.unpack_from("<8I", d, i)
        if (m0, m1) != (0x0A324655, 0x9E5D5157) or struct.unpack_from("<I", d, i + 508)[0] != 0x0AB16F30 or size > 476:
            raise FlashError("%s: block %d is not a UF2 block" % (path, i // 512), 1)
        if flags & 1:
            continue                    # "not main flash"
        for j in range(size):
            mem[addr + j] = d[i + 32 + j]
    return mem


class Image:
    """The file: `base` (the application start), `data` (stage-0 and the
    system image, contiguous from base), and what the two tables say."""

    def __init__(self, base, data, name="image"):
        self.base, self.data, self.name = base, bytearray(data), name
        if len(data) < 0x80 or struct.unpack_from("<I", data, S0_OFF)[0] != S0_MAGIC:
            raise FlashError("%s: no stage-0 at its start (not a Hamnix Micro image with self-update)" % name, 1)
        w = struct.unpack_from("<10I", data, S0_OFF)
        self.s0_version, self.proto, self.s0_size, self.limit, self.wdt = w[1], w[2], w[7], w[8], w[9]
        self.main = base + self.s0_size
        h = self.main - base + HDR_OFF
        if len(data) < h + 32 or struct.unpack_from("<2I", data, h) != (HDR_MAGIC, HDR_VERSION):
            raise FlashError("%s: no system image table behind stage-0" % name, 1)
        self.length, self.crc, tried, confirmed = struct.unpack_from("<4I", data, h + 4 * W_LEN)
        self.state = CONFIRMED if confirmed == 0 else FRESH if (tried, confirmed) == STATE_WORDS[FRESH] else TRYING
        if self.main + self.length != base + len(data):
            raise FlashError("%s: the image table says %d bytes, the file holds %d" % (name, self.length, len(data) - self.s0_size), 1)
        if self.compute_crc() != self.crc:
            raise FlashError("%s: the image's CRC is wrong (the file is damaged, or was not made by the build)" % name, 1)
        if base % PAGE or self.s0_size % PAGE or base + len(data) > self.limit:
            raise FlashError("%s: bad layout" % name, 1)

    def compute_crc(self):
        m = self.data[self.s0_size:]
        at = HDR_OFF + 4 * W_CRC
        return zlib.crc32(bytes(m[at + 12:]), zlib.crc32(bytes(m[:at]))) & 0xFFFFFFFF

    def set_state(self, state):
        struct.pack_into("<2I", self.data, self.s0_size + HDR_OFF + 4 * W_TRIED, *STATE_WORDS[state])
        self.state = state

    def fix_crc(self):
        """After a test has patched the image: the CRC to match."""
        self.crc = self.compute_crc()
        struct.pack_into("<I", self.data, self.s0_size + HDR_OFF + 4 * W_CRC, self.crc)

    def end(self):
        return self.base + len(self.data)

    def page(self, addr, state=None):
        """The 4096 bytes that belong at `addr` (0xFF where the file has
        nothing); the table's page with its state words set for `state`."""
        o = addr - self.base
        d = bytearray(self.data[o:o + PAGE]) if 0 <= o < len(self.data) else bytearray()
        d += b"\xff" * (PAGE - len(d))
        if state is not None and addr == self.main:
            struct.pack_into("<2I", d, HDR_OFF + 4 * W_TRIED, *STATE_WORDS[state])
        return bytes(d)


def load_image(path):
    low = path.lower()
    if low.endswith(".hex") or low.endswith(".uf2"):
        mem = _read_hex(path) if low.endswith(".hex") else _read_uf2(path)
        if not mem:
            raise FlashError("%s: empty" % path, 1)
        base = min(mem)
        data = bytearray(b"\xff" * (max(mem) + 1 - base))
        for a, b in mem.items():
            data[a - base] = b
        # a UF2 file pads its last 256-byte block: the table knows the real end
        if len(data) > S0_OFF + 40 and struct.unpack_from("<I", data, S0_OFF)[0] == S0_MAGIC:
            s0 = struct.unpack_from("<I", data, S0_OFF + 28)[0]
            if len(data) > s0 + HDR_OFF + 12:
                n = s0 + struct.unpack_from("<I", data, s0 + HDR_OFF + 4 * W_LEN)[0]
                if n <= len(data) and all(b == 0xFF for b in data[n:]):
                    del data[n:]
        return Image(base, data, path)
    data = open(path, "rb").read()
    if len(data) < 0x80 or struct.unpack_from("<I", data, S0_OFF)[0] != S0_MAGIC:
        raise FlashError("%s: a .bin must begin with stage-0 (build/.../hmicro.bin does); otherwise give the .hex or the .uf2" % path, 1)
    # the reset vector points into stage-0's first page: that page's address is where the file belongs
    return Image(struct.unpack_from("<I", data, 4)[0] & ~(PAGE - 1), data, path)


# ---- the protocol -------------------------------------------------------------
def frame(cmd, seq, arg, payload=b"", sync=SYNC_HOST):
    body = struct.pack("<BBHI", cmd, seq & 255, len(payload), arg & 0xFFFFFFFF) + payload
    return sync + body + struct.pack("<I", zlib.crc32(body) & 0xFFFFFFFF)


def parse_frames(buf, sync=SYNC_DEV):
    """Cuts complete, CRC-correct frames out of bytearray `buf` (other
    bytes are console text and are returned as such):
    ([(cmd, seq, arg, payload), ...], text).  An incomplete frame stays."""
    out, text = [], bytearray()
    while True:
        i = buf.find(sync)
        if i < 0:
            keep = 0
            for k in range(1, len(sync)):
                if buf.endswith(sync[:k]):
                    keep = k
            text += buf[:len(buf) - keep]
            del buf[:len(buf) - keep]
            break
        text += buf[:i]
        del buf[:i]
        if len(buf) < 12:
            break
        cmd, seq, n, arg = struct.unpack_from("<BBHI", buf, 4)
        if n > MAX_PAYLOAD + 16:
            text += buf[:1]
            del buf[:1]
            continue
        if len(buf) < 16 + n:
            break
        if zlib.crc32(bytes(buf[4:12 + n])) & 0xFFFFFFFF != struct.unpack_from("<I", buf, 12 + n)[0]:
            text += buf[:1]
            del buf[:1]
            continue
        out.append((cmd, seq, arg, bytes(buf[12:12 + n])))
        del buf[:16 + n]
    return out, bytes(text)


class Link:
    """The host's end of the flasher's protocol on a hm9p.Transport."""

    def __init__(self, tr, note=None):
        self.tr = tr
        self.seq = 0
        self.buf = bytearray()
        self.text = bytearray()         # console text seen between frames
        self.note = note or (lambda s: None)
        self.retries = 0                # requests sent again
        self.tx_filter = None           # tests: what a bad line does to a frame

    def _pump(self, timeout):
        if self.tr.pending:
            self.buf += self.tr.pending
            self.tr.pending = b""
            return True
        if not self.tr._fill(timeout):
            return False
        self.buf += self.tr.pending
        self.tr.pending = b""
        return True

    def request(self, cmd, arg=0, payload=b"", timeout=3.0, tries=8):
        """One request, sent again until its reply comes.  Returns (status,
        detail, payload) of a reply whose status is not E_CRC."""
        last = "no answer"
        for attempt in range(tries):
            if attempt:
                self.retries += 1
                self.note("  again (%s): command %d at 0x%x" % (last, cmd, arg))
                if attempt >= 2:
                    # the flasher may be waiting for the rest of a frame that
                    # never came whole: give it more than any frame is long
                    self.tr.write(b"\0" * (MAX_PAYLOAD + 32))
                    self.drain(0.3)
            self.seq = (self.seq + 1) & 255
            f = frame(cmd, self.seq, arg, payload)
            self.tr.write(self.tx_filter(f) if self.tx_filter else f)
            end = time.monotonic() + timeout
            got = None
            while got is None:
                frames, text = parse_frames(self.buf)
                self.text += text
                for c, s, a, p in frames:
                    if c == (cmd | 0x80) and s == self.seq:
                        got = (a & 255, (a >> 8) & 0xFFFFFF, p)
                    elif (a & 255) == E_CRC:
                        got = (E_CRC, 0, b"")
                if got is None:
                    left = end - time.monotonic()
                    if left <= 0 or not self._pump(left):
                        break
            if got is None:
                last = "no answer in %.1f s" % timeout
                continue
            if got[0] == E_CRC:
                last = "the flasher got a damaged frame"
                self.drain(0.05)
                continue
            return got
        raise FlashError("the flasher does not answer (command %d, %d tries: %s)" % (cmd, tries, last), 2)

    def drain(self, quiet):
        """Reads until nothing has come for `quiet` seconds."""
        while self._pump(quiet):
            pass
        frames, text = parse_frames(self.buf)
        self.text += text

    def hello(self, timeout=3.0, tries=8):
        st, _, p = self.request(HELLO, timeout=timeout, tries=tries)
        if st != OK or len(p) < 4 * len(HI):
            raise FlashError("bad answer to hello (status %d, %d bytes)" % (st, len(p)), 2)
        info = dict(zip(HI, struct.unpack_from("<%dI" % len(HI), p)))
        info["note"] = p[4 * len(HI):].decode("ascii", "replace")
        return info

    def crcs(self, addr, count):
        out = []
        while count:
            n = min(count, 64)
            st, _, p = self.request(CRCS, addr, struct.pack("<I", n), timeout=5.0)
            if st != OK or len(p) != 4 * n:
                raise FlashError("page CRCs at 0x%x: %s" % (addr, ERRORS.get(st, st)))
            out += struct.unpack("<%dI" % n, p)
            addr += n * PAGE
            count -= n
        return out

    def _checked(self, what, addr, cmd, payload, tries=6):
        last = None
        for _ in range(tries):
            st, detail, _ = self.request(cmd, addr, payload, timeout=6.0)
            if st == OK:
                return DONE.get(detail & 255, "done")
            last = st
            if st in (E_RANGE, E_ORDER, E_CMD, E_KEY):
                break
            self.retries += 1
            self.note("  %s 0x%x: %s; again" % (what, addr, ERRORS.get(st, st)))
        raise FlashError("%s 0x%x: %s" % (what, addr, ERRORS.get(last, last)))

    def page(self, addr, data):
        assert len(data) == PAGE
        return self._checked("page", addr, PAGE_CMD, data)

    def erase(self, addr):
        return self._checked("erase", addr, ERASE, b"")

    def unlock(self):
        st, _, _ = self.request(UNLOCK, UNLOCK_KEY)
        if st != OK:
            raise FlashError("unlock: %s" % ERRORS.get(st, st))

    def boot(self, crc):
        """Asks for the check and the reset.  True when the flasher agreed
        (it resets at once); FlashError when the image does not pass."""
        st, detail, _ = self.request(BOOT, crc, timeout=6.0, tries=3)
        if st != OK:
            raise FlashError("the flasher refuses to start the image: %s (%s)" % (ERRORS.get(st, st), BAD.get(detail & 255, detail)))
        return True

    # ---- console text
    def wait_text(self, markers, timeout):
        """Waits until one of `markers` (bytes) is in the console text
        received since the last call that consumed it.  Returns (index,
        text up to and including the marker) or (-1, text so far)."""
        end = time.monotonic() + timeout
        while True:
            frames, text = parse_frames(self.buf)
            self.text += text
            best = None
            for k, m in enumerate(markers):
                i = self.text.find(m)
                if i >= 0 and (best is None or i < best[1]):
                    best = (k, i, len(m))
            if best:
                t = bytes(self.text[:best[1] + best[2]])
                del self.text[:best[1] + best[2]]
                return best[0], t
            left = end - time.monotonic()
            if left <= 0 or not self._pump(min(left, 0.5)):
                if end - time.monotonic() <= 0:
                    return -1, bytes(self.text)


# ---- the update -------------------------------------------------------------------
def find_device(link, say):
    """Brings the board into its flasher.  Returns (hello's answer, True
    when this call typed `halt fwupdate` at a shell)."""
    link.drain(0.3)
    del link.text[:]
    link.tr.write(b"\r")
    k, text = link.wait_text([PROMPT, b"\x7e"], 1.5)
    if k == 1:
        # the shared-line mode of tools/hmterm.py: a byte outside a frame
        # gives the plain console back
        say("the console is in hmterm's shared mode: asking for the plain console")
        link.drain(0.5)
        del link.text[:]
        link.tr.write(b"\r")
        k, text = link.wait_text([PROMPT], 3.0)
    if k == 0:
        say("the board is at its shell prompt: typing `halt fwupdate`")
        link.drain(0.2)
        del link.text[:]
        link.tr.write(b"halt fwupdate\r")
        k, text = link.wait_text([FLASHER_TEXT, b"no stage-0 in front of this image"], 20.0)
        if k != 0:
            if k == 1:
                raise FlashError("this system was not installed with a stage-0: it cannot update itself. Install the build's "
                                 "hmicro.uf2 once through the bootloader's drive (docs/update.md)", 2)
            raise FlashError("`halt fwupdate` did not start the flasher; the board said: %r" % text[-300:], 2)
        link.drain(0.3)
        return link.hello(), True
    try:
        info = link.hello(timeout=1.5, tries=6)
    except FlashError:
        raise FlashError("no shell prompt and no flasher on this line (is the board powered, the cable on TX/RX, "
                         "another program using the port?); last received: %r" % bytes(link.text[-200:]), 2)
    say("the board is in its flasher: %s" % WHY.get(info["reason"], info["reason"]))
    return info, False


def plan(image, info, dev, trial=True, stage0=False):
    """What has to change.  `dev`: the CRC of every page from the
    application start to the limit.  Returns a dict:
       same_image   the system image in flash is this one (whatever its state)
       head         the table's page must be written
       final_state  the state the image will have when this is done
       pages        other pages of the image to write (addresses)
       blank        pages behind the image to erase
       stage0       stage-0 pages that differ (written only when asked)"""
    app, main, limit = info["app"], info["main"], info["limit"]
    idx = lambda a: (a - app) // PAGE
    want_state = FRESH if trial else CONFIRMED
    p = {"pages": [], "blank": [], "stage0": [], "head": False, "state": want_state}
    for a in range(app, main, PAGE):
        if dev[idx(a)] != zlib.crc32(image.page(a)):
            p["stage0"].append(a)
    head = {s: zlib.crc32(image.page(main, s)) for s in (FRESH, TRYING, CONFIRMED)}
    for a in range(main + PAGE, limit, PAGE):
        if a < image.end():
            if dev[idx(a)] != zlib.crc32(image.page(a)):
                p["pages"].append(a)
        elif dev[idx(a)] != BLANK_CRC:
            p["blank"].append(a)
    in_flash = [s for s in head if head[s] == dev[idx(main)]]
    p["flash_state"] = in_flash[0] if in_flash else None
    p["same_image"] = bool(in_flash) and not p["pages"]
    # Nothing to do when flash holds this very image, confirmed (it is left
    # confirmed: no new trial) or in the state it is wanted in.
    p["head"] = not (p["same_image"] and not p["blank"] and p["flash_state"] in (CONFIRMED, want_state))
    p["final_state"] = want_state if p["head"] else p["flash_state"]
    return p


def install(link, image, info, p, say, stage0=False, progress=None):
    """Carries the plan out.  Returns the number of pages written or erased."""
    main = info["main"]
    done = 0
    total = len(p["pages"]) + len(p["blank"]) + (1 if p["head"] else 0) + (len(p["stage0"]) if stage0 else 0)

    def step(what, addr, how):
        nonlocal done
        done += 1
        if progress:
            progress(done, total, what, addr, how)

    if stage0 and p["stage0"]:
        say("writing stage-0 (%d pages): do not cut the power" % len(p["stage0"]))
        link.unlock()
        for a in reversed(p["stage0"]):
            step("stage-0 page", a, link.page(a, image.page(a)))
    if p["pages"] or p["blank"] or p["head"]:
        # From here until the table's page is back, a reset ends in the flasher.
        how = link.erase(main)
        if how != "same":
            say("the old image's table is erased: the board stays in its flasher until the new image is complete")
    for a in p["pages"]:
        step("page", a, link.page(a, image.page(a)))
    for a in p["blank"]:
        step("blank", a, link.erase(a))
    if p["head"]:
        step("table page", main, link.page(main, image.page(main, p["state"])))
    return done


def version_of(text):
    m = re.search(rb"Hamnix Micro [^\r\n]*", text)
    return m.group(0).decode("ascii", "replace").strip() if m else None


def wait_system(link, image, say, timeout):
    """After a reset: the new system's prompt.  Returns the console text;
    FlashError when the flasher comes up instead, or nothing does."""
    k, text = link.wait_text([PROMPT, FLASHER_TEXT], timeout)
    if k == 1:
        _, rest = link.wait_text([b"\n"], 2.0)
        raise FlashError("the board is back in its flasher instead of the new system: %s" % rest.decode("ascii", "replace").strip())
    if k != 0:
        raise FlashError("no prompt from the new system within %d s; last received: %r" % (timeout, text[-300:]))
    m = re.search(rb"image CRC ([0-9a-fA-Fx]+)", text)
    if m is None:
        raise FlashError("the system that started does not report an image CRC (not the image that was sent?): %r" % text[-300:])
    if int(m.group(1), 16) != image.crc:
        raise FlashError("the system that started reports image CRC %s, the file's is %08x" % (m.group(1).decode(), image.crc))
    return text


def update(tr, image, dry_run=False, trial=True, confirm=True, wait=True, stage0=False, say=print, progress=None):
    """The whole procedure on an open transport.  Returns a dict of what
    happened; raises FlashError."""
    link = Link(tr, note=say)
    res = {"written": 0, "retries": 0, "version": None, "trial": False}
    info, typed = find_device(link, say)
    if info["proto"] != PROTO or info["page"] != PAGE:
        raise FlashError("the board's flasher speaks protocol %d, page size %d; this tool %d, %d" % (info["proto"], info["page"], PROTO, PAGE))
    if (info["app"], info["main"]) != (image.base, image.main) or image.end() > info["limit"]:
        raise FlashError("the file is for 0x%x (image at 0x%x..0x%x), the board's flasher for 0x%x (image at 0x%x, limit 0x%x)"
                         % (image.base, image.main, image.end(), info["app"], info["main"], info["limit"]), 1)
    say("flasher: stage-0 v%d; image in flash: %s%s%s" % (
        info["s0ver"], BAD.get(info["image"], info["image"]),
        (", " + STATES.get(info["state"], "state %08x" % info["state"]) + ", CRC %08x" % info["crc"]) if info["image"] == 0 else "",
        "; watchdog running" if info["wdt"] else ""))
    dev = link.crcs(info["app"], (info["limit"] - info["app"]) // PAGE)
    p = plan(image, info, dev, trial, stage0)
    res["plan"] = p
    n_img = (image.end() - image.main + PAGE - 1) // PAGE
    say("file: image CRC %08x, %d pages; differing: %d of them%s, %d pages behind it to erase%s" % (
        image.crc, n_img, len(p["pages"]) + (1 if p["head"] else 0),
        " (the same image, %s)" % STATES.get(p["flash_state"], "?") if p["same_image"] else "", len(p["blank"]),
        "; stage-0 differs in %d pages (%s)" % (len(p["stage0"]), "will be written" if stage0 else "NOT written: --update-stage0")
        if p["stage0"] else ""))
    if dry_run:
        for a in p["pages"] + ([info["main"]] if p["head"] else []):
            say("  differs: 0x%05x" % a)
        for a in p["blank"]:
            say("  not blank: 0x%05x" % a)
        for a in p["stage0"]:
            say("  stage-0 differs: 0x%05x" % a)
        if typed and info["image"] == 0:
            link.boot(info["crc"])
            say("dry run: nothing written; the board is starting its system again")
            if wait:
                k, _ = link.wait_text([PROMPT, FLASHER_TEXT], 40.0)
                if k != 0:
                    raise FlashError("the board did not come back to its prompt after the dry run")
        else:
            say("dry run: nothing written; the board stays in its flasher")
        res["retries"] = link.retries
        return res
    res["written"] = install(link, image, info, p, say, stage0, progress)
    res["retries"] = link.retries
    link.drain(0.05)
    del link.text[:]
    link.boot(image.crc)
    say("the flasher checked the whole image (CRC %08x) and is resetting the board" % image.crc)
    if not wait:
        return res
    on_trial = p["final_state"] == FRESH
    text = wait_system(link, image, say, 40.0)
    res["version"] = version_of(text)
    res["trial"] = on_trial
    say("the new system is at its prompt: %s%s" % (res["version"] or "(no version line seen)", " -- on trial" if on_trial else ""))
    if not on_trial or not confirm:
        return res
    link.drain(0.2)
    del link.text[:]
    link.tr.write(b"halt fwconfirm\r")
    k, text = link.wait_text([b"[fw] confirm: ", FLASHER_TEXT], 20.0)
    line = b""
    if k == 0:
        _, line = link.wait_text([b"\n"], 5.0)
    if not (line.startswith(b"image confirmed") or line.startswith(b"this image is confirmed already")):
        raise FlashError("the new system did not confirm itself: %r" % (text[-200:] + line))
    say("confirmed; waiting for the restart that ends the trial (its watchdog: up to %d s)" % image.wdt)
    text = wait_system(link, image, say, image.wdt + 40.0)
    if b"confirmed" not in text.split(b"image CRC")[-1]:
        raise FlashError("after the confirmation the system does not report itself confirmed: %r" % text[-300:])
    res["version"] = version_of(text) or res["version"]
    res["trial"] = False
    say("the board runs the new system, confirmed: %s" % res["version"])
    return res


def main(argv):
    opts = {"dry": False, "trial": True, "confirm": True, "wait": True, "stage0": False, "quiet": False, "baud": 115200}
    line, path = None, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--tty", "--tcp", "--cmd") and i + 1 < len(argv):
            line = (a, argv[i + 1])
            i += 1
        elif a == "--baud" and i + 1 < len(argv):
            opts["baud"] = int(argv[i + 1])
            i += 1
        elif a == "--dry-run":
            opts["dry"] = True
        elif a == "--no-trial":
            opts["trial"] = False
        elif a == "--no-confirm":
            opts["confirm"] = False
        elif a == "--no-wait":
            opts["wait"] = False
        elif a == "--update-stage0":
            opts["stage0"] = True
        elif a == "--quiet":
            opts["quiet"] = True
        elif a.startswith("-") or path is not None:
            sys.stderr.write(__doc__)
            return 1
        else:
            path = a
        i += 1
    if line is None or path is None:
        sys.stderr.write(__doc__)
        return 1
    say = (lambda s: None) if opts["quiet"] else (lambda s: print("hmflash: " + s, flush=True))
    last = [0.0]

    def progress(done, total, what, addr, how):
        if opts["quiet"]:
            return
        if sys.stdout.isatty():
            sys.stdout.write("\rhmflash: %d of %d  (%s 0x%05x: %s)   " % (done, total, what, addr, how))
            if done == total:
                sys.stdout.write("\n")
            sys.stdout.flush()
        elif done == total or time.monotonic() - last[0] > 2.0:
            last[0] = time.monotonic()
            print("hmflash: %d of %d  (%s 0x%05x: %s)" % (done, total, what, addr, how), flush=True)

    tr = None
    try:
        image = load_image(path)
        say("%s: stage-0 v%d at 0x%x, system image 0x%x..0x%x, CRC %08x" % (path, image.s0_version, image.base, image.main, image.end(), image.crc))
        if line[0] == "--tty":
            tr = hm9p.Transport.tty(line[1], opts["baud"])
        elif line[0] == "--tcp":
            tr = hm9p.Transport.tcp(line[1])
        else:
            tr = hm9p.Transport.command(line[1].split())
        t0 = time.monotonic()
        res = update(tr, image, opts["dry"], opts["trial"], opts["confirm"], opts["wait"], opts["stage0"], say, progress)
        if not opts["dry"]:
            print("hmflash: done in %.0f s: %d pages written or erased, %d requests repeated%s" % (
                time.monotonic() - t0, res["written"], res["retries"],
                "" if not opts["wait"] else "; the system is ON TRIAL, not confirmed" if res["trial"] else "; running " + str(res["version"])))
        return 0
    except FlashError as e:
        print("hmflash: FAILED: %s" % e, file=sys.stderr)
        return e.status
    except hm9p.P9Error as e:
        print("hmflash: FAILED: %s" % e, file=sys.stderr)
        return 2
    except OSError as e:
        print("hmflash: FAILED: %s" % e, file=sys.stderr)
        return 1 if tr is None else 2
    finally:
        if tr is not None:
            try:
                tr.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
