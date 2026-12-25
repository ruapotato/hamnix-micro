# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Hamnix Micro -- build and test.
#
#   make                    build the default board's image (BOARD=qemu-mps2)
#   make test               build everything for QEMU from source and run every
#                           test; non-zero exit status on any failure
#   make run                run the system in QEMU with the UART on the terminal
#   make size               text/data/bss of the image
#   make measure            cost of the i64 value model vs. C (tests/measure.sh)
#   make BOARD=teensy41     the Teensy 4.1 image: build/teensy41/hmicro.hex
#                           (docs/boards/teensy41.md)
#   make test-m4            the kernel tests and the shell session once more,
#                           on QEMU's Cortex-M4F machine (BOARD=qemu-m4)
#   make test-m33           the kernel tests and the shell session on QEMU's
#                           Cortex-M33 machine (BOARD=qemu-m33: Armv8-M, the
#                           PMSAv8 MPU, an RP2350-sized 512 KB of RAM)
#   make test-teensy        the checks that can be made without the board:
#                           boot header, register constants, pin table, the
#                           drivers against register models (tests/imxrt/)
#
# BOARD picks boards/<dir>/board.mk (the linker script, the vector table, which
# images exist).  Adder code imports the board as `board.board` and its sizes
# as `board.config` (kernel), `board.progs` (programs) and `board.shell` (the
# shell); the compiler runs in $(B)/root, a tree of links to these sources in
# which `board` is the selected board directory (scripts/mkroot.sh).  Output goes to build/ for qemu-mps2 and to
# build/<BOARD>/ for every other board.
#
# ADDER points at a checkout of the Adder compiler that has the
# thumbv7em-none-eabihf target (branch cortex-m7).  Nothing from that tree is
# copied here; its host compiler binary is bootstrapped there on first use.
BOARD   ?= qemu-mps2
BOARD_DIR_qemu-mps2 := mps2_an500
BOARD_DIR_teensy41  := teensy41
BOARD_DIR_qemu-m4   := mps2_an386
BOARD_DIR_qemu-m33  := mps2_an505
BOARD_DIR := $(BOARD_DIR_$(BOARD))
ifeq ($(BOARD_DIR),)
$(error unknown BOARD=$(BOARD); known: qemu-mps2 qemu-m4 qemu-m33 teensy41 (the Feather nRF52840: tag feather-legacy))
endif
ADDER   ?= ../adder
CLANG   ?= clang
LLD     ?= ld.lld
OBJDUMP ?= llvm-objdump
OPTLL   ?= opt
NM      ?= llvm-nm
OBJCOPY ?= llvm-objcopy
SIZE    ?= llvm-size
QEMU    ?= qemu-system-arm

HOST_AC := $(ADDER)/build/cutover/host_ac.elf
HOST_AC_ABS = $(abspath $(HOST_AC))
# ADDER_TRIPLE is the Adder compiler's target: one for every Cortex-M board
# (its IR names no CPU).  TRIPLE is clang's, which compiles that IR (overriding
# the module's triple: -Wno-override-module) and the assembly; a board.mk sets
# it for another architecture (qemu-m33: thumbv8m.main-none-eabihf).
ADDER_TRIPLE := thumbv7em-none-eabihf
TRIPLE  := thumbv7em-none-eabihf

ifeq ($(BOARD),qemu-mps2)
B := build
else
B := build/$(BOARD)
endif
# Defaults a board.mk may change.
#   CPU, FPU      clang's -mcpu/-mfpu.  The Adder target is the same
#                 (thumbv7em-none-eabihf) for the Cortex-M7 and the M4F.
#   SOFT_DOUBLE   1 when the FPU has no double precision (Cortex-M4F:
#                 fpv4-sp-d16): float64 arithmetic becomes calls to the
#                 __aeabi_d* helpers, which then come from
#                 third_party/llvm-compiler-rt-builtins (kernel and programs).
#   PROG_ABI      pie: a program is a PIE copied whole into RAM (default);
#                 rwpi: code and constants PC-relative (ROPI), data
#                 r9-relative (RWPI), so the kernel can run a program's code
#                 in place from flash and copy only its data (docs/porting.md).
#   PROGS_PIE     on an rwpi board, programs built as PIEs all the same
#                 (copied whole into RAM): those that cannot be RWPI.
#   PROGS_SKIP    programs not built for this board.
#   PROGS_BOARD   programs of user/progs/ built for this board only (they need
#                 its device files).
#   LDFLAGS_<img> more linker flags for one image (qemu-m33: the kernel test
#                 image's larger RAM).
#   GROW_<prog>   bytes the program's block may grow to while it runs (it moves
#                 its end with hmicro_brk; user/rt/grow.S).  Only the shell.
LINK_LD       := boards/$(BOARD_DIR)/link.ld
IMAGES        := hmicro
PROG_AFLAGS   :=
CPU           := cortex-m7
FPU           := fpv5-d16
SOFT_DOUBLE   := 0
PROG_ABI      := pie
PROGS_PIE     :=
PROGS_SKIP    :=
PROGS_BOARD   :=
BOARD_COBJS   :=
BOARD_SHT4X   := 0
BOARD_SWAPS   :=
include boards/$(BOARD_DIR)/board.mk
# SHMEM_STAT=1: the shell built with its memory measurement (lib/shmemstat_on.ad
# in the place of the empty lib/shmemstat.ad) and a kernel that prints what
# each ended process used (kernel/ustat_on.ad); docs/shell-memory.md.
SHMEM_STAT ?= 0
ifeq ($(SHMEM_STAT),1)
BOARD_SWAPS += lib/shmemstat.ad=lib/shmemstat_on.ad kernel/ustat.ad=kernel/ustat_on.ad
endif
# SHMEM_SMALL=1 (QEMU board): the shell starts with small arenas (those of
# the retired 256 KB Feather), so that it has to grow (tests/shell/oom_inject.sh).
SHMEM_SMALL ?= 0
ifeq ($(SHMEM_SMALL),1)
BOARD_SWAPS += boards/$(BOARD_DIR)/shell.ad=tests/shell/shell_small.ad
endif
ifeq ($(BOARD_SHT4X),1)
COBJS_hmicro = $(COBJS_SHT4X)
endif

