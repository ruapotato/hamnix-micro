/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- the PLC demo's main: tests/plc/demo.st (or its stand-in,
 * demo_prog.c) in plcrt's scan cycle, with an operator panel on /dev/draw.
 * The panel, in the frame, stages what it changes (plcrt_stage): the
 * program sees it at the next cycle's inputs.
 *
 *   wasm /sd/PLC/DEMO.WSM [CYCLE_MS [CYCLES [sim]]]
 *
 * CYCLE_MS: the cycle time (default 100); CYCLES: end after so many (0, the
 * default: for ever).  The pump's contactor is /dev/gpio/0 and its feedback
 * /dev/gpio/1 (wired together on the QEMU boards: docs/devices.md); without
 * them the feedback alarm comes 1 s after the pump starts.  `sim`: no pins,
 * the contactor's feedback is the pump's output itself (a board without
 * /dev/gpio, the Teensy kit).  'q' or Ctrl-C on
 * the keyboard ends it (while the panel is shown the keyboard types into
 * /dev/draw/event, not the shell).                                       */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "plcrt.h"
#include "hmi.h"
#include "demo_prog.h"

static struct plc_io io[] = {
    { .path = "/dev/gpio/0", .var = &__PI_1_0, .type = PLC_BOOL, .dir = PLC_OUT },  /* PumpOut AT %QX1.0 */
    { .path = "/dev/gpio/1", .var = &__PI_0_0, .type = PLC_BOOL, .dir = PLC_IN },   /* PumpFb AT %IX0.0 */
};

static struct hmi_trend trend;
static char bar[16];

static int sim;

static void scan(void)
{
    TankCtl(&TankCtl_instance);
    if (sim) plcrt_stage_bool(&__PI_0_0, __PI_1_0);    /* the feedback wired to the output: next INPUT */
}

static int frame(void *arg)
{
    TankCtl_type *p = &TankCtl_instance;
    char t[80];
    (void)arg;
    hmi_begin(bar);
    hmi_value(10, 30, 145, "Level", p->Level, 1, "%");
    hmi_value(165, 30, 145, "Cycles", p->Cycles, 0, NULL);
    hmi_gauge(10, 104, 300, 20, "Tank", p->Level, 0, 100, p->Level > 95 ? HMI_ACC : HMI_PRI);
    hmi_lamp(10, 156, "Pump", p->Pump, HMI_OK);
    hmi_lamp(115, 156, "Feedback", *PumpFb, HMI_OK);
    hmi_lamp(220, 156, "Alarm", p->Alarm, HMI_ACC);
    plcrt_stage_bool(&p->AutoMode, hmi_toggle(10, 192, 300, "Automatic (20..80 %)", p->AutoMode));
    plcrt_stage_bool(&p->Drain, hmi_toggle(10, 236, 300, "Drain valve open", p->Drain));
    if (plcrt_stats.cycles % 5 == 0) hmi_trend_push(&trend, p->Level);
    hmi_trend(&trend, 10, 288, 300, 92, 0, 100, HMI_PRI);
    snprintf(t, sizeof t, "scan %" PRIu32 " us, max %" PRIu32 ", overruns %" PRIu64,
             plcrt_stats.scan_us, plcrt_stats.scan_max_us, plcrt_stats.overruns);
    hmi_label(10, 388, t);
    plcrt_stage_bool(&p->StartPB, hmi_button(10, 410, 145, 60, "START", HMI_OK));
    plcrt_stage_bool(&p->StopPB, hmi_button(165, 410, 145, 60, "STOP", HMI_ACC));
    hmi_end();
    int k = hmi_key();
    return k == 'q' || k == 3;
}

int main(int argc, char **argv)
{
    struct plcrt_config c = {
        .cycle_ms = argc > 1 ? (uint32_t)atoi(argv[1]) : 100,
        .scan = scan,
        .io = io,
        .nio = sizeof io / sizeof io[0],
        .frame = frame,
        .max_cycles = argc > 2 ? (uint64_t)atoll(argv[2]) : 0,
    };
    if (c.cycle_ms == 0) c.cycle_ms = 100;
    if (argc > 3 && strcmp(argv[3], "sim") == 0) {
        sim = 1;
        c.nio = 0;
    }
    snprintf(bar, sizeof bar, "%" PRIu32 " ms", c.cycle_ms);
    hmi_open("Tank");
    plcrt_run(&c);
    hmi_close();
    printf("cycles %" PRIu64 " overruns %" PRIu64 " scan max %" PRIu32 " us cycle max %" PRIu32 " us level %.1f\n",
           plcrt_stats.cycles, plcrt_stats.overruns, plcrt_stats.scan_max_us, plcrt_stats.cycle_max_us,
           (double)TankCtl_instance.Level);
    return 0;
}
