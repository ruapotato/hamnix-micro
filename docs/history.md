<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# History: what each milestone added

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

This is the chronological record that used to be the front page: what
each milestone brought, in the words written at the time, newest first.
It is kept because it holds measurements and reasons that are written
down nowhere else.

**Status statements in it are of their time.** Where a paragraph says
"emulators only" or "never run on the chip", check
[`handbook.md`](handbook.md), "State of things", and
[`boards/feather-nrf52840.md`](boards/feather-nrf52840.md) for what has
run on a real board since: version 0.7 ran on a Feather nRF52840 on
2026-11-28, including the UART receive driver of milestone 7, the GPIO
files, `bind` and 9P over the serial cable. For how the system works
now, read the handbook; for the commands, [`tour.md`](tour.md).

## After version 0.8: USB, here-documents

Emulators only when written.

- **The Feather's USB socket is a second console line**: a CDC-ACM serial
  port (`/dev/ttyACM0`) driven by a new driver for the nRF52840's USB
  controller (`soc/nrf52/usbd.ad`). The console, the host tool's shared
  line and 9P in both directions work over it as over the UART. Tested
  against this tree's own model of the controller with a host on its bus
  (`tests/nrf52/usb_test.py`); not run on a chip. `/dev/usb` shows its
  state. [`usb.md`](usb.md).
- **Here-documents** in the shell (`cmd << WORD`, `<<-`, quoted `WORD`), at
  the prompt and in scripts, for programs, built-in commands and pipeline
  stages (handbook 8.5).
- **A redirection that cannot be opened** gives status 1 in every kind of
  statement (it was 127 for a program and 0 in a pipeline, for a
  background job and in `$( )`).

## After version 0.8: a fork, and the shell's diet

Emulators only when written (QEMU M7 and M4, the Feather image in Renode).

- **Hamnix Micro is a fork of Hamnix now**, its own system sharing the
  language. The 37 files that came from Hamnix were byte-identical copies,
  checked by hash and changed only by patch files applied at build time,
  some per board; they are ordinary source, edited in place. What differs
  between boards is named sizes in three files per board
  (`boards/<board>/config.ad`, `progs.ad`, `shell.ad`), which the sources
  import; an array length may be a named constant for that (Adder).
  [`PROVENANCE.md`](PROVENANCE.md) records where each file came from.
- **Checked against 0.8, command by command** (`tests/shell/diff`,
  `docs/shell-memory.md` section 9): 1,119 commands in four sessions, 30
  limits, memory refused on purpose, a long session. Where smaller had
  cost function the memory went back: the shell keeps room for its
  collector (28 KB at the prompt, not 24), `ls` lists without asking for
  memory, `tail` and `cut` handle what 0.8's did and more, `tail` now prints the
  end of an input of any length (Hamnix's printed the end of the first
  8 KB).
- **A second pass over memory: the shell on the Feather is 24 KB at its
  prompt.** Its 34 scratch buffers are taken from the string arena while
  a command line uses them; the environment, job texts and service
  command lines are strings the collector keeps; the collection runs when
  a line is done, so the prompt comes back at the idle size. The named
  constants of the sources are constants (one LLVM step in the build:
  3 KB of kernel RAM, 20 KB of flash in the image). `sort`, `vi`, `ls`,
  `cp -r` and `exportfs` keep their input in a heap that grows with it
  (`sort` is no longer limited to 48 lines, and says so when it has no
  memory). A thread's file state is a block of the kernel heap, not
  512 bytes of each of 16 slots. `MemFree` at the first prompt is 176 kB
  (it was 144), and the same 39 programs and built-in commands are there.
  [`shell-memory.md`](shell-memory.md), section 7. Emulators only.
