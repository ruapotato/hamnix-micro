/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the one piece of a user program that has to be assembly: the
 * system-call instruction.
 *
 * hmicro_syscall(nr, a0, a1, a2, a3, a4, a5) -> int64, Adder convention:
 * nr in r0:r1, a0 in r2:r3, a1.. in 8-byte slots on the stack.  The kernel
 * reads them from the exception frame the `svc` pushes and from just above
 * it, and writes the result to the frame's r0:r1 (kernel/syscall.ad).
 *
 * The entry point of a program is hmicro_crt_start in user/rt/rt.ad.     */
        .syntax unified
#ifdef HMICRO_CPU_M4                    /* Cortex-M4F: single-precision FPU */
        .cpu cortex-m4
        .fpu fpv4-sp-d16
#elif defined(HMICRO_CPU_M33)           /* Cortex-M33: single precision */
        .cpu cortex-m33
        .fpu fpv5-sp-d16
#else
        .cpu cortex-m7
        .fpu fpv5-d16
#endif
        .thumb

        .section .text.hmicro_syscall, "ax", %progbits
        .global hmicro_syscall
        .thumb_func
        .type   hmicro_syscall, %function
hmicro_syscall:
        svc     #0
        bx      lr
        .size   hmicro_syscall, . - hmicro_syscall

/* hmicro_heap_lo() / hmicro_heap_hi() -> uint64: the heap's bounds
 * (user/rt/prog.ld, prog_rwpi.ld).  A PIE reaches them PC-relative; an RWPI
 * program's data is wherever the kernel put it, at r9 (the static base) plus
 * the link-time offset from the start of the data segment.            */
        .macro  heap_bound name, sym
        .section .text.\name, "ax", %progbits
        .global \name
        .thumb_func
        .type   \name, %function
\name:
        ldr     r0, 1f
#ifdef HMICRO_RWPI
        add     r0, r9
#else
2:      add     r0, pc
#endif
        movs    r1, #0
        bx      lr
        .p2align 2
#ifdef HMICRO_RWPI
1:      .word   \sym(sbrel)
#else
1:      .word   \sym - (2b + 4)
#endif
        .size   \name, . - \name
        .endm

        heap_bound hmicro_heap_lo, __heap_start
/* hmicro_stack_size() -> uint64: the size of the program's stack, as it was
 * linked (-z stack-size; the Makefile defines __hmicro_stack to match).
 * The stack is that many bytes below the argument strings the kernel put
 * at its top; hamsh checks how much of it is left before it recurses. */
        .section .text.hmicro_stack_size, "ax", %progbits
        .global hmicro_stack_size
        .thumb_func
        .type   hmicro_stack_size, %function
hmicro_stack_size:
        ldr     r0, 1f
        movs    r1, #0
        bx      lr
        .p2align 2
1:      .word   __hmicro_stack
        .size   hmicro_stack_size, . - hmicro_stack_size

/* hmicro_data_lo() -> uint64: where the program's .data begins
 * (lib/shmemstat_on.ad).  In an RWPI program that is the static base. */
#ifdef HMICRO_RWPI
        .section .text.hmicro_data_lo, "ax", %progbits
        .global hmicro_data_lo
        .thumb_func
        .type   hmicro_data_lo, %function
hmicro_data_lo:
        mov     r0, r9
        movs    r1, #0
        bx      lr
        .size   hmicro_data_lo, . - hmicro_data_lo
#else
        heap_bound hmicro_data_lo, __data_start
#endif
        heap_bound hmicro_heap_hi, __heap_end

/* ---- test helpers (linked only into a program that calls them) ---------- */
/* hmicro_test_sp_spin(sp): run on with the stack pointer at `sp` and never
 * enter the kernel (user/progs/ptest.ad, lowsp).                          */
        .section .text.hmicro_test_sp_spin, "ax", %progbits
        .global hmicro_test_sp_spin
        .thumb_func
        .type   hmicro_test_sp_spin, %function
hmicro_test_sp_spin:
        mov     sp, r0
1:      b       1b
        .size   hmicro_test_sp_spin, . - hmicro_test_sp_spin

/* hmicro_test_dirty_fp(): leave a recognisable value in every FP register
 * and set the FPSCR flags, as a program that computes would.  For the tests
 * of "a new program starts with clean registers" (user/progs/regprobe.S). */
        .section .text.hmicro_test_dirty_fp, "ax", %progbits
        .global hmicro_test_dirty_fp
        .thumb_func
        .type   hmicro_test_dirty_fp, %function
hmicro_test_dirty_fp:
        movw    r0, #0xBEEF
        movt    r0, #0x5EC0
        .irp    n, 0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        vmov    s\n, r0
        .endr
        mov     r0, #0xF0000000         /* N Z C V */
        orr     r0, r0, #0x9F           /* the cumulative exception flags */
        vmsr    fpscr, r0
        bx      lr
        .size   hmicro_test_dirty_fp, . - hmicro_test_dirty_fp

/* hmicro_test_exec_dirty(path, argv): execve_env(path, argv, 0) made with
 * every callee-saved core register and every FP register holding a
 * recognisable value.  Returns only if the exec failed (the callee-saved
 * registers are restored then).  Adder convention: path in r0:r1, argv in
 * r2:r3.                                                                 */
        .section .text.hmicro_test_exec_dirty, "ax", %progbits
        .global hmicro_test_exec_dirty
        .thumb_func
        .type   hmicro_test_exec_dirty, %function
