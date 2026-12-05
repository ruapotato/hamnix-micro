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
BOARD_DIR_feather-nrf52840 := feather_nrf52840
BOARD_DIR_qemu-m4   := mps2_an386
BOARD_DIR := $(BOARD_DIR_$(BOARD))
ifeq ($(BOARD_DIR),)
$(error unknown BOARD=$(BOARD); known: qemu-mps2 qemu-m4 teensy41 feather-nrf52840)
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
#   PROGS_SKIP    programs not built for this board.
#   PROGS_BOARD   programs of user/progs/ built for this board only (they need
#                 its device files).
#   GROW_<prog>   bytes the program's block may grow to while it runs (it moves
#                 its end with hmicro_brk; user/rt/grow.S).  Only the shell.
#   PROGS_BASE    when set, only these programs go into the image's own /bin
#                 table; every other one goes into OVF_BINS, which the
#                 board's BOARD_IMAGE_MK puts into a part of its own (the
#                 Feather nRF52840's overflow part: docs/update.md)
LINK_LD       := boards/$(BOARD_DIR)/link.ld
IMAGES        := hmicro
PROG_AFLAGS   :=
CPU           := cortex-m7
FPU           := fpv5-d16
SOFT_DOUBLE   := 0
PROG_ABI      := pie
PROGS_SKIP    :=
PROGS_BOARD   :=
PROGS_BASE    :=
BOARD_COBJS   :=
BOARD_SHT4X   := 0
BOARD_SWAPS   :=
BOARD_IMAGE_MK :=
include boards/$(BOARD_DIR)/board.mk
# SHMEM_STAT=1: the shell built with its memory measurement (lib/shmemstat_on.ad
# in the place of the empty lib/shmemstat.ad) and a kernel that prints what
# each ended process used (kernel/ustat_on.ad); docs/shell-memory.md.
SHMEM_STAT ?= 0
ifeq ($(SHMEM_STAT),1)
BOARD_SWAPS += lib/shmemstat.ad=lib/shmemstat_on.ad kernel/ustat.ad=kernel/ustat_on.ad
endif
# SHMEM_SMALL=1 (QEMU board): the shell starts with the Feather's small
# arenas, so that it has to grow as it does there (tests/shell/oom_inject.sh).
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
PROGS_OWN    := hello help ptest crel halt regprobe sleep setdate suspend idlestat keypress exportfs srv notetest mkflashfs uptime uname cmp thrtest p9test cpu trace
HEAP_ptest   := 8192
HEAP_thrtest := 8192
HEAP_p9test  := 8192
PROGS_HAMNIX := echo cat ls cp rm mkdir wc head grep hamsh mv touch tail sort uniq tr date df free ps kill od tee cut seq vi p9srv_demo
STACK_hamsh  ?= 65536
GROW_hamsh   ?= 2097152
# Programs whose memory is their input's (hmicro_heap in user/rt/rt.ad): how
# large the block of each may become.  A board with little RAM sets its own.
GROW_sort    ?= 2097152
GROW_vi      ?= 6291456
GROW_cp      ?= 131072
GROW_ls      ?= 131072
GROW_tail    ?= 524288
GROW_cut     ?= 131072
GROW_exportfs ?= 65536
# Where a program's memory comes from on a board with external RAM (PSRAM):
# EXTMEM_<prog> := 1 there first, FASTMEM_<prog> := 1 on-chip RAM first;
# otherwise by size (kernel/proc.ad _place).  A flag in the program's note.
PROG_MEMFLAGS = $(if $(EXTMEM_$*),1,0)+$(if $(FASTMEM_$*),2,0)
PROGS        := $(filter-out $(PROGS_SKIP),$(PROGS_OWN) $(PROGS_BOARD) $(PROGS_HAMNIX))
PROG_BINS    := $(PROGS:%=$(B)/user/%)
ifneq ($(PROGS_BASE),)
ROMFS_BINS   := $(filter $(PROGS_BASE:%=$(B)/user/%),$(PROG_BINS))
OVF_BINS     := $(filter-out $(ROMFS_BINS),$(PROG_BINS))
else
ROMFS_BINS   := $(PROG_BINS)
OVF_BINS     :=
endif
SRC_USER     := $(wildcard user/progs/*.ad user/hamnix/*.ad user/rt/*.ad lib/*.ad lib/*/*.ad kernel/rt.ad)
ifeq ($(PROG_ABI),rwpi)
# Adder refuses what can't be right in a program run in place from flash
# (a global pointer set to a string literal holds an absolute address)
PROG_AFLAGS += --ropi
UPIC    := -fropi -frwpi
UAFLAGS := $(CPUFLAGS) -ffreestanding -DHMICRO_RWPI
ULDFLAGS := -static -T user/rt/prog_rwpi.ld --gc-sections -nostdlib -z max-page-size=16 --no-rosegment
else
UPIC    := -fPIE
UAFLAGS := $(CPUFLAGS) -ffreestanding -fPIE
ULDFLAGS := -pie --no-dynamic-linker --omagic -T user/rt/prog.ld --gc-sections -nostdlib -z norelro
endif
UFLAGS  := $(CPUFLAGS) $(OPT) -ffreestanding $(UPIC) -ffunction-sections -fdata-sections -Wno-override-module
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
.PHONY: all test run size measure irqoff clean compiler test-teensy test-nrf52 test-m4 flash
all: $(IMAGES:%=$(B)/%.elf) $(BOARD_ALL)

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
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(TRIPLE) $(AOPT) $(ROOT_$*) $(abspath $@)
	@grep '^; ADDER_STAT' $@

