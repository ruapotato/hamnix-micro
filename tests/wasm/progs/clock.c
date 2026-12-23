/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* A WASI program for wasm's test: the monotonic clock never goes back.
 * clock_gettime(CLOCK_MONOTONIC) read N times in a row (default 200000),
 * which crosses hundreds of kernel ticks; a reading below the one before is
 * counted.  The kernel's clock is ticks * 1000 + the board's fraction of a
 * tick (sched_now_us); a fraction read across the tick's wrap went back by
 * up to a millisecond (seen by the PLC demo as a negative scan time). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

int main(int argc, char **argv)
{
    long n = argc > 1 ? atol(argv[1]) : 200000;
    uint64_t prev = 0, worst = 0, back = 0, first = 0;
    for (long i = 0; i < n; i++) {
        struct timespec t;
        clock_gettime(CLOCK_MONOTONIC, &t);
        uint64_t us = (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u;
        if (i == 0) first = us;
        if (i && us < prev) {
            back++;
            if (prev - us > worst) worst = prev - us;
        }
        prev = us;
    }
    printf("clock: %ld readings over %llu us, %llu back (worst %llu us): %s\n", n,
           (unsigned long long)(prev - first), (unsigned long long)back, (unsigned long long)worst,
           back ? "wrong" : "monotonic");
    return back ? 1 : 0;
}
