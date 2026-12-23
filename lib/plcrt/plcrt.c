/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- plcrt: the PLC scan cycle (plcrt.h says what is assumed
 * of RuSTy's code).  The cycle is fixed: each one is due cycle_ms after the
 * one before; one whose work ends after the next is due counts as an
 * overrun, and the next starts at once, due cycle_ms from then (no burst of
 * cycles to catch up).  The sleep is clock_nanosleep to an absolute time:
 * the runner's poll_oneoff, which sleeps in the kernel to the millisecond.
 * The phases, the staged values and the input groups: plcrt.h. */
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "plcrt.h"

struct plcrt_stats plcrt_stats;

static enum plcrt_phase phase;

enum plcrt_phase plcrt_phase(void) { return phase; }

/* v, in the form of `last` and `shadow`, to the variable */
static void store(void *var, uint8_t type, int32_t v)
{
    switch (type) {
    case PLC_BOOL: *(uint8_t *)var = v != 0; break;
    case PLC_INT:  *(int16_t *)var = (int16_t)v; break;
    case PLC_DINT: *(int32_t *)var = v; break;
    case PLC_REAL: memcpy(var, &v, 4); break;
    }
}

/* ---- staged values ------------------------------------------------------- */
static struct {
    void *var;
    uint8_t type;
    int32_t value;
} stage[PLCRT_STAGE_MAX];
static unsigned nstage;

int plcrt_stage(void *var, uint8_t type, int32_t value)
{
    if (!var || type > PLC_REAL) return -1;
    if (nstage >= PLCRT_STAGE_MAX) {
        plcrt_stats.stage_dropped++;
        return -1;
    }
    stage[nstage].var = var;
    stage[nstage].type = type;
    stage[nstage].value = value;
    nstage++;
    return 0;
}

int plcrt_stage_bool(uint8_t *var, int v)
{
    return plcrt_stage(var, PLC_BOOL, v != 0);
}

static void stage_apply(void)
{
    for (unsigned i = 0; i < nstage; i++)
        store(stage[i].var, stage[i].type, stage[i].value);
    nstage = 0;
}

uint64_t plcrt_now_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000000u + (uint64_t)t.tv_nsec / 1000u;
}

static void sleep_until_us(uint64_t us)
{
    struct timespec t = { (time_t)(us / 1000000u), (long)(us % 1000000u) * 1000 };
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &t, NULL) == EINTR)
        ;
}

/* Said once, then the file is left out. */
static void give_up(struct plc_io *p, const char *what)
{
    fprintf(stderr, "plcrt: %s: %s: %s (left out)\n", p->path, what, strerror(errno));
    if (p->fd >= 0) close(p->fd);
    p->fd = -1;
}

static void io_open(struct plc_io *io, unsigned n)
{
    for (unsigned i = 0; i < n; i++) {
        io[i].written = io[i].said = 0;
        io[i].fd = open(io[i].path, io[i].dir == PLC_IN ? O_RDONLY : O_WRONLY);
        if (io[i].fd < 0) give_up(&io[i], "open");
        else if (io[i].dir == PLC_IN && io[i].group > PLCRT_GROUPS) {
            errno = EINVAL;
            give_up(&io[i], "group");
        }
    }
}

/* The input's value into *v: 0, or -1 when its file failed (given up) or
 * its text is not a number of its type: out of its range, or longer than
 * a number is (said once an episode, kept open). */
static int read_one(struct plc_io *p, int32_t *v)
{
    char b[24], *e;
    ssize_t r = lseek(p->fd, 0, SEEK_SET) < 0 ? -1 : read(p->fd, b, sizeof b - 1);
    if (r < 0) { give_up(p, "read"); return -1; }
    b[r] = 0;
    errno = 0;
    if (p->type == PLC_REAL) {
        float f = strtof(b, &e);
        memcpy(v, &f, 4);
    } else {
        long l = strtol(b, &e, 10);
        if (p->type == PLC_INT && (l < -32768 || l > 32767)) errno = ERANGE;
        if (p->type == PLC_DINT && (l < INT32_MIN || l > INT32_MAX)) errno = ERANGE;
        *v = (int32_t)l;
    }
    int ok = e != b && errno != ERANGE && r < (ssize_t)sizeof b - 1;
    for (; ok && *e; e++)
        if (!isspace((unsigned char)*e)) ok = 0;
    if (ok) {
        p->said = 0;
        return 0;
    }
    if (!p->said) {
        for (e = b; *e; e++) if (*e == '\n') *e = ' ';
        fprintf(stderr, "plcrt: %s: \"%s\" is not a number (kept)\n", p->path, b);
        p->said = 1;
    }
    return -1;
}

