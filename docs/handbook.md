<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# How Hamnix Micro works

This is the document to read first. It explains the system as a whole, as
it is at version 0.7: what each part does, how the parts meet, and where in
the tree to look. The other documents go deeper into one subject each and
are linked where they apply. For a session to type, see
[`tour.md`](tour.md).

**The design goal is a very memory-efficient microcontroller operating
system with as many Unix and Plan 9 features as possible.** Hamnix Micro
is its own system: a fork of Hamnix, which was the proof of concept on
x86, sharing its language (Adder).

The reader is assumed to know C-level embedded programming, the Cortex-M
exception model and Unix. Plan 9 terms are explained when they first
appear.

Three words are used with a fixed meaning throughout:

| Word | Meaning |
|--|--|
| **emulator-tested** | a test suite in this tree exercises it in QEMU and checks the result |
| **run on the real board** | it was typed and seen on a Teensy 4.1 ([`boards/teensy41-first-boot.md`](boards/teensy41-first-boot.md)); "run on the real Feather", in older sections, means the Adafruit Feather nRF52840 Express, the first board, retired since 2026-12-05 (its page in the tag `feather-legacy` lists what and when) |
| **untested** | written, perhaps compiled, never executed in a way that checks it |

Most of the system is emulator-tested only. Section 16 has the table.

