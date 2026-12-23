/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- the proof that a PLC scan never sees its inputs change
 * (lib/plcrt/plcrt.h, "The cycle, and the process image"): a WASI program
 * on plcrt alone, no RuSTy, no HMI.  The variables are plain C globals, the
 * PLC program's memory; scan() is a script over the cycle number that
 * changes the world under the scan and looks at what the scan sees.
 *
 *   wasm /sd/PLC/LATCH.WSM          (tests/plc/plc_test.py, on QEMU)
 *
 * The world: the QEMU boards' emulated pins (drivers/gpio/gpio_model.ad):
 * /dev/gpio/2 drives /dev/gpio/3 (a wire); pin 5 is an input driven from
 * outside by `drive 5 L` in /dev/model/gpio (4-5 are not wired); pin 6
 * reads back the level it drives as an output.  And a file in /tmp.
 *
 *   a  a pin changes in the middle of a scan: the scan's input does not,
 *      the next cycle's does (a rising and a falling edge)
 *   b  a value staged in the middle of a scan (an HMI's write): not seen
 *      in this scan, seen in the next; the phase during scan is EXECUTE
 *   c  a staged value and a file input to one variable: the file wins
 *   d  a group (pin 5 and a DINT file) latched all or nothing: one member
 *      unreadable, neither changes and the group is stale; fixed, both
 *      change together
 *   e  an output set in a scan is not on the pin before the scan ends
 *
 * Prints "[latch] ok: ..." or "[latch] FAIL: ..." per check, then
 * "[latch] done: N checks, F failed"; the exit status is F (a check that
 * did not run counts as failed: the total must be LATCH_CHECKS).      */
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "plcrt.h"

#define LATCH_CHECKS 48         /* checks the script makes; plc_test.py knows it too */
#define CYCLES       16
#define G1FILE       "/tmp/latch_g1"

/* ---- the PLC program's memory ------------------------------------------------ */
static uint8_t In3;             /* /dev/gpio/3, group 0 */
static uint8_t Btn;             /* no file: an HMI button, staged */
static uint8_t In5;             /* /dev/gpio/5, group 1 */
static int32_t G1Val;           /* /tmp/latch_g1, group 1 */
static uint8_t G1Stale;         /* group 1 not latched this cycle */
static uint8_t Out6;            /* /dev/gpio/6, an output */

static struct plc_io io[] = {
    { .path = "/dev/gpio/3", .var = &In3,   .type = PLC_BOOL, .dir = PLC_IN },
    { .path = "/dev/gpio/5", .var = &In5,   .type = PLC_BOOL, .dir = PLC_IN, .group = 1 },
    { .path = G1FILE,        .var = &G1Val, .type = PLC_DINT, .dir = PLC_IN, .group = 1 },
    { .path = "/dev/gpio/6", .var = &Out6,  .type = PLC_BOOL, .dir = PLC_OUT },
};

/* ---- checks -------------------------------------------------------------------- */
static unsigned checks, fails, cyc;

static void check(int cond, const char *fmt, ...)
{
    va_list a;
    checks++;
    if (!cond) fails++;
    printf("[latch] %s: cycle %u: ", cond ? "ok" : "FAIL", cyc);
    va_start(a, fmt);
    vprintf(fmt, a);
    va_end(a);
    printf("\n");
}

/* ---- the world, behind the runtime's back ------------------------------------ */
static int put(const char *path, const char *text)
{
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return -1;
    int n = (int)strlen(text);
    int r = write(fd, text, (size_t)n) == n ? 0 : -1;
    close(fd);
    return r;
}

/* the level at a pin now, read through a descriptor of our own: 0, 1, -1 */
static int pin(int n)
{
    char path[16], b[4] = { 0 };
    snprintf(path, sizeof path, "/dev/gpio/%d", n);
    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;
    ssize_t r = read(fd, b, sizeof b - 1);
    close(fd);
    return r > 0 && (b[0] == '0' || b[0] == '1') ? b[0] - '0' : -1;
}

static void drive5(int level)       /* the outside drives input pin 5 */
{
    put("/dev/model/gpio", level ? "drive 5 1" : "drive 5 0");
}

/* ---- the script: one case per cycle ----------------------------------------- */
static uint64_t stale_before;

static void scan(void)
{
    cyc++;
    switch (cyc) {
    case 1:     /* the start: everything latched from the world as set up */
        check(plcrt_phase() == PLCRT_EXECUTE, "plcrt_phase() is EXECUTE inside scan (%d)", (int)plcrt_phase());
        check(In3 == 0 && pin(3) == 0, "a: In3 0, pin 3 0 at the start (In3 %d)", In3);
        check(In5 == 0 && G1Val == 7, "d: group 1 latched at the first cycle: In5 0, G1Val 7 (%d, %d)", In5, (int)G1Val);
        check(G1Stale == 0 && plcrt_stats.stale_cycles == 0, "d: G1Stale 0, no stale cycle yet (%d, %llu)",
              G1Stale, (unsigned long long)plcrt_stats.stale_cycles);
        break;

    case 2:     /* a: the rising edge, in the middle of the scan */
        check(In3 == 0, "a: In3 0 before the edge");
        check(put("/dev/gpio/2", "1") == 0, "a: wrote 1 to /dev/gpio/2 inside scan");
        check(pin(3) == 1, "a: the wire: pin 3 reads 1 now, mid-scan");
        check(In3 == 0, "a: In3 still 0 for the rest of this scan (%d)", In3);
        check(pin(3) == 1 && In3 == 0, "a: pin 3 still 1, In3 still 0, on a second look");
        break;
    case 3:     /* a: latched; the falling edge */
        check(In3 == 1, "a: In3 1 in the next cycle (%d)", In3);
        put("/dev/gpio/2", "0");
        check(pin(3) == 0, "a: pin 3 reads 0 now, mid-scan");
        check(In3 == 1, "a: In3 still 1 for the rest of this scan (%d)", In3);
        break;
    case 4:
        check(In3 == 0, "a: In3 0 in the next cycle (%d)", In3);
        break;

    case 5:     /* b: a staged write (an HMI button) in the middle of the scan */
        check(plcrt_phase() == PLCRT_EXECUTE, "b: plcrt_phase() is EXECUTE when staging (%d)", (int)plcrt_phase());
        check(Btn == 0, "b: Btn 0 before staging");
        check(plcrt_stage_bool(&Btn, 1) == 0, "b: plcrt_stage_bool(&Btn, 1) accepted");
        check(Btn == 0, "b: Btn still 0 for the rest of this scan (%d)", Btn);
        break;
    case 6:     /* b: applied; c: a staged value against a file input */
        check(Btn == 1, "b: Btn 1 in the next cycle (%d)", Btn);
        check(plcrt_stage_bool(&Btn, 0) == 0, "b: Btn staged back to 0");
        check(pin(3) == 0, "c: pin 3 is 0");
        check(plcrt_stage_bool(&In3, 1) == 0, "c: In3 staged to 1 (it is also /dev/gpio/3's)");
        check(In3 == 0, "c: In3 still 0 for the rest of this scan");
        break;
    case 7:
        check(Btn == 0, "b: Btn 0 in the next cycle: the second staging applied (%d)", Btn);
        check(In3 == 0, "c: In3 0: the file read after the staged values wins (%d)", In3);
        check(plcrt_stats.stage_dropped == 0, "b, c: no staged value dropped (%llu)",
              (unsigned long long)plcrt_stats.stage_dropped);
        break;

    case 8:     /* d: one member of group 1 changes, the other becomes unreadable */
        check(In5 == 0 && G1Val == 7 && G1Stale == 0, "d: group 1 still In5 0, G1Val 7, not stale (%d, %d, %d)",
              In5, (int)G1Val, G1Stale);
        drive5(1);
        check(pin(5) == 1, "d: pin 5 driven to 1 from outside, mid-scan");
        check(put(G1FILE, "x") == 0, "d: wrote x (not a DINT) into " G1FILE);
        check(In5 == 0 && G1Val == 7, "d: neither changed in this scan");
        stale_before = plcrt_stats.stale_cycles;
        break;
    case 9:     /* d: refused as a whole */
        check(G1Stale == 1, "d: G1Stale 1 in the next cycle (%d)", G1Stale);
        check(In5 == 0, "d: In5 still 0 although pin 5 is 1: the group was refused (%d, pin %d)", In5, pin(5));
        check(G1Val == 7, "d: G1Val keeps 7 (%d)", (int)G1Val);
        check(plcrt_stats.stale_cycles == stale_before + 1, "d: the stale cycle counted (%llu after %llu)",
              (unsigned long long)plcrt_stats.stale_cycles, (unsigned long long)stale_before);
        break;
    case 10:    /* d: still refused; the file fixed */
        check(G1Stale == 1 && In5 == 0 && G1Val == 7, "d: still refused a cycle later (%d, %d, %d)",
              G1Stale, In5, (int)G1Val);
        check(put(G1FILE, "9") == 0, "d: wrote 9 into " G1FILE);
        check(In5 == 0 && G1Val == 7, "d: neither changed in this scan");
        stale_before = plcrt_stats.stale_cycles;
        break;
    case 11:    /* d: both members together */
        check(In5 == 1 && G1Val == 9, "d: In5 1 and G1Val 9 latched together (%d, %d)", In5, (int)G1Val);
        check(G1Stale == 0, "d: G1Stale 0 again (%d)", G1Stale);
        check(plcrt_stats.stale_cycles == stale_before, "d: a latched cycle is not counted stale (%llu, %llu)",
              (unsigned long long)plcrt_stats.stale_cycles, (unsigned long long)stale_before);
        break;

    case 12:    /* e: an output is written in OUTPUT, not when the scan sets it */
        check(pin(6) == 0, "e: pin 6 at 0 (Out6 written as 0 since the first cycle)");
        Out6 = 1;
        check(pin(6) == 0, "e: Out6 set to 1: pin 6 still 0 for the rest of this scan");
        break;
    case 13:
        check(pin(6) == 1, "e: pin 6 at 1 in the next cycle");
        Out6 = 0;
        check(pin(6) == 1, "e: Out6 set to 0: pin 6 still 1 for the rest of this scan");
        break;
    case 14:
        check(pin(6) == 0, "e: pin 6 at 0 in the next cycle");
        break;

    case CYCLES:
        check(In3 == 0 && Btn == 0 && In5 == 1 && G1Val == 9 && G1Stale == 0,
              "the last cycle: nothing changed since (%d %d %d %d %d)", In3, Btn, In5, (int)G1Val, G1Stale);
        break;
    }
}

int main(void)
{
    /* the world as the script expects it at the start */
    put("/dev/gpio/2", "0");
    drive5(0);
    put(G1FILE, "7");

    struct plcrt_config c = {
        .cycle_ms = 20,
        .scan = scan,
        .io = io,
        .nio = sizeof io / sizeof io[0],
        .max_cycles = CYCLES,
    };
    c.stale[1] = &G1Stale;
    G1Stale = 1;                        /* the runtime must clear it in the first cycle */

    check(plcrt_phase() == PLCRT_IDLE, "plcrt_phase() is IDLE before the first cycle (%d)", (int)plcrt_phase());
    plcrt_run(&c);
    check(plcrt_phase() == PLCRT_IDLE, "plcrt_phase() is IDLE after the last cycle (%d)", (int)plcrt_phase());
    check(cyc == CYCLES && plcrt_stats.cycles == CYCLES, "%d cycles run (scan %u, stats %llu)", CYCLES, cyc,
          (unsigned long long)plcrt_stats.cycles);

    /* put the world back */
    put("/dev/gpio/2", "0");
    put("/dev/gpio/6", "0");
    put("/dev/gpio/2", "in");                   /* and inputs again, as found */
    put("/dev/gpio/6", "in");
    drive5(0);
    unlink(G1FILE);

    if (checks != LATCH_CHECKS) {
        printf("[latch] FAIL: %u checks ran, the script has %d\n", checks, LATCH_CHECKS);
        fails++;
    }
    printf("[latch] done: %u checks, %u failed\n", checks, fails);
    return (int)(fails > 125 ? 125 : fails);
}
