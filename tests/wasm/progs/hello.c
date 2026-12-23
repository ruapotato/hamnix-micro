/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* A WASI program for wasm's test (tests/wasm/run.sh): arguments, output, a
 * file written and read back, the clock, and the exit status. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

int main(int argc, char **argv)
{
    printf("hello from wasm\n");
    for (int i = 1; i < argc; i++)
        printf("  arg: %s\n", argv[i]);
    FILE *f = fopen("/tmp/wasm.txt", "w");
    if (!f) { perror("fopen w"); return 2; }
    fprintf(f, "written by wasm %d\n", 42);
    fclose(f);
    char line[64] = { 0 };
    f = fopen("/tmp/wasm.txt", "r");
    if (!f || !fgets(line, sizeof line, f)) { perror("fopen r"); return 3; }
    fclose(f);
    printf("read back: %s", line);
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    struct timespec ts = { 0, 50 * 1000 * 1000 };
    nanosleep(&ts, NULL);
    clock_gettime(CLOCK_MONOTONIC, &b);
    long ms = (b.tv_sec - a.tv_sec) * 1000 + (b.tv_nsec - a.tv_nsec) / 1000000;
    printf("slept %s\n", ms >= 50 && ms < 200 ? "ok" : "wrong");
    return argc > 1 && strcmp(argv[1], "fail") == 0 ? 7 : 0;
}
