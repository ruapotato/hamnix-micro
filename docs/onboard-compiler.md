<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# adderc: Adder compiled on the device

Roadmap, wave 3: "A small scripting language or Adder on the device: build
and run programs on the tablet itself: the self-hosting goal". The scripting
half is hamsh's language engine ([`hamsh-python.md`](hamsh-python.md)); this
is the compiler half. **Built 2026-12-13**; that first version ran on the
Teensy the same day (hello and two of the test programs, each compiled in
well under a second). **What this page describes is the version of
2026-12-14** (registers, tables that grow: sections 3 and 4), **emulators
only** (QEMU's two boards and the Teensy's memory in QEMU).

```
hamsh$ adderc hello.ad -o /tmp/hello
hamsh$ /tmp/hello a b
hello from a loaded program
  arg: a
  arg: b
hamsh$ adderc /tmp/bad.ad -o /tmp/bad
/tmp/bad.ad:3: error: parse error
```

`adderc` is in `/bin` on every board. It reads one Adder file and every
module it imports and writes one Hamnix Micro program: no assembler, no
linker, nothing else on the device. The name is the one Hamnix gives its
own on-device compiler driver (Adder's `scripts/adderc`).

## 1. Which compiler

The Adder repository has a compiler written in Adder (the self-hosted one,
`adder/compiler/*.ad`), which is what builds this firmware: its LLVM lane
turns the source into LLVM IR, and clang does the rest on the PC. Two parts
of it could come to the device:

* the **front end** (lexer, parser, the checks, the layout of globals,
  classes and enums, and the SSA IR the LLVM lane is made from) is plain
  Adder and runs anywhere;
* the back ends cannot: the LLVM lane needs clang, and the hand-written x86
  back end is x86 (and frozen, with the language of before 2026-12-07).

So adderc is the front end, unchanged, with a **new back end**,
`adder/adderc/ssa_thumb.ad` in the Adder tree, that walks the same SSA IR
as the LLVM emitter and writes Thumb-2 (ARMv7-M) machine code and the finished
executable itself. Because the IR is the LLVM lane's, adderc accepts exactly
the language the LLVM lane accepts, the language this firmware is written
in, with the same rules (the 32-bit wrap, C's promotions and the literal
rules of 2026-12-08 are already in the IR) and the same answers.

How it was checked, before any of it ran on the device:

* Adder's execution fixtures (`tests/llvm_exec`, the reduced bugs of its
  differential fuzzer): adderc for the PC writes a static Linux ARM program
  of each (`--linux`), qemu-arm runs it; all 69 that run on the thumbv7em
  lane pass (Adder's `scripts/test_llvm_exec.sh`, lane `adderc`).
* the differential fuzzer (`tests/fuzz/difftest/run.py --lanes thumb,adderc
  --profile llvm`): 400 random programs, adderc's output identical to the LLVM
  lane's on thumbv7em in every one.
* here, `tests/adderc/run.sh` (section 4).

## 2. What it accepts, and what not yet

Everything the LLVM lane compiles for thumbv7em, with these exceptions:

| | |
|--|--|
| `extern "C"` functions | there is no C on the device; a call is an error ("no such function") |
| `asm_volatile("...")` | only `nop`, `dmb`, `dsb`, `isb`, `wfi`, `wfe`, `sev`, `bkpt` (there is no assembler) |
| `__syscallN` | refused, as on the LLVM lane for this target: use the `sys_*` functions |
| size | the tokens, the syntax nodes, one function's SSA values and blocks and the output take what the program needs (section 4) until the memory is used up ("out of memory: the program is too large to compile here"); fixed: 2048 functions, 1024 globals, 1024 struct fields, 256 names in one function. Past a limit adderc says which |

What the LLVM lane refuses for every target (`for` loops, methods and the
other constructs outside its subset) adderc refuses too, with the function
and the line of the construct:

```
prog.ad:69: error: this function uses a construct adderc cannot compile yet: main (SSA reason 9, at prog.ad:93)
```

A function that nothing reaches from the entry point is not compiled at all,
so a module may hold such functions.

**What is refused as a mistake** (since 2026-12-24, on the PC and on the
device alike; Adder's `LANGUAGE.md`, "Names and declarations"): a name that
is no local, parameter, global or function (`prog.ad:12: error: undefined
name 'total' ...`; it was "a construct adderc cannot compile yet (SSA
reason 4)", at the function's line), an import of a module that does not
exist, a name declared again in one function with another type, and a
string literal stored in a variable that is not a pointer. These need the
Adder compiler of its branch `review-r4-frontend`; with the compiler
before it they compile as they did.

**float64 on the Cortex-M4F** (qemu-m4, whose FPU has single precision
only; adderc built for that board passes `--fp32` itself): every float64
operation is a call to adderc's software float64 (`adder/adderc/adderc_softfp.ad`:
add, subtract, multiply, divide, compare, the conversions, round to nearest
even; Berkeley SoftFloat 3's algorithms written again in Adder), where the
normal toolchain links compiler-rt's. The answers are the hardware's: Adder's
fixtures and 300 random float64 programs of its fuzzer give the same output
with software float64 as the thumbv7em lane with the Cortex-M7's FPU. It
costs size: a program that uses float64 is about 45 KB.

## 3. How it works

**Calling convention.** A function whose address is taken may be called by
code adderc did not write: the kernel calls a note handler with (ureg, msg)
in r0-r3 and starts a thread at `lib/thread.ad`'s `_thr_tramp` with its
argument in r0:r1. Such a function follows the AAPCS as the normal
toolchain's code does (hard-float, every integer or pointer a 64-bit word):
words in r0:r1, r2:r3, then on the stack at 8-byte boundaries; a float32 in
s0-s15 and a float64 in d0-d7 (a float32 may fill the half a float64
skipped), then the stack; the result in r0:r1, s0 or d0. Every call to such
a function, by its name or through a pointer, passes its arguments that way
(since 2026-12-23; before, such a program read its note's and its thread's
arguments from the wrong place). Every other function is called only by
code adderc wrote, so it has its own convention: the result in r0:r1 (a
float's bits too); a function only ever called by its name takes its first
four parameters in r0-r3 when it reads only their low word, every other
argument is an 8-byte slot on the caller's stack. Taking the address of one
of the machine-code routines below, or of the prelude's, is an error.
Every function saves the registers it uses of r4-r11 and lr and keeps sp
fixed after its prologue. The routines that cannot be Adder are
machine code inside the back end: `hmicro_syscall` (the `svc`, with the
arguments where `kernel/syscall.ad` reads them), the heap bounds, the stack
size, the atomics of `lib/thread.ad`, and the entry point, which turns the
kernel's (argc, argv, envp) into a call of `hmicro_crt_start`.

**Code** (Adder's `docs/adderc.md` has the whole of it). Before a
function's code is written its SSA values are gone over: constants are
folded, a copy shares its source's place, and what is known of each value's
size is worked out (how many low bits it has, zero- or sign-extended). The
IR's values are 64-bit words, but one whose high word is 0, or the sign of
its low word, or never read, is kept as **one 32-bit word** and its
operations are the 32-bit ones; the language's 32-bit wrap leaves nearly
every value of a tool that way, and a `uint64` or `float64` is two words.
A linear scan over the live intervals gives each value a **register**, r4
to r11, while there is one, else a stack slot. A compare is done in the
branch that uses it (`CMP`/`Bcc`, `CBZ`), a sum that is only an address in
the load or store, a constant as an immediate; a function that names
globals three times or more keeps the address of .data in r7; the 16-bit
encodings are used wherever they exist (each function is emitted twice, so
that near branches get theirs). A caller writes the high word of an argument
only when the function called reads it. 64-bit division and the 64-bit
integer <-> float64 conversions are Adder functions in adderc's prelude
(`adder/adderc/adderc_prelude.ad`), compiled with the program when it needs
them; floats are computed in the FPU's registers but kept in core
registers between operations.

Since 2026-12-22 (emulators only; chosen by measuring where the
benchmark's instructions went, part by part): a `uint64` or `int64` is
computed in its own two registers (immediates for each word, `UMULL` and
one `MLA` for each high word that is not known to be 0, shifts by a
constant on the words) instead of going through r0:r1; the branch back to
a loop's test takes the test along, so a turn of a loop takes one branch;
branches go straight past blocks that hold nothing, and such blocks are
left out; an indexed pointer parameter is read from its register, not from
the stack slot the front end gives it; a global named in a loop has its
address in a register the function does not otherwise use, set once at its
start; and the caller of a function with a narrow integer result knows its
high word from the type, so the function sets only r0 (unless it is called
through a pointer). Adder's `docs/adderc.md` has the details.

Since 2026-12-23 (emulators only; again by measuring, part by part): where
an `if`/`else` inside a loop sets the loop's variable, both arms compute it
in the variable's own registers, so the branch back to the test has no
moves; a function called by its name takes its first four 32-bit
arguments in r0-r3 (which high words a function reads now comes from its
own analysis when it is compiled before its callers, so a pointer used as
an address goes in a register too), and a function whose calls take all
their arguments in registers has no outgoing area on the stack; a
constant named in a loop that would take `MOVW` and `MOVT` at each use is
kept in a register the function does not otherwise use (CRC-32's
polynomial).

Size and speed (2026-12-14; the first version kept every value in a stack
slot and was 2 to 8 times the normal toolchain's size):

| | adderc | normal toolchain (clang -O2) |
|--|--|--|
| the six test programs | 2.0 to 2.8 KB | 3.4 to 6.6 KB |
| `ls` | 17.3 KB | 16.8 KB |
| `grep` | 13.9 KB | 15.1 KB |
| `sort` | 6.3 KB (was 56.5) | 6.5 KB |
| 24 tools of `/bin` together | 121 KB (0.76) | 158 KB |
| `tests/adderc/bench.ad`, instructions (Adder's `scripts/adderc_bench.sh`, qemu-arm) | 5.87 million (was 45.75) | 2.46 million (-Oz: 3.16) |

(The normal toolchain's programs are larger where it inlines and unrolls
for speed; it stayed about twice as fast, most of all in 64-bit arithmetic.)

2026-12-22, the same benchmark and the Teensy's programs (the 26 tools of
`user/hamnix` but `hamsh`, compiled for the Teensy by adderc on the PC from
`build/teensy41/root`; the Teensy's normal builds are made for size):

| | adderc 2026-12-14 | adderc 2026-12-22 | normal toolchain |
|--|--|--|--|
| `bench.ad`, instructions (qemu-arm) | 5.87 million | 3.68 million | 2.46 million |
| the 26 tools for the Teensy | 204 KB | 184 KB | 153 KB |
| `ls` / `grep` for the Teensy | 19.0 / 15.8 KB | 16.6 / 13.8 KB | 13.4 / 12.3 KB |
| adderc itself on the Teensy (text) | 275 KB | 284 KB | |
| compiling `ls` / `grep` in the t41 emulator (instructions) | 131 / 78 million | 132 / 78 million | |

2026-12-23:

| | adderc 2026-12-22 | adderc 2026-12-23 | normal toolchain |
|--|--|--|--|
| `bench.ad`, instructions (qemu-arm) | 3.68 million | 3.32 million | 2.46 million |
| `bench.ad`, code | 2,232 bytes | 2,128 bytes | |
| the 26 tools for the Teensy | 184 KB | 173 KB | 153 KB |
| `ls` / `grep` for the Teensy | 16.6 / 13.8 KB | 15.7 / 12.9 KB | 13.4 / 12.3 KB |
| adderc itself on the Teensy (text) | 284 KB | 288 KB | |
| compiling `ls` / `grep` in the t41 emulator (instructions; this tree) | 133 / 79 million | 133 / 79 million | |

Per part, millions of instructions (2026-12-22 / 2026-12-23 / normal
toolchain): sieve 0.21 / 0.19 / 0.27, sort 0.37 / 0.37 / 0.26, CRC-32 0.37
/ 0.30 / 0.25, recursion 0.44 / 0.37 / 0.37, string search 0.38 / 0.38 /
0.17, 64-bit LCG 0.45 / 0.45 / 0.20, Collatz 1.31 / 1.12 / 0.88, matrix
0.06 / 0.06 / 0.02, structs 0.08 / 0.07 / 0.04: the normal toolchain about
1.35 times as fast in QEMU's count (was 1.5). Every answer of
`tests/adderc/run.sh t41` is the same as before, and the programs compiled
on the device are byte for byte what adderc on the PC writes.
Later the same day, the AAPCS for a function whose address is taken (section
3) changed none of these programs: `bench.ad` and the 26 tools are byte for
byte what they were (none of them takes a function's address); adderc's own
text grew 288 -> 292 KB.

The 2026-12-22 parts (millions of instructions, before / after /
normal toolchain): sieve 0.32 / 0.21 / 0.27, sort 0.61 / 0.37 / 0.26,
CRC-32 0.44 / 0.37 / 0.25, recursion 0.48 / 0.44 / 0.37, string search
0.60 / 0.38 / 0.17, 64-bit LCG 0.69 / 0.45 / 0.20, Collatz 2.54 / 1.31 /
0.88, matrix 0.08 / 0.06 / 0.02, structs 0.10 / 0.08 / 0.04. The normal
toolchain is now about 1.5 times as fast (was 2.4 times) in QEMU's count;
on the board (2026-12-19, the version before) `bench.ad` 100 times took
708 ms compiled on the device against 374 ms from the PC (1.89 times).

**The executable** is what `user/rt/prog.ld` makes with ld.lld (handbook 5.4):
a position-independent ELF (`ET_DYN`, `EM_ARM`), one load segment (code,
then the note, the dynamic section and the relocations, then .data and .bss,
the heap after .bss), `R_ARM_RELATIVE` relocations for the data words that
hold an address, the stack size in `PT_GNU_STACK`, and the HMicro note with
the memory flags and the board the compiler was built for, so the loader
refuses it on another board as it refuses any other program. Globals get
their natural alignment. The same format on the Teensy, whose own `/bin` is
RWPI: a program from the card or `/tmp` is copied into RAM either way.

**The run-time** (`user/rt/rt.ad`, `kernel/rt.ad`) is compiled with every
program, from copies adderc carries inside itself (`@adderc/...`), so that
`hello.ad` compiles with nothing on the card. They are this tree's files,
put in when adderc is built, so they always match the kernel.

**Modules** are found as the normal build finds them (`from lib.x import y`
is `lib/x.ad`): relative to the current directory, then in each `-I DIR`,
then among the files adderc carries. A library tree on the card is used with
`adderc -I /sd/src prog.ad`.

**Options.** `-o OUT` (default: FILE without `.ad`), `-I DIR`, `-S BYTES`
stack (default 8192), `-H BYTES` heap for `sys_mmap` (default 0, the
Makefile's `HEAP_<name>`), `-g BYTES` how large the block may grow (the
grow note: the Makefile's `GROW_<name>`; `sort` needs it), `-m psram|fast` (the note's memory flags, the
Makefile's `EXTMEM_` / `FASTMEM_`), `-v` sizes and counts, `--board=NAME` and
`--fp32` (another board's programs), `--linux` (a static Linux ARM program,
for the tests on the PC).

## 4. Memory, and time

adderc's tables are in two places. About 1 MB of .bss holds the ones of a
fixed size (the PC's host compiler is sized for the whole kernel; these are
sized for the device), and with the 128 KB stack that is the program's block.
The large ones (the file being read, the merged text, names, tokens, syntax
nodes, the call graph and fixups, one function's SSA values, the output)
are in a **second segment** of its own (`hmicro_seg`, handbook 5.3a), one
group of arrays after another, and **take the size the program needs**: a
table that is full grows (a quarter, the tokens and nodes a sixteenth; the
ones above it move up), and the kernel makes the segment larger. When the
program is parsed, the text and the tokens are given back. Comments are not
copied into the merged text. `adderc -v` says how much a compile took:

| Program | tokens / nodes | tables (the segment) | in all, Teensy (code runs in place) | QEMU boards (code in RAM) |
|--|--|--|--|--|
| `hello.ad`, the test programs | 7,200 / 3,200 | 0.5 MB | 1.7 MB | 2.0 MB |
| `grep` | 14,300 / 7,200 | 0.9 MB | 2.0 MB | 2.4 MB |
| `ls` | 36,100 / 18,500 | 2.1 MB | 3.3 MB | 3.6 MB |
| `cpu` | 37,600 / 21,500 | 2.2 MB | | |
| `flick` | 106,000 / 66,000 | 6.7 MB: too much for 8 MB of PSRAM | | |

Before 2026-12-14 everything was a fixed table: 3.36 MB of .bss whatever the
program, and 20,480 tokens was the limit (`ls` did not fit). The segment is
asked for 320 KB at once and may reach 4 MB where it lies (more, if the
kernel finds a place to move it to); on the Teensy both the block
(`EXTMEM_adderc`) and the segment are in PSRAM, so **adderc needs PSRAM**.
What does not fit is refused: "adderc: out of memory: the program is too
large to compile here". `hamsh` (840 KB of program, 1.4 MB of source) is far
beyond the device and also beyond the front end's fixed tables (it stops at
"symbol table full"); the largest programs of the tree that compile on the
PC build of adderc are `hget` (61,700 tokens, 4.9 MB of tables) and `flick`.

Time, in QEMU (`cat /dev/time` around the command, `-icount shift=0`, one
instruction a nanosecond): a test program of 120 lines with the run-time 21
million instructions, `grep` 54 million, `ls` 116 million; some 35 to 200 ms
of the Teensy's 600 MHz with everything in cache. PSRAM will make it
slower; on the board the first version took well under a second for the
test programs.

## 5. How it is built, and kept in step

Nothing of the Adder tree is copied into this one. The Makefile runs
`$(ADDER)/scripts/adderc_concat.py`, which writes the compiler as one Adder
file (`build/<board>/adderc/adderc.ad`): the front-end modules as they are in
the Adder tree but for their buffer sizes, the back end, the import merging of
the host driver (`fused_driver_host_main.ad`, its Linux system calls mapped to
the `sys_*` functions), adderc's driver (`adderc_main.ad`) and a generated
module with the embedded files and the board name. Then the program is built
like any other (host_ac's LLVM lane, clang, ld.lld with `user/rt`), and goes
into `/bin`. A new Adder checkout or a change to `user/rt` rebuilds it.

**Licences.** The Adder sources are GPL-3.0-or-later, this tree
AGPL-3.0-or-later. adderc is built from both: GPLv3 section 13 and AGPLv3
section 13 allow a GPLv3 work to be combined with an AGPLv3 one, each part
keeping its licence, the combination conveyed under the AGPL's terms for its
AGPL part. Programs adderc writes contain this tree's run-time, as every
program does.

## 6. Tests

`tests/adderc/run.sh qemu|qemu-m4|t41`, in `make test` (section 15),
`make test-m4` and `make test-teensy` (step `t41adderc`):

1. adderc built for the PC from the same source (`$(ADDER)/scripts/adderc_host.sh`)
   compiles each program of `tests/adderc/progs` (arithmetic in every width,
   control flow and function pointers, pointers, arrays and structures, files
   and arguments and the heap through `user/rt`, float32, float64, a note
   handler and threads with `lib/thread.ad`, which the device compiles from
   the card's copy of the tree with `-I`); the Makefile builds the same
   sources the normal way;
2. at the shell of the board's image: each normal-toolchain program and each
   PC-adderc program runs; adderc in `/bin` compiles every source on the device
   to `/tmp`; that program runs and is byte for byte the PC-adderc one; every
   run prints `NAME.expected` (made from the normal toolchain's output);
3. tools of `user/hamnix` compiled on the device from their sources on the
   card (`wc`, `seq`, `tr`, `sort`, `cat`, `grep` and `ls`, with everything
   they import in the same tree: `lib/perror.ad`, `lib/regex.ad`,
   `lib/p9.ad`, the board's `progs.ad`...): each answers as its `/bin` build
   does on the same lines (26 lines in all, error cases among them);
3b. `tests/adderc/bench.ad` (a sieve, a sort, CRC-32, recursion, a string
   search, 64-bit arithmetic, a matrix product) compiled on the device
   prints the nine checksums of the normal toolchain's build;
4. error messages give file and line (a syntax error, an unknown function, no
   output name).

The `t41` case runs the Teensy's own programs (its RWPI `/bin` with adderc run
in place, adderc's tables in the PSRAM stand-in) in QEMU with the Teensy's
memory (`tests/imxrt/t41image.sh`, 7 MB of PSRAM).

## 7. On the board

The first version ran on the Teensy 2026-12-13. This one has not; with a
card in the Teensy (PSRAM fitted):

```
hamsh$ adderc -v /sd/hello.ad -o /tmp/hello      # sizes, counts, "517 KB of tables"
hamsh$ /tmp/hello one two
hamsh$ cat /proc/blocks                           # while a long compile runs: adderc twice, block and segment, in psram
```

`tests/adderc/progs/*.ad` copied to the card are the programs of the tests;
each should print its `.expected`. A tool from its source needs the files
it imports in the same tree (`build/teensy41/root` on the PC has the tree
with `board/` in place; `tests/adderc/run.sh` copies exactly what `ls` and
`grep` need: `build/imxrt/t41adderc/closure.txt` lists them):

```
hamsh$ cd /sd/src ; adderc user/hamnix/wc.ad -o /tmp/wc ; /tmp/wc /sd/src/user/hamnix/wc.ad
hamsh$ adderc -v -g 65536 user/hamnix/ls.ad -o /tmp/ls ; /tmp/ls -l /sd/src      # 2.1 MB of tables
hamsh$ adderc user/hamnix/grep.ad -o /tmp/grep ; /tmp/grep -n while user/hamnix/wc.ad
```

(the same answers as `/bin/wc`, `/bin/ls`, `/bin/grep`). The speed of the
code: `adderc /sd/bench.ad -o /tmp/bench` (`tests/adderc/bench.ad`), then
`cat /dev/time ; /tmp/bench ; cat /dev/time` against the normal toolchain's
`build/teensy41/adct/bench` copied to the card. For a time long enough to
read, `tests/adderc/bench100.ad` runs the same loops 100 times and prints
one sum (15810232291309546567 from every compiler); the normal toolchain's
is `build/teensy41/adct/bench100` (`make BOARD=teensy41 adct`):

```
hamsh$ adderc /sd/bench100.ad -o /tmp/b100
hamsh$ cat /dev/time ; /tmp/b100 ; cat /dev/time
hamsh$ cat /dev/time ; /sd/bench100.l ; cat /dev/time
```

## 8. Left

* floats in the FPU's registers between operations; the rest of the
  normal toolchain's speed (about 1.35 times adderc's in QEMU's count):
  constants of 64-bit arithmetic in registers through a loop when every
  register is taken (the LCG: r0-r3, r12 or lr inside a loop without
  calls, or a shift folded into the operation that reads it, `x ^ (x >>
  29)`, to free two), loads that repeat (`a[j]` read twice), induction
  variables for array indexing, a loop-invariant load hoisted (the string
  search), an argument computed straight into its register;
* the front end's fixed tables (functions, globals, one function's names)
  could grow like the others; a program of `flick`'s size needs more memory
  than the board has;
* the board: this version, the time a compile takes from PSRAM.
