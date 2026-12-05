#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""bench.py [--elf ELF] [--machine M] [--dir DIR] [--mpy FIRMWARE] [--runs N] [--check]

Times the benchmarks of tests/pycompat/bench (or DIR) under QEMU with
`-icount shift=0,sleep=off`: the guest's clock then advances one nanosecond
an instruction, so a guest millisecond is a million instructions and the
numbers do not depend on how busy the PC is.

hamsh: the shell types `cat /dev/ticks ; hamsh /sd/B/NAME.py ; cat /dev/ticks`
(milliseconds: millions of instructions).  The start of a shell is in that
number; b0_empty.py is the same with an empty program, and is subtracted.

MicroPython (--mpy, its ports/qemu built with BOARD=MPS2_AN500, the same
Cortex-M7 machine): mpy_run.py --icount --bench; time.ticks_us() before the
program is sent, so its compilation is counted, and after it ran.

Building MicroPython's QEMU port (MIT; not part of this tree):
    git clone --depth 1 https://github.com/micropython/micropython
    cd micropython && git submodule update --init --depth 1 lib/lwip lib/berkeley-db-1.xx
    make -C mpy-cross && make -C ports/qemu BOARD=MPS2_AN500 FROZEN_MANIFEST=
(an arm-none-eabi-gcc on PATH).  Prints one line a benchmark: its output and
the millions of instructions it took on each.

--check: also compares what each benchmark printed with bench/expected.txt
and exits 1 when one differs (or ran out of memory, or timed out): test-teensy
runs the benchmarks this way on the image with the Teensy's memory
(tests/imxrt/t41mem.sh's, with its PSRAM stand-in)."""
import os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from qemush import Emu, clean  # noqa: E402
args = sys.argv[1:]
opt = {"elf": os.path.join(TOP, "build", "hmicro.elf"), "machine": "mps2-an500",
       "dir": os.path.join(HERE, "bench"), "mpy": None, "out": os.path.join(TOP, "build", "pybench"),
       "runs": "1"}
check = False
while args:
    a = args.pop(0)
    if a == "--check":
        check = True
    elif a.startswith("--") and a[2:] in opt:
        opt[a[2:]] = args.pop(0)
    else:
        sys.exit(__doc__)
os.makedirs(opt["out"], exist_ok=True)
files = sorted(f for f in os.listdir(opt["dir"]) if f.endswith(".py"))

img = os.path.join(opt["out"], "card.img")
if os.path.exists(img):
    os.remove(img)
with open(img, "wb") as f:
    f.truncate(2 << 20)
subprocess.check_call(["mformat", "-i", img, "-F", "-c", "1", "-v", "PYBENCH", "::"])
subprocess.check_call(["mmd", "-i", img, "::B"])
for n in files:
    src = os.path.join(opt["dir"], n)
    subprocess.check_call(["mcopy", "-i", img, src, "::B/" + n])


def hamsh_runs():
    res = {}
    emu = Emu(opt["elf"], opt["machine"], img, icount=True)
    if not emu.start():
        emu.stop()
        sys.exit("bench.py: the shell did not answer")
    k = 0
    for r in range(int(opt["runs"])):
        for n in files:
            k += 1
            pos = len(emu.buf)
            emu.send(b"cat /dev/ticks ; hamsh /sd/B/%s ; cat /dev/ticks ; echo QQB-%d\r" % (n.encode(), k))
            m = emu.wait(rb"\nQQB-%d\r?\n" % k, float(os.environ.get("BENCH_LIMIT", "600")), pos)
            if not m:
                res.setdefault(n, []).append((None, "TIMEOUT"))
                emu.send(b"\x03")
                continue
            lines = [l for l in clean(bytes(emu.buf[pos:m.start()]))[1:] if l and not l.startswith("[hamsh")
                     and not l.startswith("hamsh \u2014") and not l.startswith("hamsh$")]
            nums = [i for i, l in enumerate(lines) if re.fullmatch(r"[0-9]+", l)]
            if len(nums) < 2:
                res.setdefault(n, []).append((None, " / ".join(lines)))
                continue
            t = int(lines[nums[-1]]) - int(lines[nums[0]])
            out = " / ".join(lines[nums[0] + 1:nums[-1]])
            res.setdefault(n, []).append((t, out))
    emu.stop()
    with open(os.path.join(opt["out"], "console.log"), "wb") as f:
        f.write(emu.buf)
    return res


def mpy_runs():
    res = {}
    for r in range(int(opt["runs"])):
        o = subprocess.run([sys.executable, "-I", os.path.join(HERE, "mpy_run.py"), opt["mpy"], "--icount", "--bench"]
                           + [os.path.join(opt["dir"], n) for n in files], capture_output=True, text=True).stdout
        for part in re.split(r"^=== ", o, flags=re.M)[1:]:
            name, _, body = part.partition("\n")
            name = os.path.basename(name.strip())
            lines = [l for l in body.split("\n") if l]
            t = [l for l in lines if l.startswith("@@T ")]
            out = " / ".join(l for l in lines if not l.startswith("@@T "))
            us = int(t[0].split()[1]) if t and t[0].split()[1].isdigit() else None
            res.setdefault(name, []).append((None if us is None else us / 1000.0, out))
    return res


def best(lst):
    ts = [t for t, _ in lst if t is not None]
    return (min(ts) if ts else None), lst[0][1]


h = hamsh_runs()
m = mpy_runs() if opt["mpy"] else {}
h0 = best(h.get("b0_empty.py", [(0, "")]))[0] or 0
m0 = best(m.get("b0_empty.py", [(0, "")]))[0] or 0 if m else 0
print("%-16s %12s %12s %8s  %s" % ("benchmark", "hamsh Minsn", "mpy Minsn", "ratio", "output (hamsh | mpy)"))
for n in files:
    if n == "b0_empty.py":
        print("%-16s %12s %12s %8s  (start of a program, subtracted below)" % (n[:-3], h0, "%.3f" % m0 if m else "-", ""))
        continue
    ht, ho = best(h.get(n, [(None, "?")]))
    hv = None if ht is None else ht - h0
    if m:
        mt, mo = best(m.get(n, [(None, "?")]))
        mv = None if mt is None else mt - m0
    else:
        mv, mo = None, ""
    ratio = ("%.1fx" % (hv / mv)) if hv is not None and mv else "-"
    print("%-16s %12s %12s %8s  %s | %s" % (n[:-3], "-" if hv is None else hv, "-" if mv is None else "%.3f" % mv, ratio, ho, mo))

if check:
    want = {}
    with open(os.path.join(opt["dir"], "expected.txt")) as f:
        for l in f:
            if l.strip() and not l.startswith("#"):
                k, _, v = l.strip().partition(" ")
                want[k] = v
    bad = 0
    for n in files:
        k = n[:-3]
        if k not in want:
            continue
        ht, ho = best(h.get(n, [(None, "?")]))
        if ht is not None and ho == want[k]:
            print("ok: %s printed %s" % (k, ho))
        else:
            print("FAIL: %s printed %r, expected %r" % (k, ho, want[k]))
            bad += 1
    sys.exit(1 if bad else 0)