CPUFLAGS := --target=$(TRIPLE) -mcpu=$(CPU) -mfpu=$(FPU) -mfloat-abi=hard -mthumb
ifeq ($(CPU),cortex-m4)
CPUFLAGS += -DHMICRO_CPU_M4
endif
ifeq ($(CPU),cortex-m33)
CPUFLAGS += -DHMICRO_CPU_M33
endif
OPT     ?= -O2
# The compiler is given the same -O as clang.  At -Os/-Oz it writes the size
# attributes on every function (optsize; minsize optsize), which is what
# clang's -Os/-Oz do for C: clang compiling a .ll or .bc takes them from the IR,
# and with the -Oz flag alone it still unrolled loops and inlined for speed.
AOPT    := $(filter -O%,$(OPT))
# -ffunction-sections/-fdata-sections + --gc-sections: only what is reachable
# from the vector table is linked.
LLFLAGS := $(CPUFLAGS) $(OPT) -ffreestanding -fno-pic -ffunction-sections -fdata-sections -Wno-override-module
ASFLAGS := $(CPUFLAGS) -ffreestanding -Iboards/$(BOARD_DIR)
LDFLAGS := -T $(LINK_LD) --gc-sections -nostdlib -static $(LDFLAGS_BOARD)

# C code (third-party drivers and their tests): natural C ABI, no C library
# except lib/cshim, whose functions carry hmicro_c_ names (the forced include
# renames the usual ones; see lib/cshim/include/hmicro_libc_rename.h).
CFLAGS  := $(CPUFLAGS) $(OPT) -std=c11 -ffreestanding -nostdlibinc -fno-pic -ffunction-sections -fdata-sections \
           -Wall -Wextra -isystem lib/cshim/include -include lib/cshim/include/hmicro_libc_rename.h
C_SHT4X := third_party/sensirion-sht4x
COBJS_ktest := $(B)/c/sht4x_i2c.o $(B)/c/sensirion_i2c.o $(B)/c/sensirion_common.o $(B)/c/interop.o $(B)/c/libc.o
# The system image of a board whose devices.ad binds the SHT4x driver
# (BOARD_SHT4X := 1 in board.mk; drivers/i2c/sht4xfs.ad) links it too.
COBJS_SHT4X := $(B)/c/sht4x_i2c.o $(B)/c/sensirion_i2c.o $(B)/c/sensirion_common.o $(B)/c/libc.o
# C objects every image of a board links (BOARD_COBJS in board.mk): the
# glyph table of a board that has a display (drivers/display/font8x8.c).
C_FONT := third_party/font8x8

SRC_AD := $(wildcard drivers/display/*.c kernel/*.ad kernel/*/*.ad mm/*.ad fs/*.ad lib/*.ad lib/*/*.ad drivers/*/*.ad init/*.ad user/*.ad boards/*/*.ad soc/*/*.ad demo/*.ad tests/*.ad tests/*/*.ad)

# ---- user programs -----------------------------------------------------------
# Each is its own Adder translation unit, compiled position-independent and
# linked with the user run-time (user/rt/) into a PIE that the kernel loads
# from /bin.  $(B)/user/NAME.elf keeps its symbols; $(B)/user/NAME is the
# stripped file that goes into the image's ROM file table.
#   user/progs/NAME.ad    Hamnix Micro's own (tests, examples)
#   user/hamnix/NAME.ad   came from Hamnix (docs/PROVENANCE.md)
# Per program: STACK_NAME (bytes of stack, default 8192) and HEAP_NAME
# (bytes of heap for sys_mmap, default 0).
PROGS_OWN    := hello help ptest crel halt regprobe sleep setdate suspend idlestat keypress exportfs srv notetest mkflashfs mkhmfs fsck uptime uname cmp thrtest p9test cpu trace plumb rmdir chmod usertest adderc phoned phone sms pppd
HEAP_ptest   := 8192
HEAP_thrtest := 8192
HEAP_p9test  := 8192
HEAP_adct_files := 8192
HEAP_adct_notes := 8192
# phoned (docs/phone.md): its deepest path uses 1.1 KB of stack
STACK_phoned := 4096
PROGS_HAMNIX := echo cat ls cp rm mkdir wc head grep hamsh mv touch tail sort uniq tr date df free ps kill od tee cut seq vi p9srv_demo
STACK_hamsh  ?= 65536
# adderc, the compiler on the device (docs/onboard-compiler.md): 1 MB of .bss;
# its large tables are in a second segment of its own (hmicro_seg) that takes
# what the program compiled needs (half a megabyte for a small one, 2.1 MB
# for ls).  The import walk recurses with a 7 KB frame a level
STACK_adderc    ?= 131072
GROW_hamsh   ?= 2097152
# The order of the shell's functions in its file: the language engine's hot
# ones first and together (user/hamnix/hamsh.order, from instruction counts
# of the benchmarks: tests/pycompat/bench), so that the instruction cache
# holds them when the shell runs in place from a board's flash.
ORDER_hamsh  ?= user/hamnix/hamsh.order
# Programs whose memory is their input's (hmicro_heap in user/rt/rt.ad): how
# large the block of each may become.  A board with little RAM sets its own.
GROW_sort    ?= 2097152
GROW_vi      ?= 6291456
GROW_cp      ?= 131072
GROW_ls      ?= 131072
GROW_tail    ?= 524288
GROW_cut     ?= 131072
GROW_uniq    ?= 196608
GROW_exportfs ?= 65536
# thrtest vfbrk moves the end of its block up a step and back (a brk under a
# child of rfork): placed where that step is free
GROW_thrtest ?= 131072
# Where a program's memory comes from on a board with external RAM (PSRAM):
# EXTMEM_<prog> := 1 there first, FASTMEM_<prog> := 1 on-chip RAM first;
# otherwise by size (kernel/proc.ad _place).  A flag in the program's note.
PROG_MEMFLAGS = $(if $(EXTMEM_$*),1,0)+$(if $(FASTMEM_$*),2,0)
PROGS        := $(filter-out $(PROGS_SKIP),$(PROGS_OWN) $(PROGS_BOARD) $(PROGS_HAMNIX))
PROG_BINS    := $(PROGS:%=$(B)/user/%)
ROMFS_BINS   := $(PROG_BINS)
SRC_USER     := $(wildcard user/progs/*.ad user/hamnix/*.ad user/rt/*.ad lib/*.ad lib/*/*.ad kernel/rt.ad)
# A PIE's flags: every program's on a pie board, PROGS_PIE's on an rwpi one.
PIE_AFLAGS   := $(PROG_AFLAGS)
PIE_UAFLAGS  := $(CPUFLAGS) -ffreestanding -fPIE
PIE_ULDFLAGS := -pie --no-dynamic-linker --omagic -T user/rt/prog.ld --gc-sections -nostdlib -z norelro
PIE_UFLAGS   := $(CPUFLAGS) $(OPT) -ffreestanding -fPIE -ffunction-sections -fdata-sections -Wno-override-module
ifeq ($(PROG_ABI),rwpi)
# Adder refuses what can't be right in a program run in place from flash
# (a global pointer set to a string literal holds an absolute address)
PROG_AFLAGS += --ropi
UPIC    := -fropi -frwpi
UAFLAGS := $(CPUFLAGS) -ffreestanding -DHMICRO_RWPI
ULDFLAGS := -static -T user/rt/prog_rwpi.ld --gc-sections -nostdlib -z max-page-size=16 --no-rosegment
else
UPIC    := -fPIE
UAFLAGS := $(PIE_UAFLAGS)
ULDFLAGS := $(PIE_ULDFLAGS)
endif
UFLAGS  := $(CPUFLAGS) $(OPT) -ffreestanding $(UPIC) -ffunction-sections -fdata-sections -Wno-override-module
# $(call upic,NAME): the C flag for program NAME's code (-fPIE for PROGS_PIE)
upic = $(if $(filter $(1),$(PROGS_PIE)),-fPIE,$(UPIC))
URT     := $(B)/user/crt.o $(B)/user/aeabi.o $(B)/user/rt.o

