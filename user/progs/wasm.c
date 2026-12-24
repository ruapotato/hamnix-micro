/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- wasm FILE.wasm [ARG ...]: run a WebAssembly program.
 *
 * The module is interpreted by wasm3 (third_party/wasm3) inside this
 * process, so a WebAssembly program is an ordinary process: its own MPU
 * block, its own namespace, killed by a note like any other.  Its linear
 * memory and wasm3's compiled code are this process's heap
 * (lib/wasmrt/libc.c: user/rt/rt.ad's allocator, which grows into pieces).
 *
 * The system interface is a subset of WASI preview 1
 * (wasi_snapshot_preview1), on the system calls:
 *
 *   args, environ (empty), clock_time_get, random_get (/dev/random; see
 *   there for a board without it),
 *   proc_exit, sched_yield, poll_oneoff (clock subscriptions: sleep),
 *   fd_read, fd_write, fd_seek, fd_tell, fd_close, fd_fdstat_get,
 *   fd_fdstat_set_flags, fd_filestat_get, fd_readdir, fd_prestat_get,
 *   fd_prestat_dir_name, path_open, path_filestat_get,
 *   path_create_directory, path_unlink_file, path_remove_directory,
 *   path_rename
 *
 * One directory is pre-opened: wasm fd 3 is the root of the process's
 * namespace, so /dev, /proc, /n/... are there as for any program.  The C
 * library of WASI (wasi-libc) resolves a relative path against "/" as well:
 * a program is given absolute paths (docs/wasm.md).                      */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wasm3.h"
#include "wasmrt.h"

#define USAGE "usage: wasm [-s STACK] FILE.wasm [ARG ...]\n"

/* WASI's numbers */
#define E_SUCCESS   0
#define E_BADF      8
#define E_EXIST     20
#define E_INVAL     28
#define E_IO        29
#define E_ISDIR     31
#define E_NOENT     44
#define E_NOMEM     48
#define E_NOSYS     52
#define E_NOTDIR    54
#define E_SPIPE     70

#define FT_UNKNOWN  0
#define FT_CHARDEV  2
#define FT_DIR      3
#define FT_REGULAR  4

#define O_CREAT     1
#define O_DIRECTORY 2
#define O_EXCL      4
#define O_TRUNC     8

#define R_FD_READ   (1ull << 1)
#define R_FD_SEEK   (1ull << 2)
#define R_FD_TELL   (1ull << 5)
#define R_FD_WRITE  (1ull << 6)

#define FDF_APPEND  1

#define NFD 32
struct wfd {
    int  host;          /* the system's fd; -1 free */
    int  dir;           /* a directory (fd_readdir) */
    char *list;         /* a directory's names, "NAME\n" each, read at the first fd_readdir */
    uint32_t nlist;
};
static struct wfd fds[NFD];
#define FD_ROOT 3       /* the pre-opened directory: no host fd of its own */

static int    wargc;
static char **wargv;
static int    exit_code;

/* ---- helpers ------------------------------------------------------------- */
static uint64_t P(const void *p) { return (uint64_t)(uintptr_t)p; }

static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static uint64_t le64(const uint8_t *p) { return le32(p) | (uint64_t)le32(p + 4) << 32; }

/* A 9P stat (sys_stat_p9): mode at 21 (DMDIR is its top bit), length at 33. */
struct st { int ok, dir; uint64_t size, path, mtime; };

static struct st stat_buf(const uint8_t *b, int64_t n)
{
    struct st s = { 0, 0, 0, 0, 0 };
    if (n < 41) return s;
    s.ok = 1;
    s.dir = (le32(b + 21) & 0x80000000u) != 0;
    s.size = le64(b + 33);
    s.path = le64(b + 13);
    s.mtime = le32(b + 29);
    return s;
}

static struct st stat_path(const char *path)
{
    uint8_t b[256];
    return stat_buf(b, sys_stat_p9(P(path), P(b), sizeof b));
}

static struct st stat_fd(int fd)
{
    uint8_t b[256];
    return stat_buf(b, sys_fstat_p9(fd, P(b), sizeof b));
}

static int fd_new(int host)
{
    for (int i = FD_ROOT + 1; i < NFD; i++)
        if (fds[i].host < 0 && !fds[i].dir) {
            fds[i].host = host;
            return i;
        }
    return -1;
}

static void fd_free(int i)
{
    free(fds[i].list);
    fds[i] = (struct wfd){ -1, 0, NULL, 0 };
}

/* wasm fd -> the system's fd, or -1 */
static int host_of(uint32_t fd) { return fd < NFD ? fds[fd].host : -1; }

/* "/" + the path the program named relative to the pre-opened root; NULL
 * when it is not a string inside the memory.                            */
static char *host_path(void *mem, uint32_t dirfd, const char *p, uint32_t len)
{
    if (dirfd != FD_ROOT) return NULL;
    size_t memsize = m3_GetMemorySizeAt(mem);
    /* two comparisons, not a sum: the program's numbers may wrap one */
    if ((const uint8_t *)p < (const uint8_t *)mem) return NULL;
    size_t at = (size_t)((const uint8_t *)p - (const uint8_t *)mem);
    if (at > memsize || len > memsize - at) return NULL;
    char *s = malloc(len + 2);
    if (!s) return NULL;
    s[0] = '/';
    memcpy(s + 1, p, len);
    s[len + 1] = 0;
    return s;
}

/* A value into the module's memory: at any address.  WebAssembly has no
 * alignment rule for a pointer, and a store through a uint32_t * or a
 * uint64_t * may be compiled to an instruction that faults on an address
 * that is not a multiple of 4 (STRD: fd_prestat_get with such a pointer
 * ended the runner with a usage fault, not an answer).                   */
static void put32(void *p, uint32_t v) { memcpy(p, &v, 4); }
static void put64(void *p, uint64_t v) { memcpy(p, &v, 8); }

#define CHECK(p, n) m3ApiCheckMem(p, n)
/* n records of size bytes, n the program's: the product in 64 bits (in 32
 * it wraps, and a table far outside the memory would pass)               */
#define CHECKN(p, n, size) CHECK(p, (uint64_t)(n) * (size))

/* ---- the process --------------------------------------------------------- */
m3ApiRawFunction(w_args_sizes_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArgMem(uint32_t *, argc)
    m3ApiGetArgMem(uint32_t *, size)
    CHECK(argc, 4); CHECK(size, 4);
    uint32_t n = 0;
    for (int i = 0; i < wargc; i++) n += strlen(wargv[i]) + 1;
    put32(argc, (uint32_t)wargc);
    put32(size, n);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_args_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArgMem(uint32_t *, argv)
    m3ApiGetArgMem(char *, buf)
    CHECK(argv, wargc * 4u);
    for (int i = 0; i < wargc; i++) {
        size_t n = strlen(wargv[i]) + 1;
        CHECK(buf, n);
        put32(argv + i, (uint32_t)(buf - (char *)_mem));
        memcpy(buf, wargv[i], n);
        buf += n;
    }
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_environ_sizes_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArgMem(uint32_t *, count)
    m3ApiGetArgMem(uint32_t *, size)
    CHECK(count, 4); CHECK(size, 4);
    put32(count, 0);
    put32(size, 0);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_environ_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_proc_exit)
{
    m3ApiGetArg(uint32_t, code)
    exit_code = (int)code;
    m3ApiTrap(m3Err_trapWasiExit);
}

m3ApiRawFunction(w_sched_yield)
{
    m3ApiReturnType(uint32_t)
    sys_yield();
    m3ApiReturn(E_SUCCESS);
}

/* Both clocks are the time since boot: the system's date is a file
 * (/dev/time), not a system call; a program that wants it reads that.   */
m3ApiRawFunction(w_clock_time_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, id)
    m3ApiGetArg(uint64_t, precision)
    m3ApiGetArgMem(uint64_t *, time)
    (void)precision;
    CHECK(time, 8);
    if (id > 3) m3ApiReturn(E_INVAL);
    put64(time, hmicro_ticks_us() * 1000u);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_clock_res_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, id)
    m3ApiGetArgMem(uint64_t *, res)
    (void)id;
    CHECK(res, 8);
    put64(res, 1000);
    m3ApiReturn(E_SUCCESS);
}

