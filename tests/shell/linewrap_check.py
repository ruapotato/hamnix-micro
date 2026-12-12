#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""linewrap_check.py BUILD_DIR MACHINE

The shell's line editor and a line longer than the terminal is wide
(user/hamnix/hamsh.ad, _ed_redraw_rows; David, 2026-12-11: in flick's
terminal, 53 columns, a long line was painted again on a new row for every
key typed after it had wrapped).

The shell is told the width ($COLUMNS, as flick's terminal does) and long
lines are typed at it, key by key.  What it prints is given to a small
terminal here (CR, LF, ESC [ n A/B/C, ESC [ K, ESC [ J, and characters
that wrap at the right edge at once, as flick's terminal and the panel's
console do), of exactly that width, and the terminal's screen is looked at:

  1  a line of 150 characters typed in a terminal 40 wide: the screen holds
     the prompt and the line once, in rows of 39; the output follows on the
     next row
  2  the same checked after EVERY key: never more rows than the text needs
  3  keys in a long line: Home, text put in at the start, End, backspaces
     across a row's start, Ctrl-U; the line that runs is the edited one
  4  a text that fills its last row exactly: no empty row before the output
  5  history: Up brings a three-row line back, Down a short one: the long
     one's rows are cleared
  6  Ctrl-C in the middle of a three-row line: the next prompt is below it
  0  (first) without $COLUMNS the editor prints what it always did: CR, the
     prompt, the text, ESC [ K, CR, ESC [ n C; no cursor-up or line feed

Exit status 0 if every check passed."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sd"))
import runlevel_card as rc  # noqa: E402  (its Run: an emulator and a shell on its console)

B = sys.argv[1]
rc.W = os.path.join(B, "linewrap")
fails = 0


def check(cond, msg):
    global fails
    print(("[wrap] ok: " if cond else "[wrap] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


class Term:
    """A terminal COLS wide and endless downwards; a character written in the
    last column moves the cursor to the next row at once."""
    def __init__(self, cols):
        self.cols, self.rows, self.x, self.y, self.maxy = cols, [[]], 0, 0, 0
        self.pending = b""

    def row(self, y):
        while len(self.rows) <= y:
            self.rows.append([])
        return self.rows[y]

    def put(self, ch):
        r = self.row(self.y)
        while len(r) <= self.x:
            r.append(" ")
        r[self.x] = ch
        self.x += 1
        if self.x >= self.cols:
            self.x, self.y = 0, self.y + 1
            self.row(self.y)

    def feed(self, data):
        data = self.pending + data
        self.pending = b""
        i = 0
        while i < len(data):
            c = data[i]
            if c == 0x1b:
                m = re.match(rb"\x1b\[([0-9;?]*)([A-Za-z])", data[i:])
                if not m:
                    if len(data) - i < 12:
                        self.pending = data[i:]
                        return
                    i += 1
                    continue
                n = int(m.group(1)) if m.group(1).isdigit() else 1
                f = m.group(2)
                if f == b"A":
                    self.y = max(0, self.y - n)
                elif f == b"B":
                    self.y += n
                elif f == b"C":
                    self.x = min(self.cols - 1, self.x + n)
                elif f == b"K":
                    del self.row(self.y)[self.x:]
                elif f == b"J":
                    del self.row(self.y)[self.x:]
                    del self.rows[self.y + 1:]
                i += len(m.group(0))
                continue
            if c == 13:
                self.x = 0
            elif c == 10:
                self.y += 1
                self.row(self.y)
            elif c >= 32:
                self.put(chr(c))
            i += 1

    def text(self):
        return ["".join(r).rstrip() for r in self.rows]


def main():
    os.makedirs(rc.W, exist_ok=True)
    r = rc.Run(os.path.join(B, "sd.img"))

    def sync():
        """Up to a fresh prompt."""
        r.tr.write(b"echo sync-mark\r")
        r.tr.read_until(b"sync-mark\r\n", 20)
        r.tr.read_until(b"hamsh$ ", 20)

    def run(keys, cols):
        """Type keys (bytes) and Enter; the screen of a terminal cols wide from the prompt on."""
        sync()
        term = Term(cols)
        term.feed(b"hamsh$ ")
        for k in keys:
            r.tr.write(bytes([k]) if isinstance(k, int) else k)
        r.tr.write(b"\recho end-mark\r")
        raw = r.tr.read_until(b"end-mark\r\n", 60)
        raw = raw[:raw.rfind(b"hamsh$ ")] + b"hamsh$ "       # up to the prompt after the line's output
        term.feed(raw)
        return term.text(), raw

    # without COLUMNS: as it always was
    sync()
    line = "echo " + "".join("%02d-abcdefg" % i for i in range(14)) + " END"
    r.tr.write(line.encode())
    got = r.tr.read_until(b"\r\x1b[%dC" % (7 + len(line)), 30)
    r.tr.write(b"\x15")
    r.tr.read_until(b"\x1b[K\r", 20)
    lastp = got[got.rfind(b"\rhamsh$ "):]
    check(lastp == b"\rhamsh$ " + line.encode() + b"\x1b[K\r\x1b[%dC" % (7 + len(line)) and b"\n" not in got and b"\x1b[1A" not in got and re.search(rb"\x1b\[\d+A", got) is None,
          "without $COLUMNS (the console): the one-row editor, byte for byte: CR, prompt, text, ESC[K, CR, ESC[nC; no line feed, no cursor-up")

    W = 40
    r.sh("export COLUMNS=%d" % W)
    line = "echo " + "".join("%02d-abcdefg" % i for i in range(14)) + " END"
    full = "hamsh$ " + line
    want = [full[i:i + W - 1] for i in range(0, len(full), W - 1)]
    scr, raw = run(line.encode(), W)
    out = line[5:]
    check(scr[:len(want)] == want and scr[len(want)] == out[:W],
          "COLUMNS=40, %d characters typed: the screen holds the prompt and the line once, in %d rows of 39, the output on the next row (%r ...)"
          % (len(line), len(want), scr[:2]))

    # after every key
    sync()
    term = Term(W)
    term.feed(b"hamsh$ ")
    worst = 0
    okall = True
    first_bad = ""
    for i, ch in enumerate(line.encode()):
        r.tr.write(bytes([ch]))
        sofar = "hamsh$ " + line[:i + 1]
        # the repaint ends with the cursor parked: ESC [ n C, or a bare CR for column 0
        col = len(sofar) % (W - 1)
        end = (b"\r\x1b[%dC" % col) if col else b"\r"
        got = r.tr.read_until(end, 20) if col else r.tr.read_until(b"\n\x1b[K\r", 20)
        term.feed(got)
        exp = [sofar[j:j + W - 1].rstrip() for j in range(0, len(sofar), W - 1)]
        while exp and exp[-1] == "":
            exp.pop()
        have = [l for l in term.text()]
        while have and have[-1] == "":
            have.pop()
        worst = max(worst, len(have) - len(exp))
        if have != exp:
            if okall:
                first_bad = "after key %d: %r, not %r" % (i + 1, have[-2:], exp[-2:])
            okall = False
    r.tr.write(b"\x15")
    check(okall and worst == 0, "... and after every one of the %d keys the screen is the prompt and the text so far, never a row more (it was a new row for every key after the first %d) %s" % (len(line), W - 7, first_bad))

    # editing keys in a long line
    a = "echo " + "x" * 60 + "-tail"
    keys = [a.encode(), b"\x1b[H", b"\x1b[C" * 5, b"HEAD-", b"\x1b[F", b"\x7f" * 5, b"+end"]
    scr, raw = run(keys, W)
    res = "HEAD-" + "x" * 60 + "+end"
    fe = "hamsh$ echo " + res
    rows = [fe[i:i + W - 1] for i in range(0, len(fe), W - 1)]
    check(scr[:len(rows)] == rows and "".join(scr[len(rows):len(rows) + 2]) == res,
          "Home, five to the right, text put in, End, five backspaces, more text, in a line of three rows: the line that ran is the edited one, painted from its first row (%r)" % scr[:5])
    scr, raw = run([a.encode(), b"\x15", b"echo short"], W)
    check(scr[0] == "hamsh$ echo short" and scr[1] == "short" and scr[2].startswith("hamsh$"), "Ctrl-U in a two-row line: both rows cleared, the short line in their place (%r)" % scr[:3])

    # a text that fills its last row exactly
    n = 2 * (W - 1) - 7 - 5
    b = "echo " + "y" * n
    scr, raw = run(b.encode(), W)
    check(len(scr[0]) == W - 1 and len(scr[1]) == W - 1 and scr[2] == "y" * W and scr[3] == "y" * (n - W) and scr[4].startswith("hamsh$"),
          "a line that fills its second row to the last character: the output starts on the next row, no empty row between (%r)" % scr[2:5])

    # history
    long3 = "echo " + "h" * 90
    run(long3.encode(), W)
    run(b"echo two", W)
    # (the history now ends: long3, end-mark, sync-mark, echo two, end-mark, sync-mark)
    scr, raw = run([b"\x1b[A" * 6, b"\x1b[B" * 3], W)
    check(scr[0] == "hamsh$ echo two" and scr[1] == "two" and scr[2].startswith("hamsh$"),
          "Up six times (to the three-row line), Down three times (to a short one): the long line's rows are gone, the short one runs (%r)" % scr[:3])
    run(long3.encode(), W)
    scr, raw = run([b"\x1b[A" * 3], W)
    full3 = "hamsh$ " + long3
    check(scr[:3] == [full3[i:i + W - 1] for i in range(0, len(full3), W - 1)] and scr[3] == ("h" * 90)[:W],
          "Up to the three-row line and Enter: painted in three rows, run")

    # Ctrl-C from the middle
    sync()
    term = Term(W)
    term.feed(b"hamsh$ ")
    r.tr.write(long3.encode() + b"\x1b[H\x03")
    got = r.tr.read_until(b"^C\r", 20)
    r.tr.write(b"echo end-mark\r")
    got += r.tr.read_until(b"end-mark\r\n", 20)
    term.feed(got)
    scr = term.text()
    check(scr[:2] == [full3[:W - 1], full3[W - 1:2 * (W - 1)]] and scr[2].startswith(full3[2 * (W - 1):]) and scr[2].endswith("^C") and scr[3].startswith("hamsh$ echo end-mark"),
          "Ctrl-C with the cursor at the start of a three-row line: ^C after the line's end, the next prompt below it (%r)" % scr[2:4])

    r.end()
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as e:           # a run that did not answer
        print("[wrap] FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        code = 1
    finally:
        for p in rc.runs:
            if p.poll() is None:
                p.kill()
    sys.exit(code)