- **The shell on the Feather is 48 KB at its prompt, not 112.** Its
  arenas (strings, syntax nodes, values, list elements, variables, tokens)
  were static arrays sized by guess; they are one heap that starts at
  7 KB, grows while a command needs more and gives the memory back at the
  next prompt. For that a process can move the end of its block
  (`hmicro_brk`, system call 521). A loop is no longer limited to 256
  values, a script to 1 KB, and a function may call itself twelve levels
  deep (it ran off the stack at the fifth). Running out of memory is an
  error message. [`shell-memory.md`](shell-memory.md) has the
  measurements, taken with a build switch that costs nothing when off
  (`make SHMEM_STAT=1`).
- **Small programs are 2.5 KB blocks instead of 5** on the Feather:
  stacks from what each used in Renode, and the PC-sized buffers of `cp`,
  `mv`, `tail`, `cut` and `kill` are the board's.
- **What did not fit on the real board in version 0.8 fits in Renode**:
  `cp /bin/hello /n/pc/hello` with `exportfs` running and `/srv/pc`
  mounted, and a pipeline beside them (a check in `tests/9p/mux_test.py`,
  which fails against the 0.8 shell).

## Milestone 8 (version 0.8)

Emulators only when written (QEMU M7 and M4, the Feather image in Renode).

- **The console line shared.** `tools/hmterm.py --tty /dev/ttyUSB0 --share
  DIR --9p SOCK` is a terminal on the device's console and, on the same
  wire at the same time, 9P both ways: the device mounts the PC's directory
  (`mount /srv/pc /n/pc`, and runs programs stored there), and the PC uses
  the device's files (`tools/hm9p.py --bridge SOCK ls /dev`) while you type
  at the shell. A five-byte handshake switches the console to small
  checked frames with per-channel flow control (`drivers/tty/conmux.ad`);
  without the tool nothing changes, and the plain console is back when the
  tool leaves, dies (8 s) or a frame arrives damaged (the tool then
  attaches again by itself).
- **Linux can mount the device**: `--9p tcp:5640` relays 9P2000 to any
  client. `exportfs` now answers what Linux's client sends (`Twstat` for
  rename, truncate and sync, directory reads at any record, 32 fids, the
  version downgrade). The mount itself needs root and was not run; a
  client that does the same things is part of the tests.
- **Notes**: eight more cases tested (a process blocked in a pipe read,
  in `waitpid`, in a 9P request, in a console read; a note during a
  handler; d8-d15 across a handler, computing and in a system call; no
  room on the stack). All passed without a kernel change.
- **Shell history** on the Feather and the Teensy is a packed ring (1 KB
  and 4 KB): about 40 short commands instead of 2 and 4.

## Milestone 7 (version 0.7)

- **Out of memory does not end a session.** Files in `/` keep their data
  in the kernel heap, which is also where a new process gets its kernel
  stack; a large file could take the last of it, and then nothing could be
  started, not even `rm` (seen on the Feather in milestone 6). The heap now
  has a reserve that file data may not take: what starting one process
  needs. A write that would go into it gets ENOSPC, and the kernel says so
  on the writer's descriptor 2 (most of Hamnix's programs do not look at
  what `write` returns). A command that cannot be started for lack of
  memory is "cannot start: NAME" with the kernel's reason, not "command
  not found". A process that has ended gives up its kernel stack at once,
  not when its parent collects it. `cat /proc/meminfo` shows the heap, its
  largest free block, the file data and the reserve; `cat /proc/stacks`
  the high-water mark of every stack. Tested by filling `/` until refusal
  on all three emulated boards, by more background jobs than fit, and by
  making every kernel allocation fail in turn under a set of operations
  (the kernel tests).
- **The Feather's RAM, from measurements**
  ([`docs/boards/feather-nrf52840.md`](boards/feather-nrf52840.md),
  "Milestone 7"): the handler stack, the kernel stacks and the file table
  are sized from what `/proc/stacks` showed in the test sessions, with the
  margins stated there. The kernel heap grew from 46 to 57 KB; a pipeline
  of six programs fits, and two pipelines reading through one 9P mount at
  the same moment, which milestone 6 could not hold.