/* /dev/random, the chip's generator; on a board without one (the QEMU
 * machines) the bytes are a splitmix64 stream seeded from the clock, which
 * is NOT cryptographic: a program that needs keys runs on a board with the
 * generator (docs/wasm.md).                                               */
static uint64_t mix;

static uint64_t splitmix(void)
{
    uint64_t z = (mix += 0x9e3779b97f4a7c15ull);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    return z ^ (z >> 31);
}

m3ApiRawFunction(w_random_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArgMem(uint8_t *, buf)
    m3ApiGetArg(uint32_t, len)
    CHECK(buf, len);
    uint32_t got = 0;
    int fd = sys_open(P("/dev/random"));
    if (fd >= 0) {
        while (got < len) {
            int64_t r = sys_read(fd, P(buf + got), len - got);
            if (r <= 0) break;
            got += (uint32_t)r;
        }
        sys_close(fd);
    }
    if (got < len && !mix)
        mix = hmicro_ticks_us() ^ (uint64_t)(uintptr_t)buf << 32;
    while (got < len) {
        uint64_t v = splitmix();
        uint32_t k = len - got < 8 ? len - got : 8;
        memcpy(buf + got, &v, k);
        got += k;
    }
    m3ApiReturn(E_SUCCESS);
}

/* Clock subscriptions only (sleep, nanosleep): the earliest one is waited
 * for and reported.  A subscription is 48 bytes, an event 32.             */