# Soft double precision (SOFT_DOUBLE=1): compiler-rt's builtins, unmodified,
# compiled twice: for the kernel (absolute) and for programs (as UPIC).
CRT_DIR  := third_party/llvm-compiler-rt-builtins/builtins
CRT_SRCS := adddf3 subdf3 muldf3 divdf3 comparedf2 fixdfsi fixunsdfsi floatsidf floatunsidf extendsfdf2 truncdfsf2
CRT_CFLAGS := $(CPUFLAGS) $(OPT) -std=c11 -ffreestanding -nostdlibinc -ffunction-sections -fdata-sections -DCOMPILER_RT_ARMHF_TARGET -w
ifeq ($(SOFT_DOUBLE),1)
KRT_OBJS := $(CRT_SRCS:%=$(B)/crt/k_%.o) $(B)/crt/k_aeabi_dcmp.o $(B)/crt/k_fp_mode.o
URT      += $(CRT_SRCS:%=$(B)/crt/u_%.o) $(B)/crt/u_aeabi_dcmp.o $(B)/crt/u_fp_mode.o
else
KRT_OBJS :=
endif
STRIP   ?= llvm-strip

.SECONDARY:
.PHONY: all test run size measure irqoff clean compiler test-teensy test-m4 test-m33 flash
all: $(IMAGES:%=$(B)/%.elf) $(BOARD_ALL)
# The QEMU boards' card: `make` builds it with the image, as docs/hosted.md
# and tools/hamnix say it does (until 2026-12-15 only `make test` and `make
# run` did, and tools/hamnix after a plain `make` stopped with "no card
# image ... run make").
ifneq ($(filter qemu-mps2 qemu-m4 qemu-m33,$(BOARD)),)
all: $(B)/sd.img
endif

