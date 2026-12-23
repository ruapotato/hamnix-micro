/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* A WASI program for wasm's test: recursion and integer work (fib N, and
 * the time it took); `fib deep` recurses without end, which must end the
 * program with a trap, not the system; `fib spin` loops for ever (Ctrl-C). */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

#include <string.h>

static int fib(int n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }

/* through a volatile pointer: the compiler cannot make a loop of it */
static int deep(int n);
static int (*volatile again)(int) = deep;
static int deep(int n) { return again(n + 1) + n; }

int main(int argc, char **argv)
{
    if (argc > 1 && strcmp(argv[1], "deep") == 0) return deep(0);
    if (argc > 1 && strcmp(argv[1], "spin") == 0) for (volatile int i = 0;; i++) {}
    int n = argc > 1 ? atoi(argv[1]) : 20;
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    int r = fib(n);
    clock_gettime(CLOCK_MONOTONIC, &b);
    long us = (b.tv_sec - a.tv_sec) * 1000000 + (b.tv_nsec - a.tv_nsec) / 1000;
    printf("fib(%d) = %d in %ld ms\n", n, r, us / 1000);
    return 0;
}
