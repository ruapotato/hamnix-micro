#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""history_card.py BUILD_DIR MACHINE

The shell's history file is written as each line is entered (David,
2026-12-12: "when interactive, save after every command"): a board that is
switched off, not shut down, has its history at the next boot.  Until then
hamsh wrote ~/.hamsh_history only when a shell ended.

The QEMU boards' card is a FAT image loaded into RAM before the kernel
starts (as tests/sd/home_card.py); /home is the card's /sd/home.  Runs:

  1  lines typed at the prompt; `hamsh -c` and a script (they write no
     history); three more shells, each fed 15 lines, beside the console's
     (every line whole and there once: in this emulator a shell fed by a
     pipe takes its lines in one burst, so the four seldom mix); two
     programs appending 200 lines each to one file on the card with `>>`,
     taking turns at the processor (the kernel's append, which the history
     file relies on: each write at the end the file has then).  Then the emulator is STOPPED where it
     stands: no exit, no halt.  The card's sectors are saved from its memory
  -  the saved card on the PC: mtools reads home/.hamsh_history
  2  a new emulator with that card: Up recalls the last line typed before
     the stop, `history` lists the lines; 130 more lines typed: the file is
     cut (96 lines at most, the newest kept, each whole); stopped again
  3  a third emulator with that card: Up, and the file's length
  4  no card (/home is memory): the file is written there the same way,
     and cut the same way

Exit status 0 if every check passed."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runlevel_card as rc  # noqa: E402  (its Run: an emulator with a card and a shell)

B = sys.argv[1]
W = os.path.join(B, "history-card")
rc.W = W
fails = 0
HF = "::home/.hamsh_history"