ROOT_hmicro := init/main.ad
ROOT_monitor := init/monitor_main.ad
KOBJS_monitor := $(B)/switch.o
ROOT_selftest := demo/main.ad
ROOT_fstest := tests/flash/fstest_main.ad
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
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(TRIPLE) $(AOPT) $(PROG_AFLAGS) $< $(abspath $@)

$(B)/user/%.ll: user/progs/%.ad $(SRC_USER) $(HOST_AC) $(SRCROOT) | $(B)/user
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(TRIPLE) $(AOPT) $(PROG_AFLAGS) $< $(abspath $@)

$(B)/user/%.ll: user/hamnix/%.ad $(SRC_USER) $(HOST_AC) $(SRCROOT) | $(B)/user
	cd $(B)/root && $(HOST_AC_ABS) --backend=llvm --target=$(TRIPLE) $(AOPT) $(PROG_AFLAGS) $< $(abspath $@)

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
	$(CLANG) $(CPUFLAGS) $(OPT) -std=c11 -ffreestanding -nostdlibinc $(UPIC) -ffunction-sections -fdata-sections -Wall -Wextra -c $< -o $@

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

$(B)/user/%.elf: $(B)/user/%.o $(URT) $(B)/user/grow.o $(B)/user/note.o user/rt/prog.ld user/rt/prog_rwpi.ld
	$(LLD) $(ULDFLAGS) -z stack-size=$(or $(STACK_$*),$(STACK_DEFAULT_BOARD),8192) --defsym=__hmicro_stack=$(or $(STACK_$*),$(STACK_DEFAULT_BOARD),8192) --defsym=__heap_size=$(or $(HEAP_$*),0) -Map=$(B)/user/$*.map -o $@ $(URT) $< $(B)/user/note.o --defsym=__hmicro_flags=$(PROG_MEMFLAGS) $(if $(GROW_$*),$(B)/user/grow.o --defsym=__hmicro_grow=$(GROW_$*))

$(B)/user/%: $(B)/user/%.elf
	$(STRIP) --strip-all -o $@ $<

# The ROM file table: every program (or those of PROGS_BASE), under /bin.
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
	python3 -I scripts/bdf2c.py $< font6x13 $@

$(B)/c/font6x13.o: drivers/display/font6x13.c $(B)/c/font6x13.h | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(B)/c -c $< -o $@

# The icons of /dev/draw's `icon` op (drivers/display/icons.c): Lucide
# (third_party/lucide, ISC), drawn into 4-bit alpha masks at build time.
# NAME is 32 x 32 pixels, NAME:16 makes NAME16 at 16 x 16.
ICONS := square-terminal info clock calculator bell layers x battery-medium memory-stick house gamepad-2 trash-2 keyboard settings cpu music play pause skip-forward minus plus music:16 play:16 pause:16 skip-forward:16 volume-2:16 square-terminal:16 info:16 clock:16 calculator:16 bell:16 layers:16 battery-medium:16 memory-stick:16 x:16 keyboard:16 arrow-left:16 arrow-right:16 arrow-up:16 arrow-down:16 delete:16 corner-down-left:16 arrow-big-up:16 chevron-down:16 book-headphones book-headphones:16 skip-back skip-back:16 rotate-ccw:24 rotate-cw:24 rotate-ccw:16 rotate-cw:16 list:16 moon:16 chevron-left:16 gauge:16 \
          folder file-pen-line folder:16 file-text:16 file-music:16 cpu:16 ellipsis-vertical:16 pencil:16 trash-2:16 copy:16 scissors:16 clipboard-paste:16 folder-plus:16 file-plus:16
