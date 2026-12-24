/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* bounds TEST: a WASI call whose count or length, times a record's size or
 * added to an address, wraps in 32 bits (tests/wasm/wasm_test.py).  The
 * runner must refuse it: a trap, or EINVAL (28), never work outside this
 * module's memory.  `align`: results asked for at odd addresses arrive
 * (the runner may not fault on them).                                     */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define W(n) __attribute__((import_module("wasi_snapshot_preview1"), import_name(n)))
W("fd_write") int32_t wr(int32_t fd, const void *iov, uint32_t n, uint32_t *done);
W("fd_read") int32_t rd(int32_t fd, const void *iov, uint32_t n, uint32_t *done);
W("poll_oneoff") int32_t pl(const void *in, void *out, uint32_t n, uint32_t *ne);
W("path_create_directory") int32_t mk(int32_t fd, const char *p, uint32_t n);
W("fd_prestat_get") int32_t ps(int32_t fd, void *out);
W("clock_time_get") int32_t ct(int32_t id, uint64_t precision, void *out);
W("clock_res_get") int32_t cr(int32_t id, void *out);
W("args_sizes_get") int32_t as(void *argc, void *size);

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
    if (!strcmp(t, "align")) {
        /* results asked for at addresses that are no multiple of 4 or 8:
         * allowed in WebAssembly, and each must arrive whole */
        static uint8_t b[96];
        uint32_t v[2];
        uint64_t q;
        int bad = 0;
        for (int off = 1; off < 8; off++) {
            memset(b, 0xee, sizeof b);
            if (ps(3, b + off) != 0) bad |= 1;
            memcpy(v, b + off, 8);
            if (v[0] != 0 || v[1] != 1 || b[off - 1] != 0xee || b[off + 8] != 0xee) bad |= 1;
            memset(b, 0xee, sizeof b);
            if (ct(1, 0, b + off) != 0) bad |= 2;
            memcpy(&q, b + off, 8);
            if (q == 0xeeeeeeeeeeeeeeeeull || q == 0 || b[off - 1] != 0xee || b[off + 8] != 0xee) bad |= 2;
            memset(b, 0xee, sizeof b);
            if (cr(1, b + off) != 0) bad |= 4;
            memcpy(&q, b + off, 8);
            if (q != 1000) bad |= 4;
            memset(b, 0xee, sizeof b);
            if (as(b + off, b + off + 16) != 0) bad |= 8;
            memcpy(v, b + off, 4);
            memcpy(v + 1, b + off + 16, 4);
            if (v[0] != 2 || v[1] < 6) bad |= 8;
            memset(b, 0xee, sizeof b);
            rec[0] = (uint32_t)(uintptr_t)"";
            rec[1] = 0;
            if (wr(1, rec, 1, (uint32_t *)(b + off)) != 0) bad |= 16;
            memcpy(v, b + off, 4);
            if (v[0] != 0) bad |= 16;
        }
        r = bad;
    }
    if (!strcmp(t, "forever")) {
        /* one clock subscription, relative, 2^64 - 1 ns: sleeps until the
         * program is ended */
        static uint8_t sub[48], ev[32];
        memset(sub + 24, 0xff, 8);
        r = pl(sub, ev, 1, &done);
    }
    printf("%s: %d\n", t, r);
    return 0;
}
