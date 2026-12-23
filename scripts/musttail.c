/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* The Makefile's question to a compiler (WASM_CLANG): a guaranteed tail call
 * whose stack argument is not the caller's own, as every arithmetic
 * operation of third_party/wasm3 makes.  LLVM 19 fails on it for ARM.     */
typedef void *(*op)(void **pc, void *sp, void *mem, long long r0, double fp0);

void *musttail(void **pc, void *sp, void *mem, long long r0, double fp0)
{
    r0 += *(int *)sp;
    __attribute__((musttail)) return ((op)*pc)(pc + 1, sp, mem, r0, fp0);
}
