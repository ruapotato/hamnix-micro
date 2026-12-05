#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""t41flash.py -- write a Hamnix Micro image to a Teensy 4.1 without
pressing its program button, when the Teensy runs Hamnix Micro now.
Python standard library only, plus PJRC's teensy_loader_cli.

    tools/t41flash.py [HEX]             (default build/teensy41/hmicro.hex)
    tools/t41flash.py --dry-run [HEX]   only say what would be done
    make BOARD=teensy41 flash

What it does:
  1. looks at every Hamnix Micro USB console (/dev/serial/by-id/
     usb-Hamnix_Micro_*): types Ctrl-C and `uname -m` at its shell, and
     takes the one whose `uname -m` names the Teensy 4.1 (a Feather on the same PC
     answers otherwise and is left alone);
  2. types `echo loader > /dev/power/ctl` there: the Teensy drains its
     USB console and restarts into PJRC's bootloader (BKPT #251, as PJRC's
     own core does; boards/teensy41/board.ad, t41_loader);
  3. runs `teensy_loader_cli --mcu=TEENSY41 -w -v HEX`, which waits for the
     bootloader, writes the image and restarts the board.
With no Hamnix Teensy found, step 3 alone: teensy_loader_cli waits until
the program button is pressed.
"""
import glob, os, select, sys, termios, time, subprocess

LOADER = os.environ.get("T41FLASH_LOADER", "teensy_loader_cli")    # (the test puts a stand-in here)
PORTS = os.environ.get("T41FLASH_PORTS", "/dev/serial/by-id/usb-Hamnix_Micro_*")


def open_tty(path):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = 0                                    # iflag: raw
    a[1] = 0                                    # oflag
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0                                    # lflag: no echo, no canon
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def talk(fd, text, secs):
    os.write(fd, text.encode())
    got = b""
    end = time.time() + secs
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                got += os.read(fd, 4096)
            except BlockingIOError:
                pass
    return got.decode("latin-1")


def find_teensy():
    for path in sorted(glob.glob(PORTS)):
        try:
            fd = open_tty(path)
        except OSError as e:
            print("t41flash: %s: %s (in use?); skipped" % (path, e.strerror))
            continue
        try:
            talk(fd, "\x03\r", 0.5)
            out = talk(fd, "uname -m\r", 1.5)
        finally:
            os.close(fd)
        if "Teensy 4.1" in out:                 # board_name() of boards/teensy41
            return path
        print("t41flash: %s is not a Teensy 4.1 running Hamnix Micro; left alone" % path)
    return None


def main():
    args = sys.argv[1:]
    dry = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    hexfile = args[0] if args else "build/teensy41/hmicro.hex"
    if not os.path.exists(hexfile):
        sys.exit("t41flash: %s: no such file (make BOARD=teensy41)" % hexfile)
    if not dry and subprocess.call(["sh", "-c", "command -v %s >/dev/null" % LOADER]) != 0:
        sys.exit("t41flash: %s is not installed" % LOADER)
    port = find_teensy()
    if port is None:
        print("t41flash: no Hamnix Micro Teensy on USB: press the Teensy's program button")
    elif dry:
        print("t41flash: would type `echo loader > /dev/power/ctl` at %s" % port)
    else:
        fd = open_tty(port)
        try:
            os.write(fd, b"echo loader > /dev/power/ctl\r")
            time.sleep(0.3)
        except OSError:
            pass                                # the device may already be gone
        try:
            os.close(fd)
        except OSError:
            pass
        print("t41flash: %s: restarting into PJRC's bootloader" % port)
    cmd = [LOADER, "--mcu=TEENSY41", "-w", "-v", hexfile]
    print("t41flash: " + " ".join(cmd))
    if dry:
        return 0
    # The bootloader stays up after a failed write ("error writing to Teensy", seen on the real board through a
    # USB hub now and then), so another try needs no button.
    for attempt in range(5):
        rc = subprocess.call(cmd)
        if rc == 0:
            return 0
        print("t41flash: %s failed (status %d); trying again" % (LOADER, rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