- **An nRF52 UARTE receive path that an interrupt may be late for**:
  two DMA buffers in turn, the next one's address pre-loaded, the
  ENDRX-STARTRX shortcut, bytes counted by a TIMER through PPI and
  delivered at each byte's own interrupt. The handler may be 22 ms late at
  115200 baud without loss (the driver before: about 430 us). **It has
  never run on the chip**; the Feather page lists what it relies on, and
  `make BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte` builds with the
  driver that has. The driver test delays the interrupt by 26 ms during a
  300-byte burst; in Renode the 9P session runs once more with every UARTE
  interrupt 20 ms late; the old driver must fail both.
- **How long interrupts stay masked, measured** (`make irqoff`: the QEMU
  image with every critical section timed, per call site, in
  instructions). Shortened: the tick after a stall (one pass, not up to
  1000), a fault's report (printed by the thread that collects the dead
  one, not by the fault handler: it was 9 ms of a 115200 baud line), the
  zeroing of a new file chunk (it ran with interrupts masked for no
  reason), the console's copies. The list that remains is on the Feather
  page.

## Milestone 6

- **A hazard audit of the nRF52 port against what the chip does while
  code runs**, which emulators hide
  ([`docs/boards/feather-nrf52840.md`](boards/feather-nrf52840.md),
  "Milestone 6"). The RTC and UARTE drivers now run against register
  models whose clock moves at every register access; that test reproduces
  the `sleep` hang of the first real board on the old driver and found a
  second fault in the tick's start. Console flow control no longer stops
  taking bytes at the moment it sends XOFF. `/proc/console` shows overruns
  and drops on a running system.
- **`exportfs` on the console cannot leave the console stuck**
  ([`docs/9p.md`](9p.md)): wire mode ends after 30 s of silence, when
  the server ends, and the host tool sends the escape on its way out;
  kernel messages and other programs' output wait until the session is
  over.
- **Notes** ([`docs/notes.md`](notes.md)): `notify` and `noted` with
  Hamnix's numbers, any text to `/proc/<pid>/note`, Ctrl-C as the note
  `interrupt`, and `/proc/<pid>/ctl` (`kill`, `stop`, `start`).
- **Services** ([`docs/services.md`](services.md)): the shell's
  supervisor (`svc start NAME`) with the kernel's side of it, `/proc/svc`.
- **9P under several users and under Ctrl-C**: processes share a mount
  request by request; an interrupted request no longer costs the
  connection, wherever it was cut.

## Milestone 5

- **Per-process namespaces** ([`docs/namespaces.md`](namespaces.md),
  with examples to type). Path lookup goes through the mount table of the
  calling process. `bind`, `unmount` and `rfork`'s `RFNAMEG` / `RFCNAMEG`
  are Hamnix's, with its flags (`MREPL`, `MBEFORE`, `MAFTER`, `MCREATE`,
  `MRDONLY`) and its search order; union directories look names up in
  order, list the names of all members, and send a create to the `MCREATE`
  member. The unmodified hamsh's `bind`, `unmount`, `ns { }`, `ns clean`,
  `enter` and `with bind` work; `/proc/<pid>/ns` shows a process's
  namespace as commands that rebuild it. A process that only inherits its
  namespace costs no memory: tables are shared until someone changes them.