m3ApiRawFunction(w_poll_oneoff)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArgMem(const uint8_t *, in)
    m3ApiGetArgMem(uint8_t *, out)
    m3ApiGetArg(uint32_t, n)
    m3ApiGetArgMem(uint32_t *, nevents)
    CHECKN(in, n, 48); CHECK(out, 32); CHECK(nevents, 4);
    if (n == 0) m3ApiReturn(E_INVAL);
    int best = -1;
    uint64_t wait = 0;
    uint64_t now = hmicro_ticks_us() * 1000u;
    for (uint32_t i = 0; i < n; i++) {
        const uint8_t *s = in + i * 48;
        if (s[8] != 0) continue;                    /* not a clock */
        uint64_t t = le64(s + 24);
        if (le32(s + 40) & 1) t = t > now ? t - now : 0;   /* absolute time */
        if (best < 0 || t < wait) { best = (int)i; wait = t; }
    }
    if (best < 0) m3ApiReturn(E_NOSYS);
    /* (rounded up without adding to it first: a wait of 2^64 - 1 ns, "for
     * ever", wrapped to nothing and the call came back at once) */
    if (wait) sys_sleep_ms(wait / 1000000 + (wait % 1000000 != 0));
    memset(out, 0, 32);
    memcpy(out, in + best * 48, 8);                 /* userdata */
    put32(nevents, 1);
    m3ApiReturn(E_SUCCESS);
}

/* ---- files --------------------------------------------------------------- */
static uint32_t rw_iov(int write, int host, void *mem, const uint8_t *iov, uint32_t n, uint32_t *done)
{
    uint32_t total = 0;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t off = le32(iov + i * 8), len = le32(iov + i * 8 + 4);
        if ((uint64_t)off + len > m3_GetMemorySizeAt(mem)) return E_INVAL;
        if (!len) continue;
        uint64_t p = P((uint8_t *)mem + off);
        int64_t r = write ? sys_write(host, p, len) : sys_read(host, p, len);
        if (r < 0) {
            if (total) break;
            return E_IO;
        }
        total += (uint32_t)r;
        if ((uint32_t)r < len) break;
    }
    put32(done, total);
    return E_SUCCESS;
}

m3ApiRawFunction(w_fd_write)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(const uint8_t *, iov)
    m3ApiGetArg(uint32_t, n)
    m3ApiGetArgMem(uint32_t *, written)
    CHECKN(iov, n, 8); CHECK(written, 4);
    int h = host_of(fd);
    if (h < 0) m3ApiReturn(E_BADF);
    m3ApiReturn(rw_iov(1, h, _mem, iov, n, written));
}

m3ApiRawFunction(w_fd_read)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(const uint8_t *, iov)
    m3ApiGetArg(uint32_t, n)
    m3ApiGetArgMem(uint32_t *, nread)
    CHECKN(iov, n, 8); CHECK(nread, 4);
    int h = host_of(fd);
    if (h < 0) m3ApiReturn(fd < NFD && fds[fd].dir ? E_ISDIR : E_BADF);
    m3ApiReturn(rw_iov(0, h, _mem, iov, n, nread));
}

