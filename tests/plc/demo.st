(* SPDX-License-Identifier: AGPL-3.0-or-later *)
(* Copyright (C) 2026 Yevhenii Ponomar *)
(* Hamnix Micro -- the PLC demo: a tank filled by a pump, emptied by a drain
 * valve.  Start and stop buttons, an automatic mode that keeps the level
 * between 20 and 80 %, and two alarms by TON timers: the level above 95 %
 * for 2 s, the pump commanded and no feedback from its contactor for 1 s.
 * Stop clears an alarm (which comes back at once while its cause stays:
 * a TON's Q follows its IN).  The level is simulated here.
 *
 * Built by RuSTy for the runner (docs/plc.md; tools/plc-sdk.sh once):
 *   build/plc-sdk/plc-cc -o demo.wasm tests/plc/demo.st tests/plc/demo_main.c
 * which is plc -c --target wasm32-unknown-wasi with the standard library's
 * declarations, then wasm-cc with lib/plcrt and libiec61131std.a (TON is
 * the standard library's, built for wasm32-wasip1).  tests/plc/demo_prog.c
 * is what that object holds, written by hand: the same program without
 * RuSTy (build/wasm-sdk/wasm-cc ... demo_main.c demo_prog.c). *)

VAR_GLOBAL
    PumpFb  AT %IX0.0 : BOOL;       (* the contactor's feedback: /dev/gpio/1 *)
    PumpOut AT %QX1.0 : BOOL;       (* the contactor: /dev/gpio/0 *)
END_VAR

PROGRAM TankCtl
VAR_INPUT
    StartPB  : BOOL;                (* HMI: the start button, held *)
    StopPB   : BOOL;                (* HMI: the stop button, held; clears an alarm *)
    AutoMode : BOOL;                (* HMI: keep the level between 20 and 80 % *)
    Drain    : BOOL := TRUE;        (* HMI: the drain valve open *)
END_VAR
VAR_OUTPUT
    Pump   : BOOL;
    Alarm  : BOOL;
    Level  : REAL := 40.0;          (* per cent *)
    Cycles : DINT;
END_VAR
VAR
    HiTimer : TON;                  (* the level above 95 % for 2 s *)
    FbTimer : TON;                  (* the pump on and no feedback for 1 s *)
END_VAR
    IF StopPB THEN
        Pump := FALSE;
        Alarm := FALSE;
    ELSIF NOT Alarm AND (StartPB OR (AutoMode AND Level < 20.0)) THEN
        Pump := TRUE;
    END_IF
    IF AutoMode AND Level > 80.0 THEN
        Pump := FALSE;
    END_IF

    HiTimer(IN := Level > 95.0, PT := T#2s);
    FbTimer(IN := Pump AND NOT PumpFb, PT := T#1s);
    IF HiTimer.Q OR FbTimer.Q THEN
        Alarm := TRUE;
        Pump := FALSE;
    END_IF
    PumpOut := Pump;

    (* the tank: the pump fills it, the open drain empties it *)
    IF Pump THEN
        Level := Level + 0.5;
    END_IF
    IF Drain THEN
        Level := Level - 0.2;
    END_IF
    IF Level < 0.0 THEN
        Level := 0.0;
    ELSIF Level > 100.0 THEN
        Level := 100.0;
    END_IF
    Cycles := Cycles + 1;
END_PROGRAM
