<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Periodic reservations: cyclic tasks (OBs) for any program

Out of scope for the wasm/PLC work of 2026-12-21; noted for later. Not
for the PLC alone: any process, native or wasm, may use it; programs that
do not are not changed or slowed.

**Today.** Fixed priorities 0 to 7, round robin within one with 10 ms
slices (handbook 6.1). Every level is taken: 0 the fault-report collector,
2 `init` and the keyboard, 3 the display, touch and the busy reaper, 4
every process (`kernel/proc.ad`), 5 the panel console and CardKB, 6 the
idle reaper and the LED, 7 idle; only **1 is free**. Nothing in user space
changes a priority (`sched_set_prio`, `kernel/sched/core.ad`, is the
kernel's own). A PLC woken from its sleep waits behind every ready process
of its priority. System calls run on the thread's own kernel stack and can
be preempted; only critical sections (BASEPRI) and shared locks hold a
woken thread off. CPU time is charged in whole ticks to whoever is current
at the tick (`sched_tick_n`).

**What real-time means here.** Not speed: a known worst case, enforced.
A commercial PLC lets its main program (OB1) run free and its cycle float,
with a watchdog on the longest cycle; what needs a fixed interval (PID, a
sample rate) runs as a cyclic task (OB35) on a timer above it. The process
image (`lib/plcrt`) gives consistency, not timing.

**The idea.** Plan 9's way (its real-time scheduler took `period`, `cost`,
`admit` in `/proc/N/ctl`), cut down:

1. *Reservations in the kernel.* A thread may hold one: released every P,
   may run C of it.
   * While it has budget it runs at priority 1: above every process, and
     above the display, touch and keyboard threads too. Among reserved
     threads the shorter period goes first (rate monotonic): an ordered
     insert into level 1, or a scan of the slots, not more levels.
   * **Charged in microseconds**, at switch-in and switch-out, for reserved
     threads only (`sched_now_us`): a tick-sampled 2 ms budget is really 1
     to 3 ms, and a thread that blocks before every tick would never be
     charged. The same clock gives `maxrun_us`.
   * Budget spent: back to priority 4 until its next period, an overrun
     counted. A runaway task cannot freeze flick.
   * **Replenished lazily**: at switch-in and at the tick, a new period
     (`now / P` moved on) gives the budget back and promotes. No release
     timer, nothing new in the timer queue (it holds waiting threads), and
     tickless idle unchanged: a reader of `/dev/rt` is a timed wait already.
   * Admission: refused when the sum of C/P would pass 50%, or when P < 4 ms
     or C > P/2. The rest of the system always keeps half; the harmonic
     periods of OBs make 50% safe with margin (rate monotonic's bound is
     100% for them).
   * **Priority inheritance**: release and expiry change `base_prio`; they
     lower `prio` only when the thread is not boosted (`prio == base_prio`),
     otherwise `mutex_unlock` puts it back (`kernel/sync.ad`). A prio-4
     holder of a lock a reserved thread waits for (the card, `fs_lock`,
     9P) is boosted into level 1 and runs uncharged: that is the blocking
     term, below under Limits.
   * A small table of its own (4 slots), not a field in every thread; with
     no reservation the scheduler pays one comparison (as notes do).
   * **Owner only.** `none` reserves nothing (it may not stop the system;
     half the processor in level 1 is close to that).
   * **Lifecycle.** Per thread (a wasm program is one; through ctl, the
     process's first thread). Freed when the thread ends (the exit hooks);
     kept across `exec`, like a priority; not inherited by `rfork`; a
     stopped process keeps its slot and is counted.
   * `echo 'rt 10ms 2ms' > /proc/N/ctl` (`rt off`): an unchanged program
     gets its share and keeps its own sleeps. Such a reservation is a
     deferrable server: it may run C at the end of one period and C at the
     start of the next, 2C in a row, against a longer-period task. Admit
     it at 2C/P.

2. *`/dev/rt`: the wait for the next release.*
   ```
   fd = open("/dev/rt")
   write(fd, "10ms 2ms")       # reserve for this thread; refused: not admitted
   loop:
       read(fd, buf)           # blocks until the next release; returns
                               # "1234 40 0 1800": release, late_us,
                               # overruns, maxrun_us
       ... one job ...
   ```
   * The reservation belongs to the open file, recorded with the thread
     that wrote; the last close ends it (the device's close hook,
     `fs/devtree.ad`). One table serves it and ctl.
   * Releases are on a fixed grid (no drift from a slow job); the counters
     come with every release, so no note is needed.
   * open, write and read are WASI calls the runner already has
     (`user/progs/wasm.c`; a device read blocks outside `fs_lock`):
     RuSTy, wasm-cc and Adder programs use it with no change to `wasm`.
     `poll_oneoff` is clock-only, so a wasm program cannot wait on
     `/dev/rt` and another file at once; a cyclic task needs not.

3. *OBs in `lib/plcrt`, not in the kernel.* One reservation per process:
   several cyclic tasks in one program reserve at the shortest period with
   their summed budget, and plcrt runs each on its multiple, as the CODESYS
   runtime does on its OS. plcrt's cycle already keeps a fixed grid
   (`plcrt.c`, `due += period`); `/dev/rt` replaces its sleep. **A free-
   running OB1 and the HMI are ordinary processes with no reservation**:
   the HMI's event read on `/dev/draw` (`lib/plcrt/hmi.c`) inside a
   reserved cycle would have no bound once flick serves `/dev/draw` over
   9P ([flick-windows-rio.md](flick-windows-rio.md)).

4. *Fixed-interval PLC groups.* The `interval N ms` trigger in
   [plc-task-groups.md](plc-task-groups.md) builds on 1 and 2 directly.
   It works before them on plcrt's grid; 1 and 2 make it guaranteed.

5. *Measured, not assumed.* The `late_us` each read returns, over hours
   on the board with flick, music, card writes and the network busy, is
   the worst case to publish. `make irqoff` measures the critical
   sections; `/proc/prof` lists only ticks 5 ms or more late.

**Size.** Kernel: the table, admission, the µs charge at the switch,
lazy release, `/dev/rt`, `rt` in `/proc/N/ctl`, kernel tests: a few
hundred lines. Untouched: existing programs, the runner, the scheduler's
ordinary path. Later, if wanted: an `rt:` key in service definitions
(until then a line in an `rc` script); in plcrt, a longest cycle that puts
the outputs safe (plcrt alone, no kernel part).

**Limits.** Periods in whole milliseconds, 4 ms at least. Soft real-time:
interrupt-masked critical sections and locks shared with others (the card,
9P) still delay a release; Modbus through netd (a process at 4) cannot be
inside the guarantee, it is a stale group. Timing finer than a
millisecond belongs to the chip's timers or FlexIO. On the Teensy the
wasm block is in PSRAM (`EXTMEM_wasm`): on-chip RAM, where it fits, makes
scan times steadier. Event-driven work (plc-task-groups' `any`) stays
unreserved.

**Open point.** A cyclic task and OB1 or the HMI in separate processes
share the process image through a pipe, a file or `/srv`: the same
question as plc-task-groups' reader processes; one answer serves both.

**Order across the out-of-scope notes** (review of 2026-12-21):

1. [wasm-realtime-clock.md](wasm-realtime-clock.md): small, independent.
2. [teensy-gpio.md](teensy-gpio.md): real I/O, independent.
3. This note: kernel, independent of flick.
4. [net-dial-modbus.md](net-dial-modbus.md).
5. [plc-task-groups.md](plc-task-groups.md): sources from 4, `interval`
   guaranteed by 3, `waitfds` or reader processes.
6. [flick-launcher-handoff.md](flick-launcher-handoff.md).
7. [flick-windows-rio.md](flick-windows-rio.md): replaces 6; may be done
   instead of it.
