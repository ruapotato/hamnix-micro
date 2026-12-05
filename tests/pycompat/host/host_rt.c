// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 David Hamner
// The port of hamsh's Python core for the PC test program (pyhost.ad).
// Adder passes every integer as 64 bits.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
#include <sys/mman.h>
#include <sys/wait.h>

static unsigned char *region;
static unsigned long region_cap = 1UL << 30;

long pyport_mem(unsigned long need) {
    if (!region) {
        region = mmap(0, region_cap, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
        if (region == MAP_FAILED) { region = 0; return 0; }
    }
    if (need > region_cap) return 0;
    return (long)region;
}
long pyport_mem_free(void) { return 1 << 20; }
void pyport_write(long fd, const char *buf, unsigned long n) {
    while (n > 0) { long w = write((int)fd, buf, n); if (w <= 0) return; buf += w; n -= w; }
}
long pyport_read_file(const char *path, unsigned long *n_out) {
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    char *b = malloc(n + 1);
    if (fread(b, 1, n, f) != (size_t)n) { fclose(f); free(b); return 0; }
    fclose(f); b[n] = 0; *n_out = n;
    return (long)b;
}
void pyport_read_done(long p, unsigned long n) { free((void *)p); }
long pyport_shell(const char *line, unsigned long n) { fflush(stdout); return system(line); }
static unsigned long t0;
static unsigned long now_us(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec * 1000000UL + ts.tv_nsec / 1000; }
long pyport_ticks_us(void) { if (!t0) t0 = now_us(); return now_us() - t0; }
long pyport_ticks_ms(void) { return pyport_ticks_us() / 1000; }
void pyport_sleep_ms(unsigned long ms) { usleep(ms * 1000); }
long pyport_readline(char *buf, unsigned long cap) {
    if (!fgets(buf, (int)cap, stdin)) return -1;
    return strlen(buf);
}
long pyport_module(const char *name, unsigned long n) { return 0; }
long pyport_call(long id, unsigned long base, unsigned long n, long kwn) { return 0; }
void pyhost_exit(long code) { exit((int)code); }
#include <fcntl.h>
#include <sys/stat.h>
long pyport_open(const char *path, long mode) {
    int fl = O_RDONLY;
    if (mode == 1) fl = O_WRONLY | O_CREAT | O_TRUNC;
    else if (mode == 2) fl = O_WRONLY | O_CREAT | O_APPEND;
    else if (mode == 3) fl = O_RDWR;
    return open(path, fl, 0644);
}
long pyport_fread(long fd, char *buf, unsigned long n) { return read((int)fd, buf, n); }
long pyport_fwrite(long fd, const char *buf, unsigned long n) { return write((int)fd, buf, n); }
void pyport_fclose(long fd) { close((int)fd); }
long pyport_fseek(long fd, long off, long wh) { return lseek((int)fd, off, (int)wh); }
long pyport_getcwd(char *buf, unsigned long n) { return getcwd(buf, n) ? 0 : -1; }
long pyport_fsop(long op, const char *a, const char *b) {
    struct stat st;
    switch (op) {
    case 1: return unlink(a);
    case 2: return mkdir(a, 0755);
    case 3: return rename(a, b);
    case 4: return chdir(a);
    case 5: return rmdir(a);
    case 6: if (stat(a, &st) < 0) return -1; ((long *)b)[0] = st.st_size; ((long *)b)[1] = S_ISDIR(st.st_mode); return 0;
    }
    return -1;
}

/* commands (lib/py/cmd.ad): /bin/sh stands in for hamsh's runtime on the PC;
   names are commands only with PYHOST_SHELL=1 (the corpus runs without) */
long pyport_cmd(const char *line, unsigned long n, long capture, unsigned long *out) {
    fflush(stdout);
    if (!capture) {
        int st = system(line);
        return WIFEXITED(st) ? WEXITSTATUS(st) : 1;
    }
    FILE *p = popen(line, "r");
    if (!p) return 127;
    size_t cap = 256, len = 0;
    char *b = malloc(cap);
    size_t r;
    while ((r = fread(b + len, 1, cap - len, p)) > 0) {
        len += r;
        if (len == cap) { cap *= 2; b = realloc(b, cap); }
    }
    int st = pclose(p);
    out[0] = (unsigned long)b;
    out[1] = len;
    return WIFEXITED(st) ? WEXITSTATUS(st) : 1;
}
void pyport_cmd_done(unsigned long p, unsigned long n) { free((void *)p); }
long pyport_is_command(const char *name) {
    const char *e = getenv("PYHOST_SHELL");
    if (!e || *e != '1') return 0;
    char buf[160];
    snprintf(buf, sizeof buf, "command -v '%s' >/dev/null 2>&1", name);
    return system(buf) == 0;
}
long pyport_getenv(const char *name, char *buf, unsigned long cap) {
    const char *v = getenv(name);
    if (!v) return -1;
    size_t n = strlen(v);
    if (n > cap) n = cap;
    memcpy(buf, v, n);
    return (long)n;
}
/* a value in a command line: the variable _hN (/bin/sh: the environment) */
static char shv_name[8];
static char *shv_buf; static size_t shv_len;
void pyport_shvar(unsigned long idx, const char *p, unsigned long n) {
    char nm[8]; snprintf(nm, sizeof nm, "_h%lu", idx);
    char *v = strndup(p, n); setenv(nm, v, 1); free(v);
}
void pyport_shvar_list(unsigned long idx) {
    snprintf(shv_name, sizeof shv_name, "_h%lu", idx);
    setenv(shv_name, "", 1); free(shv_buf); shv_buf = NULL; shv_len = 0;
}
void pyport_shvar_item(const char *p, unsigned long n) {
    shv_buf = realloc(shv_buf, shv_len + n + 2);
    if (shv_len) shv_buf[shv_len++] = ' ';
    memcpy(shv_buf + shv_len, p, n); shv_len += n; shv_buf[shv_len] = 0;
    setenv(shv_name, shv_buf, 1);
}
/* values of hamsh's runtime: none on the PC */
long pyport_eval(const char *line, unsigned long n, unsigned long *out) { return -1; }
void pyport_eval_item(unsigned long i, unsigned long *out) { out[0] = 0; out[1] = 0; }
void pyport_render(unsigned long i, unsigned long *out) { out[0] = (unsigned long)""; out[1] = 0; }
long pyport_is_rtfunc(const char *name) { return 0; }
/* namespaces: a plain fork on the PC */
long pyport_ns_fork(long clean, long detached) { fflush(stdout); return fork(); }
void pyport_exit(long st) { fflush(stdout); _exit((int)st); }
long pyport_waitpid(long pid) { int st = 0; waitpid((pid_t)pid, &st, 0); return WIFEXITED(st) ? WEXITSTATUS(st) : 1; }
