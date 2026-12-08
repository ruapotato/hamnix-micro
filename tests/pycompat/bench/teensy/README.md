<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# The speed target: MicroPython on the real Teensy 4.1

Measured once, 2026-12-05, on David's Teensy 4.1 (32 MB PSRAM kit), and kept as the target for hamsh (David: "just running once and store those values"). Not re-measured routinely: hamsh is worked towards these numbers in QEMU (`tests/pycompat/bench`), and checked on the board at milestones.

* **MicroPython**: v1.29.0, the official TEENSY41 build `TEENSY41-20260824-v1.29.0.hex` from micropython.org (sha256 `c6a64f5dd10557dd2ccf6a0b1ccb89169f0c7a30b560d4163375c325dee2472f`), its default 600 MHz. Run through the raw REPL.
* **hamsh**: main `b1e3d23`, `echo cpu 600 > /dev/power/ctl` (clock pinned), each script copied to `/tmp` over MTP and run with `hamsh /tmp/t_NAME.py`.
* **The scripts**: `tests/pycompat/bench/bN_*.py`, each wrapped as `import time; _t0 = time.ticks_us()` ... `print('ELAPSED_US', time.ticks_diff(time.ticks_us(), _t0))`, so start-up is not counted. Three runs each; the median is below. hamsh's `ticks_us` stepped in milliseconds until 2026-12-07 (now microseconds: system call 531).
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

## Where the time goes (2026-12-07)

Cycles per instruction on the board, from the 2aa16b5 times above (600 MHz) and the instructions the same build takes in the Teensy-memory image (QEMU, `-icount`): b1 0.92, b2 0.95 in its first run and 2.7 in the next two, b3 1.1, b4 6.4, b5 3.9, b6 2.0, b7 2.0, b8 1.2. The same instruction stream runs at under one cycle an instruction in some runs and at four in others, so it is not the code alone.

A model of the Cortex-M7's caches on that image (QEMU's cache plugin, 32 KB 2-way I-cache and 32 KB 4-way D-cache with 32-byte lines, counted from the shell's `exec` to the next) says:

| benchmark | M instructions | I-cache misses | D-cache misses | where the D misses are |
|--|--:|--:|--:|--|
| b1_loop | 62.8 | 6,599 | 14,121 | the block (on-chip) |
| b2_arith | 64.2 | 6,724 | 14,149 | the block |
| b3_strbuild | 80.7 | 7,894 | 42,914 | the block |
| b4_dict | 107.0 | 102,534 | 860,264 | 831,449 in PSRAM (the engine's heap in its second segment) |
| b5_calls | 36.7 | 7,320 | 14,218 | the block |
| b6_list | 7.4 | 7,683 | 17,326 | the block |
| b7_pystone | 53.5 | 10,045 | 66,081 | 46,614 in PSRAM |
| b8_classes | 26.2 | 9,120 | 14,548 | the block |

So the engine's hot code fits the instruction cache (some 7,000 misses a run, most of them the program's start: running it from ITCM instead of the flash would gain a few ms at most), and the data fits the data cache, except where the heap was in PSRAM: b4 and b7, whose second segments (112 KB and 80 KB) went to PSRAM with 250 KB of OCRAM free. Since 2026-12-07 a segment of up to 256 KB goes to on-chip RAM first (handbook 5.3a). b2's later runs and b5 are not explained by the model (on-chip, cached, almost no misses): the board has to say.

**What the board can say now:** `/proc/prof` (handbook 5.6a) samples the address at every tick; `python3 tests/pycompat/bench/teensy/mkdiag.py OUT` makes `t_NAME.py` (the timed benchmark, then `cat /proc/blocks` from inside the run) and `diag.hsh`, which runs three rounds of all eight, each with `/proc/prof`, the clock's time per level (`/proc/power`) and `/proc/tasks`. Copy OUT's files to `/tmp`, `echo cpu 600 > /dev/power/ctl`, `source /tmp/diag.hsh`, keep the console's text, and `python3 tests/pycompat/bench/teensy/diagsum.py build/teensy41 < console.txt` gives per run: the time, where the run's memory was, the clock levels, and the functions the samples fell in.

