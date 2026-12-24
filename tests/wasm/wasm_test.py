#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Yevhenii Ponomar
"""wasm_test.py BUILD_DIR MACHINE

`wasm`, the WebAssembly runner (docs/wasm.md): the programs of
tests/wasm/progs, compiled for wasm32-wasi by tools/wasm-sdk.sh's wasm-cc,
put on a copy of the card and run at the shell:

  hello   arguments, output, a file written and read back, the clock and
          a sleep (poll_oneoff), the exit status
  fib     work (fib 24 right), a recursion without end trapped (status 1,
          the system still there), a loop without end ended by Ctrl-C
  files   a directory listed, stat of a file, a directory and nothing,
          mkdir/rename/unlink/rmdir, random bytes, a /proc file
  clock   CLOCK_MONOTONIC read 200000 times never goes back (the board's
          fraction of a tick read across the tick's wrap did)
  bounds  counts and lengths that wrap in 32 bits are refused; results
          stored at odd addresses arrive

and `wasm --help`, a file that is not there and a file that is not wasm.

Prints "[wasm] ok:" or "[wasm] FAIL:" per check; exit status 1 on a
failure.  Without a wasm32 compiler or WASI sysroot it prints
"[wasm] skipped: ..." and exits 0."""
import os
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
W = os.path.join(B, "wasmtest")
QEMU = os.environ.get("QEMU", "qemu-system-arm")
SD_ADDR = "0x20200000"
fails = 0


def check(cond, msg):
    global fails
    print(("[wasm] ok: " if cond else "[wasm] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def skip(why):
    print("[wasm] skipped: " + why, flush=True)
    sys.exit(0)


# ---- the programs ------------------------------------------------------------
if not os.path.exists(os.path.join(B, "user", "wasm")):
    skip("this board's image has no wasm")
r = subprocess.run(["bash", os.path.join(ROOT, "tools", "wasm-sdk.sh")], capture_output=True, text=True)
if r.returncode != 0:
    skip("no wasm32 toolchain (tools/wasm-sdk.sh: %s)" % (r.stderr.strip().splitlines() or ["?"])[-1])
os.makedirs(W, exist_ok=True)
progs = {}
for name in ("hello", "fib", "files", "clock", "bounds"):
    out = os.path.join(W, name + ".wasm")
    r = subprocess.run([os.path.join(SDK, "wasm-cc"), "-O2", "-o", out,
                        os.path.join(HERE, "progs", name + ".c")], capture_output=True, text=True)
    check(r.returncode == 0, "%s.c compiles for wasm32-wasi%s" % (name, "" if r.returncode == 0 else ": " + r.stderr[-300:]))
    progs[name] = out
if fails:
    sys.exit(1)

card = os.path.join(W, "sd.img")
shutil.copyfile(os.path.join(B, "sd.img"), card)
subprocess.run(["mmd", "-i", card, "::WASM"], check=True)
for name, path in progs.items():
    subprocess.run(["mcopy", "-i", card, path, "::WASM/%s.WSM" % name.upper()], check=True)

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

    o = run("wasm --help")
    check(o == ["usage: wasm [-s STACK] FILE.wasm [ARG ...]"], "wasm --help: the usage on standard output (%r)" % o)

    o = run("wasm /sd/WASM/HELLO.WSM one 'two words'; echo status $?")
    want = ["hello from wasm", "  arg: one", "  arg: two words", "read back: written by wasm 42", "slept ok", "status 0"]
    check(o == want, "hello: arguments, a file, the clock, a sleep (%r)" % o)
    o = run("cat /tmp/wasm.txt")
    check(o == ["written by wasm 42"], "hello: its file is in the system's /tmp (%r)" % o)
    o = run("wasm /sd/WASM/HELLO.WSM fail > /dev/null; echo status $?")
    check(o == ["status 7"], "hello: the program's exit status is the process's (%r)" % o)

    o = run("wasm /sd/WASM/FIB.WSM 24")
    check(len(o) == 1 and o[0].startswith("fib(24) = 46368 in "), "fib 24: right (%r)" % o)
    o = run("wasm /sd/WASM/FIB.WSM deep; echo status $?", 120)
    check(o == ["wasm: /sd/WASM/FIB.WSM: [trap] stack overflow", "status 1"],
          "fib deep: a recursion without end is a trap, status 1 (%r)" % o)
    o = run("echo still here")
    check(o == ["still here"], "the shell after the trap (%r)" % o)

    buf = b""
    send(b"wasm /sd/WASM/FIB.WSM spin\n")
    until(b"\xff", 3)              # let it run
    send(b"\x03")
    until(b"hamsh$ ", 10)
    o = run("echo status $?")
    check(o == ["status 130"], "fib spin: ended by Ctrl-C (%r)" % o)
    o = run("ps")
    check(not any(l.split()[-1:] == ["wasm"] for l in o[1:]), "fib spin: no wasm process left (%r)" % o)

    o = run("wasm /sd/WASM/FILES.WSM; echo status $?")
    want = ["listed ok", "stat ok", "stat dir ok", "stat missing ok", "paths ok", "random ok", "proc ok", "status 0"]
    check(o == want, "files: readdir, stat, paths, random, /proc (%r)" % o)

    o = run("wasm /sd/WASM/CLOCK.WSM; echo status $?", 300)
    check(len(o) == 2 and o[0].endswith(": monotonic") and o[1] == "status 0",
          "clock: the monotonic clock never goes back over 200000 readings (%r)" % o)

    trap = "wasm: /sd/WASM/BOUNDS.WSM: [trap] out of bounds memory access"
    for t in ("write", "read", "poll"):
        o = run("wasm /sd/WASM/BOUNDS.WSM %s; echo status $?" % t)
        check(o == [trap, "status 1"], "bounds %s: a table whose size wraps is a trap (%r)" % (t, o))
    for t in ("path", "iov"):
        o = run("wasm /sd/WASM/BOUNDS.WSM %s; echo status $?" % t)
        check(o == ["%s: 28" % t, "status 0"], "bounds %s: a length that wraps is EINVAL (%r)" % (t, o))

    o = run("wasm /sd/WASM/BOUNDS.WSM align; echo status $?")
    check(o == ["align: 0", "status 0"],
          "bounds align: results stored at addresses that are no multiple of 4 arrive whole (%r)" % o)

    buf = b""
    send(b"wasm /sd/WASM/BOUNDS.WSM forever\n")
    until(b"\xff", 3)              # a wait of 2^64 - 1 ns does not come back by itself
    came_back = b"forever: " in buf
    send(b"\x03")
    until(b"hamsh$ ", 10)
    o = run("echo status $?")
    check(not came_back and o == ["status 130"],
          "bounds forever: a sleep of 2^64 - 1 ns lasts until Ctrl-C (came back: %r, %r)" % (came_back, o))

    o = run("wasm /sd/WASM/NOPE.WSM; echo status $?")
    check(o == ["wasm: /sd/WASM/NOPE.WSM: cannot read", "status 1"], "a file that is not there (%r)" % o)
    o = run("wasm /sd/README.TXT; echo status $?")
    check(o == ["wasm: /sd/README.TXT: malformed Wasm binary", "status 1"], "a file that is not wasm (%r)" % o)
finally:
    p.kill()
    p.wait()

sys.exit(1 if fails else 0)
