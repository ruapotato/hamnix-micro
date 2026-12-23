/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- tests/plc/demo.st by hand: what RuSTy's object for it
 * holds (lib/plcrt/plcrt.h has the conventions), so the runtime and the HMI
 * can be tried without RuSTy.  The same symbols, layout and order of
 * initialisation:
 *
 *   TankCtl_instance  statically initialised with the constant initial
 *                     values (Drain TRUE, Level 40.0);
 *   TankCtl__ctor     the program's constructor: the same values again and
 *                     the TON instances' constructors;
 *   __unit_demo_st_00000000__ctor  the unit's constructor (the real one has
 *                     a hash of the path): binds the AT variables to the
 *                     process image, then constructs the program; run
 *                     before main as RuSTy's is, by llvm.global_ctors,
 *                     here a constructor attribute;
 *   TankCtl           the body, statement for statement.
 *
 * TON stands in for the standard library's (Rust, libs/stdlib/src/
 * timers.rs): the start time in __BUFFER__, the time from the monotonic
 * clock as std::time::Instant takes it on wasm32-wasi.                     */
#include <string.h>
#include <time.h>
#include "demo_prog.h"

/* ---- the standard library's part ----------------------------------------- */
static uint32_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint32_t)((uint64_t)t.tv_sec * 1000u + (uint64_t)t.tv_nsec / 1000000u);
}

void TON__ctor(TON_type *self)
{
    self->__vtable = 0;             /* the library's method table; TON has no methods */
}

/* Q when IN has been TRUE for PT; ET the time so far, at most PT; IN FALSE
 * resets both. */
void TON(TON_type *self)
{
    uint32_t now = now_ms(), start;
    if (self->IN && !self->__signal__) {            /* rising edge: start */
        memcpy(self->__BUFFER__, &now, 4);
        self->__is_running__ = 1;
    }
    if (!self->IN) {
        self->__is_running__ = 0;
        self->ET = 0;
        self->Q = 0;
    } else if (self->__is_running__) {
        memcpy(&start, self->__BUFFER__, 4);
        uint32_t et = now - start;
        self->ET = et < self->PT ? et : self->PT;
        self->Q = et >= self->PT;
    }
    self->__signal__ = self->IN;
}

/* ---- the unit ---------------------------------------------------------- */
uint8_t __PI_0_0;
uint8_t __PI_1_0;
uint8_t *PumpFb;
uint8_t *PumpOut;

TankCtl_type TankCtl_instance = { .Drain = 1, .Level = 40.0f };

void TankCtl__ctor(TankCtl_type *self)
{
    self->Drain = 1;
    self->Level = 40.0f;
    TON__ctor(&self->HiTimer);
    TON__ctor(&self->FbTimer);
}

__attribute__((constructor)) void __unit_demo_st_00000000__ctor(void)
{
    PumpFb = &__PI_0_0;
    PumpOut = &__PI_1_0;
    TankCtl__ctor(&TankCtl_instance);
}

void TankCtl(TankCtl_type *self)
{
    if (self->StopPB) {
        self->Pump = 0;
        self->Alarm = 0;
    } else if (!self->Alarm && (self->StartPB || (self->AutoMode && self->Level < 20.0f))) {
        self->Pump = 1;
    }
    if (self->AutoMode && self->Level > 80.0f)
        self->Pump = 0;

    /* a call of a function block: the inputs into its instance, then the call */
    self->HiTimer.IN = self->Level > 95.0f;
    self->HiTimer.PT = 2000;
    TON(&self->HiTimer);
    self->FbTimer.IN = self->Pump && !*PumpFb;
    self->FbTimer.PT = 1000;
    TON(&self->FbTimer);
    if (self->HiTimer.Q || self->FbTimer.Q) {
        self->Alarm = 1;
        self->Pump = 0;
    }
    *PumpOut = self->Pump;

    if (self->Pump)
        self->Level = self->Level + 0.5f;
    if (self->Drain)
        self->Level = self->Level - 0.2f;
    if (self->Level < 0.0f)
        self->Level = 0.0f;
    else if (self->Level > 100.0f)
        self->Level = 100.0f;
    self->Cycles = self->Cycles + 1;
}
