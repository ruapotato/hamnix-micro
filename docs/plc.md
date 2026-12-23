<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# PLC programs: IEC 61131-3 Structured Text with an operator panel

A PLC program written in Structured Text, compiled on the PC by
[RuSTy](https://github.com/PLC-lang/rusty) to WebAssembly, runs on the device
under [`wasm`](wasm.md) in a fixed scan cycle, with its operator panel (HMI)
drawn through `/dev/draw`, the system's own screen interface. **Emulator
only** (2026-12-21: the Teensy 4.1 kit in QEMU, `tests/imxrt/kitsys.sh`).

```
hamsh$ /sd/w/wasm /sd/w/plc.wsm 100 0 sim &      # 100 ms cycle, for ever, pins simulated
```

## 1. The pieces

| | |
|--|--|
| `tests/plc/demo.st` | the demo: a tank, a pump, a drain valve, start/stop, an automatic mode, two TON alarms |
| `tools/plc-sdk.sh` | builds RuSTy (a pinned commit) and its standard library for wasm32-wasip1 into `build/plc-sdk`, and `plc-cc` |
| `build/plc-sdk/plc-cc` | `.st` files and `.c` files to one `.wasm`: plc for wasm32, then wasm-cc with `lib/plcrt` and the standard library |
| `lib/plcrt/plcrt.[ch]` | the scan cycle in four phases (input, execute, output, service), a sleep to the next cycle; staged writes and grouped inputs; overruns, scan times, stale groups counted (`plcrt_stats`); inputs and outputs as device files (`/dev/gpio/N`) |
| `lib/plcrt/hmi.[ch]` | the operator panel: an immediate-mode widget set (labels, values, lamps, held buttons, toggles, gauges, a trend) built into one display list a frame and sent to `/dev/draw/scene` when it changed, `commit` in `ctl`; touch and keys from `event`; the widgets return values, they write no PLC memory |
| `tests/plc/demo_main.c` | the demo's C main: the I/O table and the panel, which stages what it changes |
| `tests/plc/latch_test.c`, `plc_test.py` | the proof of section 2 on the QEMU board (`make test`, 18): real pins changed and values staged during a scan are seen only by the next; a group refused while one member's text is bad, then latched whole; outputs written only in OUTPUT; and the RuSTy demo's run on real pins |
| `tests/plc/demo_prog.[ch]` | the C view of what RuSTy makes of `demo.st`, and the same program by hand, to build the demo without RuSTy |

`plcrt.h` records RuSTy's conventions that the C side relies on, with
references into its tree: a `PROGRAM P` is a struct `P_type`, one instance
`P_instance`, the body `void P(P_type *)`; the initialisation runs from the
unit's constructor (`llvm.global_ctors`, so wasi-libc's `_start` calls it);
`x AT %IX0.0` is the global `__PI_0_0`; BOOL one byte, TIME 32-bit ms.

## 2. The cycle and the process image

PLC input memory changes in one place only, the start of a cycle, so a scan
never sees an input change under it. A cycle (`plcrt_phase()` says which):

| | |
|--|--|
| INPUT | the staged values applied, in the order staged; then the input files read |
| EXECUTE | the program (`scan`) |
| OUTPUT | the outputs that changed written |
| SERVICE | the frame: the HMI, communication |

then the sleep to the next cycle. Anything else that changes input memory
(the HMI, a communication handler, a test) *stages* the value,
`plcrt_stage(var, type, value)` or `plcrt_stage_bool`, from any phase; it
is applied at the next INPUT phase. The queue holds 64 values a cycle; one
more is dropped and counted (`stage_dropped`). Files are read after the
staged values, so a file input wins over a staged write to its variable (a
stale group puts its last latched values back, once it has been latched at
all; a group 0 input whose read
failed keeps what it had, a staged write too). Values staged after the last
INPUT phase of a run are dropped; values staged before a run are applied at
its first.
The panel goes this way: a button or a toggle returns its value and the
frame stages it, seen by the next scan.

An input in a group (`.group = 1..8` in the I/O table) is latched all or
nothing: its group's inputs are read into shadows and copied to their
variables only when every one of them was read and parsed this cycle. Else
none is (they keep the last cycle's values), and the group's stale flag, a
PLC BOOL given in `plcrt_config.stale[g]`, is 1 for that cycle; 0 when the
group was latched. A group input whose file could not be opened makes the
group stale every cycle. Text that is not a number of the input's type (out of its range,
or longer than a number) is a failed read. Inputs of group 0 are latched one by one, a failed one keeping
its old value.

## 3. Building

```sh
tools/plc-sdk.sh            # once: RuSTy (cargo, LLVM 21) and its library for wasm32
build/plc-sdk/plc-cc -o demo.wasm tests/plc/demo.st tests/plc/demo_main.c
```

The demo is 115 KB of wasm (the standard library is linked whole, then
stripped). Its imports are only WASI calls the runner has.

## 4. The panel and the screen

`/dev/draw` is one screen: while flick (the gesture shell) owns it, a second
program's commits fight with flick's. Stop flick first (`init 3`). When
flick serves a window per program (flick-micro.md, section 4, "the rio
trick"), the same program runs in a window unchanged.

Input does not stop the scan: the HMI writes `timeout 1` to `ctl`, so a read
of `event` with nothing waiting returns after a millisecond (the driver has
no non-blocking read through the file layer). That setting is the driver's,
not the reader's: it is put back to 0 at the end.

## 5. What was seen (kit emulator, 2026-12-21)

The RuSTy-built demo at 100 ms, pins simulated (`sim`: the contactor's
feedback is the pump's output): START by touch, the pump and its feedback
on, the level rising; the drain closed by its toggle; the level above 95 %
for 2 s, the alarm and the pump stopped by the program's TON; automatic mode
on by touch. 220 cycles in the first run: no overrun, the longest scan
922 us (with the frame of the panel), the longest cycle 71 ms (guest time).

## 6. Not done

* A test in `make test-teensy` from this session, with checks of the frames.
* The Teensy kit has no `/dev/gpio`: its pins as PLC inputs and outputs.
* RuSTy's string conversions (`CHAR_TO_STRING`, `WCHAR_TO_WSTRING`) have
  mismatched signatures between their ST and Rust halves on wasm32 (a link
  warning, dropped by plc-cc): not for use until fixed in RuSTy.
* `q` on the keyboard ends the demo; in the kit's keyboard model that is
  `echo 'type q' > /dev/model/cardkb`.
