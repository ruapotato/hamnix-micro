/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* The functions are the compiler's own: on the Cortex-M7's FPv5 each is one
 * instruction (vsqrt, vrintm/p/z/r, vabs ...); elsewhere they would be calls
 * to lib/wasmrt/libc.c.                                                   */
#ifndef WASMRT_MATH_H
#define WASMRT_MATH_H
#define NAN       __builtin_nanf("")
#define INFINITY  __builtin_inff()
#define HUGE_VAL  __builtin_huge_val()
#define isnan(x)    __builtin_isnan(x)
#define isinf(x)    __builtin_isinf(x)
#define signbit(x)  __builtin_signbit(x)
#define sqrt(x)     __builtin_sqrt(x)
#define sqrtf(x)    __builtin_sqrtf(x)
#define floor(x)    __builtin_floor(x)
#define floorf(x)   __builtin_floorf(x)
#define ceil(x)     __builtin_ceil(x)
#define ceilf(x)    __builtin_ceilf(x)
#define trunc(x)    __builtin_trunc(x)
#define truncf(x)   __builtin_truncf(x)
#define rint(x)     __builtin_rint(x)
#define rintf(x)    __builtin_rintf(x)
#define nearbyint(x)  __builtin_rint(x)
#define nearbyintf(x) __builtin_rintf(x)
#define fabs(x)     __builtin_fabs(x)
#define fabsf(x)    __builtin_fabsf(x)
#define copysign(x, y)  __builtin_copysign(x, y)
#define copysignf(x, y) __builtin_copysignf(x, y)
#define fmin(x, y)  __builtin_fmin(x, y)
#define fminf(x, y) __builtin_fminf(x, y)
#define fmax(x, y)  __builtin_fmax(x, y)
#define fmaxf(x, y) __builtin_fmaxf(x, y)
#endif
