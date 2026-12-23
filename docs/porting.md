<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Porting Hamnix Micro to a new board

Hamnix Micro runs on four boards: QEMU `mps2-an500` (Cortex-M7, the test
machine), `mps2-an386` (Cortex-M4F, `BOARD=qemu-m4`) and `mps2-an505`
(Cortex-M33, Armv8-M, `BOARD=qemu-m33`, emulator only: the groundwork for an
RP2350, [`boards/qemu-m33.md`](boards/qemu-m33.md)), and the Teensy 4.1
(i.MX RT1062, Cortex-M7; on the real board since 2026-12-04). A fifth, the
Adafruit Feather nRF52840 (Cortex-M4F, 256 KB of RAM), is retired since
2026-12-05: the tag `feather-legacy` has its port, which is still the
example of a small board, a second chip family and a bootloader's file
format (UF2) where this note mentions it. This note says what a new board
needs, in the order to write it. The docs in `docs/boards/` say how each
was checked without the board. For how the
kernel uses what a board supplies, read [`handbook.md`](handbook.md)
first (boot: section 4; memory and the MPU: section 5; boards: section
14).

## 1. How a board is selected

`make BOARD=name` looks up `BOARD_DIR_name` in the Makefile and includes
`boards/<dir>/board.mk`. Adder has no include path, so
`scripts/mkroot.sh` builds `build/<BOARD>/root/`, a tree of links to the
sources in which `board` is `boards/<dir>`. Kernel code imports
`board.board`, and its sizes as `board.config`, `board.progs` and `board.shell`.

A board directory holds six files (`devices.ad`, below, is the sixth):

