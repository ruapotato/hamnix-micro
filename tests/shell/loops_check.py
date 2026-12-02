#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""loops_check.py TRANSCRIPT -- the checks of tests/shell/loops.ses.

Every arenas line is read: right after a loop of thousands of turns (still
in its command line) the values and strings in use are a few dozen, not
thousands; at the end, after a collection, the arenas hold what they held
at the start plus the variables the session set."""
import re, sys

text = open(sys.argv[1], errors="replace").read()
fails = 0
def ok(m): print("[loops] ok: " + m)
def bad(m):
    global fails
    fails += 1
    print("[loops] FAIL: " + m)

def arenas_after(mark):
    i = text.find(mark)
    if i < 0:
        return None
    m = re.compile(r"^arenas nodes=(\d+)/\d+ kids=(\d+)/\d+ vals=(\d+)/\d+ elems=(\d+)/\d+ str=(\d+)/", re.M).search(text, i)
    return None if m is None else dict(zip(("nodes", "kids", "vals", "elems", "str"), map(int, m.groups())))

first = arenas_after("=== arenas gc")
blocks = [m.start() for m in re.finditer(r"^=== arenas gc$", text, re.M)]
last = None
if len(blocks) >= 2:
    m = re.compile(r"^arenas nodes=(\d+)/\d+ kids=(\d+)/\d+ vals=(\d+)/\d+ elems=(\d+)/\d+ str=(\d+)/", re.M).search(text, blocks[-1])
    last = dict(zip(("nodes", "kids", "vals", "elems", "str"), map(int, m.groups()))) if m else None
if first is None or last is None:
    bad("no arenas line at the start or at the end")
    sys.exit(1)

def small(what, mark, vals, strs):
    a = arenas_after(mark)
    if a is None:
        bad(what + ": no arenas line after '" + mark + "'")
    elif a["vals"] <= vals and a["str"] <= first["str"] + strs:
        ok("%s: values %d, string bytes %d in use at its end (the start: %d, %d)" % (what, a["vals"], a["str"], first["vals"], first["str"]))
    else:
        bad("%s: values %d (want <= %d), string bytes %d (want <= %d)" % (what, a["vals"], vals, a["str"], first["str"] + strs))

def has(what, rx):
    if re.search(rx, text, re.M):
        ok(what)
    else:
        bad(what + " (no match for /" + rx + "/)")

has("a for loop of 3000 turns in one line ran to its end", r"^fg-for 4498500 n2999$")
small("... and its garbage was collected as it turned", "\nfg-for ", 80, 3000)
has("a while loop of 2000 turns, a new list each turn", r"^fg-while 2000 ")
small("... collected", "\nfg-while ", 80, 3000)
has("a list grown to 200 numbers in a loop (what is live stays)", r"^fg-list 200 199$")
small("... the old lists collected", "\nfg-list ", 300, 3000)
has("$( ) 40 times in a loop", r"^fg-subst yes 39$")
small("... collected", "\nfg-subst ", 80, 3000)
has("a sourced script of 61 lines ran to its end", r"^script-done line 59$")
small("... and what its lines left was collected between them", "\nscript-done ", 80, 6000)
has("a background shell ran a loop of 300 turns with three programs a turn while the foreground one ran its own", r"^ *300 +1800 +5100$")
has("... and its last line", r"^bg-done w 50 80 5a a5 c3$")
small("... collected in the background shell", "\nbg-done ", 80, 3000)
if re.search(r"out of memory|exhausted|too many", text):
    bad("a loop ran out of memory: " + re.search(r".*(out of memory|exhausted|too many).*", text).group(0))
else:
    ok("nothing ran out of memory")
if last["nodes"] == first["nodes"] and last["vals"] <= first["vals"] + 16 and last["str"] <= first["str"] + 160:
    ok("after the session the arenas hold what they held before (nodes %d, values %d -> %d: the session's variables, strings %d -> %d)" % (last["nodes"], first["vals"], last["vals"], first["str"], last["str"]))
else:
    bad("after the session: %s, before: %s" % (last, first))
print("[loops] %d failures" % fails)
sys.exit(1 if fails else 0)