## Re-measured on the board: hamsh at `48c8c04` (2026-12-07)

After the USB/clock fixes (1c4a712) and the on-chip-first second segment (48c8c04). Clock pinned at 600 MHz, `source /tmp/diag.hsh` (three rounds, each with `/proc/prof` sampling). Raw console: `hamsh-48c8c04-diag.txt` (summarise with `diagsum.py build/teensy41 < hamsh-48c8c04-diag.txt`).

| benchmark | MicroPython 1.29 (target), ms | hamsh 48c8c04, ms (3 rounds) | hamsh / MicroPython (median) |
|--|--:|--:|--:|
| b1_loop | 173.6 | 98, 94, 94 | **0.54** |
| b2_arith | 201.0 | 97, 97, 97 | **0.48** |
| b3_strbuild | 369.1 | 144, 143, 321 | **0.39** |
| b4_dict | 813.8 | 329, 328, 328 | **0.40** |
| b5_calls | 107.4 | 53, 52, 52 | **0.48** |
| b6_list | 17.6 | 12, 12, 12 | **0.68** |
| b7_pystone | 160.9 | 121, 124, 120 | **0.75** |
| b8_classes | 78.1 | 47, 47, 47 | **0.60** |

hamsh is faster than MicroPython on all eight on the real board. b3's third round read 321 ms although its profile took the same number of samples (178) as the 144 ms rounds: the measurement, not the work, looks wrong there (a clock reading; to look at).

### Two things diagsum showed on 48c8c04 (followed up 2026-12-07)