def check(cond, msg):
    global fails
    print(("[hist] ok: " if cond else "[hist] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1
    return cond


def out(o):
    """What a command printed: the lines between its echo and the end mark's."""
    return [l for l in o.split("\n") if l and not l.startswith("hamsh$ ") and l != "0 0 0"]


def power_off(r, save=None):
    """The emulator stopped where it stands (no `exit`, no `halt`: the shell
    is at its prompt), the card's sectors saved, the emulator ended."""
    q = socket.socket(socket.AF_UNIX)
    q.connect(r.sock)
    f = q.makefile("rw")
    f.readline()

    def cmd(c, **a):
        f.write(json.dumps({"execute": c, "arguments": a}) + "\n")
        f.flush()
        while True:
            x = json.loads(f.readline())
            if "return" in x or "error" in x:
                return x
    cmd("qmp_capabilities")
    cmd("stop")
    x = {"return": 0}
    if save:
        x = cmd("pmemsave", val=rc.BASE, size=rc.SIZE, filename=os.path.abspath(save))
    try:
        cmd("quit")
    except Exception:
        pass
    q.close()
    r.tr.proc.wait(timeout=20)
    return "return" in x


def card_file(card):
    m = subprocess.run(["mtype", "-i", card, HF], capture_output=True)
    return m.returncode, m.stdout.decode("latin-1")


def jobs_done(r):
    """Wait for the background jobs to end.  (The same line again and again:
    the history keeps a repeat of the line before once.)"""
    for _ in range(120):
        r.tr.write(b"jobs ; echo jobs-end\r")
        o = r.tr.read_until(b"\njobs-end\r\n", 30).decode("latin-1").replace("\r", "")
        r.tr.read_until(b"hamsh$ ", 30)
        o = out(o[o.index("\n"):])
        if o == ["jobs-end"]:
            break
        time.sleep(0.25)
    return o


def typed_many(r, lines):
    """Lines typed one after the other, the prompt awaited after each."""
    for l in lines:
        r.tr.write(l.encode() + b"\r")
        r.tr.read_until(b"\n" + l.split(" ", 1)[1].encode() + b"\r\n", 30)
        r.tr.read_until(b"hamsh$ ", 30)


def main():
    os.makedirs(W, exist_ok=True)
    card0 = os.path.join(B, "sd.img")
    card1, card2 = os.path.join(W, "card-after-run1.img"), os.path.join(W, "card-after-run2.img")

    print("[hist] --- run 1: the build's card; lines typed, then the emulator stopped without exit or halt", flush=True)
    r = rc.Run(card0)
    check("home: /home is /sd/home, on the card" in r.boot, "boot: /home is the card's /sd/home")
    r.sh("echo hist-one")
    o = out(r.sh("cat ~/.hamsh_history"))
    check(o == ["echo hist-one", "wc < /dev/null", "cat ~/.hamsh_history"],
          "the file has each line as soon as it is entered, the line that reads it too (%r)" % o)
    r.sh("echo hist-one")
    r.sh("hamsh -c 'echo not-kept-dash-c'")
    o = out(r.sh("echo 'echo not-kept-script' > /tmp/s.sh ; hamsh /tmp/s.sh"))
    check(o == ["not-kept-script"], "a script runs (%r)" % o)
    h = out(r.sh("cat ~/.hamsh_history"))
    check(not [l for l in h if l.startswith("echo not-kept")] and "hamsh -c 'echo not-kept-dash-c'" in h,
          "`hamsh -c` and a script write no history of their own (the lines that started them are there)")
    check(h.count("echo hist-one") == 2 and h.count("wc < /dev/null") == 5,
          "a line typed again after another is kept again; only a repeat of the line just before is not (as in the ring)")

    # three shells beside the console's, each fed 25 lines of its own length
    names = {"a": "ha-%d", "b": "shell-b-%d-with-a-longer-line", "c": "the-third-shell-types-the-longest-lines-of-all-%d-0123456789-0123456789"}
    # (each line counts to 400 first, in the shell itself: the three take
    # turns at the processor while they run, so their lines mix in the file)
    for k, pat in names.items():
        r.sh("for i in range(15) { echo \"for j in range(400) { x = j } ; echo %s\" >> /tmp/%s }" % (pat.replace("%d", "$i"), k))
    o = out(r.sh("wc -l /tmp/a /tmp/b /tmp/c"))
    check(len(o) >= 3 and all(x.split()[0] == "15" for x in o[:3]), "three files of 15 commands each (%r)" % o)
    for k in names:
        r.tr.write(b"cat /tmp/%s | hamsh > /tmp/o%s &\r" % (k.encode(), k.encode()))
        r.tr.read_until(b"hamsh$ ", 30)
    typed_many(r, ["echo console-%d" % i for i in range(8)])
    o = jobs_done(r)
    check(o == ["jobs-end"], "the three shells have ended (%r)" % o[:4])
    h = out(r.sh("cat ~/.hamsh_history"))
    want = ["for j in range(400) { x = j } ; echo " + (pat % i) for pat in names.values() for i in range(15)] + ["echo console-%d" % i for i in range(8)]
    missing = [w for w in want if h.count(w) != 1]
    known = set(want) | {"wc < /dev/null", "jobs ; echo jobs-end", "cat ~/.hamsh_history", "echo hist-one"}
    broken = [l for l in h if l not in known and not l.startswith(("for i in range(15) {", "wc -l", "cat /tmp/", "hamsh ", "echo 'echo not"))]
    check(not missing, "four shells writing one file: each of the 53 lines is in it once (%d are not: %r)" % (len(missing), missing[:3]))
    check(not broken, "... and every line of the file is a line that was typed, whole (%r)" % broken[:3])
    order = [l.split("echo ")[1][:3] for l in h if l in want]
    runs_ = 1 + sum(1 for i in range(1, len(order)) if order[i] != order[i - 1])
    print("[hist] info: the four shells' lines lie in %d runs in the file (4 would be one shell after the other)" % runs_, flush=True)

    # the kernel's append, on the card: two programs, one file
    r.sh("echo 'for i in range(200) { echo first-writer-line-$i >> /sd/home/ap.txt }' > /tmp/w1.sh ; "
         "echo 'for i in range(200) { echo the-second-writer-has-longer-lines-$i >> /sd/home/ap.txt }' > /tmp/w2.sh ; "
         "echo 'hamsh /tmp/w1.sh &' > /tmp/two.sh ; echo 'hamsh /tmp/w2.sh &' >> /tmp/two.sh")
    r.sh("source /tmp/two.sh")
    o = jobs_done(r)
    a = out(r.sh("cat /sd/home/ap.txt"))
    wa = ["first-writer-line-%d" % i for i in range(200)] + ["the-second-writer-has-longer-lines-%d" % i for i in range(200)]
    runs_ = 1 + sum(1 for i in range(1, len(a)) if a[i][:5] != a[i - 1][:5])
    print("[hist] info: the two writers' lines lie in %d runs in the file (2 would be one program after the other)" % runs_, flush=True)
    check(sorted(a) == sorted(wa), "two programs appending to one file on the card (>>): 400 whole lines, none lost (%d lines, %d not as written)"
          % (len(a), len([l for l in a if l not in wa])))
    r.sh("echo the-last-line-before-the-power-went")
    check(power_off(r, card1), "the emulator stopped at the prompt (no exit, no halt); the card's sectors saved")

    c, t = card_file(card1)
    cl = t.split("\n")
    check(c == 0 and t.endswith("echo the-last-line-before-the-power-went\nwc < /dev/null\n") and "echo console-7" in cl,
          "the saved card on the PC (mtools): home/.hamsh_history holds the lines, the last one typed at its end")
    fsck = shutil.which("fsck.fat") or "/usr/sbin/fsck.fat"
    if os.path.exists(fsck):
        m = subprocess.run([fsck, "-n", card1], capture_output=True, text=True)
        bad = [l for l in (m.stdout + m.stderr).split("\n") if l.strip() and not l.startswith("fsck.fat") and "Free cluster summary wrong" not in l
               and "Auto-correcting" not in l and "Leaving filesystem unchanged" not in l and "clusters" not in l
               and "Filesystem is FAT32 according to" not in l and "This may lead to problems" not in l]      # (as tests/sd/home_card.py)
        check(not bad, "fsck.fat -n on the card of a machine stopped in mid-use: nothing but the free-cluster summary (%r)" % bad)
    else:
        print("[hist] info: no fsck.fat on this PC: the saved card's structure was not checked beyond mtools", flush=True)

    print("[hist] --- run 2: a new emulator with that card", flush=True)
    r = rc.Run(card1)
    r.tr.write(b"\x1b[A\x1b[A\r")
    o = r.tr.read_until(b"\nthe-last-line-before-the-power-went\r\n", 30).decode("latin-1")
    check("the-last-line-before-the-power-went" in o, "Up twice and Enter: the line typed before the stop is recalled and runs")
    r.tr.read_until(b"hamsh$ ", 30)
    o = out(r.sh("history | grep -c console-"))
    check(o == ["9"], "`history` lists the lines of the boot before (8 with console- in them, and this one: %r)" % o)
    typed_many(r, ["echo cut-%d" % i for i in range(130)])
    h = out(r.sh("cat ~/.hamsh_history"))
    cut = [l for l in h if l.startswith("echo cut-")]
    check(len(h) <= 97 and len(h) >= 48, "130 more lines typed: the file was cut and holds %d lines (48 to 97)" % len(h))
    check(cut == ["echo cut-%d" % i for i in range(130 - len(cut), 130)] and len(cut) >= 46,
          "... the newest ones, in the order typed, each whole (%d of them, cut-%d to cut-129)" % (len(cut), 130 - len(cut)))
    check(power_off(r, card2), "stopped again; the card saved")
    c, t = card_file(card2)
    check(c == 0 and t.endswith("echo cut-129\ncat ~/.hamsh_history\nwc < /dev/null\n") and len(t.split("\n")) <= 98,
          "the saved card (mtools): the file ends with the last lines typed, %d lines" % (len(t.split("\n")) - 1))

    print("[hist] --- run 3: a third emulator with that card", flush=True)
    r = rc.Run(card2)
    o = out(r.sh("history | grep -c cut- ; ls /sd/home"))
    check(o[:1] == ["46"] or (o and o[0].isdigit() and 40 <= int(o[0]) <= 48), "the ring was loaded from the cut file (%r lines with cut- in them)" % o[:1])
    check(".hamsh_history" in o and "ap.txt" in o, "the file is one entry of /sd/home (%r)" % o[1:])
    check(r.end(), "halt")

    print("[hist] --- run 4: no card: /home is memory", flush=True)
    r = rc.Run(None)
    check("home: /home is in memory" in r.boot, "boot: /home is in memory")
    typed_many(r, ["echo mem-%d" % i for i in range(110)])
    h = out(r.sh("cat /home/.hamsh_history"))
    cut = [l for l in h if l.startswith("echo mem-")]
    check(48 <= len(h) <= 97 and cut == ["echo mem-%d" % i for i in range(110 - len(cut), 110)],
          "110 lines typed: the file in memory is written and cut the same way (%d lines, the newest)" % len(h))
    r.sh("echo mem-last")
    r.tr.write(b"exit\r")
    r.tr.read_until(b"ed-readline-first", 60)
    r.tr.write(b"\x1b[A\x1b[A\x1b[A\r")
    o = r.tr.read_until(b"\nmem-last\r\n", 30).decode("latin-1")
    check("mem-last" in o, "exit: the next shell recalls the line before it with Up (the file is not written at exit any more: it was there)")
    r.tr.read_until(b"hamsh$ ", 30)
    check(r.end(), "halt")
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        rcode = main()
    except Exception as e:           # a run that did not answer
        print("[hist] FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        rcode = 1
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(rcode)