m3ApiRawFunction(w_fd_seek)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArg(int64_t, off)
    m3ApiGetArg(uint32_t, whence)
    m3ApiGetArgMem(uint64_t *, pos)
    CHECK(pos, 8);
    int h = host_of(fd);
    if (h < 0) m3ApiReturn(E_BADF);
    if (h <= 2) m3ApiReturn(E_SPIPE);
    if (whence > 2) m3ApiReturn(E_INVAL);      /* WASI's SET, CUR, END are 0, 1, 2 as here */
    int64_t r = sys_lseek(h, off, whence);
    if (r < 0) m3ApiReturn(E_SPIPE);
    put64(pos, (uint64_t)r);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_fd_tell)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(uint64_t *, pos)
    CHECK(pos, 8);
    int h = host_of(fd);
    if (h < 0) m3ApiReturn(E_BADF);
    int64_t r = sys_lseek(h, 0, 1);
    if (r < 0) m3ApiReturn(E_SPIPE);
    put64(pos, (uint64_t)r);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_fd_close)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    if (fd <= FD_ROOT || fd >= NFD || (fds[fd].host < 0 && !fds[fd].dir)) m3ApiReturn(E_BADF);
    if (fds[fd].host >= 0) sys_close(fds[fd].host);
    fd_free((int)fd);
    m3ApiReturn(E_SUCCESS);
}

static uint8_t filetype(uint32_t fd)
{
    if (fd == FD_ROOT || (fd < NFD && fds[fd].dir)) return FT_DIR;
    if (fd <= 2) return FT_CHARDEV;
    return FT_REGULAR;
}

/* fdstat: filetype u8 @0, flags u16 @2, rights base u64 @8, inheriting @16 */
m3ApiRawFunction(w_fd_fdstat_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(uint8_t *, st)
    CHECK(st, 24);
    if (fd >= NFD || (fds[fd].host < 0 && !fds[fd].dir && fd != FD_ROOT)) m3ApiReturn(E_BADF);
    memset(st, 0, 24);
    st[0] = filetype(fd);
    uint64_t all = ~0ull >> 34;      /* every right WASI preview 1 defines */
    if (fd <= 2)                     /* no seek or tell: wasi-libc's isatty (line-buffered output) */
        all &= ~(R_FD_SEEK | R_FD_TELL);
    memcpy(st + 8, &all, 8);
    memcpy(st + 16, &all, 8);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_fd_fdstat_set_flags)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArg(uint32_t, flags)
    (void)flags;
    if (host_of(fd) < 0) m3ApiReturn(E_BADF);
    m3ApiReturn(E_SUCCESS);
}

/* filestat: dev u64 @0, ino @8, filetype u8 @16, nlink @24, size @32,
 * atim @40, mtim @48, ctim @56 (nanoseconds)                              */
static void put_filestat(uint8_t *out, struct st s, uint8_t ft)
{
    memset(out, 0, 64);
    uint64_t one = 1, t = s.mtime * 1000000000ull;
    memcpy(out + 8, &s.path, 8);
    out[16] = ft;
    memcpy(out + 24, &one, 8);
    memcpy(out + 32, &s.size, 8);
    memcpy(out + 40, &t, 8);
    memcpy(out + 48, &t, 8);
    memcpy(out + 56, &t, 8);
}

m3ApiRawFunction(w_fd_filestat_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(uint8_t *, out)
    CHECK(out, 64);
    if (fd == FD_ROOT) {
        struct st s = stat_path("/");
        put_filestat(out, s, FT_DIR);
        m3ApiReturn(E_SUCCESS);
    }
    int h = host_of(fd);
    if (h < 0) m3ApiReturn(E_BADF);
    struct st s = stat_fd(h);
    put_filestat(out, s, s.ok ? (s.dir ? FT_DIR : filetype(fd)) : FT_CHARDEV);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_path_filestat_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, dirfd)
    m3ApiGetArg(uint32_t, flags)
    m3ApiGetArgMem(const char *, path)
    m3ApiGetArg(uint32_t, len)
    m3ApiGetArgMem(uint8_t *, out)
    (void)flags;
    CHECK(out, 64);
    char *hp = host_path(_mem, dirfd, path, len);
    if (!hp) m3ApiReturn(dirfd == FD_ROOT ? E_INVAL : E_BADF);
    struct st s = stat_path(hp);
    free(hp);
    if (!s.ok) m3ApiReturn(E_NOENT);
    put_filestat(out, s, s.dir ? FT_DIR : FT_REGULAR);
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_fd_prestat_get)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(uint32_t *, out)
    CHECK(out, 8);
    if (fd != FD_ROOT) m3ApiReturn(E_BADF);
    put32(out, 0);           /* a directory */
    put32(out + 1, 1);       /* the length of its name, "/" */
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_fd_prestat_dir_name)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(char *, name)
    m3ApiGetArg(uint32_t, len)
    CHECK(name, len);
    if (fd != FD_ROOT) m3ApiReturn(E_BADF);
    if (len < 1) m3ApiReturn(E_INVAL);
    name[0] = '/';
    m3ApiReturn(E_SUCCESS);
}

