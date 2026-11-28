/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- stage-0 (stage0.S): FW_STAGE0_SIZE bytes at the start of
 * the application area.  __app_start, __fl_start and fl_entry come from
 * the command line (the Makefile takes the last two from flasher.elf).   */
ENTRY(s0_reset)
MEMORY
{
    FLASH (rx) : ORIGIN = __app_start, LENGTH = 0x2000
}
SECTIONS
{
    .stage0 :
    {
        KEEP(*(.s0vectors))
        KEEP(*(.s0text))
        . = ALIGN(4);
        __s0_end = .;
    } > FLASH
    /DISCARD/ : { *(.ARM.exidx* .ARM.extab* .ARM.attributes .comment .note*) }
    ASSERT(s0_table == __app_start + 0x40, "stage-0's table must be at +0x40")
}
