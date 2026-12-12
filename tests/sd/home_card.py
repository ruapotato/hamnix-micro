#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""home_card.py BUILD_DIR MACHINE

The home directory on the card (docs/namespaces.md, "The home directory"):
on a board whose /home is memory (the Teensy 4.1: no flash file system), a
card mounted at boot carries it: the kernel makes /sd/home if the card has
none and binds it over /home before the first process starts.  (David,
2026-12-11: "a file written in the home directory doesn't seem to save".)

The QEMU boards' card is a FAT image loaded into RAM before the kernel
starts (as tests/sd/runlevel_card.py, whose emulator runs these are).
Three emulator runs:

  1  the build's card (no home on it): the boot line; ~ is /home is the
     card's /sd/home; a file, a file with a long name, directories (8.3,
     long, nested) made in ~; `ls` of a directory the device made does not
     list "." and ".."; names FAT cannot hold are refused.  The card's
     sectors are saved from the emulator's memory (QMP pmemsave)
  -  the saved card on the PC: mtools reads home/note.txt, lists the
     directories with their long names; fsck.fat finds nothing but the
     free-cluster summary the driver does not keep (docs/services.md)
  2  a new emulator with that card: the files are there, in ~; one more
     written; nothing is made twice
  3  no card: the boot line says /home is memory; a file written in ~ is
     there until the restart, as before; /sd does not exist
  4  a card with a FILE named home: /home stays memory, the boot line says
     why, the file is not touched

Exit status 0 if every check passed."""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import runlevel_card as rc  # noqa: E402  (its Run: an emulator with a card, a shell, the card saved at the end)

B = sys.argv[1]
W = os.path.join(B, "home-card")
rc.W = W
fails = 0


def check(cond, msg):
    global fails
    print(("[home] ok: " if cond else "[home] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def out(o):
    """What a command printed: the lines between its echo and the end mark's."""
    return [l for l in o.split("\n") if l and not l.startswith("hamsh$ ") and l != "0 0 0"]


def mt(*a):
    m = subprocess.run(list(a), capture_output=True, text=True)
    return m.returncode, m.stdout + m.stderr


