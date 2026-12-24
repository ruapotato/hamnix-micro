#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""board_check_card.py BUILD_DIR MACHINE

tests/sd/board_check.py, the script David runs at the Teensy's prompt to try
the card's FAT driver on the real card, run here on the QEMU boards' card
(a FAT image in RAM), so that the script itself is known to work and to
end with "board-check: ok" on a driver that is right:

  1  the script copied to the build's card with mtools, `hamsh
     /sd/board_check.py`: its last line, no line of anything wrong; halt;
     the saved card on the PC: its folder is gone, fsck.fat finds nothing
  2  the script must also SEE a wrong file: a copy of it that adds one byte
     to one file between writing it and reading it back must name the
     file and end with "board-check: FAILED", status 1

Exit status 0 if every check passed."""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runlevel_card as rc  # noqa: E402

B = sys.argv[1]
W = os.path.join(B, "board-check")
rc.W = W
fails = 0


def check(cond, msg):
    global fails
    print(("[board] ok: " if cond else "[board] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def lines(o):
    return [l for l in o.split("\n") if l.startswith("board-check: ")]


def main():
    os.makedirs(W, exist_ok=True)
    card0, card1 = os.path.join(W, "card0.img"), os.path.join(W, "card1.img")
    shutil.copy(os.path.join(B, "sd.img"), card0)
    m = subprocess.run(["mcopy", "-i", card0, os.path.join(HERE, "board_check.py"), "::board_check.py"], capture_output=True, text=True)
    check(m.returncode == 0, "the script copied to the card with mtools (%s)" % m.stderr.strip())

    print("[board] --- run 1: the script on the build's card", flush=True)
    r = rc.Run(card0)
    o = r.sh("hamsh /sd/board_check.py ; echo st-$status", 900)
    ls = lines(o)
    for l in ls:
        print("[board]   " + l, flush=True)
    check(bool(ls) and ls[-1] == "board-check: ok" and "st-0" in o and not any("WRONG" in l for l in ls) and "Traceback" not in o,
          "hamsh /sd/board_check.py ends with \"board-check: ok\", status 0, nothing wrong (%r)" % (ls[-1:] or o[-300:]))
    want = ("sizes:", "pieces:", "again:", "gap:", "names:", "many:", "clean:")
    check(all(any(l.startswith("board-check: " + w) for l in ls) for w in want), "every part of it ran: %s" % " ".join(want))
    o = r.sh("ls /sd")
    check("board-check" not in o.replace("board_check.py", ""), "its folder /sd/board-check is gone")
    check(r.end(card1), "halt; the card saved")
    m = subprocess.run(["mdir", "-b", "-i", card1, "::"], capture_output=True, text=True)
    check(m.returncode == 0 and "board-check" not in m.stdout and "board_check.py" in m.stdout, "the saved card on the PC: the folder is gone, the rest is there")
    f = shutil.which("fsck.fat") or "/usr/sbin/fsck.fat"
    if os.path.exists(f):
        m = subprocess.run([f, "-n", card1], capture_output=True, text=True)
        # (the test card is smaller than FAT32's minimum, which fsck.fat says in three lines of every such card)
        bad = [l for l in m.stdout.split("\n") if l.strip() and not l.startswith("fsck.fat") and not (l.startswith(card1) and "clusters" in l)
               and "Filesystem is FAT32 according to" not in l and "less than the required minimum" not in l and "This may lead to problems" not in l]
        check(m.returncode == 0 and not bad, "fsck.fat -n on the card the script left: status 0 and not a word (%r)" % bad)
    else:
        print("[board] info: no fsck.fat on this PC", flush=True)

    print("[board] --- run 2: the script on a driver that is wrong", flush=True)
    # a script that passes whatever the card does proves nothing: the same
    # script with its pattern for one file changed by one byte after the
    # file was written must say which file and where
    src = open(os.path.join(HERE, "board_check.py")).read()
    mark = "    t1 = ms()\n    for i, n in enumerate(sizes):\n        same("
    assert src.count(mark) == 1
    broken = os.path.join(W, "board_check_wrong.py")
    open(broken, "w").write(src.replace(mark, "    t1 = ms()\n    f = open(W + '/s09.bin', 'ab') ; f.write(b'x') ; f.close()\n    for i, n in enumerate(sizes):\n        same("))
    card2 = os.path.join(W, "card2.img")
    shutil.copy(os.path.join(B, "sd.img"), card2)
    subprocess.run(["mcopy", "-i", card2, broken, "::wrong.py"], check=True)
    r = rc.Run(card2)
    o = r.sh("hamsh /sd/wrong.py ; echo st-$status", 900)
    ls = lines(o)
    check(bool(ls) and ls[-1].startswith("board-check: FAILED") and "st-1" in o and any("WRONG" in l and "s09.bin" in l for l in ls),
          "a file that is not what was written (one byte more) is found, named, and the script ends FAILED, status 1 (%r)" % [l for l in ls if "WRONG" in l][:2])
    r.end()

    print("[board] --- run 3: a file whose cluster chain ends before its size", flush=True)
    # 1,000 bytes on the card (two clusters of 512), 100,000 by its entry:
    # what David's card has in LOST.DIR.  wc and cat say so and fail.
    card3 = os.path.join(W, "card3.img")
    shutil.copy(os.path.join(B, "sd.img"), card3)
    f = os.path.join(W, "short.bin")
    open(f, "wb").write(b"0123456789" * 100)
    subprocess.run(["mcopy", "-i", card3, f, "::SHORT.BIN"], check=True)
    img = bytearray(open(card3, "rb").read())
    at = img.find(b"SHORT   BIN")
    assert at > 0 and int.from_bytes(img[at + 28:at + 32], "little") == 1000
    img[at + 28:at + 32] = (100000).to_bytes(4, "little")
    open(card3, "wb").write(img)
    r = rc.Run(card3)
    o = r.sh("wc -c /sd/SHORT.BIN ; echo wc-$status ; cat /sd/SHORT.BIN > /tmp/s ; echo cat-$status ; wc -c /tmp/s ; grep -c 'fat: the file at cluster' /dev/kmesg")
    ol = [l for l in o.split("\n") if l and not l.startswith("hamsh$") and l != "0 0 0"]
    check("wc-1" in o and "cat-1" in o and any("wc: cannot read /sd/SHORT.BIN" in l and "damaged" in l for l in ol) and any(l.startswith("1024 ") and "SHORT.BIN" in l for l in ol)
          and "1024 /tmp/s" in o and ol[-1:] == ["1"],
          "wc and cat of it: the 1,024 bytes that are there, then \"the file is damaged\", status 1; one line in /dev/kmesg (%r)" % ol[-7:])
    r.end()
    for p in rc.runs:
        if p.poll() is None:
            p.kill()
    print("[board] %d failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
