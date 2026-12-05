<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Notes, and `/proc/<pid>/ctl`

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Notes are Plan 9's signals: a short text posted to a process. Hamnix Micro
has them as Hamnix defines them (`notify` 270, `noted` 271), delivered the
Plan 9 way, through files. Emulator-tested (QEMU Cortex-M7 and M4F, the
Feather image in Renode), and run on the real Feather nRF52840
(2026-11-28: `notetest` 10 of 10, `ctl` stop/start/kill, a note written
to `/proc/N/note`). Where notes
sit in the system: [`handbook.md`](handbook.md), section 11; a session:
[`tour.md`](tour.md), step 6.

## From the shell

```
hamsh$ notetest catch &           # a program that has a note handler
[1] 9
hamsh$ echo hello > /proc/9/note
notetest: note 'hello'
[1]+ Done notetest catch
hamsh$ sleep 100 &
[1] 11
hamsh$ echo stop > /proc/11/ctl   # ps shows "stop" once it is out of its system call (a computing process: at once)
hamsh$ echo start > /proc/11/ctl
hamsh$ echo kill > /proc/11/note  # or: kill 11
```

* **One write is one note.** The shell's `echo a b c` makes one write per
  word: quote a text with spaces (`echo "two words" > /proc/9/note`).
* Any text is a note. A process **without a handler is ended** by it, with
  exit code 130 for `interrupt`, 129 `hangup`, 143 `term`, 128 for anything
  else. `kill` ends a process whatever it has asked for (137).
* **Ctrl-C is the note `interrupt`** for the console's foreground group
  (or, when the shell has named none, for what it is waiting for: a
  pipeline). A program with a handler takes it and goes on.
* `/proc/<pid>/ctl` takes `kill`, `stop` and `start`. (`ps` goes on
  showing a process told to stop as `wait` while it is inside a system
  call such as `sleep`: it stops when the call returns, and shows `stop`
  from then.) A stopped process
  does not run its own code; one that is inside a system call finishes the
  call first (a stopped `sleep` still wakes up at its time, and then
  waits).

## In a program

```
extern def sys_notify(handler: uint64) -> int32
extern def sys_noted(action: int32) -> int32

def on_note(ureg: Ptr[uint32], msg: Ptr[uint8]):
    ...                         # msg: the text, NUL-terminated, at most 31 bytes
    sys_noted(0)                # NCONT: go on where the process was interrupted
                                # sys_noted(1), NDFLT: take the default action (end)

sys_notify(cast[uint64](&on_note))
```

* The handler runs in user mode on the process's own stack. It **must not
  return**; it ends with `noted`.
* `ureg` is the interrupted context: `r4`-`r11`, then `d8`-`d15` if the
  process has a floating-point context, then the exception frame (`r0`-`r3`,
  `r12`, `lr`, `pc`, xPSR). `noted(0)` loads all of it again, so the
  handler may use every register. The handler may change the saved `pc`;
  the kernel forces the saved xPSR to thread mode and Thumb state.
* A process **in its own code** is interrupted at once (at the next context
  switch, which posting a note asks for). A process **inside a system
  call** gets the note when the call returns; a call that was waiting
  (`read` on a pipe or the console, `sleep`, `waitpid`, a 9P request) is
  woken and returns `-EINTR` (-4), and that is the value the interrupted
  code finds after `noted(0)`.
* One note waits at a time: a second one posted before the first has been
  delivered replaces it. While a handler runs, a new note waits for its
  `noted`.
* `notify(0)` removes the handler. `exec` removes it; a child does not
  inherit it.

## How it is done (`kernel/sched/core.ad`, "notes")

The context switch already saves a preempted thread's registers on its own
stack in exactly the layout above, so for a process in its own code the
saved context *is* the `ureg`: the kernel writes the text and a new
exception frame (pc = the handler) below it and lets the switch resume
there. For a process in a system call the same layout is completed below
the caller's frame when the call returns (`r4`-`r11` as the call found them,
`d8`-`d15` from where the system-call entry parked them). `noted(0)` aims
the return of its own system call at the saved frame and has the registers
loaded by the path `exec` uses.

Cost: 52 bytes per thread-table entry; no heap; nothing on the context
switch but one comparison.

## Tests

`notetest` (`user/progs/notetest.ad`) starts copies of itself and posts
notes to them: a handler in a computing process (registers checked after
`noted(0)`), the same with a floating-point context, no handler, a handler
in a process that sleeps (the 20 s sleep ends early), `kill`, `noted(1)`,
three notes in a row, `ctl` stop/start/kill. 10 checks; it runs in the
shell sessions of `make test`, `make test-m4` and `make test-nrf52`, which
also type Ctrl-C at a program with a handler and write notes with the
shell's `echo`.

Milestone 8 added the cases milestone 6 had left untested; 18 checks now,
on the three emulated boards. None of them needed a kernel change:

* a note to a process blocked in a read of an empty pipe, in `waitpid`
  for a child that sleeps (the child can still be waited for afterwards),
  and in a 9P request (a `mount` of a connection nobody answers on: the
  kernel's client waits for the reply to its `Tversion`): the handler
  runs, the call returns -4;
* the same for a read of the console. That one runs by itself (`notetest
  cons`), because the test scripts type ahead and a process that reads the
  console would take their next command;
* a note that arrives while a handler runs (the handler computes for
  0.3 s): it waits for `noted`, then gets a handler run of its own, not
  one nested in the first;
* d8-d15 hold sixteen known values, the handler overwrites all of them,
  and after `noted(0)` they are back: once for a process that was
  computing, once for one that was in a system call (`sleep`);
* no room on the stack: a process sets its stack pointer 150 bytes above
  the low end of its stack and computes there. The handler's frame does
  not fit, so the note's default action ends the process (128); the
  handler, which would exit with 50, never runs, and nothing faults.

Not tested still: a note to a process blocked in a 9P *read* whose server
answers late (the 9P case above is the first request of a mount; the code
path in `fs/p9c.ad` is the same one, and milestone 6's Ctrl-C tests cover
a read), and a handler that itself blocks when the next note arrives.

## Differences from Plan 9 and from Hamnix

* Hamnix calls the handler without arguments (its system-call return path
  cannot pass any) and delivers to another process only when that process
  next writes a note to itself; here the handler gets `(ureg, msg)` and
  delivery to any process works.
* No note groups (`/proc/<pid>/notepg`), no `NSAVE`/`NRSTR`, no queue of
  notes (Plan 9 keeps five), no `alarm`.
* Faults are not notes: a process that touches memory it does not own is
  ended by the kernel, as before.
* `stop` does not interrupt a system call in progress (Plan 9's does not
  either; its `ctl` has more verbs, none of which exist here).
