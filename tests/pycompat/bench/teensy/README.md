<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# The speed target: MicroPython on the real Teensy 4.1

Measured once, 2026-12-05, on David's Teensy 4.1 (32 MB PSRAM kit), and kept as the target for hamsh (David: "just running once and store those values"). Not re-measured routinely: hamsh is worked towards these numbers in QEMU (`tests/pycompat/bench`), and checked on the board at milestones.

* **MicroPython**: v1.29.0, the official TEENSY41 build `TEENSY41-20260824-v1.29.0.hex` from micropython.org (sha256 `c6a64f5dd10557dd2ccf6a0b1ccb89169f0c7a30b560d4163375c325dee2472f`), its default 600 MHz. Run through the raw REPL.
* **hamsh**: main `b1e3d23`, `echo cpu 600 > /dev/power/ctl` (clock pinned), each script copied to `/tmp` over MTP and run with `hamsh /tmp/t_NAME.py`.
* **The scripts**: `tests/pycompat/bench/bN_*.py`, each wrapped as `import time; _t0 = time.ticks_us()` ... `print('ELAPSED_US', time.ticks_diff(time.ticks_us(), _t0))`, so start-up is not counted. Three runs each; the median is below. hamsh's `ticks_us` steps in milliseconds.
* Raw output: `micropython-1.29.0-raw.txt`, `hamsh-b1e3d23-raw.txt`.

| benchmark | MicroPython 1.29 (target), ms | hamsh b1e3d23, ms | hamsh / MicroPython |
|--|--:|--:|--:|
| b1_loop | 173.6 | 436 | 2.51 |
| b2_arith | 201.0 | 724 | 3.60 |
| b3_strbuild | 369.1 | 432 | 1.17 |
| b4_dict | 813.8 | MemoryError | - |
| b5_calls | 107.4 | 345 | 3.21 |
| b6_list | 17.6 | MemoryError | - |
| b7_pystone | 160.9 | MemoryError | - |
| b8_classes | 78.1 | 372 | 4.76 |

hamsh at `b1e3d23` ran out of Python heap in b4, b6 and b7 (its heap was sized for on-chip RAM, with 24 MB of PSRAM free). On the board hamsh is further behind than QEMU's instruction counts said (there b3 and b4 were faster than MicroPython): hamsh's code runs from the QSPI flash through the 32 KB instruction cache, while MicroPython keeps its interpreter loop in ITCM.

## Re-measured on the board: hamsh at `2aa16b5` (2026-12-05)

After the PSRAM data segment (0ec7f56) and the dispatch-loop rewrite (2aa16b5). Same method (clock pinned at 600 MHz, `hamsh /tmp/t_NAME.py`, three runs, median). Raw output: `hamsh-2aa16b5-raw.txt`.

| benchmark | MicroPython 1.29 (target), ms | hamsh 2aa16b5, ms | hamsh / MicroPython |
|--|--:|--:|--:|
| b1_loop | 173.6 | 94 | **0.54** |
| b2_arith | 201.0 | 276 (one run 98) | 1.37 |
| b3_strbuild | 369.1 | 144 | **0.39** |
| b4_dict | 813.8 | 1112 | 1.37 |
| b5_calls | 107.4 | 231 | 2.15 |
| b6_list | 17.6 | 20 | 1.14 |
| b7_pystone | 160.9 | 172 | 1.07 |
| b8_classes | 78.1 | 47 | **0.60** |

Faster than MicroPython on three of eight, within 15 % on two; behind on b2, b4 and b5. b2's first run took 98 ms and the next two 276 ms: probably the heap moving to the PSRAM segment once it can't grow on chip (98 ms is what it costs in on-chip RAM), worth a look. QEMU's instruction counts put hamsh ahead on all eight, so what remains is memory: code running from QSPI flash, the heap in PSRAM (b4's dictionary, b2's integers), and calls (b5).
