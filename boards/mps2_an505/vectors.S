/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- vector table for QEMU `mps2-an505` (Cortex-M33); included by
 * arch/armv7m/startup.S.
 *
 * The core starts in the Secure state from INITSVTOR = 0x10000000 (QEMU
 * hw/arm/mps2-tz.c, an505: init_svtor), the Secure alias of the code SSRAM,
 * so the table is the first thing in the image and VTOR stays where reset
 * put it.  Address 0 (the same memory's Non-secure alias) is not used: the
 * null-pointer guard there is an MPU region of its own (kernel/mpu_v8.ad).
 *
 * External interrupts: the SSE-200 has 32 of its own (0..31); the FPGA's
 * start at 32 (QEMU mps2-tz.c: "the first external-to-the-SSE interrupt is
 * 32"): UART0 receive 32, transmit 33, ..., the LAN9118 48.  The table
 * stops after IRQ 63; nothing above is enabled.                            */
        .section .vectors, "a", %progbits
        .balign 512                     /* VTOR: aligned to the power of two
                                           above the table's 320 bytes   */
        .global hmicro_vectors
        .type hmicro_vectors, %object
hmicro_vectors:
        .word   __stack_top             /*  0 initial MSP                 */
        .word   Reset_Handler           /*  1 reset                       */
        .word   nmi_handler             /*  2 NMI                         */
        .word   HardFault_Handler       /*  3                             */
        .word   MemManage_Handler       /*  4                             */
        .word   BusFault_Handler        /*  5                             */
        .word   UsageFault_Handler      /*  6                             */
        .word   hmicro_securefault      /*  7 SecureFault (Armv8-M)       */
        .word   0, 0, 0                 /*  8..10 reserved                */
        .word   svc_handler             /* 11 SVCall     (weak)           */
        .word   debugmon_handler        /* 12                             */
        .word   0                       /* 13 reserved                    */
        .word   pendsv_handler          /* 14 PendSV     (weak)           */
        .word   systick_handler         /* 15 SysTick    (Adder, weak)    */
        .rept   32                      /* IRQ 0..31: the SSE-200's own    */
        .word   irq_default_handler
        .endr
        .word   uart0_rx_handler        /* IRQ 32: UART0 receive (weak)   */
        .rept   15                      /* IRQ 33..47                     */
        .word   irq_default_handler
        .endr
        .word   lan9118_irq_handler     /* IRQ 48 (weak): the LAN9118
                                           Ethernet controller (/net/ether0) */
        .rept   15                      /* IRQ 49..63                     */
        .word   irq_default_handler
        .endr
        .size hmicro_vectors, . - hmicro_vectors

/* SecureFault: nothing here sets up the SAU, so it should never come; if it
 * does, the fault report says which exception it was (7).                */
        .section .text.hmicro_securefault, "ax", %progbits
        .global hmicro_securefault
        .thumb_func
        .type   hmicro_securefault, %function
hmicro_securefault:
        movs    r0, #7
        b       hmicro_fault_entry
        .size   hmicro_securefault, . - hmicro_securefault
