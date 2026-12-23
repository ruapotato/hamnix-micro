/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* bounds TEST: a WASI call whose count or length, times a record's size or
 * added to an address, wraps in 32 bits (tests/wasm/wasm_test.py).  The
 * runner must refuse it: a trap, or EINVAL (28), never work outside this
 * module's memory.                                                        */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define W(n) __attribute__((import_module("wasi_snapshot_preview1"), import_name(n)))
W("fd_write") int32_t wr(int32_t fd, const void *iov, uint32_t n, uint32_t *done);
W("fd_read") int32_t rd(int32_t fd, const void *iov, uint32_t n, uint32_t *done);
W("poll_oneoff") int32_t pl(const void *in, void *out, uint32_t n, uint32_t *ne);
W("path_create_directory") int32_t mk(int32_t fd, const char *p, uint32_t n);

int main(int argc, char **argv)
{
    static uint32_t rec[64], done;
    const char *t = argc > 1 ? argv[1] : "";
    int r = -1;
    if (!strcmp(t, "write")) r = wr(1, rec, 0x20000000u, &done);        /* * 8 = 2^32 */
    if (!strcmp(t, "read")) r = rd(0, rec, 0x20000000u, &done);
    if (!strcmp(t, "poll")) r = pl(rec, rec, 0x05555556u, &done);       /* * 48 = 2^32 + 32 */
    if (!strcmp(t, "path")) r = mk(3, "x", 0xfffffff0u);
    if (!strcmp(t, "iov")) {
        rec[0] = 64; rec[1] = 0xfffffff0u;                              /* 64 + len wraps */
        r = wr(1, rec, 1, &done);
    }
    printf("%s: %d\n", t, r);
    return 0;
}