* **`kernel:gpt_now`, 10-38 % of every run's samples** (about 18 ms a run, the same in every benchmark, so not the engine's loop): console output. Every byte went to Serial1 (LPUART6, 115200 baud) with a busy wait of 87 us a character, `delay_us(1)` polling the FIFO and reading GPT1 each time, whether or not anything was on the pins: a run's `cat /proc/blocks`, its result line and the shell's echo are a couple of hundred bytes. The UART now has a 1 KB transmit ring emptied by its interrupt (handbook 12, "The Teensy's UART"); the samples were the shell's start and end, outside `ELAPSED_US`, so the benchmark times do not change, but every command's output stops costing the processor a busy wait.
* **b3 round 3: 321 ms with the samples of a 144 ms run.** No samples means the processor was idle (the tick stops when idle) or had interrupts off, not that the clock jumped: `ticks_us` read `/dev/ticks` (open, read, close through the file system's lock), and with mtpd running for the PC's MTP client the end-time read could wait on that lock, the process asleep. `time.ticks_us()` is now one system call (531, `hmicro_ticks_us`) with microsecond resolution (SysTick or GPT1's count within the tick), no file and no lock.


## Adder's 32-bit wrap (2026-12-07)

David's ruling: arithmetic in a 32-bit type wraps at 32 bits, as in C (Adder fork/cortex-m7; LANGUAGE.md "Signedness of operations"). Before, every result was the 64-bit word. On the Teensy build the code got smaller: the image's text 1,539,128 -> 1,520,040 bytes (kernel and the programs in its /bin), the programs' text 1,315,048 -> 1,306,896, hamsh 417,782 -> 417,510. In QEMU (`bench.py`, millions of instructions, the whole run) b1 60 -> 56, b2 62 -> 57, b3 68 -> 67, b4 90 -> 92, b5 33 -> 32, b6 5 -> 6, b7 48 -> 46, b8 23 -> 22; hamsh's own instructions in b4 went down (91.2 -> 90.6 M, qprof), the rest of b4's and b6's change is the kernel and the millisecond rounding. Not yet re-measured on the board.

## Adder's integer promotion (2026-12-07)

David's ruling: an `int8`/`uint8`/`int16`/`uint16`, `bool` or `char` operand is promoted to `int32` before arithmetic, a comparison, a shift, unary `-` and `~`, as in C (Adder fork/cortex-m7 3bf35fb; LANGUAGE.md "Signedness of operations"). Before, the narrow type's signedness was kept (`u8a - u8b < 0` was an unsigned comparison). The compiler's `--promote-audit` over the kernel and every program of the three boards, and over every image the tests build (73 units): no place where promotion changes a result (no comparison, division, modulo, right shift or float conversion whose signedness changed on an operand that can be negative; no value that may leave `int32`), so no source changed. On the Teensy build, 494f407 before -> after: the image's text 1,524,936 -> 1,524,776 bytes, the kernel alone 601,912 -> 601,896, the 61 programs of /bin 890,398 -> 890,252, hamsh 417,794 -> 417,678. In QEMU (`bench.py`, millions of instructions) all eight are unchanged: b1 56, b2 57, b3 67, b4 90, b5 32, b6 5, b7 46, b8 22. Not measured on the board. Since the same day the compiler's Python seed and its x86 backend are frozen (they keep the rules of before the 32-bit wrap); this firmware is built with the LLVM lane only, which has the current rules.

**8151984 on the board: every ELAPSED_US was 0.** System call 531 (`hmicro_ticks_us`) had been added to the kernel's chain for the low call numbers, which a 531 never reaches (the numbers from 512 have a chain of their own), so every call answered ENOSYS, and the shell took the -38 for a time (`ticks_us()` 1073741786, the error cut to 30 bits). The emulator's check passed by luck: it counted readings that were not whole milliseconds, and -38 is not one. Fixed: 531 is in the right chain; the shell reads `/dev/ticks` (milliseconds) if the call fails, never the error; `ptest ticks` reads the call directly (no error, a 50 ms sleep reads 45-90 ms, readings inside the millisecond) and Python times a 50 ms sleep, both in t41mem and in kitsys (the kitsys image is the Teensy's kernel).

## Re-measured on the board: hamsh at `fd2a613` (2026-12-07)

After `ticks_us` as a system call with real microseconds (2433f45, fixed in fd2a613: on 8151984 the call answered ENOSYS on every board and each benchmark read 0), Serial1's transmit ring, and Adder's 32-bit wrap (8151984). Clock pinned at 600 MHz, each script run alone (`hamsh /tmp/t_NAME.py`), three rounds. Raw: `hamsh-fd2a613-raw.txt`; the profiled run (`diag.hsh`): `hamsh-fd2a613-diag.txt`.

| benchmark | MicroPython 1.29 (target), ms | hamsh fd2a613, ms (3 rounds) | hamsh / MicroPython (median) |
|--|--:|--:|--:|
| b1_loop | 173.6 | 89.5, 89.6, 266.8 | **0.52** |
| b2_arith | 201.0 | 94.1, 94.4, 93.3 | **0.47** |
| b3_strbuild | 369.1 | 147.4, 147.5, 147.6 | **0.40** |
| b4_dict | 813.8 | 298.4, 297.7, 298.6 | **0.37** |
| b5_calls | 107.4 | 48.2, 48.2, 48.3 | **0.45** |
| b6_list | 17.6 | 11.6, 11.6, 11.7 | **0.66** |
| b7_pystone | 160.9 | 128.4, 129.0, 128.0 | **0.80** |
| b8_classes | 78.1 | 47.5, 47.5, 47.3 | **0.61** |

Faster than MicroPython on all eight (medians). **Open: a run now and then takes about 177 ms longer** (b1's third round here; in the profiled run also b2, b3, b6 and b8 rounds: 89 -> 267, 94 -> 271, 148 -> 326, 12 -> 189, 47 -> 225 ms), always by the same amount and with no more profile samples, so the process sleeps or is held for 177 ms somewhere between the two clock readings (the 321 ms round of 48c8c04 was the same thing: 144 + 177). Not the old `/dev/ticks` read, which is gone.

**The +177 ms runs (found, 2026-12-07): the panel console's display thread.** The diag of fd2a613 shows the whole command (the clock between the `grep cpu_ms` before and after) took the same time in the slow rounds as in the fast ones (b1 477 ms in all three), and the profile the same samples: the 177 ms are not extra time but work that happens in every round and sometimes falls between the two `ticks_us` readings. `/proc/tasks` after each round says whose: the `display` thread (the colour console on the ST7796, `drivers/display/ccon.ad`) gained 708, 1062, 1239, 1416, 2124 ms in a round: 4, 6, 7, 8, 12 times 177 ms, and the idle thread nothing. A scroll redraws the whole 480 x 320 screen, 307,200 bytes at the panel's 15 MHz SPI (164 ms on the wire, 177 with the windows), the processor feeding the LPSPI; the thread ran at priority 3, above the processes (4), so a redraw for the lines printed just before (or by) a benchmark took its processor for 177 ms; with diag.hsh's stream of output it had about 80 % of the processor. The display thread now runs below the processes (priority 5, with the keyboard's and touch panel's threads): the panel follows when the processes leave it time. Moving the panel's pixels by DMA would free the processor altogether (not done). `/proc/prof` also lists every wait of 20 ms or more and every tick 5 ms or more late, which `diagsum.py` prints under each round.

## Re-measured on the board: hamsh at `87c500d` (2026-12-07)

After the panel console's display thread was put below the processes (the +177 ms runs were a full-screen redraw over SPI taking the processor from the benchmark). Clock pinned at 600 MHz, each script alone, five rounds. Raw: `hamsh-87c500d-raw.txt`.

| benchmark | MicroPython 1.29 (target), ms | hamsh 87c500d, ms (5 rounds) | hamsh / MicroPython (median) |
|--|--:|--:|--:|
| b1_loop | 173.6 | 89.4, 89.4, 89.8, 89.3, 90.1 | **0.52** |
| b2_arith | 201.0 | 93.4, 94.5, 94.0, 93.2, 94.1 | **0.47** |
| b3_strbuild | 369.1 | 148.2, 148.4, 148.4, 148.5, 148.5 | **0.40** |
| b4_dict | 813.8 | 289.4, 290.6, 289.5, 288.6, 289.8 | **0.36** |
| b5_calls | 107.4 | 48.2, 47.9, 48.1, 48.0, 47.9 | **0.45** |
| b6_list | 17.6 | 12.0, 11.8, 11.8, 12.2, 12.0 | **0.68** |
| b7_pystone | 160.9 | 123.0, 122.9, 123.2, 123.3, 122.9 | **0.76** |
| b8_classes | 78.1 | 46.5, 46.4, 46.5, 46.4, 46.4 | **0.59** |

Faster than MicroPython on all eight, and no slow round in 40 runs.

## Re-measured on the board: hamsh at `ff8d0ce` (2026-12-08)

After Adder's integer promotion and literal-fit error (adder `14a3287`; no firmware source changed, the image is rebuilt with the new compiler). Same method: clock pinned at 600 MHz, each script alone, five rounds (in run order sorted by time). Raw: `hamsh-ff8d0ce-raw.txt`.

| benchmark | MicroPython 1.29 (target), ms | hamsh ff8d0ce, ms (5 rounds, sorted) | hamsh / MicroPython (median) |
|--|--:|--:|--:|
| b1_loop | 173.6 | 89.0, 89.1, 89.1, 90.0, 90.1 | **0.51** |
| b2_arith | 201.0 | 93.1, 93.3, 93.4, 93.5, 93.5 | **0.46** |
| b3_strbuild | 369.1 | 147.1, 147.3, 147.3, 147.4, 147.4 | **0.40** |
| b4_dict | 813.8 | 281.2, 281.5, 286.4, 290.9, 291.0 | **0.35** |
| b5_calls | 107.4 | 48.1, 48.1, 48.2, 48.3, 48.4 | **0.45** |
| b6_list | 17.6 | 11.7, 11.8, 11.8, 11.9, 11.9 | **0.67** |
| b7_pystone | 160.9 | 100.0, 100.2, 100.8, 100.9, 102.2 | **0.63** |
| b8_classes | 78.1 | 46.5, 46.5, 46.6, 46.6, 46.7 | **0.60** |

No slower anywhere and no slow round in 40 runs. b7 is 18 % faster than at `87c500d` (123.0 -> 100.8 ms); the cause was not looked for (the image differs only by what the compiler changed).
