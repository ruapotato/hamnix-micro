#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hmflash.py -- install a Hamnix Micro system over the console line of a
board that has a stage-0 (the Feather nRF52840; docs/update.md), and
restart the board into it.  Nobody has to press a button.  Python standard
library only.

    hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2
    hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2 build/feather-nrf52840/hmicro-overflow.bin
    hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro-overflow.bin
    hmflash.py --tty /dev/ttyUSB0 --erase-overflow
    hmflash.py --tty /dev/ttyUSB0 --dry-run build/feather-nrf52840/hmicro.hex

FILES are one or two of:
  the base image   the build's hmicro.uf2, hmicro.hex (both carry their
                   addresses) or hmicro.bin (accepted because it begins with
                   stage-0, whose table says where it belongs).  All three
                   hold stage-0 and the system image below 0xAD000; only the
                   system image is installed unless --update-stage0 is given
  the overflow     the build's hmicro-overflow.bin or .hex: more programs for
                   /bin at 0xAD000..0xEA000, which the bootloader's UF2 drive
                   cannot write.  It belongs to the base image of the same
                   build (its header names that image's CRC); alone, it is
                   installed only when the board runs that base image.  The
                   board's stage-0 must be version 2 (the build's: copy
                   hmicro.uf2 to the bootloader's drive once)
Nothing at or above 0xEA000 (the Arduino data area, the bootloader, its
settings) and nothing below the application start is ever sent: this tool
refuses such an address itself, and the flasher refuses it again.

What it does:
  1. finds out where the board is: at a shell prompt (then it types
     `halt fwupdate`), or in the flasher already (after an interrupted
     update, a failed trial, or with nothing bootable in flash);
  2. asks the flasher for the CRC of every page and sends only the pages
     that differ.  The overflow part first, while the old base image is
     still whole (the old base ignores a part that is not its own, and a
     power cut leaves it bootable): its header's page is erased, then the
     other pages, last the header's page.  Then the base image: the page
     with the image's table is erased (from then on a reset stays in the
     flasher), then the other pages, last the table's page.  Every page is
     checked by the flasher against the CRC it came with and read back
     from flash after writing;
  3. tells the flasher to check the whole image and reset;
  4. waits for the new system's prompt, checks that the image CRC it
     reports is the file's (and, when an overflow part was sent, that the
     system took it), and types `halt fwconfirm`: the new system was
     started ON TRIAL, and without this confirmation the next reset (the
     trial's watchdog, 15 s) would end in the flasher again.  An update of
     the overflow part alone puts the base on trial too: its table's page
     is read back and rewritten as "fresh";
  5. waits for the restart that ends the trial, and for the prompt.
A base system that works is confirmed even when it did not take the
overflow part; the exit status is then 3 and the message gives the
reason the system reported (/proc/overflow).
Run it again after anything went wrong: it carries on where the flash is.

--tty DEV [--baud N]    a serial port (115200)
--tcp HOST:PORT         a TCP socket that carries the line (an emulator)
--cmd 'PROG ARGS'       start PROG and use its stdin/stdout as the line
--dry-run               report which pages differ, write nothing, and let
                        the board start its system again
--erase-overflow        erase the overflow part (no FILES, or a base image
                        only): the base system runs without it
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
1 a problem with the arguments or the files; 2 the board did not answer;
3 the update or the trial failed (the board is in its flasher, or still
runs its old system, or runs the new base without the overflow part: the
message says which).

As a module: load_image(path) -> Image, load_overflow(path) -> Overflow,
load_file(path) -> either; Link(transport) speaks the protocol (hello,
crcs, page, erase, boot, unlock, read); tests/nrf52/fwhost/ and
tests/nrf52/fwupdate_test.py use them.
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
BASE_END = 0xAD000                  # FW_BASE_END: the base image ends below it
OVF_START = 0xAD000                 # FW_OVF_START: the overflow part
WRITE_END = 0xEA000                 # FW_WRITE_END: THE BOUND, nothing at or above is ever sent
APP_LOWEST = 0x26000                # no application area starts lower (S140 6.1.1)
OVF_MAGIC, OVF_VERSION = 0x564F4D48, 1
OVF_W_CRC, OVF_WORDS = 3, 8
W_LEN, W_CRC, W_TRIED, W_CONFIRMED = 2, 3, 4, 5
FRESH, TRYING, CONFIRMED = 0xFFFFFFFF, 0xFFFF0000, 0       # an image's state, as HELLO reports it
STATE_WORDS = {FRESH: (0xFFFFFFFF, 0xFFFFFFFF), TRYING: (0, 0xFFFFFFFF), CONFIRMED: (0, 0)}    # (tried, confirmed) in the table
PROTO = 1
SYNC_HOST, SYNC_DEV = b"\xa5HF\x5a", b"\xa5hf\x5a"
MAX_PAYLOAD = 4096
HELLO, CRCS, PAGE_CMD, ERASE, BOOT, UNLOCK, READ = 1, 2, 3, 4, 5, 6, 7
MAX_CRCS = 256
MAX_READ = 1024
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
HI = ("proto", "s0ver", "page", "app", "main", "limit", "maxp", "reason", "image", "state", "len", "crc", "wdt", "unlocked", "rxerr", "write_end")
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
        w = struct.unpack_from("<11I", data, S0_OFF)
        self.s0_version, self.proto, self.s0_size, self.limit, self.wdt, self.write_end = w[1], w[2], w[7], w[8], w[9], w[10]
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


class Overflow:
    """The overflow part: `data` from OVF_START, and what its header says
    (boot/nrf52/fwimage.h, FW_OVF_*)."""

    def __init__(self, data, name="overflow"):
        self.name, self.data, self.base = name, bytearray(data), OVF_START
        if len(data) < 4 * OVF_WORDS or struct.unpack_from("<2I", data, 0) != (OVF_MAGIC, OVF_VERSION):
            raise FlashError("%s: no overflow header at its start (not a Hamnix Micro overflow part)" % name, 1)
        (_, _, self.length, self.crc, self.base_crc, self.base_len, self.table, self.count) = struct.unpack_from("<8I", data, 0)
        if self.length != len(data) or self.length % 4 or OVF_START + self.length > WRITE_END:
            raise FlashError("%s: the header says %d bytes, the file holds %d (or it would pass 0x%x)" % (name, self.length, len(data), WRITE_END), 1)
        if self.compute_crc() != self.crc:
            raise FlashError("%s: the overflow part's CRC is wrong (the file is damaged, or was not made by the build)" % name, 1)

    def compute_crc(self):
        at = 4 * OVF_W_CRC
        return zlib.crc32(bytes(self.data[at + 4:]), zlib.crc32(bytes(self.data[:at]))) & 0xFFFFFFFF

    def fix_crc(self):
        self.crc = self.compute_crc()
        struct.pack_into("<I", self.data, 4 * OVF_W_CRC, self.crc)

    def for_base(self, crc, length, name=None):
        """A copy that names another base image (tests: a part for a variant)."""
        o = Overflow(self.data, name or self.name)
        struct.pack_into("<2I", o.data, 16, crc, length)
        o.base_crc, o.base_len = crc, length
        o.fix_crc()
        return o

    def end(self):
        return OVF_START + len(self.data)

    def page(self, addr):
        o = addr - OVF_START
        d = bytearray(self.data[o:o + PAGE]) if 0 <= o < len(self.data) else bytearray()
        return bytes(d + b"\xff" * (PAGE - len(d)))


def _read_mem(path):
    low = path.lower()
    mem = _read_hex(path) if low.endswith(".hex") else _read_uf2(path)
    if not mem:
        raise FlashError("%s: empty" % path, 1)
    base = min(mem)
    data = bytearray(b"\xff" * (max(mem) + 1 - base))
    for a, b in mem.items():
        data[a - base] = b
    return base, data


def load_overflow(path):
    low = path.lower()
    if low.endswith(".hex") or low.endswith(".uf2"):
        base, data = _read_mem(path)
        if base != OVF_START:
            raise FlashError("%s: begins at 0x%x, not at the overflow part's 0x%x" % (path, base, OVF_START), 1)
        if len(data) >= 12:
            n = struct.unpack_from("<I", data, 8)[0]
            if n <= len(data) and all(b == 0xFF for b in data[n:]):
                del data[n:]
        return Overflow(data, path)
    return Overflow(open(path, "rb").read(), path)


def load_file(path):
    """An Image (stage-0 and a base image) or an Overflow, by content."""
    low = path.lower()
    if low.endswith(".hex") or low.endswith(".uf2"):
        base, _ = _read_mem(path)
        return load_overflow(path) if base == OVF_START else load_image(path)
    head = open(path, "rb").read(8)
    if len(head) >= 4 and struct.unpack_from("<I", head, 0)[0] == OVF_MAGIC:
        return load_overflow(path)
    return load_image(path)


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
        self.lo, self.hi = APP_LOWEST, WRITE_END    # what page/erase may name (narrowed by the board's hello)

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
        self.lo = max(APP_LOWEST, info["app"])
        self.hi = WRITE_END if info["write_end"] == WRITE_END else min(WRITE_END, info["limit"])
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
        if not (self.lo <= addr < self.hi) or addr >= WRITE_END:
            # never sent: the flasher would refuse it too (and does: tests)
            raise FlashError("%s 0x%x: outside 0x%x..0x%x, which is all this tool writes (nothing at or above 0x%x, ever)"
                             % (what, addr, self.lo, self.hi, WRITE_END), 1)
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

    def read(self, addr, n):
        """n bytes of flash (stage-0 version 2)."""
        out = b""
        while len(out) < n:
            k = min(MAX_READ, n - len(out))
            st, _, p = self.request(READ, addr + len(out), struct.pack("<I", k), timeout=5.0)
            if st != OK or len(p) != k:
                raise FlashError("read at 0x%x: %s" % (addr + len(out), ERRORS.get(st, st)))
            out += p
        return out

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


def plan_overflow(ovf, info, dev, erase=False):
    """What has to change in the overflow area [OVF_START, WRITE_END).
    `ovf` the part to install, or None with `erase`.  Returns a dict:
       head         the header's page must be written (it is erased first
                    whenever anything in the area changes)
       head_erase   (erase) the header's page is not blank
       pages        other pages of the part to write
       blank        pages behind the part (or, erasing, all) to erase
       changes      anything at all"""
    idx = lambda a: (a - info["app"]) // PAGE
    o = {"pages": [], "blank": [], "head": False, "head_erase": False}
    if erase:
        o["head_erase"] = dev[idx(OVF_START)] != BLANK_CRC
        o["blank"] = [a for a in range(OVF_START + PAGE, WRITE_END, PAGE) if dev[idx(a)] != BLANK_CRC]
    else:
        for a in range(OVF_START + PAGE, WRITE_END, PAGE):
            if a < ovf.end():
                if dev[idx(a)] != zlib.crc32(ovf.page(a)):
                    o["pages"].append(a)
            elif dev[idx(a)] != BLANK_CRC:
                o["blank"].append(a)
        o["head"] = dev[idx(OVF_START)] != zlib.crc32(ovf.page(OVF_START)) or bool(o["pages"] or o["blank"])
    o["changes"] = bool(o["pages"] or o["blank"] or o["head"] or o["head_erase"])
    return o


def install(link, image, info, p, say, stage0=False, progress=None, ovf=None, op=None, retrial=None):
    """Carries the plans out: the overflow part first, then the base image
    (or, `retrial`, the base's own table page rewritten as fresh).  Returns
    the number of pages written or erased."""
    main = info["main"]
    done = 0
    total = 0
    if p:
        total += len(p["pages"]) + len(p["blank"]) + (1 if p["head"] else 0) + (len(p["stage0"]) if stage0 else 0)
    if op:
        total += len(op["pages"]) + len(op["blank"]) + (1 if op["head"] else 0)
    if retrial:
        total += 1

    def step(what, addr, how):
        nonlocal done
        done += 1
        if progress:
            progress(done, total, what, addr, how)

    if p and stage0 and p["stage0"]:
        say("writing stage-0 (%d pages): do not cut the power" % len(p["stage0"]))
        link.unlock()
        for a in reversed(p["stage0"]):
            step("stage-0 page", a, link.page(a, image.page(a)))
    if op and op["changes"]:
        # The base image in flash is not touched yet: it boots, and ignores
        # a part whose header is missing or names another base.
        how = link.erase(OVF_START)
        if how != "same":
            say("the overflow part's header is erased: the base system ignores the area until the new part is complete")
        for a in op["pages"]:
            step("overflow page", a, link.page(a, ovf.page(a)))
        for a in op["blank"]:
            step("overflow blank", a, link.erase(a))
        if op["head"]:
            step("overflow header page", OVF_START, link.page(OVF_START, ovf.page(OVF_START)))
    if p and (p["pages"] or p["blank"] or p["head"]):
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
    if retrial:
        link.erase(main)
        step("table page", main, link.page(main, retrial))
    return done


def version_of(text):
    m = re.search(rb"Hamnix Micro [^\r\n]*", text)
    return m.group(0).decode("ascii", "replace").strip() if m else None


def overflow_of(text):
    """The boot report's overflow line: ("ok", crc), ("none", None),
    ("ignored", reason) or (None, None) when there is none."""
    m = re.findall(rb"overflow: ([^\r\n]*)", text)
    if not m:
        return None, None
    line = m[-1].decode("ascii", "replace")
    if line.startswith("ok"):
        c = re.search(r"CRC (?:0x)?([0-9a-fA-F]{8})", line)
        return "ok", int(c.group(1), 16) if c else None
    if line.startswith("none"):
        return "none", None
    return "ignored", line.split(":", 1)[-1].strip()


def wait_system(link, crc, say, timeout):
    """After a reset: the new system's prompt.  Returns the console text;
    FlashError when the flasher comes up instead, or nothing does, or the
    system reports another base image CRC than `crc`."""
    k, text = link.wait_text([PROMPT, FLASHER_TEXT], timeout)
    if k == 1:
        _, rest = link.wait_text([b"\n"], 2.0)
        raise FlashError("the board is back in its flasher instead of the new system: %s" % rest.decode("ascii", "replace").strip())
    if k != 0:
        raise FlashError("no prompt from the new system within %d s; last received: %r" % (timeout, text[-300:]))
    m = re.search(rb"image CRC ([0-9a-fA-Fx]+)", text)
    if m is None:
        raise FlashError("the system that started does not report an image CRC (not the image that was sent?): %r" % text[-300:])
    if int(m.group(1), 16) != crc:
        raise FlashError("the system that started reports image CRC %s, the file's is %08x" % (m.group(1).decode(), crc))
    return text


def _restart(link, info, typed, say):
    """Before anything was written: let a board that was at its prompt
    start its system again."""
    if typed and info["image"] == 0:
        link.boot(info["crc"])
        say("nothing written; the board is starting its system again")


def update(tr, image, dry_run=False, trial=True, confirm=True, wait=True, stage0=False, say=print, progress=None,
           overflow=None, erase_overflow=False):
    """The whole procedure on an open transport.  `image` the base image
    (or None), `overflow` the overflow part (or None), `erase_overflow`
    to erase the area.  Returns a dict of what happened; raises
    FlashError."""
    link = Link(tr, note=say)
    res = {"written": 0, "retries": 0, "version": None, "trial": False, "overflow": (None, None)}
    if image is None and overflow is None and not erase_overflow:
        raise FlashError("nothing to install", 1)
    if overflow is not None and erase_overflow:
        raise FlashError("an overflow part to install and --erase-overflow: one or the other", 1)
    if image is not None and overflow is not None and (image.crc, image.length) != (overflow.base_crc, overflow.base_len):
        raise FlashError("%s belongs to the base image with CRC %08x, %s is CRC %08x: not two parts of one build"
                         % (overflow.name, overflow.base_crc, image.name, image.crc), 1)
    info, typed = find_device(link, say)
    if info["proto"] != PROTO or info["page"] != PAGE:
        raise FlashError("the board's flasher speaks protocol %d, page size %d; this tool %d, %d" % (info["proto"], info["page"], PROTO, PAGE))
    if image is not None and ((info["app"], info["main"]) != (image.base, image.main) or image.end() > info["limit"]):
        raise FlashError("the file is for 0x%x (image at 0x%x..0x%x), the board's flasher for 0x%x (image at 0x%x, limit 0x%x)"
                         % (image.base, image.main, image.end(), info["app"], info["main"], info["limit"]), 1)
    say("flasher: stage-0 v%d; image in flash: %s%s%s" % (
        info["s0ver"], BAD.get(info["image"], info["image"]),
        (", " + STATES.get(info["state"], "state %08x" % info["state"]) + ", CRC %08x" % info["crc"]) if info["image"] == 0 else "",
        "; watchdog running" if info["wdt"] else ""))
    want_ovf = overflow is not None or erase_overflow
    if want_ovf and info["write_end"] != WRITE_END:
        _restart(link, info, typed, say)
        raise FlashError("the board's stage-0 (v%d) writes only below 0x%x: it cannot install or erase the overflow part. Copy the build's "
                         "hmicro.uf2 to the bootloader's drive once (or install it with --update-stage0), then run this again"
                         % (info["s0ver"], info["limit"]), 3)
    if overflow is not None and image is None and (info["image"] != 0 or (info["crc"], info["len"]) != (overflow.base_crc, overflow.base_len)):
        _restart(link, info, typed, say)
        raise FlashError("%s belongs to the base image with CRC %08x; the board's is %s: give the base image of the same build too"
                         % (overflow.name, overflow.base_crc, ("CRC %08x" % info["crc"]) if info["image"] == 0 else "not valid"), 1)
    top = WRITE_END if want_ovf else info["limit"]
    dev = link.crcs(info["app"], (top - info["app"]) // PAGE)
    p = plan(image, info, dev, trial, stage0) if image is not None else None
    op = plan_overflow(overflow, info, dev, erase_overflow) if want_ovf else None
    retrial = None
    if op and op["changes"] and overflow is not None and trial:
        # a new overflow part: the base starts on trial with it
        if p is not None:
            p["head"], p["final_state"] = True, FRESH
        elif not dry_run:
            page = link.read(info["main"], PAGE)
            if zlib.crc32(page) != dev[(info["main"] - info["app"]) // PAGE]:
                raise FlashError("the base image's table page did not read back as its CRC says")
            retrial = bytearray(page)
            struct.pack_into("<2I", retrial, HDR_OFF + 4 * W_TRIED, *STATE_WORDS[FRESH])
            retrial = bytes(retrial)
    res["plan"], res["oplan"] = p, op
    if p is not None:
        n_img = (image.end() - image.main + PAGE - 1) // PAGE
        say("file: image CRC %08x, %d pages; differing: %d of them%s, %d pages behind it to erase%s" % (
            image.crc, n_img, len(p["pages"]) + (1 if p["head"] else 0),
            " (the same image, %s)" % STATES.get(p["flash_state"], "?") if p["same_image"] else "", len(p["blank"]),
            "; stage-0 differs in %d pages (%s)" % (len(p["stage0"]), "will be written" if stage0 else "NOT written: --update-stage0")
            if p["stage0"] else ""))
    if op is not None:
        if erase_overflow:
            say("overflow area: %d pages not blank, to erase" % (len(op["blank"]) + (1 if op["head_erase"] else 0)))
        else:
            say("overflow part: CRC %08x, %d programs, 0x%x..0x%x; differing: %d pages, %d behind it to erase" % (
                overflow.crc, overflow.count, OVF_START, overflow.end(), len(op["pages"]) + (1 if op["head"] else 0), len(op["blank"])))
    if dry_run:
        for a in (p["pages"] + ([info["main"]] if p["head"] else [])) if p else []:
            say("  differs: 0x%05x" % a)
        for a in p["blank"] if p else []:
            say("  not blank: 0x%05x" % a)
        for a in p["stage0"] if p else []:
            say("  stage-0 differs: 0x%05x" % a)
        for a in (([OVF_START] if op["head"] or op["head_erase"] else []) + op["pages"]) if op else []:
            say("  overflow differs: 0x%05x" % a)
        for a in op["blank"] if op else []:
            say("  overflow not blank: 0x%05x" % a)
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
    res["written"] = install(link, image, info, p, say, stage0, progress, overflow, op, retrial)
    res["retries"] = link.retries
    link.drain(0.05)
    del link.text[:]
    crc = image.crc if image is not None else info["crc"]
    if image is None and info["image"] != 0:
        raise FlashError("the overflow area is %s, but the board has no valid base image to start: install one"
                         % ("erased" if erase_overflow else "written"))
    link.boot(crc)
    say("the flasher checked the whole image (CRC %08x) and is resetting the board" % crc)
    if not wait:
        return res
    on_trial = (p is not None and p["final_state"] == FRESH) or retrial is not None
    if image is None and retrial is None:
        on_trial = info["state"] == FRESH       # the base was left as it was
    text = wait_system(link, crc, say, 40.0)
    res["version"] = version_of(text)
    res["overflow"] = overflow_of(text)
    res["trial"] = on_trial
    say("the new system is at its prompt: %s%s" % (res["version"] or "(no version line seen)", " -- on trial" if on_trial else ""))
    if on_trial and confirm:
        link.drain(0.2)
        del link.text[:]
        link.tr.write(b"halt fwconfirm\r")
        k, text = link.wait_text([b"[fw] confirm: ", FLASHER_TEXT], 20.0)
        line = b""
        if k == 0:
            _, line = link.wait_text([b"\n"], 5.0)
        if not (line.startswith(b"image confirmed") or line.startswith(b"this image is confirmed already")):
            raise FlashError("the new system did not confirm itself: %r" % (text[-200:] + line))
        say("confirmed; waiting for the restart that ends the trial (its watchdog: up to %d s)" % (image.wdt if image else 15))
        text = wait_system(link, crc, say, (image.wdt if image else 15) + 40.0)
        if b"confirmed" not in text.split(b"image CRC")[-1]:
            raise FlashError("after the confirmation the system does not report itself confirmed: %r" % text[-300:])
        res["version"] = version_of(text) or res["version"]
        res["overflow"] = overflow_of(text)
        res["trial"] = False
        say("the board runs the new system, confirmed: %s" % res["version"])
    state, what = res["overflow"]
    if overflow is not None and (state != "ok" or what != overflow.crc):
        raise FlashError("the base system runs%s, but it did not take the overflow part (%s): %s"
                         % ("" if res["trial"] else " (confirmed)", state, what))
    if erase_overflow and state != "none":
        raise FlashError("the overflow area was erased, but the system reports: %s %s" % (state, what))
    if overflow is not None:
        say("the system took the overflow part: CRC %08x, %d programs in /bin" % (overflow.crc, overflow.count))
    elif state == "ignored":
        say("note: the overflow part in flash is ignored by this base (%s); install the overflow part of the same build" % what)
    return res


def main(argv):
    opts = {"dry": False, "trial": True, "confirm": True, "wait": True, "stage0": False, "quiet": False, "baud": 115200, "erase_ovf": False}
    line, paths = None, []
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
        elif a == "--erase-overflow":
            opts["erase_ovf"] = True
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
        elif a.startswith("-") or len(paths) >= 2:
            sys.stderr.write(__doc__)
            return 1
        else:
            paths.append(a)
        i += 1
    if line is None or not (paths or opts["erase_ovf"]):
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
        image = overflow = None
        for path in paths:
            f = load_file(path)
            if isinstance(f, Overflow):
                if overflow is not None:
                    raise FlashError("two overflow parts given", 1)
                overflow = f
                say("%s: overflow part 0x%x..0x%x, %d programs, CRC %08x, for base image CRC %08x" % (
                    path, OVF_START, f.end(), f.count, f.crc, f.base_crc))
            else:
                if image is not None:
                    raise FlashError("two base images given", 1)
                image = f
                say("%s: stage-0 v%d at 0x%x, system image 0x%x..0x%x, CRC %08x" % (path, f.s0_version, f.base, f.main, f.end(), f.crc))
        if line[0] == "--tty":
            tr = hm9p.Transport.tty(line[1], opts["baud"])
        elif line[0] == "--tcp":
            tr = hm9p.Transport.tcp(line[1])
        else:
            tr = hm9p.Transport.command(line[1].split())
        t0 = time.monotonic()
        res = update(tr, image, opts["dry"], opts["trial"], opts["confirm"], opts["wait"], opts["stage0"], say, progress,
                     overflow=overflow, erase_overflow=opts["erase_ovf"])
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
