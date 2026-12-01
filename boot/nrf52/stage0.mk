# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Hamnix Micro -- how a board whose image has a stage-0 and can update itself
# (docs/update.md; the nRF52840) makes its flash image.  Included by the
# Makefile in place of its plain .hex/.bin rules when board.mk sets
# BOARD_IMAGE_MK.
#   $(B)/stage0/flasher.elf   the flasher, linked on its own at a RAM
#                             address (boot/nrf52/flasher.ld): everything
#                             it needs must be in it
#   $(B)/stage0/stage0.bin    stage-0: vector table, table, reset stub, the
#                             flasher as a blob
#   $(B)/hmicro.bin           stage-0 + the system image with its length
#                             and CRC filled in (scripts/mkfwimage.py); it
#                             starts at NRF_APP_START
#   $(B)/hmicro.hex           the same at its addresses; the .uf2 is made
#                             from it
#   $(B)/hmicro-overflow.bin  the overflow part (from 0xAD000): the
#                             programs not in PROGS_BASE, a header that
#                             names hmicro.bin's base image
#                             (scripts/mkoverflow.py); .hex beside it
# hmicro.elf is the system image alone, with a table that has no CRC yet:
# it is for symbols and listings, not for flashing.
S0 := $(B)/stage0
S0_CPU := --target=thumbv7em-none-eabi -mcpu=cortex-m4 -mfloat-abi=soft -mthumb
S0_CFLAGS := $(S0_CPU) -Os -std=c11 -ffreestanding -fno-builtin -fno-pic -nostdlibinc -ffunction-sections -fdata-sections \
             -Wall -Wextra -Werror -DFW_APP_START=$(NRF_APP_START)u
S0_SRC := boot/nrf52

$(S0):
	mkdir -p $@

$(S0)/flasher.o: $(S0_SRC)/flasher.c $(S0_SRC)/hw_nrf52.h $(S0_SRC)/fwimage.h | $(S0)
	$(CLANG) $(S0_CFLAGS) -c $< -o $@

$(S0)/crt.o: $(S0_SRC)/crt.S | $(S0)
	$(CLANG) $(S0_CPU) -ffreestanding -c $< -o $@

$(S0)/flasher.elf: $(S0)/crt.o $(S0)/flasher.o $(S0_SRC)/flasher.ld
	$(LLD) -T $(S0_SRC)/flasher.ld --gc-sections -nostdlib -static -Map=$(S0)/flasher.map -o $@ $(S0)/crt.o $(S0)/flasher.o
	$(OBJDUMP) -d --mcpu=cortex-m4 --no-show-raw-insn $@ > $(S0)/flasher.lst

$(S0)/flasher.bin: $(S0)/flasher.elf
	$(OBJCOPY) -O binary $< $@

$(S0)/stage0.o: $(S0_SRC)/stage0.S $(S0_SRC)/fwimage.h $(S0)/flasher.bin
	$(CLANG) $(S0_CPU) -ffreestanding -DFW_APP_START=$(NRF_APP_START) -DFLASHER_BIN='"$(S0)/flasher.bin"' -c $< -o $@

$(S0)/stage0.elf: $(S0)/stage0.o $(S0)/flasher.elf $(S0_SRC)/stage0.ld
	$(LLD) -T $(S0_SRC)/stage0.ld -nostdlib -static --defsym=__app_start=$(NRF_APP_START) \
	    --defsym=__fl_start=0x$$(llvm-nm $(S0)/flasher.elf | awk '$$3=="__fl_start"{print $$1}') \
	    --defsym=fl_entry=0x$$(llvm-nm $(S0)/flasher.elf | awk '$$3=="fl_entry"{print $$1}')+1 \
	    -Map=$(S0)/stage0.map -o $@ $(S0)/stage0.o

$(S0)/stage0.bin: $(S0)/stage0.elf
	$(OBJCOPY) -O binary $< $@

$(B)/hmicro.bin: $(B)/hmicro.elf $(S0)/stage0.bin scripts/mkfwimage.py
	$(OBJCOPY) -O binary --gap-fill 0xFF $< $(B)/hmicro.main.bin
	python3 -I scripts/mkfwimage.py --app-start $(NRF_APP_START) $(S0)/stage0.bin $(B)/hmicro.main.bin $@ $(B)/hmicro.hex

$(B)/hmicro.hex: $(B)/hmicro.bin
	@test -f $@

$(B)/hmicro-overflow.bin: $(B)/hmicro.bin $(OVF_BINS) scripts/mkoverflow.py
	python3 -I scripts/mkoverflow.py $(B)/hmicro.bin $@ $(B)/hmicro-overflow.hex $(OVF_BINS)

$(B)/hmicro-overflow.hex: $(B)/hmicro-overflow.bin
	@test -f $@
