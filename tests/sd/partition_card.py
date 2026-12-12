#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""partition_card.py BUILD_DIR MACHINE

A card as it is sold: a partition table (MBR) in sector 0 and the FAT32
volume in a partition (fs/fat.ad, fat_init).  Seen on the real Teensy 4.1,
2026-12-11: a new 32 GB card was "no FAT volume", because the driver took
sector 0 for the volume's boot sector.

Three emulator runs with cards made here (mtools for the volume, the table
written by this script):

  1  one FAT32 partition (type 0Ch) from sector 64: /sd is there, files are
     read, a file and a directory are written.  The card's sectors are saved
     (QMP pmemsave): the table and the gap before the partition are as they
     were, and mtools reads the new file in the partition
  2  a partition of type 07h (exFAT, what 64 GB cards are sold with): no
     /sd, and the kernel says why
  3  the volume in the table's third entry, behind a partition of another
     type: found

Exit status 0 if every check passed."""
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runlevel_card as rc  # noqa: E402  (the emulator run with a card; it reads BUILD_DIR and MACHINE itself)

B = sys.argv[1]
W = rc.W
SIZE = rc.SIZE
START = 64
fails = 0


def check(cond, msg):
    global fails
    print(("[part] ok: " if cond else "[part] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def entry(ptype, start, count):
    return struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", ptype, b"\xfe\xff\xff", start, count)


def card(path, entries, volume_at=None):
    """A card image of SIZE bytes: the table's entries, and a FAT32 volume with two files at sector volume_at."""
    img = bytearray(SIZE)
    table = b"".join(entries).ljust(64, b"\0")
    img[446:510] = table
    img[510:512] = b"\x55\xaa"
    if volume_at is not None:
        vol = path + ".vol"
        if os.path.exists(vol):
            os.unlink(vol)
        with open(vol, "wb") as f:
            f.truncate(SIZE - volume_at * 512)
        subprocess.run(["mformat", "-i", vol, "-F", "-c", "1", "-v", "PART", "::"], check=True)
        subprocess.run(["mcopy", "-i", vol, os.path.join(HERE, "readme.txt"), "::README.TXT"], check=True)
        subprocess.run(["mmd", "-i", vol, "::DOCS"], check=True)
        subprocess.run(["mcopy", "-i", vol, os.path.join(HERE, "readme.txt"), "::DOCS/COPY.TXT"], check=True)
        img[volume_at * 512:] = open(vol, "rb").read()
    open(path, "wb").write(img)
    return bytes(img)


def main():
    os.makedirs(W, exist_ok=True)
    readme = open(os.path.join(HERE, "readme.txt")).read()
    nsec = SIZE // 512

    print("[part] --- run 1: one FAT32 partition from sector %d" % START, flush=True)
    c1, c1after = os.path.join(W, "part1.img"), os.path.join(W, "part1-after.img")
    before = card(c1, [entry(0x0C, START, nsec - START)], START)
    r = rc.Run(c1)
    o = r.sh("cat /dev/sd/ctl ; ls /sd")
    check("state mounted at /sd" in o and "README.TXT" in o and "DOCS" in o, "/sd is mounted and lists the partition's root")
    o = r.sh("cat /sd/README.TXT ; cat /sd/DOCS/COPY.TXT")
    check(o.count(readme.strip()) == 2, "a file in the root and one in a directory read back whole")
    o = r.sh("echo written by the device > /sd/NEW.TXT ; mkdir /sd/MADE ; echo two > /sd/MADE/IN.TXT ; cat /sd/NEW.TXT /sd/MADE/IN.TXT ; echo st=$status")
    check("written by the device\ntwo\n" in o and "st=0" in o, "a file, a directory and a file in it written and read")
    check(r.end(c1after), "halt; the card's sectors saved from the emulator")
    after = open(c1after, "rb").read()
    check(after[:START * 512] == before[:START * 512], "the partition table and the %d sectors before the partition are untouched" % START)
    vol = c1after + ".vol"
    open(vol, "wb").write(after[START * 512:])
    m = subprocess.run(["mtype", "-i", vol, "::NEW.TXT"], capture_output=True, text=True)
    check(m.returncode == 0 and m.stdout == "written by the device\n", "the partition on the PC (mtools): NEW.TXT (%r)" % (m.stdout or m.stderr))
    m = subprocess.run(["mtype", "-i", vol, "::MADE/IN.TXT"], capture_output=True, text=True)
    check(m.returncode == 0 and m.stdout == "two\n", "... and MADE/IN.TXT (%r)" % (m.stdout or m.stderr))

    print("[part] --- run 2: a partition that is not FAT32 (type 07h)", flush=True)
    c2 = os.path.join(W, "part2.img")
    card(c2, [entry(0x07, START, nsec - START)])
    r = rc.Run(c2)
    o = r.sh("cat /dev/sd/ctl ; ls /sd ; grep fat: /dev/kmesg")
    check("state no FAT volume" in o and "README" not in o, "no /sd")
    check("fat: the partition is exFAT or NTFS (type 07h): not supported; format it FAT32" in o, "the kernel's log says what the card holds and what to do")
    check(r.end(), "halt")

    print("[part] --- run 3: the FAT32 partition is the table's third entry", flush=True)
    c3 = os.path.join(W, "part3.img")
    card(c3, [entry(0x83, 8, 16), entry(0, 0, 0), entry(0x0B, START, nsec - START)], START)
    r = rc.Run(c3)
    o = r.sh("cat /dev/sd/ctl ; cat /sd/README.TXT")
    check("state mounted at /sd" in o and readme.strip() in o, "found and read (type 0Bh, behind a Linux partition)")
    check(r.end(), "halt")
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as e:           # a run that did not answer
        print("[part] FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        code = 1
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
