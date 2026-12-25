# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""sdsys_patch.py BOARD_AD: the QEMU board file of the card system test
(tests/imxrt/sdsys.sh, through t41image.sh's T41_BOARD_EXTRA) gets the
Teensy 4.1's card socket in place of its RAM disk: board_storage_ok,
board_storage_probe, board_storage_socket and what they say are copied from
boards/teensy41/board.ad, so the test runs the Teensy's own code over
drivers/sd/sd.ad and soc/imxrt/usdhc.ad, against the model of uSDHC1 and a
card (tests/imxrt/models/usdhc_model.ad) whose blocks are the RAM disk's
memory, where the harness loads a FAT image.  board_storage_init is the
Teensy's without its clock and pins.  The word at __sd_model_state, which
the harness loads, says what the last reset left the card doing:
  0  a card just powered
  1  in a multi-block write (the "rcv" state), a card that only CMD12 takes
     out of a transfer
  2  programming: DATA0 low for 300 ms more, nothing heard meanwhile
  3  DATA0 low for ever, nothing answered
  4  no card in the socket
  5  a card just powered that does its own housekeeping: busy for up to
     3 s more after a write and between the blocks of one (mostly some
     milliseconds), and deaf to everything but CMD12 and CMD13 meanwhile
  6  a card just powered that hangs: the busy after its 400th block
     written from the boot on lasts an hour, deaf meanwhile
  7  a slow card: busy for 3 s after every write, deaf meanwhile
The model's time follows the scheduler's clock as well as delay_us (the
driver sleeps while it waits for a busy card).
Bits 8 and up, if not 0: the milliseconds the card is busy after a write
(2 otherwise).
At the system's own reset (board_halt) the model says, in a line that
starts "sdmodel:", what state the reset finds the card in."""
import re, sys

path = sys.argv[1]
q = open(path).read()
t = open('boards/teensy41/board.ad').read()


def fn(src, name):
    m = re.search(r'^def ' + name + r'\(.*?(?=^\S)', src, re.S | re.M)
    assert m, name
    return m.group(0)


for name in ('board_storage_init', 'board_storage_ok', 'board_storage_probe', 'board_storage_socket', 'board_halt'):
    q = q.replace(fn(q, name), '')
old = 'from kernel.print import kputs\n'
assert old in q
q = q.replace(old, '''from kernel.print import kputs, kput_u64, kquiet
from kernel.block.blk import register_blockdev, blk_set_capacity
from drivers.sd.sd import sd_init, sd_read, sd_write, sd_capacity, sd_alive, sd_last_cmd, sd_last_error, sd_hc, sd_left_busy_ms, sd_left_stop, sd_recoveries, SD_E_NOCARD, SD_E_STUCK
from drivers.sd.sd import sd_waits, sd_wait_max_ms, sd_retries, sd_text, sd_hangs, sd_probes, sd_busy
from kernel.block.blk import blk_text_fn, blk_text_set, blk_busy_fn, blk_busy_set
from kernel.sched.core import sched_now
from tests.imxrt.models.usdhc_model import muh_clock_fn, muh_clock_set, muc_hang_at, muc_hang_us, muc_rand_us, muc_data_busy, muc_busy_max, muc_attach, muc_power, muc_leave, muc_busy, muc_state, muc_quirks, muc_prog_us, muc_present, muc_writes, muc_cmds, muc_cmd_busy, muc_cmd12, muc_cmd0, muh_dir, muh_tc_wait, muh_r1b, muh_other, MUC_RCV, MUC_PRG, MUC_Q_BUSY_DEAF, MUC_Q_DATA_DEAF, MUC_DEAD
''', 1)
m = re.search(r'^t41_sd_slot: int32 = -1\n.*?(?=^def _sd_say_card)', t, re.S | re.M)
assert m
q += '''

# ---- tests/imxrt/sdsys_patch.py: the Teensy 4.1's card socket over the model ----
extern def __ramdisk_start()
extern def __ramdisk_size()
extern def __sd_model_state()

USDHC1_BASE: uint64 = 0x402C0000
usdhc_root_hz: uint32 = 0
''' + m.group(0) + '''def _sdm_clock() -> uint64:
    return sched_now() * 1000


''' + fn(t, '_sd_say_card') + fn(t, '_sd_say_fail') + '''def board_storage_init() -> int32:
    usdhc_root_hz = 198000000
    muc_attach(cast[Ptr[uint8]](cast[uint64](&__ramdisk_start)), cast[uint32](cast[uint64](&__ramdisk_size) / 512))
    muc_power()
    word: uint32 = mmio_read32(cast[uint64](&__sd_model_state))
    left: uint32 = word & 0xFF
    if left == 1:
        muc_quirks = MUC_Q_DATA_DEAF
        muc_leave(MUC_RCV, 0)
    elif left == 2:
        muc_quirks = MUC_Q_BUSY_DEAF
        muc_prog_us = 300000
        muc_leave(MUC_PRG, 0)
        muc_prog_us = 2000
    elif left == 3:
        muc_quirks = MUC_DEAD
    elif left == 4:
        muc_present = 0
    elif left == 5:
        muc_quirks = MUC_Q_BUSY_DEAF | MUC_Q_DATA_DEAF
        muc_rand_us = 3000000
    elif left == 6:
        muc_quirks = MUC_Q_BUSY_DEAF | MUC_Q_DATA_DEAF
        muc_hang_at = 400
        muc_hang_us = 3600000000
    elif left == 7:
        muc_quirks = MUC_Q_BUSY_DEAF | MUC_Q_DATA_DEAF
        muc_prog_us = 3000000
    muh_clock_fn = _sdm_clock           # (the driver sleeps while it waits for a busy card)
    muh_clock_set = 1
    blk_text_fn = sd_text
    blk_text_set = 1
    blk_busy_fn = sd_busy
    blk_busy_set = 1
    if (word >> 8) != 0:
        muc_prog_us = cast[uint64](word >> 8) * 1000
    t41_sd_slot = register_blockdev("sd0", 0, sd_read, sd_write)
    return t41_sd_slot


''' + fn(t, 'board_storage_ok') + fn(t, 'board_storage_probe') + fn(t, 'board_storage_socket') + '''def board_halt(code: uint32):
    kputs("sdmodel: at the reset: state ")
    b: uint32 = muc_busy()
    kput_u64(cast[uint64](muc_state))
    kputs(" busy ")
    kput_u64(cast[uint64](b))
    kputs(" data ")
    kput_u64(cast[uint64](muh_dir + muh_tc_wait + muh_r1b))
    kputs(" writes ")
    kput_u64(cast[uint64](muc_writes))
    kputs(" cmds ")
    kput_u64(cast[uint64](muc_cmds))
    kputs(" cmd_busy ")
    kput_u64(cast[uint64](muc_cmd_busy))
    kputs(" other ")
    kput_u64(cast[uint64](muh_other))
    kputs(" data_busy ")
    kput_u64(cast[uint64](muc_data_busy))
    kputs(" busy_max_ms ")
    kput_u64(muc_busy_max / 1000)
    kputs(" waits ")
    kput_u64(cast[uint64](sd_waits))
    kputs(" wait_max_ms ")
    kput_u64(cast[uint64](sd_wait_max_ms))
    kputs(" retries ")
    kput_u64(cast[uint64](sd_retries))
    kputs(" hangs ")
    kput_u64(cast[uint64](sd_hangs))
    kputs(" probes ")
    kput_u64(cast[uint64](sd_probes))
    kputs(" recoveries ")
    kput_u64(cast[uint64](sd_recoveries))
    kputs("\\n")
    if board_halt_set != 0:
        h: Fn[int32] = board_halt_fn
        h()
    return
'''
open(path, 'w').write(q)