static void io_read(const struct plcrt_config *c)
{
    uint8_t ok[PLCRT_GROUPS + 1];
    memset(ok, 1, sizeof ok);
    for (unsigned i = 0; i < c->nio; i++) {
        struct plc_io *p = &c->io[i];
        if (p->dir != PLC_IN) continue;
        int32_t v;
        if (p->fd < 0 || read_one(p, &v) < 0) {
            if (p->group <= PLCRT_GROUPS) ok[p->group] = 0;
            continue;
        }
        if (p->group) p->shadow = v;
        else store(p->var, p->type, v);
    }
    int stale = 0;
    for (unsigned g = 1; g <= PLCRT_GROUPS; g++) {
        /* latched: the shadows in, and kept as the last latched values;
         * stale: the last latched values put back, so that nothing staged
         * to a member this cycle stays (a file input wins either way) */
        for (unsigned i = 0; i < c->nio; i++) {
            struct plc_io *p = &c->io[i];
            if (p->dir != PLC_IN || p->group != g) continue;
            if (ok[g]) {
                p->last = p->shadow;
                p->written = 1;
            }
            if (p->written) store(p->var, p->type, p->last);
        }
        if (!ok[g]) stale = 1;
        if (c->stale[g]) *c->stale[g] = !ok[g];
    }
    if (stale) plcrt_stats.stale_cycles++;
}

static void io_write(struct plc_io *io, unsigned n)
{
    char b[24];
    for (unsigned i = 0; i < n; i++) {
        struct plc_io *p = &io[i];
        if (p->dir != PLC_OUT || p->fd < 0) continue;
        int32_t v = 0;
        int len = 0;
        switch (p->type) {
        case PLC_BOOL: v = *(uint8_t *)p->var != 0; len = snprintf(b, sizeof b, "%d", (int)v); break;
        case PLC_INT:  v = *(int16_t *)p->var; len = snprintf(b, sizeof b, "%d", (int)v); break;
        case PLC_DINT: v = *(int32_t *)p->var; len = snprintf(b, sizeof b, "%d", (int)v); break;
        case PLC_REAL: memcpy(&v, p->var, 4); len = snprintf(b, sizeof b, "%g", (double)*(float *)p->var); break;
        }
        if (p->written && v == p->last) continue;
        if (lseek(p->fd, 0, SEEK_SET) < 0 || write(p->fd, b, (size_t)len) != len) {
            give_up(p, "write");
            continue;
        }
        p->last = v;
        p->written = 1;
    }
}

int plcrt_run(const struct plcrt_config *c)
{
    uint64_t period = (uint64_t)(c->cycle_ms ? c->cycle_ms : 1) * 1000u;
    unsigned div = c->frame_div ? c->frame_div : 1;
    io_open(c->io, c->nio);
    if (c->init) c->init();
    uint64_t due = plcrt_now_us();
    for (;;) {
        uint64_t t0 = plcrt_now_us();
        phase = PLCRT_INPUT;
        stage_apply();
        io_read(c);
        phase = PLCRT_EXECUTE;
        c->scan();
        phase = PLCRT_OUTPUT;
        io_write(c->io, c->nio);
        phase = PLCRT_SERVICE;
        uint64_t t1 = plcrt_now_us();
        struct plcrt_stats *s = &plcrt_stats;
        s->cycles++;
        s->scan_us = (uint32_t)(t1 - t0);
        if (s->scan_us > s->scan_max_us) s->scan_max_us = s->scan_us;
        int stop = 0;
        if (c->frame && s->cycles % div == 0) stop = c->frame(c->arg);
        if (stop || (c->max_cycles && s->cycles >= c->max_cycles)) break;
        uint64_t t2 = plcrt_now_us();
        s->cycle_us = (uint32_t)(t2 - t0);
        if (s->cycle_us > s->cycle_max_us) s->cycle_max_us = s->cycle_us;
        phase = PLCRT_IDLE;
        due += period;
        if (t2 >= due) {
            s->overruns++;
            due = t2;               /* start again from now */
        } else {
            sleep_until_us(due);
        }
    }
    phase = PLCRT_IDLE;
    nstage = 0;                     /* staged after the last INPUT: for no later run */
    for (unsigned i = 0; i < c->nio; i++)
        if (c->io[i].fd >= 0) { close(c->io[i].fd); c->io[i].fd = -1; }
    return 0;
}
