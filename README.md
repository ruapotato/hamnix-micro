<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
<p align="center">
  <img src="docs/img/logo.svg" alt="Hamnix Micro logo" width="200"/>
</p>

# Hamnix Micro

A Plan 9-flavoured operating system for microcontrollers: ARM Cortex-M,
a memory protection unit, no MMU.

**The goal: a very memory-efficient microcontroller operating system
with as many Unix and Plan 9 features as possible.**

It boots to a shell on a serial
console and runs programs as isolated processes. Each process has its
own namespace that `bind` and `mount` rearrange; drivers and kernel state
are files; 9P connects the device's programs to each other and the
device to a PC over its serial cable.

Hamnix Micro is its own operating system. It is a fork of
[Hamnix](https://github.com/HamnixOS/Hamnix), which was the proof of
concept on x86, and shares its language,
[Adder](https://github.com/HamnixOS/adder). The kernel is new. The shell
(`hamsh`), the RAM file system, the FAT code, the libraries and 26
programs began as Hamnix's source and are ordinary source of this
repository now, changed freely for small memory
([`docs/PROVENANCE.md`](docs/PROVENANCE.md) records where each came from;
what differs between boards is a few named sizes in each board's
directory, the handbook, section 2). It was started for the HackerSlide hack pad (an NXP i.MX RT117x
handheld that does not exist yet) and runs today on two QEMU machines
and a Teensy 4.1 (first real boot 2026-12-04). The Adafruit Feather
nRF52840, the first board it ran on, is retired: the tag `feather-legacy`
builds it ([`docs/boards/feather-nrf52840.md`](docs/boards/feather-nrf52840.md)).

```
hamsh$ ls /bin | grep e | head -3 | wc
3 3 17
hamsh$ cat /proc/self/ns
bind '#t' /
bind '#c' /dev
bind '#r' /bin
bind '#p' /proc
bind '#s' /srv
bind '#d' /fd
hamsh$ ns { bind -b /tmp/mybin /bin ; seq 3 }
hello from a loaded program
  arg: 3
hamsh$ echo 1 > /dev/gpio/blue
hamsh$ echo kill > /proc/51/note
```

and from the PC, over the same serial cable the console is on:

```
$ tools/hm9p.py --tty /dev/ttyUSB0 ls /dev -- write /dev/gpio/blue 1 -- get /tmp/note note.txt
```

(Output of the retired Feather's image in Renode; [`docs/tour.md`](docs/tour.md)
has the whole session.)

**Start here: [`docs/handbook.md`](docs/handbook.md)** explains how the
system works. **[`docs/tour.md`](docs/tour.md)** is a fifteen-minute
session to type.

## State: version 0.8

| | QEMU Cortex-M7 | QEMU Cortex-M4F | Teensy 4.1 |
|--|--|--|--|
| Shell, programs, pipes, MPU isolation | emulator-tested | emulator-tested | emulator-tested; **run on the real board** (2026-12-04) |
| Namespaces, `/proc`, device files | emulator-tested | emulator-tested | emulator-tested; namespaces, `/proc`, `/dev/random` **run on the real board** |
| 9P: device's files from a PC over the console | emulator-tested | emulator-tested | never run |
| 9P between programs, notes, out-of-memory handling | emulator-tested | emulator-tested | never run |
| Files on flash that survive a reset (`/n/flash`, [`docs/flash.md`](docs/flash.md)) | emulator-tested (chip model, power cuts) | emulator-tested | no driver |
| Services, `vi`, Ctrl-C | emulator-tested | emulator-tested | never run |
| Tickless idle, `suspend` | emulator-tested | emulator-tested | not implemented |
| PWM, servos, ADC, SPI, a second UART, pin changes as files ([`docs/devices.md`](docs/devices.md)) | pin changes only (emulated pins) | pin changes only | not yet |
| FAT, display, keyboard, sensor | emulated devices | emulated devices | SD driver against QEMU's models only |
| USB device: console, 9p, disk, MTP, network with ssh ([`docs/usb.md`](docs/usb.md)) | none | none | emulator-tested (a model of its controller); console, drive and MTP **run on the real board** (2026-12-04) |
| 9P across machines over TCP: `mount ADDRESS`, `cpu` with the PC's files at `/mnt/term` ([`docs/9p.md`](docs/9p.md), 2026-12-04) | emulator-tested (the MPS2's LAN9118 on QEMU's user network) | emulator-tested | emulator-tested (QEMU, its USB driver against the controller model) only |

"Emulator-tested" means a test suite here exercises it in QEMU
(`make test`, `make test-m4`, `make test-m33` and `make test-teensy` all
pass at this version). "Run on the real board" means it was typed and seen
on a Teensy 4.1; the list is in
[`docs/boards/teensy41-first-boot.md`](docs/boards/teensy41-first-boot.md).
A fourth machine, QEMU's Cortex-M33 (`qemu-m33`, since 2026-12-22, emulator
only; the groundwork for a Raspberry Pi RP2350): the kernel tests, and the
shell, programs, pipes, the card and MPU isolation (the Armv8-M MPU) in an
RP2350's 512 KB of RAM; the rest of the table was not tried there
([`docs/boards/qemu-m33.md`](docs/boards/qemu-m33.md)).
(Until 2026-12-05 the table had a column for the Feather nRF52840, most
of it run on that board; its page in the tag `feather-legacy` has the
list.)
The full table is in the handbook, "State of things".

WebAssembly programs (WASI, compiled on the PC) run as ordinary processes
with `wasm prog.wasm` on the QEMU Cortex-M7 board and the Teensy
([`docs/wasm.md`](docs/wasm.md)); PLC programs in Structured Text, with an
operator panel, run on top of it ([`docs/plc.md`](docs/plc.md), emulator only).

Does not exist: threads inside a process, shared libraries, a way to
compile on the device, radio, USB host. The Teensy kit's ST7796 panel
shows the console and its touch controller answers on the real board
(since 2026-12-11); the CardKB keyboard driver has run only against
emulator models.

## Quick start: QEMU

Needs `clang` and `ld.lld` (19 was used), LLVM's `opt` of the same
version, `llvm-objdump`, `llvm-objcopy`, `llvm-nm`, `llvm-size`, `llvm-strip`, `qemu-system-arm` (10.0 was used),
Python 3.10+, GNU make, mtools (`mformat`, `mcopy`, `mmd`)
for the FAT image, and, for the Teensy's image, `rsvg-convert` (librsvg),
which draws the logo into the panel's boot splash. The WebAssembly runner
alone needs a clang newer than 19 beside it (`clang-22`;
[`docs/wasm.md`](docs/wasm.md) section 5). No ARM GCC, no newlib,
no system compiler-rt.

It also needs the Adder compiler with the `thumbv7em-none-eabihf` target:
the `cortex-m7` branch of
[ruapotato/adder](https://github.com/ruapotato/adder/tree/cortex-m7).
The two trees are separate; point `ADDER` at a checkout (the default is
`../adder`). The compiler is bootstrapped in its own tree on first use.

```sh
make run ADDER=/path/to/adder     # the shell on your terminal
                                  # Ctrl-A X leaves QEMU; `halt` at the prompt ends the run
make test ADDER=/path/to/adder    # build everything and run every test
```

Then follow [`docs/tour.md`](docs/tour.md).

## The Teensy 4.1

`make BOARD=teensy41` builds `build/teensy41/hmicro.hex` for a PJRC
Teensy 4.1 (NXP i.MX RT1062): console on `Serial1` (pins 0/1, 115200),
LED on pin 13, `/sd` on the built-in microSD socket; it first ran on a
Teensy on 2026-12-04 and boots to the prompt in about 0.15 s. Its
micro-USB socket is a USB device (the console as `/dev/ttyACM0`, mass
storage, MTP, a network with ssh). `make BOARD=teensy41 flash` writes a
new image, restarting a running board into PJRC's bootloader itself
(`echo loader > /dev/power/ctl`). `make test-teensy` checks what can be
checked without one. [`docs/boards/teensy41.md`](docs/boards/teensy41.md) has the
flashing, the expected first power-up and the order in which to check
the untested parts.

## Documentation

| Read | For |
|--|--|
| [`docs/handbook.md`](docs/handbook.md) | **how the system works**: boot, memory, processes, system calls, files, namespaces, 9P, console, power, boards, tests, and the table of what is tested where |
| [`docs/tour.md`](docs/tour.md) | a hands-on session, in QEMU or on a Teensy |
| [`docs/hosted.md`](docs/hosted.md) | **Hamnix Micro on a PC in one command**, `tools/hamnix`: the QEMU image with the terminal as its console, the directory you are in at `/n/host`, a card and a flash chip that last, ssh, 9P and cpu on ports of 127.0.0.1; no root |
| [`docs/namespaces.md`](docs/namespaces.md) | namespaces in detail: examples, lookup, cost, differences from Hamnix |
| [`docs/devices.md`](docs/devices.md) | the files under `/dev`, which board has which, PWM, servos, ADC, SPI, a second UART, pin changes, a robot walkthrough, how a driver adds a file |
| [`docs/9p.md`](docs/9p.md) | 9P: mounting a server, `/srv`, `exportfs`, the PC tools, network mounts and cpu, the encryption between machines, 9P through ssh, what is and is not tested |
| [`docs/flash.md`](docs/flash.md) | files that survive a reset: the flash file system norfs, `/n/flash`, `/dev/flash`, `mkflashfs`, `tools/norfs.py`, what was tested where |
| [`docs/notes.md`](docs/notes.md) | notes (`notify`, `noted`, `/proc/<pid>/note`), `/proc/<pid>/ctl` |
| [`docs/services.md`](docs/services.md) | the shell's service supervisor and `/proc/svc` |
| [`docs/syscalls.md`](docs/syscalls.md) | the system-call table, the calling convention, `/proc`, differences from Hamnix |
| [`docs/shell-memory.md`](docs/shell-memory.md) | the shell's memory: what it uses (measured), its heap that grows and shrinks, out of memory, what each program in `/bin` takes |
| [`docs/PROVENANCE.md`](docs/PROVENANCE.md) | which files came from Hamnix, and at which commit |
| [`docs/power.md`](docs/power.md) | tickless idle, suspend, the board's hooks, what was measured |
| [`docs/porting.md`](docs/porting.md) | what a new board, chip family or architecture needs; the size knobs |
| [`docs/boards/feather-nrf52840.md`](docs/boards/feather-nrf52840.md) | the Feather nRF52840: retired (legacy, tag `feather-legacy`): how to build and flash that tree |
| [`docs/boards/teensy41.md`](docs/boards/teensy41.md) | the Teensy 4.1: flashing, first power-up, bring-up checklist, memory |
| [`docs/display-input.md`](docs/display-input.md) | frame buffer, e-paper driver model, text screen, keyboard scanner, key map (emulated hardware only) |
| [`docs/audio.md`](docs/audio.md) | a design note for an audio path (no implementation) |
| [`docs/phone.md`](docs/phone.md) | the phone: `phoned` and its files (`/phone`), calls and text messages, `phone` and `sms`, flick's Phone and Messages; built against an emulated modem (no modem yet) |
| [`docs/history.md`](docs/history.md) | what each milestone added, as written at the time |

How Adder code, assembly and C call each other on this target is
documented in the compiler tree, `docs/cortex_m7.md`.

## Build and test

`BOARD` selects `boards/<dir>/board.mk`: `qemu-mps2` (the default; QEMU's
`mps2-an500`, Cortex-M7), `qemu-m4` (`mps2-an386`, Cortex-M4F),
`qemu-m33` (`mps2-an505`, Cortex-M33: Armv8-M in an RP2350's 512 KB,
emulator only, [`docs/boards/qemu-m33.md`](docs/boards/qemu-m33.md)),
`teensy41` (the retired `feather-nrf52840`: tag `feather-legacy`). Output goes to `build/` for the default
board and to `build/<BOARD>/` for the others. How an image is put
together is in the handbook, section 3.

| Target | What |
|--|--|
| `make`, `make BOARD=...` | build the board's image |
| `make run` | the shell in QEMU on your terminal |
| `make test` | everything below, on QEMU's Cortex-M7 machine |
| `make test-m4` | the kernel tests, the shell session, 9P from the host and the out-of-memory session again on QEMU's Cortex-M4F machine |
| `make test-m33` | the kernel tests and a shell session in 512 KB on QEMU's Cortex-M33 machine (Armv8-M, the PMSAv8 MPU) |
| `make test-teensy` | the Teensy checks: boot header, register constants, pins, drivers against models, the Teensy's programs in QEMU in the Teensy's memory map |
| `make size`, `make measure` | sizes; code size of small functions against the same functions in C |
| `make irqoff` | how long interrupts stay masked, per call site, in instructions |

`make test` bootstraps the compiler in its own tree if needed, builds
everything here from source, and runs:

1. the compiler's regression test for this target;
2. checks that the files that came from Hamnix are recorded
   (`docs/PROVENANCE.md`), that every board defines the same sizes, that
   the third-party C code is unmodified, and that C and Adder code only call
   each other through `extern "C"` declarations;
3. static checks on the linked images (vector tables, the empty null-guard
   area, constants in read-only memory, no undefined symbols);
4. the run-time self-test from milestone 1 (arithmetic, FPU, start-up);
5. the kernel tests: one image, 249 counted checks, including processes
   (isolation, faults, spawn, rfork, exec, wait), pipes, every kernel
   allocation failing in turn, FAT, namespaces
   (bind, unions, rfork's namespace flags), device files, power (tickless
   idle, suspend), the display stack and the keyboard stack, with console
   input typed into the emulated UART by the harness; then the fake panel's
   output is turned into PNG frames and the text read back from the pixels;
6. a scripted session with the kernel monitor (`build/monitor.elf`);
7. an image that faults before the scheduler starts, for the fatal report;
8. a scripted session with the shell: pipelines, redirections, a faulting
   program, the FAT volume, a script file run by a second shell, jobs, kill,
   history, completion, namespaces (`ns { }`, unions, a program replaced
   for one command, `/proc/self/ns` replayed), a script that drives the
   emulated devices through `/dev`, 9P (Hamnix's demo server and
   `exportfs` mounted from `/srv`, redirections onto the mount, a mount as a
   union member and inside `ns { }`, a server killed while mounted, four
   processes on one mount at once, a namespace text with a mount line
   replayed, Ctrl-C at a server that does not answer; notes
   (`notetest`, Ctrl-C at a handler, `echo` to `/proc/PID/note`, `ctl`);
   services (`svc`, `/proc/svc`); and a
   directory of the host, served by `tools/hm9pd.py` on the board's second
   UART, mounted, written to and compared on the host), the editor, a
   command typed on the emulated key matrix, idle and suspend measurements,
   a pasted block; and the same session as the fake e-paper panel showed it;
9. 9P from the host: `tests/9p/host_test.py` types `exportfs /dev/console`
   and uses the device's tree as a 9P client over the emulated console
   UART; then a session during which a background job prints and faults, a
   client that falls silent, and the server killed in mid-session (23
   checks); then 9P across machines over TCP (`tests/9p/net9p_test.py`,
   27 checks): `mount ADDRESS` of a tree the PC serves, `cpu` from the PC with
   its files at `/mnt/term`, both ways of `fauth`;
10. out of memory: `/` filled until the kernel refuses, a program that
   still starts, `rm`, 34 background jobs at once (14 checks).

Every check prints `PASS` or `FAIL`; the number of `PASS` lines must equal the
number of checks in the source, so a check that does not run is a failure.
The kernel tests use QEMU's instruction counter as the clock, which makes the
tick-exact timing checks independent of the host's load; the two typed
sessions run in real time.

What each suite proves, what the register-model driver tests are, and
what emulators cannot show: the handbook, section 15.

## Layout

| Path | What |
|--|--|
| `arch/armv7m/startup.S` | reset stub, fault entry; includes the board's vector table |
| `arch/armv7m/switch.S` | PendSV context switch, SVC entry and exit, first-thread start |
| `arch/armv7m/cpu.S`, `aeabi.S` | special-register access; shims from the EABI helper names to their Adder implementations (also linked into every program) |
| `boards/mps2_an500/` | the QEMU machine: board functions, vector table, linker script, `board.mk` |
| `boards/teensy41/` | the Teensy 4.1: boot header and vector table, linker script, board functions, sizes (`config.ad`, `progs.ad`, `shell.ad`) |
| `user/rt/prog_rwpi.ld` | the layout of an RWPI program (code in place in flash, data at r9: the Teensy) |
| `soc/imxrt/` | i.MX RT drivers for IP blocks the RT1060 and RT1170 share: LPUART, GPIO, IOMUXC, LPI2C, LPSPI, uSDHC; register access and delays |
| `soc/imxrt1062/` | RT1062 addresses, interrupts, clock gates and roots, clock report, watchdogs, caches |
| `drivers/sd/` | SD card protocol over the uSDHC |
| `mm/parena.ad` | the program arena: one MPU-aligned block per process, bookkeeping outside the arena |
| `kernel/sched/core.ad` | threads, scheduler, wait queues, timer queue, the reaper |
| `kernel/proc.ad` | processes: program loader, spawn, exec, rfork, wait |
| `kernel/pipe.ad` | pipes |
| `kernel/sync.ad` | mutex, semaphore, condition variable, message queue |
| `kernel/syscall.ad`, `kernel/uaccess.ad` | system-call dispatch; checks of caller addresses |
| `kernel/mpu.ad`, `kernel/trap.ad` | memory protection plan; faults that end a thread or process |
| `kernel/block/blk.ad` | block devices (a RAM disk so far) |
| `kernel/start.ad`, `kernel/init.ad`, `kernel/exit.ad` | start-up, kernel bring-up, ending a run |
| `kernel/rt.ad` | 64-bit divide/modulo, integer/float64 conversion, memcpy/memset |
| `kernel/fault.ad`, `kernel/print.ad`, `kernel/printk/` | fatal report, console formatting |
| `mm/` | heap (`heap.ad`) and the allocation names Hamnix code expects; the reserve that file data may not take (`slab.ad`) |
| `drivers/flash/`, `fs/norfs.ad`, `fs/norvfs.ad` | flash storage: the device layer and a RAM chip for QEMU, the file system norfs, its place in the file layer ([`docs/flash.md`](docs/flash.md)) |
| `kernel/irqstat.ad`, `tests/measure/irqoff.sh` | the hook and the measuring build for how long interrupts stay masked (`make irqoff`) |
| `fs/hvfs.ad` | descriptors, path resolution through the caller's namespace, device files, `/bin`, `/fd` names, the FAT glue (Hamnix Micro) |
| `fs/ns.ad` | namespaces: the per-process mount tables, shared copy-on-write; union search order; `/proc/<pid>/ns` |
| `fs/p9c.ad`, `fs/srv.ad` | the kernel's 9P2000 client (what stands behind a mounted name); `/srv` |
| `fs/svcfs.ad` | `/proc/svc`: the kernel's side of the shell's service supervisor |
| `user/progs/exportfs.ad`, `srv.ad` | a 9P file server for a directory of its own namespace (to `/srv`, or over the console line); posting a serial device in `/srv` |
| `tools/hm9p.py`, `tools/hm9pd.py` | the PC's side of 9P over a serial line: a client for the device's tree, a server for a PC directory (Python standard library) |
| `lib/p9s.ad`, `lib/crypto/p9skdf.ad`, netd's `seal`, `tools/hm9psec.py` | 9P between machines encrypted ("hamnix-9ps v1": SSH's key exchange and cipher under 9P; [`docs/9p.md`](docs/9p.md), "Encryption between machines"): the exchange in `srv`, `cpu -R`, `exportfs -r`, the records in netd; the PC's half for `hm9p.py --net`, `hm9pd.py --listen`, `hmcpu.py` (Python's `cryptography` package); `tests/9p/sec_pc_test.py`, `tests/9p/net9p_test.py` |
| `tools/hamnix` | Hamnix Micro on the PC: starts the QEMU image as a user's program ([`docs/hosted.md`](docs/hosted.md)); `tests/hosted/hosted_test.py` |
| `tests/9p/host_test.py` | the device's tree used from the host over the console UART |
| `drivers/tty/conmux.ad`, `muxfs.ad` | milestone 8: the console line shared with a host tool (frames, three channels, flow control); its 9P channels as `/dev/mux/export`, `/dev/mux/pc`, `/srv/pc` |
| `tools/hmterm.py` | the PC's side of that: a terminal, `--share DIR` for the device to mount, `--9p` a socket on which the device's tree is served (to `hm9p.py --bridge`, or to Linux's 9P client) |
| `tests/9p/mux_test.py` | the shared line, on the three emulated boards |
| `drivers/tty/cmsdk_eia.ad` | a second UART as the device file `/dev/eia1` (QEMU boards) |
| `fs/tmpfs.ad`, `fs/fat.ad`, `fs/vfs_mount.ad`, `lib/p9dir.ad`, `lib/9p/` | came from Hamnix (`docs/PROVENANCE.md`); ordinary source here |
| `user/hamnix/` | the shell and the programs that came from Hamnix |
| `lib/p9.ad`, `perror.ad`, `regex.ad`, `hamcomplete.ad`, `passwd/` | libraries those programs import, also from Hamnix |
| `lib/hamui.ad`, `lib/hamsdl*.ad` | Hamnix Micro stand-ins for Hamnix's GUI libraries (the shell imports them) |
| `user/rt/` | what every program is linked with: entry point, system-call wrappers, heap, linker script |
| `user/progs/` | Hamnix Micro's own programs: `hello`, `halt`, the process test program, a C program |
| `user/sys.ad`, `user/faults.ad` | unprivileged code that is part of the kernel test image |
| `drivers/tty/console.ad` | UART console with line discipline |
| `drivers/i2c/` | software I2C bus, Sensirion platform layer and driver declarations; the bus and the SHT4x as files (`i2cfs.ad`, `sht4xfs.ad`), the emulated SHT4x |
| `fs/devtree.ad`, `drivers/devfiles.ad` | the registry of driver files under `/dev`; the files every board has |
| `drivers/gpio/` | GPIO pins as files; eight emulated pins |
| `init/main.ad`, `init/monitor*.ad` | the system image (init + shell); the kernel monitor image |
| `scripts/mkromfs.sh` | generates the table of ROM files |
| `third_party/` | vendor code with licences and upstream records: Sensirion's C driver; NXP's RT1062 device files, read as data by the checks |
| `lib/cshim/` | the few C library functions C code may use |
| `demo/main.ad` | the milestone-1 run-time self-test |
| `tests/` | kernel test image, harness, link-rule check, measurement fixtures, the FAT image's contents |
| `tests/imxrt/` | the Teensy checks: boot header, register and pin checkers, register models, the driver test image, the uSDHC test on QEMU's i.MX6UL, the Teensy memory test |
| `boards/mps2_an386/` | QEMU's Cortex-M4F machine (`BOARD=qemu-m4`, `make test-m4`) |
| `boards/mps2_an505/`, `kernel/mpu_v8.ad` | QEMU's Cortex-M33 machine (`BOARD=qemu-m33`, `make test-m33`) and the Armv8-M MPU (PMSAv8) |
| `kernel/power.ad`, `kernel/tickless.ad` | suspend and the power counters; stopping and resuming a SysTick tick |
| `fs/procfs.ad` | `/proc` |
| `drivers/display/` | frame buffer, panel driver model, fake panel, text screen, the console's display thread, the font wrapper |
| `drivers/input/` | TCA8418 scanner driver, its register model, the key map |
| `tests/display/panel2png.py` | the fake panel's records to PNG frames, and text read back from them |
| `tests/m4/` | `make test-m4` |
| `tests/m33/` | `make test-m33` |

Assembly is five files (about 740 lines): what the processor requires at
exception entry and exit, register access, the calling-convention shims, and
the two-instruction system-call stub of user programs. The kernel is Adder.
The only C is third-party driver code, its small library shim and test
fixtures.

## Commands

`help` at the prompt is the index; `which NAME` says what a name runs.

- **Built into the shell:** `cd pushd popd dirs pwd echo printf export
  unset env alias unalias source read history which clear basename dirname
  exit true false jobs fg bg wait kill bind mount unmount svc`, and the
  blocks `ns { }`, `ns clean { }`, `enter NAME { }`. `mount` alone lists
  the namespace.
- **In `/bin`:** `cat cp cut date df echo free grep head kill ls mkdir mv
  od ps rm seq sort tail tee touch tr uniq vi wc` (Hamnix's), `uptime
  uname cmp sleep setdate halt suspend idlestat mkflashfs exportfs help`,
  and test and board programs (`ptest`, `notetest`, `keypress`).
- **Not there, on purpose:** `whoami`/`id` (one user), `dmesg` (no kernel
  log), `test`/`[` (the shell's `if` takes expressions), `find`, `du`,
  `diff`, `xargs`, `top`; the handbook, section 8.6, says why for each.

## Writing a program

```python
extern def sys_write(fd: int32, buf: Ptr[uint8], count: uint64) -> int64

def main(argc: int32, argv: Ptr[uint64]) -> int32:
    sys_write(1, "hello\n", 6)
    return 0
```

Put it in `user/progs/NAME.ad`, add `NAME` to `PROGS_OWN` in the Makefile, and
it appears as `/bin/NAME`. `STACK_NAME` (default 8192) and `HEAP_NAME`
(default 0) set its stack and heap; both are fixed when the program is
linked. A C file works the same way (`user/progs/crel.c`).

## Known shortcomings

- **Hardware experience is thin.** The Teensy 4.1 first ran on
  2026-12-04 (its first-boot page lists what was typed there); the
  retired Feather nRF52840 before it. Much has run in emulators only, and
  no current has been measured. The QEMU board's tables are sized for its
  16 MB; the Teensy 4.1's (1 MB on chip, 32 MB of PSRAM on the kit) are
  smaller (each board's `config.ad`, `progs.ad`, `shell.ad`), with the limits listed in their
  pages.
- **Notes, not signals** (docs/notes.md): Ctrl-C is the note `interrupt`
  (status 130 for a program that does not catch it), `kill PID` ends any
  process (137). One note waits at a time. There is no Ctrl-Z, and no
  end-of-file key while the console is in raw mode: `wc` typed without a
  redirection waits until Ctrl-C. While pasted input is being held off
  (more than half a ring of unread input), Ctrl-C is held with it.
- **`rfork` is vfork.** A built-in command inside a pipeline, a `{ }` block
  after `&`, and everything else where Hamnix's shell forks and keeps running
  shell code works only as far as vfork allows: the child runs in the shell's
  own memory while the shell waits, and changes it makes to shell variables
  stay. In a pipeline the shell starts the programs such a stage writes to
  before it, and puts a file between two stages it runs itself (since
  2026-12-16: until then the stage could write at most what a pipe holds,
  4 KiB; handbook section 17). `ns { }` and `enter` blocks run that way (the
  shell waits for them anyway).
- A process block is readable, writable and executable throughout: a program
  can overwrite its own code. Its size is fixed at start; there is no way to
  grow a heap.
- The shell and the editor poll for input; the kernel turns their polling
  into waiting (docs/power.md), which leaves four wake-ups a second while
  idle.
- The display stack has only ever driven the fake panel; scrolling costs a
  full refresh per line. The keyboard layout is provisional. No SPI
  interface.
- 9P: one request at a time per connection and no `Tflush`, so a server
  that does not answer holds up everyone using its mount (each can be
  interrupted; docs/9p.md says why `Tflush` would not help with these
  servers); no authentication, no `wstat` (`mv` across a mount copies and
  removes), four mounted servers at most. `ls -l` of a 9P directory shows
  names only. Of the serial paths, the console's wire mode has run on a
  real line (the retired Feather, 115200 baud, `tools/hm9p.py`); the other
  direction, a PC's directory mounted on the device, has not: only the
  QEMU boards have a second serial port as a file, and the `--tty` mode
  of `tools/hm9pd.py` has never been run.
- Services: the supervisor is the interactive shell; a service's record in
  `/proc/svc` cuts its command line at 63 characters; no runlevel scripts.
- A new file in a union directory goes to the first member bound with
  `-c`, and is refused when there is none, as in Plan 9 (since
  2026-12-11). A name with a single thing bound at it takes creates
  without `-c` (Plan 9 asks for it there too).
- A process is one thread. 32 threads and processes in all, 16 descriptors
  and 16 `/fd` names each, 32 pipes. hamsh quirks seen: a word ending in `:` starts a
  block, so `cut -d:` must be written `cut -d ":"`; a number such as `01` is printed as `1`.
- The shell is the largest program (its arenas and scratch buffers are a
  heap that grows while a command needs more and shrinks when it is
  done); on the retired Feather its old version was a 28 KB block at the
  prompt ([`docs/shell-memory.md`](docs/shell-memory.md)).
- FAT: FAT32 only, no rename, no removing of a directory, one volume.
- A thread that faults while it holds a kernel lock no longer blocks the
  system, but what the lock protected may be half-updated.
- A kernel-stack frame larger than the 1 KB guard can step over it.
- Kernel interrupts are masked for up to a few hundred instructions in the
  heap and the pipes, and for thousands in two places that are bounded by a
  buffer's size, not by a constant: the receive handler emptying what
  arrived while it was held off, and the display's text console scrolling
  (`make irqoff` lists them). All interrupts have one priority. Console
  output is polled.
- A full `/` is refused cleanly, but what is refused depends on what is
  running: the reserve is a largest-free-block rule on one shared heap, so
  with several processes alive (their kernel stacks are in that heap) a
  small file can be refused that would fit when they have ended. Only one
  process's worth is kept back: with `/` full a single command (`rm`)
  starts, a pipeline may not.
- Removing an open file is refused; directory reads are a snapshot.
- 64-bit division is a bit-at-a-time loop: correct, slow.

## Contributors

Hamnix Micro is written by David Hamner, with contributions from:

- Yevhenii Ponomar ([@gcoda](https://github.com/gcoda)): the QEMU boards'
  microsecond clock never goes back across a tick, and the kernel test for
  it ([#1](https://github.com/ruapotato/hamnix-micro/pull/1));
  WebAssembly programs ([`docs/wasm.md`](docs/wasm.md)); PLC programs and
  their operator panel ([`docs/plc.md`](docs/plc.md)).

Yours are welcome too: fork, branch, pull request. See
[`CONTRIBUTING.md`](CONTRIBUTING.md). AI-written code is fine.

## Licence

AGPL-3.0-or-later. See `LICENSE`.

Files that came from Hamnix (`docs/PROVENANCE.md`: the file systems, the shell, the
programs and their libraries) are GPL-3.0-or-later by the same author. `third_party/` holds code under its own licences (currently
BSD-3-Clause: Sensirion's driver, NXP's RT1062 device files; MIT: the WebAssembly interpreter wasm3; Apache-2.0 WITH LLVM-exception: LLVM compiler-rt's
software double precision; public domain: Daniel Hepper's font8x8), each
with its licence file and an `UPSTREAM` record. Nothing of PJRC's Teensy core is
copied (its licence adds a condition to MIT's); its pin table and boot block
were compared with, and the extracted pin table
(`tests/imxrt/teensy41_pins.txt`) records only facts, with the source's
commit and hash.
