/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* The C library of the WebAssembly runner (user/progs/wasm.c, lib/wasmrt). */
#ifndef WASMRT_STDLIB_H
#define WASMRT_STDLIB_H
#include <stddef.h>
void *malloc(size_t n);
void *calloc(size_t n, size_t size);
void *realloc(void *p, size_t n);
void free(void *p);
void abort(void) __attribute__((noreturn));
void exit(int code) __attribute__((noreturn));
int abs(int v);
long strtol(const char *s, char **end, int base);
unsigned long strtoul(const char *s, char **end, int base);
long long strtoll(const char *s, char **end, int base);
unsigned long long strtoull(const char *s, char **end, int base);
double strtod(const char *s, char **end);
#endif
