/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- stage-0 of the nRF52840 image: the first FW_STAGE0_SIZE
 * bytes of the application area (docs/update.md).  Adafruit's bootloader
 * starts an application by loading MSP and PC from the first two words of
 * that area; so it starts this.  All it does is copy the flasher (the
 * blob built from flasher.c) to RAM and enter it with FW_MODE_BOOT; the
 * flasher starts the system image at FW_MAIN_START, or stays.
 *
 * A normal firmware update never writes these pages, so whatever state
 * the rest of the application area is in, a reset ends in the flasher or
 * in a system that passed its check.                                      */
#include "fwimage.h"
        .syntax unified
        .cpu cortex-m4
        .thumb

        .section .s0vectors, "a", %progbits
        .global s0_vectors
s0_vectors:
        .word   0x20040000              /*  0 initial MSP: the end of RAM   */
        .word   s0_reset                /*  1 reset                         */
        .rept   14                      /*  2..15: faults, with interrupts
                                              masked: start again           */
        .word   s0_fault
        .endr
        /* FW_S0_OFF: the table the kernel (soc/nrf52/fwupdate.ad) and the
         * tools read                                                       */
        .global s0_table
s0_table:
        .word   FW_S0_MAGIC
        .word   FW_S0_VERSION
        .word   FW_PROTO
        .word   s0_blob
        .word   s0_blob_end - s0_blob
        .word   __fl_start
        .word   fl_entry
        .word   FW_STAGE0_SIZE
        .word   FW_BASE_END
        .word   FW_WDT_SECONDS
        .word   FW_WRITE_END
        .word   0, 0, 0, 0, 0

        .section .s0text, "ax", %progbits
        .global s0_reset
        .thumb_func
        .type   s0_reset, %function
s0_reset:
        cpsid   i
        ldr     r0, =0x20040000
        mov     sp, r0
        ldr     r0, =s0_blob
        ldr     r1, =s0_blob_end
        ldr     r2, =__fl_start
1:      cmp     r0, r1
        ittt    lo
        ldrlo   r3, [r0], #4
        strlo   r3, [r2], #4
        blo     1b
        movs    r0, #FW_MODE_BOOT
        ldr     r3, =fl_entry
        bx      r3
        .size   s0_reset, . - s0_reset

        .thumb_func
        .type   s0_fault, %function
s0_fault:
        ldr     r0, =0xE000ED0C         /* AIRCR */
        ldr     r1, =0x05FA0004         /* VECTKEY | SYSRESETREQ */
1:      str     r1, [r0]
        b       1b
        .size   s0_fault, . - s0_fault
        .ltorg

        .balign 4
        .global s0_blob
s0_blob:
        .incbin FLASHER_BIN
        .balign 4
s0_blob_end:
