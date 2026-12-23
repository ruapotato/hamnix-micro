/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- the C library of the WebAssembly runner (user/progs/wasm.c).
 *
 * Just what wasm3 (third_party/wasm3) and the runner call, on the program
 * run-time's own services: the heap is user/rt/rt.ad's (hmicro_alloc, which
 * grows the block and takes pieces), files are the system calls.  This is a
 * program of its own, with no Adder code but the run-time, whose names are
 * hmicro_*, sys_* and rt_*; so the usual C names are free here and the
 * kernel images' rule against them (tests/check_c_link.sh R3) is not broken.
 *
 * The run-time's functions are Adder functions: every argument is a 64-bit
 * slot, which C passes as int64_t/uint64_t (user/progs/crel.c says why).  */
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wasmrt.h"

int errno;

/* ---- the heap ------------------------------------------------------------ */
/* hmicro_alloc's block: a 16-byte header {size with the header, in use}
 * before the address it returns (user/rt/rt.ad, the heap).               */
static size_t block_size(void *p) { return (size_t)((uint64_t *)p)[-2] - 16; }

void *malloc(size_t n) { return (void *)(uintptr_t)hmicro_alloc(n ? n : 1); }

void *calloc(size_t n, size_t size)
{
    if (size && n > (size_t)-1 / size)
        return NULL;
    return malloc(n * size);            /* hmicro_alloc's memory is zeroed */
}

void free(void *p) { hmicro_free((uint64_t)(uintptr_t)p); }

void *realloc(void *p, size_t n)
{
    if (!p)
        return malloc(n);
    if (n == 0) {
        free(p);
        return NULL;
    }
    size_t have = block_size(p);
    if (n <= have)
        return p;
    void *q = malloc(n);
    if (!q)
        return NULL;
    memcpy(q, p, have);
    free(p);
    return q;
}

void exit(int code)
{
    sys_exit((uint64_t)(int64_t)code);
    for (;;) {}
}

void abort(void)
{
    sys_write(2, (uint64_t)(uintptr_t)"wasm: abort\n", 12);
    exit(134);
}

void wasmrt_assert_fail(const char *e, const char *file, int line)
{
    fprintf(stderr, "wasm: %s:%d: assertion failed: %s\n", file, line, e);
    abort();
}

int abs(int v) { return v < 0 ? -v : v; }

/* ---- memory and strings -------------------------------------------------- */
void *memcpy(void *dst, const void *src, size_t n)
{
    rt_memcpy((uint64_t)(uintptr_t)dst, (uint64_t)(uintptr_t)src, n);
    return dst;
}

void *memmove(void *dst, const void *src, size_t n)
{
    rt_memmove((uint64_t)(uintptr_t)dst, (uint64_t)(uintptr_t)src, n);
    return dst;
}

void *memset(void *dst, int c, size_t n)
{
    rt_memset((uint64_t)(uintptr_t)dst, (uint64_t)(c & 0xff), n);
    return dst;
}

int memcmp(const void *a, const void *b, size_t n)
{
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; i++)
        if (x[i] != y[i])
            return x[i] - y[i];
    return 0;
}

void *memchr(const void *s, int c, size_t n)
{
    const unsigned char *p = s;
    for (size_t i = 0; i < n; i++)
        if (p[i] == (unsigned char)c)
            return (void *)(p + i);
    return NULL;
}

size_t strlen(const char *s) { size_t n = 0; while (s[n]) n++; return n; }

size_t strnlen(const char *s, size_t max) { size_t n = 0; while (n < max && s[n]) n++; return n; }

int strcmp(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return (unsigned char)*a - (unsigned char)*b;
}

int strncmp(const char *a, const char *b, size_t n)
{
    for (; n; n--, a++, b++) {
        if (*a != *b)
            return (unsigned char)*a - (unsigned char)*b;
        if (!*a)
            return 0;
    }
    return 0;
}

char *strncpy(char *dst, const char *src, size_t n)
{
    size_t i = 0;
    for (; i < n && src[i]; i++) dst[i] = src[i];
    for (; i < n; i++) dst[i] = 0;
    return dst;
}

char *strchr(const char *s, int c)
{
    for (;; s++) {
        if (*s == (char)c) return (char *)s;
        if (!*s) return NULL;
    }
}