hmicro_test_exec_dirty:
        push    {r4-r11, lr}
        sub     sp, sp, #20             /* a1 (argv) and a2 (envp), 8 bytes each; 4 to stay 8-aligned */
        str     r2, [sp, #0]
        movs    r2, #0
        str     r2, [sp, #4]
        str     r2, [sp, #8]
        str     r2, [sp, #12]
        mov     r2, r0                  /* a0 = path */
        movs    r3, #0
        bl      hmicro_test_dirty_fp
        movw    r4, #0x1234
        movt    r4, #0x5EC0
        mov     r5, r4
        mov     r6, r4
        mov     r7, r4
        mov     r8, r4
        mov     r10, r4
        mov     r11, r4
#ifndef HMICRO_RWPI
        mov     r12, r9
        mov     r9, r4
#endif
        movs    r0, #10                 /* SYS_EXECVE */
        movs    r1, #0
        svc     #0
#ifndef HMICRO_RWPI
        mov     r9, r12
#endif
        add     sp, sp, #20
        pop     {r4-r11, pc}
        .size   hmicro_test_exec_dirty, . - hmicro_test_exec_dirty

/* hmicro_test_fp_load(): d8-d15 (s16-s31), the floating-point registers a
 * function must preserve, get a value each.  hmicro_test_fp_check() -> 1
 * when they still hold them.  hmicro_test_fp_scribble(): other values, as
 * a note handler that computes would leave (it never returns, so nobody
 * restores them for it: noted(0) must).  For user/progs/notetest.ad.    */
        .section .text.hmicro_test_fp_load, "ax", %progbits
        .global hmicro_test_fp_load
        .thumb_func
        .type   hmicro_test_fp_load, %function
hmicro_test_fp_load:
        movw    r0, #0x0D80
        movt    r0, #0x4D8F
        .irp    n, 16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        adds    r0, #1
        vmov    s\n, r0
        .endr
        bx      lr
        .size   hmicro_test_fp_load, . - hmicro_test_fp_load

        .section .text.hmicro_test_fp_check, "ax", %progbits
        .global hmicro_test_fp_check
        .thumb_func
        .type   hmicro_test_fp_check, %function
hmicro_test_fp_check:
        movw    r2, #0x0D80
        movt    r2, #0x4D8F
        movs    r0, #1
        .irp    n, 16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        adds    r2, #1
        vmov    r3, s\n
        cmp     r3, r2
        it      ne
        movne   r0, #0
        .endr
        movs    r1, #0
        bx      lr
        .size   hmicro_test_fp_check, . - hmicro_test_fp_check

        .section .text.hmicro_test_fp_scribble, "ax", %progbits
        .global hmicro_test_fp_scribble
        .thumb_func
        .type   hmicro_test_fp_scribble, %function
hmicro_test_fp_scribble:
        movw    r0, #0x5C5C
        movt    r0, #0x5C5C
        .irp    n, 16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        vmov    s\n, r0
        .endr
        bx      lr
        .size   hmicro_test_fp_scribble, . - hmicro_test_fp_scribble

/* hmicro_test_low_stack(sp, flag): move the stack pointer to `sp` and
 * compute there until *flag is not 0 (it never is, in the test: the
 * process is ended from outside).  Does not return.                     */
        .section .text.hmicro_test_low_stack, "ax", %progbits
        .global hmicro_test_low_stack
        .thumb_func
        .type   hmicro_test_low_stack, %function
hmicro_test_low_stack:
        bic     r0, r0, #7
        mov     sp, r0
1:      ldr     r3, [r2]
        cmp     r3, #0
        beq     1b
2:      b       2b
        .size   hmicro_test_low_stack, . - hmicro_test_low_stack


/* Atomic operations on a 32-bit word, for lib/thread.ad (threads of one
 * process share their memory).  LDREX/STREX; an exception between the two
 * (a context switch) clears the exclusive monitor and the STREX fails, so
 * the loop retries.  Adder convention: every argument 64 bits wide, the
 * first in r0:r1, the second in r2:r3, the third at [sp].
 *
 * hmicro_aadd(addr, delta) -> the word's new value (sign-extended)       */
        .section .text.hmicro_aadd, "ax", %progbits
        .global hmicro_aadd
        .thumb_func
        .type   hmicro_aadd, %function
hmicro_aadd:
1:      ldrex   r1, [r0]
        adds    r1, r1, r2
        strex   r12, r1, [r0]
        cmp     r12, #0
        bne     1b
        mov     r0, r1
        asrs    r1, r0, #31
        bx      lr
        .size   hmicro_aadd, . - hmicro_aadd

/* hmicro_cas(addr, old, new) -> 1 when the word held `old` and now holds
 * `new`, else 0 (nothing written)                                       */
        .section .text.hmicro_cas, "ax", %progbits
        .global hmicro_cas
        .thumb_func
        .type   hmicro_cas, %function
hmicro_cas:
        ldr     r3, [sp]
1:      ldrex   r1, [r0]
        cmp     r1, r2
        bne     2f
        strex   r12, r3, [r0]
        cmp     r12, #0
        bne     1b
        movs    r0, #1
        movs    r1, #0
        bx      lr
2:      clrex
        movs    r0, #0
        movs    r1, #0
        bx      lr
        .size   hmicro_cas, . - hmicro_cas
