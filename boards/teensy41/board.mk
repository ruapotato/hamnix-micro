# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# BOARD=teensy41: PJRC Teensy 4.1.  UNTESTED ON HARDWARE.
#   make BOARD=teensy41            build/teensy41/hmicro.elf, .bin, .hex
#   make test-teensy               everything that can be checked without it
# The image is the system image (init + shell); the QEMU test images do not
# exist for this board.  Programs are built for size (they are copied into
# the program arena to run); the sizes of their buffers, of the shell's
# arenas and of the kernel's tables on this board are in config.ad, progs.ad
# and shell.ad here.
IMAGES := hmicro
BOARD_ALL := $(B)/hmicro.hex $(B)/hmicro.bin
PROG_AFLAGS := --llvm-optsize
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
GROW_exportfs := 65536
