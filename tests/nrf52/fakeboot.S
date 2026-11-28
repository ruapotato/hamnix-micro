/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* What stands in for the MBR and Adafruit's bootloader in the Renode runs
 * (tests/nrf52/renode_resc.sh loads it at address 0): after every reset
 * the processor starts here, and this starts the application the way the
 * bootloader does (bootloader_util_app_start: MSP and PC from the first
 * two words of the application area), in thread mode, interrupts enabled.
 * Nothing else of the bootloader is modelled: not its 500 ms wait for a
 * second tap, not its validity check, not its drive.                     */
        .syntax unified
        .cpu cortex-m4
        .thumb
        .section .text, "ax", %progbits
        .word   0x20040000
        .word   start + 1
        .rept   14
        .word   start + 1
        .endr
start:
        ldr     r0, =APP_START
        ldr     r1, [r0]
        msr     msp, r1
        ldr     r0, [r0, #4]
        mov     lr, #0xFFFFFFFF
        bx      r0
        .ltorg