char *strrchr(const char *s, int c)
{
    const char *r = NULL;
    for (;; s++) {
        if (*s == (char)c) r = s;
        if (!*s) return (char *)r;
    }
}

char *strstr(const char *h, const char *n)
{
    size_t k = strlen(n);
    for (; *h; h++)
        if (strncmp(h, n, k) == 0) return (char *)h;
    return k ? NULL : (char *)h;
}

/* ---- numbers from text --------------------------------------------------- */
static int digit(int c, int base)
{
    int d = c >= '0' && c <= '9' ? c - '0' : (c | 32) >= 'a' && (c | 32) <= 'z' ? (c | 32) - 'a' + 10 : 99;
    return d < base ? d : -1;
}

unsigned long long strtoull(const char *s, char **end, int base)
{
    const char *p = s;
    int neg = 0;
    while (*p == ' ' || (*p >= '\t' && *p <= '\r')) p++;
    if (*p == '+' || *p == '-') neg = *p++ == '-';
    if ((base == 0 || base == 16) && p[0] == '0' && (p[1] | 32) == 'x' && digit(p[2], 16) >= 0) {
        p += 2;
        base = 16;
    } else if (base == 0) {
        base = *p == '0' ? 8 : 10;
    }
    const char *first = p;
    unsigned long long v = 0;
    int over = 0, d;
    while ((d = digit(*p, base)) >= 0) {
        if (v > (~0ULL - (unsigned)d) / (unsigned)base) over = 1;
        v = v * (unsigned)base + (unsigned)d;
        p++;
    }
    if (end) *end = (char *)(p == first ? s : p);
    if (over) { errno = 34; return ~0ULL; }
    return neg ? -v : v;
}

long long strtoll(const char *s, char **end, int base)
{
    const char *p = s;
    while (*p == ' ' || (*p >= '\t' && *p <= '\r')) p++;
    int neg = *p == '-', was = errno;
    errno = 0;                          /* an ERANGE from before is not this call's */
    unsigned long long v = strtoull(s, end, base);
    if (errno == 0) errno = was; else return neg ? INT64_MIN : INT64_MAX;
    if (!neg && v > (unsigned long long)INT64_MAX) { errno = 34; return INT64_MAX; }
    if (neg && v != 0 && -v > (unsigned long long)INT64_MAX + 1) { errno = 34; return INT64_MIN; }
    return (long long)v;
}

unsigned long strtoul(const char *s, char **end, int base) { return (unsigned long)strtoull(s, end, base); }
long strtol(const char *s, char **end, int base) { return (long)strtoll(s, end, base); }

/* Decimal only, with an exponent: what the runner's --invoke arguments need. */
double strtod(const char *s, char **end)
{
    const char *p = s;
    while (*p == ' ' || (*p >= '\t' && *p <= '\r')) p++;
    int neg = 0;
    if (*p == '+' || *p == '-') neg = *p++ == '-';
    const char *first = p;
    double v = 0, scale = 1;
    while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
    if (*p == '.') {
        p++;
        while (*p >= '0' && *p <= '9') { scale /= 10; v += (*p++ - '0') * scale; }
    }
    if (p == first || (p == first + 1 && *first == '.')) {
        if (end) *end = (char *)s;
        return 0;
    }
    if ((*p | 32) == 'e') {
        const char *q = p + 1;
        int eneg = 0, e = 0;
        if (*q == '+' || *q == '-') eneg = *q++ == '-';
        if (*q >= '0' && *q <= '9') {
            while (*q >= '0' && *q <= '9') { if (e < 400) e = e * 10 + (*q - '0'); q++; }
            while (e--) v = eneg ? v / 10 : v * 10;
            p = q;
        }
    }
    if (end) *end = (char *)p;
    return neg ? -v : v;
}

/* ---- formatted output ---------------------------------------------------- */
struct out { char *buf; size_t n, len; };

static void put(struct out *o, char c)
{
    if (o->len + 1 < o->n) o->buf[o->len] = c;
    o->len++;
}

static void putn(struct out *o, const char *s, size_t n, int width, int left)
{
    int pad = width > (int)n ? width - (int)n : 0;
    if (!left) while (pad-- > 0) put(o, ' ');
    while (n--) put(o, *s++);
    if (left) while (pad-- > 0) put(o, ' ');
}

static void putu(struct out *o, unsigned long long v, int base, int upper, int width, int zero, int left, int neg)
{
    char tmp[24];
    const char *dig = upper ? "0123456789ABCDEF" : "0123456789abcdef";
    int n = 0;
    do { tmp[n++] = dig[v % (unsigned)base]; v /= (unsigned)base; } while (v);
    int len = n + neg;
    int pad = width > len ? width - len : 0;
    if (!left && !zero) while (pad-- > 0) put(o, ' ');
    if (neg) put(o, '-');
    if (!left && zero) while (pad-- > 0) put(o, '0');
    while (n) put(o, tmp[--n]);
    if (left) while (pad-- > 0) put(o, ' ');
}

int vsnprintf(char *buf, size_t n, const char *fmt, va_list ap)
{
    struct out o = { buf, n, 0 };
    for (; *fmt; fmt++) {
        if (*fmt != '%') { put(&o, *fmt); continue; }
        fmt++;
        int left = 0, zero = 0, width = 0, prec = -1, lng = 0;
        for (;; fmt++) {
            if (*fmt == '-') left = 1;
            else if (*fmt == '0') zero = 1;
            else if (*fmt != '+' && *fmt != ' ' && *fmt != '#') break;
        }
        if (*fmt == '*') { width = va_arg(ap, int); fmt++; }
        else while (*fmt >= '0' && *fmt <= '9') width = width * 10 + (*fmt++ - '0');
        if (*fmt == '.') {
            fmt++;
            prec = 0;
            if (*fmt == '*') { prec = va_arg(ap, int); fmt++; }
            else while (*fmt >= '0' && *fmt <= '9') prec = prec * 10 + (*fmt++ - '0');
        }
        for (;; fmt++) {
            if (*fmt == 'l') lng++;
            else if (*fmt == 'z' || *fmt == 't' || *fmt == 'j') lng = *fmt == 'j' ? 2 : 0;
            else if (*fmt != 'h') break;
        }
        switch (*fmt) {
        case 'd': case 'i': {
            long long v = lng >= 2 ? va_arg(ap, long long) : lng ? va_arg(ap, long) : va_arg(ap, int);
            putu(&o, v < 0 ? -(unsigned long long)v : (unsigned long long)v, 10, 0, width, zero, left, v < 0);
            break;
        }
        case 'u': case 'x': case 'X': case 'o': {
            unsigned long long v = lng >= 2 ? va_arg(ap, unsigned long long) : lng ? va_arg(ap, unsigned long) : va_arg(ap, unsigned);
            putu(&o, v, *fmt == 'u' ? 10 : *fmt == 'o' ? 8 : 16, *fmt == 'X', width, zero, left, 0);
            break;
        }
        case 'p':
            put(&o, '0'); put(&o, 'x');
            putu(&o, (uintptr_t)va_arg(ap, void *), 16, 0, 0, 0, 0, 0);
            break;
        case 'c': { char c = (char)va_arg(ap, int); putn(&o, &c, 1, width, left); break; }
        case 's': {
            const char *s = va_arg(ap, const char *);
            if (!s) s = "(null)";
            putn(&o, s, prec >= 0 ? strnlen(s, (size_t)prec) : strlen(s), width, left);
            break;
        }
        case 'f': case 'g': case 'e': {
            double v = va_arg(ap, double);
            if (v != v) { putn(&o, "nan", 3, width, left); break; }
            if (prec < 0) prec = 6;
            int neg = v < 0;
            if (neg) v = -v;
            if (v > 1e18) { putn(&o, neg ? "-big" : "big", neg ? 4 : 3, width, left); break; }
            double r = 0.5;
            for (int i = 0; i < prec; i++) r /= 10;
            v += r;
            unsigned long long ip = (unsigned long long)v;
            putu(&o, ip, 10, 0, 0, 0, 0, neg);
            if (prec) put(&o, '.');
            v -= (double)ip;
            for (int i = 0; i < prec; i++) { v *= 10; int d = (int)v; put(&o, (char)('0' + d)); v -= d; }
            break;
        }
        case '%': put(&o, '%'); break;
        default: put(&o, '%'); if (*fmt) put(&o, *fmt); else fmt--; break;
        }
    }
    if (n) buf[o.len < n ? o.len : n - 1] = 0;
    return (int)o.len;
}

