<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# PLC task groups: programs triggered by sets of inputs

Out of scope for the PLC work of 2026-12-21; noted for later. The smaller
step, fixed cycle phases with staged and all-or-nothing input latching in
`lib/plcrt`, is what is wanted first; this note is the larger design beyond
it.

**Why.** Inputs from different places come at different speeds: local pins
every cycle, Modbus registers over `/net` when a poll answers, the HMI when
someone touches it. One fixed cycle for everything either waits for the
slowest or runs on stale values. A PLC's answer is tasks, each with its own
process image and trigger.

**Facts found.**

* RuSTy has no IEC 61131-3 `CONFIGURATION` / `TASK` (nothing in its parser
  or book, commit 0e7b12d4), so scheduling belongs to the runtime; each
  `PROGRAM` is a C-callable function (`void P(P_type *)`, `docs/plc.md`).
* The system has no working wait on several inputs: `waitfds` (313) is in
  the system call list, but `user/rt/rt.ad`'s `sys_waitfds` passes zeros
  (a stub); and a non-blocking read of a device file blocks anyway
  (`fs/hvfs.ad` `_tree_io` passes no non-blocking flag to the driver).
* The wasm runner's `poll_oneoff` handles clock subscriptions only.

**The design.**

1. *Groups in `lib/plcrt`*: a set of inputs, the programs it runs, a trigger:
   * `all`: run when every member has a new sample since the group last ran;
   * `interval N ms` with `max_age`: run on time, only if every member is
     fresh enough;
   * `any`: run on any change (event logic).

   When a group fires, its members are copied into its process image at once,
   its programs run, then its outputs are written. Not complete within its
   `timeout`: hold the last values, run with a stale flag, or skip, as
   configured; ST sees a status variable either way (`NetGroup_Stale : BOOL`).

2. *Configuration as a text file* (no TASK in RuSTy), Plan 9 style:
   ```
   group fast  interval 10ms      inputs gpio/0 gpio/1      run Motor
   group net   all timeout 500ms  inputs mb1:hr0 mb1:hr1    run TankCtl
   group hmi   any                inputs draw               run Panel
   ```

3. *Waiting on many sources* (choose one):
   * **Kernel `waitfds` made real** (readiness on device files, pipes, `/net`),
     and the runner's `poll_oneoff` taking `FD_READ` subscriptions onto it:
     the runtime then waits on every group's inputs and the next deadline in
     one standard WASI call. Cleanest; kernel work.
   * **Reader processes** (Plan 9's way, works today): one small process per
     slow source (a Modbus poller ...), all writing tagged samples into one
     pipe that the PLC reads with a timeout. No kernel change; each reader is
     a process block of RAM.

The ST programs do not change: groups decide only when they run and what
snapshot they see.

See also: `docs/plc.md` section 6 (not done).
The `interval N ms` trigger works on plcrt's grid today; it is guaranteed by
[rt-reservations.md](rt-reservations.md), steps 1 and 2 (a reservation and
`/dev/rt`).
