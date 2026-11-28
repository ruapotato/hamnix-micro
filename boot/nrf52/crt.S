/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the flasher's own start-up (it runs from RAM, linked by
 * flasher.ld; see flasher.c).  fl_entry(mode) is entered by stage-0's reset
 * stub (thread mode) or by the running kernel (handler mode, from a system
 * call), with whatever stack and vector table the caller had.  It never
 * returns.                                                                */
        .syntax unified
        .cpu cortex-m4
        .thumb

        .section .entry, "ax", %progbits
        .global fl_entry
        .thumb_func
        .type   fl_entry, %function
fl_entry:
        cpsid   i
        ldr     r1, =__fl_stack_top
        mov     sp, r1
        /* Exceptions cannot be taken with PRIMASK set, except faults and
         * NMI: they go to a table in RAM whose every entry resets the
         * chip.  (The caller's table may be in a page that is about to be
         * erased.)                                                        */
        ldr     r1, =fl_vectors
        ldr     r2, =0xE000ED08         /* VTOR */
        str     r1, [r2]
        ldr     r1, =__fl_bss_start
        ldr     r2, =__fl_bss_end
        movs    r3, #0
1:      cmp     r1, r2
        itt     lo
        strlo   r3, [r1], #4
        blo     1b
        bl      fl_main
        b       fl_fault
        .size   fl_entry, . - fl_entry

        .global fl_fault
        .thumb_func
        .type   fl_fault, %function
fl_fault:
        ldr     r0, =0xE000ED0C         /* AIRCR */
        ldr     r1, =0x05FA0004         /* VECTKEY | SYSRESETREQ */
1:      str     r1, [r0]
        b       1b
        .size   fl_fault, . - fl_fault

/* fl_start_image(vectors): what a boot loader does: the image's vector
 * table, its stack pointer, its reset handler.  Thread mode only (the
 * flasher starts an image only when it was entered from reset).         */
        .global fl_start_image
        .thumb_func
        .type   fl_start_image, %function
fl_start_image:
        ldr     r2, =0xE000ED08
        str     r0, [r2]
        ldr     r1, [r0]
        ldr     r2, [r0, #4]
        msr     msp, r1
        mov     lr, #0xFFFFFFFF
        bx      r2
        .size   fl_start_image, . - fl_start_image
        .ltorg

        .section .rodata.fl_vectors, "a", %progbits
        .balign 128
        .global fl_vectors
fl_vectors:
        .word   __fl_stack_top
        .rept   15
        .word   fl_fault
        .endr
