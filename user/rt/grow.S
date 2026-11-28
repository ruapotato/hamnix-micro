/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the note of a program whose memory grows while it runs.
 *
 * A program is given one block of memory when it starts and may move the
 * block's end later (hmicro_brk in user/rt/rt.ad).  A block grows only
 * where it lies, and must be aligned to the MPU region that covers it, so
 * the kernel has to know when it PLACES the block how large it may become.
 * This note says so: __hmicro_grow bytes (the whole block: stack, data and
 * heap).  It is linked into a program for which the Makefile has
 * GROW_<name> (the shell); kernel/proc.ad, _note_grow, reads it.          */
        .section .note.hmicro, "a", %note
        .p2align 2
        .long   8                       /* namesz */
        .long   4                       /* descsz */
        .long   1                       /* type */
        .ascii  "HMicro\0\0"
        .long   __hmicro_grow
