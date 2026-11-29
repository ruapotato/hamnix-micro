#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""oom_check.py [--strict] BASE GOT   two transcripts of oom.ses (drive.py): BASE with
no growth refused, GOT with every N-th refused.

The rule: the shell and the kernel never fault; the session reaches its
end; a group of commands (between two `echo --group` lines) in which
nothing said that memory ran out gives exactly what BASE gives; the group
`after` (refusals switched off again) gives exactly what BASE gives, so
what was defined before is intact and everything works again.
With --strict (nogrow.ses) no group may report out of memory at all.
Prints one line; exit status 0 when the rule holds."""
import re, sys

OOM = re.compile(r"out of memory|OUT OF MEMORY|ENOMEM|no memory|cannot start|not enough memory|No space|too large for memory", re.I)
FAULT = re.compile(r"\*\*\* Hamnix Micro|init: the shell|access violation|HardFault|panic|stack overflow", re.I)


def groups(path):
    g = {}; order = []; name = "setup"; cur = []
    for l in open(path, errors="replace").read().split("\n"):
        m = re.match(r"=== echo --group (\w+)", l)
        if m:
            g[name] = cur; order.append(name); name = m.group(1); cur = []
        cur.append(l)
    g[name] = cur; order.append(name)
    return g, order


strict = sys.argv[1] == "--strict"
if strict: sys.argv.pop(1)
base, order = groups(sys.argv[1])
got, order2 = groups(sys.argv[2])
bad = []
alltext = "\n".join("\n".join(v) for v in got.values())
if FAULT.search(alltext):
    bad.append("a fault or a restarted shell: " + FAULT.search(alltext).group(0))
if "oom-session-end" not in "\n".join(got.get("after", [])):
    bad.append("the session did not reach its end")
if order != order2:
    bad.append("the groups differ")
hit = 0; same = 0
for name in order:
    if name not in got: continue
    b = [l for l in base[name] if "brkfail-" not in l and "[ustat]" not in l]
    g = [l for l in got[name] if "brkfail-" not in l and "[ustat]" not in l]
    text = "\n".join(g)
    if "--- TIMEOUT" in text and "--- TIMEOUT" not in "\n".join(b):
        bad.append("group %s: a command did not come back" % name)
    if name != "after" and name != "setup" and OOM.search(text):
        if strict:
            bad.append("group %s: %s" % (name, next(l for l in g if OOM.search(l))))
        hit += 1; continue
    if b == g:
        same += 1; continue
    k = next((i for i, (x, y) in enumerate(zip(b, g)) if x != y), min(len(b), len(g)))
    bad.append("group %s differs with no out-of-memory message: base %r, got %r" % (
        name, b[k] if k < len(b) else None, g[k] if k < len(g) else None))
print("oom_check: %d groups: %d hit by a refusal (reported, the shell went on), %d the same as without refusals, %d problems"
      % (len(order), hit, same, len(bad)))
for b in bad: print("oom_check: " + b)
sys.exit(1 if bad else 0)