m3ApiRawFunction(w_path_open)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, dirfd)
    m3ApiGetArg(uint32_t, dirflags)
    m3ApiGetArgMem(const char *, path)
    m3ApiGetArg(uint32_t, len)
    m3ApiGetArg(uint32_t, oflags)
    m3ApiGetArg(uint64_t, rights)
    m3ApiGetArg(uint64_t, inheriting)
    m3ApiGetArg(uint32_t, fdflags)
    m3ApiGetArgMem(uint32_t *, out)
    (void)dirflags; (void)inheriting;
    CHECK(out, 4);
    char *hp = host_path(_mem, dirfd, path, len);
    if (!hp) m3ApiReturn(dirfd == FD_ROOT ? E_INVAL : E_BADF);
    struct st s = stat_path(hp);
    uint32_t err = E_SUCCESS;
    int h = -1, dir = 0;
    if (s.ok && (oflags & O_CREAT) && (oflags & O_EXCL)) {
        err = E_EXIST;
    } else if (!s.ok && !(oflags & O_CREAT)) {
        err = E_NOENT;
    } else if ((oflags & O_DIRECTORY) && !(s.ok && s.dir)) {
        err = s.ok ? E_NOTDIR : E_NOENT;
    } else if (s.ok && s.dir) {
        dir = 1;                     /* opened at the first fd_readdir */
        h = sys_open(P(hp));
        if (h < 0) err = E_NOENT;
    } else if (!s.ok) {
        h = sys_create(P(hp), 0, 0644);
        if (h < 0) err = E_NOENT;
    } else {
        int write = (rights & R_FD_WRITE) != 0, read = (rights & R_FD_READ) != 0;
        int mode = write ? (read ? 2 : 1) : 0;
        if (oflags & O_TRUNC) mode |= 16;
        if (fdflags & FDF_APPEND) mode = 1 | 128;
        h = mode ? sys_open_mode(P(hp), mode) : sys_open(P(hp));
        if (h < 0) err = E_NOENT;
    }
    free(hp);
    if (err) m3ApiReturn(err);
    int w = fd_new(h);
    if (w < 0) {
        sys_close(h);
        m3ApiReturn(E_NOMEM);
    }
    fds[w].dir = dir;
    put32(out, (uint32_t)w);
    m3ApiReturn(E_SUCCESS);
}

/* dirent: next cookie u64 @0, ino u64 @8, namlen u32 @16, type u8 @20,
 * then the name; the cookie is the index of the next name.                 */
