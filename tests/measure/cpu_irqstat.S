/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* arch/armv7m/cpu.S with cpu_irq_save and cpu_irq_restore that time every
 * outermost critical section (tests/measure/irqoff.sh links this file in
 * place of cpu.o; tests/measure/irqstat.ad keeps the table).  Everything
 * else is arch/armv7m/cpu.S itself, included below with the two routines
 * renamed out of the way.
 *
 * The clock is the SysTick current-value register (0xE000E018: counts down
 * from 24999 at 25 MHz on QEMU's mps2 boards, one tick period per
 * millisecond), which under -icount moves with the instructions executed. */
        .syntax unified
        .thumb

#define cpu_irq_save    cpu_irq_save_plain
#define cpu_irq_restore cpu_irq_restore_plain
#include "../../arch/armv7m/cpu.S"
#undef cpu_irq_save
#undef cpu_irq_restore

        .section .bss.irqstat_asm, "aw", %nobits
        .balign 4
is_t0:  .space  4                       /* SysTick value at the save      */
is_lr:  .space  4                       /* who opened the section         */
is_pend:.space  4                       /* was a tick already pending     */

        .section .text.cpu_irq_save, "ax", %progbits
        .global cpu_irq_save
        .thumb_func
        .type   cpu_irq_save, %function
cpu_irq_save:
        mrs     r0, basepri
        movs    r1, #0x40
        msr     basepri_max, r1
        cbnz    r0, 1f                  /* nested: the outer one is timed  */
        ldr     r1, =0xE000E018
        ldr     r2, [r1]
        ldr     r3, =is_t0
        str     r2, [r3]
        str     lr, [r3, #4]
        ldr     r1, =0xE000ED04         /* ICSR: PENDSTSET is bit 26       */
        ldr     r2, [r1]
        lsrs    r2, r2, #26
        and     r2, r2, #1
        str     r2, [r3, #8]
1:      movs    r1, #0
        bx      lr
        .ltorg

        .section .text.cpu_irq_restore, "ax", %progbits
        .global cpu_irq_restore
        .thumb_func
        .type   cpu_irq_restore, %function
cpu_irq_restore:
        cbnz    r0, 2f                  /* still inside an outer section   */
        mrs     r1, basepri
        cbz     r1, 2f                  /* was not masked at all           */
        ldr     r1, =0xE000E018
        ldr     r2, [r1]                /* now (counts DOWN)               */
        ldr     r3, =is_t0
        ldr     r1, [r3]                /* then                            */
        subs    r1, r1, r2              /* counts elapsed, if no wrap      */
        mov     r12, #0                 /* crossed a tick boundary?        */
        bpl     3f
        movw    r2, #25000
        add     r1, r1, r2
        mov     r12, #1
3:      ldr     r2, =0xE000ED04
        ldr     r2, [r2]
        lsrs    r2, r2, #26
        and     r2, r2, #1
        push    {r0, r4, r5, lr}
        ldr     r4, [r3, #8]
        cmp     r2, r4                  /* a tick became pending inside    */
        it      ne
        movne   r12, #1
        ldr     r0, [r3, #4]            /* arg0 = site (r0:r1)             */
        mov     r2, r1                  /* arg1 = counts (r2:r3)           */
        movs    r1, #0
        movs    r3, #0
        sub     sp, #16                 /* arg2 = crossed, arg3 = who      */
        str     r12, [sp]               /* closes it (stack, 64 bits each) */
        str     r3, [sp, #4]
        str     lr, [sp, #8]
        str     r3, [sp, #12]
        bl      irqstat_note
        add     sp, #16
        pop     {r0, r4, r5, lr}
2:      msr     basepri, r0
        bx      lr
        .ltorg