$(B)/c/icons.h: $(wildcard third_party/lucide/*.svg) scripts/lucide2mask.py Makefile | $(B)
	@mkdir -p $(B)/c
	python3 -I scripts/lucide2mask.py $@ third_party/lucide $(ICONS)

$(B)/c/icons.o: drivers/display/icons.c $(B)/c/icons.h | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -I$(B)/c -c $< -o $@

$(B)/c/%.o: tests/c/%.c | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -c $< -o $@

$(B)/c/%.o: lib/cshim/%.c | $(B)
	@mkdir -p $(B)/c
	$(CLANG) $(CFLAGS) -c $< -o $@

$(B)/%.o: tests/arch/%.S | $(B)
	$(CLANG) $(ASFLAGS) -c $< -o $@

$(B)/%.elf: $(B)/%.o $(B)/startup.o $(B)/aeabi.o $(B)/cpu.o $(B)/switch.o $(B)/romfs.o $(KRT_OBJS) $(foreach i,$(IMAGES),$(KOBJS_$(i)) $(COBJS_$(i))) $(BOARD_COBJS) $(LINK_LD)
	$(LLD) $(LDFLAGS) -Map=$(B)/$*.map -o $@ $(B)/startup.o $(B)/aeabi.o $(B)/cpu.o $(KOBJS_$*) $(COBJS_$*) $(BOARD_COBJS) $(B)/romfs.o $(KRT_OBJS) $<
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
# A board whose image is more than the linked ELF (the nRF52840: a stage-0
# in front, a CRC in the image; boot/nrf52/stage0.mk) names its own rules
# for the two in BOARD_IMAGE_MK.
ifneq ($(BOARD_IMAGE_MK),)
include $(BOARD_IMAGE_MK)
else
$(B)/hmicro.hex: $(B)/hmicro.elf
	$(OBJCOPY) -O ihex $< $@

$(B)/hmicro.bin: $(B)/hmicro.elf
	$(OBJCOPY) -O binary $< $@
endif

# UF2 for the Adafruit nRF52 bootloader's drag-and-drop drive
# (scripts/mkuf2.py; tests/nrf52/check_uf2.py checks the result).
$(B)/hmicro.uf2: $(B)/hmicro.hex scripts/mkuf2.py
	python3 -I scripts/mkuf2.py --family $(UF2_FAMILY) $< $@

# The nRF52840 checks that need no board, the Renode run included
# (tests/nrf52/run_all.sh).
test-nrf52:
	$(MAKE) BOARD=feather-nrf52840 ADDER=$(ADDER)
	$(MAKE) BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte B=build/feather-onebyte ADDER=$(ADDER) build/feather-onebyte/hmicro.elf build/feather-onebyte/hmicro.bin build/feather-onebyte/hmicro-overflow.bin
	$(MAKE) ADDER=$(ADDER) build/startup.o build/aeabi.o
	ADDER=$(ADDER) bash tests/nrf52/run_all.sh

# The kernel tests and the shell session on QEMU's Cortex-M4F machine
# (tests/m4/run_all.sh).
test-m4:
	$(MAKE) BOARD=qemu-m4 ADDER=$(ADDER) build/qemu-m4/hmicro.elf build/qemu-m4/ktest.elf build/qemu-m4/sd.img build/qemu-m4/fstest.elf
	ADDER=$(ADDER) bash tests/m4/run_all.sh

# The checks of the i.MX RT code that need no board (tests/imxrt/README).
test-teensy:
	$(MAKE) BOARD=teensy41 ADDER=$(ADDER)
	ADDER=$(ADDER) bash tests/imxrt/run_all.sh

# make BOARD=teensy41 flash: write the image to a Teensy 4.1; a Teensy
# running Hamnix Micro on USB is restarted into PJRC's bootloader by
# software, otherwise the program button is waited for (tools/t41flash.py).
flash: $(B)/hmicro.hex
	@[ "$(BOARD)" = teensy41 ] || { echo "make flash: BOARD=teensy41 only (the Feather: tools/hmflash.py, docs/update.md)"; exit 1; }
	python3 -I tools/t41flash.py $(B)/hmicro.hex

run: $(B)/hmicro.elf $(B)/sd.img
	$(QEMU) -M mps2-an500 -nographic -no-reboot -device loader,file=$(B)/sd.img,addr=$(SD_ADDR) -kernel $<

size: $(B)/hmicro.elf
	$(SIZE) $<

test: $(B)/hmicro.elf $(B)/monitor.elf $(B)/ktest.elf $(B)/selftest.elf $(B)/faulttest.elf $(B)/sd.img $(B)/fstest.elf
	ADDER=$(ADDER) bash tests/run_all.sh

measure: $(HOST_AC)
	ADDER=$(ADDER) bash tests/measure.sh

# How long kernel interrupts stay masked, per call site, in instructions
# (tests/measure/irqoff.sh: the QEMU image with timed critical sections).
irqoff: $(B)/hmicro.elf $(B)/sd.img
	ADDER=$(ADDER) bash tests/measure/irqoff.sh

clean:
	rm -rf $(B)
