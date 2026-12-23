<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# QEMU `mps2-an505` (Cortex-M33): the first Armv8-M board

**Emulator only.** `BOARD=qemu-m33` is QEMU's `mps2-an505` machine: an ARM
MPS2 board with the AN505 FPGA image, an IoTKit (SSE-200) subsystem with one
Cortex-M33. It is the groundwork for a Raspberry Pi RP2350 port (two
Cortex-M33s, 520 KB of SRAM, a single-precision FPU, the Armv8-M MPU with 8
regions per security state); there is no RP2350 board yet. What the port
proves already: Hamnix Micro runs on Armv8-M Mainline, with the PMSAv8 MPU
isolating processes, inside an RP2350's 512 KB of RAM.

```sh
make BOARD=qemu-m33 ADDER=../adder            # build/qemu-m33/hmicro.elf
make test-m33 ADDER=../adder                  # the lane (tests/m33/run_all.sh)
qemu-system-arm -M mps2-an505 -nographic -no-reboot \
    -device loader,file=build/qemu-m33/sd.img,addr=0x38200000 \
    -kernel build/qemu-m33/hmicro.elf         # the shell on your terminal
```

## Why this machine

QEMU has four Cortex-M33 machines: `mps2-an505`, `mps2-an521` (two M33s),
`mps3-an524` (two) and `musca-a`/`musca-b1` (two). The RP2350 port starts on
one core, and the an505 is the plain one: one core, the IoTKit memory map
that QEMU's `hw/arm/mps2-tz.c` documents, and the same CMSDK UARTs, timer and
LAN9118 as the other MPS2 boards, so their drivers serve here unchanged.

## Secure state only

The core comes out of reset in the Secure state with the Security Extension.
Hamnix Micro stays there: the SAU is left disabled, so all memory is Secure,
and the IoTKit's memory and peripheral protection controllers (MPCs, PPCs)
let Secure accesses through after reset. The Secure aliases are used:
code at 0x10000000 (the core starts from INITSVTOR = 0x10000000), RAM at
0x38000000, peripherals at 0x50000000. Nothing runs Non-secure; the MPU is
used as a plain PMSAv8 MPU (the Secure one). That is the simplest port, and
an RP2350 port can do the same: its boot ROM enters the image Secure.
SecureFault (exception 7) has a vector that reports it; nothing should raise
it.

## Memory: an RP2350's budget

The machine has a 4 MB code SSRAM, two 2 MB SSRAMs and 16 MB of PSRAM.
`boards/mps2_an505/link.ld` uses:

| Range | What | RP2350 |
|--|--|--|
| 0x10000000, 4 MB | the vector table, kernel code and constants, then `/bin` (the ROM file table), then `.data`'s initial values. Never written: the flash's stand-in | XIP flash at 0x10000000 (4 MB on a Pico 2) |
| 0x38000000, **512 KB** | kernel data, handler and fault stacks, the kernel heap (143 KB), the program arena (288 KB), a 4 KB shared arena | 520 KB of SRAM at 0x20000000 |
| 0x38100000, 1 MB | the flash chip model (`drivers/flash/flash_ram.ad`) | a flash file system's sectors |
| 0x38200000, 2 MB | the RAM disk the harness loads the card image into (`/sd`) | an SD card |

Programs are RWPI (`PROG_ABI := rwpi`): their code runs in place from `/bin`
in the "flash" and only their data and stack take RAM, as on the Teensy.
The kernel test image (`ktest`) is linked with `__hmicro_big_ram` (board.mk
`LDFLAGS_ktest`): its tests are written for 16 MB, so its RAM is the PSRAM
at 0x80000000, laid out as on `mps2-an386`. The system image is the one held
to the 512 KB, and the shell session runs in it.

The sizes (`config.ad`, `progs.ad`, `shell.ad`) lie between the Teensy's and
the retired 256 KB Feather's: 64 files in `/` (344 bytes each, static),
6 KB kernel stacks, 4 KB pipe buffers and 9P messages, 4 KB directory
windows; grep's tables 21 KB (the Teensy's 150 KB), exportfs 4 KB messages;
the shell's arenas start at the Feather's sizes and grow, its stack is
16 KB. At the shell prompt (`cat /proc/meminfo`, 2026-12-23): kernel
`.data` + `.bss` 72 KB, handler and fault stacks 6 KB, 39 KB of the 143 KB
kernel heap in use (25 KB of it kernel stacks), the shell's block 95 KB of
the 288 KB arena: about 212 KB of the 512 KB in use, 300 KB free. Kernel
code is 551 KB and `/bin` 2.0 MB at `-O2` (fits a 4 MB flash; `-Os` would
make both smaller).

## The MPU: PMSAv8