Contents: [1 What it is](#1-what-it-is-and-is-not) ·
[2 Where the code comes from](#2-where-the-code-comes-from) ·
[3 How an image is built](#3-how-an-image-is-built) ·
[4 Boot](#4-from-reset-to-the-shell-prompt) ·
[5 Memory](#5-memory-without-an-mmu) ·
[6 Threads and processes](#6-threads-processes-and-the-scheduler) ·
[7 System calls](#7-system-calls) ·
[8 Files](#8-the-file-layer) ·
[9 Namespaces](#9-namespaces) ·
[10 9P](#10-9p) ·
[11 Notes and services](#11-notes-and-services) ·
[12 Console](#12-the-console-and-the-serial-path) ·
[13 Power](#13-power) ·
[14 Boards](#14-boards-and-chips) ·
[15 Tests](#15-the-test-suites) ·
[16 State of things](#16-state-of-things) ·
[17 Limits](#17-limits-worth-knowing)

## 1. What it is and is not

Hamnix Micro is an operating system for ARM Cortex-M microcontrollers
(ARMv7-M: Cortex-M7 and Cortex-M4F so far). These processors have a memory
protection unit (MPU) but no memory management unit: there are no page
tables, every address is a physical address, and nothing can be mapped,
copied on write or paged.

It is a fork of [Hamnix](https://github.com/HamnixOS/Hamnix), a Plan
9-flavoured system for x86 PCs written in the Adder language, which
served as the proof of concept. Hamnix Micro is an operating system of
its own that shares that language. It has its own kernel, written for a
machine without an MMU. Its shell (`hamsh`), RAM file system, FAT code,
libraries and 26 of its programs began as Hamnix's source. Staying
identical to Hamnix is not a goal: that code is to be changed wherever
memory can be saved.

What "Plan 9-flavoured" means here, concretely:

* **Everything a program can reach has a name in a tree**, and each process
  has its own tree (its *namespace*). `bind` and `mount` rearrange the tree
  of the process that calls them.
* **Drivers are files.** A driver puts files under `/dev`; a program, or
  `echo` and `cat` at the shell, reads and writes them. There is no
  `ioctl` and no system call per driver.
* **Kernel state is files too**: `/proc/<pid>/ns`, `/proc/<pid>/note`,
  `/proc/meminfo`.
* **9P** is the one protocol for reaching files that somebody else serves:
  another program on the device, or a PC at the other end of the serial
  cable.
* **Notes**, not signals: a short text posted to a process.

What it is:

* a preemptive kernel with threads, processes isolated from the kernel and
  from each other by the MPU, system calls, pipes, a file layer and
  per-process namespaces;
* a shell on a serial console that starts programs from `/bin`;
* four boards: two QEMU machines, the Teensy 4.1, the Feather nRF52840.

What it is not:

* not a Unix: no `fork` (only a vfork-like `rfork`), no signals, no
  `mmap` of files, no users or permissions (one user, uid 1), no sockets;
* not a real-time kernel: all interrupts share one priority and some
  critical sections are long (section 17);
* not finished for any real product: USB is device-only, full speed and
  on the Feather only ([`usb.md`](usb.md)); TCP/IP and SSH only over that
  USB link (netd, a user-space file server: [`net.md`](net.md)); no radio, no driver for a real display or keyboard on the Feather; sound
  only on the Teensy 4.1 (MQS, [`audio.md`](audio.md), emulator-tested);
* not proven on hardware beyond what the Feather page lists. The Teensy 4.1
  port has never been on a Teensy.

The target it was started for is the HackerSlide hack pad (an NXP
i.MX RT117x, Cortex-M7, 64-128 MB of SDRAM). That board does not exist yet;
the QEMU Cortex-M7 machine stands in for it.

## 2. Where the code comes from

Hamnix Micro is a fork of Hamnix, its own system sharing the language.
Two kinds of source.

**Taken from Hamnix.** 37 files: `fs/tmpfs.ad` (the RAM file system),
`fs/vfs_mount.ad` (the table that routes a name to a file system),
`fs/fat.ad`, `lib/p9dir.ad`, `lib/9p/9p.ad`, the libraries `lib/p9.ad`,
`lib/perror.ad`, `lib/regex.ad`, `lib/hamcomplete.ad`,
`lib/passwd/passwd.ad`, and the programs in `user/hamnix/`, the shell
(`hamsh.ad`) among them. They are ordinary source of this repository and
are edited in place. The first line of each names the Hamnix file and
commit it was taken from; [`PROVENANCE.md`](PROVENANCE.md) lists them all
and says how to see what has changed since. Until version 0.8 these files
were byte-identical copies checked by hash and changed only by patch files
applied at build time; that scheme is gone, and with it the rule that a fix
must be made in Hamnix first.

**Sizes are the board's.** Hamnix sizes its tables for gigabytes; a Feather
has 256 KB. What differs between boards is not the code but named sizes,
kept in three small files in each board's directory and imported by the
sources that use them:

| File | Imported as | Holds |
|--|--|--|
| `boards/<board>/config.ad` | `board.config` | kernel: thread slots, kernel stacks, pipe and argument buffers, tmpfs table and chunk sizes, open files, 9P message size |
| `boards/<board>/progs.ad` | `board.progs` | programs: the buffers of `ls`, `grep` (and the regex library), `sort`, `vi`, `exportfs` |
| `boards/<board>/shell.ad` | `board.shell` | the shell's arenas, tables and buffers |

So `threads: Array[THREAD_MAX, Thread]` in `kernel/sched/core.ad` is 32
entries on QEMU and 16 on the Feather (an array length may be a named
constant or a product of them). Every board's file defines the same names;
`make test` checks that. The two QEMU boards share one set (the files in
`boards/mps2_an386/` are links). [`porting.md`](porting.md), "Size knobs",
has the table of values.

**Written for Hamnix Micro.** Everything else, and in particular everything
that in Hamnix depends on page tables or on its task structure:

| Hamnix Micro | Stands where Hamnix has | Why it could not be copied |
|--|--|--|
| `kernel/`, `mm/`, `arch/armv7m/` | its x86 kernel | different processor, no MMU |
| `fs/hvfs.ad` (descriptors, path lookup, device files) | `fs/vfs.ad` and the channel layer | Hamnix's descriptors live in its task structure and every open goes through its Chan layer |
| `fs/ns.ad` (namespaces) | `sys/src/9/port/chan.ad` | Hamnix's namespace is a fixed 10 KB table copied whole at every `rfork(RFNAMEG)`; the Feather's whole kernel heap is 67 KB |
| `fs/p9c.ad` (9P client) | `9p_client.ad` | built on Hamnix's pipes, descriptors and a page cache |
| `kernel/pipe.ad` | `fs/pipe.ad` | 128 KiB ring per pipe, cooperative yield loops |
| `fs/procfs.ad`, `fs/devtree.ad`, `fs/srv.ad`, `fs/svcfs.ad` | its procfs and `dev*.ad` | different kernel underneath |
| `mm/slab.ad`, `mm/page_alloc.ad` | the same names | they only supply the allocation names the copied files import |
| `user/rt/` | `user/runtime.S` | supplies the `sys_*` names Hamnix programs declare, over this kernel's system-call instruction |
| `lib/hamui.ad`, `lib/hamsdl*.ad` | its GUI libraries | stand-ins: the shell imports them |

The interfaces came from Hamnix wherever the two systems have the same thing:
system-call numbers, the `rfork` flags, `bind`'s flags and search order,
the `/fd` names the shell builds pipelines from, 9P stat records, negative
errno values with a per-thread error string. That is how the shell and
the programs could be brought over without rewriting them. It is a
starting point, not a constraint: the differences so far are listed in
each subject's document under "Differences from Hamnix".

The kernel is Adder. Assembly is five files (`arch/armv7m/startup.S`,
`switch.S`, `cpu.S`, `aeabi.S`, `user/rt/crt.S`): the reset stub, exception
entry and exit, special-register access, the EABI helper shims and the
two-instruction system-call stub. The only C is third-party driver code
(`third_party/`: Sensirion's SHT4x driver, LLVM's software double
precision), its small library shim (`lib/cshim/`) and test fixtures.

## 3. How an image is built

One command builds one image for one board: `make BOARD=<name>`
(`qemu-mps2` by default; `qemu-m4`, `teensy41`, `feather-nrf52840`). The
[`Makefile`](../Makefile) does this:

1. **The source tree for the board** (`scripts/mkroot.sh`). Adder resolves
   `from a.b import x` as the file `a/b.ad` relative to the directory the
   compiler runs in, and has no search path. So the build makes
   `build/<BOARD>/root/`, a tree of symbolic links to the sources in which
   `board` is the selected `boards/<dir>`. Kernel code says
   `from board.board import ...` and gets that board, and
   `from board.config import THREAD_MAX` and gets that board's size
   (section 2). A board may also swap one file for another in its tree
   (`BOARD_SWAPS`: the Feather picks its UART receive driver that way).
2. **The programs.** Each program in `user/progs/` and `user/hamnix/`
   (those that came from Hamnix) is compiled as its own unit and linked with
   the run-time in `user/rt/` (entry point, system-call wrappers, a heap).
   The result is an ELF file, stripped.
3. **The ROM file table** (`scripts/mkromfs.sh`): an assembly file that
   `.incbin`s every program, each aligned to 8 bytes, behind a table of
   {name, address, size}. It is linked into the kernel image and appears
   as `/bin`. The programs are part of the image; nothing is loaded from
   storage at boot.
4. **The kernel.** One Adder translation unit: the root file
   (`init/main.ad` for the system image) plus everything it imports,
   compiled to LLVM IR by the Adder compiler and to an object by clang.
   Linked with the assembly files, the ROM table and the board's linker
   script (`boards/<dir>/link.ld`) by `ld.lld`, with `--gc-sections`.
5. **The board's file format**: an ELF for QEMU, Intel HEX for the Teensy
   loader.

Other root files give other images from the same kernel: `tests/ktest_main.ad`
(the kernel test image), `init/monitor_main.ad` (a kernel with a built-in
monitor instead of a shell), `demo/main.ad` (a start-up self-test),
`tests/fault_main.ad` (faults before the scheduler runs).

A program's stack and heap sizes are fixed when it is linked
(`STACK_<name>`, `HEAP_<name>` in the Makefile; a board may set its own).

## 4. From reset to the shell prompt

The Feather nRF52840 is used as the example; the other boards differ only
in the board functions. The boot report below is this tree's image in
Renode (the chip-identity registers read zero there).

```
Hamnix Micro 0.7 (milestone 7) -- ARM Cortex-M4F, Adafruit Feather nRF52840 Express (Nordic nRF52840)
chip: part 0x00000000 variant 0x00000000, 0 KB RAM, 0 KB flash, device id 0x00000000 0x00000000
reset reason 0x00000000, bootloader board id 0x00000000 (unknown: assuming the Express, red LED P1.15)
clocks: HFCLK from the 32 MHz crystal, LFCLK from the RC oscillator
/bin in place at 0x00060000..0x000a1990, MPU window 1024 KB
memory: kernel heap 6416 of 57360 bytes in use at boot; program arena 0x20018000..0x20040000
hamsh — Hamnix shell. Type 'help'.
hamsh$
```

(Hamnix's shell also prints a few `[hamsh:stage-NN]` trace lines while it
starts; they are left out here.)

Step by step:

1. **The bootloader** (Adafruit's, in flash above 0xF4000) starts the
   application whose vector table is at 0x26000: stack pointer from
   word 0, entry point from word 1. The entry point is `Reset_Handler`.
   (Renode and QEMU skip this step and start the image directly.)
2. **`Reset_Handler`** (`arch/armv7m/startup.S`): interrupts off; stack
   pointer set to `__stack_top` again (it does not trust the loader);
   the boot stack filled with the pattern 0xA5A5A5A5 so that its
   high-water mark can be read later; the FPU switched on (LLVM may move
   64-bit values through FPU registers, so this must happen before any
   compiled code). Then `hmicro_start`.
3. **`hmicro_start`** (`kernel/start.ad`): copies `.data` from flash to
   RAM, clears `.bss`, points VTOR at `hmicro_vectors`, enables the
   MemManage, BusFault and UsageFault exceptions and the divide-by-zero
   trap. Then the board: `board_init_early` (clear `.xbss`, the tmpfs
   table; on the Feather: read the reset reason and the bootloader's board
   id, red LED on) and `board_console_init` (start the clocks, set up
   UARTE0). Interrupts on. Then `main`.
4. **`main`** (`init/main.ad`) prints the banner and calls
   **`kernel_init`** (`kernel/init.ad`), which runs on the boot stack with
   no scheduler yet:
   * `mm_init`: the kernel heap, the small shared user arena, the program
     arena (section 5), and `km_set_reserve`: what file data may not take;
   * `mpu_init`: the fixed MPU regions, MPU on;
   * `sched_init`: the thread table, the `idle` and `reaper` threads;
   * `syscall_init`, `trap_init`, `console_init`;
   * `vfs_init`: the servers' key spaces, the boot namespace (`/`, `/dev`,
     `/bin`, `/fd`, `/proc`, `/srv`), `/tmp` and `/etc`;
   * `vfs_fat_mount`: `/sd`, on a board that has a block device;
   * `devfiles_init`: the device files every board has.
5. Back in `main`: `board_late_init` prints the boot report and starts
   the board's heartbeat thread (`led`); `board_devices_start` registers
   the board's device files (the Feather's pins); display and keyboard are
   started where a board has them (the QEMU boards' emulated ones);
   `console_rx_enable` turns the receive interrupt on.
6. `main` creates the **`init` thread** (a kernel thread, priority 2) and
   calls **`sched_start`**: exception priorities are set, the board's tick
   is started (`board_tick_start(1000)`), and `sched_launch`
   (`arch/armv7m/switch.S`) enters the first thread. The boot stack
   becomes the handler stack from here on.
7. **`init_main`** opens the console as descriptors 0, 1 and 2, writes
   `/etc/passwd` (one user), makes `/home` (and binds the flash's or the
   card's `home` over it when there is one: section 8.3), switches the console to raw
   mode (the shell does its own echo and line editing), and then loops:
   `proc_spawn("/bin/hamsh")`, wait for it, start another. The shell is an
   ordinary unprivileged process loaded from `/bin`.

The system stops only when something asks: the `halt` program (system
call 518) prints `[hmicro] exit status N` and requests a system reset
(`kernel/exit.ad`). On a board that restarts it; an emulator started with
`-no-reboot` ends its run there, which is the whole protocol between an
image and the test harness.

On the Teensy the LED (pin 13) is on from the first instruction, blinks
at 1 Hz once the scheduler and its tick run, and repeats N short flashes
after a fatal error with code N; `grep 'boot: ' /dev/kmesg` shows how long
each stage of the boot took (`kernel/boottime.ad`). The kit's panel shows
the Hamnix logo from the moment it is up until flick's first frame, or the
console at once at runlevel 3 (the boot splash, 2026-12-17, emulator only:
[`boards/teensy41.md`](boards/teensy41.md)).

## 5. Memory without an MMU

### 5.1 The QEMU boards' memory

Code at 0, kernel data at 0x20000000, a 4 MB kernel heap and an 11 MB
program arena at 0x60000000 (`boards/mps2_an500/link.ld`; the Cortex-M4F
board's RAM is at 0x21000000). The smallest memory map the system has run
in, the retired Feather's 256 KB (a 55 KB kernel heap, a 160 KB program
arena, programs' code in place in flash), is drawn in the handbook of the
tag `feather-legacy`.

### 5.1a The Teensy 4.1's memory, with PSRAM

```
0x70000000 +  PSRAM on FlexSPI2 (0, 8 or 16 MB, found at start: soc/imxrt1062/psram.ad)
           |    first quarter:  the kernel heap's second pool (mm/slab.ad xheap):
           |                    pipes, 9P messages, file data of / (section 5.3b)
           |    the rest:       the program arena's second range (mm/parena.ad)
           |  (the 256 MB window past 32 MB: MPU region 8, no access)
0x60000000 +  QSPI flash, 8 MB: boot header, kernel code, /bin (run in place)
0x20200000 +  OCRAM, 704 KB: the program arena (on-chip)
0x20000000 +  DTCM, 288 KB: kernel data, stacks, kernel heap (never cached)
0x00000000 +  ITCM, 32 KB: null guard, the audio DMA buffer (never cached)
```

Two kinds of RAM for programs, a factor of ten or more apart in speed
(below). Which a program gets is decided when it is loaded (section 5.3);
TCM holds everything of the kernel's own that an interrupt handler, a DMA
or the context switch touches, so no kernel stack or kernel table is ever
in PSRAM; the kernel's bulk data (pipe rings, 9P messages, file data) is
(section 5.3b). The QEMU images with the Teensy's memory
(`tests/imxrt/t41image.sh`) put a stand-in for the PSRAM just below their
arena, because QEMU's board has no memory at 0x70000000; the code that
uses it is the same.

**Speed.** QEMU's memory is all the same speed, so the emulator says
nothing here; the boot report measures it on the board (`memory speed,
D-cache off/on`, 256 KB of each, word loops). From the data sheets: the
APS6404L at PJRC's 105.6 MHz in QPI mode needs about 14 clocks of command,
address and wait cycles and then two clocks a byte, so a 32-byte cache line
takes 78 clocks, about 0.75 us: some 40 MB/s sequential, and a random word
read without the cache costs about as much as a line. The chips' maximum
is 133 MHz (APS6404L, IS66WVS16M8FBLL); PJRC runs them at 105.6. OCRAM is
on-chip SRAM on the 64-bit AXI bus, one or a few bus clocks a word. With
the data cache on (section 5.2) a working set within its 32 KB runs from
the cache in either RAM, which is why a program's stack can live in PSRAM
without much loss.

### 5.2 The MPU plan

ARMv7-M's MPU (PMSAv7) has 8 regions on the Cortex-M4 and 16 on the M7.
A region is a power-of-two block aligned to its own size, divided into
eight sub-regions that can be switched off one by one; a higher-numbered
region overrides a lower one. Privileged code also gets the default memory
map wherever no region matches, which is how the kernel reaches
peripherals. Unprivileged code can touch only what a region grants.

`kernel/mpu.ad` uses eight regions:

| # | Covers | Privileged | Unprivileged | Purpose |
|--|--|--|--|--|
| 0 | all code (flash) | read, execute | nothing, while a process runs | kernel text and constants |
| 1 | the first 4 KB | none | none | a null pointer faults, for the kernel too |
| 2, 3 | kernel RAM | read/write | none | kernel data, heap, the arena as the kernel sees it |
| 4 | while a process runs, on a board that runs programs from flash: the `/bin` window (off on the other boards) | read, execute | read, execute | the code of every program in the ROM table |
| 4 | while an in-image user thread runs: the shared user arena | read/write | read/write | test image only |
| 5 | the current process's block | read/write/execute | read/write/execute | the one thing a process can write |
| 6 | 1 KB at the bottom of an in-image user thread's stack, or the guard at the bottom of a process thread's stack; region 15 instead on a core with 16 regions, so that the guard also wins inside a piece | none | none | stack guard |
| 7 | 1 KB at the bottom of the current thread's kernel stack | none | none | stack guard |
| 8+ | whatever a 16-region board adds (`board_mpu_extra`) | | | the Teensy covers unanswered address ranges |
| P | the current process's pieces (sections 5.3a, 5.3c), each its own region, off when the slot is empty: regions 10 to 14 on a core with 16 regions (five pieces a process), region 4 on a core with 8 whose programs do not run from flash (one piece) | read/write | read/write, never executed | a heap that outgrows the block |

Regions 1 to 3 are set once (`mpu_init`). The rest depend on the thread:
`mpu_switch` writes regions 5 to 7 (and the pieces the process has, turning off those it has not) at every
context switch from values precomputed when the thread was made (`MpuCtx`
in the thread structure),
and changes regions 0 and 4 only when the *kind* of thread changes, so a
switch costs a few register writes.

Consequences:

* A process can read and write **its own block and its own pieces and nothing else**: not
  the kernel's data, not another process, not even the kernel's code. On
  the Feather it can also read and execute the `/bin` window, which holds
  every program's code and constants (all processes see all of `/bin`'s
  bytes; that is public data).
* The kernel cannot write its own code or constants, and a kernel stack
  that overflows hits its guard instead of the heap block below.
* Inside its block a process may do anything, including overwriting its
  own code where that code was copied into RAM.

On the Feather the `/bin` window is a 1 MB region at 0 with only
sub-regions 3 to 5 enabled, so processes see 0x60000-0xBFFFF: the ROM
table, and behind it `.data`'s initial values and erased flash. The
kernel's code below 0x60000 stays closed (`board_mpu_xip_rasr` in
`boards/feather_nrf52840/board.ad` computes this from where the table
lies).

**Memory attributes and the data cache.** Code regions are normal memory,
write-through, which lets the instruction cache keep flash. RAM regions
(2, 3, 4 and a process's region 5) take the board's `MPU_RAM_ATTR`: the
same write-through on the boards without a data cache, and on the Teensy
4.1 write-back, write-allocate, because there the **data cache is on**
(`dcache_enable` in `soc/imxrt1062/soc.ad`, called after the PSRAM test,
which must see the chips and not the cache). Write-back is also what the
default memory map gives 0x70000000, where the kernel reaches the PSRAM
(region 8 leaves its first 32 MB sub-region to the default map), so the
kernel's view of a block in PSRAM and the process's view through region 5
have the same attributes. What the cache asks of the kernel: code written
to RAM (a program loaded from a file system) is cleaned out of the data
cache before the instruction cache is invalidated (`board_code_loaded`);
nothing may DMA into cached RAM without maintenance (nothing does: the
audio buffer is in ITCM, the SD driver uses programmed I/O; a future USB
driver will need its buffers in DTCM or uncached). `T41_DCACHE := 0` in
`boards/teensy41/board.ad` keeps the cache off.

**Armv8-M (PMSAv8, the Cortex-M33 of `BOARD=qemu-m33`).** Regions are a
base and a limit in 32-byte steps, overlapping regions fault where they
overlap instead of the higher winning, and there is no "no access"
permission. `kernel/mpu_v8.ad` takes `kernel/mpu.ad`'s place there with the
same names and the same plan, made disjoint: the kernel's RAM region ends
at the program arena, the code region at `/bin`; a guard is a region laid
over one that grants access (so every access to it hits two and faults); a
process's block is exactly as large as it needs, 256-byte aligned, and grows
as far as the room behind it. With 8 regions (the RP2350's count) a process
has one piece, region 3. [`boards/qemu-m33.md`](boards/qemu-m33.md).

### 5.3 Two allocators: the kernel heap and the program arena

**The kernel heap** (`mm/heap.ad`, under Hamnix's names `kmalloc` /
`kfree` in `mm/slab.ad`): first fit over an address-ordered free list,
immediate coalescing, a 16-byte header per block. Everything the kernel
allocates at run time comes from it: a kernel stack per thread, pipe
buffers, the data of files in `/`, a 9P message buffer per mounted server,
namespace tables, `exec`'s argument buffer, `rfork`'s copy of the caller's
stack. On a board with external RAM (the Teensy's PSRAM) it has a second
pool there and each allocation's class says which pool it may come from
(section 5.3b). (File data is in that pool where there is one; one file
may then fill it, else it has at most the board's `TMPFS_MAX_CHUNKS`
chunks: `FileMax` in `/proc/meminfo`. A write past either is refused,
EFBIG at the largest file and ENOSPC when the memory is gone, and the
writer is told once.)

**The program arena** (`mm/parena.ad`): one block per process, first fit
by address over *aligned* candidates. Its bookkeeping is a table in kernel
memory, not headers inside the arena, so a block can start exactly at the
arena's start and nothing of the allocator is inside memory a process can
write.

They are separate because their constraints differ. A process block must
be coverable by one MPU region: `_region_for` in `kernel/proc.ad` takes
the smallest power-of-two region that holds the program, and uses the
sub-region bits so that the block is k/8 of that region (k = 5..8 for all
but the smallest programs). The block is aligned to the *region's* size.
With general heap allocations scattered through the same memory there
would soon be no slot for a large one.

**A block can change its size** where it lies: `hmicro_brk(end)` (system
call 521, `proc_brk`) moves its end in steps of an eighth of its region.
Nothing is ever moved, so a program that will grow has to be *placed*
with the alignment of the size it may reach. It says so in a note in its
file (`user/rt/grow.S`; `GROW_<name>` in the build), and the arena keeps
the room behind it as a *reserve*: other programs are placed outside it
while there is an outside, and from its far end when there is not. The
shell does this: at its prompt on the Feather it is a 28 KB block (8 KB
of stack, 10 KB of static data, 10 KB of heap, of which 2.8 are kept free for its collector) at 0x20020000, and it may
grow to 128 KB. So do `sort`, `vi`, `ls`, `cp` and `exportfs`, whose
memory is their input's (`hmicro_heap` in `user/rt/rt.ad`). [`shell-memory.md`](shell-memory.md)
has the heap and the measurements.

**Two ranges** (the Teensy 4.1 with PSRAM). The arena may have a second
range (`parena_add_range`, through `kmem_add_ext` in `mm/slab.ad`: on the
Teensy the PSRAM less the quarter that is the kernel's second pool). Blocks of both
share the table; growing, reserves and the free counts keep to the range
a block lies in. A block is taken from one range first and from the other
when that has no room (`parena_alloc_in`, `PA_FAST` or `PA_EXT`), and which
is first is the loader's choice (`_place` in `kernel/proc.ad`):

| A program ... | goes first to |
|--|--|
| that asks for it in its note: `EXTMEM_<name> := 1` in a board.mk | PSRAM |
| that asks for fast memory: `FASTMEM_<name> := 1` | on-chip RAM, whatever its size |
| whose block is, or may grow to, `PROC_EXT_MIN` bytes (128 KB on the Teensy) | PSRAM |
| any other | on-chip RAM |
| a second segment (5.3a) of at most `PROC_SEG_FAST` bytes (256 KB) | on-chip RAM, without the fallback's reserve |

On the Teensy the shell is `FASTMEM` (everything waits on it, and it may
grow to 448 KB), flick (Files' tables and the editor's text are its heap),
`play` (the decoders) and `edit` are `EXTMEM`, `sort`, `vi`, `tail` and
`cut` go there by size, and the small commands stay in OCRAM. A process's
stack is in its block, so a program in PSRAM has its stack there too; the
data cache keeps the part of it in use (giving a process its stack in fast
RAM would need a second MPU region and changes to the context switch and
to the kernel's checks of user addresses, while threads in a process are
being added: not done). `cat /proc/blocks` shows where each process is.

A program that may grow (a `GROW_<name>`) is first put where it can grow
that far in place: aligned to the region of its largest size, with that
much room behind it, in the range it goes to first or else in the other
(`parena_alloc_reach`); only when neither range has such a place, the
first gap at that alignment that holds it, as before (2026-12-12: on the
Teensy with netd started at boot, at 0x20220000, the shell was given the
128 KB in front of netd, 512 KB aligned and a dead end, and its first
`brk` failed: "hamsh: out of memory" for the boot shell and for Flick's
terminal, with 24 MB of PSRAM free). So a second shell beside the first
goes to the PSRAM, where it can grow to its 448 KB, not to the slot at the
top of OCRAM where it could not pass 192 KB; and with netd at boot the
boot shell goes there too.

Since 2026-12-14 a block that cannot grow where it lies is no longer the
end of a program's memory: its heap goes on in **pieces** (section 5.3c).
A `GROW_<name>` note is therefore a hint, not a requirement: it buys a
heap in one stretch beside the program (no copy, one MPU region, and for
the shell on the Teensy on-chip RAM), and says which RAM a large program
should start in; a program without it, or put where the note could not be
honoured, runs all the same.

### 5.3a A second segment

A block grows only where it lies, and only as far as the memory behind it
and its alignment allow. On the Teensy the shell's block is in on-chip RAM
(`FASTMEM`), at most 448 KB of the 704 KB, and a second shell (`hamsh
FILE.py`) has what the first leaves: a Python program that builds a large
dictionary ran out of heap there with 24 MB of PSRAM free. So a process
may have **pieces**: blocks of the arena of its own, beside the block it
was loaded into, each reached by address like the block through its own
MPU region (the regions P in section 5.2, read/write, never executed).
How many is the MPU's limit: **five a process on a core with 16 regions**
(the Teensy 4.1's Cortex-M7, QEMU's `mps2-an500`), **one on a core with 8**
(QEMU's Cortex-M4F board). The oldest kind of piece is the **second
segment**: one piece that may move when it grows.

`hmicro_seg(bytes, reach)` (system call 530, `proc_seg` in
`kernel/proc.ad`):

* `bytes > 0`: the segment holds at least `bytes` (in steps of an eighth
  of its region, as a block). The first call makes it; later calls resize
  it where it lies when the memory and the alignment allow, and otherwise
  **move** it: a new block, the old contents copied (as much as both sizes
  hold), the old block freed. The call returns the address, which is where
  the segment is from then on; new memory reads as zeros. Shrinking never
  moves it.
* `bytes = 0`: frees it.
* `reach`: how large it may become (at most 64 MB). The block is placed,
  as a growing program's is, where the alignment lets it grow that far in
  place, and the room behind it is kept as a reserve. A segment of at most
  `PROC_SEG_FAST` bytes (256 KB) goes to on-chip RAM first where there is
  room (with no reserve behind it), else to the external RAM (the Teensy's
  PSRAM), where it can grow; a larger one goes to the external RAM first.
  Without a second range it comes from the one there is. (Until 2026-12-07
  every segment went to PSRAM first: the Python benchmarks b4 and b7 had
  their heaps there, 112 KB and 80 KB, with 250 KB of OCRAM free.)
* Until 2026-12-14 `reach` did not reach the kernel (section 7): every
  segment was placed as if it would never grow, and moved when it did. In
  the image with the Teensy's memory and a 6 MB PSRAM stand-in, the
  console shell's Python heap (a list of 200,000 appended one by one)
  started at +0 of the stand-in and moved to +2 MB when it passed 2 MB;
  now it starts at +2 MB, the only 4 MB-aligned place there, and grows
  to its 4 MB where it lies. `adderc` compiling `grep` had its tables at
  +1.5 MB (512 KB) and moved them to +2 MB (1 MB); now they start at
  +2 MB. A second shell's block is in the PSRAM itself and grows there,
  as before. Instructions in QEMU are the same (the Python benchmarks
  58/58, 59/60, 79/79, 105/105, 33/34, 6/6, 50/50, 23/23 million; `adderc`
  30/30, 66/65, 136/135 million for its benchmark, `grep` and `ls`); on
  the board a move is a copy through PSRAM, not measured.
* `-ENOMEM` when there is no memory or every piece of the process is in
  use (the segment is then as it was), `-EINVAL` above 64 MB, `-ENOSYS` on
  a board with no region for it.

`hmicro_piece(op, a, b, c)` (system call 533, `proc_piece`) is the general
call; the segment is one of the pieces it counts:

| op | | returns |
|--|--|--|
| 0 new | a piece of `a` bytes, placed where it can grow to `b` bytes in place when there is such a place (the room behind it is kept as a reserve, as a growing program's); of at most `PROC_SEG_FAST` bytes: on-chip RAM first, larger: external RAM first. With `c` > 0: `a` bytes, or half of them, and half again down to `c`, where no gap holds more | its address; it reads as zeros |
| 1 resize | the piece at address `a` made `b` bytes long **where it lies**; `b` = 0 frees it | its new size; `-ENOMEM` with the piece as it was when the memory behind it is taken or its address does not suit the larger region |
| 2 size | the piece at `a`; `a` = 0: how many more pieces this process can have | bytes; a count |
| 3 move | the piece at `a` (0: a new one) made `b` bytes long, where it lies when that can be, else **moved** as a segment is; `c` is how large it may become | its address |

Sizes are in steps of an eighth of the piece's region, as a block's; 64 MB
at most. A piece never overlaps anything; nothing but a move (op 3, and
`hmicro_seg`) changes an address.

`/proc/meminfo`'s `ProgArenaFailed` counts what a program could not get
at all: of an op 0 with `c` only the refusal of `c` itself (a heap that
asks for more than it needs yet is not a failure), of op 3 only the
refusal of a new place, and op 1 not at all (the caller moves the piece
or takes another). `hmicro_brk_try` is `hmicro_brk` for a caller that goes
on in a piece when the block cannot grow: its refusal is not counted
either. The allocator, `hmicro_heap` and the shell use it. (Until the
day's second commit the flag and op 0's `c` never reached the kernel: the
system call entry takes every argument after the first from the caller's
stack and was told of none for 521 and of two for 533, section 7. On the
board that day `ptest wall` counted 9 where 1 is right. `ptest chain`,
`wall` and `leak` now print what they added to the counter, and the tests
check it.)

What else sees a piece (the segment and the others alike):

* **Threads** of the process share it, as they share the block: a call by
  any of them changes it for all (the process's pieces are one table in
  kernel memory, `PieceSet` in `kernel/mpu.ad`, 60 bytes, made with the
  first piece; every thread of the process points at it). A call that
  frees, shortens or moves it answers `-EBUSY` while another thread has its
  stack in it or waits in a system call with a buffer in it (the same for
  the end of the block: `docs/syscalls.md`, 521); a thread that only
  computes on it is the program's to keep out. A thread's stack may lie in a piece: its guard is a
  higher-numbered region than the pieces on a core with 16 regions.
* **rfork** (vfork): the child runs on the parent's memory, the segment
  included, until it execs or ends; a call by the child changes the
  parent's segment. The child's exec leaves the parent's segment alone.
* **exec** frees the caller's own pieces (the new program starts without
  any). **The end of the process** frees them, however it ends.
* **System calls** take addresses in it (`uok` in `kernel/uaccess.ad`), and
  `/proc/<pid>/mem` reads it.
* **`/proc/blocks`** lists it on a line of its own: the process's id, the
  piece's address and size, `ram` or `psram`, and the name followed by
  ` (piece)`, or ` (seg)` for the second segment. `ps`'s memory column
  counts the block and the pieces.
* **Another process** cannot touch it: its regions are programmed only
  while a thread of the owner runs (`ptest peek` at another process's
  piece ends with "unprivileged access violation").

The shell's Python engine is the user (`pyport_mem` in
`user/hamnix/hamsh.ad`): its region is a group of the shell's block while
the block can grow for it, moves to the segment (up to `SH_PY_SEG` bytes:
16 MB on the Teensy, 8 MB on the QEMU boards) when it cannot, and comes
back to the block between two lines at the prompt when it fits there
again, so that the console shell runs from on-chip RAM. The engine knows
its objects by offset, so a move costs one copy. `ptest seg`, `thrtest seg`
and the Teensy-memory runs (`tests/imxrt/t41mem.sh` with a PSRAM stand-in,
and the Python benchmarks in that image: `tests/pycompat/bench.py --check`)
test it.

### 5.3b The kernel heap's second pool

The Teensy's kernel heap is what DTCM leaves, 161 KB, and it is the one
memory ceiling of the system that PSRAM had not lifted: every process takes
a kernel stack from it, every pipe 4 KB, every mounted 9P server a
message buffer. So where a board has external RAM the kernel heap is two
pools (`mm/slab.ad`, since 2026-12-14; David: "Overflow to PSRAM is a good
idea"): the **on-chip** heap as before, and an **external** one in the
first quarter of the PSRAM (1 MB of the emulator's 7, 2 MB of 8, 4 MB of
16). That quarter was the heap for file data before; it is a fixed part,
not chunks taken from the program arena as needed, because the arena
gives out blocks aligned to their MPU region's size (up to megabytes) and
a kernel chunk in the middle of it would be in the way of every large
program for as long as one pipe lived in it.

Every allocation names a **class** (`kmalloc_c(size, KC_...)`), and the
class says where it may live:

| Policy | Classes | Where |
|--|--|--|
| on-chip only | `kstack` (kernel stacks: the context switch saves on them), `proc` (process records, error strings: the scheduler reads them with interrupts masked), `9p-conn` (connection records and tag tables: changed in critical sections), `console` (the panel console's cells and pixel scratch: the kernel prints from handlers), `fs` (FAT's sector buffers, norfs's and hmfs's maps: the card's and the flash's drivers), `driver` (UART rings, GPIO watches, SPI bounce buffers, the USB network buffers and queue heads: interrupt handlers and DMA), `trace` (`/proc/N/syscall`, `/proc/prof`: filled at system-call exit and at the tick), `scratch` (text a driver renders for one read, some with interrupts masked), `other` (plain `kmalloc`: every caller nobody has looked at) | DTCM |
| external first | `pipe` (rings), `9p-msg` (message buffers), `args` (`exec`'s argument buffer), `rfork` (the copy of the caller's stack), `dir` (the listing of an open directory), `text` (the text of an open `/proc` or device file), `file-data` (files in `/`, the flash file systems' write buffers), `draw` (`/dev/draw`'s 44 KB) | PSRAM; on-chip when there is none or its pool is full |
| on-chip, external when low | `namespace` (mount tables), `small` (a path's copy, a plumber message, a service's record) | DTCM; PSRAM while the on-chip heap has less than `KHEAP_WATER` free (24 KB on the Teensy: three process starts) or no block for it |

The rule for the middle rows: only threads touch the data, with
interrupts open. Two cases bend it and are bounded: a pipe copies into and
out of its ring with interrupts masked, in pieces, and for a ring in
external RAM the piece is 256 bytes (8 cache lines, about 6 us when none
of them is in the data cache; 1,024 bytes on-chip); and 9P's reader moves
a reply to its caller 256 bytes at a time the same way. An allocation
asked for in a handler or with interrupts masked is on-chip whatever its
class, and freeing external memory there is counted as the caller's bug
(`bad-free` in `/proc/kheap`; the tests want 0). File data, with a second
pool, comes from it alone and leaves a 32nd of it (64 KB of 2 MB) for the kernel's own bulk
data: a full `/tmp` no longer touches the on-chip heap (5.7). Network
streams are not here at all: netd is a program and its buffers are in its
own block.

Without external RAM (a Teensy without the PSRAM chip, the QEMU boards)
there is one heap and every class comes from it, as before; a kernel
mount's message buffer is then `P9C_MSIZE_FAST` bytes (4 KB on the
Teensy) and not `P9C_MSIZE` (8 KB).

**`/proc/kheap`** shows the heap by class: bytes on-chip now, the most
ever, bytes in the external pool, blocks, the policy; then each pool's
size, free bytes, pieces and largest piece, and four counters: `spilled`
(small allocations that went external), `bulk-on-chip` (bulk data the
external pool had no room for), `masked-on-chip` (asked with interrupts
masked), `bad-free`. `/proc/meminfo` has `KernelExt`, `KernelExtFree` and
`KernelExtPeak` beside the `KernelHeap` lines, and `free` a row
`kernel-psram`. The accounting costs 6 bits of each block's header (no
bytes), 304 bytes of counters and one short critical section per
allocation.

**Measured** in the kit emulator (the Teensy's memory, 7 MB of stand-in
PSRAM, flick; bytes held, block headers included, read from
`/proc/kheap`; "a → b" is before → now, one number where they are the
same). The on-chip heap is 164,528 bytes.

| | at the prompt | runlevel 5 (flick) | 1 terminal | 3 terminals | 3 terminals, two `exportfs` mounted | 6 terminals, two mounted |
|--|--|--|--|--|--|--|
| kernel stacks | 45,184 | 51,344 | 57,504 | 69,824 | 82,144 | – → 100,624 |
| process records | 4,480 | 5,040 | 5,600 | 6,720 | 7,840 | – → 9,520 |
| the console | 6,368 | 6,368 | 6,368 | 6,368 | 6,368 | 6,368 |
| FAT, 9P connections, namespaces, small | 2,400 | 2,400 | 2,688 | 3,264 | 6,784 | – → 7,648 |
| pipe rings | 0 | 0 | 8,224 → 0 | 24,672 → 0 | 41,120 → 0 | – → 0 |
| 9P messages, open `/proc` text | 2,064 → 0 | 2,064 → 0 | 2,064 → 0 | 2,064 → 0 | 10,352 → 0 | – → 0 |
| **on-chip heap held** | 60,496 → **58,432** | 67,216 → **65,152** | 82,448 → **72,160** | 112,912 → **86,176** | 154,608 → **103,136** | – → **124,160** |
| **on-chip heap free** | 104,032 → **106,096** | 97,312 → **99,376** | 82,080 → **92,368** | 51,616 → **78,352** | 9,920 → **61,392** | – → **40,368** |
| largest free piece | 98,976 → 103,072 | 91,808 → 95,904 | 74,400 → 88,736 | 43,680 → 74,400 | 4,768 → 58,016 | – → 36,512 |
| external pool held | 4,208 → 6,272 | 48,256 → 50,320 | 48,256 → 58,544 | 48,256 → 74,992 | 48,256 → 107,920 | – → 132,592 |

(Before, with three terminals and two mounts, 9.9 KB was free in pieces of
at most 4.7 KB, and a fourth terminal's shell could not be started even
with flick's cap lifted: the last column had no "before". Six terminals
without the mounts leave 57,328 bytes free.) A terminal took 15,232 bytes
of the on-chip heap and takes 7,008 (a 6 KB kernel stack, the shell's
record, a namespace table); a mounted `exportfs` took 20,160 and takes
7,792. What is left on-chip is kernel stacks, four fifths of it. An ssh
session (sshd, its shell, four pipes: 2 stacks, 2 records, 4 rings, a
namespace table; counted from `/proc/kheap` on the QEMU board, whose
stacks are larger, and put in the Teensy's sizes) took 30.2 KB and takes
13.7; 9P through ssh (`exportfs -r` in place of the shell) the same.
Emulator only: the board has 8 or 16 MB, and PSRAM's speed is not
modelled (5.1a).

**Speed.** QEMU's memory is all one speed, so the emulator says how many
instructions the new rules cost and nothing about PSRAM's cache misses. A
176 KB file in the kit emulator (-icount, 1 ns an instruction; the second
run of each):

| | before | pools, 4 KB messages | pools, 8 KB messages, `cp` reading 8 KB |
|--|--|--|--|
| `cp` from a mounted `exportfs` to `/tmp` | 3.58 ms | 3.63 ms | 3.64 ms |
| `cp` from `/tmp` into the mount | 3.93 ms | 4.02 ms | 3.81 ms |
| `cat FILE \| wc` (128-byte writes) | 7.92 ms | 7.95 ms | 7.95 ms |
| 9P requests for the two copies | 224 | 224 | 136 |

The 256-byte pieces cost 1 to 2 % in instructions; 8 KB messages save
four requests in ten and, through pipes on one machine, almost no time
(the bytes are copied as often). They are worth more over a network
mount, where a request is a round trip. On the board each 8 KB message
written into a ring or a buffer that the data cache does not hold costs
up to 256 line fills, about 0.2 ms: to be measured there.
### 5.3c A heap in pieces

A block grows only where it lies. Until 2026-12-14 "the block cannot grow
here" was the end of a program's memory: `hamsh: out of memory`, `sort:
out of memory`, with megabytes free elsewhere. Now a heap that cannot grow
in the block goes on in pieces (section 5.3a). Pointers stay real
pointers; nothing in the language changed.

**The allocator** (`sys_mmap`, `sys_munmap`; `hmicro_alloc`, `hmicro_free`
in `user/rt/rt.ad`) keeps a chain of up to six parts:

```
part 0     in the block: the static heap (HEAP_<name>, may be none) and what
           the block's end can be moved up by (hmicro_brk)
parts 1-5  pieces from the kernel (one piece on a core with 8 MPU regions)
```

First fit over the parts in order; inside a part, blocks with a 16-byte
header, 16-byte alignment, free neighbours merged: frees coalesce within a
part, never across two. When nothing free holds a request:

1. the block grows where it lies, by as much again as the heap in it (at
   most 4 MB at a time, at least what is asked);
2. else the newest piece grows where it lies, the same way;
3. else a new piece is taken: at least 16 KB for the first and four times
   that for each further one (16 KB, 64 KB, 256 KB, 1 MB, 4 MB), at least
   as large as the whole heap so far (up to 4 MB), at least what is asked.
   The kernel gives half of that, and half again down to what is asked,
   where it has no gap for more. A piece is placed where it can grow to
   four times its size in place; the last piece a process can have, where
   it can grow furthest (on the core with one piece this is what lets a
   heap reach megabytes).

A piece whose last allocation is freed **goes back to the kernel at once**;
the block's part does not shrink. An address never changes.

**One stretch that grows** (`hmicro_heap`: `sort`, `vi`, `ls`, `cp -r`,
`tail`, `cut`, `exportfs`): these programs' memory is one array. When the
block cannot grow, the array moves to a piece of its own (op 3, which may
move it again when it grows), its contents with it, and the block goes
back to the size of the program; `hmicro_heap` returns the new address.

**The shell** keeps its strings in the block (they are reached by address
and never move) and its other arrays behind them. When the block cannot
be made large enough, the other arrays go to a piece (`_shm_layout_piece`
in `user/hamnix/hamsh.ad`; they are reached by index, so a move costs one
copy); at the top of a command line they come back when the block can
hold them again. The Python engine's region is still tried in the block
first and then in the second segment (5.3a), so the shell's arrays do not
follow a large Python heap into PSRAM; where no second segment can be had
(the core with one piece) it grows with the arrays.

**Limits.**

* One allocation, one `hmicro_heap` array and the shell's arrays each need
  **one free gap** of the arena at least their size (and a suitable
  address: a piece is k/8 of a power-of-two region aligned to itself). A
  moving array needs the old and the new gap at once.
* **Five pieces a process** on the Teensy 4.1 and on QEMU's Cortex-M7
  board, **one** on QEMU's Cortex-M4F board: the MPU's regions (5.2). The
  second segment is one of them. With all in use, the newest can still
  grow where it lies; then the allocation is refused.
* 96 blocks in the arena in all (`PARENA_MAX`), processes and pieces
  together.
* The block's end has one master: the allocator, or the program itself
  (`hmicro_brk`, `hmicro_heap`), whichever is used first; the allocator
  then keeps to the static heap and pieces, or `hmicro_brk` answers
  `-EBUSY`.
* The allocator is not locked: a program with threads takes its own lock
  around it, as `lib/thread.ad` does.
* Memory in pieces is taken ahead of need (up to twice what is in use,
  by the doubling) and a piece is given back only when wholly free.

**What became of the `GROW` notes.** They stay, as a hint (5.3): the
kernel still puts such a program where its block can grow that far, and
then nothing above happens. They are no longer needed for a program to
run: the shell with the memory behind it taken, or put in a dead end,
works from a piece.

**What it costs** (measured 2026-12-14; the Teensy build unless said).

* Flash: the kernel 5.6 KB; the shell 2.9 KB; each of `sort`, `vi`, `ls`,
  `cp`, `tail`, `cut` 0.5 to 0.6 KB, `exportfs` 0.9 KB; `adderc` 9.7 KB
  (it carries the run-time's source for the programs it compiles). A
  program that calls neither `sys_mmap` nor `hmicro_heap` carries none of
  it.
* Kernel RAM: 536 bytes of static data (the arena's table went from 32 to
  96 blocks, 768 bytes; a thread's record lost 8), and 60 bytes of kernel
  heap for each process that has a piece, while it has one.
* An allocation: a 16-byte header and rounding to 16 bytes, as before. In
  QEMU's instruction count 20,000 rounds of three allocations and three
  frees in the static heap take 20.6 million instructions where they took
  18.7 (`ptest abench`: about 16 instructions more per call, for finding
  the part of the chain). 3 MB in 30 allocations through pieces, with
  every piece zeroed by the kernel, checked and given back, and 3 MB once
  more in one: 14 million instructions.
* The shell's benchmarks (`tests/pycompat/bench.py`, QEMU Cortex-M7,
  millions of instructions, before / after): loop 58 / 58, arithmetic
  58 / 58, strings 68 / 67, dictionary 90 / 90, calls 31 / 32, list 5 / 6,
  pystone 47 / 47, classes 22 / 23: the same within the rounding. On the
  board a shell whose arrays are in a piece in PSRAM will be slower where
  the data cache misses; not measured (no board run).

**Tests.** `ptest chain` and `ptest wall` (3 MB in 30 allocations for a
64 KB program, with a child process behind its block; every byte checked;
a system call given a piece's memory; all freed and every piece back with
the kernel; one allocation of 3 MB; 60 MB refused and the allocator still
working; `ProgArenaFailed` read before and after: one refusal, the 60 MB),
`ptest guard` (a child process that reads the parent's piece
is ended with status 139) and `ptest leak` (a process ends holding
2 MB in a piece: none is left in `/proc/blocks`), in `make test` and `make
test-m4` (one piece, grown in place); `ptest wall` from
the kernel tests with the arena, the kernel heap and the thread table
compared before and after; the kernel tests' arena of 2026-12-12 with the
shell where the old placement put it (`pieces:` checks); in the
Teensy-memory images (`tests/imxrt/t41mem.sh`) the chain with the PSRAM
stand-in (3 MB) and without (80 KB of the 704 KB). Emulators only.

**Tests of the shell in a piece.** In the Teensy-memory image without
PSRAM the arena of 2026-12-12 is made again with real processes: seven
small ones are started and four killed so that 128 KB are free at +512 KB
with a process right behind them; a second shell is put there (nothing
lets it grow to its 448 KB, so it gets the first gap at 512 KB alignment,
which is what every shell got before 2026-12-12), runs a script of 402
lines and prints its sum, its arrays in a piece at +256 KB: `hamsh
(piece)` in `/proc/blocks`. And `tests/shell/oom_inject.sh` with
`brkfail-wall`: in the instrumented kernel no block grows at all and
pieces are given, and the session of loops, lists, dictionaries,
functions, pipelines, `sort` and `vi` (23 groups) answers exactly as with
room to grow. Emulators only.

### 5.4 Loading a program

There are two program formats, chosen per board (`PROG_ABI` in
`board.mk`). Both are handled by `proc_load` in `kernel/proc.ad`.

**PIE** (QEMU boards, Teensy): a position-independent ELF executable
(`ET_DYN`, `clang -fPIE`, `ld.lld -pie`, `user/rt/prog.ld`). The loader
allocates a block, copies the load segments into it, and applies the
relocations, which are all of one kind (`R_ARM_RELATIVE`: add the load
address to a word). Code and data move together and reach each other
PC-relative. Every program's code is in RAM.

**RWPI** (Feather): compiled `-fropi -frwpi` and linked as an `ET_EXEC`
with two segments (`user/rt/prog_rwpi.ld`). Code and constants reach each
other PC-relative; writable data is reached relative to register **r9**,
the static base. So the two halves need not be together. The loader
(`_load_rwpi`):

* asks the file layer whether the file is in the ROM table and where
  (`vfs_rom_addr`). If its code lies inside the board's flash window
  (`board_xip_lo/hi`) and is 8-byte aligned, the code is **run in place**
  and takes no RAM. Otherwise (a program copied to `/tmp`, or read from a
  9P mount) the code is copied into the block, between the stack and the
  data (so that a block always ends with its heap);
* copies the data segment's initial values into the block and leaves the
  rest zero (bss, heap);
* starts the program with r9 = the address the data went to.

No relocation is applied at load time. A program whose initialised data
contains an absolute pointer would need one, so the build refuses such a
program (Adder's RWPI checks in the build; until 2026-12-05 also the
Feather's image check).

The loader goes by the file's type (`ET_DYN` or `ET_EXEC`), not by the
board, so a board whose programs are RWPI can still run a PIE: the Teensy
builds `wasm` as one (`PROGS_PIE` in its `board.mk`; docs/wasm.md).

**Which files are programs.** A FAT card keeps no permission bits, so the
executable bit is inside the file: every program the build links carries
a note (`user/rt/note.S`, section `.note.hmicro`) with its memory flags and
the board it was built for (the Makefile's `BOARD`). The loader runs a
file only if it is an ARM ELF executable with that note naming the
kernel's own board (`BOARD_TAG` in `boards/<board>/board.ad`), and refuses
it otherwise with `ENOEXEC` and a reason in the error string, which the
shell's child prints before it exits with 126:

```
hamsh$ /sd/bin/qseq 1 2
/sd/bin/qseq: exec: built for qemu-mps2, this is teensy41
hamsh$ /sd/bin/junk
/sd/bin/junk: exec: not a 32-bit little-endian ELF file
```

(The Teensy image in QEMU, `tests/imxrt/t41mem.sh`.) A program from
another board would otherwise run with another CPU's instructions (the
Feather's M4F has no double-precision unit), another program format (PIE
or RWPI) or other buffer sizes.

**Programs from a card or anywhere else.** A program whose file is not in
the ROM table (on the card, in `/tmp`, on `/n/flash`, on a 9P mount) is
read into its block whole: its code is copied, into on-chip RAM or PSRAM
by the rules of section 5.3, and runs from there. The shell's `PATH` is
`/bin:/sd/bin:/n/flash/bin`, so installing a program is copying its file:
`cp prog /sd/bin/` (the files are `build/<board>/user/<name>`, stripped).
`/bin` itself stays in flash and runs in place. A program can also be
made on the device: `adderc prog.ad -o /tmp/prog` writes the same format with
the note naming this board ([`onboard-compiler.md`](onboard-compiler.md)). The kernel itself is not
RWPI; it treats r9 as an ordinary callee-saved register and therefore
preserves a program's r9 across every system call and interrupt.

In both formats the block is laid out the same way:

```
base                        load                              end
| stack (grows down)  | argv | [code,] data, bss, heap          |
```

**The stack is at the bottom of the block.** Running off it leaves the
block, which is an MPU fault whatever the size of the frame, so a
process's own stack needs no guard region. The stack size comes from the
program's `PT_GNU_STACK` header. The block is zeroed before the program is
loaded, so a new program never sees what the memory held before.

`argv` and `envp` pass through a kernel buffer (4 KB; 1 KB on the Feather),
because the caller's memory is not the new program's; `_proc_stack` copies
them to the top of the new stack and builds the first exception frame
below them, so the first "return" into the process enters
`hmicro_crt_start(argc, argv, envp)` in `user/rt/rt.ad`.

A program's memory is fixed at start unless it moves the end of its block
itself (`hmicro_brk`, section 5.3) or takes pieces (5.3a). `sys_mmap` inside
a process is not a system call but the run-time's allocator, which hands
out the heap that was linked into the program's bss and then grows it
(5.3c).

### 5.5 Stacks

| Stack | Where | Size (QEMU / Feather) | Guard |
|--|--|--|--|
| handler stack (MSP): all exception handlers | static, `link.ld` | 16 KB / 2 KB | none |
| fault stack: the fatal report only | static | 2 KB / 2 KB | none |
| kernel stack of a process: its system calls run on it | kernel heap | 16 KB / 3.5 KB | lowest 1 KB, MPU region 7 |
| kernel stack of a process's further thread (`thr_create`; `KSTACK_THREAD`) | kernel heap | 16 KB / 3.5 KB; 6 KB on the Teensy | lowest 1 KB, region 7 |
| stack of a process's further thread (user) | the process's block (its heap, the caller's choice) | the caller's | 256 bytes, MPU region 6 (15 on a core with 16 regions) |
| stack of a kernel thread (`idle`, `reaper`, `init`, a board's) | kernel heap | per thread, at least 2 KB | lowest 1 KB, region 7 |
| a process's own stack | bottom of its block | link-time; 8 KB default, 2 KB default on the Feather (measured needs: [`shell-memory.md`](shell-memory.md)) | the block's lower edge |

Every stack is filled with a pattern when it is made, and
`cat /proc/stacks` shows the high-water mark of each. The Feather's sizes
were chosen from those numbers as measured in Renode, with the margins
written down in its page.

The context switch saves a thread's registers below its stack pointer,
with the handler's privilege. Before it does, `pendsv_handler` checks that
the save fits where that thread's stack may be; a thread without the room
is ended as a stack overflow (`sched_bad_stack`) instead of the kernel
writing into a guard or outside a process's block.

### 5.6 What happens on a fault

Every fault exception enters `hmicro_fault_entry`
(`arch/armv7m/startup.S`).

* **Taken from thread mode on the process stack** (a thread or process
  did something wrong, in its own code or in a system call): offered to
  `hmicro_thread_fault` (`kernel/trap.ad`). It works out what happened
  (access violation, stack overflow, bus fault, usage fault, a bad `svc`),
  records it in the thread's table entry, marks the thread dead and asks
  for a context switch. The rest of the system runs on. The exit code is
  139 for a memory access or stack overflow, 135 for a bus fault, 132 for
  an undefined instruction or other usage fault.
* **Anything else** (a fault in a handler, inside a kernel critical
  section, before the scheduler runs): fatal. `hmicro_fault`
  (`kernel/fault.ad`) prints the exception, the fault status registers and
  the stacked frame on its own stack, and the run ends with status 3 (an
  emulator run ends; the Feather then repeats three flashes of its red
  LED instead of resetting).

The handler does not print the report of a dead thread: at 115200 baud a
hundred characters take 9 ms during which no interrupt of the kernel's
priority would be served. The report is printed in thread context by
whoever collects the dead thread, its parent in `waitpid` or the reaper
thread (`thread_cleanup_dead`), and only then are the dead thread's files,
pipe ends and memory released. A kernel mutex it held is taken back first
(what the mutex protected may be half-updated; that is a known limit).

```
hamsh$ ptest peek 20000000

*** Hamnix Micro: process 49 'ptest' ended: unprivileged access violation at 0x20000000, pc 0x000635fa, CFSR 0x00000082 ***
hamsh$ echo $status
139
```

(The Feather image in Renode. The program read address 0x20000000, kernel
memory. The same command ended with status 139 on the real Feather with
the milestone-3 image.)

### 5.6a Looking back and looking in: /dev/kmesg, /proc/N/syscall, /proc/N/mem, /proc/prof

Everything the kernel prints (`kputc` and `printk`: the boot report,
drivers' messages, every fault report like the one above, the state report
of Ctrl-\) also goes into a static ring of `KMESG_SIZE` bytes
(`kernel/print.ad`; 1 KB on the Feather, 4 KB elsewhere), whatever happens to
the console, which may be holding messages back while its line carries 9P.
`cat /dev/kmesg` is Linux's `dmesg`; a program may write a line into it.

`/proc/<pid>/syscall` is strace through a file (`kernel/ktrace.ad`). While a
reader has it open, each system call the process's threads finish becomes a
line in a 1 KB ring taken from the kernel heap at the open; `syscall_dispatch`
looks for a trace only when one exists, so an untraced system pays one
compare per call. The traced process waits for room while the reader is
there, so a trace is complete. To trace a program from its first
instruction, `/bin/trace` does what Plan 9's ratrace does: the child of
`rfork` writes `hang` to its own `/proc/<pid>/ctl` and execs; the exec stops
it (in the critical section that lets its parent leave `rfork`, so the
parent's `start` cannot come first); the parent opens the syscall file and
writes `start`:

```
hamsh$ trace hello traced
hello from a loaded program
  arg: traced
92 exec(..., 0x60601f90, 0x60601ea8) = 0
92 write(1, "hello from a loaded prog"..., 28) = 28
92 write(1, "  arg: ", 7) = 7
92 write(1, "traced", 6) = 6
92 write(1, "\n", 1) = 1
92 exits 2
```

`/proc/<pid>/mem` is the process's memory as a file whose position is the
address: what a debugger reads. Only the process's own block and the `/bin`
code it runs in place are readable through it, a piece at a time with
interrupts held so that the block cannot be freed under the copy; anything
else reads as nothing. Costs on the Feather: kernel code +328 bytes for the
ring and +3,848 for the trace and mem files, static data +1,032 and +112.

`/proc/prof` says where the processor's time goes, by sampling
(`kernel/prof.ad`, 2026-12-07): `echo start > /proc/prof` takes, at every
tick of the kernel's clock (1 kHz while anything runs), the address the
interrupted thread was at from the exception frame on its stack, up to
4096 samples (16 KB of kernel heap from the first `start` on); `echo stop`
ends it; `cat /proc/prof` prints `prof samples N in_handlers H lost L
running R`, then the waits of 20 ms or more while it ran (`wait MS tid T
wq ADDR reason R`: the thread, the wait queue's address, 0 for a plain
timer, and whether a wake-up (0) or the time-out (1) ended it) and the
ticks that came 5 ms or more late (`late MS pc ADDR`: interrupts were held
off that long, at that address), 64 of them at most, then each address
rounded to 16 bytes with its count. A tick that interrupted another handler
counts in `in_handlers`. `diagsum.py` names the wait queues and addresses. On the PC,
`tools/prof.py build/teensy41/hmicro.elf build/teensy41/user/hamsh.elf <
prof.txt` names the functions (a program run in place from `/bin` is found
in the image by its code's bytes). It is for the board, where flash wait
states, the caches and PSRAM decide what an emulator's instruction counts
cannot: `tests/pycompat/bench/teensy/mkdiag.py` makes a script that times
the Python benchmarks with it (README there).

### 5.7 Running out of memory

Files in `/` and process starts take from the same kernel heap. Without a
limit a large file takes the last of it, and then nothing can be started,
not even the `rm` that would give the memory back.

So the heap has a **reserve** (`mm/slab.ad`). An allocation for *file
data* (tmpfs chunks through `mm/page_alloc.ad`, and tmpfs's chunk tables)
is refused when it would leave less than `km_reserve` bytes free **in one
piece**. (On a board whose kernel heap has a second pool, 5.3b, file data
comes from that pool only and must leave a 32nd of it; the on-chip heap is
then not theirs at all, and the reserve there is not needed.) `kernel_init` sets `km_reserve` to what starting one process
takes: one kernel stack, one argument buffer and 4 KB (8,704 bytes on the
Feather). The kernel's own allocations are not limited; they are what the
reserve is for.

What a user sees: the writer gets `-ENOSPC`, and because most programs do
not look at what `write` returns, the kernel itself writes one line to the
writer's descriptor 2 (`kernel/syscall.ad`, `_tell`):

```
cp: write: no space left (files in / share the kernel's memory: rm something; cat /proc/meminfo)
```

A command that cannot be started for lack of memory or of a process slot
is reported as "cannot start: NAME" with the kernel's reason. The reserve
keeps back one process's worth: with `/` full, `rm` starts; a pipeline may
not. `cat /proc/meminfo` shows the heap, its largest free block, the file
data, the reserve and the counts of refused allocations.

Emulator-tested on all three emulated boards (fill `/` until refusal, a
program still starts, `rm`, a burst of background jobs), and in the kernel
tests by making every kernel allocation fail in turn under a set of
operations. On the real Feather the refusal, the recovery with `rm` and
14 background jobs refused cleanly have been seen.

## 6. Threads, processes and the scheduler

All of this is `kernel/sched/core.ad` (threads, scheduler, wait queues,
timers, notes, the reaper), `kernel/proc.ad` (processes), `kernel/thr.ad`
(threads inside a process, semaphores) and `arch/armv7m/switch.S` (the
switch itself).

### 6.1 Threads

The schedulable unit is a thread: an entry in a fixed table (32; 16 on the
Feather). There are three kinds:

* **kernel threads**: privileged, one stack. `idle`, `reaper`, `init`, and
  what a board adds (the Feather's `led`, the QEMU boards' `display` and
  `keyboard`);
* **processes**: a thread with `TF_PROC` that runs a loaded program
  unprivileged in its own block and has a kernel stack for its system
  calls. A process starts as one thread and may make more (section 6.7);
  the process id is the id of its first thread;
* **in-image unprivileged threads**: unprivileged code compiled into the
  kernel image, sharing one small arena. Only the kernel test image has
  them.

Scheduling is preemptive with fixed priorities 0 (highest) to 7 (the idle
thread), round robin within a priority with a time slice of 10 ticks
(10 ms). Processes run at priority 4 unless started otherwise, `init` at
2, the reaper at 6 while it has nothing to do and at 3, above every
process, while it has work (since 2026-12-11).

```
hamsh$ ps
  PID  PPID STATE PRI KIND  MEM-KB  KSTK  USTK  TIME-MS NAME
    1     0 ready   7 kern       0   132     0    17409 idle
    2     0 wait    6 kern       0    80     0        0 reaper
    3     0 wait    6 kern       0   120     0        0 led
    4     0 wait    2 kern       0  1120     0        2 init
    5     4 ready   4 proc     112  1232   832       46 hamsh
   22     5 run     4 proc       5  1288   384        2 ps
```

(The Feather image in Renode; `ps` is Hamnix's and prints `/proc/tasks`.
KSTK and USTK are bytes of kernel and user stack used so far.)

### 6.2 The context switch

Threads run in thread mode on the process stack pointer (PSP); every
exception handler runs on the main stack (MSP). The switch is the PendSV
exception, which has the lowest priority and so runs when every other
handler has returned. `pendsv_handler` saves r4-r11 (and d8-d15 if the
thread has used the FPU; the processor has already pushed the rest) below
the thread's stack pointer, calls `sched_pick` (Adder) to choose the next
thread, programs the MPU for it, restores its registers and returns into
it with its privilege level.

The tick, the UART interrupt and SVCall all have exception priority 0x80
and never preempt one another. A kernel critical section is
`irq = cpu_irq_save() ... cpu_irq_restore(irq)`, which raises BASEPRI to
0x40: it holds off all of those and the context switch. All scheduler
state is only touched inside one. Threads block on **wait queues**
(`wq_wait`, `wq_wake_one`, `wq_wake_all`), with an optional timeout kept
in one sorted timer queue. `kernel/sync.ad` builds a mutex (with simple
priority inheritance), a semaphore, a condition variable and a message
queue from them. A mutex is **handed over** at unlock: when threads wait
for it, the one of the highest priority (the longest waiting among equals)
owns it from that moment, and the thread that unlocked waits its turn if
it wants it again. So a thread that locks in a loop, such as a program
writing the card, shares the lock turn and turn about with whoever else
wants it; before 2026-12-14 the lock was only left free, the thread that
had unlocked took it again before a waiter of its own priority ran, and
that waiter got nothing for as long as the loop went on.

Floating-point registers never carry values from one thread to another: a
thread with FPU state has it saved and restored, and a thread without has
the registers zeroed when it is switched in after someone who used them.

### 6.3 The tick, and no tick

The scheduler's clock is 1000 Hz. The board provides it
(`board_tick_start`): SysTick on the QEMU boards and the Teensy, RTC1 on
the nRF52 because SysTick stops there while the processor sleeps. Each
tick moves `sched_ticks`, wakes the timers that are due and ends a time
slice (`sched_tick_n`; a tick source that can be late reports how many
periods have passed and they are handled in one pass).

When no thread is ready, the idle thread (`_idle_main`) does not let the
tick wake the processor a thousand times a second for nothing. It asks
the board to stop the tick until the next timer is due
(`board_tick_stop_for`), sleeps in `wfi`, and afterwards asks how many
tick periods went by (`board_tick_resume`) and moves the clock by that.
Any interrupt ends the sleep early and the clock is right either way.
This is **tickless idle**; section 13 and [`power.md`](power.md) have the
rest.

### 6.4 Starting a program: spawn, rfork, exec

**`spawn(path, argv)`** (system call 517) is the native way: load the
program into a new block, give a new thread a kernel stack and the
caller's descriptors, `/fd` names, directory and namespace, and make it
ready. `init` starts the shell this way.

**`rfork(flags)`** (256) exists because Hamnix's shell starts every
command with `rfork` + `exec`. A real fork needs a copy of the caller's
memory at the same addresses, which cannot be had without an MMU. So
`rfork(RFPROC)` is **vfork**:

* the child is a new thread with its own descriptors and `/fd` names that
  runs **in the parent's block, on the parent's stack**;
* the parent is suspended until the child calls `exec` or `exit`;
* the kernel copies the parent's stack (from the system-call frame up)
  into the kernel heap before the child runs and puts it back when the
  parent resumes, so whatever the child did to the stack is undone. What
  it wrote to globals stays.

A child that keeps running shell code instead of calling `exec` (a
built-in inside a pipeline, an `ns { }` block) therefore runs as part of
the shell's memory while the shell waits.

`rfork` also carries the namespace flags: `RFNAMEG` gives the child a copy
of the namespace, `RFCNAMEG` an empty one; without `RFPROC` they change
the caller's own (section 9).

**`exec(path, argv, envp)`** (10) loads the new program into a *new*
block first, and only when that has succeeded switches the calling thread
over to it and frees the old block (a vfork child has none of its own to
free). On failure nothing has changed. The new program starts with every
register zero that is not used to pass something in, floating-point
registers included.

One rule exists only because of the combination of vfork and preemption.
Hamnix's shell binds a child's standard streams *after* `rfork` + `exec`,
relying on Hamnix's cooperative scheduler not to run the child first.
Here a child that came from `rfork` is **held after `exec`** until its
parent next yields, waits, sleeps, reads, forks again or writes to a pipe
(`proc_release_held`).

The hold is counted on the parent (`held_children`), and the parent's
release only looks when the count is not zero. So `exec` marks the child
done (`PF_VFDONE`, which lets the parent out of `rfork`), held (`PF_HELD`)
and counted in **one** critical section. Until 2026-12-04 these were two
sections, and a child preempted between them (a timer waking the display
thread was enough) could let a parent that was already ready, woken by
another child's end, leave `rfork` with the count still zero and go into
`waitpid`, which then released nothing; the child held itself a moment
later and both waited for ever. That was the pipeline hang: about one
`free | wc -l` in 4,000 typed at the shell, on every board, before and after
threads. Ctrl-C ended it, which is why it looked like "a command did not
come back" and not like a dead system.

### 6.5 Ending and waiting

A thread that ends (`thread_exit`) releases its files, `/fd` names and
process block at once and becomes a zombie that keeps only its table slot
and exit code. `waitpid` (12) returns the code and frees the slot;
`waitpid_jc` (299) is the shell's non-blocking form. A child whose parent
has ended is detached and collected by the **reaper thread**, which also
releases what a thread killed by a fault held (it could not do that
itself), and frees a zombie's kernel stack as soon as the thread is off
the processor, not when its parent gets round to collecting it: on the
Feather that stack is 3.5 KB of a 67 KB heap. The reaper waits at
priority 6; whoever gives it work raises it to 3 until it has walked the
thread table once with nothing new asked, so a dead process is released
and a fault is reported within a walk's time however busy the processes
are. Until 2026-12-11 it stayed at 6, and a process that was always ready
(a 9P server answering a stream of requests without a gap) kept it off
the processor: the dead process's memory stayed held and the report was
not printed until the stream stopped (`tests/9p/host_test.py` checks it:
the report 4 s into such a stream, the block gone from `/proc/blocks`).

### 6.6 Polling programs

Hamnix's shell and editor wait for a key by calling a non-blocking read
and `yield` in a loop, and the shell waits for its foreground job the
same way. Under a preemptive scheduler that would keep the processor busy
for ever. The kernel turns the `yield` that follows 16 empty polls in a
row into a wait: until console input arrives, a pipe is written, a
process ends, or 250 ms pass (`thread_poll_wait`; `kernel/syscall.ad`,
`SYS_YIELD`). The sources are unchanged. An idle shell therefore wakes the
processor four times a second.

### 6.7 Threads inside a process

Since 2026-12-03 a process may run several threads (`kernel/thr.ad`;
programs use `lib/thread.ad`). They share everything the process has: its
block of memory, its descriptors and `/fd` names, its directory, its
namespace (a `bind` by one is seen by all) and its note handler. Each has
its own registers, its own stack **inside the block**, its own kernel stack
and its own error string.

Plan 9 gets this from `rfork(RFPROC|RFMEM)`, whose child goes on running on
a private copy of the stack at the same addresses. Without an MMU that copy
cannot exist (section 6.4 is the same problem), so the call takes the new
thread's stack from the caller, as `pthread_create` does:

| Call | Nr | |
|--|--|--|
| `thr_create(entry, arg, stack, size)` | 522 | a new thread of the caller's process starts in `entry(arg)` on `[stack, stack+size)`, which must lie in the caller's block; returns its id |
| `thr_exit(code)` | 523 | ends the calling thread only |
| `thread_join(tid, &code)` | 513 | waits for another thread of the process and collects it (a detached one: only waits for its end) |
| `thr_detach(tid)` | 528 | nobody will join it: its slot is freed as soon as it ends |
| `semacquire(addr, block)`, `semrelease(addr, n)`, `tsemacquire(addr, ms)` | 524-526 | Plan 9's semaphores: a 32-bit word in the process's memory |
| `threadint(tid)` | 527 | that thread's system call gives up with `-EINTR` (Plan 9 libthread's `threadint`); `threadint(0)` drops an interrupt the caller has not used |

**The stack's guard.** When the stack starts on a multiple of 256 bytes,
its lowest 256 bytes become a no-access MPU region (region 6, which the
in-image test threads also use for their guards; region 15 on a core with
16 regions, above the regions of the process's pieces, section 5.2) while the thread runs. A
thread that runs off its stack faults there (reported as a stack overflow)
instead of writing over the heap below it; the context switch's room check
(section 5.5) uses the guard's top. A frame larger than the guard can step
over it, as with the kernel's 1 KB guards. The first thread keeps the
stack at the bottom of the block, whose guard is the block's edge.

**Semaphores, not a futex or rendezvous.** A semaphore is a word the
process owns; a waiter records the word's address in its own thread slot
and waits on one kernel queue, so the kernel keeps no table and allocates
nothing. Blocks of different processes never overlap, so the address alone
says whose semaphore it is. The read, test and write of the word happen
with kernel interrupts masked, which on one core makes them one step for
every thread. A counting semaphore is also a lock: `lib/thread.ad`'s
`QLock` is a count of the threads that hold or want the lock and a
semaphore for those that wait (a "benaphore"), so taking a free lock or
releasing one nobody waits for is one LDREX/STREX loop and no system call
(`hmicro_aadd`, `hmicro_cas` in `user/rt/crt.S`). Plan 9's older
`rendezvous` is a few lines on top of these for a program that wants it. A
release that nobody was waiting for wakes the threads that poll (`read_nb`
and `yield`, section 6.6), as a pipe write does: that is how netd's reader
thread hands frames to netd's polling main loop.

**How a process with threads ends.** `exit()` (system call 1, and a return
from `main`) ends the whole process, as in C; `thr_exit` ends one thread. A
fault in any thread, a note's default action, `kill` and Ctrl-C end the
process: every other thread is marked to end (`_proc_kill_rest`) with the
same code. Every thread that ends counts itself out of its process
(`ProcExt.nthr`); the last one releases what the process owns (its files,
its block, its children) and settles the exit code: the one `exit`, a
fault or a kill decided, else its own. The first thread's slot is the
process's record: when it ends before the others it stays a zombie with
`PF_PALIVE`, which its parent cannot collect until the last thread has
ended. Whoever collects the process also finishes and frees the slots of
its threads that a kill ended in their own code and of its last thread
(the reaper would, later), so a collected process leaves no rows in
`/proc/tasks`.

**Notes** are delivered to one thread of the process: its first while that
runs, else another. `stop` and `start` in `/proc/<pid>/ctl` apply to all of
them. `exec` is refused while the process has other threads (POSIX ends
them; refusing is the smaller surprise without an MMU). `rfork` works from
any thread: the vfork child runs on that thread's stack. A thread may not
be made by a vfork child before its `exec`.

**What `/proc` shows.** `/proc/tasks` lists every thread; a process's
other threads have the kind `thr` and their process's id in the PPID
column. `/proc/<pid>/threads` lists one process's threads (any of their
ids names it): id, state, kernel and own stack used, own stack's size, CPU
time. `getpid` returns the process, `gettid` the thread.

**What it costs.** A thread is a slot of the thread table (`THREAD_MAX`;
16 on the Feather, shared with processes and kernel threads), a kernel
stack (`KSTACK_DEFAULT`: 3.5 KB on the Feather), 80 bytes of kernel heap for
its error string, and its stack in the process's block. The thread table
grew by 24 bytes a slot (`pid`, `sem_addr`, `gsz`, `es`); `ProcExt` by 24
bytes a process. Measured (`thrtest bench`):

| | Feather, 64 MHz (real board) | QEMU M7, instruction clock (kernel tests) |
|--|--|--|
| a thread made and joined (its stack from the heap, its kernel stack filled) | 555 µs | 36,900 instructions (a 16 KB kernel stack to fill) |
| a semaphore round trip between two threads (two switches, four system calls) | 115 µs | 2,400 instructions |
| an uncontended `qlock` + `qunlock` (no system call) | 1.4 µs | 42 instructions |

The kernel with threads, the new 9P client and `/proc/9p`, against main
before them (53be6e4): the Feather (`-Oz`) 8,992 bytes more code and 8
bytes less static data (its room below `/bin` went from 50,344 to 41,352
bytes); the Teensy (`-O2`) 40,520 bytes more code and 272 more bytes of
static data; the QEMU M7 336 more bytes of static data. A 9P connection
costs 8 bytes of static data (P9C_MAX of them); its record (232 bytes;
528 since 2026-12-08, with the 256 bytes replies pass through) comes
from the kernel heap the first time its slot is used and stays, and its
tags (24 bytes each; 48 since 2026-12-08) come from the heap while it is
mounted. A first
version kept the records static, 2.4 KB on the Teensy, and the Teensy's
kernel heap, which is what DTCM leaves, was then too small for the kit
system's session.

### 6.8 Looking at a hang: Ctrl-\

Ctrl-\ (byte 0x1C) typed at the console makes the kernel print, from the
receive interrupt, whatever a hang is made of (`kernel/kdump.ad`): every
thread with its state (`R` ready, `X` running, `B` blocked, `Z` zombie),
priority, flags, held children and the queue it waits on, named by its
owner (`join 12`, `vf 12`, `hold 12`, `pipe 3 rd`, `reaper`, `poll`,
`sem`), the ready and timer queues, the pipes with their counts and
waiters, and the scheduler's last events (a ring of `SCHED_EV` entries:
128 on the QEMU boards, 64 on the Teensy, 32 on the Feather): `b` blocks
on a queue, `w` wakes a thread (the reason in the top byte), `s` switches
to one, `z` ends. It needs no program to run, so it works when the shell
does not answer. The pipeline hang above, as it showed:

```
 6 6 5 B 4 0x05 0x0080 1 join 528 hamsh
 528 528 6 B 4 0x05 0x000a 0 hold 528 wc
```

(the shell waits to collect `wc` with one held child counted; `wc` is held
and done, `PF_HELD | PF_VFDONE`, and waits for the shell.)
`tests/shell/pipestress.py` types pipelines and sends Ctrl-\ when one does
not finish; section 15.

## 7. System calls

A program calls `hmicro_syscall(nr, a0, ..., a5)` through a wrapper in
`user/rt/rt.ad`. The stub is two instructions, `svc #0` and a return
(`user/rt/crt.S`). With Adder's calling convention every argument is 64
bits wide: the number is in r0:r1 and `a0` in r2:r3, which the processor
pushes onto the caller's stack as part of the exception frame; `a1`...
are already on that stack just above it.

The call does **not** run inside the exception handler. `svc_handler`
(`arch/armv7m/switch.S`) records the caller's frame, moves the thread to
its kernel stack, makes it privileged and returns to thread mode in
`syscall_trampoline`, which calls `syscall_dispatch`
(`kernel/syscall.ad`). So a system call is ordinary preemptible kernel
code on its own stack and may block. When it is done the trampoline
executes `svc #1`, which only the kernel may do, and the handler returns
through the caller's original frame with the result written into its
r0:r1 slots.

`syscall_dispatch` reads only as many stack arguments as the call takes,
and every pointer from an unprivileged caller is checked against what the
MPU lets that caller touch before the kernel uses it
(`kernel/uaccess.ad`: `uok`, `ustr`): its own block, plus the flash
window for reading. Anything else is `-EFAULT`.

How many stack arguments a call takes is a table (`_stack_args_slow` in
`kernel/syscall.ad`), and a call the table does not name takes none: its
handler then reads zeros where the program passed values, and nothing
says so. Three arguments were lost that way until 2026-12-14: `brk`'s
flag, `hmicro_piece`'s third argument and, since the call was made,
`hmicro_seg`'s `reach`. `tests/check_syscall_args.py` (in `make test`'s
static checks) now reads the source and fails when, for any call, the
handler uses more arguments than the table fetches, a program passes more
than the table fetches, or the table fetches more than either; an
argument that programs pass and the handler ignores is printed as a note
(`mmap`'s offset, `munmap`'s length, `nslabel`'s fourth). The test also
runs it on a copy with `seg`'s entry taken out, which must fail.

**Numbering.** Calls that Hamnix also has carry Hamnix's native numbers
(below 256 its classic calls, from 256 its Plan 9-style ones); Hamnix
Micro's own start at 512. A number the kernel does not know returns
`-ENOSYS`. Results are zero or positive on success and a negative Linux
errno on failure, with an error string per thread (`errstr`, 265).

[`syscalls.md`](syscalls.md) has the table, the calling convention in
detail and the differences from Hamnix.

## 8. The file layer

`fs/hvfs.ad` is the file layer: descriptors, path lookup, and the glue to
each kind of file. It is new code; underneath it Hamnix's `tmpfs.ad`,
`fat.ad` and `vfs_mount.ad` run unmodified.

### 8.1 Servers

In Plan 9 terms a *server* is anything that provides a tree of files. The
kernel has these built in, each named with `#` and a letter:

| Name | Serves | Bound at | Code |
|--|--|--|--|
| `#t` | the RAM file system | `/` | `fs/tmpfs.ad` (Hamnix's) |
| `#c` | device files | `/dev` | `fs/devtree.ad`, `drivers/` |
| `#r` | the programs in the kernel image | `/bin` | the ROM table, read in place |
| `#p` | kernel state | `/proc` | `fs/procfs.ad` |
| `#d` | the caller's `/fd` names | `/fd` | `fs/hvfs.ad` |
| `#s` | posted 9P connections | `/srv` | `fs/srv.ad` |
| `#f` | a FAT32 volume | `/sd`, where a board has one | `fs/fat.ad` (Hamnix's) |
| `#M<n>` | the 9P server on connection n | wherever it was mounted | `fs/p9c.ad` |

"Bound at" is the boot namespace that `vfs_init` plants. A server can
also be named directly without any binding: `ls '#c'`.

### 8.2 From a path to a file

`vfs_open(path, mode)`:

1. makes the path absolute and canonical (`vfs_canon`);
2. looks it up in the **caller's namespace** (`_resolve`, section 9),
   which turns it into a server name such as `#t/tmp/note` or
   `#c/gpio/blue`. A path that no binding covers does not exist: there is
   no global root behind the namespace;
3. turns the server name into a key in Hamnix's backend table
   (`fs/vfs_mount.ad`), which says which server's code handles it;
4. calls that server's open and installs an entry in the system-wide
   open-file table (64 entries; 32 on the Feather), referenced from the
   process's descriptor table (16 descriptors per process).

One mutex (`fs_lock`) serialises everything that touches tmpfs or the
tables; device reads and writes and 9P requests run outside it because
they may block.

Programs see Hamnix's native interface: `open(path)` is read-only,
`open_write(path)` creates or truncates, a directory opened for reading
yields `NAME\n` lines, `stat` returns a 9P stat record.

### 8.3 The file systems

**tmpfs at `/`.** A fixed table of entries (1024; 32 on the Feather)
whose data lives in chunks from the kernel heap (4 KiB; 1 KiB on the
Feather), allocated as a file grows. This is the only writable file
system on a board without a card or a flash chip, and it is RAM:
everything in `/tmp`, `/etc` and `/home` is gone at reset (unless
`/n/flash/home` or the card's `/sd/home` is bound over `/home`, below), and competes with process starts for
the kernel heap (section 5.7).

**`/sd`.** The FAT32 volume of the card (`fs/fat.ad`), mounted by the
kernel before any process starts. Files and directories may have long
names, also new ones (`mkdir` took 8.3 names only until 2026-12-11); a
listing does not show a directory's `.` and `..` entries. An empty
directory is removed with `rmdir` (or `rm`), a directory and what it holds
with `rm -r` (2026-12-12; `rm -f` says nothing about a name that is not
there). There is no rename. A file that a program has open for reading is
not removed ("file is open", as in `/` and on the flash; 2026-12-24: it
was, and the reader then read the bytes of the next file made). **The card may be pulled out, put in and
changed while the system runs** (2026-12-12; it was read once, at boot):
`/sd` is a name from the boot on where the board has a socket, it answers
"no card in the socket" while the socket is empty, and a card put in is
mounted at the next use of a name on it. A file that was open on a card
that was pulled is dead: its reads and writes fail with an I/O error ("the
card was removed"), also when another card is in by then, so nothing
meant for one card is written to another; the console says `sd: the card
was removed` and `sd: a card was put in: /sd` ([`namespaces.md`](namespaces.md),
"The card comes and goes"). Pull a card only when nothing is writing to
it: FAT has no protection against a write cut in half. **What a read or a
write costs** (2026-12-24, emulator only): the driver keeps the FAT sector
it read last, one sector of file data for reads smaller than a sector, and
where in their cluster chains the four files used last were read or
written; whole sectors go to the caller's memory with one command for as
many as the cluster still has. Until then every read walked the file's
chain from its first cluster with one command to the card for each
cluster, and so did every write: 256 reads of 256 bytes 59 MB into a file
took 486,786 commands on the model of a 30 GB card
(`tests/kt_fatcard.ad`, `make test` step 5), now 143; 8 writes of 4 KB at
the end of that file 32,234, now 186. What is kept is only read from, and
only while nothing has been written to the card since (by anyone: the
block layer counts); a sector that is changed is read from the card first,
as before. 512 bytes more of kernel heap while a volume is mounted (2,448
in all).
A file cut off or removed is freed a FAT sector at a time (three commands
for 128 clusters that lie together; five a cluster until then: 10,074
commands for a 62 MB file on the model, now 122, and on the Teensy `rec`
lost the first 0.7 s of a recording while the file it wrote over was
freed). The directory entry is changed before the old clusters are freed,
so a power cut in between leaves clusters that belong to no file (a PC's
fsck gives them back), not an entry on clusters the next file would be
given too (the other way round until then: 600 of the 668 moments of a
file opened anew on the model). **A damaged card:** a cluster number from
the card that is no cluster of the volume (a 0 in a chain, a number past
the end, in a directory entry or the FAT) ends the chain for a read and is
never written at; a file with such a chain is not written to (`fat: the
file's cluster chain is broken`), and can be removed. Until then a write
to such a file could land in the FAT's own sectors. A boot sector that
describes no FAT32 volume (a cluster of 0 sectors or no power of two, no
FAT, FATs past the card, a root directory outside the volume, a FAT12 or
FAT16 volume) is refused with the reason in `/dev/kmesg`; every field was
believed until then.
A file written piece after piece is found where its entry was at the
piece before (a write of data moves no entry): 8 writes of 4 KB to the
641st file of a folder took 506 commands on the model, now 226. For the
`rec` question of 2026-12-23: a new file's first 4 KB costs 16 commands on
a card with 112 MB used when FSInfo's hint is right and 43 when it has
none (87 and 114 while a new cluster was filled with zeros), so the search
for a free cluster was not what the recorder waited for; on a card with
29 GB used and a hint at its start it is 7,047, and
`df` on a card whose FSInfo has no count reads the whole FAT once (7,600).
The whole sectors of a write go to the card with one command, from the
caller's memory, and a cluster given to a file is not filled with zeros
first (64 commands for a cluster of 32 KB, written over by the data right
after; a directory's cluster still is): what a file's clusters hold past
its size is whatever the card held, no read goes past the size, and a
write that begins past it puts zeros between. The 8 writes of 4 KB above
take 66 commands (106 for the 641st file of a folder), the file opened
anew 58.
A file opened for writing anew (`> file`) while a program has it open for
reading: the write goes through, and the reader is at the end of an empty
file from then on (2026-12-24: it read on in the clusters the file gave
back, the next file's bytes). A write the card has no room for takes
nothing and leaves the file as it was (clusters it had taken before it
found the card full stayed in the file's chain until then). `df` on a card
whose FSInfo sector has no free count counts the FAT in pieces of 16
sectors and lets go of the file system's lock between them (one count of
7,600 commands with the lock held until then). **A file written in small pieces** (2026-12-24, emulator only; on the
Teensy 2 MB written 4 KB at a time took 17 s where one large write takes
1.2): a piece that does not begin and end on sector boundaries is put
together with what its first sector holds and written with one command;
a new cluster is linked to the file with the same write that marks it
taken when both entries lie in one FAT sector; and the directory entry
(the size, the time) is not written at every write but when the file
takes a cluster, when a descriptor writing it is closed, before anything
is looked up or listed in any directory, when another file is written,
and at `halt`. 500 writes of 4 KB to a new file took 1,310 write commands
on the model, now 748; of 3,000 bytes 2,239, now 725. **What a power cut
loses by that:** of the one file being written, what was written since
its last cluster was taken (less than a cluster: 32 KB on a large card)
if nothing else was done on the card since: those bytes are on the card,
the entry's size ends before them. A file that was closed is whole.
**A file whose cluster chain ends before its size** (a fragment a PC's
fsck left in `LOST.DIR`, a write cut on another system): what is there
reads, to the same byte whatever the size of the reads, and the read after
it fails with an I/O error ("the file is damaged: it ends before its
size"); `/dev/kmesg` has a line with the file's first cluster, once. Until
then such a file ended early with nothing said, at a place that depended
on how it was read. The kernel heap while a volume is mounted is 7,056
bytes with the buffer the small pieces go through (4,608).
**Trying it on a board:**
`tests/sd/board_check.py`, copied to the card and run as `hamsh
/sd/board_check.py`, writes, reads back and compares files of many sizes,
appends, rewrites, moves, a deep folder and 240 small files in
`/sd/board-check`, removes it all, compares the free space and ends with
`board-check: ok` (`make test` runs it on the emulator's card:
`tests/sd/board_check_card.py`).
**The home directory lives here**
on a board without a flash file system (the Teensy 4.1): at boot the
kernel makes `/sd/home` if the card has none and binds it over `/home`, so
what is saved in `~` survives a restart; without a card `/home` is memory
and the kernel says so in one line at boot
([`namespaces.md`](namespaces.md), "The home directory").

**`/bin`.** Read-only, no RAM: a read copies from the ROM table in the
image. On the Feather a program started from `/bin` executes straight
from there.

**`/proc`.** Text files rendered by the kernel into a buffer when they
are opened, so a read is a snapshot: `version`, `uptime`, `tasks`,
`meminfo`, `stacks`, `mounts`, `realtime`, `power`, `console`, `svc/`.
Per process: `/proc/<pid>/ns` (its namespace), and the write-only
`note` and `ctl`. `self` stands for the reader.

**`/dev`.** `console`, `null`, `zero`, plus the driver tree. A driver
registers a path and up to two functions with `devtree_add`
(`fs/devtree.ad`): `rd(arg, buf, n, pos)` and `wr(arg, buf, n, pos)`.
They run in the context of the process that reads or writes, outside the
file-system lock, and may sleep. Directories exist because a file lies
below them. [`devices.md`](devices.md) lists the files and which board
has which. On the Feather `/dev/gpio/red`, `blue`, `button` and 21 header
pins are the chip's GPIO registers:

```
hamsh$ echo 1 > /dev/gpio/blue
hamsh$ cat /dev/gpio/blue
1
hamsh$ cat /dev/gpio/button
1
```

On the Feather there are also files for driving things, none of them run
on the chip yet: `/dev/gpioev/<pin>` (wait for a pin to change),
`/dev/pwm/0..2`, `/dev/servo/0..3`, `/dev/adc/<pin>`, `adc/battery`,
`/dev/spi/0/{ctl,data}`, `/dev/uart/1/{ctl,data}`, and on every board
`/dev/ticks` (milliseconds).  A peripheral claims the pins it drives, and
a pin's GPIO file refuses writes while it does.  [`devices.md`](devices.md),
"Robot files", has the formats and a walkthrough.

**`/sd`.** Hamnix's FAT32 code over a block device
(`kernel/block/blk.ad`). On the QEMU boards the device is a RAM disk the
emulator preloads; on the Teensy it is the SD card driver (on the board
2026-12-11: a 32 GB card as sold, read and written); the Feather has none.
The volume is the whole device, or the first FAT32 partition (type 0Bh or
0Ch) of an MBR partition table, which is how cards are sold; a GPT table,
exFAT (cards of 64 GB and more as sold) and FAT16 are not read, and the
kernel's log says which it found (`grep fat: /dev/kmesg`). Names are VFAT's: a long name (up to 255
characters) has long-name slots before its 8.3 entry, a name is found by
its long or its short name, ignoring the case of ASCII letters, and a name
in mixed case is kept with long-name slots. Names are UTF-8, as everywhere
in the system (since 2026-12-17, emulator only; a long name's characters
outside ASCII were read as one byte each, the low one of the UTF-16 unit,
and written as one unit a byte): a long name's UTF-16 is read into UTF-8
and written from it, a character beyond U+FFFF (an emoji) a surrogate
pair. A long name a PC wrote whose UTF-8 is more than 255 bytes (85 CJK
characters fill 255) is listed and opened by its 8.3 name. A short name's
bytes above 127 are code page 850's, as mtools writes them ("ÉTÉ.TXT" and,
with its case flags, "naïve.txt": 8.3 alone, no long name; a name typed
with é finds É there). A name the device makes with any character outside
ASCII always gets a long name, and its 8.3 alias has one `_` for each such
character (`CAF_CO~1.MP3`); a name that is not UTF-8 is refused there ("not
a name a file on the card can have"). Case is ignored in ASCII letters only:
`été.txt` and `Été.txt` are two files on the device (on a PC, one).
`tests/sd/utf8_card.py`: a card made by `mkfs.fat` and mtools in UTF-8 on
the PC, listed, opened and written by the device, read back by mtools and
`fsck.fat`. A name is looked for from the place of the
name found last in that folder, round to it (since 2026-12-17, emulator
only; four folders are remembered, all forgotten at any write to the
card): a folder's names looked up in their order, as `ls -l`, flick's
Files and Audiobooks and `mtpd` do, cost a sector or two each, where each
read half the folder's sectors on the average before (opening a folder of
504 entries in Files: 158 ms of the kit emulator's guest time, now 19). (Until 2026-12-04 a name longer than 8.3 was cut
to 8.3 on the way in, so `try_else_finally.py` opened, wrote, created over
or removed `try_else.py`, whose short name `TRY_ELSE.PY` it became; and a
file made on the device with a long name got only that cut 8.3 entry.)
Rename is not supported on the card.

**`/n/flash`.** norfs, a file system for NOR flash written for this
system (`fs/norfs.ad`, `fs/norvfs.ad`): a log of checksummed records
plus data sectors, safe against a power cut at any write, with wear
levelling. On the QEMU boards it is a region of RAM that keeps its
content across a reset (the retired Feather had a 2 MB chip behind its
QSPI driver; the Teensy's flash has no driver yet). The chip is never formatted
without the command `mkflashfs`. `/n/flash/home` is bound over `/home`
and `/n/flash/etc/hamsh.rc` runs when the shell starts.
[`flash.md`](flash.md) has the format, the commands, the PC tool
`tools/norfs.py` and what was tested where.

### 8.4 Pipes and `/fd` names

A pipe (`kernel/pipe.ad`) is a ring in the kernel heap (4 KiB; 1 KiB on
the Feather; 32 pipes, 16 until 2026-12-14; in the heap's external pool
where a board has one, section 5.3b) with reader and writer counts. A reader sees end
of file when no writer is left and the ring is empty; a writer gets
`-EPIPE` when no reader is left.

Hamnix's shell does not build pipelines from `pipe` and `dup`. Each
process has sixteen **names** `/fd/0` to `/fd/15`, and each name is bound
to the console, one end of a pipe, a file, or nothing (`fdbind`, 278). A
descriptor opened on `/fd/N` does not point at a file: every read and
write looks up what N is bound to *in the calling process at that
moment*. So a parent can redirect a child's standard streams after the
child exists, which is what the shell does. The bindings are copied to a
child with the pipe ends counted and dropped when a process ends; that is
what delivers end of file and `-EPIPE`. A process can bind only pipes and
files it holds itself. [`syscalls.md`](syscalls.md), "`/fd` names", has
the calls.

### 8.5 Redirections and here-documents in the shell

`cmd < F`, `cmd > F`, `cmd >> F`, `cmd 2> F` and `2>&1` work for programs,
built-in commands, each stage of a pipeline, background jobs and inside
`$( )`. The shell opens every file a command's redirections name **before
it starts the command**. If one cannot be opened it says why
(`hamsh: cannot open F for reading: ...`), the command is not started and
the statement's status is 1, in all of those places.

A **here-document** gives a command its input in the lines that follow it:

```
cat << EOF
hello $name, one and two make ${1 + 2}
EOF
```

* The body ends at a line that is the word alone. `$name` and `${ }` in it
  are expanded when the command runs, as in a `"string"`; one expanded
  line may be 1,023 bytes long.
* `<< 'EOF'` or `<< "EOF"`: the body is taken as it is.
* `<<- EOF`: leading tabs of the body's lines and of the end line are
  dropped (for indented scripts; a tab cannot be typed at the prompt,
  where it completes names).
* It works at the prompt (the `> ` prompt asks for lines until the end
  line), in `source`d scripts and `hamsh FILE`, for programs, built-in
  commands (`read v << X`), a stage of a pipeline, in loops and functions
  (expanded anew each time), with other redirections (`cat << EOF > F`),
  and more than one on a line (`cat << A ; cat << B`: the bodies follow
  in that order).
* How: the lexer takes the body out of the input as one string in the
  shell's string arena. When the command runs, the shell writes it to
  `/tmp/.hdPID.N` and makes that file the command's input; the file is
  removed when the statement has ended (for a background job: at a prompt
  once no job is left). Nothing is reserved for it: a here-document costs
  its length in the arena, and its length in `/` while the command runs.
* The end word starts with a letter, `_` or a quote, and `<<` in an
  assignment (`x = a << b`) is not a here-document (the language has no
  shift operator; that line is the parse error it was).
* Inside `$( )` too (2026-12-01): `x = $(tr a-z A-Z << EOF`, the body,
  `EOF`, then `)` on a line of its own. The `> ` prompt asks for lines
  while a here-document's end line or the `)` of a `$(` is missing, and
  the `)` that ends the `$( )` is looked for outside the bodies and outside
  quotes, so a body may hold `(`, `)` and quotes (`_hd_walk` in hamsh.ad;
  it was `<<` in what the line editor took for an assignment, then an
  unbalanced `$(`: "lexical error").
* Not there: at the prompt the whole
  statement with its bodies is one input line, at most `LINE_MAX` bytes
  (510 on the Feather; a script has no such limit), and a `{` or `}` in a
  body typed at the prompt is counted as a block's; without `/tmp`, or
  with `/` full, the command is not started (the error is that of a
  redirection from a file that cannot be opened).

### 8.6 The commands at the prompt

`help` prints the index. What a Unix user types first is either part of
the shell (no process is started, and nothing of it is in RAM until it
runs) or a program in `/bin` (its code runs from flash; a block of RAM
while it runs: [`shell-memory.md`](shell-memory.md), section 6).
`which NAME` says which.

* **Built into hamsh:** `cd pushd popd dirs pwd echo export unset alias
  unalias source read exit true false jobs fg bg wait kill bind mount
  unmount ns enter svc`, and since 2026-12-01 `history` (the lines Up
  brings back, numbered), `env` (the exported variables, as a program
  gets them; `env CMD` is not there: `export` sets a variable), `which`,
  `printf FORMAT ARGS` (`%s %c %d %i %u %x %X %o %%`, a width, `-` and `0`;
  `\n \t \r \a \e \\ \NNN`; the format again while arguments are left;
  one write, as `echo`, for a device file), `clear`, `basename PATH
  [SUFFIX]`, `dirname PATH`, and `mount` alone, which lists this process's
  namespace (`/proc/self/ns`). `kill %N` (or a job's pid) waits, half a
  second at most, for the job to end, so that its `Done` line comes at the
  next prompt (since 2026-12-05; it came there or one prompt later).
  Since 2026-12-15 (section 8.6e): `true` and `false` also as a pipeline's
  stage, `. FILE` (as `source`), `type` (as `which`), `echo -n`, `kill`
  with a signal and several processes, `%%` and `%+` (the current job).
* **`df`** (`df [-a] [-k | -h]`, since 2026-12-16): each file system's size,
  what is used and what is free, in 1K blocks or with a unit (`-h`:
  `3.6M`, `46K`), and the use in percent, from `/proc/mounts`
  ([`syscalls.md`](syscalls.md)); `-` where a file system cannot tell
  (`/bin`, `/dev`, `/fd`, `/proc`, `/srv`, a 9P mount). The memory file
  system's size is what its files hold and what the memory they come from
  could still give them, so it moves with what the programs take. Since
  2026-12-17 `/proc/mounts` is the reading process's namespace, a line
  for each bind and mount in the order they were made, so `df` shows `/srv`
  and every 9P mount (`/srv/ex  9p  -  -  -  -  /n/ex`); a bind of a part
  of a server (`#f/home` at `/home`, `bind /tmp/x /y`) is on a file system
  that has its own line and is left out, as GNU `df` leaves bind mounts
  out, unless `-a`. Until then it was a fixed list of the boot's file
  systems (eight lines at most: no 9P mount, no `/srv`, no bind). Before
  2026-12-16, `df` listed the mount table without sizes. Emulator only.
* **Programs:** `cat cp cut date df echo free grep head kill ls mkdir mv od
  ps rm seq sort tail tee touch tr uniq vi wc` (from Hamnix; `rm -r` and
  `rm -f` since 2026-12-12: one listing buffer of 1 KB for a whole tree, no
  recursion), `rmdir` (2026-12-12), `chmod` (2026-12-12, section 8.9), `hget` and
  `httpd` (where there is a network: a web page or file fetched over http,
  or https since 2026-12-13 (TLS 1.3, [`net.md`](net.md) 2c), a directory
  served read-only; with them the ssh server takes `scp` and
  `sftp` from a PC: [`net.md`](net.md) 2b), `sleep
  setdate halt suspend idlestat mkflashfs exportfs help`, `mkhmfs` and `fsck`
  (2026-12-13: the card's power-safe `/n/card`, [`fs.md`](fs.md)) (`date` shows and
  sets the clock in the zone, `sntp` sets it from a server, `ls -l` shows
  dates: section 8.8), and since
  2026-12-01 `uptime` (`12:00:05 UTC up 1 day, 21:42, 3 processes, idle
  97.4%`: the clock when it is set, the processes now running and the share
  of the time the processor was idle, from `/proc/uptime`; there is no load
  average to print), `uname [-srma]` (from `/proc/version`; `-m` is the
  board) and `cmp [-s] A B` (the first byte that differs, POSIX's output).

`ls` leaves out names that start with a dot (`.hamsh_history` in `~`)
unless `-a` (or `-A`) is given, as on Unix (since 2026-12-12; until then
it hid no names). A name given on the command line is always listed. The
shell's `*` is not changed by this: it matches such names as before.
flick's Files leaves them out too, and has no switch to show them.

`ls`, `cp` and `mv` tell a directory from a file by its stat record (since
2026-12-04; before, they opened the path and read it, so `ls FILE` printed
the file and `cp -r` of a `/tmp` directory wrote its listing to a file).
`ls [-l] PATH...` lists a file as its name (with `-l` its one long line) and
a directory by its entries; with several paths the files come first, then
each directory under a `PATH:` line, as POSIX's `ls` does; a missing path is
`ls: PATH: no such file or directory`, status 1. `cp FILE DIR` and `mv FILE
DIR` put the file inside the directory; `cp DIR X` without `-r` and `mv DIR
X` are refused (`mv` does not move directories); a file copied or moved onto
itself is refused rather than emptied.

Their cost in the Feather's flash, measured as the end of the image
(which must stay below 0xAD000): the seven built-ins, `mount` alone and
the here-document in `$( )` 4.4 KB of shell code (`printf` 1.6 KB, `which`
1 KB, `history` 0.4 KB, `basename` and `dirname` 0.6 KB together, `env`
and `clear` 0.3 KB), `help`'s new lines 0.3 KB, `uptime` 3.0 KB, `uname`
1.6 KB, `cmp` 2.0 KB; 11.4 KB in all, 20.6 KB left. The shell's static
data went down by 96 bytes (the list of verbs Tab offers is read from
flash now, not copied into RAM); each program's block is 2.5 KB while it
runs (stack used in the Renode session: `uptime` 680, `uname` 608, `cmp`
880 bytes of 2,048).

Looked at and left out, with the reason:

| Command | Why not |
|--|--|
| `whoami`, `id` | one user, uid 1, and no names (`setuid` alone prints the uid; the kernel refuses a change: "there is one user") |
| `dmesg` | the kernel keeps no log: its messages go to the console as they happen; a ring for them would be kernel RAM taken for good |
| `test`, `[` | the shell's `if` takes expressions (`if n == 42 { }`, `if $(cat /dev/gpio/26) == "0"`); `[` starts a list in its language |
| `xargs` | `for w in $(cmd) { ... }` (a command result gives its lines) does it in the shell, without a process per batch |
| `find`, `du` | a walk of the tree with a table of names per level: 2-3 KB each of the 20 KB left; `ls -l` gives sizes, `df` the totals |
| `diff` | a line diff needs both files in RAM and a table between them; `cmp` answers "are they the same, and where not" |
| `xxd`, `hexdump` | `od` prints hex bytes, 16 a line |
| `yes` | writes until the reader of its pipe has gone; seldom wanted here, and `for i in range(N) { echo y }` does it in the shell |
| `top` | a screen that redraws: `ps` and `uptime` give the snapshot, `idlestat N` the idle share over N seconds |
| `env NAME=V CMD` | `NAME=V CMD` (the environment of one command, since 2026-12-04), or `ns { }` for a namespace of its own |

### 8.6a A shell inside a shell

`hamsh` typed at a prompt (or `newshell USER`) starts a nested shell, as
`sh` inside `sh` does on Unix (David, 2026-12-09). What it is:

* **A prompt and nothing else.** The bring-up marks (`[hamsh:_start hit]`,
  `[hamsh:stage-NN] ...`), the banner and `[hamsh] M16.35 shell ready`
  are the first shell's of a session: the one init starts (its marks say
  how far a boot came) and the one flick's terminal starts. The first
  shell of an ssh login or a cpu session is a *login shell* (since
  2026-12-11; ssh and cpu start it under the name `-hamsh`, as Unix
  starts one): it prints the prompt and nothing before it, no banner, no
  `shell ready` line, no marks; there is no greeting. A
  shell knows it is nested by `SHLVL` in its environment: every shell
  gives its children the variable, one higher than its own (1 in the first).
  A nested shell does not throw away what is typed before its first read
  (the first shell does, against line noise at boot): a line typed right
  behind `hamsh` and Enter is the new shell's.
* **The parent's environment**, as every program has it (`export V=x`, the
  variables the shell set). Until 2026-12-09 a shell took only `PATH` and
  `HOME`, its own, whatever it was given; `hamsh FILE` and `hamsh -c` see
  the environment too now. The language's variables (`x = 5`) are the
  shell's own and are not handed on.
* **A copy of the namespace**, as every command gets (section 9): a `bind`
  or `mount` in the nested shell is gone with it and was never the
  parent's. This is the rule, decided (David, 2026-12-11): a nested
  shell's namespace stays a copy. Plan 9's `rc` started from `rc` shares its parent's namespace
  unless told `rfork n`; here every command is started with a copy, and a
  shell is no exception. To change the first shell's namespace, do it
  there (or `source` a file).
* **The window** (`/dev/wctl`) is the parent's at the start; a size
  written there in the nested shell is its own. Raw mode (`/dev/consctl`)
  is asked for again at its start and not given back at its end: the
  parent's terminal is as it was.
* **Ctrl-C** goes to what is in front: the program the innermost shell
  runs, that shell's own loop (`KeyboardInterrupt`), or its line editor.
  The shells above wait and are not touched. (A shell is started like any
  program, in a group that is given the terminal; a nested shell takes a
  group of its own and names no foreground group while it reads a line.)
  Background jobs belong to the shell that started them.
* **`exit N`, or Ctrl-D on an empty line**, ends it; the parent's `$status`
  is N, or the last command's. The same ends the login shell of an ssh or
  a cpu session, and the session with it (David, 2026-12-11): `ssh` and
  `hmcpu.py` on the PC end with that status, as they do after `exit N`.
  The boot console's shell and the shell of flick's terminal ignore
  Ctrl-D, as before: nothing is behind them (init starts no second shell
  on the console, and a terminal whose shell has ended shows "hamsh has
  ended, swipe down to close"), so a key hit by accident would take
  the only prompt away.
* **History**: the history file has every line typed at the parent
  (section 8.6c), so Up recalls the parent's lines in the nested shell;
  the nested shell adds its lines to the file as they are entered, and
  when it has ended the parent takes the file for its own history (since
  2026-12-11): Up at the parent recalls what was typed in the nested
  shell.
* **Memory** sets the depth: a shell is a process with its own block.
  On the QEMU boards (1280 KB a shell) five shells in all; one too many
  is refused with `exec: OUT OF MEMORY (ENOMEM) loading /bin/hamsh - the
  machine is out of usable RAM; the binary is fine`. With the Teensy's
  memory and 7 MB of PSRAM (the emulated image of `make test-teensy`; 448
  KB a shell) seventeen, and then `hamsh: out of memory: no new process
  (rfork: out of process slots or memory)`: the 32 threads and processes
  of the system are in use (without PSRAM: not measured). The shell that
  asked goes on in every case.

`tests/shell/subshell_test.py` checks each of these at the serial console
(`make test`, `test-m4`, and on the Teensy's image in `test-teensy`); the
kit system's session does it in flick's terminal, the network tests in a
cpu session and, on the Teensy's image, in an ssh session from the PC's
OpenSSH.

### 8.6b A long line at the prompt

**What a key sends** (2026-12-16, emulator only). The line editor sends
the terminal only what a key changed: a character typed at the end is that
character; Backspace there is BS and "clear to the end of the row"; a
character put in (or taken out) in the middle is the text from there to
the end, the clearing if the line got shorter, and the cursor moved back
(`ESC [ n D`, or BS for one column); Left, Right, Home and End are a
cursor move. It remembers for that where the terminal's cursor is and how
much of the line is painted. The first key of a line still paints it from
a CR with the prompt: a PC port left in its default mode echoes what the
device prints, and the console knows that echo by the CR LF it makes of
the CR (section 12, "the echo of the other end"); an echo of single
characters has no such mark, and it came back as typed keys, which the
editor echoed again (seen in the test with the UART's host echoing).
History (Up, Down) sends only where the line it brings back differs from
the one shown (since 2026-12-17, emulator only): the text from the first
byte that differs to the end, and the clearing when the new line is
shorter; Up between two lines of 1,000 characters that differ in their
last 30 costs 34 bytes (1,011 before; 1,172 and 34 in rows of 39), Down
from such a line to the empty one 8 (11). Up or Down at an empty line is
its first key and paints from a CR with the prompt, as above. Tab,
Ctrl-L, Ctrl-R and a heartbeat line still paint the whole line, as
before. Until then every key
painted the whole line again (CR, the prompt, the text, "clear to the
end", CR, forward to the cursor): a line of 1,000 characters typed or
pasted at the QEMU board's console cost 518,403 bytes, now 1,011; in rows
of 39 (below) 596,778, now 1,166; a character put in at the start of that
line 1,002 bytes, a cursor key 1 to 10 (`tests/shell/linewrap_check.py`
measures each). What another program prints while a line is being typed
(a job in the background) is no longer painted over by the next key: the
line is where it was, as in bash; Ctrl-L paints it again.

The editor painted the whole line after every key:
CR, the prompt, the text, "clear to the end of the row". That is right
while the line fits in one row of the terminal; beyond it the text wraps,
CR goes to the start of the last row, and the line is painted again from
there: a new row for every key. So where the terminal's width is known the
editor wraps a long line itself, in rows of one character less than the
width (the last column is never written, so it does not matter how the
terminal wraps), and repaints all the rows in place; the cursor keys,
Home, End, the history and Ctrl-C work across the rows (2026-12-11). The
width is:

* `$COLUMNS` (20 to 255) when it is set: flick's terminal starts its shell
  with `COLUMNS=53`; at a PC terminal, `export COLUMNS=100`.
* else, for the console's shell on a board whose console is its panel
  (the Teensy kit: `SH_PANEL_COLUMNS` in `boards/teensy41/shell.ad`, and
  `/dev/screen/ctl` is there): the panel's width, which `/dev/wctl`
  answers (80 on the kit). A PC terminal on the same console gets the same
  rows of 79.
* else not known (the QEMU boards, whose console is a PC terminal of any
  width, though they emulate a panel; a shell over ssh or cpu): the
  one-row editor, and a line that reaches the terminal's right edge goes
  on as the terminal wraps it (until 2026-12-16 it was painted on a new
  row for every key) while keys that move back over a row's start may not
  find it, until `export COLUMNS=...` says the width. (Not guessed as 80 there: the
  recorded sessions of the tests type lines longer than that at the QEMU
  boards and compare what comes back.)

**The keys** (`help keys` on the device): Left, Right, Home, End, Up, Down,
Delete, Backspace; Ctrl-A, Ctrl-E, Ctrl-K, Ctrl-U, Ctrl-W, Ctrl-L, Ctrl-R
(Ctrl-G leaves the search), Ctrl-C, Tab; and since 2026-12-15 Ctrl-B and
Ctrl-F (left, right), Ctrl-P and Ctrl-N (history), Ctrl-D (deletes under
the cursor; on an empty line it ends a nested or login shell as before),
Ctrl-Left and Ctrl-Right or Alt-B and Alt-F (a word), Alt-D and
Alt-Backspace (delete a word). A key with a modifier, `ESC [ 1 ; 5 D`,
ended at the `;` until then and "5D" was typed into the line. Not there:
Ctrl-T, Ctrl-Y (nothing is kept of what was cut), `!!`.

**UTF-8** (2026-12-15): the cursor is placed by characters, and Left,
Right, Backspace and Delete take a whole character (it stood by bytes: a
column too far right for every `é` before it, and Backspace took half a
character). East Asian wide characters (CJK, kana, Hangul, fullwidth
forms, the emoji blocks) are counted two columns, as a PC's terminal draws
them, every other one column (2026-12-17; they were one, and the cursor
stood a column left for each before it); in a line of several rows one
that does not fit in a row's last column begins the next row, as a
terminal puts it. The width is `utf8_width` in `lib/utf8.ad`: 20 ranges,
compared with Python's `unicodedata` by `tests/utf8` (all of CJK, kana,
Hangul and the fullwidth forms; Tangut and other historic scripts, and the
scattered pictographs below U+2E80 such as a watch, are left out, and some
narrow symbols of the emoji blocks are taken wide: 429 of 114,913 wide
characters taken otherwise than Python's Unicode 15.1). Combining marks
are not known (one column each). Flick's terminal draws a wide character
in two cells, a box and a blank, the same way; the panel's console draws
nothing outside ASCII.

**Every key paints the whole line again.** That is simple and what every
test of the tree reads; it also means n keys cost n*n/2 bytes: a pasted
line of 200 characters is 20 KB to the terminal (two seconds at 115200
baud), one of 1000 half a megabyte. A burst painted once (tried on
2026-12-15) makes what the terminal receives depend on how fast the keys
came, and the tests that compare a session's bytes with another run's
(`tests/usb/usb_test.py`: a host that echoes everything back) then fail
by chance; it was taken out again. Left as it was.

**Tab** completes a command (first word), a path, an option of some
commands, `$NAME` of the environment; a name with a blank or a quote in
it is completed with backslashes (2026-12-15; `sp ace` became two words).

The reverse history search (Ctrl-R) paints its line the same way, in rows
(2026-12-12; it was one row, and a match longer than the terminal was
painted again a row lower for every key).
`tests/shell/linewrap_check.py` types long lines at a 40-column terminal of
its own and looks at its screen after every key; the kit sessions check
flick's terminal and the panel's console.

### 8.6c The history file

Up, Down and Ctrl-R recall the last 48 lines (fewer when they are long:
the ring is `HIST_BYTES` of `boards/<board>/shell.ad`, 4 KB on the
Teensy), and `history` lists them. They are kept in `~/.hamsh_history`,
one line a command, which a shell reads when it starts.

**Each line is added to the file when it is entered** (since 2026-12-12;
David: "when interactive, save after every command"), before the command
runs: a board is switched off, not shut down, and until then the file was
written only when a shell ended, so the Teensy kit kept no history at
all. With a card in the socket `~` is `/sd/home` (section 8.3), and what
was typed is there at the next boot.

* **One line, one write, at the file's end.** The file is opened for
  appending (`open_mode` with 128, [`syscalls.md`](syscalls.md)): the
  kernel puts each such write at the end the file has at that moment, so
  two shells with one home (the console's and flick's terminal's, an ssh
  session's) add whole lines one after the other. On the card that costs
  one sector of data and the directory entry for a command, not the whole
  file. (FAT took the end from the moment of the open until 2026-12-12:
  two programs appending to one file on the card with `>>` wrote over each
  other's lines.)
* **Only a shell on a terminal writes history**: not a script
  (`hamsh FILE`, `source`), not `hamsh -c`, not an ssh command (`ssh
  host 'ls'`), and, since 2026-12-12, not a shell whose commands come
  through a pipe or from a file (`cat cmds | hamsh`, `hamsh < file`,
  `ssh -T host < cmds`): section 8.6d.
* **A repeat of the line just before is kept once**, an empty line not at
  all, as in the ring.
* **The file is cut, not rewritten at every line.** A shell that finds
  more than 96 lines in it (or twice the ring's bytes) when it starts, or
  whose own lines take it past that, reads it and writes back the newest
  48 lines (at most the ring's bytes) with one write. So the card sees one
  rewrite of at most 4 KB in about 48 commands. A line another shell adds
  in the moment between a cut's read and its write is lost from the file
  (that shell still has it); no line is ever cut in two.
* **Nothing is written when a shell ends.** A home that cannot be written
  (a full card, a card pulled out) is no error: the lines stay in the
  ring.
* On a flash file system ([`flash.md`](flash.md)) a file has one writer at
  a time: a line entered in one shell at the very moment another shell
  writes its own is not added to the file.

`ls -a ~` shows the file (`ls` alone leaves out names that start with a
dot, since 2026-12-12). `tests/sd/history_card.py`
(`make test`, 11e) types lines, stops the emulator where it stands and
reads the card on the PC and in a new emulator; it also runs three shells
fed by pipes beside the console's (their lines run and are not kept), two
programs appending to one file on the card, and the cut, on the card and
in a memory home. Two shells on terminals with one file are the console's
and an ssh login's in `tests/9p/net9p_test.py`.

### 8.6d A shell that is not on a terminal

A shell is interactive only on a terminal (David, 2026-12-12; until then
every shell without a script to run went through the line editor). With
its input from a pipe or a file,

```
hamsh$ cat cmds | hamsh
hamsh$ hamsh < cmds
pc$ ssh -T hamnix@device < cmds
```

it runs the lines as a script's: no banner, no prompt, no echo of what it
reads, no "Done" lines for jobs, no history, and it ends at the end of the
input with the last command's status (or at `exit N`). It still reads
line by line and runs each command when its line has come, as `sh` does,
so a program can feed it and read the answers. An indented block (`for x
in y:` and lines under it) has no line that ends it; it runs when the next
line that starts at the left margin has come, or the input ends, and empty
lines inside it belong to it as in a script (at a prompt an empty line
ends the block). A line opens such a block when it ends with a colon and starts with a
compound statement's keyword (`if`, `elif`, `else`, `for`, `while`, `def`,
`class`, `try`, `except`, `finally`, `with`) or a command that takes a block
(`ns`, `enter`, `spawn`); any other command whose last word ends with a
colon, `echo Note:`, runs at once (2026-12-12; until then it waited for a
block behind the `> ` prompt). `/etc/hamsh.rc` is still run first, as by every shell
that was given no script.

How a shell knows, since flick's terminal and an ssh login feed their
shells through pipes exactly as `cat cmds |` does (the kind of descriptor
0 cannot tell): input from the console is a terminal; a login shell (ssh
with a terminal, cpu) is on one; and every shell on a terminal puts
`HAMSH_TTY` in its children's environment, naming its own descriptor 0
(`KIND.ARG` as `/proc/N/fd` has it). A shell started with that variable
is on the terminal if its descriptor 0 is that very one (`hamsh` typed at
a prompt) and not if it is anything else (a pipe from `cat`, a file). A
program that starts a session's first shell gives it no `HAMSH_TTY` and
no `SHLVL` (init, flick's terminal): that shell is on a terminal, unless
its input is a regular file. `HAMSH_TTY=none` says the session has no
terminal: ssh sets it for a shell asked for without one (`ssh -T`).

### 8.6e What a command line can count on

The rules every program in `/bin` and the shell keep, as a Linux user
expects them (the QA pass of 2026-12-15; `tests/shell/cli_cases.txt` has a
case for each, typed at the prompt by `tests/shell/cli_check.py` in `make
test` and `make test-m4`, section 8c). Emulator only.

* **An argument may be as long as the line.** The kernel takes arguments
  and environment of 4 KB together (`PROC_ARG_MAX`); one argument may be
  all of it. Until 2026-12-15 an argument of 256 bytes or more was refused
  as a bad address (the kernel's check for a path was used for it) and the
  command ended with status 127 and not a word: `sms N 'a text of 342
  characters'` did nothing. More than the 4 KB is `/bin/NAME: argument list
  too long (not run)` and status 126, and any other refusal of the kernel
  to start a program that is there is said with the kernel's reason and
  126 (127 is "command not found" and nothing else).

* **A program whose output nobody reads any more is ended.** A write to
  standard output or standard error that finds the pipe without a reader
  posts the note `sys: write on closed pipe` to the writer (Plan 9's;
  Unix's SIGPIPE): the program ends with status 141 unless it has a note
  handler that goes on. `seq 1 100000 | head -1`, `cat /dev/zero | od |
  head -2` end at once whether the program looks at what `write` answers
  or not (`od` did not, and that line never came back). Only descriptors
  1 and 2: a write through any other descriptor to a pipe nobody reads
  returns the error as before (a server and its client's pipe). The
  pipeline's status is its last command's, as before.

* **Every program answers `--help`** with its usage on standard output
  and status 0, and `-h` too where it has no `-h` of its own (`ls -h` is
  sizes with a unit, `grep -h` no file names, `free -h` units). `help
  PROGRAM` is the same. Before, 23 of the 67 programs printed a usage (to
  standard error, status 1 or 2) and the others took `--help` for a file
  (`cat`, `rm`), ran as if nothing had been said (`ls`, `df`, `ps`),
  made a directory named `--help` (`mkdir`), waited for input (`wc`,
  `od`) or did their work: `halt --help` halted. Not `echo` (it prints
  its arguments, as bash's), the test programs `hello`, `crel` and
  `regprobe`, and `adderc`, whose usage comes with status 2 (its source
  is the Adder tree's).
* **Options are read as getopt reads them** (`lib/cli.ad`, `cli_opt`):
  `-la` is `-l -a`, `-n 5` is `-n5`, `--` ends the options, `-` alone is
  standard input. An option a program does not have is an error: `ls:
  unknown option -z`, the usage line, status 2 (`ls`, `wc`, `od`, `ps`,
  `free` and `df` ignored what they did not know; `sort` and `uniq` said
  "unknown flag"). A usage error says what is missing, prints the usage
  and is status 2 in every program (it was 1 in some).
* **Messages** are `prog: text`, in lower case, one line, on standard
  error, and a file that cannot be used is named with the kernel's
  reason: `wc: cannot open nofile: file does not exist`, `cp: cannot
  create /nodir/x: directory does not exist`, `rm: cannot remove x:
  permission denied`, `cat: d: is a directory` (`wc`, `head`, `tail`,
  `uniq`, `od` and `cut` said "cannot open file", `cp`, `mv`, `rm`,
  `mkdir` and `touch` gave no reason).
* **A line is one write** (`lib/cli.ad`: `out_s`, `out_u`, `out_nl`
  collect a line in 256 bytes and write it at its end; a longer line goes
  out in pieces). Two programs printing at once, two stages of a pipeline
  on one terminal or a job in the background, no longer mix the pieces of
  their lines: `ls -l` wrote a line in nine writes and every digit of a
  size by itself, an error message was three or four writes. Audited and
  changed: `cat -n`, `ls`, `cp`, `mv`, `rm`, `mkdir`, `touch`, `tee`,
  `od`, `seq`, `echo`, `head`, `tail`, `wc`, `uniq`, `grep`, `sort`, `tr`,
  `cut`, `ps`, `free`, the shell's messages for its built-in commands.
  Left as they were: `date`, `df`, `uptime`, `uname`, `cmp`, `chmod`,
  `rmdir` and the network and system programs of `user/progs`, most of
  whose lines are one write already; their error messages of several
  writes are not.
* **Exit statuses**: 0 done; 1 it failed (a file that is not there);
  2 wrong usage; `grep` 0 a line was selected, 1 none, 2 an error; `cmp`
  0 the same, 1 different, 2 an error; 126 a program that is there cannot
  be run; 127 command not found; 130 ended by Ctrl-C; 137 killed; 141
  nobody read its output; 143 `kill -TERM`. `help status` says this on
  the device.
* **What the programs gained** on the way, because a Linux user types
  it: `cat -n`, `-` and `--`; `ls` sorted (the names came in the
  directory's order; `ls -U` still shows that, and with it the order of a
  union directory's members), `ls -d` (`ls -d DIR` and `ls -ld DIR` printed
  nothing), `-r`, `-h`; `cp SRC... DIR` and `mv SRC... DIR` (`cp a b dir`
  copied a onto b and said nothing), `cp -R`; `mv` of a directory where
  the kernel has a rename (files in memory, the flash file system:
  nothing is copied); `mkdir -p` (it made a directory named `-p`);
  `touch` leaves a file that is there as it is (it emptied it: it opened
  it as `>` does); `head` and `tail` `-n N`, `-c N`, several files under
  `==> NAME <==` lines, `tail -n +N`, `tail -f`; `wc` refuses a
  directory; `grep -q -l -s -h`, a directory refused with status 2;
  `uniq` with lines of up to 64 KB (it cut a line at 1023 bytes, so two
  long lines that began alike became one); `od -c` (and `-A n -t x1`,
  which is what it prints); `tee -a` and several files (`tee -a f` wrote
  a file named `-a`); `seq FIRST STEP LAST`, negative numbers, `-s`, `-w`
  (`seq 1 2 7` printed 1 2); `sort` is a merge sort (8 bytes a line more;
  the insertion sort it was needed n*n/2 compares for an input in the
  wrong order: `sort -rn` of 20,000 sorted numbers did not come back in
  two minutes); `echo -n`; `ps` prints the table alone and
  takes `aux`, `-ef` (every process is always shown); `free` has a `used`
  column, `-m` and `-h`; `kill -TERM|-INT|-HUP|-KILL|-0 PID|%JOB...`,
  `kill -l`, and `kill 99999` says `no such process`; `wait PID` for
  what is no child says so with status 127 (the status was -10); `true`
  and `false` as a pipeline's stage; `. FILE`; `date` without a clock
  says `the clock is not set (date -s sets it)`.
* **`help TOPIC`**: `sh` (what is different for a sh user), `python`
  (for a Python user), `keys`, `jobs`, `status`: texts of 10 to 18
  lines, 52 columns wide for flick's terminal, kept in `/bin/help` (3.2
  KB of flash on the Teensy for the five); any other word is that program's `--help`.
  There are no manual pages and the handbook is not on the device.
* **What it costs**, measured on the Teensy 4.1 build: 60 KB of flash for
  the 67 programs together (the image 2,621,284 -> 2,681,316 bytes): the
  shell 6.9 KB, `help` 3.2, the rewritten tools 1 to 3.3 KB each (`tail`
  3.3, `uniq` 3.1, `head` 2.6, `od` 2.4, `cat` 2.3), a program that only
  gained `--help` 0.2 to 0.3 KB. A program that uses `lib/cli.ad` has 0.35
  KB of static data for the line and the message, 0.2 KB more with the
  directory check (`cat` 144 -> 880 bytes, with its read buffer no longer
  on the stack).

* **A background shell leaves the terminal alone, and `wait` can be
  interrupted.** `hamsh -c '...' &` (the way to run a block in the
  background) took the terminal for its own group when its engine
  started, as the shell in front does: Ctrl-C then went to the job. The
  shell that starts a job now says so in the job's environment
  (`HAMSH_BG=1`, handed down to every shell below it); such a shell hands
  the terminal to nobody and keeps the programs it runs in its own group,
  so `fg` and Ctrl-C reach all of them. Ctrl-C at a `wait` ends the
  waiting with status 130 and the job goes on (it printed `^C` and the
  prompt stayed away until the job ended).
* **A command with arguments is a condition** of `if`, `elif` and `while`
  (`if grep -q x f { }`, `while not cat /sd/ready 2> /dev/null { }`:
  [`hamsh-python.md`](hamsh-python.md) 4a); it was `SyntaxError: expected
  ':'`.

**What hamsh does differently from sh, on purpose.** The command line is
sh's; the language around it is Python's. One table (`help sh` on the
device has its short form):

| a sh user types | hamsh | why |
|--|--|--|
| `x=5`, `x="a b"` | the same; `x = 5` with blanks too | an assignment is Python's; the value of `x="a $n"` is the text as written (`$` is expanded in a command line only) |
| `V=x cmd` | the same | the environment of one command |
| `export V=x`, `unset V` | the same | |
| `$x`, `${x}`, `"$x"` | the same; a variable of the language first, then the environment; a name that is neither is empty | `${x}` is `$x` since 2026-12-15 (it was the expression `x`: a NameError for `${HOME}`) |
| `${x:-w}`, `${x:+w}`, `${x:=w}` | the same | |
| `${#x}`, `${x%.c}`, `${x/a/b}`, `$((1+2))` | not there: `${len(x)}`, `${x.removesuffix(".c")}`, `${x.replace("a","b")}`, `${1 + 2}` | `${ }` holds an expression of the language |
| `$x` with blanks in it is several words; `$x` with `*` is globbed | **one word, never split, never globbed**; a list gives a word an item | no quoting accidents; `for f in $(ls)` goes over the lines |
| `$?` | `$status`; `$?` too, inside `"..."` since 2026-12-15 | |
| `$1`, `$@`, `$#`, `$0`, `shift` | `sys.argv` | a script is a Python program |
| `` `cmd` `` | `$(cmd)` | a backquote is plain text |
| `'...'` | the same | |
| `"..."` | `$x`, `${ }` are expanded; `\n` and `\t` are a line feed and a tab; a backslash before any other character is dropped | (sh keeps the backslash there; `printf "\\303"` needs `'...'`) |
| `a\ b`, `\$x` in a word | the same since 2026-12-15 | Tab completes a name with a blank that way |
| a quote left open continues on the next line | `SyntaxError: unterminated string literal` | a text of several lines is a here-document |
| `cmd \` at a line's end continues the line | not at the prompt (the backslash is dropped, the next line is a new command); in a script too | open: see the proposals of 2026-12-15 |
| `*`, `?` | the same; a pattern that matches nothing stays as typed; names with a dot are matched; `\*` and `\?` are the characters themselves (`rm a\*` removes the file `a*`; until 2026-12-24 it removed every `a...`) | |
| `[a-z]`, `[!x]`, `[^x]` | the same since 2026-12-24 (`ls *.[ch]`, `[A-Z]*`, `f[1-3]`; the row said so before the code did): one character of the set, ranges of bytes, `!` or `^` first for "not"; a `]` first is a member; a character outside ASCII is in no set. A pattern that matches nothing stays as typed, so `echo [x]` is still `[x]` unless a file `x` is there; `\[` is the character. Not there: `[[:alpha:]]`, and a pattern with a part in quotes (`"my file".*` is that text) | |
| `a#b`, `http://h/p#top` | the same since 2026-12-24: a `#` starts a comment only where a word could start (the word was cut at the `#` and the rest of the line dropped) | |
| `{a,b}`, `{1..5}` | a parse error: `{` opens a block | `for x in ("a", "b") { }`, `range(1, 6)` |
| `echo Hello!`, `a,b`, `x:y`, `a=b`, `[x]` | plain text (`!` since 2026-12-15) | |
| `echo Note:` | quote it: `echo "Note:"` | a line that ends in a colon opens a block |
| `if cmd; then ...; fi` | `if cmd { ... } else { ... }`, or indented under `if cmd:` | a command is true when its status is 0 |
| `[ -f x ]`, `test`, `[[ ]]` | a command or an expression as the condition: `if ls x > /dev/null 2> /dev/null { }`, `if n == "41" { }`, `if grep -q a f { }` | `[` opens a list |
| `for f in *.c; do ...; done` | `for f in $(ls) { ... }`, `for i in range(3) { ... }` | |
| `while read l; do ...; done < f` | `for l in open("f") { ... }`, `for l in $(cat f) { ... }` | |
| `f() { ...; }`, `f a b` | `def f(a, b) { ... }`, `f("a", "b")`; in a pipeline `f a b \| wc` as in sh (since 2026-12-16) | functions are Python's |
| `( cmd; cmd )`, `{ cmd; cmd; } > f`, `for ...; done \| wc`, `... done &` | a block cannot be piped, redirected or put in the background (it says so); a function can be piped: `def f() { for ... }` then `f \| wc`; `hamsh -c '...' &` | rfork is vfork here: the shell cannot run on beside a copy of itself |
| `a && b`, `a \|\| b`, `a ; b`, `a &`, `a \| b` | the same | |
| `! cmd` | `not cmd` in a condition | |
| `: > f`, `> f` | `echo -n > f` (emptied or made), `touch f` (made, kept if it is there) | `:` is no command, and a redirection needs one |
| `cmd 2>&1`, `> f`, `>> f`, `< f`, `2> f`, `<< EOF` | the same; `> f 2>&1` sends both to the file and `2>&1 > f` the errors to where the output went before, as in sh (since 2026-12-24: the order did not count, both went to the file) | `&> f`, `<<<`, `>&2` and other descriptors are not there |
| `echo -n`, `echo -e 'a\tb'`, `echo -E` | the same as bash's builtin since 2026-12-24 (`-e` was printed): `\a \b \c \e \f \n \r \t \v \\ \0NNN \xHH \uHHHH \UHHHHHHHH`; `/bin/echo` too | |
| `cd -`, `~`, `pushd`, `alias`, `history`, `jobs`, `fg`, `bg`, `wait`, `kill %1`, `source f`, `. f` | the same | |
| `!!`, `!$`, `^a^b` | not there: Up, Ctrl-R | |
| `type cmd`, `command -v cmd` | `which cmd`; `type cmd` too since 2026-12-15 | |
| `exit 3` | the same | |
| `trap`, `set -e`, `set -x`, `ulimit`, `umask` | not there: `try: ... except KeyboardInterrupt`, `trace cmd`, `chmod` | |
| Ctrl-D at an empty prompt ends the shell | a nested or a login shell; not the console's | nothing is behind the console's shell |

### 8.7 The shell's language

Since 2026-12-04 hamsh is one language, Python with commands in it, on
the QEMU boards and the Teensy ([`hamsh-python.md`](hamsh-python.md)): a
line that is not a Python statement or expression is a command with
arguments (its arguments are words); a command is a value (`files = ls
/bin`, then `for f in files { }`); blocks are in braces or indented, the
colon optional; `$name`, `${expr}` and `$( )` put values and output into
a command line; scripts (`hamsh FILE`, `source FILE`) are the same
language; Ctrl-C interrupts a loop of the language as it does a program.
MicroPython programs run with small edits at most (`import machine` works
over the device files). The Feather keeps the shell's earlier language
until the engine fits there.

### 8.8 Time

Since 2026-12-12 (until then `date` could show UTC, nothing kept the time
and every file the device made was dated 1980-00-00).

**The clock is a file**, Plan 9's way. `/dev/time` reads `SECONDS
NANOSECONDS TICKS HZ`: seconds and nanoseconds since 1970 (UTC), the
kernel's own clock and its rate (milliseconds since start, 1000). Writing
seconds to it (`1797100800`, or `1797100800.250`) sets the clock.
`/proc/realtime` (Hamnix's) is still there. **The clock is not set until
somebody sets it**, or a clock chip gives the time at boot. While it is
not set `/dev/time` reads `0 0 ...`, `date` says so with status 1, and
files get no time (memory, flash) or FAT's first day, 1980-01-01 00:00:00
(the card: a date every system reads, and one no clock that was ever set
gives).

**The Teensy 4.1's on-chip clock** (SNVS's 32.768 kHz counter,
`soc/imxrt1062/snvs.ad`) is read at boot and set whenever the clock is
set, so the time is there after a restart or a new image, and after a
power-off if a coin cell is on the VBAT pad (without one the counter stops
with the power, reads "unset" at the next boot, and the clock is not set).
`/dev/rtc` reads its seconds (or `unset`); a number written there sets the
chip alone. The counter is taken as UTC. PJRC's Teensy Loader also writes
this counter when it uploads, with the PC's LOCAL time: after an upload
with that tool the clock may be off by the zone's offset until `date -s`
or `sntp` sets it. On the board (2026-12-12): the clock keeps the time
across a restart and across an upload with `teensy_loader_cli`, which does
not touch the counter; the graphical loader and a coin cell were not
tried. (The emulator test is a register model with a battery that the test
carries from one emulator to the next.)

**`date`** shows the zone's time and name (`2026-12-12 14:30:05 CST`);
`date -u` UTC; `date +FORMAT` (`%Y %m %d %H %M %S %Z %z %s %a %b %e %j %u
%w %F %T %R %D %n %t %%`). `date -s 'YYYY-MM-DD HH:MM[:SS]'` sets the
clock to that time in the zone (`-u`: UTC), `date -s HH:MM[:SS]` keeps
today's date, `date -s @SECONDS` takes seconds since 1970. `setdate
SECONDS` is still there. **`uptime`** and **flick** (the status bar and
the Clock) show the time of day in the zone too (`14:03:22 CST up ...`;
they showed UTC until 2026-12-12; `lib/tzsys.ad`). Hamnix Micro on a PC
(`tools/hamnix`) starts with the clock set from the PC's
([`hosted.md`](hosted.md)).

**`sntp SERVER[:PORT]`** asks an NTP server through `/net` (netd; UDP port
123) and sets the clock from its answer, to the millisecond (the server's
transmit time plus half the trip): `sntp: 192.168.7.1: 2026-12-12 20:30:05
UTC; the clock was 2.350 s behind; set`. `sntp -q` asks without setting.
An answer is believed only if it answers this request, from a server that
says it has the time (not stratum 0, not "clock not synchronised"). Over
the USB network the PC is the nearest server (192.168.7.1, if it runs
one); a name goes through `/net/cs` (`/etc/ndb`, DNS). There is no daemon:
to keep the clock right, a line in `/etc/hamsh.rc`, or a service.

**The time zone** is one line, a POSIX TZ string (`lib/tz.ad`):

```
hamsh$ echo 'CST6CDT,M3.2.0,M11.1.0' > /dev/timezone     # US Central, with its summer time rule
hamsh$ cat /dev/timezone /etc/timezone
hamsh$ TZ=CET-1CEST,M3.5.0,M10.5.0/3 date                # another zone for one command
```

`std offset [dst [offset] [,start[/time],end[/time]]]`: the offset is
hours WEST of Greenwich (what is added to local time to get UTC); the
rule's dates are `Mmonth.week.day` (week 5 = the last, day 0 = Sunday).
`UTC0` is the zone until one is given. Writing `/dev/timezone` sets the
zone at once, for every program that asks and for the card's file times,
and writes it to `/etc/timezone`, which the kernel reads at boot (or
`/sd/etc/timezone` on the card, when `/etc` has none), so it lasts as long
as `/etc` does on the board. A string that is no zone is refused. `$TZ`,
if a command has it, is that command's zone (`date`, `ls`).
Why a POSIX string and a file, not Plan 9's `/env/timezone` table or a
zone database: the string carries its own summer-time rule in thirty
bytes, needs no data files in an 8 MB image, and the same two hundred
lines parse it in the kernel and in the programs; and a file reaches every
program whoever started it, where an environment variable reaches only a
shell's children. What it cannot do: a zone whose rule changed over the
years has today's rule for every year. Why the kernel knows the zone at
all: FAT keeps local time, so the card's file times are written and read
through it (as every system does that writes FAT).

**Files.** `ls -l` shows when a file was last written, in the zone, as
POSIX's does: `Dec 12 14:30`, or `Dec 12  2025` for a time more than half
a year ago; a file without a time shows none. `ls -l DIR` prints a long
line for each name (it printed the names alone). On the card the entry's
creation time, write time and last-access date are written (the write
time at every write, the creation time once); a file made while the clock
was not set is created 1980-01-01 00:00:00 and keeps whatever write time
it has until it is written with the clock set. On the card times are the
zone's wall clock at the moment of writing, which is what a PC shows;
changing the zone afterwards moves them, as on any FAT volume.

### 8.9 Users and permissions

Two users, Plan 9's way (since 2026-12-12): the **host owner** (`hmicro`:
the console, flick, everything the boot starts) and **`none`**, who owns
nothing: what a remote login is when its key's line in
`/etc/ssh/authorized_keys` starts with `user=none`. Every process has a
user (`cat /dev/user`); `echo none > /dev/user` makes a process `none` for
good. Files in memory and on the flash carry an owner and a mode
(`chmod`), the card is the owner's whole, devices are the owner's but a
handful (`null`, the clock to read), a process's files in `/proc` are its
user's. Open, create, remove, rename and listing are checked against
them; `none` cannot stop the system, touch the owner's processes, the
flash chip, the screen, the keys of `/etc/ssh`, or the network. No root,
no setuid, no groups. The whole of it, the MPU's part and the list of what
is NOT protected: [`users.md`](users.md).

## 9. Namespaces

A namespace is the table that says which server stands behind which
name. `fs/ns.ad` holds the tables; `fs/hvfs.ad` consults them for every
path.

```
hamsh$ cat /proc/self/ns
bind '#t' /
bind '#c' /dev
bind '#r' /bin
bind '#p' /proc
bind '#s' /srv
bind '#d' /fd
```

* **An entry** maps a name in the namespace (the mount point) to a
  server-anchored name: `/dev` → `#c`. The source of a `bind` is resolved
  when the bind is made and stored in that form, so later changes of the
  namespace do not redirect an existing binding. A 9P mount is an entry
  whose target is `#M<connection>`.
* **`bind SOURCE NAME`** makes `NAME` lead to what `SOURCE` names now.
  The mount point need not exist as a directory anywhere.
* **A union** is several entries at one name. `bind -b` puts the new
  member before what is there, `-a` after, plain `bind` replaces. A
  lookup asks the members in order and the first that has the name wins;
  a listing is every member's names, each once. Creates are Plan 9's
  (since 2026-12-11): a name a member has is opened where it is; a new
  name goes to the first member bound with `-c`, and a union without one
  refuses it (`mounted directory forbids creation (union has no -c
  member)`, EACCES). The
  first union bind at a directory that nothing is bound at keeps the
  directory as a member (an entry made for it, between the `-b` and the
  `-a` members; never the `-c` one: `bind -c DIR DIR` first keeps DIR
  writable in its union).
* **Lookup** (`ns_walk`): find the deepest bound name that covers the
  path, and for the n-th member at that name rewrite the path by
  replacing the covered part. `fs/hvfs.ad` asks for members in turn and
  probes whether each has the file.
* **A name bound anew hides what was bound below it before** (since
  2026-12-08, as in Plan 9): after `bind '#c/plumb' /mnt/plumb` and then
  `bind DIR /mnt`, `/mnt` is DIR and nothing else: `plumb` is not listed
  there and `/mnt/plumb/rules` is DIR's or does not exist. The deeper
  binding is not removed; `unmount /mnt` brings it back. A name bound
  below afterwards is a name in the new tree and is seen; a union bind
  (`-a`, `-b`) replaces nothing and hides nothing, and neither does a
  bind of `/` itself: the root is the name that covers what no other name
  does, and a namespace made from nothing has names before it has a root
  (the shell gives it `/fd` first). Before, the deeper
  name stayed in sight whatever was bound above it later, which no other
  system with mount points does.

**Who shares what.** Every thread holds a *group* number. `spawn` and
plain `rfork(RFPROC)` put the child in the parent's group: a bind by
either is seen by both. `rfork(RFNAMEG)` gives the child a group of its
own with a copy of the table; `RFCNAMEG` an empty one.

**Copy on write.** Hamnix's shell passes `RFNAMEG` for every command it
starts, so every command would carry a copy. Here a "copy" is a new
8-byte group entry that points at the *same* table with its reference
count raised; the table (one heap block of packed entries, under 200
bytes for the boot namespace) is duplicated only when one of its users
binds or unmounts. A command that only inherits its namespace costs no
heap.

`/proc/<pid>/ns` renders a namespace as the commands that rebuild it.
The shell's `ns { ... }` runs a block in a copy of the namespace, `ns
clean { ... }` in an empty one:

```
hamsh$ ns { bind -b /tmp/mybin /bin ; seq 3 }
hello from a loaded program
  arg: 3
hamsh$ seq 3
1
2
3
```

(`/tmp/mybin/seq` was a copy of `/bin/hello`; inside the block it
shadowed the real `seq`.)

[`namespaces.md`](namespaces.md) has more examples, the system calls, the
measured cost and the differences from Hamnix and Plan 9. A union bind
(`-a`, `-b`) at a directory nothing was bound at keeps the directory as a
member, as in Plan 9 (since 2026-12-09): `bind -a B DIR` is DIR's own
files, then B's; `unmount DIR` gives DIR back.

## 10. 9P

9P2000 is a small request/reply protocol for file trees: attach, walk,
open, read, write, create, remove, stat, clunk. Hamnix Micro uses it in
three ways; [`9p.md`](9p.md) has the details of each.

**The kernel is a 9P client** (`fs/p9c.ad`). `mount(srvfd, ..., "/n/x")`
(system call 258) takes any descriptor that carries bytes both ways,
exchanges `Tversion` and `Tattach` on it, and adds the namespace entry
`/n/x` → `#M<n>`. From then on the file layer turns operations below
`/n/x` into 9P requests on that connection. Since 2026-12-03 a connection
has `P9C_TAGS` tags (16; the Feather 4), so the processes and threads that
share a mount have that many requests in flight at once and a read that
the server answers late (a pipe, a network file) holds up nobody else;
`P9C_MAX` connections (16 on QEMU, 8 on the Teensy, 6 on the Feather); an interrupted request is
flushed (`Tflush`); `/proc/9p` shows each connection. The details are in
"Many requests at once" below.

**`/srv`** (`fs/srv.ad`) is where a server leaves one end of a connection
under a name, so that others can open and mount it: `srv_post` (275),
`srv_open` (276). The shell's `mount /srv/NAME PATH` is those two calls.

**`exportfs`** (`user/progs/exportfs.ad`) is a 9P *server* as an ordinary
program. It serves a directory of its own namespace by translating each
request into ordinary system calls. `exportfs -s NAME DIR` makes a pair
of connected descriptors (`socketpair`, two kernel pipes), posts one end
in `/srv` and serves on the other. Reads and writes of pipes and devices,
which may wait, are served by worker threads (section 6.7), the rest at once by the thread
that reads the requests; `exportfs -a` requires authentication with an
ed25519 key from `/etc/ssh/authorized_keys` ("Authentication" below).

### The console line as a 9P connection

`exportfs /dev/console` serves over the console's own serial line, so a
PC can reach the device's files with no second UART. It writes `wireon`
to `/dev/consctl`, which puts the console into *wire mode*: a plain byte
channel, no Ctrl-C, no CR before LF, kernel messages and other
processes' output held back in a buffer. It speaks 9P until four zero
bytes arrive (a message size no 9P message has), and then the shell has
its console back. Wire mode also ends by itself when the PC has been
silent for 30 seconds or when `exportfs` ends in any way, so a pulled
cable costs a wait, not a reset.

On the PC, [`tools/hm9p.py`](../tools/hm9p.py) (Python standard library
only) types the `exportfs` command at the prompt, acts as the 9P client,
and sends the four zero bytes on its way out:

```
$ tools/hm9p.py --tty /dev/ttyUSB0 ls /dev -- write /dev/gpio/blue 1 -- get /tmp/note note.txt
$ tools/hm9p.py mount ~/hm          # the device's tree as a directory of the PC (FUSE, no root); with
                                    # no --tty it finds the USB port's 9P line: `exportfs / &` on the device
```

```
 PC                                   Feather
 hm9p.py  --Twalk/Topen/Tread-->  UARTE0 --> receive interrupt --> console ring (wire mode)
                                                                         |
                                                    read("/dev/console") v
                                              exportfs (a process): turns each request into
                                              open / read / write / stat in its own namespace
                                                                         |
          <--Rwalk/Ropen/Rread--  UARTE0 <-- console_write <-- write("/dev/console")
```

This path has **run on the real Feather** (2026-11-28, with both UART
receive drivers): `ls`, `cat`, `write` to a GPIO file, `put` and `get` of
files up to 9,000 bytes, all byte-identical.

### A PC's directory mounted on the device

The other direction: [`tools/hm9pd.py`](../tools/hm9pd.py) serves a
directory of the PC, and the device mounts it. This needs a second serial
port that is a device file. Only the QEMU boards have one (`/dev/eia1`),
so this is emulator-tested there and does not exist on the Feather or the
Teensy yet.

```
hamsh$ srv /dev/eia1 pc          # post the serial device in /srv
hamsh$ mount /srv/pc /n/pc
hamsh$ cat /n/pc/readme
```

What `cat /n/pc/readme` goes through:

```
cat (a process)            kernel                                          PC
  open("/n/pc/readme")
     svc --> vfs_open                                   fs/hvfs.ad
               _resolve --> ns_walk(group, "/n/pc/readme")   fs/ns.ad
                              entry "/n/pc" -> "#M0"  gives  "#M0/readme"
               kind 9P --> _p9_open
                              p9c_walk, p9c_open              fs/p9c.ad
                                 _rpc: Twalk --> _tx --> devtree_write --> /dev/eia1 --> UART --> hm9pd.py
                                       Rwalk <-- _rx <-- devtree_read  <-- /dev/eia1 <-- UART <--
                                       Topen / Ropen the same way
  read(fd, ...)
     svc --> vfs_read: an OF_9P file --> p9c_read: Tread / Rread
  close(fd)
     svc --> vfs_close --> p9c_clunk: Tclunk / Rclunk
```

(The lookup also probes whether the name exists before the open, with a
`Twalk` and `Tclunk` of its own.) With a server posted by `exportfs -s`
the route is the same except that `_tx` and `_rx` use a pair of kernel
pipes instead of a device.

### Many requests at once

Every request takes a free tag of its connection. Requests go out one at a
time (a mutex guards only the sending side); replies come back in whatever
order the server sends them. Whoever waits for a reply and finds nobody
reading becomes the reader: it reads one message, puts it into the buffer
of the request whose tag it carries, wakes the waiters and gives the
reader's part up, so that the one whose reply came can return and another
can read the next message (Plan 9's mount driver works the same way). A
connection keeps one message buffer from its mount to its end, for the
request being built and sent (whoever holds the sending mutex has it). A
reply needs none: each waiting caller has said where its reply goes (the
fixed first bytes into a small array on its kernel stack, the data of a
read straight into the buffer it was given), and the reader moves the
message there as it arrives. No request takes memory, so a request that
waits for its server holds none, and the state of the kernel heap does
not decide whether another gets through (until 2026-12-08 every request
beside the first borrowed a buffer from the heap and waited when there
was none of that size: `9p.md`, "Many requests at once").

A caller interrupted while it waits (Ctrl-C, a note, `threadint`) sends
`Tflush(oldtag)` and returns "interrupted" at once; the old tag stays taken
until the server's `Rflush` (9P2000 forbids reusing it before), and a
late reply to it is read away. A reader interrupted in the middle of a
message leaves what it read in the connection and the next reader goes on
from there. A request that went out in part ends the connection.

The servers on the device take part: `exportfs` serves reads and writes of
pipes, devices and `/fd` names (which may wait) in worker threads (`EXPORTFS_NWORK`: 4, the Feather 2; started when needed,
ended after five idle seconds) while its reader thread answers everything
else and keeps reading, so a `Tflush` always gets through: a request
waiting for a worker is dropped, one being served is interrupted
(`threadint`) and its worker sends the `Rflush` after it. netd keeps up to
four requests that it answers later (a `connect`, a read of a data file).
`p9test` checks all of it: a read the server answers late beside another
request, a flushed read, three reads waiting in the server beside a fourth
request, six servers mounted (two on the Feather).

### Authentication

`exportfs -a` serves only clients that prove they hold an ed25519 key
listed in `/etc/ssh/authorized_keys`, the file ssh's server reads
(`lib/auth9p.ad`). The client makes an auth fid (`Tauth`), reads a
challenge with a fresh nonce from it, writes an OpenSSH signature (the
SSHSIG blob that `ssh-keygen -Y sign -n hamnix-9p` makes, from a key file
or ssh-agent) of a message that names the nonce, the user name and the
tree, and attaches with that auth fid, once. A PC needs nothing but
OpenSSH: `tools/hm9p.py --key ~/.ssh/id_ed25519 ...`. Since 2026-12-04 the
kernel's own client authenticates too, the Plan 9 way: `fauth(fd, aname)`
(system call 268) sends `Tversion` and `Tauth` on a transport and gives
the auth fid as a descriptor; a program reads the challenge from it, signs
it with the device's key (`/etc/ssh/id_ed25519`, `lib/auth9p.ad`'s
`a9_sign`) and passes it to `mount` as `afd`, which attaches with it.
`a9_mount` does all of that, and mounts without when the server says
"authentication is not required".

A line of `authorized_keys` that starts with `user=none` makes its key's
connection the user `none`'s: the server process becomes `none` before it
serves anything ([`users.md`](users.md)).

### Network mounts and cpu: 9P across machines over TCP

The Plan 9 way to make a small machine big ([`9p.md`](9p.md), "Network
mounts and cpu"):

* **`mount ADDRESS OLD [SPEC]`** (`mount 192.168.7.1 /n/pc`; HOST,
  HOST:PORT or `tcp!HOST!PORT`, port 564 by default: another device's
  `exportfs -r` (a raw listener), a PC's `tools/hm9pd.py --listen`) mounts
  the server's tree SPEC (default `/`) at OLD; `srv ADDRESS NAME` dials and
  posts it for a later `mount /srv/NAME`. The call is netd's with its
  bytes as they are (a **raw stream**: `connect A!P NAME raw`), and that
  socketpair end is what `mount` is given: the kernel's 9P client runs
  over TCP and no process stays behind. netd writes into the pipe only
  what fits (`write_nb`, system call 529), so it still never waits.
  For a network address hamsh's `mount` runs `/bin/srv -m` (the dial,
  fauth with the device's key when the server wants it, the mount) in the
  shell's own namespace (no `RFNAMEG`), so the mount stays.
* **Encrypted** (2026-12-12; [`9p.md`](9p.md), "Encryption between
  machines"): before 9P starts the program that holds the call (`srv` for
  a mount, `cpu -R`, `exportfs -r`) does SSH's key exchange with the other
  side (`lib/p9s.ad`: X25519, the server's ed25519 key signed and, on the
  caller's side, kept in `/etc/ssh/known_hosts`), then hands netd the two
  keys through the conversation's ctl file (`seal hold`, `seal keys`).
  From that byte on **netd seals what the program writes and opens what
  arrives** (records of SSH's chacha20-poly1305), so the kernel's client,
  `exportfs` and `cpu` still read and write plain 9P on a pipe, the kernel
  holds no key, and still no process stays for a mount. Plaintext is an
  option on both sides (`mount -P`, `exportfs -r -P`, `cpu -R -P`), never
  a fallback. The authentication's signature names the connection (v2).
* **`cpu`**: a PC runs `tools/hmcpu.py --tcp 192.168.7.2 --key KEY [DIR]`;
  netd's listener on 17013 (`listen tcp 17013 raw /bin/cpu -R`, on by
  default) starts `cpu -R` with the call. The PC proves it holds a key of
  `/etc/ssh/authorized_keys` (the same signature scheme, with its own first
  words), then serves DIR plus `/dev/cons` and `/dev/cpunote` over the
  same connection; the device mounts that at `/mnt/term` in a namespace of
  the session's own and runs hamsh in `/mnt/term` with
  `/mnt/term/dev/cons` as its standard input, output and error. Ctrl-C on
  the PC answers a read of `/mnt/term/dev/cpunote` and the shell's children
  get the note `interrupt`. With `--devices FILE` the PC wants the device
  to prove itself too (`fauth` with the device's key).

```
 PC: hmcpu.py                         device
   TCP 17013 ------------------------> netd --raw stream--> cpu -R
   <- challenge; signature ->                               a9_verify (authorized_keys)
   9P server: DIR, /dev/cons,  <-----  kernel 9P client <-- mount(fd 0, ..., "/mnt/term")
              /dev/cpunote                                    hamsh: 0,1,2 = /mnt/term/dev/cons
```

On the QEMU boards the network is the machine's LAN9118 Ethernet
controller (`drivers/net/lan9118.ad`) on QEMU's user-mode network, so
`make test` and `make test-m4` run netd, network mounts and `cpu` against the
PC's own Python tools with no root (`tests/9p/net9p_test.py`).

## 11. Notes and services

**Notes** are Plan 9's counterpart of signals: a short text posted to a
process. Any text written to `/proc/<pid>/note` is a note. A process
that has registered a handler with `notify` (270) gets `handler(ureg,
msg)` called in user mode on its own stack and ends it with `noted`
(271); a process without a handler is ended (exit code 130 for
`interrupt`, 129 `hangup`, 143 `term`, 128 otherwise; `kill` ends it
whatever it asked for, 137). **Ctrl-C** at the console is the note
`interrupt` to the foreground group. A system call that was waiting when
a note arrived returns `-EINTR`. `/proc/<pid>/ctl` takes `kill`, `stop`,
`start` and `hang` (section 5.6a), and `interrupt`: the note `interrupt`
only for a process that has a note handler (the write fails otherwise and
nothing is done; flick's terminal uses it for its shell, 2026-12-24).

The mechanism reuses the context switch: a preempted thread's registers
are already saved on its stack in a fixed layout, so for a process in its
own code that saved context *is* the `ureg`; the kernel writes the text
and a new exception frame below it and lets the switch resume in the
handler. [`notes.md`](notes.md).

**Services.** Hamnix's shell has a service supervisor built in
(`svc start NAME`, definitions in `/etc/services.d/NAME.svc`), and it
works here because the shell is the same source. The kernel's part is
small: a record per published service for `/proc/svc/NAME`, and a
mailbox that `/proc/svc/ctl` writes into and the shell polls at its
prompt (`fs/svcfs.ad`; system calls 291 and 296). The supervisor is the
boot shell, and since 2026-12-11 it is a small init as well: after
`/etc/hamsh.rc` it enters a **runlevel** (the number in `/etc/runlevel`,
else 3). Level 3 is the console; level 5 adds flick, the touch shell, as a
service (`init 5` and `init 3` to change while running, `runlevel` to ask;
**`init default 5`** for every later boot of this board: the number is
written to `/etc/runlevel` where `/etc` has a flash member, else to the
card, `/sd/etc/runlevel`, which is where the Teensy keeps it; `init
default` says what the default is and where it comes from). Services are
looked after only while the boot shell waits at its prompt.
[`services.md`](services.md).

Both are emulator-tested on all three emulated boards. Notes and `ctl`
have also run on the real Feather (`notetest`, 10 of 10 checks); starting
a real service has not been confirmed there.

## 12. The console and the serial path

`drivers/tty/console.ad` is the console; the board supplies the UART
(`board_console_*`). A board may supply a second line: on the Feather the
chip's USB port is a CDC-ACM serial port (the `serial` function of the
USB device stack, `drivers/usb/acm.ad`, [`usb.md`](usb.md); run on the real
Feather). Plain output goes to both
lines and input comes from either (`console_line_input`); while a host
tool shares the line, only the line it is on is used
(`board_console_line`).

**The echo filter.**  A serial port that a PC program opens without
putting it into raw mode (a script that writes to `/dev/ttyACM0`, `cat` on
the port) echoes back everything the device prints: that is what a Linux
terminal line does by default.  The shell then reads its own prompt and
output as typed commands; on the real Feather this started a second shell,
and in the emulator it ran every name `ls /bin` printed.  The console
recognises such an echo and drops it (`drivers/tty/console.ad`, "the echo
of the other end"): input that is exactly the echo of what a program
printed within the last 200 ms (on the USB line 200 of the host's frames,
its own time: the output waits in the ring and on the bus first, and a
slow host's echo comes late in ours), **and** that carries the line
discipline's mark (a line end that came back as CR LF, or a control
character as `^X`) is held back; after eight such bytes it is an echo.
The output that starts it may begin with a CR (the shell's line editor
redraws its line with one): its echo, CR LF, is recognised too, and on a
line other than the one being typed on it never acts as Enter.  On the
line being typed on, a CR there is that person's Enter and is given at
once (no delay); on a board with one line the CR of such an echo may
therefore end the line being typed, but nothing the device printed runs.  **Then the line it came on is muted**: the console sends
no more output to that line and ignores what comes on it, so the loop ends
at once.  Nothing else is touched: the other line, the shell and the line
being typed go on exactly as if the echoing port were closed (on the
Feather: a `cat /dev/ttyACM0` left open does not disturb the UART
console).  A muted line is heard again when its host opens it afresh
(USB: the port opened again, which raises DTR; a bus reset; the cable),
when Ctrl-Q comes on it, or when something comes on it after it has been
silent for half a second (nothing is sent to a muted line, so nothing can
be an echo by then; on USB the half second is the host's, 500 of its
frames, as an echo comes back in the host's time: [`usb.md`](usb.md)).  On a board with one line (QEMU, the Teensy) the
output goes on and only the line's input is ignored while it echoes.
Text a person types never has the mark, and is never held for more than a
moment (0.03 s for a reader that waits, up to 0.25 s for the shell, which
polls), and held bytes always come before the bytes that came after them, also when the console's mode changes meanwhile (a 9P server's `wireon`: until 2026-12-13 the rest of a message passed a held byte, which then came last).  `/proc/console` shows `echo_recognised`, `echo_bytes_held`,
`echo_filter`, `echo_muted_uart`, `echo_muted_usb`, `echo_unmutes` and
`echo_muted_bytes`; `/dev/usb` shows `console_muted`;
`echo echofilter off > /dev/consctl` turns it off (`on` again).
When the line shared with the host tool breaks (a damaged frame), the
mode ends and input is dropped until the line has been quiet for half a
second, both in one step, so no byte of the broken frame or of the tool's
next one reaches the shell.  (`echo muxleavedelay N > /dev/consctl` makes
the thread that ends the mode wait N ms afterwards; it is for
`tests/shell/fuzz_console.py`, which streams bytes through that window;
`echo ecslow N > /dev/consctl` makes the clocks of the echo rule run N
times slower, for the same tests: the program that plays the echoing PC
there is not as quick as a terminal line.)  A command typed with its Enter
is told from the echo behind it in either order (since 2026-12-24: an
Enter that came in after the line editor had begun to answer, and before
the echo, made the whole echo typed text; `fuzz_console.py`,
`echo-late-enter`).

**No rule may eat a pasted block.**  Every place the console throws input
away is counted in `/proc/console` (`dropped` for a full ring,
`squelch_dropped`, `echo_muted_bytes`, `echo_bytes_held`,
`line_full_dropped`, `echo_overflow`, `mux_leave_dropped`), and at
the end of a run the kernel prints one line with all of them if any is not
zero (`console: input thrown away: ...`).  The two rules that drop a run of
bytes have hard limits: the squelch after a broken shared line ends after
3 s at the most, and a muted line takes input again after 2 s at the most,
however long bytes keep coming.  The ring itself is held off before it is
full (at 512 bytes the sender is asked to wait, at 760 the board takes no
more); on QEMU's boards the receive interrupt also stops draining at that
point.  It did not, and a pasted block of 2 KB lost about a kilobyte in a
few runs of a hundred of `make test` (the ring overflowed while QEMU kept
the receive register full); `fuzz_console.py` case `paste-big` makes that
happen every time on the old code (`rxirqspin N` written to
`/dev/consctl` slows the receive interrupt down; tests only).
**The clean fix is on the PC**: open the port in raw mode (`picocom`,
`tools/hmterm.py`, or `stty -F /dev/ttyACM0 raw -echo` first), and keep
ModemManager away from the port (`tools/99-hamnix-micro.rules`, a udev
rule; [`usb.md`](usb.md)).  `tests/shell/fuzz_console.py` (in `make test`)
plays the echo, ModemManager's probes, typed lines that repeat the output,
and random bytes.

**Output** is polled: `console_write` holds a mutex for its whole buffer
so that messages do not interleave, and sends byte by byte through
`board_console_putc`. Writes from interrupt handlers and before the
scheduler runs go straight out. A board's `board_console_putc` looks at
the transmitter and writes the byte with interrupts masked (the QEMU
boards' UART, the Teensy's LPUART): an interrupt that printed between
the look and the write (the console's `^C` for Ctrl-C) filled the
register, and the byte written after it was lost (2026-12-05; the
`tools.ses` flake).

**Input** arrives in the UART's receive interrupt
(`uart0_rx_handler` → `console_input`) and waits in a 1024-byte ring for
a reader. Three modes:

* *cooked* (the default at boot): the line discipline echoes, handles
  backspace and Ctrl-U, and delivers whole lines;
* *raw* (what `init` selects for the shell): every byte is delivered at
  once, unechoed. Ctrl-C is recognised here and posts the note
  `interrupt`;
* *wire* (section 10): bytes pass untouched in both directions.

**Fast input.** When the ring is half full the console asks the board to
hold the sender off (`board_console_rx_throttle(1)`: the Feather sends
XOFF), and when it is nearly full to stop taking bytes
(`...(2)`). The two levels are apart because a sender that honours XOFF
does so late. `cat /proc/console` shows the counters: bytes in, the
ring's peak, drops, the UART's own overruns.

**The Teensy's UART** is LPUART6 on pins 0 and 1 (`Serial1`, 115200 8N1);
the USB socket is a second line of the console. Its output goes through a
1 KB ring that the UART's transmit interrupt empties into the 4-word FIFO
(`lpuart_putq`, `soc/imxrt/lpuart.ad`; since 2026-12-07): a writer no
longer waits the 87 us a character takes on the line. Before, each byte of
console output was a busy wait, whether or not anything was on the pins:
`/proc/prof` put 10-38 % of the samples of a Python benchmark's run there
(in `gpt_now`, the delay's clock). A full ring waits as before (moving the
ring itself when interrupts are off), and a halt or the restart into the
bootloader drains it first. The transmit interrupt is the console's
receive vector, so `/proc/console`'s count of receive interrupts includes
them. (The retired Feather's
two UARTE receive drivers, with the late-interrupt arithmetic and what
ran on the chip, are described in the handbook of the tag
`feather-legacy`.)

### 12a. The terminal as files: raw mode and size

Plan 9 gives a program its terminal as files, and so does this system
(roadmap, Wave 2; 2026-12-08):

* **`/dev/consctl`**: `rawon` and `rawoff` switch the console's line
  discipline (raw: every byte at once, unechoed; cooked: the kernel echoes
  and edits a line). The console starts cooked. The shell edits its line
  itself, so it writes `rawon` when it starts with the console as its
  input (until 2026-12-08 the kernel's init set the mode for it before
  starting it, which no other program could do for itself). `wireon` /
  `wireoff` are the 9P wire mode of section 10.
* **`/dev/wctl`**: a read gives `COLS ROWS`, the size in characters of the
  terminal the reader writes to; `size COLS ROWS` written to it says the
  size. The size belongs to the writer's **namespace group** and to the
  groups made from it afterwards: flick's terminal says its 53 columns and
  the rows it shows (`size 53 20` with the on-screen keyboard up) for
  the shell it starts (which has a group of its own), so the programs
  under that shell read 53 columns, while the shell on the PC's line reads
  the console's. A group nobody told has the console's size: the panel's
  text console where the board has one, else 80 x 25 (the kit's console, landscape: 80 x 24). For
  a PC terminal of another size: `echo size 120 40 > /dev/wctl`. `vi`
  takes its rows and columns from it, and Python has
  `os.get_terminal_size()`. Plan 9's rio answers a window's rectangle here
  and takes `resize`, `move`, `hide`, `current`, `delete`; flick shows one
  application at a time, there is no window to move or hide, and those
  words are refused. Left: the size does not follow flick's on-screen
  keyboard (it is said once, when the terminal's shell starts), and a PC
  terminal is not asked for its size.

### 12b. The plumber

`plumb FILE` opens what is named: the editor for a text, Music for a sound
file, the terminal for a program, Files for a directory. Which, is said in
one place, the rules, and flick's Files asks the same rules when an entry
is tapped (roadmap, Wave 2; 2026-12-08). It is the small form of Plan 9's
plumber (`drivers/plumb.ad`, `lib/plumb.ad`, `user/progs/plumb.ad`):

| File | |
|--|--|
| `/mnt/plumb/rules` | the rules, a text anybody may read and replace (1 KB at most; a write at offset 0 starts a new text, as `cp myrules /mnt/plumb/rules` or one `printf ... >` does, and the shell's `>>` starts at 0 too on a device file: to add a rule, copy the rules to a file, edit it, copy it back). A line is `PATTERN PORT [COMMAND]`: `dir` (a directory), `exec` (a file with an execute bit) or a name with `*` for any run of characters, matched against the whole path; the first line that matches decides |
| `/mnt/plumb/send` | `PORT TEXT` written here is added to the port's messages. Refused with the reason when no application has read the port in the last two seconds, or when eight messages wait at the port already. A port is a queue (since 2026-12-16, emulator only): what is sent while its reader is busy waits, in the order sent. Until then a port held one message and a second one sent before it was read was refused: of two notifications a third of a second apart one was lost |
| `/mnt/plumb/edit`, `music`, `run`, `files`, `notify` | the ports: a read gives the oldest waiting message (the path; for `notify` a line of text) and a newline, or nothing. An application polls its ports, and that is how the plumber knows it is there. flick posts a `notify` message as a notification with a chime mixed over what plays (`echo notify Backup done > /mnt/plumb/send`; since 2026-12-13) |

```
hamsh$ cat /mnt/plumb/rules
# /mnt/plumb/rules: PATTERN PORT [COMMAND when no application reads the port]
dir files
*.mp3 music play $file
*.wav music play $file
exec run $file
* edit edit $file
hamsh$ plumb /sd/music/song.mp3          # flick running: Music opens and plays it
hamsh$ plumb notes.txt                   # no flick (a PC terminal): the rule's command, `edit notes.txt`
```

The senders match (`lib/plumb.ad`: `plumb` and Files); the kernel keeps
the rules' text and carries one message a port. flick reads the four ports
every turn of its loop and opens what arrives, whoever sent it: a tap in
Files, or `plumb` typed in its terminal or at the PC. When no application
reads the port, `plumb` runs the rule's command itself through the shell
(`$file` is the path), so the same line works at a PC terminal without
flick. `plumb -p PORT FILE` sends to a port whatever the rules say. The
plumber's files are `#c/plumb`, bound at `/mnt/plumb` in the boot
namespace, Plan 9's name for them (they are the device tree's, so
`/dev/plumb` names them too, as `/dev/net` does `/net`). `ls /mnt` shows
`plumb` and `ls /` shows `mnt` since then. A process that binds a
directory of its own over `/mnt` sees that directory and nothing else
(section 9, "a name bound anew"), and has the plumber back when it
unmounts; a namespace made with `ns clean` has it after `bind '#c/plumb'
/mnt/plumb`.

Costs on the Teensy 4.1 (12a and 12b together): kernel code +6.4 KB
(601,896 to 608,288 bytes), kernel data and bss +160 bytes (16 bits a
namespace group for the window's size, the ports' state; the device table
stays at 48 files). A port's message is in the kernel heap only from
`send` until it is read (160 bytes and 8 for its place in the port's queue,
eight messages a port at most), the rules only once they were
replaced (1 KB at most). The `plumb` program is 3.3 KB in `/bin`; flick
+2.0 KB of code and 192 bytes, `vi` +0.5 KB, the shell +0.5 KB. With what
was merged the same day (a 9P client whose requests take no memory, the
namespace rule of section 9, redirections to the card) the kernel is
607,656 bytes of code (+5,760 over the kernel before all of it), its data
and bss +88 bytes, and the 62 programs in `/bin` 934,223 bytes (+6,255:
`plumb` 3,279, flick +1,980, `vi` +464, the shell +532). Not Plan 9's: messages have no
attributes, source or working directory (the text is a whole path), a port's
queue holds eight messages, a reader does not wait (it polls), and
the rules have no regular expressions and no `plumb start`.

## 13. Power

Three levels ([`power.md`](power.md)):

| Level | What stops | Who decides |
|--|--|--|
| idle | the processor, and the periodic tick with it, until the next timer or any interrupt | the kernel, whenever nothing is runnable (section 6.3) |
| suspend | the whole system, scheduler included, until a console byte or a time, or until the modem rings or has a message ([`power.md`](power.md)) | a program: `suspend [SECONDS] [-n]`, system call 520 |
| off | not implemented; it would be a reboot | |

A board supplies three functions: `board_tick_stop_for`,
`board_tick_resume`, `board_suspend`. On the Feather the tick is RTC1
running from the 32 kHz clock, which keeps counting while the processor
sleeps; the compare register is simply aimed further ahead. On the QEMU
boards SysTick is reprogrammed. On the Teensy the tick is GPT1 on the
24 MHz oscillator, and the idle thread's long sleeps are in the RT1062's
WAIT mode; it has no suspend.

And the core clock: a board with several levels (the Teensy: 600, 396,
132, 24 MHz) has them chosen by the kernel's governor from the load of the
last 20 ms; `cpu MHZ` / `cpu auto` in `/dev/power/ctl` pin and release it.
The Feather runs its REG1 on the DC/DC converter and holds the 32 MHz
crystal only while USB has a supply. Flick dims and turns off the screen.
Details, estimated currents and battery hours: [`power.md`](power.md).

What has been measured is how often the processor is woken, in
emulators: 5 to 7 times a second at an idle shell instead of 1000.

```
hamsh$ idlestat 3
idlestat, tickless: 3001 ms, of them idle 3000
  processor wake-ups from sleep: 4.9 per second (15)
  tick interrupts taken:         0.3 per second (1)
  ticks skipped asleep:          999.6 per second (3000)
  context switches:              10.3 per second (31)
```

(The Feather image in Renode, after the heartbeat thread had ended.) **No
current has been measured on any board.** On the real Feather `sleep 2`
returned and a background `sleep 5` finished, in an image where tickless
idle is on by default; `idlestat` and `suspend` have not been run there.

## 14. Boards and chips

The layering:

```
kernel/  mm/  fs/  drivers/       board-independent; imports board.board
soc/<family>/                     drivers for a chip family's peripherals, each taking a base address
soc/<chip>/soc.ad                 one chip: addresses, interrupt numbers, clock start, identity
boards/<board>/                   one board: which UART is the console, pins, memory map, sizes
arch/armv7m/                      what the processor architecture requires
```

A board directory holds `board.mk` (CPU, FPU, program format, program
set, optimisation level, outputs), `vectors.S` (the vector table and
whatever the boot path needs before it), `link.ld` (the memory map, with
the symbol names the kernel expects), `board.ad` (about thirty small
functions: console, tick, MPU regions, storage, power hooks, boot
report, halt), `devices.ad` (the board's device files, display and
keyboard) and its sizes: `config.ad`, `progs.ad`, `shell.ad` (section 2).

| Board | `BOARD=` | Chip | Programs | Tick | Extra |
|--|--|--|--|--|--|
| QEMU `mps2-an500` | `qemu-mps2` | Cortex-M7, 16 MB | PIE in RAM | SysTick | RAM disk as `/sd`, emulated pins, sensor, e-paper panel, key matrix, second UART |
| QEMU `mps2-an386` | `qemu-m4` | Cortex-M4F, 16 MB | PIE in RAM | SysTick | the same; software float64, 8-region MPU |
| QEMU `mps2-an505` | `qemu-m33` | Cortex-M33 (Armv8-M), held to 512 KB of RAM (an RP2350's) | RWPI, code in the flash stand-in | SysTick | the same devices; Secure state only, the PMSAv8 MPU with 8 regions, software float64; emulator only ([`boards/qemu-m33.md`](boards/qemu-m33.md)) |
| Teensy 4.1 | `teensy41` | i.MX RT1062, Cortex-M7, 1 MB RAM (+ PSRAM) | RWPI, code in flash | GPT1 | SD card, USB device, the kit's panel and keyboard; on the real board since 2026-12-04, the panel (console) and touch since 2026-12-11 |

The Feather nRF52840 (Cortex-M4F, 256 KB RAM, RWPI, RTC1 tick; run on a
board from 2026-11-28) is retired since 2026-12-05: the tag
`feather-legacy` builds it.

[`porting.md`](porting.md) says what a new board, a new chip family and a
new architecture (Cortex-M0+, Cortex-M33) each need, in the order to
write it. [`boards/teensy41.md`](boards/teensy41.md) is the real board's
page ([`boards/feather-nrf52840.md`](boards/feather-nrf52840.md): the
retired one).

## 15. The test suites

Four `make` targets (the Feather's `make test-nrf52` went with it on 2026-12-05). Each prints `ok` or `FAIL` per check, and a check
that does not run is a failure (the number of `PASS` lines must equal the
number of checks in the source).

| Target | Runs in | What it shows |
|--|--|--|
| `make test` | QEMU `mps2-an500` (Cortex-M7) | the reference: everything board-independent |
| `make test-m4` | QEMU `mps2-an386` (Cortex-M4F) | the same kernel tests and sessions on the M4: single-precision FPU, software float64, 8 MPU regions |
| `make test-m33` | QEMU `mps2-an505` (Cortex-M33) | Armv8-M: the same kernel tests (with 16 MB), then a shell session of the system image in an RP2350's 512 KB; the PMSAv8 MPU with 8 regions, RWPI programs run in place ([`boards/qemu-m33.md`](boards/qemu-m33.md)) |
| `make test-teensy` | QEMU, static checkers | what can be said about the Teensy port without a Teensy |

**`make test`** (`tests/run_all.sh`), ten parts:

1. the Adder compiler's regression test for this target;
2. the Hamnix copies match their recorded originals (section 2); the
   third-party C code is unmodified; C and Adder only call each other
   through `extern "C"` declarations;
3. static checks on the linked images (vector tables, the empty
   null-guard area, constants in read-only memory);
4. a start-up self-test (arithmetic, FPU);
5. **the kernel test image** (`tests/ktest_main.ad`): 249 counted checks
   run by a privileged thread inside the kernel: threads, synchronisation,
   system calls, MPU isolation and faults, heap, files, processes
   (spawn, rfork, exec, wait), pipes, every kernel allocation failing in
   turn, FAT, namespaces, device files, power, the display and keyboard
   stacks. It uses QEMU's instruction counter as the clock, so the
   tick-exact timing checks do not depend on the host's load;
6. a scripted session with the kernel monitor image;
7. an image that faults before the scheduler starts, for the fatal
   report;
8. **a typed shell session**: the harness types at the emulated UART and
   checks the transcript: pipelines, redirections, a faulting program,
   FAT, scripts, jobs, history, completion, namespaces, a device script,
   9P mounts (including a PC directory served by `tools/hm9pd.py` on the
   second UART), notes, services, the editor, a pasted block;
9. **9P from the host** (`tests/9p/host_test.py`): the device's tree used
   through `exportfs /dev/console` over the emulated console UART,
   including a client that falls silent and a server killed in
   mid-session;
10. out of memory: `/` filled until refusal, a program that still starts,
    `rm`, a burst of background jobs; then pipelines without end
    (`tests/shell/pipestress.py`, bounded to about a minute): 400 typed one
    by one with the next line typed while each runs, which is how the
    pipeline hang of section 6.4 showed, and a loop of the shell's with a
    two-stage and a four-stage pipeline. A pipeline that does not finish
    fails the check, with the kernel's state (section 6.8) in the log.

**Emulators die with their test** (2026-12-16). Every place in `tests/`
that starts QEMU (or the USB host's stand-in, which starts one) starts it
through `setpriv --pdeathsig TERM`, before its `timeout` in a shell script
(the `timeout` passes the SIGTERM on): the kernel ends the emulator when
the process that started it ends, however it ends. Before, an emulator on
a pipe or a FIFO outlived a killed test and waited for input for ever (39
were found, some two days old, after test loops had been stopped).
`tests/leash_test.py`, part 2 of `make test`, checks that no place lacks
it, kills a Python driver (`drive.py`) and a bash one (`tests/flash/run.sh`)
with SIGKILL while their QEMU runs and wants the QEMU gone within 5 s, and
shows that without the leash it stays. The user tools have it too (since
2026-12-17; on this PC only): `tools/hamnix` starts its QEMU and
`tools/hm9pd.py`, and `tools/hm9p.py` its `--cmd` program, `ssh` and
`ssh-keygen`, through a `leash()` of their own (`setpriv` when the PC has
it and the program is there; otherwise as before), so a `tools/hamnix`
killed with SIGKILL no longer leaves a QEMU and a 9P server behind; the
test checks that every start in the two goes through it and kills a
`tools/hamnix` (both gone within 5 s; without the leash both stay).

**`make test-m4`** (`tests/m4/run_all.sh`) checks that the build really
is Cortex-M4F code and then runs parts 5, 8, 9 and 10 again.

**`make test-teensy`** (`tests/imxrt/run_all.sh`): the boot header
against NXP's structures; every program of `/bin` an RWPI executable with
nothing to relocate, but `wasm` a PIE with only `R_ARM_RELATIVE`
(`check_rwpi.sh`, which the Feather's suite checked before); register constants and pin-mux settings against
NXP's device files and PJRC's pin table; the SD driver against QEMU's own
uSDHC and SD card models; the LPUART, LPI2C, LPSPI and GPIO drivers
against register models; and the Teensy's exact programs in QEMU in a
memory map the size of the Teensy's.

### The register-model driver tests

An emulator's clock stands still while code runs. A driver that reads a
counter, computes, and writes a compare register always wins the race in
an emulator and can lose it on a chip. That is how `sleep` came to hang
on the first real Feather although every emulator test passed.

So the i.MX RT drivers are also run, unchanged, in a QEMU image in which
their register-access functions are swapped (through `mkroot.sh`) for
**models written in Adder** (`tests/imxrt/models/`), with a clock that
moves. (The retired Feather's RTC and UARTE models, in which time passed
at every register access and an interrupt could be delivered late by a
chosen amount, and the old faulty drivers they had to fail on, are in
the tag `feather-legacy`.) Their limits are stated: **the models are the author's reading of the
product specification, not the chip.** They show that a driver does what
that reading asks.

### What emulators cannot show

* real time: baud rates, oscillator accuracy and start-up, how late an
  interrupt really is;
* what a peripheral does in the cases its manual leaves open;
* the bootloader or boot ROM (Renode and QEMU start the image directly);
* current;
* electrical behaviour, and anything analogue;
* a peripheral's real FIFO depths and error behaviour.

Both faults found on the first real Feather were of these kinds: a
bootloader that silently dropped the end of the image, and the RTC
compare race.

## 16. State of things

At commit `62f77a5` (version 0.7, 2026-11-28): a snapshot. Its Feather
column is a record; the Feather is retired since 2026-12-05.

Legend: **E** emulator-tested (QEMU for the two QEMU boards, Renode for
the Feather image) · **H** run on the real board · **M** tested against
a register model or an emulator's device model · **–** does not exist on
this board. Words instead of a letter say what the situation is.

| Feature | QEMU M7 | QEMU M4 | Teensy 4.1 | Feather nRF52840 |
|--|--|--|--|--|
| Boot to the shell prompt | E | E | builds; never run | E, **H** (0.7, both UART drivers) |
| Programs from `/bin`, pipelines, redirections | E | E | E in QEMU with the Teensy's memory sizes; never on the board | E, **H** (milestone-3 image) |
| MPU isolation, a faulting process ended (139) | E | E | same MPU code; never on the board | E, **H** (milestone-3 image only) |
| Ctrl-C | E | E | untested | E; not recorded as run on the board |
| Timers: `sleep`, background jobs | E | E | untested | E, **H** (0.7) |
| Tickless idle | E | E | M (GPT1 register model), WAIT mode with ERR050143's workaround; never on the board | E, **H** (2026-12-02: 10.9 wake-ups a second at the shell) |
| CPU clock levels and the governor | E (a recorded four-level table) | E | M (CCM/DCDC model checking every write's order); never on the board | one level (64 MHz) |
| Screen power (dim, blank, backlight PWM, touch monitor mode) | – | – | M, E (kit system test with Flick) | – |
| DC/DC, crystal policy | – | – | – | **H** (2026-12-02: DC/DC read back, the crystal held with USB) |
| `suspend` | E (time-keeping only) | E | not implemented | E; not run on the board |
| Files in `/` (tmpfs) | E | E | E in QEMU with its sizes | E, **H** |
| PSRAM as program memory and file data; `/proc/blocks`, `free` by pool (2026-12-03) | the arena's two ranges in the kernel tests | – | M (FlexSPI2 model: PJRC's sequence and values), E (QEMU with a stand-in below the arena: placement, flick and play running there); never on a chip | – |
| The phone: `phoned` and `/phone`, `phone`, `sms`, flick's Phone and Messages (2026-12-14; [`phone.md`](phone.md)) | E (an emulated modem on UART3, `/dev/eia2`) | E | E in QEMU (the kit system with flick, the modem on a fourth UART); no modem and no line for one on the board | – |
| A heap in pieces: `hmicro_piece`, the allocator's chain, `hmicro_heap` and the shell's arrays in a piece when the block cannot grow (2026-12-14) | E (five pieces a process) | E (one piece, grown in place) | E in QEMU with its memory, with and without the PSRAM stand-in; never on the board | – |
| Data cache on, RAM write-back (2026-12-03) | – | – | M (a model of the M7's cache registers: the enable and clean sequences); never on the board | – (no cache) |
| Programs from any file system: the board note, `/sd/bin` on `PATH`, refusal with a reason (2026-12-03) | E (the RAM-disk card) | E | E in QEMU with its memory (card, `/tmp`, installed with `cp`) | E (`/tmp`); see [`boards/feather-nrf52840.md`](boards/feather-nrf52840.md) for the board |
| Files on flash: norfs at `/n/flash`, `/dev/flash`, `mkflashfs` | E (RAM chip model, power cuts at every write) | E | M, E since 2026-12-12 (the chip's last 252 KB: the driver and the code that programs the chip against a model of FlexSPI1 and the chip, the kit's image with `/etc` on it across restarts: [`flash.md`](flash.md) section 10); never on the board | M (QSPI register model), E (Renode with this tree's chip model), **H** with the build before the merge into 0.8 (`5ed0536`): format, persistence across resets and a reflash, 360 rewrites, a full device; a real power cut during a write not tried |
| hmfs ([`fs.md`](fs.md)): the card's `/sd/hamnix.fs` at `/n/card`, `mkhmfs`, `fsck`, `mkflashfs -t hmfs` | E (flash and card models, power cuts at every write; the card across runs, the emulator stopped dead mid-write) | E | builds (kernel text +47 KB); never on the board | – |
| FAT at `/sd` | E (RAM disk) | E | M (QEMU's own SD models); **H** 2026-12-11 (a 32 GB card read and written) | – |
| Directories removed on the card (`rmdir`, `rm -r`), FSInfo's free count kept (2026-12-12) | E (`tests/sd/rmdir_card.py`: fsck.fat without a word) | E | the same code; not on the board | – |
| A card pulled, put in, changed while running (2026-12-12) | E (`tests/sd/swap_card.py`: the RAM disk as a socket, changed through QEMU's debugger port) | E | M (the SD driver against QEMU's SD card model: eject and change of medium); not on the board | – |
| `/proc` | E | E | untested | E, **H** (`version`, `console`) |
| GPIO as files | E (emulated pins) | E | – | E, **H** (files listed; the blue LED and the user button confirmed by eye) |
| Pin changes as files (`/dev/gpioev`), `/dev/ticks` | E (emulated pins) | E | – | E (Renode's GPIOTE model); not run on the board |
| PWM, servos, ADC, SPI, second UART as files ([`devices.md`](devices.md)) | – | – | – | E (this tree's own models of PWM, SAADC, SPIM, UARTE); **never run on the chip** |
| Namespaces: `bind`, `unmount` | E | E | untested | E, **H** (`bind /proc /tmp`, `ls`, `unmount`; one-byte image) |
| Namespaces: unions, `ns { }`, `rfork` with a private namespace, `/proc/<pid>/ns` | E | E | untested | E; **not confirmed on the board** |
| 9P: a server on the device (`exportfs -s`, `mount /srv/...`) | E | E | untested | E, **H** (two users of one mount) |
| 9P: the device's tree from a PC over the console (`hm9p.py`) | E | E | untested | E, **H** (`ls`, `cat`, `write`, `put`, `get`; both UART drivers; the `exportfs -t 3` silence timeout) |
| 9P: a PC directory mounted on the device (`hm9pd.py`) | E | E | – (no second serial file) | over the USB `9p` line (`/dev/usb/9p`): not tried |
| USB device functions ([`usb.md`](usb.md)): serial, 9p, drive (mass storage), mtp, net (CDC-NCM), ecm; `/dev/usb/ctl`, `usb`, `/etc/usb.conf` | – | – | M (2026-12-04: `soc/imxrt1062/usbdc.ad` against a register model of the RT1062's controller: the driver alone, and the whole system in QEMU with a Python host running the Feather's class tests unchanged; full speed; never on the board) | E (Renode: this tree's controller and host model), **H** (2026-12-02: every function with the PC's own tools: lsusb, a mounted disk, gvfs MTP, `ping` over NCM and ECM, `hm9p.py` on the 9P line) |
| A card exported over USB (`/dev/sd/data`: `/sd` taken away while open) | E (kernel tests) | E | builds, and the drive function is model-tested with usbdisk's RAM disk; the card's export not run | – (no card) |
| Notes, `/proc/<pid>/ctl` | E | E | untested | E, **H** (`notetest` 10 of 10; `stop`, `start`, `kill`; a note written to `/proc/N/note`) |
| `/dev/kmesg`, `/proc/N/syscall` and `trace`, `/proc/N/mem`, `hang` (2026-12-04; section 5.6a) | E | E | builds; not run in QEMU with its image | E (Renode session); not run on the board |
| Names: `/etc/ndb`, `/net/cs`, `/net/dns`, dial by name (2026-12-04; [`net.md`](net.md) 2a) | – | – | M (`net_test.py` over the USB model) | E (Renode `net_test`: 51 of 51); not run on the board |
| Threads in a process (`thr_create`, semaphores, `threadint`, the stack guard, exits, faults and notes for the process, `/proc/N/threads`; section 6.7) | E | E | E in QEMU with the Teensy's image (kit system session) | E, **H** (2026-12-03: `thrtest` 15 of 15) |
| netd's reader thread instead of netrx | – | – | M (the USB system test's `net_test.py` over CDC-NCM, 2026-12-04) | E (Renode `net_test`: 34 of 34 then, 51 since the names), **H** (2026-12-03: DHCP, `ping`, a TCP stream; 28 KB block, no netrx) |
| 9P: many requests at once, `Tflush`, more mounts, `/proc/9p` (`p9test`) | E | E | E in QEMU with the Teensy's image (`p9test 1 2`: two waiting reads, two servers, late in the kit session; since 2026-12-04, with 6 KB kernel stacks) | E (Renode session), **H** (2026-12-03: `p9test 1`, 9 of 9) |
| 9P authentication (`exportfs -a`, `hm9p.py --key`) | E | E | untested | E (Renode `host_test`), **H** (2026-12-03: a listed key attached, another key and no key refused) |
| 9P across machines over TCP: `mount ADDRESS`, `srv ADDRESS`, `cpu` (`tools/hmcpu.py`), `fauth`, raw streams (2026-12-04) | E (the MPS2's LAN9118 on QEMU's user network: `net9p_test`, 27 checks) | E | E in QEMU with its USB driver against the controller model (`net9p_usb`, 29 checks); never on the board | E (Renode, the USB network function's frames relayed to passt: 29 checks; a cpu session leaves 9 KB of kernel heap); never on the board |
| 9P between machines encrypted ("hamnix-9ps v1", 2026-12-12): the exchange (`lib/p9s.ad`), netd's records, the server's key kept, no way down, authentication v2; 9P through ssh (`hm9p.py --ssh`) | E (`net9p_test`, 61 checks, with QEMU's capture of the wire searched; `sec_pc_test`, 40 checks on the PC; the known answers) | E (51 checks: no ssh in that image) | E in QEMU with its USB driver against the controller model (`net9p_usb`); never on the board | not built for it (legacy) |
| Pipelines that always finish (the 2026-12-04 hang fix; `tests/shell/pipestress.py`) | E (63,000 typed one by one, 20,000 loop turns) | E (15,000 typed, 20,000 loop turns) | untested | E (Renode: 5,000 typed, 10,000 loop turns), **H** (2026-12-04: 2,500 typed, 500 loop turns) |
| Services | E | E | untested | E; **starting a service not confirmed on the board** |
| Out-of-memory reserve | E | E | untested | E, **H** (refusal, recovery with `rm`, 14 background jobs refused cleanly) |
| The editor (`vi`) | E | E | untested | E; not run on the board |
| Adder compiled on the device: `adderc` (2026-12-13; registers and growing tables 2026-12-14, [`onboard-compiler.md`](onboard-compiler.md)) | E | E (float64 in software) | E in QEMU with its memory and PSRAM; the first version on the board 2026-12-13 (hello, two test programs), this one not | – |
| Display and keyboard stacks | E (fake panel, chip model) | E | – | – |
| SHT4x sensor as files | E (emulated sensor) | E | – | – |
| UART receive, DMA driver | – | – | – | M, E, **H** |
| UART flow control: XON/XOFF, RTS | – | – | – | E (XON/XOFF), M (RTS); not run on the board |
| `halt` (reset) | E | E | untested | E; on the board `halt uf2` was tried and **does not work** with bootloader 0.2.6 |
| Current draw | – | – | never measured | never measured |

"Untested" in the Teensy column means: the code is board-independent and
passes on the QEMU boards, the Teensy image is built from it, and nothing
has checked it in that image. The Teensy 4.1 has never been powered with
this system.

For the Feather, "H" entries are from the lists in
[`boards/feather-nrf52840.md`](boards/feather-nrf52840.md). Notes, `ctl`,
the timeout, out of memory, two users of a mount and the LED and button
by eye were confirmed in a later session the same day and are recorded
there as reported, without a transcript. Where an
entry says "milestone-3 image", the feature was seen on the board with
that earlier image and has not been typed again with 0.7.

## 17. Limits worth knowing

These follow from the design above; the README has the full list.

* **How long a name may be.** A path is 255 bytes at most, the whole of
  it, as it is typed (a few bytes less where a mount point's name is
  shorter than what it stands for: in practice a directory and a name of
  248 bytes together always work). A name, one part of a path, is 255
  bytes in the RAM file system, 255 bytes on the card's FAT (the card
  holds 255 UTF-16 units; a longer name a PC wrote goes by its 8.3 name), 255
  bytes in hmfs (`/n/card`, a flash made with `mkflashfs -t hmfs`), 63 in
  norfs (the flash's default). Past either limit every tool and the
  shell's redirections end with a status that is not 0 and say "too
  long"; nothing is made, no file of a cut name either
  (`tests/shell/names_test.py`: cp, `>`, touch, mkdir and mv with names of
  74 to 300 bytes on `/tmp`, `/sd` and `/n/card`; emulator only). Until
  2026-12-16 a redirection to a path of more than 255 bytes made a file
  of the path's first 255 bytes and ended with status 0; a name of more
  than 255 bytes was refused as "bad address"; `cat` of a directory whose
  name had more than 125 bytes printed nothing, and the plumber, Files and
  the editor took a file whose name had more than 61 bytes for one that is
  not there (their stat buffers of 128 and 192 bytes: see "A stat buffer
  too short", below);
  `grep` with a pattern of 60 characters ran out of its stack (the matcher
  called itself three deep for every character; a text now costs none);
  flick's Music left a file whose name had more than 53 bytes out of its
  list, and read only the first 511 bytes of the folder's listing (it
  lists names of 255 bytes now, sixteen files and 976 bytes of paths in all, and
  says so in a notification when files are left out; later that day it
  lists every file, and Audiobooks' names are whole:
  [`flick-micro.md`](flick-micro.md), sections 6b and 6c). Audiobooks
  (books, a book's files, a file's chapter marks) and Files list any
  number since 2026-12-17, each a window of its order read again from the
  card as it scrolls (sections 6c and 6d there; until then 12 books, 48
  files, 32 marks and 64 entries, and how many more there were was said;
  emulator only). `play -i` lists every chapter mark of a file (the
  tag's first 32 until 2026-12-17, without a word about the rest).
* **Names outside ASCII** (2026-12-17, emulator only). A name is bytes,
  UTF-8 by convention, and its limits are bytes: 255 (an accented letter
  is 2, a CJK character 3, an emoji 4: 85 CJK characters, 63 emoji). The
  RAM file system, hmfs, norfs, 9P and `exportfs` pass the bytes through
  as they are; what speaks another encoding converts at its edge, with
  `lib/utf8.ad`: the card's FAT (UTF-16 long names, code page 850 short
  ones, above), `mtpd` (MTP's UTF-16 strings, [`usb.md`](usb.md)), ID3 tags
  (`lib/mp3/probe.ad`: ISO-8859-1, UTF-16, UTF-8 into UTF-8). On the PC,
  `tools/hm9p.py` and the FUSE mount keep a device's name that is not
  UTF-8 as its bytes (Python's surrogateescape), so it round-trips. The
  shell's glob takes `?` for one character and names of 255 bytes (127
  until then: a folder with one name of 43 CJK characters refused every
  glob in it); Tab completes them, never to half a character; the line
  editor counts a character one column, an East Asian wide one two, as a
  PC's terminal draws them (8.6b). On the panel: the font
  (misc-fixed 6x13) has ASCII, Latin-1 and a few signs; any other
  character is a hollow box, one cell, in flick's lists, the editor and
  the terminal (which showed '?' for anything outside ASCII); a name cut
  with "..." is cut at a character (flick-micro.md, 1a).
  **Order**: names compare by their bytes, unsigned, so UTF-8's order is
  the characters' order (Z before a before É before 日 before an emoji):
  `ls`, `sort`, mtpd's listings (the folder's order). flick's Files and
  Music ignore the case of ASCII letters first, then bytes; Audiobooks
  that too, with runs of digits as numbers. A glob's matches come in the
  folder's order, not sorted. Checked by `tests/utf8` (the conversions
  against Python's codecs), `tests/sd/utf8_card.py`,
  `tests/shell/names_test.py` (every file system), `tests/9p/pcmount_test.py`
  (FUSE), `tests/usb/usb_fn_test.py` (MTP, on `/tmp` and on the card), `tests/imxrt/kitutf8.sh` (the
  kit's screens).
* **A stat buffer too short for the record** gets the record's beginning,
  as much as it holds, and the call returns that many bytes; the first two
  bytes say the size of the whole record less themselves, as always. So
  `size + 2` greater than what the call returned means "not whole", and
  asking again with `size + 2` bytes gets all of it. That is Plan 9's rule
  and a little more: Plan 9's stat(2) returns the two bytes alone ("the
  return value will be BIT16SZ and the two bytes returned will contain
  the initial count field of the returned data; retrying with nedir equal
  to that value plus BIT16SZ should succeed"), and a buffer of two bytes
  gets exactly that here. The more is for the callers that want the kind,
  the mode or the length and ask with 128 or 192 bytes (`cat`'s "is a
  directory", the plumber, Files, the editor): those fields are in the
  first 41 bytes. Nothing returned is other than the record says: the
  name's length at byte 41 is the whole name's, of which the buffer may
  hold a part. The same for a file of the kernel's own file systems and
  for one on a 9P mount (`fs/hvfs.ad` `_stat_encode`, `fs/p9c.ad`
  `p9c_stat`), since 2026-12-16; emulator only. The kernel tests try 1,
  2, 64 and 511 bytes on the RAM file system; over 9P, whole records
  (`ls -l` of long names on a mount) and, since `exportfs` serves paths of
  255 bytes (later that day), a short one: `cat`'s 192 bytes for a
  directory whose name has 200 bytes on an `exportfs` mount, "is a
  directory" (`tests/shell/silent_test.py`). For a few hours
  before, the kernel's own file systems cut the name and wrote a record
  that looked whole (a caller could not tell), and a 9P mount refused the
  stat; before that all refused, and a file with a long name was "not
  there" to those callers. 512 bytes hold every record; `exportfs` asks
  with 400 (43 bytes, a name of 255, three user names).
* **What is said, not cut** (the sweep of 2026-12-16, emulator only;
  `tests/shell/silent_test.py`). Each of these took less than it was given
  and ended with status 0:
  a builtin as a stage of a pipeline (`echo $big | wc`, `printf`, any
  other) ran before its reader did and could not wait for it (`rfork` is
  vfork), so the pipe's 4096 bytes were all it could write: what came after
  was dropped. For a few hours that was said ("pipe full: a builtin in a
  pipeline writes 4096 bytes at most", status 1); later that day it was
  fixed: such a stage writes as much as it has ("A pipeline's stages that
  the shell runs", below).
  A redirection that cannot be opened says the kernel's reason whatever it
  is ("redirect: cannot open output file: flash: name too long (63
  characters)", "... directory does not exist", "... is a directory");
  three reasons were passed on and the rest ended as "cannot open output
  file". `export` of a thirty-third variable, or of a name of more than 31
  or a value of more than 191 bytes, is refused aloud with status 1 (the
  variable was not set, or was set cut). A glob whose last part has more
  than 127 bytes is refused ("command NOT run"; it was cut and matched
  other files). `cp -r`, `exportfs` and `mtpd`: under "How large a
  directory may be". In flick: Music and Audiobooks (their sections),
  Files' whole names and its "path too long", the editor's refusal of a
  path of more than 127 bytes.
  Limits that are still there, each with what happens: a command has 256
  words on the Teensy (2048 in QEMU; "argv: too many arguments ... command
  NOT run"); a word made of several parts 1023 bytes, a line 2047 (both
  refused aloud); the history keeps the last 48 lines or 4 KB (older ones
  go, by design); flick keeps the last 6 notifications, 71 characters each
  (a longer one ends in "..."; a seventh pushes the oldest out) and 6
  terminals ("6 terminals are open"); the editor 16 KB of text (a longer
  file is opened read-only with a message); the names a PC gives
  `mtpd` 254 characters, an MTP string's most (63 until 2026-12-17; a
  name too long for the file system is refused, never cut); `exportfs` a path of 255 bytes, the
  system's (127 until later that day, and an entry with a longer path was
  left out of a directory read without a word; now an entry whose path is
  longer than the system's, a name made on a PC on the card, is left out
  and `exportfs` says so on its error output, unless that is the 9P line
  itself, `exportfs` on the console); the plumber's ports 8 messages
  (the ninth send fails aloud). A shell function as a stage of a pipeline
  (`f | wc`), seen as a hang: next point.
* **A pipeline's stages that the shell runs** (since 2026-12-16, emulator
  only; `tests/shell/silent_test.py`). A built-in command as a stage
  (`echo $big | wc`, `history | grep x`) runs in a child of the shell
  that the shell waits for (`rfork` is vfork); a function of the language
  (`f | wc -l`, `cat log | f a b`) is called by the shell itself, with the
  stage's words as its arguments (str) and the stage's standard input and
  output (`print`, `input()`, and what it runs: `echo`, `ls`,
  another pipeline). Either runs to its end before the shell can start
  anything else, so `run_pipeline` (hamsh.ad) starts the programs such a
  stage writes to **first**, and then runs it: it writes as much as it
  has while the program reads. Where its output goes to another stage of
  the shell (`f | g`, `echo $x | read v`, or `f | grep x | g`, where `g`
  cannot start until `f` is done) the link is a file, not a pipe:
  `/tmp/.hpipe.PID.N`, written whole, then read, then removed (it takes
  RAM, or PSRAM on the Teensy, as long as the output; such a pipeline
  does not stream). A function's status is what it returns if that is an
  int, else 0; 1 after an exception (its traceback is said), the code of a
  `sys.exit` (which ends the stage, not the shell), 130 after Ctrl-C (and
  the pipeline's status is 130 then). When the stage's reader goes away
  (`f | head -2`, a function that loops for ever) the function is stopped
  without a word, as a program is by the note `sys: write on closed pipe`;
  the shell goes on. A function is a stage only in a pipeline (`f a b`
  alone is still "f is a variable here", and `x = f | wc -l` is the
  expression: `x = $(f | wc -l)`); it is one of `__main__`. A built-in
  command whose name only running a command gives (the old `{ }`
  capture, or a here-document, as the first word) cannot be known before
  it runs, and runs in its turn as before: the pipe's 4096 bytes at
  most, and then "pipe full: its only reader is the shell that waits for
  this" (the kernel lets a vfork child
  sleep on a full pipe only when a process other than its parent reads it,
  `fs/hvfs.ad`). Until 2026-12-16 the stages started in order, so the
  first point held, and `f | wc -l` was the Python expression `f | (wc -
  l)`: `wc` ran with the terminal as its input and waited for it, which
  looked like a hang.
* **How large a directory may be.** As large as its file system lets it
  be: a directory is listed whole whatever its size (since 2026-12-16;
  emulator only). An open directory is read as text, a line for each
  name; the kernel holds one window of that text (`VFS_DIRBUF`, 8 KB, or
  a quarter of that down to 512 bytes when the kernel heap has no such
  piece) and makes the next when the reader gets to its end, from where
  the last one stopped (`fs/hvfs.ad`, `fs/dirsink.ad`): a slot of the RAM
  file system's table, a directory entry's index on FAT, an offset in an
  hmfs directory; a count of entries on norfs, on a 9P server (which is
  read from its start again for every window) and in the kernel's own
  small directories. A directory that fits in its first window (nearly
  all do) costs what it did. In a union a name is listed once: a member's
  name is left out when a member before it has that name (looked up
  there, one lookup for each name of the second and later members).
  `lseek` to an open directory's start reads it again; to its end is
  refused when the listing did not fit in one window (no length is
  known). A directory that changes while it is read: a name that was
  there all the time is read once on the RAM file system, FAT and hmfs;
  where the position is a count, a name may be passed over or come twice
  when names before it go or come (`rm -r` lists the directory again from
  its start after every piece). The tools: `ls` reads the listing as a
  stream and sorts what its memory holds (`LS_LISTBUF`: 16 KB on the
  Teensy, 64 KB in QEMU; 1 KB is built in, so it lists with no memory to
  be had); a directory with more names than that is read once for each
  such piece, and comes out whole and in order all the same. `cp -r`
  reads a directory 1 KB at a time, and says what it does not copy (a path
  of more than 255 bytes, a directory more than 8 deep, what cannot be
  read or made) and ends with status 1 then; the shell's globs,
  `os.listdir` and Tab completion take the whole listing into the shell's
  memory or raise an error; `exportfs` serves a directory in pieces of
  2 KB of names (a path below it is 255 bytes at most, the system's; an
  entry with a longer one, made on a PC, is left out and said on
  `exportfs`'s error output); `mtpd` shows a PC every file and folder,
  however many (its handles are records of an index it keeps in `/tmp`:
  [`usb.md`](usb.md), "mtp"; since 2026-12-17, emulator only: a folder of
  500 files in `tests/usb/usb_fn_test.py`; until then 96 files and
  folders and 1536 bytes of names in all, and it said so on its error
  output when there were more).
  Tested with 900 and 1000 files on `/tmp`, `/sd` and `/n/card`, through
  `ls`, a glob, `os.listdir`, Tab, `cp -r`, `rm -r`, a 9P mount and a
  union (`tests/shell/bigdir_test.py`), and in the kernel tests with reads
  of 100 bytes, a seek back, names removed meanwhile and a union. Until
  then the kernel cut every listing at 8 KB of names (about 400 names of
  20 bytes) and nothing said so: `ls` listed fewer files than there were
  with status 0, or ended with "listing TRUNCATED", or came out unsorted
  when its index had no room; `cp -r` copied the first 1 KB of names of
  each directory and ended with status 0 whatever it left out; a 9P
  client of `exportfs` saw the first 2 KB of names and the PC over MTP
  the first 1 KB.
* **`rfork` is vfork.** Anything where a Unix shell forks and keeps
  running shell code works only as far as that allows (a pipeline's
  stages that the shell runs: above).
* **A process's memory is one block**, fixed at start (unless it moves
  its end with `brk`), readable, writable and executable throughout, and
  at most **five pieces** beside it (one on a core with 8 MPU regions;
  sections 5.3a, 5.3c), readable and writable; one allocation needs one
  free gap of the program arena. Its
  threads share it, each on a stack the program gives it inside the block
  (section 6.7), guarded by 256 bytes. A thread costs a slot of the thread
  table (16 on the Feather, shared with processes) and a kernel stack from
  the kernel heap (`KSTACK_THREAD`: 3.5 KB on the Feather, 6 KB on the
  Teensy). A process's own kernel stack (`KSTACK_DEFAULT`) is 3.5 KB on the
  Feather and 6 KB on the Teensy (16 KB until 2026-12-04; the deepest use
  measured in the kit system session is 2,636 bytes, in QEMU's `make test`
  2,524). Late in the kit session, with the display and the sound running,
  about 76 KB of the Teensy's kernel heap is free (it was 57 KB with 16 KB
  stacks), and every process started from there costs 10 KB less: enough
  for `p9test 1 2`, two reader threads and a second `exportfs`. `exec` is refused while
  other threads run. An `exportfs` that cannot start a worker serves a read
  that may wait itself, and the other requests on that mount wait behind it.
* **Files in `/` are RAM and share the kernel heap.** On the Feather a
  few kilobytes of files is a lot. On a Teensy with PSRAM their data is in
  a quarter of the PSRAM instead (2 or 4 MB, less a 32nd kept for the
  kernel's pipes and 9P messages, which live there too: 5.3b).
* **A program in PSRAM has its stack there too**, and its whole block:
  one MPU region covers a process. The data cache makes that cheap for a
  small working set; a program that walks megabytes runs at PSRAM speed
  (about 40 MB/s by the data sheet).
* **The executable bit is the board note.** A program built before
  2026-12-03, or by another toolchain, has none and is refused; there is
  no `chmod`. A program copied from `/bin` to the card runs from RAM, not
  in place, so it costs its code's size in RAM as well.
* **Nothing may DMA into OCRAM or PSRAM** on the Teensy without cache
  maintenance, now that the data cache is on (TCM is uncached).
* **The shell is the largest user of RAM**: 28 KB at its prompt on the
  Feather (it was 112 KB in version 0.8), 10 KB of that static data and
  8 KB its stack; its arenas and scratch buffers take memory while a
  command needs it and give it back when the command is done
  ([`shell-memory.md`](shell-memory.md)). Measured in Renode, not yet on
  the board.
* **All interrupts have one priority**, console output is polled (except
  the Teensy's UART, through a ring since 2026-12-07), and a
  few critical sections are long (`make irqoff` measures them).
* **9P**: the kernel's client does not authenticate (servers on the device
  can require it: `exportfs -a`), keeps no cache, and has 16 requests in
  flight per connection and 16 connections (the Teensy 8; the Feather 4 and 6;
  `P9C_TAGS`, `P9C_MAX`). Linux's v9fs mount of the device needs root and
  has not been run since the many-requests change.
* **One I2C bus with no driver behind it on the real boards**, no SPI
  files, no ADC or PWM files, no waiting for a pin edge.
* **Nothing persists** across a reset on a board without a card.