m3ApiRawFunction(w_fd_readdir)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fd)
    m3ApiGetArgMem(uint8_t *, buf)
    m3ApiGetArg(uint32_t, len)
    m3ApiGetArg(uint64_t, cookie)
    m3ApiGetArgMem(uint32_t *, used)
    CHECK(buf, len); CHECK(used, 4);
    if (fd >= NFD || !fds[fd].dir || fds[fd].host < 0) m3ApiReturn(E_BADF);
    struct wfd *d = &fds[fd];
    if (!d->list) {
        uint32_t cap = 512, n = 0;
        char *b = malloc(cap);
        for (;;) {
            if (!b) m3ApiReturn(E_NOMEM);
            if (n == cap) { cap *= 2; b = realloc(b, cap); continue; }
            int64_t r = sys_read(d->host, P(b + n), cap - n);
            if (r <= 0) break;
            n += (uint32_t)r;
        }
        d->list = b;
        d->nlist = n;
    }
    uint32_t at = 0;
    uint64_t idx = 0;
    const char *p = d->list, *end = d->list + d->nlist;
    while (p < end) {
        const char *nl = memchr(p, '\n', (size_t)(end - p));
        if (!nl) nl = end;
        uint32_t nlen = (uint32_t)(nl - p);
        if (idx >= cookie) {
            uint8_t ent[24] = { 0 };
            uint64_t next = idx + 1, ino = idx + 1;
            memcpy(ent, &next, 8);
            memcpy(ent + 8, &ino, 8);
            memcpy(ent + 16, &nlen, 4);
            ent[20] = FT_UNKNOWN;
            uint32_t k = len - at < 24 ? len - at : 24;
            memcpy(buf + at, ent, k);
            at += k;
            k = len - at < nlen ? len - at : nlen;
            memcpy(buf + at, p, k);
            at += k;
            if (at >= len) break;
        }
        idx++;
        p = nl + 1;
    }
    put32(used, at);
    m3ApiReturn(E_SUCCESS);
}

static uint32_t path_op(void *mem, uint32_t dirfd, const char *path, uint32_t len, int op)
{
    char *hp = host_path(mem, dirfd, path, len);
    if (!hp) return dirfd == FD_ROOT ? E_INVAL : E_BADF;
    int32_t r = op == 0 ? sys_mkdir(P(hp)) : sys_remove(P(hp));
    free(hp);
    return r < 0 ? (op == 0 ? E_EXIST : E_NOENT) : E_SUCCESS;
}

m3ApiRawFunction(w_path_create_directory)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, dirfd)
    m3ApiGetArgMem(const char *, path)
    m3ApiGetArg(uint32_t, len)
    m3ApiReturn(path_op(_mem, dirfd, path, len, 0));
}

m3ApiRawFunction(w_path_remove)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, dirfd)
    m3ApiGetArgMem(const char *, path)
    m3ApiGetArg(uint32_t, len)
    m3ApiReturn(path_op(_mem, dirfd, path, len, 1));
}

m3ApiRawFunction(w_path_rename)
{
    m3ApiReturnType(uint32_t)
    m3ApiGetArg(uint32_t, fromfd)
    m3ApiGetArgMem(const char *, from)
    m3ApiGetArg(uint32_t, fromlen)
    m3ApiGetArg(uint32_t, tofd)
    m3ApiGetArgMem(const char *, to)
    m3ApiGetArg(uint32_t, tolen)
    char *a = host_path(_mem, fromfd, from, fromlen);
    char *b = host_path(_mem, tofd, to, tolen);
    int32_t r = a && b ? sys_rename(P(a), P(b)) : -1;
    free(a);
    free(b);
    m3ApiReturn(r < 0 ? E_NOENT : E_SUCCESS);
}

static M3Result link_wasi(IM3Module m)
{
    static const struct { const char *name, *sig; M3RawCall fn; } t[] = {
        { "args_sizes_get",        "i(**)",          w_args_sizes_get },
        { "args_get",              "i(**)",          w_args_get },
        { "environ_sizes_get",     "i(**)",          w_environ_sizes_get },
        { "environ_get",           "i(**)",          w_environ_get },
        { "proc_exit",             "v(i)",           w_proc_exit },
        { "sched_yield",           "i()",            w_sched_yield },
        { "clock_time_get",        "i(iI*)",         w_clock_time_get },
        { "clock_res_get",         "i(i*)",          w_clock_res_get },
        { "random_get",            "i(*i)",          w_random_get },
        { "poll_oneoff",           "i(**i*)",        w_poll_oneoff },
        { "fd_write",              "i(i*i*)",        w_fd_write },
        { "fd_read",               "i(i*i*)",        w_fd_read },
        { "fd_seek",               "i(iIi*)",        w_fd_seek },
        { "fd_tell",               "i(i*)",          w_fd_tell },
        { "fd_close",              "i(i)",           w_fd_close },
        { "fd_fdstat_get",         "i(i*)",          w_fd_fdstat_get },
        { "fd_fdstat_set_flags",   "i(ii)",          w_fd_fdstat_set_flags },
        { "fd_filestat_get",       "i(i*)",          w_fd_filestat_get },
        { "fd_readdir",            "i(i*iI*)",       w_fd_readdir },
        { "fd_prestat_get",        "i(i*)",          w_fd_prestat_get },
        { "fd_prestat_dir_name",   "i(i*i)",         w_fd_prestat_dir_name },
        { "path_open",             "i(ii*iiIIi*)",   w_path_open },
        { "path_filestat_get",     "i(ii*i*)",       w_path_filestat_get },
        { "path_create_directory", "i(i*i)",         w_path_create_directory },
        { "path_unlink_file",      "i(i*i)",         w_path_remove },
        { "path_remove_directory", "i(i*i)",         w_path_remove },
        { "path_rename",           "i(i*ii*i)",      w_path_rename },
    };
    for (size_t i = 0; i < sizeof t / sizeof t[0]; i++) {
        M3Result r = m3_LinkRawFunction(m, "wasi_snapshot_preview1", t[i].name, t[i].sig, t[i].fn);
        if (r && r != m3Err_functionLookupFailed) return r;
    }
    return m3Err_none;
}

