#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""mkdiag.py OUTDIR [ROUNDS]

Files for timing the benchmarks on the real Teensy with what the board can
say about each run (README.md, "Where the time goes"):

  t_NAME.py   the benchmark wrapped as for the target's numbers (ticks_us
              before and after, ELAPSED_US), then `cat /proc/blocks` from
              inside the run: where the program's block and its second
              segment (the engine's heap when it outgrew the block) are,
              "ram" (on-chip) or "psram"
  diag.hsh    for `source /tmp/diag.hsh` at the board's prompt: ROUNDS
              rounds (default 3) of every benchmark, each between
              `echo start > /proc/prof` and `echo stop > /proc/prof`, then
              /proc/prof (where the time went), the clock's time at each
              level (/proc/power cpu_ms_*) and /proc/tasks

Copy OUTDIR's files to the board's /tmp (MTP), pin the clock (`echo cpu 600
> /dev/power/ctl`), `source /tmp/diag.hsh`, keep the console's output, and
on the PC:

  python3 tests/pycompat/bench/teensy/diagsum.py build/teensy41 < console.txt
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
out = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 3
os.makedirs(out, exist_ok=True)
names = sorted(f[:-3] for f in os.listdir(BENCH) if f.endswith(".py") and f[:2] != "b0")
for n in names:
    src = open(os.path.join(BENCH, n + ".py")).read()
    with open(os.path.join(out, "t_%s.py" % n), "w") as f:
        f.write("import time\n_t0 = time.ticks_us()\n")
        f.write(src.rstrip("\n") + "\n")
        f.write("print('ELAPSED_US', time.ticks_diff(time.ticks_us(), _t0))\n")
        f.write("cat /proc/blocks\n")
with open(os.path.join(out, "diag.hsh"), "w") as f:
    for r in range(rounds):
        for n in names:
            f.write("echo '=== %s round %d'\n" % (n, r + 1))
            f.write("grep cpu_ms /proc/power\n")
            f.write("echo start > /proc/prof\n")
            f.write("hamsh /tmp/t_%s.py\n" % n)
            f.write("echo stop > /proc/prof\n")
            f.write("cat /proc/prof\n")
            f.write("grep cpu_ms /proc/power\n")
            f.write("cat /proc/tasks\n")
    f.write("echo '=== end'\n")
print("%s: %d benchmarks, %d rounds" % (out, len(names), rounds))