- **Drivers as files** ([`docs/devices.md`](devices.md)). A driver
  registers files under `/dev` instead of getting a system call:
  `/dev/i2c/0/ctl` and `data`, `/dev/gpio/<pin>`, `/dev/power/ctl`,
  `/dev/screen/ctl`, `text` and `data`, `/dev/keys`, and the SHT4x as text
  (`cat /dev/sht4x/temperature`). On the QEMU boards the sensor and the
  pins are emulated and a hamsh script drives them with `echo` and `cat`
  (`tests/scripts/devices.hsh`). On the Feather `/dev/gpio/red`, `blue`,
  `button` and 21 header pins are the chip's GPIO registers: `echo 1 >
  /dev/gpio/blue` switches the blue LED (in Renode so far).
- **9P** ([`docs/9p.md`](9p.md)). A 9P2000 client in the kernel:
  the unmodified hamsh's `mount /srv/NAME PATH` attaches a server, and
  everything below the path (open, read, write, create, remove, stat,
  listings, `>` `>>` `<`, running a program) becomes 9P requests. Servers
  post themselves in `/srv`: `exportfs`, a file server in Adder that serves
  a directory of its own namespace, and Hamnix's `p9srv_demo`. Over a
  serial line in both directions: `exportfs /dev/console` lends the
  console's UART to a 9P session with a PC (`tools/hm9p.py ls /dev`,
  `... write /dev/gpio/blue 1`; four zero bytes give the console back), and
  `srv /dev/eia1 pc ; mount /srv/pc /n/pc` mounts a directory that
  `tools/hm9pd.py` serves on the PC (QEMU boards only: they have the second
  serial port). Both PC tools use only the Python standard library.
- **The Feather image fits again.** Its bootloader (0.2.6) writes nothing at
  or above 0xAD000. The board is now compiled with `-Oz`: kernel 127 KB,
  `/bin` 263 KB with 37 programs, 50,448 bytes to spare
  ([`docs/boards/feather-nrf52840.md`](boards/feather-nrf52840.md)).
- `/bin/help` lists the namespace, 9P and device commands.

## Milestone 4

- **Power** ([`docs/power.md`](power.md)). Tickless idle: with nothing
  runnable the periodic tick is stopped until the next timer is due. An idle
  system is woken about 6 times a second instead of 1000 (measured in QEMU
  and Renode; current cannot be measured without hardware). `suspend` stops
  the whole system until a key or a time.
- **An editor**: Hamnix's `vi`, copied unmodified, tested with scripted
  keystrokes.
- **A display and a keyboard before the hardware**
  ([`docs/display-input.md`](display-input.md)): a frame buffer, an
  e-paper driver model (full and partial refresh, busy, ghosting), a text
  screen for the console, a TCA8418 scanner driver and a key map; with a
  fake panel that leaves PNG frames and a register model of the scanner.
  The tests read the text back out of the PNG.
- **More of the shell**, tested: background jobs and `jobs`, `kill PID`,
  `> file 2>&1`, `def`, history (also across `exit`), Tab completion, and
  Ctrl-C for a whole pipeline. Here-documents do not exist in this hamsh.
- **More programs** from Hamnix, unmodified: `mv touch tail sort uniq tr
  date df free ps kill od tee cut seq vi`; Hamnix Micro's own `sleep setdate
  suspend idlestat keypress`. `/proc` has what `ps`, `free`, `df` and
  `date` read.
- **Holes closed**: a new program starts with zeroed registers, floating
  point included; a process can bind only pipes and files it holds; console
  input survives a pasted block (the sender is held off); the Cortex-M4
  path runs the full kernel test suite (`make test-m4`), which found that
  a context switch could write a thread's registers into its stack guard or
  below a process's memory: the switch now checks for room first. System
  call 266 instructions (milestone 3: 464; milestone 2: 379); context switch
  227 (232; 200), of which about 20 are that check and the one that keeps
  floating-point values from crossing between threads.
- **Audio**: a design note only, [`docs/audio.md`](audio.md).

## Milestones 1 to 3

Works since milestone 3, and is checked by `make test`:

- **Ctrl-C** ends the foreground program or pipeline, whether it loops in
  its own code or waits inside the kernel.
- **Processes without an MMU.** A program is a position-independent ELF
  executable. The loader copies it from the file system into one block of
  memory (stack at the bottom, code and data above), applies its relocations,
  and the memory protection unit opens exactly that block to it. A process
  cannot read or write the kernel, another process, or even the kernel's
  code. `spawn(path, argv)` starts a program; `exec`, `exit`, `waitpid` are
  there; `rfork` is implemented as vfork (the child borrows the parent's
  memory until it execs) because that is what Hamnix's shell calls. A process
  that faults is ended with a one-line report; its memory, files and pipe
  ends are released, and a kernel lock it held is taken back.
- **Pipes and `/fd` names**, the one part of Hamnix's namespace model its
  shell cannot do without: `/fd/0`.. are names bound per process to the
  console, a pipe end or a file.
- **Hamnix's shell and programs**, copied from Hamnix, under `/bin`, which
  is a read-only table of files inside the kernel image, read in place. The
  shell's source differs from Hamnix's by a patch of 41 lines that makes its
  static tables smaller.
- **Files.** Hamnix's RAM file system at `/` (8 KiB for a small file),
  devices at `/dev`, `/proc`, and Hamnix's FAT32 code at `/sd` over a RAM
  disk that the emulator preloads with an image: read, create, append,
  overwrite, remove, run programs from it.
- **Threads, synchronisation, system calls, memory protection, heap,
  console, C code in the image**: the kernel core of milestone 2. System
  calls are numbered like Hamnix's native interface where the calls match;
  see [`docs/syscalls.md`](syscalls.md).
- Runs end with a status line and a system reset; nothing depends on a
  debugger channel.

## The boards, as first described

### A second board: the Teensy 4.1 (UNTESTED ON HARDWARE)

`make BOARD=teensy41` builds the same system for a PJRC Teensy 4.1 (NXP
i.MX RT1062): `build/teensy41/hmicro.hex` for the Teensy loader, with the
FlexSPI boot header, the console on `Serial1` (pins 0/1, 115200), the LED on
pin 13 as a sign of life, and `/sd` on the built-in microSD socket. The
i.MX RT drivers (LPUART, GPIO, IOMUXC, clock gates and roots, LPI2C, LPSPI,
uSDHC and the SD card protocol) are in `soc/imxrt/` (shared with the
RT1170 family) and `soc/imxrt1062/`. **None of it has run on a Teensy.**
What can be checked without one is checked by `make test-teensy`: the boot
header against NXP's structures, every register constant and pin-mux
setting against NXP's device files and PJRC's pin table, the SD driver
against QEMU's own uSDHC and SD card models, the other drivers against
register models, and the Teensy's programs in QEMU in the Teensy's memory
map. How to flash it, what the first power-up should show, and the order in
which to check the untested parts: [`docs/boards/teensy41.md`](boards/teensy41.md).

### A third board: the Adafruit Feather nRF52840 Express (first run on hardware 2026-11-28; see its doc for what was and was not tried)

`make BOARD=feather-nrf52840` builds it for Adafruit's Feather nRF52840
Express (Nordic nRF52840: Cortex-M4F at 64 MHz, single-precision FPU,
8-region MPU, 1 MB flash, 256 KB RAM): `build/feather-nrf52840/hmicro.uf2`
for the board's UF2 bootloader (double-tap reset, copy the file to the
FTHR840BOOT drive). It has the console on the TX/RX header pins (UARTE0,
115200), the red LED as a sign of life, and the scheduler tick from RTC1.
Two things are new for this chip. float64 is software (compiler-rt), as the M4F
has no double-precision FPU. Programs are built ROPI/RWPI, so their code
runs in place from flash and only their data and stacks take RAM: the
shell, and a pipeline of five programs beside it, fit in 256 KB. **The
milestone-3 image ran on a Feather on 2026-11-28; later work has only run
in Renode.** `make test-nrf52` boots the unchanged image in
Renode's nRF52840 machine and runs a shell session there, and a 9P session
from the host over the emulated console UART. It also checks every
register constant against Nordic's headers, the image and the UF2 file
against Adafruit's bootloader, and the pins against Adafruit's tables.
Wiring (a USB-to-serial adapter or a Raspberry Pi), first power-up,
bring-up order and memory: [`docs/boards/feather-nrf52840.md`](boards/feather-nrf52840.md).
What another board or chip needs: [`docs/porting.md`](porting.md).
