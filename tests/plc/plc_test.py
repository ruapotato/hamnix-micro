#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Yevhenii Ponomar
"""plc_test.py BUILD_DIR MACHINE

PLC programs on `wasm` (docs/plc.md), on the QEMU board's emulated pins:

  latch   tests/plc/latch_test.c on lib/plcrt alone: the inputs a scan sees
          never change inside the scan (a pin changed mid-scan, a value
          staged mid-scan, a staged value against a file, a group latched
          all or nothing, an output not on the pin before OUTPUT).  Each of
          its "[latch] ok:" / "[latch] FAIL:" lines is a check here, and
          their number must be LATCH_CHECKS: a check that did not run is a
          failure.
  demo    tests/plc/demo.st (RuSTy) with tests/plc/demo_main.c, 40 cycles
          of 50 ms with the real pins /dev/gpio/0 and 1; no screen on QEMU,
          so the panel is not shown (hmi_open says so on stderr).  Only when
          build/plc-sdk/plc-cc is there (tools/plc-sdk.sh); else
          "[plc] demo skipped: ..." and its 2 checks are not made.

Prints "[plc] ok:" or "[plc] FAIL:" per check; exit status 1 on a failure.
Without wasm in the image or a wasm32 compiler it prints
"[plc] skipped: ..." and exits 0."""
import os
import re
import select
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
B = sys.argv[1]
MACHINE = sys.argv[2] if len(sys.argv) > 2 else "mps2-an500"
SDK = os.path.join(ROOT, "build", "wasm-sdk")
PLCCC = os.path.join(ROOT, "build", "plc-sdk", "plc-cc")
W = os.path.join(B, "plctest")
QEMU = os.environ.get("QEMU", "qemu-system-arm")
SD_ADDR = "0x20200000"
LATCH_CHECKS = 48               # tests/plc/latch_test.c's LATCH_CHECKS
fails = 0


def check(cond, msg):
    global fails
    print(("[plc] ok: " if cond else "[plc] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def skip(why):
    print("[plc] skipped: " + why, flush=True)
    sys.exit(0)


# ---- the programs ------------------------------------------------------------
if not os.path.exists(os.path.join(B, "user", "wasm")):
    skip("this board's image has no wasm")
r = subprocess.run(["bash", os.path.join(ROOT, "tools", "wasm-sdk.sh")], capture_output=True, text=True)
if r.returncode != 0:
    skip("no wasm32 toolchain (tools/wasm-sdk.sh: %s)" % (r.stderr.strip().splitlines() or ["?"])[-1])
os.makedirs(W, exist_ok=True)

latch = os.path.join(W, "latch.wasm")
r = subprocess.run([os.path.join(SDK, "wasm-cc"), "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I" + os.path.join(ROOT, "lib", "plcrt"), "-o", latch,
                    os.path.join(ROOT, "lib", "plcrt", "plcrt.c"), os.path.join(HERE, "latch_test.c")],
                   capture_output=True, text=True)
check(r.returncode == 0, "latch_test.c with plcrt.c compiles for wasm32-wasi, no warnings%s"
      % ("" if r.returncode == 0 else ": " + r.stderr[-400:]))
if fails:
    sys.exit(1)

demo = None
if os.access(PLCCC, os.X_OK):
    demo = os.path.join(W, "demo.wasm")
    r = subprocess.run([PLCCC, "-o", demo, os.path.join(HERE, "demo.st"), os.path.join(HERE, "demo_main.c")],
                       capture_output=True, text=True)
    check(r.returncode == 0 and os.path.exists(demo), "demo.st (RuSTy) with demo_main.c compiles%s"
          % ("" if r.returncode == 0 else ": " + r.stderr[-400:]))
    if fails:
        sys.exit(1)
else:
    print("[plc] demo skipped: no %s (tools/plc-sdk.sh)" % os.path.relpath(PLCCC, ROOT), flush=True)

card = os.path.join(W, "sd.img")
shutil.copyfile(os.path.join(B, "sd.img"), card)
subprocess.run(["mmd", "-i", card, "::PLC"], check=True)
subprocess.run(["mcopy", "-i", card, latch, "::PLC/LATCH.WSM"], check=True)
if demo:
    subprocess.run(["mcopy", "-i", card, demo, "::PLC/DEMO.WSM"], check=True)

# ---- the system ----------------------------------------------------------------
# the emulator dies with this driver however it ends (tests/leash_test.py)
p = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", QEMU, "-M", MACHINE, "-nographic", "-no-reboot",
                      "-device", "loader,file=%s,addr=%s" % (card, SD_ADDR),
                      "-kernel", os.path.join(B, "hmicro.elf")],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
buf = b""


def until(pat, t):
    global buf
    end = time.time() + t
    while time.time() < end:
        if pat in buf:
            return True
        r, _, _ = select.select([p.stdout], [], [], 0.2)
        if r:
            d = os.read(p.stdout.fileno(), 4096)
            if not d:
                return False
            buf += d
    return pat in buf


def send(s):
    p.stdin.write(s)
    p.stdin.flush()


n_cmd = 0


def run(cmd, t=60):
    """The command's output: the lines between it and an end mark."""
    global buf, n_cmd
    n_cmd += 1
    mark = "__END%d__" % n_cmd
    buf = b""
    # the mark is made of two words so that the echoed command line does not hold it
    send(("%s ; echo __END%d\"\"__\n" % (cmd, n_cmd)).encode())
    until(mark.encode() + b"\r\n", t)
    text = buf.decode(errors="replace").replace("\r", "")
    lines = text.split("\n")
    echoed = "echo __END%d\"\"__" % n_cmd
    start = next((i + 1 for i, l in enumerate(lines) if echoed in l), 1)
    out = []
    for l in lines[start:]:
        if l.startswith(mark):
            break
        out.append(l)
    return out


try:
    if not until(b"hamsh$ ", 60):
        check(False, "the shell came up")
        sys.exit(1)
    time.sleep(1)
    run("echo up")

    # ---- latch: every line of the program a check of its own ----
    o = run("wasm /sd/PLC/LATCH.WSM; echo status $?", 120)
    nok = 0
    for l in o:
        if l.startswith("[latch] ok: "):
            nok += 1
            check(True, "latch: " + l[len("[latch] ok: "):])
        elif l.startswith("[latch] FAIL: "):
            check(False, "latch: " + l[len("[latch] FAIL: "):])
    check(nok == LATCH_CHECKS, "latch: %d of its %d checks ran and passed" % (nok, LATCH_CHECKS))
    done = "[latch] done: %d checks, 0 failed" % LATCH_CHECKS
    check(done in o and o[-1:] == ["status 0"], "latch: \"%s\", exit status 0 (%r)" % (done, o[-3:]))

    # ---- the RuSTy demo on the real pins ----
    if demo:
        o = run("wasm /sd/PLC/DEMO.WSM 50 40; echo status $?", 120)
        # no /dev/draw on QEMU: hmi_open's one complaint on stderr, then the cycles
        other = [l for l in o if l and not l.startswith("hmi: ")]
        good = (len(other) == 2 and other[1] == "status 0" and
                re.match(r"^cycles 40 overruns \d+ scan max \d+ us cycle max \d+ us level -?[0-9.]+$", other[0]))
        check(bool(good), "demo: 40 cycles of 50 ms on /dev/gpio/0-1, its summary, status 0 (%r)" % o)
finally:
    p.kill()
    p.wait()

sys.exit(1 if fails else 0)