/* ---- main ---------------------------------------------------------------- */
static uint8_t *read_file(const char *path, uint32_t *n)
{
    int fd = sys_open(P(path));
    if (fd < 0) return NULL;
    uint32_t cap = 4096, got = 0;
    uint8_t *b = malloc(cap);
    while (b) {
        if (got == cap) {
            cap *= 2;
            b = realloc(b, cap);
            continue;
        }
        int64_t r = sys_read(fd, P(b + got), cap - got);
        if (r <= 0) break;
        got += (uint32_t)r;
    }
    sys_close(fd);
    *n = got;
    return b;
}

static int fail(const char *what, M3Result r, IM3Runtime rt)
{
    fprintf(stderr, "wasm: %s: %s", what, r);
    if (rt) {
        M3ErrorInfo info;
        m3_GetErrorInfo(rt, &info);
        if (info.message && *info.message) fprintf(stderr, " (%s)", info.message);
    }
    fprintf(stderr, "\n");
    return 1;
}

int64_t main(int64_t argc64, uint64_t argv64)
{
    int argc = (int)argc64;
    uint64_t *av = (uint64_t *)(uintptr_t)argv64;   /* the run-time's argv: 64-bit slots */
    uint32_t stack = 32768;
    int i = 1;

    if (argc >= 2 && (strcmp((char *)(uintptr_t)av[1], "--help") == 0 || strcmp((char *)(uintptr_t)av[1], "-h") == 0)) {
        fputs(USAGE, stdout);
        return 0;
    }
    if (argc >= 3 && strcmp((char *)(uintptr_t)av[1], "-s") == 0) {
        stack = (uint32_t)strtoul((char *)(uintptr_t)av[2], NULL, 0);
        i = 3;
    }
    if (i >= argc) {
        fputs(USAGE, stderr);
        return 1;
    }
    wargc = argc - i;
    wargv = malloc(sizeof(char *) * (size_t)wargc);
    if (!wargv) return 1;
    for (int k = 0; k < wargc; k++) wargv[k] = (char *)(uintptr_t)av[i + k];
    for (int k = 0; k < NFD; k++) fds[k] = (struct wfd){ k <= 2 ? k : -1, 0, NULL, 0 };

    const char *path = wargv[0];
    uint32_t n = 0;
    uint8_t *bytes = read_file(path, &n);
    if (!bytes) {
        fprintf(stderr, "wasm: %s: cannot read\n", path);
        return 1;
    }

    IM3Environment env = m3_NewEnvironment();
    IM3Runtime rt = env ? m3_NewRuntime(env, stack, NULL) : NULL;
    if (!rt) {
        fprintf(stderr, "wasm: out of memory\n");
        return 1;
    }
    IM3Module mod;
    M3Result r = m3_ParseModule(env, &mod, bytes, n);
    if (r) return fail(path, r, NULL);
    r = m3_LoadModule(rt, mod);
    if (r) return fail(path, r, rt);
    r = link_wasi(mod);
    if (r) return fail("link", r, rt);

    IM3Function f;
    r = m3_FindFunction(&f, rt, "_start");
    if (r) return fail("_start", r, rt);
    r = m3_CallV(f);
    if (r == m3Err_trapWasiExit) return exit_code;
    if (r) return fail(path, r, rt);
    return 0;
}
