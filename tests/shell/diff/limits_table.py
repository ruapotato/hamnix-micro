#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""limits_table.py SPEC REFDIR GOTDIR [--min FILE]

REFDIR and GOTDIR hold the transcripts limit-NAME.out of the limit sessions
(gen_limits.py) on two systems.  Prints, for every limit, the largest size
that worked on each, and fails (exit 1) when a size worked on the first and
not on the second.  With --min FILE (lines `NAME SIZE`): GOTDIR alone is
checked against recorded sizes (REFDIR may be `-`)."""
import json, os, re, sys

spec = json.load(open(sys.argv[1]))
refd, gotd = sys.argv[2], sys.argv[3]
minfile = sys.argv[5] if len(sys.argv) > 5 and sys.argv[4] == "--min" else None


def results(d, name):
    path = os.path.join(d, "limit-%s.out" % name)
    if not os.path.exists(path): return None
    blocks = []; cur = []
    for l in open(path, errors="replace").read().split("\n"):
        cur.append(l)
        if l.startswith("--- "):
            blocks.append("\n".join(cur)); cur = []
    res = {}
    for size, k, rx in spec[name]["tries"]:
        m = re.search(rx, blocks[k - 1], re.M) if k <= len(blocks) else None
        if size == 0:
            res[int(m.group(1)) if m else -1] = True
        else:
            res[size] = bool(m)
    return res


def best(r):
    ok = [s for s, v in r.items() if v]
    return max(ok) if ok else 0


mins = {}
if minfile:
    for l in open(minfile):
        if l.strip() and not l.startswith("#"):
            a = l.split(); mins[a[0]] = int(a[1])
bad = 0
print("%-13s %10s %10s  %s" % ("limit", "reference", "this tree", "what"))
for name in spec:
    g = results(gotd, name)
    if g is None:
        print("%-13s %10s %10s  no transcript" % (name, "", "?")); bad += 1; continue
    if minfile:
        rb = mins.get(name, 0); worse = [] if best(g) >= rb else [rb]
    else:
        r = results(refd, name); rb = best(r)
        worse = [s for s, v in r.items() if v and not g.get(s)]
    top = max(g) if g else 0
    print("%-13s %10d %9d%s  %s%s" % (name, rb, best(g), "+" if best(g) == top and top else " ", spec[name]["what"],
                                     "   <-- LOWER: %s" % worse if worse else ""))
    bad += 1 if worse else 0
print("(+: the largest size tried worked)")
sys.exit(1 if bad else 0)
