/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
#ifndef WASMRT_ASSERT_H
#define WASMRT_ASSERT_H
#ifdef NDEBUG
#define assert(e) ((void)0)
#else
void wasmrt_assert_fail(const char *e, const char *file, int line) __attribute__((noreturn));
#define assert(e) ((e) ? (void)0 : wasmrt_assert_fail(#e, __FILE__, __LINE__))
#endif
#endif
