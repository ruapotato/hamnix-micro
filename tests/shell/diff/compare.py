#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""compare.py EXPECTED GOT [INTENDED]        compare two transcripts of drive.py
compare.py --propose EXPECTED GOT            print the differing blocks in
                                             the form of an INTENDED file

EXPECTED is what the reference system (Hamnix Micro 0.8, the shell with
fixed tables) printed for a session; GOT what this tree prints.  They are
compared command by command: output and status.  A difference is a
failure unless INTENDED lists it: an entry there is

    @ NUMBER | why this tree answers differently, on purpose
    === the command
    what this tree prints
    --- status N

and then the tree must print exactly that.  An entry for a command that no
longer differs is reported too (the list must not go stale).
Exit status: 0 the same but for the listed differences; 1 otherwise."""
import sys


def blocks(path):
    out = []; cur = []
    for l in open(path, errors="replace").read().split("\n"):
        if l.startswith("@ "):
            continue
        cur.append(l)
        if l.startswith("--- "):
            out.append(cur); cur = []
    return out


def intended(path):
    d = {}; n = None; why = ""; cur = []
    for l in open(path, errors="replace").read().split("\n"):
        if l.startswith("@ "):
            n, why = l[2:].split("|", 1); n = int(n); cur = []
        elif n is not None:
            cur.append(l)
            if l.startswith("--- "):
                d[n] = (why.strip(), cur); n = None
    return d


propose = sys.argv[1] == "--propose"
if propose: sys.argv.pop(1)
exp, got = blocks(sys.argv[1]), blocks(sys.argv[2])
ok_list = intended(sys.argv[3]) if len(sys.argv) > 3 else {}
bad = 0; same = 0; listed = 0
if len(exp) != len(got):
    print("compare: %d commands expected, %d answered" % (len(exp), len(got))); bad += 1
for i, (e, g) in enumerate(zip(exp, got), 1):
    if e == g:
        same += 1
        if i in ok_list:
            print("compare: #%d is listed as an intended difference but does not differ: %s" % (i, e[0])); bad += 1
        continue
    if propose:
        print("@ %d | TODO" % i); print("\n".join(g)); continue
    if i in ok_list and ok_list[i][1] == g:
        listed += 1; continue
    bad += 1
    print("compare: #%d differs%s" % (i, " (and not as the intended list says)" if i in ok_list else ""))
    for l in e: print("    reference | " + l)
    for l in g: print("    this tree | " + l)
if not propose:
    print("compare: %d commands, %d the same, %d intended differences, %d unexplained" % (len(got), same, listed, bad))
sys.exit(1 if bad else 0)
