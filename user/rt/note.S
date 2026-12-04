/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the note every program carries.
 *
 * A FAT card keeps no permission bits, so "this file may be run" has to be
 * in the file.  This note is it: the kernel (kernel/proc.ad, _notes) runs a
 * program only if it has the note and the note names the board the kernel
 * was built for.  A program built for another board (another CPU, other
 * buffer sizes, another program format) is refused with
 * "exec: built for X, this is Y" instead of crashing.
 *
 *   type 2, 20 bytes: __hmicro_flags, then HMICRO_BOARD (the Makefile's
 *   BOARD) NUL-padded to 16 bytes
 *
 * Flags (the Makefile: EXTMEM_<name>, FASTMEM_<name>):
 *   1  put the program in external RAM (PSRAM) first, where there is some
 *   2  put it in on-chip RAM first, whatever its size
 * kernel/proc.ad, _place.                                                */
        .section .note.hmicro, "a", %note
        .p2align 2
        .long   8                       /* namesz */
        .long   20                      /* descsz */
        .long   2                       /* type */
        .ascii  "HMicro\0\0"
        .long   __hmicro_flags
1:      .ascii  HMICRO_BOARD
        .space  16 - (. - 1b)
