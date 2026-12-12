#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""subshell_test.py --elf ELF --img CARD [--machine M] [--sdaddr A] [--out DIR]

A shell started from the shell's prompt (`hamsh`, `newshell USER`) is a
nested shell, as sh inside sh is (David, 2026-12-09; handbook 8.6a):

  * it prints a prompt and nothing else: no bring-up marks, no banner, no
    "shell ready" line; what is typed after `hamsh` and Enter is its input;
  * it has the parent's environment (SHLVL one higher), the parent's
    history, window size and namespace; a bind in it is not the parent's;
  * Ctrl-C at its prompt is a key of its line editor, ends the program it
    runs, interrupts its own loop; the shells above are not touched;
  * `exit N` and Ctrl-D on an empty line give the parent the status;
  * several deep; when memory does not allow another the error says so and
    the shell that asked goes on;
  * afterwards the first shell's terminal is as it was (raw mode, window),
    and the history file holds whole lines.

Every wait is for something the device prints (the emulator counts
instructions for its clock: -icount), never for a time of the PC's.
Prints "[subshell] ok:" / "FAIL:" lines; exit status 1 on any failure.
"""
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pycompat"))
from qemush import Emu  # noqa: E402

opt = {"elf": None, "img": None, "machine": "mps2-an500", "sdaddr": "0x20200000", "out": None}
args = sys.argv[1:]
while args:
    a = args.pop(0)
    if a.startswith("--") and a[2:] in opt and args:
        opt[a[2:]] = args.pop(0)
    else:
        sys.exit(__doc__)
if not opt["elf"] or not opt["img"]:
    sys.exit(__doc__)

fails = 0
LIMIT = float(os.environ.get("SUBSHELL_LIMIT", "240"))


def check(cond, what):
    global fails
    if cond:
        print("[subshell] ok: " + what, flush=True)
    else:
        fails += 1
        print("[subshell] FAIL: " + what, flush=True)
    return cond


def text(b):
    # what a terminal would show of it, as lines: the redraws of a line
    # being typed (CR, the prompt, the line so far) leave the last one
    t = bytes(b).decode("utf-8", "replace")
    t = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", t)
    out = []
    for l in t.replace("\r\n", "\n").split("\n"):
        segs = [x for x in l.split("\r") if x]
        out.append(segs[-1].rstrip() if segs else "")
    return "\n".join(out)


emu = Emu(opt["elf"], opt["machine"], opt["img"], sdaddr=opt["sdaddr"], icount=True)


def typed(keys, want, limit=None, prompt=True):
    """Type keys; wait for the regex `want` (multi-line) in what is shown
    from here on, and then (prompt) for the shell's next prompt: a key
    typed before it could meet the end of the command that is finishing (a
    Ctrl-C then ends the last stage of a pipeline, and is no key).
    Returns the text, or None."""
    p0 = len(emu.buf)
    emu.send(keys if isinstance(keys, bytes) else keys.encode() + b"\r")
    rx = re.compile(want, re.M)
    end = time.time() + (limit or LIMIT)
    found = None
    while True:
        if found is None:
            t = text(emu.buf[p0:])
            if rx.search(t):
                found = t
        if found is not None and (not prompt or bytes(emu.buf[-7:]) == b"hamsh$ "):
            return found
        if time.time() > end or emu.p.poll() is not None:
            return None
        emu.pump(0.05)


def level():
    t = typed("echo \"lvl-$SHLVL-\"", r"^lvl-(\d+)-$")
    m = re.search(r"^lvl-(\d+)-$", t or "", re.M)
    return int(m.group(1)) if m else -1


try:
    if not emu.start():
        check(False, "the shell did not answer")
        raise SystemExit
    # ---- the first shell ----
    check(level() == 1, "the first shell: SHLVL is 1")
    typed("export FOO=bar ; echo size 100 30 > /dev/wctl ; echo \"set-$status-\"", r"^set-0-$")
    t = typed("cat /proc/console | grep mode ; echo m-done-", r"^m-done-$") or ""
    m = re.search(r"^mode:\s+(\S+)$", t, re.M)
    mode0 = m.group(1) if m else None
    # Ctrl-C the moment a program has answered: it is on its way to its next
    # read then, and until 2026-12-09 it could go to sleep there with the
    # Ctrl-C already taken (kernel/syscall.ad), the shell waiting for it
    # until another key came.  (This test types that way everywhere.)
    n = 0
    for _ in range(6):
        if typed(b"cat\rtyped to cat\r", r"^typed to cat$", prompt=False) is None:
            break
        if typed(b"\x03", r"\^C", limit=60) is None:
            emu.send(b"\r")
            break
        n += 1
    check(n == 6, "Ctrl-C typed the moment a program (cat) has answered a line ends it, six times of six (%d)" % n)

    typed("echo hist-from-parent", r"^hist-from-parent$")

    # ---- a nested shell: a prompt and nothing else; typed ahead ----
    p0 = len(emu.buf)
    emu.send(b"hamsh\r")
    t = typed("echo \"sub-$SHLVL-$FOO-\"", r"^sub-(\d*)-(\w*)-$")
    shown = text(emu.buf[p0:])
    check(t is not None and "sub-2-bar-" in t, "`hamsh` at the prompt: the line typed right behind it (no wait) is answered by the new shell: SHLVL 2, the exported FOO is in its environment")
    check("[hamsh" not in shown and "Hamnix shell" not in shown and "shell ready" not in shown,
          "... which printed no bring-up marks, no banner and no 'shell ready' line: only its prompt")
    lines = [l for l in shown.split("\n") if l.strip()]
    check(len(lines) >= 3 and lines[0] == "hamsh$ hamsh" and lines[1].startswith('hamsh$ echo "sub-'),
          "... the screen: the command, then the new shell's prompt with the next line (%r)" % lines[:3])
    # the parent's history is the new shell's: three lines up, Enter
    t = typed(b"\x1b[A\x1b[A\x1b[A\r", r"^hist-from-parent$")
    check(t is not None, "history: Up three times recalls the line typed at the parent (echo hist-from-parent) and runs it")
    t = typed("cat /dev/wctl ; echo size 90 20 > /dev/wctl ; cat /dev/wctl ; echo w-done-", r"^w-done-$") or ""
    check("100 30\n90 20\n" in t, "/dev/wctl: the parent's window (100 30) is the new shell's; it sets its own (90 20)")
    t = typed("bind /tmp /mnt/sub ; ls /mnt/sub > /dev/null ; echo \"bind-$status-\" ; cat /proc/self/ns | grep -c /mnt/sub", r"^bind-\d+-\n\d+$") or ""
    check("bind-0-\n1" in t, "a bind in the nested shell is in its namespace")

    # ---- Ctrl-C ----
    typed(b"abc\x03", r"\^C")
    check(level() == 2, "Ctrl-C at the nested shell's prompt gives up the line; the shell is still there (SHLVL 2)")
    # a program that reads the terminal: it has answered a line, so it runs
    t = typed(b"cat\rtyped to cat\r", r"^typed to cat$", prompt=False)
    ok = t is not None
    t = typed(b"\x03", r"\^C")
    t2 = typed("echo \"st-$status-$SHLVL-\"", r"^st-\d+-\d+-$") or ""
    check(ok and t is not None and "st-130-2-" in t2, "Ctrl-C ends the program the nested shell runs (cat, status 130), not the shell (%s)" % t2.strip().split("\n")[-1])
    # (a command first: what the language prints itself is held back while a loop runs)
    t = typed('echo "loop"-on ; while True { x = 1 }', r"^loop-on$", prompt=False)
    ok = t is not None
    t = typed(b"\x03", r"^KeyboardInterrupt$")
    check(ok and t is not None and level() == 2, "Ctrl-C in the nested shell's own loop: KeyboardInterrupt there, and its prompt again")
    t = typed(b"\x1a", r"", prompt=False) is not None and typed("echo \"z-$SHLVL-\"", r"^z-2-$")
    check(t is not None, "Ctrl-Z at its prompt does nothing")
    # a background job of the nested shell is not the terminal's foreground
    t = typed("sleep 300 &", r"^\[1\] \d+$")
    typed(b"\x03", r"\^C")
    t2 = typed("jobs ; echo j-done-", r"^j-done-$") or ""
    check(t is not None and re.search(r"^\[1\].*Running.*sleep 300", t2, re.M) is not None, "a background job of the nested shell runs on through a Ctrl-C at the prompt")
    t = typed("kill %1 ; echo \"k-$status-\"", r"^k-\d+-\n\[1\].*Done.*sleep 300$") or ""
    check("k-0-" in t, "... and `kill %1` ends it (its Done line at the next prompt)")

    # ---- deeper; exit and Ctrl-D give the status ----
    emu.send(b"hamsh\rhamsh\r")
    check(level() == 4, "two more, typed one behind the other: SHLVL 4")
    t = typed(b"exit 3\recho \"got-$status-$SHLVL-\"\r", r"^got-\d*-\d+-$") or ""
    check("got-3-3-" in t, "`exit 3`: the parent (SHLVL 3) has status 3")
    t = typed(b"false\r\x04echo \"eof-$status-$SHLVL-\"\r", r"^eof-\d*-\d+-$") or ""
    check("eof-1-2-" in t, "Ctrl-D on an empty line ends a nested shell with the last command's status (false: 1), back at SHLVL 2")

    # ---- as deep as memory allows ----
    deep = 2
    said = None
    for _ in range(40):
        p0 = len(emu.buf)
        emu.send(b"hamsh\r")
        n = level()
        if n != deep + 1:
            said = text(emu.buf[p0:])
            break
        deep = n
    msg = [l for l in (said or "").split("\n") if re.search(r"memory|RAM", l, re.I)]
    check(said is not None and deep >= 3, "nested until memory ran out: %d shells deep" % deep)
    check(bool(msg) and level() == deep, "the one too many: a message that names the reason (%r), and the shell that asked goes on" % (msg[0] if msg else said))
    while deep > 2:
        emu.send(b"exit\r")
        deep -= 1
    check(level() == 2, "all of them left again with `exit`: SHLVL 2")
    # ---- history: what was typed in a shell below is kept by the one above ----
    emu.send(b"hamsh\r")
    typed("echo zq-typed-two-below", r"^zq-typed-two-below$")
    emu.send(b"exit\r")
    typed("echo zq-typed-one-below", r"^zq-typed-one-below$")
    t = typed(b"\x1b[A\x1b[A\x1b[A\r", r"^zq-typed-two-below$")
    check(t is not None and level() == 2, "history: back from a nested shell, Up recalls the line typed in it (three up: echo zq-typed-two-below)")

    # ---- back in the first shell ----
    t = typed(b"exit 7\recho \"back-$status-$SHLVL-\"\r", r"^back-\d*-\d+-$") or ""
    check("back-7-1-" in t, "`exit 7` in the nested shell: the first shell goes on, with status 7")
    # (the end mark is not the tail of the command as typed: on the Teensy's image the line editor wraps this line at the
    # window's 100 columns, and a row of the echo that read "p-done-" was taken for the answer)
    t = typed("cat /dev/wctl ; cat /proc/self/ns | grep -c /mnt/sub ; cat /proc/console | grep mode ; echo \"p-done-$SHLVL-\"", r"^p-done-1-$") or ""
    m = re.search(r"^mode:\s+(\S+)$", t, re.M)
    check("100 30\n0\n" in t, "the first shell's window size is as it was (100 30), and the nested shell's bind is not in its namespace")
    check(m is not None and m.group(1) == mode0, "the console's mode is as it was (%s)" % mode0)
    t = typed(b"cho \"editing-works-$SHLVL-\"\x01e\r", r"^editing-works-1-$")
    check(t is not None, "the first shell's line editor works as before (raw mode: Ctrl-A, a character put in front)")
    t = typed("cat $HOME/.hamsh_history ; echo h-done-", r"^h-done-$") or ""
    # (the lines between the command and its end mark: under load the next
    # prompt can be in the same piece of output as the mark)
    hl = [l for l in t.split("\nh-done-")[0].split("\n")[1:] if l]
    whole = [l for l in hl if re.match(r"^(echo |cat|hamsh$|exit|false$|bind |export |print\(|sleep |jobs |kill |abc$|parentok |zq)", l)]
    check(len(hl) >= 8 and len(whole) == len(hl) and "exit 7" in hl,
          "the history file after all of them: %d lines, each a whole line that was typed" % len(hl))
    # (the file holds the last 48 lines: the first lines of this test have left it)
    def at(l):
        return hl.index(l) if l in hl else -1
    a, b, c = at("echo zq-typed-two-below"), at("echo zq-typed-one-below"), at("exit 7")
    check(0 <= a < b < c, "... with the lines typed two shells below and one below, in the order typed: a nested shell's lines are not lost when its parent writes the file (%d %d %d)" % (a, b, c))

    # ---- newshell ----
    p0 = len(emu.buf)
    emu.send(b"newshell live\r")
    n = level()
    shown = text(emu.buf[p0:])
    check(n == 2 and "[hamsh" not in shown and "Hamnix shell" not in shown, "`newshell live`: a nested shell too (SHLVL 2), only a prompt")
    typed(b"\x03", r"\^C")
    check(level() == 2, "... Ctrl-C at its prompt leaves it there")
    emu.send(b"\x04")
    check(level() == 1, "... Ctrl-D ends it: the first shell again")
finally:
    emu.stop()
    if opt["out"]:
        os.makedirs(opt["out"], exist_ok=True)
        with open(os.path.join(opt["out"], "console.log"), "wb") as f:
            f.write(emu.buf)
print("[subshell] %s" % ("all checks passed" if fails == 0 else "%d FAILED" % fails))
sys.exit(1 if fails else 0)
