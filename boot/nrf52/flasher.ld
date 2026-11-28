/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the flasher, linked to run from the top 16 KB of the
 * nRF52840's RAM (flasher.c).  Only this memory region exists here: any
 * reference to something outside it is a link error.  The blob (entry
 * first, then code, constants and data) is what stage0.S carries in flash
 * and what gets copied; .bss and the stack follow it in RAM.             */
ENTRY(fl_entry)
MEMORY
{
    RAM (rwx) : ORIGIN = 0x2003C000, LENGTH = 16K
}
SECTIONS
{
    .blob :
    {
        __fl_start = .;
        KEEP(*(.entry))
        *(.text .text.*)
        *(.rodata .rodata.*)
        *(.data .data.*)
        . = ALIGN(4);
        __fl_end = .;
    } > RAM
    .bss (NOLOAD) : ALIGN(4)
    {
        __fl_bss_start = .;
        *(.bss .bss.*)
        *(COMMON)
        . = ALIGN(4);
        __fl_bss_end = .;
    } > RAM
    /DISCARD/ : { *(.ARM.exidx* .ARM.extab* .ARM.attributes .comment .note*) }
    __fl_stack_top = ORIGIN(RAM) + LENGTH(RAM);
    ASSERT(__fl_stack_top - __fl_bss_end >= 2048, "less than 2 KB of stack left for the flasher")
    ASSERT((fl_entry & ~1) == __fl_start, "the flasher's entry must be its first byte")
}
