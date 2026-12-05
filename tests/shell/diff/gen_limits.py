#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""gen_limits.py DIR      write the limit sessions (DIR/limit-NAME.ses) and
                          DIR/limits.spec

One session for each limit of the shell: it tries the thing at a ladder of
sizes (40 variables, 100, 200 ...).  limits.spec says, for every try, which
command's block of the transcript shows that it worked and the text that
must be in it.  limits_table.py turns the transcripts of two systems into a
table: the largest size that worked on each, and every size that worked on
the first and not on the second."""
import json, os, sys

D = sys.argv[1]
os.makedirs(D, exist_ok=True)
spec = {}


class Ses:
    def __init__(self, name, what):
        self.name, self.lines, self.k, self.tries = name, [], 0, []
        spec[name] = {"what": what, "tries": self.tries}

    def cmd(self, c):               # a marked command; returns its number
        assert len(c) <= 2000
        self.lines.append(c); self.k += 1
        return self.k

    def raw(self, l):
        self.lines.append(l)

    def check(self, size, c, regex):
        self.tries.append([size, self.cmd(c), regex])

    def done(self):
        open(os.path.join(D, "limit-%s.ses" % self.name), "w").write(
            "# made by gen_limits.py: %s\n" % spec[self.name]["what"] + "\n".join(self.lines) + "\n")


s = Ses("line", "characters in one typed line")
for n in (100, 250, 400, 480, 500, 505, 510, 511, 600, 1000, 1500, 2000):
    s.cmd('x = "' + "a" * (n - 6) + '"')
    s.check(n, "n = len(x) ; echo LINE $n", r"^LINE %d$" % (n - 6))
    s.cmd("x = 0")
s.done()

s = Ses("argv", "words of one command (a program)")
for n in (8, 16, 32, 48, 60, 62, 63, 64, 65, 100, 150, 200):
    s.check(n, "/bin/echo" + " a" * n + " | wc -w", r"^\s*%d\s*$" % n)
s.done()

s = Ses("argv-builtin", "words of one command (a built-in)")
for n in (8, 16, 32, 48, 60, 62, 63, 64, 65, 100, 150, 200):
    s.check(n, "echo" + " a" * n + " | wc -w", r"^\s*%d\s*$" % n)
s.done()

s = Ses("vars", "variables")
have = 0
for n in (40, 100, 200, 230, 250, 300, 500, 1000):
    while have < n:
        m = min(n, have + 25)
        s.cmd(" ; ".join("v%d = %d" % (i, i) for i in range(have, m))); have = m
    s.check(n, "echo VARS $v%d $v0" % (n - 1), r"^VARS %d 0$" % (n - 1))
s.done()

s = Ses("funcs", "functions (def)")
have = 0
for n in (4, 8, 12, 14, 15, 16, 17, 24, 32, 64, 128):
    while have < n:
        m = min(n, have + 4)
        s.cmd(" ; ".join("def f%d() { return %d }" % (i, i) for i in range(have, m))); have = m
    s.cmd("r = -1")
    s.cmd("r = f%d() + f0()" % (n - 1))
    s.check(n, "echo FN $r", r"^FN %d$" % (n - 1))
s.done()

s = Ses("list", "elements of one list")
for n in (50, 100, 200, 240, 300, 500, 1000, 2000, 3500):
    s.cmd("n = -1")
    s.cmd("x = list(range(%d)) ; n = len(x)" % n)
    s.check(n, "echo LIST $n", r"^LIST %d$" % n)
    s.cmd("x = 0")
s.done()

s = Ses("comp", "elements a comprehension builds")
for n in (50, 100, 200, 240, 300, 500, 1000, 2000):
    s.cmd("n = -1")
    s.cmd("x = [i * 2 for i in range(%d)] ; n = len(x)" % n)
    s.check(n, "echo COMP $n", r"^COMP %d$" % n)
    s.cmd("x = 0")
s.done()

s = Ses("dict", "entries of one dictionary")
for n in (20, 50, 100, 120, 200, 500, 1000):
    s.cmd("n = -1 ; d = {}")
    s.cmd("for i in range(%d) { d[i] = i }" % n)
    s.cmd("n = len(d)")
    s.check(n, "echo DICT $n", r"^DICT %d$" % n)
    s.cmd("d = 0")
s.done()

s = Ses("str", "bytes of one string")
for n in (200, 500, 1000, 2000, 3000, 4000, 8000, 16000, 32000, 60000):
    s.cmd("n = -1")
    s.cmd('x = "ab" * %d ; n = len(x)' % (n // 2))
    s.check(n, "echo STR $n", r"^STR %d$" % n)
    s.cmd("x = 0")
s.done()

s = Ses("loop", "turns of a loop on one line")
for n in (50, 100, 250, 500, 1000, 3000, 10000):
    s.cmd("t = -1")
    s.cmd("t = 0 ; for i in range(%d) { t = t + i }" % n)
    s.check(n, "echo LOOP $t", r"^LOOP %d$" % (n * (n - 1) // 2))
s.raw("!limit 60")
s.done()

s = Ses("nest", "blocks inside blocks")
for n in (2, 4, 6, 8, 10, 12, 16, 24, 32, 48):
    s.check(n, "if True { " * n + "echo NEST %d" % n + " }" * n, r"^NEST %d$" % n)
s.done()

s = Ses("paren", "brackets inside brackets")
for n in (4, 8, 12, 16, 24, 32, 64, 100):
    s.cmd("x = -1")
    s.cmd("x = " + "(" * n + "1" + ")" * n)
    s.check(n, "echo PAREN $x", r"^PAREN 1$")
s.done()

s = Ses("recursion", "a function calling itself")
s.cmd("def depth(n) { if n == 0 { return 0 } ; return depth(n - 1) + 1 }")
for n in (2, 4, 6, 8, 9, 10, 11, 12, 16, 40):
    s.cmd("r = -1")
    s.cmd("r = depth(%d)" % n)
    s.check(n, "echo REC $r", r"^REC %d$" % n)
s.done()

s = Ses("pipe", "programs in one pipeline")
for n in (2, 3, 4, 5, 6, 7, 8, 10, 12, 16):
    s.check(n, "echo x" + " | cat" * (n - 2) + " | wc -l", r"^\s*1\s*$")
s.done()

s = Ses("jobs", "background jobs at once")
s.raw("!limit 30")
for n in (2, 4, 6, 7, 8, 9, 10, 12, 16):
    s.cmd("for i in range(%d) { sleep 3 & }" % n)
    s.check(n, "ps | grep -c sleep", r"^\s*%d\s*$" % n)
    s.cmd("wait")
    s.cmd("echo next")
s.done()

s = Ses("alias", "aliases")
have = 0
for n in (8, 16, 24, 30, 31, 32, 33, 48, 64, 128):
    while have < n:
        m = min(n, have + 10)
        s.cmd(" ; ".join("alias al%d='echo ALIAS %d'" % (i, i) for i in range(have, m))); have = m
    s.check(n, "al%d" % (n - 1), r"^ALIAS %d$" % (n - 1))
s.done()

s = Ses("env", "exported variables (beside the ones the shell starts with)")
have = 0
for n in (1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 32):
    while have < n:
        s.cmd("export EV%d=val%d" % (have, have)); have += 1
    s.check(n, "/bin/hello $EV%d ; echo ENV $EV%d $EV0" % (n - 1, n - 1), r"^ENV val%d val0$" % (n - 1))
s.done()

s = Ses("envval", "bytes of one exported value")
for n in (50, 100, 150, 180, 190, 191, 192, 250, 400):
    s.cmd("export EVV=" + "a" * n)
    s.check(n, "echo $EVV | wc -c", r"^\s*%d\s*$" % (n + 1))
s.done()

s = Ses("history", "lines back that the Up key reaches")
for i in range(70):
    s.raw("!nowait echo h%d" % i)
s.raw("!sleep 1")
for j, k in enumerate((5, 10, 20, 30, 36, 40, 44, 47, 48, 49, 56, 64)):
    # each try adds three lines to history: the recalled one, the next and its mark
    s.raw("!keys " + "\\e[A" * (k + 3 * j) + "\\r")
    s.check(k, "echo try %d" % k, r"^h%d$" % (70 - k))
s.done()

s = Ses("script", "lines of a sourced script (12 bytes each)")
s.raw("!limit 90")
have = 0
s.cmd("rm /tmp/big.hsh")
for n in (20, 50, 80, 100, 200, 500, 1500):
    s.cmd("for i in range(%d) { echo 'x = x + 1' >> /tmp/big.hsh }" % (n - have)); have = n
    s.cmd("x = 0")
    s.cmd("source /tmp/big.hsh")
    s.check(n, "echo SRC $x", r"^SRC %d$" % n)
s.cmd("rm /tmp/big.hsh")
s.done()

s = Ses("fnbody", "statements of one function (in a sourced script)")
s.raw("!limit 60")
for n in (10, 20, 40, 60, 100, 200):
    s.cmd("rm /tmp/fb.hsh")
    s.cmd("echo 'def big%d() {' > /tmp/fb.hsh" % n)
    s.cmd("echo '    a = 0' >> /tmp/fb.hsh")
    s.cmd("for i in range(%d) { echo '    a = a + 1' >> /tmp/fb.hsh }" % n)
    s.cmd("echo '    return a' >> /tmp/fb.hsh")
    s.cmd("echo '}' >> /tmp/fb.hsh")
    s.cmd("source /tmp/fb.hsh")
    s.cmd("r = -1")
    s.cmd("r = big%d()" % n)
    s.check(n, "echo BODY $r", r"^BODY %d$" % n)
s.cmd("rm /tmp/fb.hsh")
s.done()

s = Ses("glob", "names one pattern expands to")
s.raw("!limit 60")
s.cmd("mkdir /tmp/gg")
have = 0
for n in (10, 30, 50, 60, 62, 63, 64, 100, 150):
    while have < n:
        m = min(n, have + 20)
        s.cmd("touch " + " ".join("/tmp/gg/f%d" % i for i in range(have, m))); have = m
    s.check(n, "/bin/echo /tmp/gg/* | wc -w", r"^\s*%d\s*$" % n)
have = 0
while have < 150:
    s.cmd("rm " + " ".join("/tmp/gg/f%d" % i for i in range(have, have + 20))); have += 20
s.cmd("rm /tmp/gg")
s.done()

s = Ses("path", "bytes of a path")
for n in (40, 80, 120, 160, 200, 240, 255, 300, 400):
    p = "/tmp"; made = []
    while len(p) + 6 < n:
        seg = "d" * min(38, n - len(p) - 3)
        p = p + "/" + seg; made.append(p)
    p = p + "/" + "f" * (n - len(p) - 1)
    for m in made: s.cmd("mkdir " + m)
    s.cmd("echo PATHOK > " + p)
    s.check(n, "cat " + p, r"^PATHOK$")
    s.cmd("rm " + p)
    for m in reversed(made): s.cmd("rm " + m)
s.done()

s = Ses("capture", "bytes $( ) takes from a program")
for k in (30, 100, 300, 600, 1000, 2000, 5000):
    exact = sum(len(str(i)) + 1 for i in range(1, k + 1))
    s.cmd("n = -1")
    s.cmd("x = $(seq 1 %d) ; n = len(str(x))" % k)   # (len() of a command result counts its lines)
    s.check(exact, "echo CAP $n", r"^CAP (%d|%d)$" % (exact, exact - 1))
    s.cmd("x = 0")
s.done()

s = Ses("tokens", "terms of one expression")
for n in (10, 30, 50, 60, 64, 100, 120, 240):
    s.cmd("x = -1")
    s.cmd("x = " + " + ".join(["1"] * n))
    s.check(n, "echo TOK $x", r"^TOK %d$" % n)
s.done()

s = Ses("tail-lines", "lines `tail -N` gives back (of N + 50)")
for n in (10, 50, 100, 120, 128, 129, 200, 400, 500, 512, 1000):
    s.cmd("seq 1 %d | tail -%d | wc -l" % (n + 50, n))
    s.check(n, "seq 1 %d | tail -%d | head -1" % (n + 50, n), r"^51$")
s.done()

s = Ses("tail-input", "lines of input before a correct `tail -3`")
for n in (100, 128, 200, 500, 512, 600, 1500, 3000, 10000):
    s.check(n, "seq 1 %d | tail -3 | head -1" % n, r"^%d$" % (n - 2))
s.done()

s = Ses("cut-line", "bytes of a line `cut` handles whole")
for k in (60, 150, 250, 300, 550, 1000, 1700, 2500):
    ln = sum(len(str(i)) + 1 for i in range(1, k + 1))
    s.cmd("seq 1 %d | tr '\\n' ' ' > /tmp/ll" % k)
    s.check(ln, "cut -d ' ' -f %d < /tmp/ll" % k, r"^%d$" % k)
s.cmd("rm /tmp/ll")
s.done()

s = Ses("sort-lines", "lines `sort` sorts")
for n in (20, 40, 48, 49, 100, 300, 1000, 3000):
    s.cmd("seq 1 %d | sort -rn | wc -l" % n)
    s.check(n, "seq 1 %d | sort -rn | head -1" % n, r"^%d$" % n)
s.done()

s = Ses("uniq-wc", "lines through sort | uniq -c | wc")
for n in (20, 48, 100, 500, 2000):
    s.check(n, "seq 1 %d | sort | uniq | wc -l" % n, r"^\s*%d\s*$" % n)
s.done()

json.dump(spec, open(os.path.join(D, "limits.spec"), "w"), indent=0)
print("gen_limits: %d sessions" % len(spec))
