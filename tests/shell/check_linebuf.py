#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""check_linebuf.py user/hamnix/hamsh.ad

The shell's line buffers (hamsh.ad, "line buffers") are taken on demand:
a function that uses one has a local `sb_x` and must ask for it with
`sb_x = cast[...](sb_need(SB_X))` before the first use on every path.
This checks that rule from the text of the source, for every function and
every path, including the ones no test session reaches:

  * every use of a local sb_x comes after a request for it that is in the
    same block as the use or in a block that encloses it (a request inside
    one branch of an `if` does not count for the other branch or for what
    follows the `if`);
  * the request names the buffer the local is for (sb_x <-> SB_X);
  * no sb_x is kept in a global or returned.

Exit status 0 when the rule holds everywhere; else the places are listed."""
import re, sys

src = open(sys.argv[1]).read().split("\n")
bad = []
uses = funcs = 0
i = 0
while i < len(src):
    if not src[i].startswith("def "):
        i += 1; continue
    name = src[i][4:src[i].index("(")]
    j = i + 1
    while j < len(src) and not (src[j].startswith("def ") or (src[j] and not src[j][0].isspace() and not src[j].startswith("#"))):
        j += 1
    body = src[i + 1:j]
    decl = {}
    for k, l in enumerate(body):
        m = re.match(r"\s+(sb_[a-z_0-9]+): Ptr\[", l)
        if m: decl[m.group(1)] = k
    if decl:
        funcs += 1
        # the chain of enclosing blocks of every line: the lines of the
        # headers (if/while/for/else ...) it is nested in
        chain = []; stack = []          # stack of (indent, header line)
        for k, l in enumerate(body):
            t = l.split("#")[0].rstrip() if not re.search(r'"[^"]*#', l) else l.rstrip()
            if not t.strip():
                chain.append(None); continue
            ind = len(l) - len(l.lstrip())
            while stack and stack[-1][0] >= ind: stack.pop()
            chain.append(tuple(h for _, h in stack))
            if t.endswith(":"): stack.append((ind, k))
        for v, dk in decl.items():
            want = "SB_" + v[3:].upper()
            reqs = []
            for k, l in enumerate(body):
                code = l.split("#")[0] if not re.search(r'"[^"]*#', l) else l
                if chain[k] is None or not re.search(r"\b" + v + r"\b", code): continue
                if k == dk: continue
                m = re.match(r"\s+" + v + r" = cast\[Ptr\[[^\]]+\]\]\(sb_need\((SB_[A-Z_0-9]+)\)\)\s*$", code.rstrip())
                if m:
                    if m.group(1) != want:
                        bad.append("%s:%d: %s is asked for as %s" % (name, i + 2 + k, v, m.group(1)))
                    reqs.append(k); continue
                if re.match(r"\s+" + v + r"\s*=", code) or re.match(r"\s+return\s+" + v + r"\s*$", code):
                    bad.append("%s:%d: %s assigned or returned: %s" % (name, i + 2 + k, v, code.strip())); continue
                uses += 1
                if not any(r < k and chain[r] == chain[k][:len(chain[r])] for r in reqs):
                    bad.append("%s:%d: %s used without a request before it on this path: %s" % (name, i + 2 + k, v, code.strip()))
    i = j
for b in bad: print("check_linebuf: " + b)
print("check_linebuf: %d functions with line buffers, %d uses, %d not covered" % (funcs, uses, len(bad)))
sys.exit(1 if bad else 0)
