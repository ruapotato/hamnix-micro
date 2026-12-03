#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""test_hmflash.py FWSIM BUILD_DIR OUT_DIR

Host-only tests of the firmware update (docs/update.md), no emulator:
  * tools/hmflash.py's own code: frames, the three image file formats,
    the plan of what to write;
  * tools/hmflash.py's Link against fwsim, which is the flasher's C source
    (boot/nrf52/flasher.c, the file the board runs) compiled for the PC
    with a model of the flash controller: install, resume, damaged
    frames, power cuts, the range and order rules, the trial's state words.
What this cannot show: anything about the real UART, the real flash
controller, or timing.  One line per check; exit status = failures.
"""
import os
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "tools"))
import hm9p         # noqa: E402
import hmflash      # noqa: E402
from hmflash import PAGE, FRESH, TRYING, CONFIRMED  # noqa: E402

FWSIM, BUILD, OUT = sys.argv[1:4]
fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print("%s: %s" % ("ok" if cond else "FAIL", msg), flush=True)
    if not cond:
        fails += 1
    return cond


class Sim:
    """fwsim on a flash file: the flasher as a process."""

    def __init__(self, flash, mode=0, *opts):
        self.flash = flash
        self.err = open(flash + ".stderr", "wb")
        self.p = subprocess.Popen([FWSIM, "run", flash, str(mode)] + list(opts), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, bufsize=0)
        self.tr = hm9p.Transport(self.p.stdout.fileno(), self.p.stdin.fileno(), self.p)
        self.link = hmflash.Link(self.tr)

    def end(self):
        """Closes the line; returns (exit status, the statistics line)."""
        try:
            self.p.stdin.close()
        except OSError:
            pass
        rc = self.p.wait(timeout=20)
        self.rest = self.p.stdout.read()
        self.p.stdout.close()
        self.err.close()
        return rc, open(self.flash + ".stderr").read()

    def output_until_exit(self):
        """What the flasher printed until its process ended (a reset, a
        started image, a power cut)."""
        d = bytes(self.link.buf) + bytes(self.tr.pending)
        while True:
            x = self.p.stdout.read(4096)
            if not x:
                break
            d += x
        rc = self.p.wait(timeout=20)
        self.p.stdin.close()
        self.p.stdout.close()
        self.err.close()
        return rc, d.decode("ascii", "replace"), open(self.flash + ".stderr").read()


def stats(line):
    w = line.replace(",", " ").replace(";", " ").split()
    return {"erases": int(w[w.index("erases") - 1]), "words": int(w[w.index("words") - 1]), "refused": int(w[w.index("refused") - 1]),
            "range": int(w[w.index("out") - 1]), "third": int(w[w.index("third") - 1])}


def flash_of(path):
    return open(path, "rb").read()


def region(flash, img, state):
    want = bytearray(img.data[img.s0_size:])
    struct.pack_into("<2I", want, hmflash.HDR_OFF + 16, *hmflash.STATE_WORDS[state])
    return flash[img.main:img.main + len(want)] == bytes(want)


def empty(path, img, with_stage0=True):
    f = bytearray(b"\xff" * 0x100000)
    if with_stage0:
        f[img.base:img.base + img.s0_size] = img.data[:img.s0_size]
    open(path, "wb").write(f)


def info_of(sim):
    return sim.link.hello(timeout=2.0)


def do_install(sim, img, trial=True, stage0=False):
    info = info_of(sim)
    dev = sim.link.crcs(info["app"], (info["limit"] - info["app"]) // PAGE)
    p = hmflash.plan(img, info, dev, trial, stage0)
    n = hmflash.install(sim.link, img, info, p, lambda s: None, stage0)
    return info, p, n


# ---- hmflash's own code -------------------------------------------------------
def unit():
    f = hmflash.frame(3, 9, 0x28000, b"abc")
    check(f[:4] == b"\xa5HF\x5a" and len(f) == 4 + 8 + 3 + 4 and struct.unpack("<I", f[-4:])[0] == zlib.crc32(f[4:-4]),
          "frame(): sync, command, sequence, length, argument, payload, CRC-32 of all but the sync")
    r1 = hmflash.frame(0x83, 9, 0x0200, b"", hmflash.SYNC_DEV)
    r2 = hmflash.frame(0x81, 10, 0, b"x" * 300, hmflash.SYNC_DEV)
    buf = bytearray(b"boot text\r\n" + r1 + b"[fw] beacon\r\n" + r2 + b"tail")
    fr, text = hmflash.parse_frames(buf)
    check(fr == [(0x83, 9, 0x0200, b""), (0x81, 10, 0, b"x" * 300)] and text == b"boot text\r\n[fw] beacon\r\ntail" and not buf,
          "parse_frames(): two frames between console text; the text comes out separately")
    bad = bytearray(r2)
    bad[40] ^= 1
    buf = bytearray(bytes(bad) + r1)
    fr, text = hmflash.parse_frames(buf)
    check(fr == [(0x83, 9, 0x0200, b"")], "... a frame with a wrong CRC is not a frame; the next one is found")
    got = []
    buf = bytearray()
    for i in range(0, len(r2), 7):
        buf += r2[i:i + 7]
        fr, text = hmflash.parse_frames(buf)
        got += fr
    check(got == [(0x81, 10, 0, b"x" * 300)], "... a frame that arrives seven bytes at a time")
    buf = bytearray(b"abc" + hmflash.SYNC_DEV[:2])
    fr, text = hmflash.parse_frames(buf)
    check(text == b"abc" and bytes(buf) == hmflash.SYNC_DEV[:2], "... half a sync at the end stays for the next read")

    A = hmflash.load_image(os.path.join(BUILD, "hmicro.bin"))
    H = hmflash.load_image(os.path.join(BUILD, "hmicro.hex"))
    U = hmflash.load_image(os.path.join(BUILD, "hmicro.uf2"))
    check(A.base == H.base == U.base == 0x26000 and A.data == H.data == U.data and A.main == 0x28000 and A.state == CONFIRMED,
          "hmicro.bin, .hex and .uf2 load to the same bytes at 0x26000; system image at 0x%x..0x%x, CRC %08x, built as confirmed" % (A.main, A.end(), A.crc))
    d = bytearray(A.data)
    d[0x9000] ^= 0x04
    p = os.path.join(OUT, "damaged.bin")
    open(p, "wb").write(d)
    try:
        hmflash.load_image(p)
        ok = False
    except hmflash.FlashError as e:
        ok = e.status == 1 and "CRC" in str(e)
    check(ok, "a file with one flipped bit is refused before anything is sent (its CRC)")
    open(p, "wb").write(A.data[A.s0_size:])
    try:
        hmflash.load_image(p)
        ok = False
    except hmflash.FlashError as e:
        ok = e.status == 1
    check(ok, "a .bin that does not begin with stage-0 is refused (no way to know its address)")
    pg = A.page(A.main, FRESH)
    check(len(pg) == PAGE and struct.unpack_from("<2I", pg, 0x110) == (0xFFFFFFFF, 0xFFFFFFFF) and pg[:0x110] == bytes(A.data[0x2000:0x2110])
          and A.page(A.end() + PAGE) == b"\xff" * PAGE and len(A.page((A.end() - 1) & ~0xFFF)) == PAGE,
          "Image.page(): the table's page with given state words; 0xFF behind the image")

    info = {"app": A.base, "main": A.main, "limit": A.limit}
    n = (A.limit - A.base) // PAGE
    same = [zlib.crc32(A.page(A.base + i * PAGE)) for i in range(n)]
    p = hmflash.plan(A, info, same)
    check(p["same_image"] and not p["head"] and not p["pages"] and not p["blank"] and not p["stage0"] and p["final_state"] == CONFIRMED,
          "plan(): flash holds the image, confirmed -> nothing to do, and it stays confirmed")
    dev = list(same)
    dev[2] = zlib.crc32(A.page(A.main, TRYING))
    p = hmflash.plan(A, info, dev)
    check(p["same_image"] and p["flash_state"] == TRYING and p["head"] and not p["pages"] and p["final_state"] == FRESH,
          "plan(): the same image, tried and not confirmed -> only the table's page, fresh again")
    dev = list(same)
    dev[2] = zlib.crc32(A.page(A.main, FRESH))
    p = hmflash.plan(A, info, dev)
    check(p["same_image"] and not p["head"] and p["final_state"] == FRESH, "plan(): the same image, fresh -> nothing to write, it will be tried")
    dev = list(same)
    dev[5] ^= 1
    dev[40] ^= 1
    dev[n - 1] = 0x1234
    dev[0] ^= 1
    p = hmflash.plan(A, info, dev, trial=False)
    check(p["pages"] == [A.base + 5 * PAGE, A.base + 40 * PAGE] and p["blank"] == [A.limit - PAGE] and p["head"] and p["stage0"] == [A.base]
          and not p["same_image"] and p["final_state"] == CONFIRMED,
          "plan(): two differing pages, rubbish behind the image, a differing stage-0 page: each in its list; the table's page is rewritten")


# ---- against the flasher's code ---------------------------------------------------
def sim_tests():
    A = hmflash.load_image(os.path.join(BUILD, "hmicro.bin"))
    B = hmflash.Image(A.base, A.data, "B")
    # up to six pages of the unused space below /bin (which starts at
    # 0x60000): blank in A, so they are only written, not erased.  How many
    # there are depends on how big the kernel is (one since the USB stack).
    nb = 0
    while nb < 6 and A.page(0x60000 - (nb + 1) * 0x1000) == b"\xff" * 0x1000:
        nb += 1
    assert nb >= 1, "no blank page below /bin (the kernel fills its room: append pages behind the image instead, as fwupdate_test.py does)"
    for k in range(nb):
        struct.pack_into("<I", B.data, 0x60000 - A.base - (k + 1) * 0x1000 + 8, 0xB0B0B0B0)
    struct.pack_into("<I", B.data, 0x3000 + 0x400, 0x12345678)
    B.fix_crc()
    fl = os.path.join(OUT, "sim.flash")

    empty(fl, A)
    s = Sim(fl)
    info, p, n = do_install(s, A)
    blank = sum(1 for a in range(A.main, A.end(), PAGE) if A.page(a) == b"\xff" * PAGE)
    npages = (A.end() - A.main + PAGE - 1) // PAGE
    check(info["reason"] == 2 and info["image"] == 1 and n == npages - blank and "waits for a host for ever" in info["note"],
          "erased flash with stage-0: the flasher stays (no image); install sends %d pages (%d of the image's %d are blank and skipped)" % (n, blank, npages))
    info = info_of(s)
    check(info["image"] == 0 and info["state"] == FRESH and info["crc"] == A.crc, "hello afterwards: image valid, fresh, CRC %08x" % A.crc)
    s.link.boot(A.crc)
    rc, out, st = s.output_until_exit()
    x = stats(st)
    check(rc == 0 and "[sim] reset" in out and region(flash_of(fl), A, FRESH) and x["erases"] == 0 and x["refused"] == 0 and x["range"] == 0 and x["third"] == 0,
          "BOOT: checked and reset; flash holds exactly the image, state fresh; not one erase was needed (%d words written)" % x["words"])

    s = Sim(fl)
    rc, out, st = s.output_until_exit()
    check(rc == 0 and "[sim] start image" in out and "[fw]" not in out and region(flash_of(fl), A, TRYING) and "watchdog running" in st and stats(st)["words"] == 1,
          "reset with a fresh image: marked 'tried' (one word), watchdog started, image started, nothing printed")
    s = Sim(fl)
    info = info_of(s)
    rc, st = s.end()
    check(info["reason"] == 3 and info["image"] == 0 and info["state"] == TRYING, "the next reset without a confirmation: the flasher stays (%s)" % hmflash.WHY[info["reason"]])
    s = Sim(fl, 2, "wdt")
    rc, out, st = s.output_until_exit()
    check(rc == 0 and "image confirmed" in out and "watchdog expires" in out and region(flash_of(fl), A, CONFIRMED) and stats(st)["words"] == 1 and stats(st)["third"] == 0,
          "`halt fwconfirm` (mode 2) on trial: the 'confirmed' word written (one word), waits for the watchdog, reset")
    s = Sim(fl)
    rc, out, st = s.output_until_exit()
    check(rc == 0 and "[sim] start image" in out and stats(st)["words"] == 0 and "watchdog off" in st, "reset with a confirmed image: started, nothing written, no watchdog")
    s = Sim(fl, 2)
    rc, out, st = s.output_until_exit()
    check("confirmed already" in out and stats(st)["words"] == 0 and "[sim] reset" in out, "mode 2 on a confirmed image: says so, writes nothing, resets")

    # no change; A -> B
    s = Sim(fl, 1)
    info, p, n = do_install(s, A)
    check(info["reason"] == 1 and n == 0 and p["same_image"], "mode 1 (`halt fwupdate`) with the same image: nothing to send")
    info, p, n = do_install(s, B, trial=False)
    s.link.boot(B.crc)
    rc, out, st = s.output_until_exit()
    x = stats(st)
    check(n == nb + 2 and region(flash_of(fl), B, CONFIRMED) and x["erases"] == 2 and x["third"] == 0 and x["range"] == 0 and x["refused"] == 0,
          "A -> B (%d pages differ + the table's): %d pages sent; 2 erases (the table's page, one changed page; %d were blank and only written)" % (nb + 1, nb + 2, nb))

    # rules
    s = Sim(fl, 1)
    data = bytes(255 - (i & 255) for i in range(PAGE))
    before = flash_of(fl)
    bad = [0, 0x1000, 0x25000, 0xEA000, 0xEB000, 0xF3000, 0xF4000, 0xFF000, 0x100000, 0x10001000, 0xFFFFF000, 0x28004, 0xAD004, 0x26000, 0x27000]
    st = [s.link.request(hmflash.PAGE_CMD, a, data)[0] for a in bad] + [s.link.request(hmflash.ERASE, a)[0] for a in bad]
    check(all(x == hmflash.E_RANGE for x in st), "PAGE and ERASE at %d addresses outside the area, unaligned, or in locked stage-0: 'range'" % len(bad))
    st = [s.link.request(hmflash.PAGE_CMD, 0x60000, data)[0], s.link.request(hmflash.ERASE, 0x61000)[0]]
    check(all(x == hmflash.E_ORDER for x in st), "a page of a valid image before its table is erased: 'order'")
    check(s.link.request(hmflash.PAGE_CMD, 0x60000, B.page(0x60000))[1] == 1, "... but a page that is identical already is accepted as 'same'")
    check(s.link.request(hmflash.BOOT, B.crc ^ 1)[0] == hmflash.E_IMAGE, "BOOT with a CRC that is not the image's: refused")
    check(s.link.request(hmflash.CRCS, 0xE9000, struct.pack("<I", 2))[0] == hmflash.E_RANGE
          and s.link.request(hmflash.CRCS, 0xE9000, struct.pack("<I", 1))[0] == hmflash.OK, "CRCs past the bound 0xEA000: refused (up to it: answered)")
    check(s.link.request(hmflash.READ, 0xEA000, struct.pack("<I", 4))[0] == hmflash.E_RANGE and s.link.request(hmflash.READ, 0xE9C04, struct.pack("<I", 1024))[0] == hmflash.E_RANGE
          and s.link.request(hmflash.READ, 0x25FFC, struct.pack("<I", 4))[0] == hmflash.E_RANGE and s.link.request(hmflash.READ, 0x28000, struct.pack("<I", 2048))[0] == hmflash.E_RANGE
          and s.link.read(0x28000, PAGE) == before[0x28000:0x29000] and s.link.read(0xE9C00, 1024) == before[0xE9C00:0xEA000],
          "READ: a page of the image as it is in flash, and up to the bound; past the bound, below stage-0 or more than 1 KB at once: refused")
    seq = s.link.seq
    refused = []
    for a in (0xEA000, 0xF4000, 0xFF000, 0x25000, 0x1000):
        for f in (lambda: s.link.page(a, data), lambda: s.link.erase(a)):
            try:
                f()
                refused.append(False)
            except hmflash.FlashError as e:
                refused.append(e.status == 1 and "0xea000" in str(e))
    check(all(refused) and s.link.seq == seq, "hmflash's own Link.page/erase refuse 0xEA000 and up (and below the application area) without sending a frame")
    rc, st_ = s.end()
    x = stats(st_)
    check(flash_of(fl) == before and x["erases"] == 0 and x["words"] == 0 and x["range"] == 0, "none of it changed flash or reached the flash controller")

    # a damaged frame; the flasher never acts on it
    s = Sim(fl, 1, "garble=3000")
    info, p, n = do_install(s, A, trial=False)
    s.link.boot(A.crc)
    rc, out, st = s.output_until_exit()
    check(s.link.retries >= 1 and region(flash_of(fl), A, CONFIRMED), "one received byte with a flipped bit: answered 'damaged', sent again (%d repeats); B -> A complete" % s.link.retries)

    # power cuts: in an erase, in a word write; then a new run carries on
    for opt, what in (("cut-erase=1", "the erase of the table's page"), ("cut-erase=2", "the erase of a changed page"),
                      ("cut-write=600", "the middle of a page"), ("cut-write=1500", "the table's page")):
        img = B if region(flash_of(fl), A, CONFIRMED) else A
        s = Sim(fl, 1, opt)
        try:
            do_install(s, img, trial=False)
            cut = False
        except (hmflash.FlashError, hm9p.P9Error, OSError):
            cut = True
        rc = s.p.wait(timeout=20)
        s.p.stdin.close()
        s.p.stdout.close()
        s.err.close()
        s = Sim(fl)
        info = info_of(s)
        ok = cut and rc == 3 and info["reason"] == 2 and info["image"] != 0
        info, p, n = do_install(s, img, trial=False)
        s.link.boot(img.crc)
        rc2, out, st = s.output_until_exit()
        check(ok and region(flash_of(fl), img, CONFIRMED) and stats(st)["third"] == 0,
              "power cut in %s: at the next reset the flasher stays (no valid image), a new run writes %d pages and the image is complete"
              % (what, n))

    # stage-0: locked, then on request
    S = hmflash.Image(B.base, B.data, "S")
    struct.pack_into("<I", S.data, hmflash.S0_OFF + 48, 0x600DF00D)
    s = Sim(fl, 1)
    info, p, n = do_install(s, S, trial=False)
    mid = flash_of(fl)
    check(p["stage0"] == [S.base] and mid[S.base:S.main] == bytes(A.data[:A.s0_size]), "a file with another stage-0: the difference is in the plan and is not written")
    info, p, n = do_install(s, S, trial=False, stage0=True)
    s.link.boot(S.crc)
    rc, out, st = s.output_until_exit()
    end = flash_of(fl)
    check(end[S.base:S.end()] == bytes(S.data) and stats(st)["range"] == 0, "with the unlock (--update-stage0): stage-0 is the file's")
    check(end[:S.base] == b"\xff" * S.base and end[S.limit:] == b"\xff" * (0x100000 - S.limit),
          "after everything above: not a bit changed below 0x%x or from 0x%x on" % (S.base, S.limit))


# ---- the overflow part ----------------------------------------------------------
def kernel_view(flash, base_crc, base_len):
    """What soc/nrf52/overflow.ad decides about the area, in Python: "ok",
    "none" or "ignored: why" (the same rules, in the same order)."""
    O = hmflash.OVF_START
    w = struct.unpack_from("<8I", flash, O)
    if w[0] == w[1] == w[2] == 0xFFFFFFFF:
        return "none"
    if w[0] == 0xFFFFFFFF:
        return "ignored: incomplete"
    if w[0] != hmflash.OVF_MAGIC or w[1] != hmflash.OVF_VERSION:
        return "ignored: header"
    n = w[2]
    if n < 32 or n % 4 or O + n > hmflash.WRITE_END:
        return "ignored: length"
    if (w[4], w[5]) != (base_crc, base_len):
        return "ignored: another base"
    d = flash[O:O + n]
    if zlib.crc32(d[16:], zlib.crc32(d[:12])) & 0xFFFFFFFF != w[3]:
        return "ignored: crc"
    return "ok"


def ovf_install(sim, ovf, erase=False, trial_base=None):
    info = info_of(sim)
    dev = sim.link.crcs(info["app"], (hmflash.WRITE_END - info["app"]) // PAGE)
    op = hmflash.plan_overflow(ovf, info, dev, erase)
    n = hmflash.install(sim.link, None, info, None, lambda s: None, False, None, ovf, op, trial_base)
    return info, op, n


def overflow_tests():
    A = hmflash.load_image(os.path.join(BUILD, "hmicro.bin"))
    O = hmflash.load_overflow(os.path.join(BUILD, "hmicro-overflow.bin"))
    Oh = hmflash.load_overflow(os.path.join(BUILD, "hmicro-overflow.hex"))
    check(O.data == Oh.data and (O.base_crc, O.base_len) == (A.crc, A.length) and O.end() <= hmflash.WRITE_END
          and isinstance(hmflash.load_file(os.path.join(BUILD, "hmicro-overflow.bin")), hmflash.Overflow)
          and isinstance(hmflash.load_file(os.path.join(BUILD, "hmicro.uf2")), hmflash.Image),
          "hmicro-overflow.bin and .hex load to the same part (0x%x..0x%x, %d programs), which names hmicro.bin's base image; load_file tells the two kinds apart"
          % (hmflash.OVF_START, O.end(), O.count))
    d = bytearray(O.data)
    d[600] ^= 1
    p = os.path.join(OUT, "damaged-ovf.bin")
    open(p, "wb").write(d)
    try:
        hmflash.load_overflow(p)
        ok = False
    except hmflash.FlashError as e:
        ok = e.status == 1 and "CRC" in str(e)
    check(ok, "an overflow file with one flipped bit is refused before anything is sent")
    # O2: the same part with other contents in its last page
    d2 = bytearray(O.data + b"\0" * 4096)
    struct.pack_into("<I", d2, 8, len(d2))
    struct.pack_into("<I", d2, len(O.data) + 100, 0xC0FFEE)
    struct.pack_into("<I", d2, 12, zlib.crc32(bytes(d2[16:]), zlib.crc32(bytes(d2[:12]))) & 0xFFFFFFFF)
    O2 = hmflash.Overflow(d2, "O2")
    fl = os.path.join(OUT, "ovf.flash")
    empty(fl, A)
    s = Sim(fl)
    do_install(s, A, trial=False)
    info, op, n = ovf_install(s, O)
    npages = (O.end() - hmflash.OVF_START + PAGE - 1) // PAGE
    check(op["head"] and len(op["pages"]) == npages - 1 and not op["blank"] and n == npages,
          "an overflow part into the erased area: %d pages, the header's page last" % n)
    st = [s.link.request(hmflash.PAGE_CMD, hmflash.OVF_START + PAGE, bytes(PAGE))[0],
          s.link.request(hmflash.ERASE, hmflash.OVF_START + 2 * PAGE)[0]]
    check(all(x == hmflash.E_ORDER for x in st), "a page of the part behind a valid overflow header: 'order' (the header must go first)")
    s.link.boot(A.crc)
    rc, out, st = s.output_until_exit()
    f = flash_of(fl)
    check(rc == 0 and f[hmflash.OVF_START:O.end()] == bytes(O.data) and kernel_view(f, A.crc, A.length) == "ok" and region(f, A, CONFIRMED)
          and stats(st)["range"] == 0 and stats(st)["third"] == 0, "the part is in flash bit for bit, the base untouched; the kernel's rules accept it")

    # a part for another base is ignored; a longer one; erasing
    Ox = O.for_base(A.crc ^ 0x5A5A, A.length, "Ox")
    s = Sim(fl, 1)
    ovf_install(s, Ox)
    rc, _ = s.end()
    check(kernel_view(flash_of(fl), A.crc, A.length) == "ignored: another base", "a part built for another base, written whole: the kernel's rules ignore it")
    s = Sim(fl, 1)
    info, op, n = ovf_install(s, O2)
    rc, _ = s.end()
    check(flash_of(fl)[hmflash.OVF_START:O2.end()] == bytes(O2.data) and kernel_view(flash_of(fl), A.crc, A.length) == "ok",
          "a part one page longer over the ignored one: written (%d pages), accepted" % n)
    s = Sim(fl, 1)
    info, op, n = ovf_install(s, O)
    rc, _ = s.end()
    f = flash_of(fl)
    check(op["blank"] == [hmflash.OVF_START + (npages) * PAGE] and f[O.end():hmflash.WRITE_END] == b"\xff" * (hmflash.WRITE_END - O.end())
          and kernel_view(f, A.crc, A.length) == "ok", "back to the shorter part: the page behind it is erased, nothing is left behind it")
    s = Sim(fl, 1)
    info, op, n = ovf_install(s, None, erase=True)
    rc, st = s.end()
    f = flash_of(fl)
    check(op["head_erase"] and f[hmflash.OVF_START:hmflash.WRITE_END] == b"\xff" * (hmflash.WRITE_END - hmflash.OVF_START) and kernel_view(f, A.crc, A.length) == "none"
          and region(f, A, CONFIRMED), "erasing the overflow area: every page of it blank, the header's first; the base untouched")

    # power cuts while the part is written: the base always starts, and the
    # part is either whole or ignored
    nw = lambda pg: sum(1 for k in range(0, PAGE, 4) if pg[k:k + 4] != b"\xff" * 4)
    body = sum(nw(O.page(a)) for a in range(hmflash.OVF_START + PAGE, O.end(), PAGE))
    hdr = nw(O.page(hmflash.OVF_START))
    results = []
    for start, opt in (("Ox", "cut-erase=1"), ("blank", "cut-write=1"), ("blank", "cut-write=%d" % (body // 2)), ("blank", "cut-write=%d" % (body - 3)),
                       ("blank", "cut-write=%d" % (body + 5)), ("blank", "cut-write=%d" % (body + hdr - 1)), ("blank", "cut-write=%d" % (body + hdr))):
        s = Sim(fl, 1)
        ovf_install(s, Ox if start == "Ox" else None, erase=start == "blank")
        s.end()
        s = Sim(fl, 1, opt)
        try:
            ovf_install(s, O)
            cut = False
        except (hmflash.FlashError, hm9p.P9Error, OSError):
            cut = True
        if cut:
            rc = s.p.wait(timeout=20)
            s.p.stdin.close()
            s.p.stdout.close()
            s.err.close()
        else:
            rc, _ = s.end()
        f = flash_of(fl)
        view = kernel_view(f, A.crc, A.length)
        s = Sim(fl)
        rc2, out, st = s.output_until_exit()
        results.append((start + ", " + opt, cut and rc == 3, view, rc2 == 0 and "[sim] start image" in out and region(f, A, CONFIRMED)))
    for what, cut, view, boots in results:
        check(cut and boots and view != "ok",
              "power cut in the overflow write (%s): the base image starts at the next reset; the kernel would ignore the part (%s)" % (what, view))
    check([v for _, _, v, _ in results[1:]] == ["none"] * 3 + ["ignored: incomplete"] * 3,
          "... a cut in the pages behind the header leaves the header's page erased ('none'); a cut in the header's page leaves it without "
          "its magic word, which is written last ('incomplete')")
    s = Sim(fl, 1)
    ovf_install(s, O)
    rc, st = s.end()
    check(kernel_view(flash_of(fl), A.crc, A.length) == "ok" and stats(st)["third"] == 0, "after the cuts a new run completes the part")

    # the base's table page read back and rewritten fresh: a trial for an
    # update of the overflow part alone
    s = Sim(fl, 1)
    page = s.link.read(A.main, PAGE)
    t = bytearray(page)
    struct.pack_into("<2I", t, hmflash.HDR_OFF + 4 * hmflash.W_TRIED, *hmflash.STATE_WORDS[FRESH])
    info, op, n = ovf_install(s, Ox, trial_base=bytes(t))
    s.link.boot(A.crc)
    rc, out, st = s.output_until_exit()
    s = Sim(fl)
    rc2, out2, st2 = s.output_until_exit()
    check(page == bytes(A.page(A.main, CONFIRMED)) and region(flash_of(fl), A, TRYING) and "[sim] start image" in out2 and "watchdog running" in st2,
          "an overflow part alone with a trial: the base's table page read back (READ) and rewritten 'fresh'; the next start is the trial, with the watchdog")
    f = flash_of(fl)
    check(f[:A.base] == b"\xff" * A.base and f[hmflash.WRITE_END:] == b"\xff" * (0x100000 - hmflash.WRITE_END),
          "after all of the overflow tests: not a bit changed below 0x%x or from 0x%x on" % (A.base, hmflash.WRITE_END))


# ---- the command line -------------------------------------------------------------
def cli_tests():
    A = hmflash.load_image(os.path.join(BUILD, "hmicro.bin"))
    tool = os.path.join(HERE, "..", "..", "..", "tools", "hmflash.py")
    fl = os.path.join(OUT, "cli.flash")
    empty(fl, A)

    def run(*args):
        r = subprocess.run([sys.executable, "-I", tool] + list(args), capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr
    rc, out = run("--cmd", "%s run %s 0" % (FWSIM, fl), "--no-wait", os.path.join(BUILD, "hmicro.uf2"))
    check(rc == 0 and "is resetting the board" in out and region(flash_of(fl), A, FRESH),
          "hmflash.py --cmd 'fwsim ...' --no-wait hmicro.uf2 on an empty flash: status 0, the image is in flash, fresh")
    empty(fl, A)
    rc, out = run("--cmd", "%s run %s 0" % (FWSIM, fl), "--no-wait", "--no-trial", "--quiet", os.path.join(BUILD, "hmicro.hex"))
    check(rc == 0 and region(flash_of(fl), A, CONFIRMED) and out.count("\n") == 1, "... --no-trial --quiet hmicro.hex: confirmed in flash, one line of output")
    before = flash_of(fl)
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--dry-run", "--no-wait", os.path.join(BUILD, "hmicro.bin"))
    check(rc == 0 and "differing: 0 of them (the same image, confirmed)" in out and "nothing written" in out and flash_of(fl) == before,
          "... --dry-run hmicro.bin against it: nothing differs, nothing written, status 0")
    O = hmflash.load_overflow(os.path.join(BUILD, "hmicro-overflow.bin"))
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--no-wait", "--no-trial", os.path.join(BUILD, "hmicro.uf2"), os.path.join(BUILD, "hmicro-overflow.bin"))
    f = flash_of(fl)
    check(rc == 0 and f[hmflash.OVF_START:O.end()] == bytes(O.data) and region(f, A, CONFIRMED),
          "hmflash.py ... hmicro.uf2 hmicro-overflow.bin: both parts in flash, status 0")
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--no-wait", os.path.join(BUILD, "hmicro-overflow.bin"))
    f = flash_of(fl)
    check(rc == 0 and "differing: 0 pages" in out and region(f, A, CONFIRMED), "... the overflow part alone again: nothing differs, nothing written (no trial)")
    Ox = O.for_base(0x12345678, A.length)
    px = os.path.join(OUT, "other-ovf.bin")
    open(px, "wb").write(Ox.data)
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--no-wait", px)
    check(rc == 1 and "belongs to the base image with CRC 12345678" in out and flash_of(fl) == f,
          "an overflow part of another build, alone: refused (status 1), nothing written")
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--no-wait", os.path.join(BUILD, "hmicro.uf2"), px)
    check(rc == 1 and "not two parts of one build" in out, "... and beside this build's base image: refused before the line is opened")
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--no-wait", "--erase-overflow")
    f = flash_of(fl)
    check(rc == 0 and f[hmflash.OVF_START:hmflash.WRITE_END] == b"\xff" * (hmflash.WRITE_END - hmflash.OVF_START) and region(f, A, CONFIRMED),
          "hmflash.py --erase-overflow: the area is blank, the base untouched")
    rc, out = run("--cmd", "%s run %s 1" % (FWSIM, fl), "--no-wait", os.path.join(OUT, "damaged.bin"))
    check(rc == 1 and "FAILED" in out, "a file that is not an image: status 1")
    rc, out = run("--cmd", "sleep 60", os.path.join(BUILD, "hmicro.bin"))
    check(rc == 2 and "no shell prompt and no flasher" in out, "a line on which nothing answers: status 2 and a message that says what to look at")
    rc, out = run("--dry-run")
    check(rc == 1 and "--tty DEV" in out, "no line and no file: the usage text, status 1")


unit()
sim_tests()
overflow_tests()
cli_tests()
print("test_hmflash: %d checks, %d failures" % (checks, fails))
sys.exit(min(fails, 100))
