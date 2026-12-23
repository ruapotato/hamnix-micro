/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- plcrt: the scan cycle of an IEC 61131-3 program compiled
 * by RuSTy (https://github.com/PLC-lang/rusty) to wasm32-wasi and run by
 * `wasm` (docs/wasm.md).  Each cycle: latch the inputs, call the PROGRAM,
 * write the outputs, run the HMI's frame (lib/plcrt/hmi.h), sleep until the
 * next cycle ("The cycle" below).
 *
 * What RuSTy generates, and so what this runtime and a C main assume
 * (references into the rusty tree, checked 2026-12-21 at 0e7b12d4):
 *
 *   PROGRAM P    a struct type with one field per variable that is not a
 *                VAR_TEMP, VAR_INPUT / VAR_OUTPUT / VAR alike, in
 *                declaration order (no __vtable: function blocks and
 *                classes have one, programs not); one global instance
 *                `P_instance`, statically initialised with the constant
 *                initial values; the body `void P(P_type *)`, called
 *                with &P_instance (book/technical/internals/00-pous.md,
 *                "Layout", "Signatures"; the C names: book/technical/
 *                outputs/00-header-generator.md, "Stateful POUs":
 *                `typedef struct {...} P_type; extern P_type P_instance;`).
 *                A program called `main` would clash with C's main: name
 *                it otherwise.
 *   FUNCTION_BLOCK FB  the same struct with a `__vtable` pointer first
 *                (a root FB only: one that EXTENDS another inherits it);
 *                a VAR_IN_OUT is a pointer field;
 *                `void FB(FB_type *)`.  A method is `FB__m(FB_type *, ...)`.
 *   init         nothing to call.  The rest of the initialisation (nested
 *                instances, vtables, AT bindings, FB_INIT) is in
 *                constructors `<Type>__ctor(self)` and one per unit,
 *                `__unit_<file>_<hash>__ctor`, which codegen puts in
 *                `llvm.global_ctors` (src/codegen/generators/
 *                pou_generator.rs, register_global_function; book/
 *                technical/participants/06-init.md): on wasm, wasm-ld's
 *                __wasm_call_ctors, which wasi-libc's _start runs before
 *                main.  (The older `__init___<project>` / `__user_init_<P>`
 *                functions, still in compiler/plc_driver/src/tests/
 *                multi_files.rs's snapshots, are gone.)  plcrt_config.init
 *                is for a stand-in or an older RuSTy; NULL otherwise.
 *   VAR_GLOBAL   plain C globals of the same name.
 *   AT %IX0.0    the storage is a generated global `__PI_0_0` (%I and %Q
 *                both `__PI_`, %M `__M_`, %G `__G_`; the size letter is
 *                not in the name, so %IX1.0 and %QX1.0 are the same
 *                variable: give inputs and outputs different bytes); the
 *                variable itself becomes a pointer to it, bound by the
 *                constructor (book/technical/outputs/01-hardware-map.md;
 *                `--hwmap-file=map.json` lists name, symbol, address).
 *                The process image is what the I/O table below maps.
 *   types        BOOL uint8_t (0/1), SINT/INT/DINT/LINT int8..64_t,
 *                USINT..ULINT, BYTE..LWORD uintN_t, REAL float, LREAL
 *                double; TIME, DATE, TOD, DT are 32 bits, unsigned, TIME
 *                and TOD in ms, DATE and DT in s; LTIME etc. int64_t in ns
 *                (book/user/language/time.md; src/typesystem.rs).  The
 *                header generator writes `time_t` for them, wrongly for
 *                the short ones on wasm32 (time_t is 64 bits there).
 *   timers       the standard library's TON/TOF/TP are written in Rust
 *                (libs/stdlib/src/timers.rs) and take their time from
 *                std::time::Instant: on wasm32-wasip1 clock_time_get, which
 *                the runner has.  Their instance (libs/stdlib/iec61131-st/
 *                timers.st): __vtable, IN, PT, Q, ET, two BOOLs, 24 bytes.
 *   linking      `plc -c --target wasm32-unknown-wasi x.st` gives an
 *                object; link it with the C main and these files by
 *                wasm-cc (book/user/reference/command-line.md: -c,
 *                --target).
 *
 * I/O: a table of PLC variables and device files.  An input is read every
 * cycle (from offset 0: "0\n", "1\n", "123", "1.5"; text that is not a
 * number of its type is a failed read); an output is written when its value
 * changes (and at the first cycle).  A file that cannot be opened, read or
 * written is reported once on stderr and left out from then on, so the
 * program runs on a board without that pin.
 *
 * The cycle, and the process image: PLC input memory changes only in the
 * INPUT phase, so a scan never sees an input change under it.
 *
 *   INPUT    1. the staged values (plcrt_stage), in the order staged;
 *            2. the input files.  An input of group 0 goes to its variable
 *            as it is read; a failed read keeps the old value (said once).
 *            An input of a group g (1..PLCRT_GROUPS) is read into a shadow;
 *            only when every input of g was read this cycle are all of g's
 *            shadows copied to their variables, else none (they keep the
 *            last cycle's values) and *stale[g] is 1; *stale[g] is 0 when
 *            g was latched.  A group input whose file was left out makes
 *            its group stale every cycle.  Files come after the staged
 *            values: a file input overrides a staged write to its variable
 *            (a stale group puts its last latched values back, once it
 *            has been latched at all; a group 0
 *            input whose read failed keeps what it had, a staged write too).
 *   EXECUTE  scan(): the program.
 *   OUTPUT   the outputs that changed written.
 *   SERVICE  frame(): the HMI, communication.  What it changes in input
 *            memory it stages, for the next INPUT phase.
 *
 * then the sleep to the next cycle (IDLE).  Single-threaded: plcrt_stage
 * may be called from any phase, scan() included.                       */
#ifndef PLCRT_PLCRT_H
#define PLCRT_PLCRT_H

#include <stdint.h>

enum plc_type { PLC_BOOL, PLC_INT, PLC_DINT, PLC_REAL };
enum plc_dir  { PLC_IN, PLC_OUT };
enum plcrt_phase { PLCRT_IDLE, PLCRT_INPUT, PLCRT_EXECUTE, PLCRT_OUTPUT, PLCRT_SERVICE };

#define PLCRT_GROUPS    8           /* input groups 1..8 */
#define PLCRT_STAGE_MAX 64          /* values staged between two INPUT phases */

struct plc_io {
    const char *path;   /* e.g. "/dev/gpio/2" (absolute: docs/wasm.md) */
    void *var;          /* the variable: &__PI_1_0, &P_instance.x */
    uint8_t type;       /* enum plc_type */
    uint8_t dir;        /* enum plc_dir */
    uint8_t group;      /* an input's: 0 none; 1..PLCRT_GROUPS: latched all or
                         * nothing with the group's other inputs */
    /* the runtime's */
    int fd;             /* -1: not open or given up */
    int32_t last;       /* an output's value last written; a group input's last latched (REAL: their bits) */
    int32_t shadow;     /* a group input's value read this cycle (REAL: its bits) */
    uint8_t written;
    uint8_t said;       /* an input's bad text reported */
};

struct plcrt_config {
    uint32_t cycle_ms;              /* the cycle time */
    void (*init)(void);             /* once before the first cycle; NULL with RuSTy */
    void (*scan)(void);             /* the PROGRAM(s): P(&P_instance); */
    struct plc_io *io;
    unsigned nio;
    int (*frame)(void *arg);        /* after the outputs: the HMI; non-zero ends the loop */
    void *arg;
    uint32_t frame_div;             /* frame every N cycles (0, 1: every cycle) */
    uint64_t max_cycles;            /* 0: for ever */
    uint8_t *stale[PLCRT_GROUPS + 1];   /* optional, by group number ([0] unused):
                                         * a PLC BOOL, 1 in a cycle that left
                                         * the group's inputs as they were, 0
                                         * in one that latched them */
};

struct plcrt_stats {
    uint64_t cycles;
    uint64_t overruns;              /* cycles that ended after the next one was due */
    uint32_t scan_us;               /* inputs + program + outputs, the last cycle */
    uint32_t scan_max_us;
    uint32_t cycle_us;              /* all of the last cycle's work, frame included */
    uint32_t cycle_max_us;
    uint64_t stage_dropped;         /* values plcrt_stage refused: the queue full */
    uint64_t stale_cycles;          /* cycles with a group or more not latched */
};

extern struct plcrt_stats plcrt_stats;

/* Run the cycle until frame() asks to stop or max_cycles: 0. */
int plcrt_run(const struct plcrt_config *c);

/* The phase the cycle is in; IDLE before the first, between two (the
 * sleep) and after the last. */
enum plcrt_phase plcrt_phase(void);

/* Stage a value for a PLC variable: the only way for anything but the
 * INPUT phase's file reads (the HMI, a communication handler, a test) to
 * change input memory.  Applied at the start of the next INPUT phase, in
 * the order staged; staged during EXECUTE it changes nothing until then.
 * type: enum plc_type (REAL: value is the float's bits).  0, or -1 when
 * the queue is full (the value dropped, counted in stage_dropped) or var
 * is NULL or type unknown. */
int plcrt_stage(void *var, uint8_t type, int32_t value);
int plcrt_stage_bool(uint8_t *var, int v);

/* The monotonic clock in microseconds (since boot, here). */
uint64_t plcrt_now_us(void);

#endif