int snprintf(char *buf, size_t n, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vsnprintf(buf, n, fmt, ap);
    va_end(ap);
    return r;
}

/* ---- files --------------------------------------------------------------- */
struct wasmrt_file { int fd; };
static struct wasmrt_file std_files[3] = { { 0 }, { 1 }, { 2 } };
FILE *stdin = &std_files[0], *stdout = &std_files[1], *stderr = &std_files[2];

FILE *fopen(const char *path, const char *mode)
{
    int fd;
    if (mode[0] == 'r' && mode[1] != '+' && (mode[1] != 'b' || mode[2] != '+'))
        fd = (int)sys_open((uint64_t)(uintptr_t)path);
    else if (mode[0] == 'r')
        fd = (int)sys_open_mode((uint64_t)(uintptr_t)path, 2);
    else if (mode[0] == 'a')
        fd = (int)sys_open_mode((uint64_t)(uintptr_t)path, 1 | 128);
    else
        fd = (int)sys_create((uint64_t)(uintptr_t)path, 0, 0644);
    if (fd < 0) { errno = 2; return NULL; }
    FILE *f = malloc(sizeof *f);
    if (!f) { sys_close(fd); errno = 12; return NULL; }
    f->fd = fd;
    return f;
}

int fclose(FILE *f)
{
    int r = (int)sys_close(f->fd);
    if (f->fd > 2) free(f);
    return r < 0 ? EOF : 0;
}

size_t fread(void *buf, size_t size, size_t n, FILE *f)
{
    size_t want = size * n, got = 0;
    if (!want) return 0;
    while (got < want) {
        int64_t r = sys_read(f->fd, (uint64_t)(uintptr_t)buf + got, want - got);
        if (r <= 0) break;
        got += (size_t)r;
    }
    return got / size;
}

size_t fwrite(const void *buf, size_t size, size_t n, FILE *f)
{
    size_t want = size * n, put_ = 0;
    if (!want) return 0;
    while (put_ < want) {
        int64_t r = sys_write(f->fd, (uint64_t)(uintptr_t)buf + put_, want - put_);
        if (r <= 0) break;
        put_ += (size_t)r;
    }
    return put_ / size;
}

int fseek(FILE *f, long off, int whence) { return sys_lseek(f->fd, off, whence) < 0 ? -1 : 0; }
long ftell(FILE *f) { return (long)sys_lseek(f->fd, 0, SEEK_CUR); }
int fflush(FILE *f) { (void)f; return 0; }

int vfprintf(FILE *f, const char *fmt, va_list ap)
{
    char small[256];
    va_list ap2;
    va_copy(ap2, ap);
    int n = vsnprintf(small, sizeof small, fmt, ap);
    if (n < (int)sizeof small) {
        fwrite(small, 1, (size_t)n, f);
    } else {
        char *big = malloc((size_t)n + 1);
        if (big) {
            vsnprintf(big, (size_t)n + 1, fmt, ap2);
            fwrite(big, 1, (size_t)n, f);
            free(big);
        }
    }
    va_end(ap2);
    return n;
}

int fprintf(FILE *f, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vfprintf(f, fmt, ap);
    va_end(ap);
    return r;
}

int printf(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vfprintf(stdout, fmt, ap);
    va_end(ap);
    return r;
}

int fputs(const char *s, FILE *f) { return fwrite(s, 1, strlen(s), f) == strlen(s) ? 0 : EOF; }
int puts(const char *s) { fputs(s, stdout); return fputs("\n", stdout); }
int putchar(int c) { char ch = (char)c; return fwrite(&ch, 1, 1, stdout) == 1 ? c : EOF; }

int remove(const char *path) { return sys_remove((uint64_t)(uintptr_t)path) < 0 ? -1 : 0; }
int rename(const char *from, const char *to)
{
    return sys_rename((uint64_t)(uintptr_t)from, (uint64_t)(uintptr_t)to) < 0 ? -1 : 0;
}
