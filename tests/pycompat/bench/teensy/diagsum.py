#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""diagsum.py BUILD_DIR [IMAGE.elf] < console.txt

Sums up what `source /tmp/diag.hsh` printed on the Teensy (mkdiag.py): per
benchmark and round, the time, where the program's memory was (on-chip
"ram" or "psram", the engine's second segment as "seg"), the clock levels
the run spent its time at, and from /proc/prof the functions the time went
to (BUILD_DIR/hmicro.elf for the kernel, BUILD_DIR/user/hamsh.elf for the
shell: build/teensy41 of the build that was flashed; IMAGE.elf in place of
BUILD_DIR/hmicro.elf for an emulator image)."""
import os, re, sys

TOP = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(TOP, "tools"))
import prof  # noqa: E402

if len(sys.argv) < 2:
    sys.exit(__doc__)
bd = sys.argv[1]
image = sys.argv[2] if len(sys.argv) > 2 else os.path.join(bd, "hmicro.elf")
spaces = []
img = prof.loads(image)
ksyms = prof.symbols(image)
for va, fl, b in img:
    if fl & 1:
        spaces.append(prof.Space("kernel", va, va, len(b), ksyms))
hp = os.path.join(bd, "user", "hamsh.elf")
code = [s for s in prof.loads(hp) if s[1] & 1]
if code:
    va, _, b = code[0]
    for iva, _, ib in img:
        k = ib.find(b[:256])
        if k >= 0:
            spaces.insert(0, prof.Space("hamsh", iva + k, va, len(b), prof.symbols(hp)))
            break


import bisect, subprocess
_dsyms = []
for _l in subprocess.check_output(["llvm-nm", "-n", "--defined-only", image], text=True).splitlines():
    _p = _l.split()
    if len(_p) == 3 and _p[1] in "dDbB":
        _dsyms.append((int(_p[0], 16), _p[2]))
_dsyms.sort()
_dadr = [a for a, _ in _dsyms]


def data_name(a):
    i = bisect.bisect_right(_dadr, a) - 1
    if i < 0:
        return "%08x" % a
    return "%s+%d" % (_dsyms[i][1], a - _dsyms[i][0])


def where(a):
    for s in spaces:
        f = s.find(a)
        if f:
            return f
    return "other:%08x" % a


text = sys.stdin.read().replace("\r", "")
parts = re.split(r"^=== (\S+) round (\d+)\n", text, flags=re.M)
runs = {}
for i in range(1, len(parts) - 2, 3):
    name, rnd, body = parts[i], int(parts[i + 1]), parts[i + 2]
    m = re.search(r"ELAPSED_US (\d+)", body)
    us = int(m.group(1)) if m else None
    mem = []
    for l in body.split("\n"):
        w = l.split()
        if len(w) >= 5 and w[3] in ("ram", "psram") and w[4] == "hamsh":
            mem.append(("seg:" if l.rstrip().endswith("(seg)") else "") + w[3] + "/" + str(int(w[2]) // 1024) + "K")
    lv = re.findall(r"^cpu_ms_(\d+)MHz: +(\d+)", body, re.M)
    half = len(lv) // 2
    levels = {}
    for (f0, v0), (f1, v1) in zip(lv[:half], lv[half:]):
        if int(v1) - int(v0):
            levels[f0] = int(v1) - int(v0)
    ph = re.search(r"^prof samples (\d+) in_handlers (\d+) lost (\d+)", body, re.M)
    fn = {}
    for a, c in re.findall(r"^([0-9a-f]{8}) (\d+)$", body, re.M):
        k = where(int(a, 16))
        fn[k] = fn.get(k, 0) + int(c)
    evs = []
    for ms, tid, wq, rs in re.findall(r"^wait (\d+) tid (\d+) wq ([0-9a-f]{8}) reason (\d+)$", body, re.M):
        evs.append("wait %s ms: tid %s on %s (woken %s)" % (ms, tid, data_name(int(wq, 16)), {"0": "ok", "1": "timeout"}.get(rs, rs)))
    for ms, pc in re.findall(r"^late (\d+) pc ([0-9a-f]{8})$", body, re.M):
        evs.append("tick %s ms late at %s" % (ms, where(int(pc, 16))))
    runs.setdefault(name, []).append((rnd, us, mem, levels, ph.groups() if ph else None, fn, evs))

for name in sorted(runs):
    print("== %s" % name)
    tot = {}
    for rnd, us, mem, levels, ph, fn, evs in runs[name]:
        # the shell at the prompt is the first hamsh in /proc/blocks; the run's are the rest
        print("  round %d: %s ms  memory %s  clock %s  samples %s" % (
            rnd, "-" if us is None else "%.0f" % (us / 1000.0), " ".join(mem[1:]) or "?",
            " ".join("%sMHz:%dms" % kv for kv in sorted(levels.items())) or "-",
            "%s (handlers %s, lost %s)" % ph if ph else "-"))
        for e in evs:
            print("      " + e)
        for k, c in fn.items():
            tot[k] = tot.get(k, 0) + c
    n = sum(tot.values())
    for k, c in sorted(tot.items(), key=lambda x: -x[1])[:12]:
        print("    %5.1f%%  %s" % (100.0 * c / max(n, 1), k))
