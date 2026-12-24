# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# BOARD=teensy41: PJRC Teensy 4.1.  UNTESTED ON HARDWARE.
#   make BOARD=teensy41            build/teensy41/hmicro.elf, .bin, .hex
#   make test-teensy               everything that can be checked without it
# The image is the system image (init + shell); the QEMU test images do not
# exist for this board.  Programs are built for size, as RWPI (PROG_ABI=rwpi,
# docs/porting.md section 5): their code runs in place from the flash (the
# ROM table at __romfs_start, link.ld), and only their data, stack and heap
# take a block of the program arena.  The sizes of their buffers, of the
# shell's arenas and of the kernel's tables on this board are in config.ad,
# progs.ad and shell.ad here.
IMAGES := hmicro
BOARD_ALL := $(B)/hmicro.hex $(B)/hmicro.bin
PROG_ABI := rwpi
# The glyphs of the panel's text console (drivers/display/ccon.ad), and the
# small font (drivers/display/font4x6.c) and the icons
# (drivers/display/icons.c) of /dev/draw.
BOARD_COBJS := $(B)/c/font6x13.o $(B)/c/font4x6.o $(B)/c/icons.o $(B)/c/flexnor.o
PROG_AFLAGS := --llvm-optsize
# crel is a test of PIE relocations (an RWPI program cannot have them).
PROGS_SKIP := crel
# wasm (docs/wasm.md) is a PIE: wasm3's operation tables are pointers to
# functions, which RWPI cannot initialise.  The loader copies it into a block
# (its 158 KB image, most of it code, and its stack: a 256 KiB block) and
# relocates it; it does not run in place.
PROGS_PIE := wasm
# The gesture shell on the kit's panel (docs/flick-micro.md); the WAV player
# for /dev/audio and rec, which records from it (docs/audio.md); the TCP/IP stack, its tools and ssh
# (docs/net.md: on /net/ether0 of the USB port's net function), the
# crypto's known-answer tests, edit, which opens flick's editor from its
# terminal, the USB port's programs usb, usbdisk and mtpd (docs/usb.md), and
# the WebAssembly runner.
PROGS_BOARD := flick play rec netd ping nc ssh csquery dnsquery cryptotest edit usb usbdisk mtpd sntp hget httpd sftpd wasm
# The shell's stack: 32 KiB instead of 64 (with the sizes in shell.ad the shell is
# then a 448 KiB block, 7/8 of a 512 KiB MPU region).
STACK_hamsh := 32768
# ... and its block may grow to 448 KiB, 7/8 of a 512 KiB MPU region, which
# leaves the programs it runs 256 KiB of the arena.
GROW_hamsh := 458752
GROW_sort := 262144
GROW_vi := 262144
GROW_cp := 65536
GROW_ls := 65536
GROW_tail := 131072
GROW_cut := 131072
GROW_uniq := 196608
GROW_exportfs := 65536
# flick's heap (lib/flick/fheap.ad: Files' tables, the editor's text, the
# clipboard) behind its data and stack.  GROW_flick is no limit: it is how
# far the kernel keeps the memory behind flick's block free when it places
# it (kernel/proc.ad _block_alloc), so that the block can grow there.  The
# block is 80 KiB at home (8 KiB of stack, 69 KB of data and .bss), 96 KiB
# with Files open (4,736 bytes of tables) and 112 KiB with the editor's
# text at its 16 KiB (ED_MAX, lib/flick/edit.ad; + 1 KiB of its tables):
# blocks grow in eighths of the 128 KiB region flick is aligned to.  It
# was 88 KiB (since 2026-12-12, when the block was 64 KiB at home), so the
# room for Files and the editor beyond 88 KiB was not kept and could be
# taken by a program loaded after flick ("no memory" with megabytes of
# PSRAM free).  112 KiB since 2026-12-16 (the same 128 KiB alignment).
GROW_flick := 114688
# Where programs' memory comes from when PSRAM is fitted (kernel/proc.ad
# _place; without PSRAM everything is on-chip): a block that is or may grow
# to 128 KiB goes to PSRAM first (PROC_EXT_MIN, config.ad), and these choose
# for themselves.  The shell stays in on-chip RAM (the program everything
# else waits on; its block may grow to 448 KiB); flick (Files' tables, the
# editor's text: its heap grows), play (the decoders' state and buffers)
# and edit go to PSRAM, which leaves the on-chip arena to small commands.
FASTMEM_hamsh := 1
EXTMEM_flick := 1
EXTMEM_play := 1
EXTMEM_edit := 1
EXTMEM_adderc := 1
# wasm: its code is in its block, and its heap (the module's memory, wasm3's
# code pages) is large.
EXTMEM_wasm := 1
# The USB device controller (drivers/usb/dc.ad, the interface the portable
# USB core is compiled against) is the RT1062's USB1 (ChipIdea) driver.
BOARD_SWAPS += drivers/usb/dc.ad=soc/imxrt1062/usbdc.ad
