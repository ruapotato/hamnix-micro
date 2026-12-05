# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# BOARD=feather-nrf52840: Adafruit Feather nRF52840 Express (Nordic
# nRF52840, Cortex-M4F 64 MHz, 1 MB flash, 256 KB RAM).  Runs on a real
# Feather; docs/boards/feather-nrf52840.md lists what was tried there.
#   make BOARD=feather-nrf52840       build/feather-nrf52840/hmicro.elf, .bin, .hex, .uf2
#   make test-nrf52                   everything that can be checked without it
#                                     (tests/nrf52/; boots it in Renode)
# Flashing: double-tap reset, copy hmicro.uf2 to the FTHR840BOOT drive
# (docs/boards/feather-nrf52840.md).
IMAGES := hmicro
BOARD_ALL := $(B)/hmicro.uf2 $(B)/hmicro.hex $(B)/hmicro.bin $(B)/hmicro-overflow.bin
CPU := cortex-m4
FPU := fpv4-sp-d16
SOFT_DOUBLE := 1
# Programs' code stays in flash (/bin), only their data goes to RAM.
PROG_ABI := rwpi
# Everything is compiled for size: the base image must end below 0xAD000 (link.ld)
# and /bin starts at 0x60000, so the kernel has 232 KB and /bin 308 KB.  At
# -O2 the milestone-5 kernel alone is 228 KB and /bin 323 KB; at -Oz they
# are 123 KB and 271 KB (docs/boards/feather-nrf52840.md, size).  -Oz makes
# LLVM call __aeabi_llsl/llsr/lasr for 64-bit shifts (arch/armv7m/aeabi.S).
# The Makefile gives the compiler the same -O, so every function of the kernel
# and the programs is `minsize optsize`.  Until 2026-12-03 only clang was told:
# the kernel's IR had no size attribute at all and the programs' only optsize
# (PROG_AFLAGS := --llvm-optsize), so loops were still unrolled.
OPT ?= -Oz
# Programs left out of this board's /bin:
#   crel         tests absolute pointers in C data, which an RWPI program
#                cannot have
#   p9srv_demo   Hamnix's one-file 9P demo server (10 KB); exportfs is the 9P
#                server here
# (srv is in since 2026-12-04: it dials and mounts network 9P servers.)
# Everything else fits since the image is built with -Oz (below); the next to
# go if room is needed: ptest (12 KB, a test program), vi (9 KB), sort, cut,
# tr, idlestat (docs/boards/feather-nrf52840.md, size).
PROGS_SKIP := crel p9srv_demo
# servosweep drives /dev/servo, which this board has (docs/devices.md); usb,
# usbdisk and mtpd are the USB port's programs (docs/usb.md), netd (a reader thread in it),
# ping and nc the TCP/IP stack and its tools (docs/net.md): only this board has
# a USB device controller driver so far
PROGS_BOARD := servosweep usb usbdisk mtpd netd ping nc ssh csquery dnsquery
# The programs that stay in the base image's /bin (below 0xAD000, what a UF2
# copy installs): the shell, and what is needed to look around, update and
# recover with the base system alone.  Every other program goes into the
# overflow part at 0xAD000 (hmicro-overflow.bin, installed by
# tools/hmflash.py only; docs/update.md, "The overflow part"), and is in
# /bin only while that part is installed and belongs to this base.
# exportfs is in the base since 2026-12-03: the PC's tools (hm9p.py) reach
# the files of a base system alone with it, and it keeps the overflow part
# below 0xE0000 (it grew 13 KB with its threads and authentication), which
# the /bin MPU window must not pass (0xE0000..0x100000 would open the
# bootloader to processes).  srv (with network mounts) and cpu (2026-12-04, 28 KB together)
# are in the base for the same reason: in the overflow part they took it to
# 0xE4D70; the base has 120 KB to spare below 0xAD000.  usb and netd too
# (2026-12-04): netd grew 5.6 KB with the connection server and the DNS
# resolver (/net/cs, /net/dns: docs/net.md, section 2a), which the overflow
# part had no room for below 0xE0000; with them the base alone brings up the
# USB functions and the network (ssh, nc, ping stay in the overflow part).
PROGS_BASE := hamsh halt ls cat echo ps kill rm exportfs srv cpu usb netd
# Sizes of kernel tables, program buffers and the shell's arenas on this
# board: config.ad, progs.ad and shell.ad here.
# The UARTE's receive path (the console).
#   dma       soc/nrf52/uarte.ad: two DMA buffers in turn, bytes counted by
#             TIMER1 through PPI.  The default since milestone 7; has run
#             on the chip since version 0.7.
#   onebyte   soc/nrf52/uarte_onebyte.ad in its place: one byte per DMA
#             transfer, the receive path that ran on the first board:
#                 make BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte
#             (`make test-nrf52` builds that image too, as
#             build/feather-onebyte/, and boots it in Renode.)
NRF_UARTE_RX ?= dma
# The USB device controller (drivers/usb/dc.ad, the interface the portable
# USB core is compiled against) is the nRF52840's USBD driver.
BOARD_SWAPS := drivers/usb/dc.ad=soc/nrf52/usbd.ad
# Until the engine fits this board's flash (docs/hamsh-python.md, "The
# Feather"): its shell is the one of before the evaluator's removal
# (user/hamnix/hamsh_feather.ad), without the engine.
BOARD_SWAPS += user/hamnix/hamsh.ad=user/hamnix/hamsh_feather.ad lib/py/shell.ad=lib/py/shell_none.ad
# No block device on this board (board_storage_init: -1): the FAT file
# system, 17 KB of kernel code that could never run, is a stub here.
BOARD_SWAPS += fs/fat.ad=fs/fat_none.ad
# hamsh's Python core (lib/py, docs/hamsh-python.md) is about 150 KB of code
# at -Oz, more than the room below the bootloader's limit: not on this board
# yet; `hamsh FILE.py` and `py` say so.
ifeq ($(NRF_UARTE_RX),onebyte)
BOARD_SWAPS += soc/nrf52/uarte.ad=soc/nrf52/uarte_onebyte.ad
else ifneq ($(NRF_UARTE_RX),dma)
$(error NRF_UARTE_RX=$(NRF_UARTE_RX): dma or onebyte)
endif
# Application start of Adafruit's bootloader: after SoftDevice S140 6.1.1
# (what the Feather nRF52840 ships with; INFO_UF2.TXT on its drive says
# "SoftDevice: S140 6.1.1").  A bootloader with S140 7.x starts applications
# at 0x27000: build with NRF_APP_START=0x27000.
NRF_APP_START ?= 0x26000
UF2_FAMILY := 0xADA52840
LDFLAGS_BOARD := --defsym=__app_start=$(NRF_APP_START)
# Firmware self-update (docs/update.md): the first 8 KB of the application
# area are stage-0 (boot/nrf52/), the system image is linked behind it
# (link.ld) and hmicro.bin/.hex/.uf2 hold both.
BOARD_IMAGE_MK := boot/nrf52/stage0.mk
# Stacks (bytes; the rest of a program's block is its data).  A program's
# stack also holds its arguments and environment (up to 1 KiB here).  The
# numbers are what each program used at most in the Renode sessions (the
# shell session, tests/shell/tools_session.txt with a command line of 400
# characters, the heavy session; docs/shell-memory.md has the table), plus
# 512 for a longer command line, plus a quarter, rounded up to 1 KiB:
#   2048   the default: every program that used 912 or less
#   3072   wc (1,440: a 1 KiB buffer on its stack), df (1,296); exportfs
#          (536, but a server that stays: its block is 10 KiB either way)
#   4096   tr (2,400); and what was not measured through, or is a test:
#          cp (-r recurses), vi (1,352 for one short edit), kill, keypress,
#          ptest, notetest (4,016 of 4,096 in its own stack test)
#   4096   also grep: 2,076 since it reads 1 KiB at a time and keeps no
#          table of file names on its stack (it was 7,196 of 8,192, of
#          which 2,092 were left for its matcher, which recurses with the
#          pattern's nesting: 3,000 are left now)
#   8192   the shell (below)
#   6144   srv and cpu: the signature's crypto (SHA-512, Ed25519) runs on
#          the program's stack, as exportfs's does (4,696 bytes used there
#          on the real board)
STACK_DEFAULT_BOARD := 2048
STACK_srv := 6144
STACK_cpu := 6144
STACK_wc := 3072
STACK_df := 3072
STACK_exportfs := 6144
STACK_mtpd := 3072
STACK_netd := 2560
STACK_nc := 4096
STACK_ping := 4096
STACK_ssh := 8192
STACK_tr := 4096
STACK_cp := 4096
STACK_vi := 4096
STACK_kill := 4096
STACK_keypress := 4096
STACK_ptest := 4096
STACK_notetest := 4096
STACK_grep := 4096
# The shell: 1,400 bytes for an ordinary command line, 360 more for each
# level of a function that calls itself (5,676 at the twelve levels the
# shell allows); it refuses to go deeper when fewer than SH_STACK_RESERVE
# (shell.ad) are left.
STACK_hamsh := 8192
# The shell's block may grow to this (its arenas grow and shrink:
# docs/shell-memory.md): a 128 KiB MPU region at 0x20020000, to the end of RAM.
GROW_hamsh := 131072
# sort, vi, cp -r and ls keep their input in a heap that grows with it
# (hmicro_heap): what each block may become.  32 KiB is the room below the
# shell; vi with all of its 200 lines is 24 KiB.
GROW_sort := 32768
GROW_vi := 32768
GROW_cp := 16384
GROW_ls := 8192
GROW_tail := 32768
GROW_cut := 16384
GROW_exportfs := 16384
