# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# BOARD=qemu-m33: QEMU `-M mps2-an505` (ARM MPS2 with the AN505 FPGA image: an
# IoTKit/SSE-200 subsystem with one Cortex-M33).  Emulator only.  The first
# Armv8-M board, the groundwork for a Raspberry Pi RP2350 port
# (docs/boards/qemu-m33.md): Armv8-M Mainline code, the single-precision FPU
# (fpv5-sp-d16: float64 in software), the PMSAv8 MPU (kernel/mpu_v8.ad, used
# with 8 regions, the RP2350's count), everything in the Secure state.
#
# Memory is held to an RP2350's: the kernel and every program in 512 KB of
# RAM (link.ld), code and /bin in a 4 MB "flash" (the machine's code SSRAM,
# never written), programs RWPI with their code run in place from it, as on
# the Teensy.  `make test-m33` runs the kernel tests and the shell session
# (tests/m33/run_all.sh).
IMAGES := hmicro ktest
# The kernel tests are written for 16 MB of RAM: their image gets the
# machine's 16 MB at 0x80000000 (link.ld); the system image keeps 512 KB.
LDFLAGS_ktest := --defsym=__hmicro_big_ram=1
CPU := cortex-m33
FPU := fpv5-sp-d16
SOFT_DOUBLE := 1
TRIPLE := thumbv8m.main-none-eabihf
PROG_ABI := rwpi
# The PMSAv8 MPU: base/limit regions in place of PMSAv7's power-of-two ones.
BOARD_SWAPS += kernel/mpu.ad=kernel/mpu_v8.ad
# This board has the QEMU boards' devices (devices.ad): the fake panel's
# glyphs, the emulated SHT4x read by Sensirion's C driver.
BOARD_COBJS := $(B)/c/font8x8.o
BOARD_SHT4X := 1
# Programs left out:
#   crel     tests absolute pointers in C data, which an RWPI program cannot have
#   adderc   the compiler on the device: 1 MB of tables, twice this board's RAM
#   p9srv_demo   Hamnix's one-file 9P demo server, 128 KB of tables (exportfs
#            is the 9P server; the Feather left it out too)
PROGS_SKIP := crel adderc p9srv_demo
PROGS_BOARD := cryptotest netd ping nc sntp hget httpd
STACK_cryptotest := 8192
# Stacks and growth: the Teensy's (boards/teensy41/board.mk), smaller where
# the Teensy counts on PSRAM.
STACK_hamsh := 16384
GROW_hamsh := 196608
GROW_sort := 65536
GROW_vi := 65536
GROW_cp := 32768
GROW_ls := 32768
GROW_tail := 65536
GROW_cut := 65536
GROW_uniq := 65536
GROW_exportfs := 65536