`kernel/mpu_v8.ad` takes the place of `kernel/mpu.ad` on this board
(`BOARD_SWAPS` in board.mk) and offers the same names, so the rest of the
kernel does not know which MPU it has. What PMSAv8 changes, and how the plan
deals with it (the file's header has the region table):

- Regions are a base and a limit in 32-byte steps. A process's block needs
  no power-of-two size or alignment: `mpu_region_for` gives a block of
  exactly the bytes it needs (in 32-byte steps, 256-byte aligned), and a
  growing block is placed where the room behind it can take its growth
  (`MPU_ANY_SIZE`, kernel/proc.ad). On PMSAv7 a block is k/8 of a power of
  two aligned to it.
- Overlapping regions fault where they overlap (PMSAv7: the higher one wins).
  The regions that grant access are disjoint: the kernel's RAM region ends
  where the program arena begins, the code region where `/bin` begins; the
  arena is reached by the kernel through the default map.
- There is no "no access" permission. A guard is a second region laid over
  one that grants access: the kernel-stack guard over the kernel's RAM, an
  in-image thread's stack guard over the shared arena, a process thread's
  over its block. The null-pointer guard (0x00000000, 4 KB: the code SSRAM's
  other alias) is doubled by region 6 while a kernel thread runs, so a
  kernel read of a null pointer faults too; during a process's system call
  only writes and jumps there fault.
- A region is switched off before it is moved: between the base and the
  limit write it is otherwise the new base with the old limit, enabled (found
  here: a guard moved from RAM to address 0 covered the code being run).
- 8 regions are used (`MPU_REGIONS_MAX`), the RP2350's count; QEMU's M33 has
  16. With 8: code, null guard, kernel RAM, **one piece** (region 3; a
  process's heap beyond its block, handbook 5.3a), `/bin` or the shared
  arena, the process's block, the user-stack guard, the kernel-stack guard.
  A process can have one piece, as on an 8-region PMSAv7 core.

## Compiler

No change to Adder was needed. The Adder IR names no CPU, so the board's
`TRIPLE := thumbv8m.main-none-eabihf` is given to clang alone (the Makefile's
`ADDER_TRIPLE` stays `thumbv7em-none-eabihf` for host_ac); clang overrides the
module's triple (`-Wno-override-module`) and compiles for
`-mcpu=cortex-m33 -mfpu=fpv5-sp-d16`. The FPU is single precision:
`SOFT_DOUBLE := 1`, float64 through compiler-rt as on the Cortex-M4F. The
assembly files take `.cpu cortex-m33` / `.fpu fpv5-sp-d16` from
`HMICRO_CPU_M33`. `adderc`, the on-device compiler, is left out of `/bin`
(1 MB of tables, twice the RAM); its Thumb-2 output is Armv7-M code, which an
M33 runs, but that was not tried.

## `make test-m33`

`tests/m33/run_all.sh`: static checks (the objects are Armv8-M Mainline for
cortex-m33, no double-precision FPU instruction, float64 helpers linked, the
PMSAv8 file in the build, the programs RWPI, the system image's RAM inside
the 512 KB), then sections of `tests/run_all.sh` with this machine's
addresses: the kernel tests (all 358 checks: threads, the FPU under
preemption, every MPU fault, processes and their isolation, pieces, the
directory and power tests) and the shell session.

The kernel tests needed a few board-neutral changes: the vector-table check
asks for the table's own address (not 0x1000), the power tests' witness
timer counts the board's clock (20 MHz here), the directory test makes as
many names as the free file slots allow, long enough to need more than one
window, `ptest lowsp` finds its block's bottom in `/proc/blocks` (the stack
pointer rounded to 8 KB was the bottom only where a block is aligned to its
power-of-two region), and the C program with relocations is not looked for
on an RWPI board.

## What an RP2350 port still needs

From the RP2350 datasheet's outline and what this board already does;
nothing of it is built or tried. Estimates are working days for an agent,
with register models for the tests where the emulator has no RP2350.

| Piece | What | Estimate |
|--|--|--|
| Boot image | an IMAGE_DEF block in the first 4 KB of flash for the boot ROM (start marker, image type item: executable, Arm Secure, RP2350; end marker), checked by a script as `tests/imxrt/check_boot.py` checks the Teensy's; a UF2 with family 0xE48BFF59 (ARM-S) for the ROM's USB drive (`scripts/mkuf2.py` of the tag `feather-legacy` takes `--family`) | 1 |
| Memory map | `link.ld`: XIP flash at 0x10000000, SRAM at 0x20000000 (512 KB striped and two 4 KB scratch banks); the MPU plan of this board as it is | 0.5 |
| XIP flash | the boot ROM leaves XIP running with slow, safe reads; faster reads need the QMI set up (as a boot2 did on the RP2040); writes (the flash file system, the self-update) need the ROM's flash functions, called from SRAM while XIP is off | 2 to 3 |
| Clocks and resets | XOSC (12 MHz on a Pico 2), PLL_SYS to 150 MHz, clk_peri for the UART; take the UART, IO_BANK0 and PADS_BANK0 out of reset | 1 |
| Console | the PL011 UART0 (GPIO 0/1, function 2) and its interrupt; a `soc/rp2350/` driver of the shape of the CMSDK one | 1 |
| Tick, idle, suspend | SysTick as here at first; the TIMER0 alarm for tickless idle and suspend (SysTick stops in deep sleep) | 1 |
| USB device | the RP2350's own controller (the RP2040's: endpoint buffers in its DPRAM), a new `drivers/usb/dc.ad` behind the portable USB core, with a register model for the tests | 4 to 6 |
| Second core | core 0 only at first (core 1 stays in the boot ROM). Both cores: SIO spinlocks for the kernel's critical sections (BASEPRI masks one core only), a run queue per core or one with a lock, the SIO FIFO for wake-ups, per-core MPU state | 10 or more |
| On the board | flash it, read the boot report, run the shell session by hand | 1, once there is a board |

The double-precision coprocessor (DCP) could replace the software float64
later. The Hazard3 RISC-V cores of the RP2350 are not considered.
