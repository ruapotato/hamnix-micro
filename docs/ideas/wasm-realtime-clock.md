<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# wasm: CLOCK_REALTIME from the system's clock

Out of scope for the PLC work of 2026-12-21; noted for later. A small
change in `user/progs/wasm.c`.

**Today.** The runner answers every WASI clock, `CLOCK_REALTIME` too, with
the time since boot (`hmicro_ticks_us`): right for the PLC's timers (TON,
TOF, the scan cycle need a steady clock), wrong for the date: a program
asking for it gets 1970 plus the uptime. It shows in RuSTy's date and time
of day functions, timestamps in logs, TLS certificates.

**The system has the time.** `/dev/time` is the system clock (Plan 9's:
`SECONDS NANOSECONDS TICKS HZ`), set at boot from the chip's clock where
the board has one (the Teensy's SNVS real-time clock, kept through resets,
and with a coin cell on VBAT through power off; `soc/imxrt1062/snvs.ad`,
untested on hardware), by `date -s` or `sntp`; `0 0` while unset.

**The change.** At the first `CLOCK_REALTIME` read, read `/dev/time` once
and keep the offset from the tick clock; then realtime = ticks + offset
(re-read now and then, or when the clock is set). `clock_res_get` the
same. An unset clock stays since-boot, as now. A test: the runner's
`clock_gettime(CLOCK_REALTIME)` against `/dev/time` on the QEMU board
after `date -s`.
