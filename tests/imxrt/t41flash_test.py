#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The software way into PJRC's bootloader, without a Teensy:
#   1. the Teensy image (build/teensy41/hmicro.elf): cpu_bkpt_loader is
#      BKPT #251; t41_loader calls it and reads OCOTP CFG5 (0x401F4460, the
#      secure-mode bit PJRC checks first); board_power_ctl (`loader`) and
#      board_halt (`halt loader`, status 76) call t41_loader;
#   2. tools/t41flash.py against stand-in serial ports (pseudo-terminals):
#      a Feather (answers `uname -m` with feather-nrf52840) is left alone, a
#      Teensy (teensy41) gets `echo loader > /dev/power/ctl`; then the
#      loader command, run through a stand-in, is teensy_loader_cli
#      --mcu=TEENSY41 -w -v HEX; with no Teensy, only the loader command.
#   tests/imxrt/t41flash_test.py build/teensy41/hmicro.elf build/teensy41/hmicro.hex
import os, pty, re, subprocess, sys, tempfile, threading, time

elf, hexfile = sys.argv[1], sys.argv[2]
fails = 0


def check(ok, what):
    global fails
    print("[t41flash] %s: %s" % ("ok" if ok else "FAIL", what))
    if not ok:
        fails += 1


OBJDUMP = os.environ.get("OBJDUMP", "llvm-objdump")
dis = subprocess.run([OBJDUMP, "-d", "--triple=thumbv7em", elf], capture_output=True, text=True).stdout


def body(name):
    m = re.search(r"^[0-9a-f]+ <%s>:\n(.*?)(?=\n\n|\n[0-9a-f]+ <)" % re.escape(name), dis, re.S | re.M)
    return m.group(1) if m else ""


def addr(name):
    m = re.search(r"^([0-9a-f]+) <%s>:" % re.escape(name), dis, re.M)
    return m.group(1).lstrip("0") if m else "none"


bk = body("cpu_bkpt_loader")
check(re.search(r"\bbefb\b\s+bkpt\s+#0xfb", bk) is not None, "cpu_bkpt_loader is BKPT #251 (0xbefb)")
tl = body("t41_loader")
check(re.search(r"\b(bl|b\.w)\s+0x0*%s\b" % addr("cpu_bkpt_loader"), tl) is not None, "t41_loader calls cpu_bkpt_loader")
# the OCOTP CFG5 address, as a literal or built with movw/movt
check("0x401f4460" in tl.lower() or ("#0x4460" in tl.lower() and "#0x401f" in tl.lower()), "t41_loader reads OCOTP CFG5 (0x401F4460) first")
for f in ("board_power_ctl", "board_halt"):
    check(re.search(r"\b(bl|b\.w)\s+0x0*%s\b" % addr("t41_loader"), body(f)) is not None, "%s calls t41_loader" % f)


# ---- the tool, against pseudo-terminals ----
def fake_board(answer, log):
    """A pty that answers `uname -m` with `answer` and records every line."""
    m, s = pty.openpty()
    name = os.ttyname(s)

    def run():
        buf = b""
        while True:
            try:
                d = os.read(m, 1024)
            except OSError:
                return
            if not d:
                return
            buf += d
            while b"\r" in buf:
                line, buf = buf.split(b"\r", 1)
                log.append(line.decode("latin-1"))
                if line.endswith(b"uname -m"):
                    os.write(m, b"uname -m\r\n" + answer.encode() + b"\r\nhamsh$ ")
    threading.Thread(target=run, daemon=True).start()
    return name, s


tmp = tempfile.mkdtemp()
stand_in = os.path.join(tmp, "loader.sh")
with open(stand_in, "w") as f:
    f.write("#!/bin/sh\necho \"$@\" > %s/loader.args\n" % tmp)
os.chmod(stand_in, 0o755)
flog, tlog = [], []
def board_name(b):                      # what `uname -m` answers on the board: its board_name()
    m = re.search(r'def board_name\(\) -> Ptr\[uint8\]:\s*\n\s*return "([^"]+)"', open("boards/%s/board.ad" % b).read())
    return m.group(1)
fname, fs = fake_board("Adafruit Feather nRF52840 Express (Nordic nRF52840)", flog)   # (the retired Feather's board_name, tag feather-legacy)
tname, ts = fake_board(board_name("teensy41"), tlog)
d = os.path.join(tmp, "by-id"); os.mkdir(d)
os.symlink(fname, os.path.join(d, "usb-Hamnix_Micro_Hamnix_Micro_console_A-if00"))
os.symlink(tname, os.path.join(d, "usb-Hamnix_Micro_Hamnix_Micro_console_B-if00"))
env = dict(os.environ, T41FLASH_LOADER=stand_in, T41FLASH_PORTS=os.path.join(d, "usb-Hamnix_Micro_*"))
r = subprocess.run([sys.executable, "-I", "tools/t41flash.py", hexfile], env=env, capture_output=True, text=True, timeout=60)
time.sleep(0.3)
print(r.stdout.rstrip())
check(r.returncode == 0, "t41flash.py ran (status %d)" % r.returncode)
check(not any("loader" in l for l in flog) and any("uname -m" in l for l in flog), "the Feather was asked `uname -m` and left alone")
check(any(l.endswith("echo loader > /dev/power/ctl") for l in tlog), "the Teensy got `echo loader > /dev/power/ctl`")
args = open(os.path.join(tmp, "loader.args")).read().split() if os.path.exists(os.path.join(tmp, "loader.args")) else []
check(args == ["--mcu=TEENSY41", "-w", "-v", hexfile], "then teensy_loader_cli --mcu=TEENSY41 -w -v %s (got %s)" % (hexfile, args))
os.remove(os.path.join(tmp, "loader.args")) if args else None
env["T41FLASH_PORTS"] = os.path.join(tmp, "none-*")
r = subprocess.run([sys.executable, "-I", "tools/t41flash.py", hexfile], env=env, capture_output=True, text=True, timeout=60)
check(r.returncode == 0 and "press the Teensy's program button" in r.stdout and os.path.exists(os.path.join(tmp, "loader.args")),
      "with no Hamnix Teensy: the button is asked for and teensy_loader_cli waits (-w)")
print("[t41flash] %d failed" % fails)
sys.exit(1 if fails else 0)
