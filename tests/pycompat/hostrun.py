#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""hostrun.py PYHOST [--check FILE] [--record FILE] [REGEX] -- the
compatibility corpus run by the PC build of hamsh's language engine
(tests/pycompat/host.sh builds PYHOST), in parallel; prints FAIL lines and
the pass rate, writes build/pyhost/results.txt.  --check: exit 1 if a test
listed in FILE (one that passed before) fails; --record: write the passing
tests to FILE."""
import os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
exe = os.path.abspath(args.pop(0))
check = record = None
rest = []
while args:
    a = args.pop(0)
    if a == "--check":
        check = args.pop(0)
    elif a == "--record":
        record = args.pop(0)
    else:
        rest.append(a)
rx = re.compile(rest[0]) if rest else None
tests = []
for d in ("scripts", "basics"):
    for f in sorted(os.listdir(os.path.join(HERE, d))):
        p = os.path.join(HERE, d, f)
        if f.endswith(".py") and os.path.exists(p[:-3] + ".exp") and (not rx or rx.search(d + "/" + f)):
            tests.append((d + "/" + f[:-3], p))
def norm(t):
    ls = [l.rstrip() for l in t.split("\n")]
    while ls and ls[-1] == "":
        ls.pop()
    return ls
def run(t):
    name, p = t
    try:
        r = subprocess.run([exe, p], capture_output=True, timeout=5, cwd=os.path.dirname(p))
        out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
        st = "PASS" if norm(out) == norm(open(p[:-3] + ".exp", encoding="utf-8", errors="replace", newline="").read()) else "FAIL"
        if r.returncode < 0:
            st = "CRASH"
    except subprocess.TimeoutExpired:
        st = "TIMEOUT"
    return st, name
with ThreadPoolExecutor(8) as ex:
    res = list(ex.map(run, tests))
os.makedirs("build/pyhost", exist_ok=True)
with open("build/pyhost/results.txt", "w") as f:
    for s, n in res:
        f.write("%s %s\n" % (s, n))
cnt = {}
for s, n in res:
    k = n.split("/")[0]
    a, b = cnt.get(k, (0, 0))
    cnt[k] = (a + 1, b + (s == "PASS"))
for s, n in res:
    if s != "PASS":
        print(s, n)
for k, (a, b) in sorted(cnt.items()):
    print("[pyhost] %s: %d of %d pass (%.1f%%)" % (k, b, a, 100.0 * b / a))
rc = 0
allp = sum(1 for s, n in res if s == "PASS")
print("[pyhost] all: %d of %d pass (%.1f%%)" % (allp, len(res), 100.0 * allp / len(res)))
if record:
    with open(record, "w") as f:
        f.write("# %d of %d pass on the PC build; tests/pycompat/hostrun.py --check fails if one of these fails\n" % (allp, len(res)))
        for s, n in res:
            if s == "PASS":
                f.write(n + "\n")
if check:
    want = [l.strip() for l in open(check) if l.strip() and not l.startswith("#")]
    got = {n: s for s, n in res}
    for n in want:
        if got.get(n) != "PASS":
            print("[pyhost] REGRESSION: %s (%s)" % (n, got.get(n)))
            rc = 1
sys.exit(rc)
