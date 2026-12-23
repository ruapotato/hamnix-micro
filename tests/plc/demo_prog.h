/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- the C view of tests/plc/demo.st, in the form of RuSTy's
 * header generator (`plc --generate-headers`, book/technical/outputs/
 * 00-header-generator.md), with two corrections: BOOL as uint8_t (the
 * generator writes bool; codegen's BOOL is i8) and TIME as uint32_t, ms
 * (the generator writes time_t, 64 bits on wasm32).  The process image
 * globals (__PI_x_y) are not in a generated header: their names are in the
 * hardware map (`--hwmap-file=map.json`).                                 */
#ifndef DEMO_PROG_H
#define DEMO_PROG_H

#include <stdint.h>

/* the standard library's TON (libs/stdlib/iec61131-st/timers.st) */
typedef struct {
    uint64_t *__vtable;
    uint8_t IN;
    uint32_t PT;
    uint8_t Q;
    uint32_t ET;
    uint8_t __signal__;
    uint8_t __is_running__;
    uint8_t __BUFFER__[24];
} TON_type;

void TON(TON_type *self);

typedef struct {
    uint8_t StartPB;
    uint8_t StopPB;
    uint8_t AutoMode;
    uint8_t Drain;
    uint8_t Pump;
    uint8_t Alarm;
    float Level;
    int32_t Cycles;
    TON_type HiTimer;
    TON_type FbTimer;
} TankCtl_type;

extern TankCtl_type TankCtl_instance;
void TankCtl(TankCtl_type *self);

/* VAR_GLOBAL ... AT: pointers to the process image */
extern uint8_t *PumpFb;             /* AT %IX0.0 */
extern uint8_t *PumpOut;            /* AT %QX1.0 */
extern uint8_t __PI_0_0;            /* %IX0.0's storage */
extern uint8_t __PI_1_0;            /* %QX1.0's storage */

#endif
