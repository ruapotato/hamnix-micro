/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- vector tables for QEMU `mps2-an500`; included by
 * arch/armv7m/startup.S (moved there from unchanged).                    */
/* Address 0 holds only what reset needs: the core reads the initial MSP and
 * the reset vector from there before any code runs.  The rest of the first
 * 4 KB of the image is empty and becomes an MPU no-access region (the null
 * pointer guard, kernel/mpu.ad), so the real vector table lives behind it and
 * hmicro_start() points VTOR at it.  Until then interrupts are masked; a fault
 * that early still finds a handler through the copies below.              */
        .section .boot_vectors, "a", %progbits
        .global hmicro_boot_vectors
        .type hmicro_boot_vectors, %object
hmicro_boot_vectors:
        .word   __stack_top             /*  0 initial MSP                 */
        .word   Reset_Handler           /*  1 reset                       */
        .word   nmi_handler             /*  2 NMI                         */
        .word   HardFault_Handler       /*  3                             */
        .word   MemManage_Handler       /*  4                             */
        .word   BusFault_Handler        /*  5                             */
        .word   UsageFault_Handler      /*  6                             */
        .size hmicro_boot_vectors, . - hmicro_boot_vectors

        .section .vectors, "a", %progbits
        .balign 128                     /* VTOR bits [6:0] are zero       */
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
        .word   0, 0, 0, 0              /*  7..10 reserved                */
        .word   svc_handler             /* 11 SVCall     (weak)           */
        .word   debugmon_handler        /* 12                             */
        .word   0                       /* 13 reserved                    */
        .word   pendsv_handler          /* 14 PendSV     (weak)           */
        .word   systick_handler         /* 15 SysTick    (Adder, weak)    */
        .word   uart0_rx_handler        /* 16 IRQ 0: UART0 receive (weak) */
        .rept   7                       /* 17.. external interrupts 1..7  */
        .word   irq_default_handler
        .endr
        .word   model_timer_handler     /* IRQ 8: TIMER0 (weak): the kit
                                           test's sound clock             */
        .rept   5                       /* external interrupts 9..13      */
        .word   irq_default_handler
        .endr
        .word   dma0_irq_handler        /* IRQ 14 (weak): the kit test's
                                           eDMA model raises the Teensy's
                                           DMA channel 0 interrupt here    */
        .rept   17                      /* external interrupts 15..31     */
        .word   irq_default_handler
        .endr
        .size hmicro_vectors, . - hmicro_vectors