def main():
    os.makedirs(W, exist_ok=True)
    card0 = os.path.join(B, "sd.img")
    card1, card2 = os.path.join(W, "card-after-run1.img"), os.path.join(W, "card-after-run2.img")
    c, o = mt("mdir", "-b", "-i", card0, "::home")
    check(c != 0, "the build's card has no home directory")

    print("[home] --- run 1: the build's card", flush=True)
    r = rc.Run(card0)
    check("home: /home is /sd/home, on the card" in r.boot and "in memory" not in r.boot,
          "boot: the kernel says once, before the shell's first line, that /home is /sd/home, on the card")
    o = out(r.sh("cd ; pwd ; echo $HOME ; ls /sd/home ; echo listed-$status"))
    # (.hamsh_history: the shell's history file, written as each line is entered since 2026-12-12)
    check(o == ["/home", "/home", ".hamsh_history", "listed-0"],
          "cd goes to /home ($HOME); /sd/home was made on the card and holds the shell's history file, nothing else (%r)" % o)
    o = out(r.sh("echo kept > ~/note.txt ; echo 'two words' > '/home/A long name, with a comma.text' ; cat /sd/home/note.txt ; ls ~"))
    check(o == ["kept", ".hamsh_history", "note.txt", "A long name, with a comma.text"],
          "a file written in ~ and one with a long name in /home are the card's: read back through /sd/home, listed in ~ (%r)" % o)
    o = out(r.sh("mkdir ~/src ~/src/deep '/home/My Projects' ~/notes.2026 ; echo in > '/home/My Projects/plan.txt' ; echo mk-$status ; ls ~ ; ls '/sd/home/My Projects' /home/src"))
    check(o == ["mk-0", ".hamsh_history", "note.txt", "A long name, with a comma.text", "src", "My Projects", "notes.2026",
                "/sd/home/My Projects:", "plan.txt", "/home/src:", "deep"],
          "mkdir in ~: an 8.3 name, a nested one, a long name with a space and a capital, a name with a long extension; "
          "none of the directories the device made lists \".\" or \"..\" (%r)" % o)
    o = out(r.sh("ls /sd/DOCS /sd/home/src/deep ; echo ls-$status"))
    check(o == ["/sd/DOCS:", "HELLO", "/sd/home/src/deep:", "ls-0"], "nor does a directory the PC made (mtools), nor an empty one (%r)" % o)
    o = out(r.sh("mkdir '/home/a:b' ; echo s1-$status ; mkdir /home/dot. ; echo s2-$status ; mkdir /home/src ; echo s3-$status ; mkdir /home/none/x ; echo s4-$status ; ls ~ | wc -l"))
    st = [l for l in o if l.startswith("s")]
    check(all(l[3:] != "0" for l in st) and len(st) == 4 and o[-1].split()[0] == "6",
          "a name FAT cannot hold (a colon, a dot at the end), one that exists, one without its parent: refused, nothing made (%r)" % st)
    o = out(r.sh("cd ~/src/deep ; pwd ; echo here > f ; cd ; cat src/deep/f ; rm ~/src/deep/f ; ls src/deep ; echo rm-$status"))
    check(o == ["/home/src/deep", "here", "rm-0"], "cd into a directory of the card's home, a file made and removed there by a relative name (%r)" % o)
    check(r.end(card1), "halt; the card's sectors saved from the emulator")

    c, o = mt("mtype", "-i", card1, "::home/note.txt")
    check(c == 0 and o == "kept\n", "the saved card on the PC (mtools): home/note.txt is \"kept\" (%r)" % o)
    c, o = mt("mtype", "-i", card1, "::home/My Projects/plan.txt")
    c2, o2 = mt("mtype", "-i", card1, "::home/A long name, with a comma.text")
    check(c == 0 and o == "in\n" and c2 == 0 and o2 == "two words\n", "... the file in the long-named directory and the long-named file, by their long names (%r, %r)" % (o, o2))
    c, o = mt("mdir", "-b", "-i", card1, "::home")
    names = sorted(l.strip() for l in o.split("\n") if l.strip())
    check(c == 0 and names == sorted(["::/home/.hamsh_history", "::/home/note.txt", "::/home/A long name, with a comma.text", "::/home/src/", "::/home/My Projects/", "::/home/notes.2026/"]),
          "... home holds what the device listed, the directories as directories (%r)" % names)
    fsck = shutil.which("fsck.fat") or "/usr/sbin/fsck.fat"
    if os.path.exists(fsck):
        c, o = mt(fsck, "-n", card1)
        bad = [l for l in o.split("\n") if l.strip() and not l.startswith("fsck.fat") and "Free cluster summary wrong" not in l
               and "Auto-correcting" not in l and "Leaving filesystem unchanged" not in l and "clusters" not in l
               and "Filesystem is FAT32 according to" not in l and "This may lead to problems" not in l]      # (the test card is smaller than FAT32's minimum: said of the build's card too)
        check(not bad, "fsck.fat -n on the saved card: nothing but the free-cluster summary (%r)" % bad)
    else:
        print("[home] info: no fsck.fat on this PC: the saved card's structure was not checked beyond mtools", flush=True)

    print("[home] --- run 2: a new emulator with that card", flush=True)
    r = rc.Run(card1)
    check("home: /home is /sd/home, on the card" in r.boot, "boot: /home is the card's again")
    o = out(r.sh("cat ~/note.txt ; cat '/home/My Projects/plan.txt' ; ls ~ ; ls /sd | grep -c home"))
    check(o == ["kept", "in", ".hamsh_history", "note.txt", "A long name, with a comma.text", "src", "My Projects", "notes.2026", "1"],
          "after a new boot the files written in ~ are there; the card has one home, not two (%r)" % o)
    o = out(r.sh("echo more >> ~/note.txt ; echo second > ~/second.txt ; cat ~/note.txt"))
    check(o == ["kept", "more"], "a line appended to the file of the first run, a second file written")
    check(r.end(card2), "halt; the card saved")
    c, o = mt("mtype", "-i", card2, "::home/note.txt")
    c2, o2 = mt("mtype", "-i", card2, "::home/second.txt")
    check(c == 0 and o == "kept\nmore\n" and c2 == 0 and o2 == "second\n", "the saved card on the PC: both runs' lines in home/note.txt, home/second.txt (%r, %r)" % (o, o2))

    print("[home] --- run 3: no card", flush=True)
    r = rc.Run(None)
    check("home: /home is in memory (no card): what is saved there is lost at a restart" in r.boot and "on the card" not in r.boot,
          "boot: the kernel says once that /home is in memory and what that means")
    o = out(r.sh("cd ; pwd ; echo ram > ~/note.txt ; cat /home/note.txt ; ls ~ ; ls /sd ; echo sd-$status"))
    check(o[:5] == ["/home", "ram", ".hamsh_history", "note.txt"] + o[4:5] and o[-1] != "sd-0" and "kept" not in o,
          "without a card ~ is /home in memory, as before: a file written there is read back; there is no /sd (%r)" % o)
    r.end()

    print("[home] --- run 4: a card with a FILE named home", flush=True)
    card4 = os.path.join(W, "card-home-file.img")
    shutil.copyfile(card0, card4)
    c, o = mt("mcopy", "-i", card4, os.path.join(HERE, "readme.txt"), "::home")
    r = rc.Run(card4)
    check(c == 0 and "home: /home is in memory (/sd/home could not be made on the card: is it full, is home a file?): what is saved there is lost at a restart" in r.boot,
          "boot: the card's home is a file: the kernel says /home is memory and why")
    o = out(r.sh("echo ram > ~/x ; cat /home/x ; wc -l < /sd/home ; ls /sd | grep -c home"))
    check(o[0] == "ram" and o[-1] == "1" and o[1].split()[0] == "2", "~ is memory, the file named home on the card is as it was (%r)" % o)
    r.end()
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as e:           # a run that did not answer
        print("[home] FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        code = 1
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