# Bootstrap the compiler in ITS tree if its binary is missing or older than
# its sources (the Python seed compiles the self-hosted compiler; ~7 s).
compiler: $(HOST_AC)
$(HOST_AC): $(wildcard $(ADDER)/adder/compiler/*.ad)
	cd $(ADDER) && bash -c 'source scripts/_adder_cc.sh && adder_cc_bootstrap' >/dev/null
	@test -x $@

$(B):
	mkdir -p $(B)

# The tree the compiler runs in (see the top of this file).
# BOARD_SWAPS (board.mk): PATH=REPLACEMENT pairs, files of the tree that this
# build takes from another file (a board's choice between two drivers).  The
# tree is made again, and everything compiled again, when the choice changes.
SRCROOT := $(B)/root/.stamp
# $(B)/.swaps holds the choice; it is rewritten (and the tree made again)
# only when the choice is another one than last time.
SWAPSTAMP := $(B)/.swaps
.PHONY: swaps-check
swaps-check: | $(B)
	@echo '$(strip $(BOARD_SWAPS))' | cmp -s - $(SWAPSTAMP) || echo '$(strip $(BOARD_SWAPS))' > $(SWAPSTAMP)
$(SWAPSTAMP): swaps-check ;
$(SRCROOT): $(SRC_AD) $(SRC_USER) scripts/mkroot.sh boards/$(BOARD_DIR)/board.mk $(SWAPSTAMP) | $(B)
	bash scripts/mkroot.sh $(B)/root $(BOARD_DIR) $(BOARD_SWAPS)

# One Adder translation unit per image: the root file plus its import closure.
# The compiler resolves imports relative to the current directory, so it runs
# from the firmware root.  A function outside the LLVM-lane subset is a hard
# compile error on this target.
$(B)/%.ll: $(SRC_AD) $(HOST_AC) $(SRCROOT) | $(B)
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(ROOT_$*) $(abspath $@)
	@grep '^; ADDER_STAT' $@

ROOT_hmicro := init/main.ad
ROOT_monitor := init/monitor_main.ad
KOBJS_monitor := $(B)/switch.o
ROOT_selftest := demo/main.ad
ROOT_fstest := tests/flash/fstest_main.ad
ROOT_hmtest := tests/hmfs/hmtest_main.ad
KOBJS_hmicro := $(B)/switch.o
ROOT_ktest := tests/ktest_main.ad
KOBJS_ktest := $(B)/switch.o $(B)/fptest.o
ROOT_faulttest := tests/fault_main.ad

# An image is one Adder module, and so is a program.  Before it is
# compiled, every name in it that nothing outside the module refers to is
# made local to it (LLVM's internalize), and globalopt then sees which
# globals are never written: the named constants of the sources (Adder has
# no constants; `X: uint64 = 4` is a variable in .data) become numbers in the
# code, tables that are only read go to .rodata, and what is not used at all
# is dropped.  "Outside" is every global name of the other objects of the
# link (what they leave undefined, and what they define: a weak default in
# vectors.S must still be overridden by the module's handler) and every name
# in the linker script (the .api file); INTERN_KEEP adds names (a function
# kept out of line on purpose).
#
# Only the DATA is made local.  Every function keeps its name (the .keep
# file: the other objects' names and all `define`s of the module), because
# a local function with one caller is always inlined, and its frame then
# becomes part of the caller's: the kernel's exec path ran off its 2.5 KB
# stack that way, and every stack size in the board files is a measurement
# of the code as it is laid out now.
INTERN_PASSES := internalize,globalopt
.PRECIOUS: $(B)/%.api $(B)/user/prog.api $(B)/%.bc $(B)/user/%.bc
$(B)/%.api: $(B)/startup.o $(B)/aeabi.o $(B)/cpu.o $(B)/switch.o $(B)/romfs.o $(KRT_OBJS) $(foreach i,$(IMAGES),$(KOBJS_$(i)) $(COBJS_$(i))) $(BOARD_COBJS) $(LINK_LD)
	{ $(NM) -g --format=just-symbols $(B)/startup.o $(B)/aeabi.o $(B)/cpu.o $(KOBJS_$*) $(COBJS_$*) $(BOARD_COBJS) $(B)/romfs.o $(KRT_OBJS); grep -oE '[A-Za-z_][A-Za-z0-9_]*' $(LINK_LD); echo $(INTERN_KEEP) | tr ' ' '\n'; } | sort -u > $@

$(B)/%.o: $(B)/%.ll $(B)/%.api
	{ cat $(B)/$*.api; sed -n 's/^define [^@]*@\([A-Za-z0-9_.$$]*\)(.*/\1/p' $<; } > $(B)/$*.keep
	$(OPTLL) -passes='$(INTERN_PASSES)' -internalize-public-api-file=$(B)/$*.keep $< -o $(B)/$*.bc
	$(CLANG) $(LLFLAGS) -c $(B)/$*.bc -o $@

$(B)/user:
	mkdir -p $(B)/user

$(B)/user/rt.ll: user/rt/rt.ad kernel/rt.ad $(HOST_AC) $(SRCROOT) | $(B)/user
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(PROG_AFLAGS) $< $(abspath $@)

$(B)/user/%.ll: user/progs/%.ad $(SRC_USER) $(HOST_AC) $(SRCROOT) | $(B)/user
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(PROG_AFLAGS) $< $(abspath $@)

$(B)/user/%.ll: user/hamnix/%.ad $(SRC_USER) $(HOST_AC) $(SRCROOT) | $(B)/user
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(PROG_AFLAGS) $< $(abspath $@)

# adderc, the compiler that runs on the device (docs/onboard-compiler.md).  Its
# source is the Adder tree's: the self-hosted compiler's front end and its
# Thumb-2 back end, put into one file by $(ADDER)/scripts/adderc_concat.py, with
# this tree's run-time (user/rt/rt.ad, kernel/rt.ad) inside it for the
# programs it builds, and this board's name for their note.  Nothing of the
# Adder tree is copied here.
ADDERC_SRC  := $(wildcard $(ADDER)/adder/compiler/*.ad $(ADDER)/adder/adderc/*.ad) $(ADDER)/scripts/adderc_concat.py $(ADDER)/scripts/concat_compiler_source.py
ADDERC_OPTS := --board $(BOARD) $(if $(filter 1,$(SOFT_DOUBLE)),--fp32) --embed @adderc/user/rt/rt.ad=user/rt/rt.ad --embed @adderc/kernel/rt.ad=kernel/rt.ad
$(B)/adderc/adderc.ad: $(ADDERC_SRC) user/rt/rt.ad kernel/rt.ad
	@mkdir -p $(B)/adderc
	python3 -I $(ADDER)/scripts/adderc_concat.py -o $@ $(ADDERC_OPTS)

$(B)/user/adderc.ll: $(B)/adderc/adderc.ad $(HOST_AC) | $(B)/user
	cd $(B)/adderc && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(PROG_AFLAGS) adderc.ad $(abspath $@)

# The programs of adderc's tests (tests/adderc/run.sh), built here the normal way
# to compare with what adderc makes of them: not in /bin, and not in
# $(B)/user, whose programs the tests count as /bin's.
ADCT_BINS := $(patsubst tests/adderc/progs/%.ad,$(B)/adct/%,$(wildcard tests/adderc/progs/*.ad)) $(B)/adct/bench $(B)/adct/bench100
$(B)/adct/%.ll: tests/adderc/progs/%.ad $(SRC_USER) $(HOST_AC) $(SRCROOT)
	@mkdir -p $(B)/adct
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(PROG_AFLAGS) $(abspath $<) $(abspath $@)
# (the benchmark of tests/adderc/run.sh, and bench100: the same 100 times, to
# time on the board)
$(B)/adct/%.ll: tests/adderc/%.ad $(SRC_USER) $(HOST_AC) $(SRCROOT)
	@mkdir -p $(B)/adct
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(ADDER_TRIPLE) $(AOPT) $(PROG_AFLAGS) $(abspath $<) $(abspath $@)

$(B)/adct/%.o: $(B)/adct/%.ll $(B)/user/prog.api
	{ cat $(B)/user/prog.api; sed -n 's/^define [^@]*@\([A-Za-z0-9_.$$]*\)(.*/\1/p' $<; } > $(B)/adct/$*.keep
	$(OPTLL) -passes='$(INTERN_PASSES)' -internalize-public-api-file=$(B)/adct/$*.keep $< -o $(B)/adct/$*.bc
	$(CLANG) $(UFLAGS) -c $(B)/adct/$*.bc -o $@

$(B)/adct/%.elf: $(B)/adct/%.o $(URT) $(B)/user/note.o user/rt/prog.ld user/rt/prog_rwpi.ld
	$(LLD) $(ULDFLAGS) -z stack-size=8192 --defsym=__hmicro_stack=8192 --defsym=__heap_size=$(or $(HEAP_$*),0) -o $@ $(URT) $< $(B)/user/note.o --defsym=__hmicro_flags=0

$(B)/adct/%: $(B)/adct/%.elf
	$(STRIP) --strip-all -o $@ $<

# The run-time is linked into every program: its names stay.
$(B)/user/rt.o: $(B)/user/rt.ll
	$(CLANG) $(UFLAGS) -c $< -o $@

# What a program's module has to leave visible: what crt.o, the run-time and
# the float helpers call back (main), and the linker scripts' names.
$(B)/user/prog.api: $(URT) $(B)/user/grow.o $(B)/user/note.o user/rt/prog.ld user/rt/prog_rwpi.ld
	{ echo main; $(NM) -g --format=just-symbols $(URT) $(B)/user/grow.o $(B)/user/note.o; grep -ohE '[A-Za-z_][A-Za-z0-9_]*' user/rt/prog.ld user/rt/prog_rwpi.ld; echo $(INTERN_KEEP_USER) | tr ' ' '\n'; } | sort -u > $@

$(B)/user/%.o: $(B)/user/%.ll $(B)/user/prog.api
	{ cat $(B)/user/prog.api; sed -n 's/^define [^@]*@\([A-Za-z0-9_.$$]*\)(.*/\1/p' $<; } > $(B)/user/$*.keep
	$(OPTLL) -passes='$(INTERN_PASSES)' -internalize-public-api-file=$(B)/user/$*.keep $< -o $(B)/user/$*.bc
	$(CLANG) $(UFLAGS) -c $(B)/user/$*.bc -o $@

# A C program: natural C code, position-independent, no C library.
$(B)/user/%.o: user/progs/%.c | $(B)/user
	$(CLANG) $(CPUFLAGS) $(OPT) -std=c11 -ffreestanding -nostdlibinc $(call upic,$*) -ffunction-sections -fdata-sections -Wall -Wextra -c $< -o $@

# wasm, the WebAssembly runner (docs/wasm.md): wasm3 (third_party/wasm3,
# unmodified), its C library (lib/wasmrt) and the runner, linked into one
# object (ld -r) that the rule for every program's .elf takes as NAME.o.
# Proposals that clang's wasm32-wasi programs do not use, left out of wasm3
# (25 KB of its code): 64-bit and several memories, typed references with
# stack switching and snapshots, gas metering, atomics, wide arithmetic.
WASM3_OFF   := $(patsubst %,-Dd_m3Has%=0,Memory64 MultiMemory TypedRefs StackSwitching Snapshots GasMetering Atomics WideArithmetic)
WASM3_OBJS  := $(patsubst third_party/wasm3/source/%.c,$(B)/wasm/%.o,$(wildcard third_party/wasm3/source/*.c))
WASM_OBJS   := $(WASM3_OBJS) $(B)/wasm/libc.o $(B)/wasm/main.o
# d_m3MaxNativeStack: how much of the program's stack (STACK_wasm) a wasm
# call chain may use before it traps, instead of running off the block.
WASM_CFLAGS := $(CPUFLAGS) $(OPT) -std=c11 -ffreestanding -nostdlibinc $(call upic,wasm) -ffunction-sections -fdata-sections \
               -fno-math-errno -isystem lib/wasmrt/include -Ilib/wasmrt -Ithird_party/wasm3/source \
               -Dd_m3MaxNativeStack=49152 -DNDEBUG $(WASM3_OFF)
# wasm3's operations are chained by musttail calls with an argument on the
# stack, which LLVM's ARM code generator could not do in version 19 ("failed
# to perform tail call elimination").  So this one program has a compiler of
# its own: the first of these that can.  WASM_CLANG=... chooses another.
ifeq ($(origin WASM_CLANG),undefined)
ifneq ($(filter wasm,$(PROGS)),)
WASM_CLANG  := $(shell for c in $(CLANG) clang-22 clang-21 clang-20; do \
                 command -v $$c >/dev/null 2>&1 && $$c $(CPUFLAGS) -O2 -ffreestanding -c scripts/musttail.c -o /dev/null >/dev/null 2>&1 && echo $$c && break; done)
endif
endif
WASM_CLANG  ?=
.PHONY: wasm-clang-check
wasm-clang-check:
	@[ -n "$(WASM_CLANG)" ] || { echo "wasm (third_party/wasm3) needs a clang newer than 19 beside $(CLANG): install clang-22, or set WASM_CLANG= (docs/wasm.md section 5)"; exit 1; }
STACK_wasm  := 65536
# $(B)/wasm/.flags holds the compiler and WASM_CFLAGS; it is rewritten (and the objects made
# again) when they change, so that an object compiled -fropi -frwpi is never
# linked into a PIE (PROGS_PIE) or the other way round.
WASM_STAMP  := $(B)/wasm/.flags
.PHONY: wasm-flags-check
wasm-flags-check: wasm-clang-check
	@mkdir -p $(B)/wasm
	@echo '$(WASM_CLANG) $(WASM_CFLAGS)' | cmp -s - $(WASM_STAMP) || echo '$(WASM_CLANG) $(WASM_CFLAGS)' > $(WASM_STAMP)
$(WASM_STAMP): wasm-flags-check ;
$(B)/wasm/%.o: third_party/wasm3/source/%.c $(wildcard third_party/wasm3/source/*.h) lib/wasmrt/include/math.h $(WASM_STAMP)
	@mkdir -p $(B)/wasm
	$(WASM_CLANG) $(WASM_CFLAGS) -w -c $< -o $@
$(B)/wasm/libc.o: lib/wasmrt/libc.c lib/wasmrt/wasmrt.h $(wildcard lib/wasmrt/include/*.h) $(WASM_STAMP)
	@mkdir -p $(B)/wasm
	$(WASM_CLANG) $(WASM_CFLAGS) -Wall -Wextra -c $< -o $@
$(B)/wasm/main.o: user/progs/wasm.c lib/wasmrt/wasmrt.h $(wildcard lib/wasmrt/include/*.h) $(wildcard third_party/wasm3/source/*.h) $(WASM_STAMP)
	@mkdir -p $(B)/wasm
	$(WASM_CLANG) $(WASM_CFLAGS) -Wall -Wextra -Wno-unused-parameter -c $< -o $@
$(B)/user/wasm.o: $(WASM_OBJS) | $(B)/user
	$(LLD) -r -o $@ $(WASM_OBJS)

# An assembly program that is its own entry point (no run-time linked in).
$(B)/user/regprobe.o: user/progs/regprobe.S | $(B)/user
	$(CLANG) $(UAFLAGS) -c $< -o $@

$(B)/user/regprobe.elf: $(B)/user/regprobe.o $(B)/user/note.o user/rt/prog.ld user/rt/prog_rwpi.ld
	$(LLD) $(ULDFLAGS) -z stack-size=1024 --defsym=__heap_size=0 -Map=$(B)/user/regprobe.map -o $@ $< $(B)/user/note.o --defsym=__hmicro_flags=0

$(B)/user/crt.o: user/rt/crt.S | $(B)/user
	$(CLANG) $(UAFLAGS) -c $< -o $@

$(B)/user/aeabi.o: arch/armv7m/aeabi.S | $(B)/user
	$(CLANG) $(UAFLAGS) -c $< -o $@

$(B)/crt:
	mkdir -p $(B)/crt

$(B)/crt/k_%.o: $(CRT_DIR)/%.c | $(B)/crt
	$(CLANG) $(CRT_CFLAGS) -fno-pic -c $< -o $@

$(B)/crt/u_%.o: $(CRT_DIR)/%.c | $(B)/crt
	$(CLANG) $(CRT_CFLAGS) $(UPIC) -c $< -o $@

$(B)/crt/k_fp_mode.o: $(CRT_DIR)/arm/fp_mode.c | $(B)/crt
	$(CLANG) $(CRT_CFLAGS) -fno-pic -c $< -o $@

$(B)/crt/u_fp_mode.o: $(CRT_DIR)/arm/fp_mode.c | $(B)/crt
	$(CLANG) $(CRT_CFLAGS) $(UPIC) -c $< -o $@

$(B)/crt/k_aeabi_dcmp.o: $(CRT_DIR)/arm/aeabi_dcmp.S | $(B)/crt
	$(CLANG) $(CRT_CFLAGS) -c $< -o $@

$(B)/crt/u_aeabi_dcmp.o: $(CRT_DIR)/arm/aeabi_dcmp.S | $(B)/crt
	$(CLANG) $(CRT_CFLAGS) -c $< -o $@

$(B)/user/grow.o: user/rt/grow.S | $(B)/user
	$(CLANG) $(UAFLAGS) -c $< -o $@

# The note every program carries: the board it was built for, and where its
# memory should come from (EXTMEM_<name>, FASTMEM_<name>: user/rt/note.S).
$(B)/user/note.o: user/rt/note.S | $(B)/user
	$(CLANG) $(UAFLAGS) '-DHMICRO_BOARD="$(BOARD)"' -c $< -o $@

$(B)/user/%.elf: $(B)/user/%.o $(URT) $(B)/user/grow.o $(B)/user/note.o user/rt/prog.ld user/rt/prog_rwpi.ld $(wildcard user/hamnix/*.order)
	$(LLD) $(ULDFLAGS) -z stack-size=$(or $(STACK_$*),$(STACK_DEFAULT_BOARD),8192) --defsym=__hmicro_stack=$(or $(STACK_$*),$(STACK_DEFAULT_BOARD),8192) --defsym=__heap_size=$(or $(HEAP_$*),0) -Map=$(B)/user/$*.map -o $@ $(URT) $< $(B)/user/note.o --defsym=__hmicro_flags=$(PROG_MEMFLAGS) $(if $(GROW_$*),$(B)/user/grow.o --defsym=__hmicro_grow=$(GROW_$*)) $(if $(ORDER_$*),--symbol-ordering-file=$(ORDER_$*) --no-warn-symbol-ordering)

# PROGS_PIE on an rwpi board: the loader goes by the file's ELF type
# (kernel/proc.ad proc_load: ET_DYN is copied into RAM and relocated, ET_EXEC
# runs in place), so a program that cannot be RWPI (wasm: wasm3's tables of
# function pointers) is linked as a PIE with a run-time of its own,
# $(B)/upie, compiled as for a pie board.  The note is the same.
ifeq ($(PROG_ABI),rwpi)
ifneq ($(PROGS_PIE),)
ifeq ($(SOFT_DOUBLE),1)
$(error PROGS_PIE: no PIE build of the soft-double helpers yet (SOFT_DOUBLE=1))
endif
PIE_URT := $(B)/upie/crt.o $(B)/upie/aeabi.o $(B)/upie/rt.o
$(PROGS_PIE:%=$(B)/user/%.ll): private PROG_AFLAGS := $(PIE_AFLAGS)
$(PROGS_PIE:%=$(B)/user/%.o): private UFLAGS := $(PIE_UFLAGS)

$(B)/upie:
	mkdir -p $(B)/upie

$(B)/upie/rt.ll: user/rt/rt.ad kernel/rt.ad $(HOST_AC) $(SRCROOT) | $(B)/upie
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(TRIPLE) $(AOPT) $(PIE_AFLAGS) $< $(abspath $@)

$(B)/upie/rt.o: $(B)/upie/rt.ll
	$(CLANG) $(PIE_UFLAGS) -c $< -o $@

$(B)/upie/%.o: user/rt/%.S | $(B)/upie
	$(CLANG) $(PIE_UAFLAGS) -c $< -o $@

$(B)/upie/aeabi.o: arch/armv7m/aeabi.S | $(B)/upie
	$(CLANG) $(PIE_UAFLAGS) -c $< -o $@

# (an explicit rule: it comes before the pattern rule above)
$(PROGS_PIE:%=$(B)/user/%.elf): $(B)/user/%.elf: $(B)/user/%.o $(PIE_URT) $(B)/upie/grow.o $(B)/user/note.o user/rt/prog.ld
	$(LLD) $(PIE_ULDFLAGS) -z stack-size=$(or $(STACK_$*),$(STACK_DEFAULT_BOARD),8192) --defsym=__hmicro_stack=$(or $(STACK_$*),$(STACK_DEFAULT_BOARD),8192) --defsym=__heap_size=$(or $(HEAP_$*),0) -Map=$(B)/user/$*.map -o $@ $(PIE_URT) $< $(B)/user/note.o --defsym=__hmicro_flags=$(PROG_MEMFLAGS) $(if $(GROW_$*),$(B)/upie/grow.o --defsym=__hmicro_grow=$(GROW_$*))
endif
endif

$(B)/user/%: $(B)/user/%.elf
	$(STRIP) --strip-all -o $@ $<

# The ROM file table: every program, under /bin.
$(B)/romfs.S: $(ROMFS_BINS) scripts/mkromfs.sh
	bash scripts/mkromfs.sh $@ $(ROMFS_BINS)

$(B)/romfs.o: $(B)/romfs.S
	$(CLANG) $(ASFLAGS) -c $< -o $@

$(B)/%.o: arch/armv7m/%.S | $(B)
	$(CLANG) $(ASFLAGS) -c $< -o $@

$(B)/startup.o: boards/$(BOARD_DIR)/vectors.S

$(B)/c/%.o: $(C_SHT4X)/%.c | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(C_SHT4X) -c $< -o $@

$(B)/c/font8x8.o: drivers/display/font8x8.c $(C_FONT)/font8x8_basic.h | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(C_FONT) -c $< -o $@

# The colour panel console's glyphs (drivers/display/font6x13.c): the table
# is generated from the unmodified public-domain BDF file.
$(B)/c/font6x13.h: third_party/misc-fixed-6x13/6x13.bdf scripts/bdf2c.py | $(B)
	@mkdir -p $(B)/c
	python3 -I scripts/bdf2c.py $< font6x13 $@ more

$(B)/c/font6x13.o: drivers/display/font6x13.c $(B)/c/font6x13.h | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(B)/c -c $< -o $@

# The small glyphs of /dev/draw (drivers/display/font4x6.c), likewise.
$(B)/c/font4x6.h: third_party/misc-fixed-4x6/4x6.bdf scripts/bdf2c.py | $(B)
	@mkdir -p $(B)/c
	python3 -I scripts/bdf2c.py $< font4x6 $@

$(B)/c/font4x6.o: drivers/display/font4x6.c $(B)/c/font4x6.h | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(B)/c -c $< -o $@

# The icons of /dev/draw's `icon` op (drivers/display/icons.c): Lucide
# (third_party/lucide, ISC), drawn into 4-bit alpha masks at build time.
# NAME is 32 x 32 pixels, NAME:16 makes NAME16 at 16 x 16.
ICONS := square-terminal info clock calculator bell layers x memory-stick house gamepad-2 trash-2 keyboard settings cpu music play pause skip-forward minus plus music:16 play:16 pause:16 skip-forward:16 volume-2:16 square-terminal:16 info:16 clock:16 calculator:16 bell:16 layers:16 memory-stick:16 x:16 keyboard:16 arrow-left:16 arrow-right:16 arrow-up:16 arrow-down:16 delete:16 corner-down-left:16 arrow-big-up:16 chevron-down:16 book-headphones book-headphones:16 skip-back skip-back:16 rotate-ccw:24 rotate-cw:24 rotate-ccw:16 rotate-cw:16 list:16 moon:16 chevron-left:16 gauge:16 minus:16 plus:16 \
          folder file-pen-line phone phone-off message-square mic-off volume-2 users phone:16 settings:16 folder:16 file-text:16 file-music:16 cpu:16 ellipsis-vertical:16 pencil:16 trash-2:16 copy:16 scissors:16 clipboard-paste:16 folder-plus:16 file-plus:16
$(B)/c/icons.h: $(wildcard third_party/lucide/*.svg) scripts/lucide2mask.py Makefile | $(B)
	@mkdir -p $(B)/c
	python3 -I scripts/lucide2mask.py $@ third_party/lucide $(ICONS)

# The Hamnix logo (docs/img/logo.svg) as the icon `hamnix` and the panel's
# boot splash (240 pixels high, 1 bit, as runs), drawn by rsvg-convert;
# the icon 48 pixels high and `hamnix16` for flick's scaled-down cards.
$(B)/c/logo.h: docs/img/logo.svg scripts/logo2c.py | $(B)
	@mkdir -p $(B)/c
	python3 -I scripts/logo2c.py $< $@ 240 48 16

$(B)/c/icons.o: drivers/display/icons.c $(B)/c/icons.h $(B)/c/logo.h | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(B)/c -c $< -o $@

# The flash chip's program and erase commands (soc/imxrt1062/flexnor.c): for
# the board, in RAM, with the registers' own addresses (-DFLEXNOR_RAM;
# no builtin calls: nothing of it may be fetched from the chip).  The
# emulator's tests compile the same file without the flag, over the models
# (tests/imxrt/flexnor.sh).
$(B)/c/flexnor.o: soc/imxrt1062/flexnor.c | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -DFLEXNOR_RAM -fno-builtin -fno-jump-tables -c $< -o $@

$(B)/c/%.o: tests/c/%.c | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -c $< -o $@

$(B)/c/%.o: lib/cshim/%.c | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -c $< -o $@

$(B)/%.o: tests/arch/%.S | $(B)
	$(CLANG) $(ASFLAGS) -c $< -o $@

$(B)/%.elf: $(B)/%.o $(B)/startup.o $(B)/aeabi.o $(B)/cpu.o $(B)/switch.o $(B)/romfs.o $(KRT_OBJS) $(foreach i,$(IMAGES),$(KOBJS_$(i)) $(COBJS_$(i))) $(BOARD_COBJS) $(LINK_LD)
	$(LLD) $(LDFLAGS) $(LDFLAGS_$*) -Map=$(B)/$*.map -o $@ $(B)/startup.o $(B)/aeabi.o $(B)/cpu.o $(KOBJS_$*) $(COBJS_$*) $(BOARD_COBJS) $(B)/romfs.o $(KRT_OBJS) $<
	$(OBJDUMP) -d --mcpu=$(CPU) --no-show-raw-insn $@ > $(B)/$*.lst

# The "card": a 2 MiB FAT32 image made with mtools, loaded by QEMU into the
# RAM disk (boards/mps2_an500/link.ld: __ramdisk_start) before the kernel
# starts.  512-byte clusters; a file with a long name, a file that spans many
# clusters, a sub-directory.  Without mtools there is no image and no /sd.
SD_ADDR := 0x20200000
$(B)/sd.img: tests/sd/readme.txt $(B)/user/hello | $(B)
	rm -f $@ && truncate -s 2M $@
	mformat -i $@ -F -c 1 -v HMICRO ::
	mcopy -i $@ tests/sd/readme.txt ::README.TXT
	mcopy -i $@ tests/sd/readme.txt "::A long file name.text"
	mmd -i $@ ::DOCS
	mcopy -i $@ $(B)/user/hello ::DOCS/HELLO
	python3 -c "import sys; sys.stdout.buffer.write(bytes((i * 7 + 3) & 255 for i in range(40000)))" > $(B)/pattern.bin
	mcopy -i $@ $(B)/pattern.bin ::PATTERN.BIN
	printf 'first\n' > $(B)/try1.txt && printf 'second file\n' > $(B)/try2.txt
	mmd -i $@ ::PY
	mcopy -i $@ $(B)/try1.txt ::PY/try_else.py
	mcopy -i $@ $(B)/try2.txt ::PY/try_else_finally.py

# Flash image for the Teensy loader (Intel HEX at the flash addresses) and
# the raw image from 0x60000000 (what tests/imxrt/check_boot.py reads).
$(B)/hmicro.hex: $(B)/hmicro.elf
	$(OBJCOPY) -O ihex $< $@

$(B)/hmicro.bin: $(B)/hmicro.elf
	$(OBJCOPY) -O binary $< $@

# The kernel tests and the shell session on QEMU's Cortex-M4F machine
# (tests/m4/run_all.sh).
test-m4:
	$(MAKE) BOARD=qemu-m4 ADDER=$(ADDER) build/qemu-m4/hmicro.elf build/qemu-m4/ktest.elf build/qemu-m4/sd.img build/qemu-m4/fstest.elf build/qemu-m4/hmtest.elf adct
	ADDER=$(ADDER) bash tests/m4/run_all.sh

# The kernel tests and the shell session on QEMU's Cortex-M33 machine
# (tests/m33/run_all.sh): Armv8-M, the PMSAv8 MPU, 512 KB of RAM.
test-m33:
	$(MAKE) BOARD=qemu-m33 ADDER=$(ADDER) build/qemu-m33/hmicro.elf build/qemu-m33/ktest.elf build/qemu-m33/sd.img
	ADDER=$(ADDER) bash tests/m33/run_all.sh

# The checks of the i.MX RT code that need no board (tests/imxrt/README).
test-teensy:
	$(MAKE) BOARD=teensy41 ADDER=$(ADDER) all adct
	ADDER=$(ADDER) bash tests/imxrt/run_all.sh

# make BOARD=teensy41 flash: write the image to a Teensy 4.1; a Teensy
# running Hamnix Micro on USB is restarted into PJRC's bootloader by
# software, otherwise the program button is waited for (tools/t41flash.py).
flash: $(B)/hmicro.hex
	@[ "$(BOARD)" = teensy41 ] || { echo "make flash: BOARD=teensy41 only"; exit 1; }
	python3 -I tools/t41flash.py $(B)/hmicro.hex

run: $(B)/hmicro.elf $(B)/sd.img
	$(QEMU) -M mps2-an500 -nographic -no-reboot -device loader,file=$(B)/sd.img,addr=$(SD_ADDR) -kernel $<

size: $(B)/hmicro.elf
	$(SIZE) $<

test: $(B)/hmicro.elf $(B)/monitor.elf $(B)/ktest.elf $(B)/selftest.elf $(B)/faulttest.elf $(B)/sd.img $(B)/fstest.elf $(B)/hmtest.elf $(ADCT_BINS)
	ADDER=$(ADDER) bash tests/run_all.sh

# adderc's test programs built the normal way (for tests/adderc/run.sh)
.PHONY: adct
adct: $(ADCT_BINS)

measure: $(HOST_AC)
	ADDER=$(ADDER) bash tests/measure.sh

# How long kernel interrupts stay masked, per call site, in instructions
# (tests/measure/irqoff.sh: the QEMU image with timed critical sections).
irqoff: $(B)/hmicro.elf $(B)/sd.img
	ADDER=$(ADDER) bash tests/measure/irqoff.sh

clean:
	rm -rf $(B)
