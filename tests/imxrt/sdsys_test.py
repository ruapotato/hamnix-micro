#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""sdsys_test.py SDSYS_BUILD_DIR TEENSY_BUILD_DIR

The card that keeps its power while the processor is reset (drivers/sd/sd.ad,
"a card left in the middle of something"; docs/boards/teensy41.md).

Emulator only.  The image is the Teensy's memory, kernel and programs with
the Teensy's card code over the model of uSDHC1 and a card
(tests/imxrt/sdsys.sh, tests/imxrt/sdsys_patch.py,
tests/imxrt/models/usdhc_model.ad); the card's blocks are 2 MB of the
emulator's memory with a FAT volume, and one word of memory tells the model
what the last reset left the card doing.

  1  a card just powered: found by the init thread after the scheduler
     started (the boot's time line), /sd and the card's /home; a program
     writes files to the card in a loop and `halt` is typed meanwhile: the
     reset finds the card in the transfer state, not busy, no data phase
     under way (the model's line), and blocks had been written.  (That the
     lock is waited for and had, against a writer that holds it nearly all
     the time, is tests/ktest_main.ad's test_quiesce: with this model's
     quick card the reset seldom falls into a write even unasked.)
  2  the card left in a multi-block write (only CMD12 takes it out): the
     boot recovers it and says so; /sd is read and written
  3  the card left programming, 300 ms of busy to go, deaf meanwhile: waited
     for, said, /sd works; no command but CMD12/CMD13 was sent while busy
  4  a card that holds DATA0 low for ever: one line, the boot goes on, the
     shell runs, /sd says there is no card, and asking again does not say it
     again; `halt` still ends
  5  an empty socket: one line, as before
  6  a card that does its own housekeeping (busy for up to 3 s after a
     write and between the blocks of one, deaf meanwhile; 2026-12-24: the
     real card did, and was taken for pulled): tests/sd/board_check.py is
     run on it; it must end "board-check: ok", the card never "removed",
     no command but CMD12 and CMD13 and no data sent while it was busy
  7  a card that hangs (busy for ever after its 400th block; 2026-12-24:
     the real card did, and the console hung with it): the write that
     meets it fails after one wait, everything after it fails at once,
     the shell and what is not on the card go on, /dev/sd/ctl says "busy
     since" and what the card last said, the card is not "removed", and
     `halt` ends the system
  8  a slow card (3 s of busy after every write; 2026-12-25: the real
     card took 15 to 30 s for each, and the system waited with it, the
     file system's lock held): while a program writes it the shell, /bin
     and /tmp go on; another program that wants the card waits behind it
     and Ctrl-C ends that wait; Ctrl-C ends the writer; `halt` in the
     middle of it waits for the card, and the reset finds it idle

Exit status 0 if every check passed."""
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import hm9p  # noqa: E402

K, T = sys.argv[1], sys.argv[2]
QEMU = os.environ.get("QEMU", "qemu-system-arm")
W = os.path.join(K, "runs")
fails = 0
runs = []


def check(cond, msg):
    global fails
    print(("[sdsys] ok: " if cond else "[sdsys] FAIL: ") + msg, flush=True)
    if not cond:
        fails += 1


def out(o):
    return [l for l in o.split("\n") if l and "\x1b" not in l and not l.startswith("hamsh$ ") and l != "0 0 0"]


def sym(name):
    o = subprocess.run(["llvm-nm", os.path.join(K, "hmicro.elf")], capture_output=True, text=True).stdout
    for l in o.split("\n"):
        w = l.split()
        if len(w) == 3 and w[2] == name:
            return int(w[0], 16)
    raise KeyError(name)


STATE = sym("__sd_model_state")
DISK = sym("__ramdisk_start")


class Run:
    def __init__(self, card, left, busy_ms=0):
        left |= busy_ms << 8
        st = os.path.join(W, "state-%d.bin" % left)
        with open(st, "wb") as f:
            f.write(left.to_bytes(4, "little"))
        argv = ["setpriv", "--pdeathsig", "TERM", QEMU, "-M", "mps2-an500", "-nographic", "-monitor", "none", "-serial", "stdio", "-serial", "null", "-serial", "null",
                "-no-reboot", "-icount", "shift=0,sleep=on",
                "-device", "loader,file=%s,addr=0x%x" % (card, DISK), "-device", "loader,file=%s,addr=0x%x,force-raw=on" % (st, STATE),
                "-kernel", os.path.join(K, "hmicro.elf")]
        self.tr = hm9p.Transport.command(argv)
        runs.append(self.tr.proc)
        self.boot = self.tr.read_until(b"hamsh$ ", 120).decode("latin-1")
        self.boot += self.tr.read_until(b"ed-readline-first", 60).decode("latin-1")
        self.boot = self.boot.replace("\r", "")

    def sh(self, cmd, timeout=120):
        self.tr.write(cmd.encode() + b"\r")
        self.tr.write(b"wc < /dev/null\r")
        return self.tr.read_until(b"0 0 0", timeout).decode("latin-1").replace("\r", "")

    def halt(self, line="halt"):
        """`halt`: the model's line about the card at the reset, as a dict."""
        self.tr.write(line.encode() + b"\r")
        o = self.tr.read_until(b"recoveries ", 60).decode("latin-1")
        o += self.tr.read_until(b"\n", 10).decode("latin-1")
        try:
            self.tr.proc.wait(timeout=20)
        except Exception:
            self.tr.proc.kill()
        m = re.search(r"sdmodel: at the reset: (.*)", o)
        w = m.group(1).split() if m else []
        d = dict(zip(w[0::2], (int(x) for x in w[1::2])))
        d["status0"] = "[hmicro] exit status 0" in o
        d["text"] = o
        d["running"] = "Running" in o
        return d


def card_image(name):
    p = os.path.join(W, name)
    if os.path.exists(p):
        os.unlink(p)
    note = os.path.join(W, "note.txt")
    with open(note, "w") as f:
        f.write("a note on the card\n")
    c = subprocess.run("truncate -s 2M '%s' && mformat -i '%s' -F -c 1 -v SDSYS :: && mcopy -i '%s' '%s' ::note.txt" % (p, p, p, note), shell=True)
    assert c.returncode == 0
    return p


def idle(d):
    return bool(d) and d.get("state") == 4 and d.get("busy") == 0 and d.get("data") == 0


def kmesg(r):
    return out(r.sh("grep -e sd: -e boot: /dev/kmesg"))


def run8():
    """a slow card: 3 s of busy after every write"""
    print("[sdsys] --- run 8: a slow card (3 s busy after every write): the system while a program writes it", flush=True)
    r = Run(card_image("card8.img"), 7)
    # (the shell's history is in its home, which is on the card: every
    # line typed would wait for the card too; this test's shell keeps it
    # in memory)
    r.sh("export HOME=/tmp ; cd /tmp", 120)
    # a writer in the background: 12 small files, each some writes of 3 s
    r.sh("echo 'for i in range(12): { echo line > /sd/w$i }' > /tmp/w")
    o = out(r.sh("hamsh /tmp/w & ; echo alive ; ls /bin | wc -l ; echo hi > /tmp/t ; cat /tmp/t ; ps | wc -l ; jobs", 120))
    check("alive" in o and "hi" in o and any("Running" in l for l in o),
          "while a program waits for the slow card, the shell, /bin, /tmp and ps go on: all answered, and the writer is still at it (%r)" % o[-4:])
    # another user of the card waits behind it, and Ctrl-C reaches it
    r.tr.write(b"cat /sd/note.txt ; echo cat-$status\r")
    time.sleep(1.5)
    r.tr.write(b"\x03")
    o2 = r.tr.read_until(b"\ncat-", 60).decode("latin-1") + r.tr.read_until(b"\n", 10).decode("latin-1")
    o = out(r.sh("jobs", 60))
    m2 = re.search(r"\ncat-(\d+)", o2.replace("\r", ""))
    check("a note on the card" not in o2 and m2 is not None and m2.group(1) != "0" and any("Running" in l for l in o),
          "another program that wants the card waits behind the writer; Ctrl-C ends its wait (%r), the writer still at it" % [l for l in o2.replace("\r", "").split("\n") if l][-2:])
    # Ctrl-C reaches a writer that waits for the card
    r.tr.write(b"hamsh /tmp/w ; echo fg-$status\r")
    time.sleep(1.5)
    r.tr.write(b"\x03")
    o3 = r.tr.read_until(b"\nfg-", 120).decode("latin-1") + r.tr.read_until(b"\n", 10).decode("latin-1")
    m3 = re.search(r"\nfg-(\d+)", o3.replace("\r", ""))
    check(m3 is not None and m3.group(1) != "0", "Ctrl-C ends a program in the foreground that writes the slow card (%r)" % [l for l in o3.replace("\r", "").split("\n") if l][-2:])
    o = out(r.sh("cat /dev/sd/ctl", 60))
    k = kmesg(r)
    check(not any("removed" in l or "does not finish" in l for l in k) and any(l.startswith("card ") for l in o), "the card was neither taken for pulled nor called hung; /dev/sd/ctl answers (%r)" % [l for l in o if l.startswith("card ")][:1])
    # halt while the writer is in a write: the reset waits for the card
    d = r.halt()
    line = "halt: the card is still writing" in d.get("text", "")
    check(d.get("status0") and d.get("state") == 4 and d.get("busy") == 0 and d.get("data") == 0,
          "halt while the card programs: the reset finds it idle (state 4, not busy)%s (%r)" % (", after the line \"the card is still writing\"" if line else "", {k2: d.get(k2) for k2 in ("state", "busy", "data", "writes", "cmd_busy")}))
    check(d.get("cmd_busy") == 0 and d.get("data_busy") == 0, "no command but CMD12 and CMD13 and no data was sent to the card while it was busy, by anyone")


def main():
    os.makedirs(W, exist_ok=True)
    if os.environ.get("SDSYS_RUNS") == "8":
        run8()
        return 1 if fails else 0

    print("[sdsys] --- run 1: a card just powered; `halt` while a program writes it", flush=True)
    r = Run(card_image("card1.img"), 0)
    k = kmesg(r)
    marks = [l for l in k if l.startswith("boot: ")]
    names = [l.split(" us ", 1)[1] for l in marks if " us " in l]
    check("sd: card of 2 MiB (SDHC/SDXC)" in r.boot and not any("recovered" in l for l in k),
          "boot: the card is identified through the Teensy's driver and the model (2 MiB, SDHC); nothing to recover")
    check("kernel: starting the scheduler" in names and "init: the card looked at (/sd)" in names
          and names.index("init: the card looked at (/sd)") > names.index("kernel: starting the scheduler")
          and names.index("init: the card looked at (/sd)") < names.index("init: starting the shell"),
          "boot: the card is looked at by the init thread, after the scheduler started and before the shell (%d marks)" % len(names))
    o = out(r.sh("cat /sd/note.txt ; echo saved > /home/f ; cat /sd/home/f"))
    check("home: /home is /sd/home, on the card" in r.boot and o[-2:] == ["a note on the card", "saved"],
          "/sd is the card's FAT volume and /home is on it, as when the card was found before the scheduler (%r)" % o[-2:])
    r.sh("echo 'for i in range(200): { cp /bin/hamsh /sd/x ; rm /sd/x }' > /tmp/w")
    r.sh("hamsh /tmp/w &")
    o = out(r.sh("sleep 0.5 ; jobs"))
    d = r.halt()
    check(any("Running" in l for l in o) and d.get("writes", 0) > 1000,
          "a shell in the background copies /bin/hamsh to the card and removes it, 200 times; it was still at it when `halt` was typed (%d blocks written by then)" % d.get("writes", 0))
    check(idle(d) and d.get("status0"),
          "`halt` during that: the reset finds the card in the transfer state, not busy, no data phase under way (%r)" % (d,))
    check(d.get("cmd_busy") == 0 and d.get("other") == 0, "... no command but CMD12 and CMD13 was sent to a busy card in all of the run; no register the model lacks was used")

    print("[sdsys] --- run 2: the card left in a multi-block write", flush=True)
    r = Run(card_image("card2.img"), 1)
    k = kmesg(r)
    rec = [l for l in k if "recovered" in l]
    check(len(rec) == 1 and "sd: the card was left in a transfer (it answered CMD12)" in rec[0] and "sd: card of 2 MiB (SDHC/SDXC)" in r.boot,
          "boot: the card is recovered (CMD12 answered) and identified; one line says so (%r)" % rec)
    o = out(r.sh("cat /sd/note.txt ; echo two > /sd/t.txt ; cat /sd/t.txt"))
    check("home: /home is /sd/home, on the card" in r.boot and o[-2:] == ["a note on the card", "two"], "/sd is read and written; /home is on the card (%r)" % o[-2:])
    d = r.halt()
    check(idle(d) and d.get("recoveries") == 1 and d.get("status0"), "halt: the card idle at the reset; one recovery counted by the driver (%r)" % (d,))

    print("[sdsys] --- run 3: the card left programming, deaf while busy", flush=True)
    r = Run(card_image("card3.img"), 2)
    k = kmesg(r)
    rec = [l for l in k if "recovered" in l]
    m = re.search(r"sd: the card was left busy, DATA0 low for (\d+) ms more: recovered", rec[0]) if len(rec) == 1 else None
    check(m is not None and 290 <= int(m.group(1)) <= 310, "boot: DATA0 is waited for (300 ms in the model) and the card identified; one line says so (%r)" % rec)
    o = out(r.sh("cat /sd/note.txt"))
    d = r.halt()
    check(o[-1:] == ["a note on the card"] and idle(d) and d.get("cmd_busy") == 0, "/sd is read; nothing but CMD12 and CMD13 was sent while the card was busy (%r)" % (d,))

    print("[sdsys] --- run 4: a card that holds DATA0 low for ever", flush=True)
    r = Run(card_image("card4.img"), 3)
    o = out(r.sh("ls /sd ; echo ls-$status ; sleep 1.2 ; ls /sd ; sleep 1.2 ; ls /sd/note.txt ; echo up"))
    k = kmesg(r)
    stuck = [l for l in k if "holds DATA0 low" in l]
    check(len(stuck) == 1 and "1000 ms waited" in stuck[0] and "home: /home is in memory (no card)" in r.boot,
          "boot: one line about the card (1000 ms waited), /home in memory, and the shell runs (%r)" % stuck)
    check(o[-1:] == ["up"] and "ls-1" in o,
          "/sd has nothing; asked three times over three seconds, the line is not said again (%r)" % o[-4:])
    d = r.halt()
    check(d.get("status0") and d.get("writes") == 0, "halt ends the system all the same; nothing was written to the card (%r)" % (d,))

    print("[sdsys] --- run 5: an empty socket", flush=True)
    r = Run(card_image("card5.img"), 4)
    o = out(r.sh("ls /sd ; sleep 1.2 ; ls /sd ; echo up"))
    k = kmesg(r)
    none = [l for l in k if "no usable card" in l]
    check(len(none) == 1 and "error 10 at CMD41" in none[0] and o[-1:] == ["up"], "boot: one line (no usable card, error 10 at CMD41), not said again when /sd is asked for (%r)" % none)
    d = r.halt()
    check(d.get("status0"), "halt")

    print("[sdsys] --- run 6: a card that is busy when it chooses, up to 3 s; the board's card check on it", flush=True)
    c6 = card_image("card6.img")
    subprocess.run(["mcopy", "-i", c6, os.path.join(HERE, "..", "sd", "board_check.py"), "::board_check.py"], check=True)
    r = Run(c6, 5)
    o = r.sh("hamsh /sd/board_check.py ; echo st-$status", 1800)
    bl = [l for l in o.split("\n") if l.startswith("board-check: ")]
    for l in bl:
        print("[sdsys]   " + l, flush=True)
    k = kmesg(r)
    check(bool(bl) and bl[-1] == "board-check: ok" and "st-0" in o, "hamsh /sd/board_check.py on that card ends \"board-check: ok\" (%r)" % (bl[-1:] or o[-200:]))
    check(not any("removed" in l or "DATA0" in l for l in k), "the card was never taken for pulled or stuck (%r)" % [l for l in k if "removed" in l or "DATA0" in l])
    d = r.halt()
    check(idle(d) and d.get("status0") and d.get("cmd_busy") == 0 and d.get("data_busy") == 0 and d.get("other") == 0,
          "halt: the card idle; no command but CMD12 and CMD13 and no data was sent while it was busy (%r)" % (d,))
    check(d.get("busy_max_ms", 0) >= 1000, "... and it was busy for %d ms at its longest (%d blocks written)" % (d.get("busy_max_ms", 0), d.get("writes", 0)))

    print("[sdsys] --- run 7: a card that hangs for ever at its 400th block", flush=True)
    r = Run(card_image("card7.img"), 6)
    r.sh("echo 'for i in range(300): { cp /bin/hamsh /sd/x ; rm /sd/x }' > /tmp/w")
    o = out(r.sh("hamsh /tmp/w > /tmp/log ; echo st-$status ; tail -c 300 /tmp/log", 600))
    check(any(l.startswith("st-") for l in o), "a program that writes the card until it hangs comes back to the prompt (%r)" % o[-3:])
    o = out(r.sh("echo alive ; ls /bin | wc -l ; echo hi > /tmp/t ; cat /tmp/t ; ls /sd ; echo ls-$status ; echo x > /sd/y ; echo wr-$status ; cat /sd/note.txt ; echo rd-$status"))
    check("alive" in o and "hi" in o and "wr-1" in o and "rd-1" in o and any("the card is busy and does not answer" in l for l in o),
          "the shell goes on: /bin and /tmp work; /sd answers at once with \"the card is busy and does not answer\" (%r)" % o[-6:])
    o = out(r.sh("cat /dev/sd/ctl ; sleep 2.5 ; ls /sd/note.txt ; cat /dev/sd/ctl"))
    busy = [l for l in o if l.startswith("state busy since ")]
    said = [l for l in o if l.startswith("card CMD13 last said:")]
    check(len(busy) == 2 and int(busy[1].split()[3]) >= int(busy[0].split()[3]) + 2 and any(l.startswith("card hung") for l in o) and len(said) == 2 and "DATA0 then 0 now 0" in said[1]
          and any(l.startswith("card waits over 100 ms") and " hung 1 " in l for l in o),
          "/dev/sd/ctl: \"state busy since N s\", the seconds going on; the card hung, what CMD13 last said and DATA0, the counters (%r)" % (busy + said))
    k = kmesg(r)
    line = [l for l in k if "the card is busy and does not finish" in l]
    check(len(line) == 1 and not any("removed" in l for l in k), "one line in /dev/kmesg about it; the card was not taken for pulled (%r)" % k[-3:])
    d = r.halt()
    check(d.get("status0") and d.get("hangs") == 1 and d.get("cmd_busy") == 0 and 1 <= d.get("probes", 0) <= 40,
          "halt ends the system; one hang, %d probes, no command but CMD12 and CMD13 sent to the busy card (%r)" % (d.get("probes", 0), d))
    run8()
    return 1 if fails else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as e:
        import traceback
        traceback.print_exc()
        print("[sdsys] FAIL: %s: %s" % (type(e).__name__, e), flush=True)
        code = 1
    finally:
        for p in runs:
            if p.poll() is None:
                p.kill()
    print("[sdsys] %d failed" % fails, flush=True)
    sys.exit(code)
