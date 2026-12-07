# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""board_patch.py BOARD_AD: the QEMU board file of the USB system test
(tests/imxrt/usbsys.sh, through t41image.sh's T41_BOARD_EXTRA) gets the
Teensy's second console line on USB: board_console_line, _epoch, _clock,
_putc and _rx_throttle as boards/teensy41/board.ad has them (copied from there, so
the test runs the Teensy's own console wiring)."""
import re, sys

path = sys.argv[1]
q = open(path).read()
t = open('boards/teensy41/board.ad').read()


def fn(src, name):
    m = re.search(r'^def ' + name + r'\(.*?(?=^\S)', src, re.S | re.M)
    assert m, name
    return m.group(0)


for name in ('board_console_line', 'board_console_epoch', 'board_console_clock', 'board_console_putc'):
    q = q.replace(fn(q, name), fn(t, name).replace('lpuart_putq(LPUART6_BASE, c)', '_uart0_putc(c)').replace('lpuart_putc(LPUART6_BASE, c)', '_uart0_putc(c)'))
# the throttle: the USB line held as on the Teensy, the UART as on this board
old = fn(q, 'board_console_rx_throttle')
q = q.replace(old, old.replace('def board_console_rx_throttle(on: uint32):\n',
                               'def board_console_rx_throttle(on: uint32):\n    if CONSOLE_USB != 0:\n        usb_cons_hold(cast[uint32](on != 0))     # tests/imxrt/usbsys: as boards/teensy41/board.ad\n'))
q = q.replace('from kernel.cpu import mmio_read32, mmio_write32\n',
              'from kernel.cpu import mmio_read32, mmio_write32\nfrom drivers.usb.acm import usb_cons_putc, usb_cons_hold, usb_cons_opens, usb_cons_clock\n', 1)
q += '''

# tests/imxrt/usbsys/board_patch.py: the Teensy's console lines
CONSOLE_USB: uint32 = 1
cons_only: uint32 = 0


def _uart0_putc(c: uint32):
    while (mmio_read32(0x40004004) & 1) != 0:
        c = c
    mmio_write32(0x40004000, c & 255)
'''
open(path, 'w').write(q)