| File | What |
|--|--|
| `board.mk` | `CPU`, `FPU`, `TRIPLE` (clang's, for another architecture: `thumbv8m.main-none-eabihf`), `SOFT_DOUBLE`, `PROG_ABI`, `PROGS_SKIP` (the board's program set), `OPT` (`OPT ?= -Oz` where flash is short), `IMAGES`, `BOARD_ALL` (extra outputs: .hex, .uf2), `PROG_AFLAGS`, `STACK_<prog>` / `STACK_DEFAULT_BOARD`, `LDFLAGS_BOARD` |
| `vectors.S` | `hmicro_vectors` (16 + the chip's interrupt count, aligned to the power of two above its size) and whatever the boot path needs before it: Teensy the FlexSPI boot header, QEMU the reset-only table at 0. Included by `arch/armv7m/startup.S`. Optional `board_reset_early` (define `BOARD_RESET_EARLY`) for work before a stack exists |
| `link.ld` | The memory map, with the section and symbol names of `boards/mps2_an500/link.ld` (`__vectors_start`, `__text_end`, `__data_load/start/end`, `__xbss_*`, `__bss_*`, `__stack_top`, `__fault_stack_top`, `__heap_start/end`, `__prog_start/end`, `__user_start/end`, `__ramdisk_*`) |
| `board.ad` | The board functions below |
| `config.ad`, `progs.ad`, `shell.ad` | The board's sizes: kernel tables and stacks, programs' buffers, the shell's arenas (section 6). Every board defines the same names; start from a copy of the nearest board's |

## 2. The board functions (`board.ad`)

| Function | Purpose |
|--|--|
| `board_name`, `board_cpu_hz` | banner, delays |
| `board_init_early()` | after `.data`/`.bss`, before the console: clear `.xbss` if the RAM is not zeroed at reset, watchdogs off, interrupts off, caches, a sign-of-life LED |
| `board_console_init`, `_putc`, `_rx_irq_enable`, `_rx_ready`, `_getc`, `_rx_irq_ack` | the UART. Transmit polled with a time limit; receive by interrupt into the line discipline (`drivers/tty/console.ad`, whose handler is `uart0_rx_handler`: put it at the UART's vector) |
| `board_tick_start(hz)` | start a periodic interrupt that calls `systick_handler()` `hz` times a second (SysTick on the QEMU boards, GPT1 on the Teensy; the retired Feather used its RTC1, because SysTick stops in WFI there) |
| `board_systick_csr`, `board_systick_reload` | SysTick settings (`kernel/systick.ad`, `board_tick_start` on SysTick boards) |
| `board_mpu_code_*`, `_kram_*`, `_xram_*` | MPU regions 0, 2 and 3: code (read-only), kernel RAM, large RAM; each a power of two aligned to itself (PMSAv7). On a PMSAv8 MPU any multiple of 32 bytes, but disjoint from everything a process is given: the code region ends where `/bin` begins, the kernel's RAM where the program arena begins; xram size 0 leaves region 3 to a piece |
| `board_mpu_extra()` | regions 8.. (only where the MPU has 16 regions) |
| `board_mpu_xip_rbar/rasr`, `board_xip_lo/hi` | the flash window programs run from in place, region 4 while a process runs; all 0 when programs are copied into RAM. On PMSAv8 the two words are RBAR and RLAR |
| `board_storage_init()` | register the block device `/sd` is mounted from, or -1 |
| `board_code_loaded(base, size)` | after code was written to RAM (I-cache invalidate on the M7) |
| `board_late_init()` | after `kernel_init`: the boot report (clocks, chip id), the heartbeat thread |
| `board_halt(code)` | last call before the reset: flush the UART; for a code other than 0, signal it and stop |
| `board_cpu_name()` | for the banner |
| `board_console_rx_throttle(level)` | flow control of console input. 1: the input ring is half full, ask the sender to stop (XOFF, RTS) but keep taking bytes unless the sender stops within a byte; 2: the ring is nearly full, stop taking bytes from the UART (an emulator back-pressures; hardware without a flow-control line overruns); 0: let the sender go. A board may treat 1 like 2, or do nothing. In wire mode (9P on the console) only 2 and 0 are used |
| `board_console_tee(c)` | every console byte, for a display; empty without one |
| `board_tick_stop_for(ticks)`, `board_tick_resume()` | tickless idle (docs/power.md); return 0 to keep the periodic tick |
| `board_suspend(ms, sources, res)` | suspend; return 0 when not supported |
| `board_display_start()`, `board_input_start()` (in `devices.ad`, imported as `board.devices` by the system image) | put the console on a display / attach a keyboard (docs/display-input.md); return -1 without one |
| `board_devices_start()` (also in `devices.ad`) | register the board's device files under `/dev` (docs/devices.md): its GPIO pins (`gpiofs_set_board`, `gpiofs_add`), sensors, anything a driver exposes with `devtree_add`. Every board gets `/dev/power/ctl`, `/dev/consctl` and `/dev/i2c/0` without doing anything; a second serial port becomes a file with two functions and `devtree_add` (`drivers/tty/cmsdk_eia.ad` is the QEMU boards'), and is then a line for 9P (`srv`, docs/9p.md); an I2C controller driver is made the bus's back end with `i2c_set_controller` |

## 3. A new board on a chip family Hamnix Micro knows

Example: another i.MX RT1062 board.

1. Copy the closest `boards/<dir>/` and add `BOARD_DIR_<name>` to the Makefile.
2. **Memory map** (`link.ld`): where the boot ROM or bootloader starts the
   image and what it must not overwrite; RAM regions; where the kernel
   heap and the program arena go. The arena's blocks are k/8 of
   power-of-two regions aligned to their size, so place `__prog_start` so
   that the biggest program (the shell) gets its boundary.
3. **Pins**: console TX/RX, LED. Use the vendor's pin table or variant
   file, and record the extracted facts as the Teensy's checks do
   (`tests/imxrt/teensy41_pins.txt`).
4. **Clocks**: start what the console's baud rate needs. Report what you
   found instead of assuming.
5. **Sizes**: `make BOARD=x`, then `llvm-size` on the kernel and on
   `build/x/user/*.elf`. Where they do not fit, lower the sizes in the board's `progs.ad` and `shell.ad` (section 6).
6. **Image format**: the boot header or the bootloader's file format
   (.hex for the Teensy loader; the retired Feather's .uf2 for Adafruit's
   bootloader: `scripts/mkuf2.py` in the tag `feather-legacy`).
7. **Checks** under `tests/<family>/`, wired into a `make test-<family>`:
   register constants against the vendor header (`tests/imxrt/check_regs.py`),
   pins, the image against the boot rules,
   and the image itself in an emulator if one models the chip (Renode has
   many: `platforms/cpus/`), else the drivers against register models
   (`tests/imxrt/drvtest.sh`).

## 4. A new chip family on ARMv7-M (Cortex-M3/M4/M7)

1. **`soc/<family>/`**: drivers for the IP blocks (UART, GPIO, timer), each
   function taking the instance's base address; and `soc/<chip>/soc.ad`:
   addresses, IRQ numbers, clock start, watchdog, chip identity. Tag every
   upper-case constant `# hdr: <vendor header symbol>` or
   `# unchecked: <why>` so a checker can compare it.
2. **CPU and FPU** in `board.mk`. The Adder target is
   `thumbv7em-none-eabihf` for both the M7 and the M4F; only clang's
   `-mcpu`/`-mfpu` change. The `.S` files pick `.cpu`/`.fpu` by
   `HMICRO_CPU_M4`. A third CPU there needs one more `#ifdef`.
3. **No double-precision FPU** (M4F: fpv4-sp-d16): `SOFT_DOUBLE := 1`
   links compiler-rt's `__aeabi_d*` into the kernel and every program. The
   hard-float calling convention stays: doubles are still passed in d0-d7,
   which exist as register pairs. Check that no `v*.f64` arithmetic is
   left (`tests/m4/run_all.sh` checks that for the QEMU Cortex-M4F).
4. **MPU**: count the regions (`MPU_TYPE.DREGION`). The kernel's plan uses
   0..7, so an 8-region MPU (M3/M4, some M7) leaves nothing for
   `board_mpu_extra`. The PMSAv7 rules are the same on M3/M4/M7. On an M7 with
   caches, cover unanswered address ranges with no-access regions (it reads
   speculatively). The M3/M4 do not need that.
5. **Little RAM** (under ~512 KB): `PROG_ABI := rwpi` (section 5) and smaller
   sizes (section 6).

## 5. Programs: PIE or RWPI

`PROG_ABI=pie` (default): a program is a position-independent executable
whose code and data move together. The loader copies all of it into the
process's block and applies `R_ARM_RELATIVE` relocations. Simple, but every
program's code sits in RAM: the shell's 200 KB of code alone is more than
a small board can spare.

`PROG_ABI=rwpi` (the Teensy; the retired Feather): programs are compiled `-fropi -frwpi`. Code
and constants reach each other PC-relative; writable data is reached
relative to **r9**, the static base. `user/rt/prog_rwpi.ld` links code at 0
and data at the marker address 0x40000000 (an `ET_EXEC` with two
`PT_LOAD`s). The loader (`kernel/proc.ad`, `_load_rwpi`):

- if the file is in the ROM table and its code lies inside the board's
  flash window (`board_xip_lo/hi`, 8-byte aligned), runs the code **in
  place**; otherwise copies it into the block above the data;
- copies the data segment's initial values, clears bss, heap and stack;
- starts the program with r9 = the data's address: in the first context
  frame for `spawn`, and through `Thread.svc_regs` (with `exec_new` set), which `syscall_trampoline`
  loads into r9 on the way out, for `exec`.

The kernel itself is built without RWPI. It treats r9 as an ordinary
callee-saved register and so preserves a program's r9 across every call
and interrupt. An RWPI program cannot have absolute pointers in
initialised data (they would need a relocation); the build check refuses
them. The C test program `crel` is skipped for that reason.
`board_mpu_xip_*` opens the flash window to processes read-only and
executable (MPU region 4), and `uok` lets a process pass pointers into it
(string constants live there).

## 6. Size knobs

Static arrays are real memory from boot, so sizes are compile-time
constants, and each board names its own: `boards/<dir>/config.ad`
(kernel), `progs.ad` (programs) and `shell.ad` (the shell), imported by the
sources as `board.config`, `board.progs` and `board.shell`. The ones that
matter, with the values of the retired 256 KB Feather for a small board:

| File | Knob | QEMU / Teensy / Feather (legacy) |
|--|--|--|
| `kernel/sched/core.ad` | threads, kernel stack per process, reaper stack | 32 / 32 / 16; 16 / 16 / 3.5 KB; 8 / 8 / 2 KB |
| `kernel/proc.ad` | exec argument buffer | 4 / 4 / 1 KB |
| `kernel/pipe.ad` | pipe buffer | 4 / 4 / 1 KB |
| `fs/tmpfs.ad`, `mm/page_alloc.ad` | files in /, chunk size, longest name | 1024 / 128 / 32; 4 / 4 / 1 KB; 255 / 255 / 63 characters |
| `link.ld` | `__stack_size`: the handler stack (the boot code runs on it first) | 16 / 16 / 2 KB |
| `fs/hvfs.ad` | directory listing snapshot (the limit: a listing is cut down to its length once made); open files in the system | 8 / 8 / 2 KB; 64 / 64 / 32 |
| `fs/ns.ad` | bytes of one namespace's mount table (it grows by 64 as binds are made; docs/namespaces.md) | 4 / 4 / 1 KB |
| `fs/p9c.ad`, `user/progs/exportfs.ad` | one 9P message: the kernel's buffer per mounted server, exportfs's two buffers | 8216 (4120 for the kernel's when its buffer is on-chip: no PSRAM) / 8216 / 1048 bytes |
| `init/main.ad` | init thread stack | 16 / 16 / 3 KB (2 KB above its guard) |
| `user/hamnix/hamsh.ad` (`shell.ad`) | the shell's static buffers; its arenas are a heap with start sizes and limits per board ([`shell-memory.md`](shell-memory.md)) | 215 KB / see `shell.ad` / 10 KB static, 6 KB of heap at the prompt |
| `board.mk` | `GROW_hamsh`: the largest block the shell may grow to | 2 MB / 448 KB / 128 KB |
| `board.mk` | `GROW_sort`, `GROW_vi`, `GROW_cp`, `GROW_ls`, `GROW_exportfs`: the largest block of the programs whose memory is their input's (`hmicro_heap`, [`shell-memory.md`](shell-memory.md) section 7) | 2 MB, 6 MB, 128, 128, 64 KB / 256, 256, 64, 64, 64 KB / 32, 32, 16, 8, 16 KB |
| `shell.ad` | `SH_SB_EMERG_WORDS`: the one static scratch buffer of the shell, as large as its largest line buffer | 16 KB / 16 KB / 1 KB |
| `lib/regex.ad`, `user/hamnix/grep.ad`, `ls.ad`, `lib/passwd/passwd.ad` | grep's tables, ls's listing, the passwd table | the boards' `progs.ad` |
| `board.mk` | `STACK_<prog>`, `STACK_DEFAULT_BOARD` | 64 / 32 / 8 KB for the shell |

**Flash is a knob too.** `OPT` is the optimisation level for everything
in the image (default `-O2`), given to clang and to the Adder compiler
alike: clang compiling a `.ll` takes `minsize`/`optsize` from the IR, so
only host_ac's `-Oz` makes the Adder code small. The retired Feather set
`-Oz`, which halved its kernel (228 KB to 127 KB) and took a fifth off
`/bin`, because its bootloader dropped everything at or above 0xAD000;
since the compiler is given it too (2026-12-03) the kernel was another
47 KB smaller.  No board on main sets it now. `-Oz` makes LLVM call
`__aeabi_llsl`, `__aeabi_llsr` and `__aeabi_lasr` for 64-bit shifts; they
are in `arch/armv7m/aeabi.S`. `PROGS_SKIP` names the programs a board's
`/bin` leaves out. Print the sizes with `llvm-size -A build/<board>/hmicro.elf`
and `ls -l build/<board>/user`; a hard limit belongs in the link
(`ASSERT` in `link.ld`) or a check of the image (`tests/imxrt/check_boot.py`
checks the Teensy's).

Measure, do not guess. `cat /proc/stacks` shows the high-water mark of
every stack on a running system: the handler stack (filled with a pattern
at reset and again when the first thread starts, so the boot code's depth
and the handlers' are both there), every thread's kernel stack, every
process's own, and the most any ended process used. `cat /proc/meminfo`
shows the kernel heap, its largest free block, what files hold of it, and
the program arena with its largest gap. The retired Feather's stack sizes
were chosen that way, with the margins written into its `config.ad` and
its document (tag `feather-legacy`).

**The kernel heap is shared** by kernel stacks, pipes and the files in
`/`. `kernel/init.ad` sets a reserve that file data may not take, from
the board's sizes: one kernel stack, one argument buffer and 4 KB
(`mm/slab.ad`). A board with little RAM needs nothing else for a full `/`
to be survivable, but should check with its own session what still starts
then (`make test`, section 10, is the QEMU board's).

**A tick source that can be late** (a counter read in the handler, as the
retired Feather's RTC was) calls `sched_tick_n(n)` once with the number of tick periods
that have passed, not the tick handler `n` times.

**Two drivers for one device**: `BOARD_SWAPS` in a `board.mk` names
`PATH=REPLACEMENT` pairs that `mkroot.sh` applies to the board's build
tree; the Teensy puts its USB controller's driver under the name of the
generic one that way (`drivers/usb/dc.ad=soc/imxrt1062/usbdc.ad`).

## 7. A new architecture: Cortex-M0+ (RP2040) or Cortex-M33 (RP2350)

The arch layer is `arch/armv7m/` (five assembly files: start-up, context
switch and system-call entry, special registers, EABI shims, the user's
`svc` stub) and the compiler target `thumbv7em-none-eabihf`.

**Cortex-M33 (RP2350, ARMv8-M Mainline): done in QEMU** (`BOARD=qemu-m33`,
2026-12-22, emulator only; [`boards/qemu-m33.md`](boards/qemu-m33.md) has the
details). What it took, for the next Armv8-M board:
- Compiler: no Adder change. The IR names no CPU; a board.mk sets
  `TRIPLE := thumbv8m.main-none-eabihf` for clang alone (`ADDER_TRIPLE` stays
  `thumbv7em-none-eabihf`), with `-mcpu=cortex-m33 -mfpu=fpv5-sp-d16`. The
  RP2350's FPU is single precision: `SOFT_DOUBLE := 1` (it also has a
  double-precision coprocessor, DCP, that a later port could use). The `.S`
  files pick `.cpu cortex-m33` by `HMICRO_CPU_M33`. The arch layer
  (`arch/armv7m/`) is otherwise unchanged: PendSV, SVC, the FP context and
  the EXC_RETURN values it uses (0xFFFFFFFD, bits 2 to 4) mean the same in
  the Secure state of an Armv8-M core.
- **MPU: PMSAv8** in `kernel/mpu_v8.ad`, built under the name
  `kernel/mpu.ad` (`BOARD_SWAPS += kernel/mpu.ad=kernel/mpu_v8.ad`), with
  the same names. Base/limit regions in 32-byte steps: a block is as large
  as it needs, 256-byte aligned (`mpu_region_for`, `MPU_ANY_SIZE`: the only
  places the kernel assumed power-of-two regions were the block sizing and
  the placement of growing blocks in kernel/proc.ad; `mm/parena.ad` takes
  any alignment). Overlaps fault, so the regions that grant access are
  disjoint and a guard is a region laid over one that grants access. No
  sub-regions; attributes through MAIR0. A region is switched off before it
  is moved. `MPU_REGIONS_MAX` (config.ad) holds a 16-region core to the
  target's count.
- TrustZone: everything Secure, the SAU off. The vector table has a
  SecureFault entry (7).
- Not used yet: the stack limit registers (PSPLIM/MSPLIM) could replace the
  stack-guard regions 6 and 7 and give a process two more pieces on an
  8-region MPU (the context switch and the system-call entry would set
  PSPLIM with the stack they switch to).
- RP2350 boot: an IMAGE_DEF block in the first 4 KB of flash for the boot
  ROM, XIP flash at 0x10000000, 520 KB SRAM. UF2 family 0xE48BFF59
  (ARM-S). Programs as RWPI running from XIP flash, as on the Teensy and
  the QEMU board.

**Cortex-M0+ (RP2040, ARMv6-M).** The biggest change:
- Compiler: target `thumbv6m-none-eabi` (`-mcpu=cortex-m0plus`), **no
  FPU**, soft float for float32 and float64 (compiler-rt has both), and
  the soft-float calling convention. Adder's lane must emit IR that the
  Thumb-1 back end accepts. LLVM handles the instruction selection, but
  check atomics: ARMv6-M has no LDREX/STREX, so anything lowered to them
  must become interrupt-masked sequences.
- `arch/armv6m/` instead of `arch/armv7m/`: no `BASEPRI` (the kernel masks
  with BASEPRI 0x40 in `switch.S` and `cpu_irq_save`; use PRIMASK), no
  `stmdb`/`ldmia` with high registers (save r8-r11 through r4-r7), no
  `it` blocks, no `cbz` beyond the encodable range, no FP context. The
  PendSV/SVC design carries over. `hmicro_fault_entry` changes (no
  CFSR/MMFAR: the M0+ reports only HardFault).
- MPU: the RP2040's M0+ has the optional **8-region PMSAv6** MPU, close to
  PMSAv7 (power-of-two regions, sub-regions from 256 bytes). `kernel/mpu.ad`
  works as is apart from the attribute bits.
- No 64-bit multiply instruction: more `__aeabi_lmul` calls, and
  `rt.ad`'s divides get slower.
- RP2040 boot: a 256-byte boot2 stage at the start of flash for the QSPI
  chip, XIP at 0x10000000, 264 KB SRAM. UF2 family 0xE48BFF56. Programs
  RWPI from XIP flash. Two cores: run on core 0 only.

Both RP chips have a ROM UF2 bootloader. `scripts/mkuf2.py --family` works
for them as it is.
