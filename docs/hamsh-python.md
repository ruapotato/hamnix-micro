<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# hamsh's language engine

David, 2026-12-04: hamsh becomes ONE language: Python, with commands as
first-class parts of it. A script and a line typed at the prompt follow the
same grammar; blocks are indented or in `{ }`; a command is a value
(`files = ls -l /tmp`, then `for f in files`); MicroPython programs run
with small edits at most.

This page describes the first stage, merged 2026-12-04: **the engine**
(`lib/py`), the compiler and virtual machine the unified language will run
on, with its compatibility corpus. The shell does not use it yet: the
front end that reads hamsh's grammar (blocks, the line dispatch, command
words) and the opcodes for commands, pipelines, redirections, jobs and
namespaces are the next stage, and this page becomes the hamsh language
reference then. The plan is in the roadmap (Wave 3) and section 6.

## 1. What the engine runs

The Python language as MicroPython programs use it: int, bool, float, str
(UTF-8; `len` and indexes count characters), bytes, bytearray, list, tuple,
dict (insertion order, hashed), set, frozenset, range, slice; functions with
defaults, `*args`, `**kwargs`, keyword-only arguments; closures, `global`,
`nonlocal`, `lambda`; classes with inheritance (C3 order), `super()`,
special methods, `@property`, `@staticmethod`, `@classmethod`; exceptions
with classes of their own, `except E as e`, `finally`, `raise ... from`;
generators, `yield from`, comprehensions; `with`; f-strings, `%` and
`str.format`; unpacking with `*`; `:=`; `import` of modules from files;
tracebacks with file, line and function. Modules: `sys`, `math`,
`time`/`utime`, `gc`, `micropython`, `os`/`uos`, `struct`/`ustruct`, and
`machine` (Pin, Signal, I2C, SPI, UART, PWM, ADC), a module written in
Python and kept in flash (`lib/py/frozen.ad`) that reads and writes the
device files of `docs/devices.md`. `open()` gives file objects.

**Integers are 64-bit.** A result outside -2^63 .. 2^63-1 raises
`OverflowError: integer overflow (hamsh integers are 64-bit)`; it never
wraps silently. MicroPython's integers are unbounded; that is the one
deliberate difference.

## 2. Compatibility

`tests/pycompat`: 40 scripts written the way MicroPython programs are
(`scripts`, checked to run under MicroPython's QEMU port too) and 410 of
MicroPython's own `tests/basics` (`basics`, MIT, `basics/PROVENANCE`); the
expected output of each is CPython's. On the PC build of the engine
(`make test`, part 13):

| | |
|--|--:|
| scripts | 40 of 40 |
| MicroPython's tests/basics | 308 of 410 |
| all | 348 of 450 (77.3%) |

The shell's language as it is (before the engine) passed 1 of the 450.
What fails is listed by `hostrun.py`: mostly bytes/bytearray details,
error cases that should raise `TypeError`, `__slots__`, subclasses of the
built-in types other than exceptions, a few formatting corners.

## 3. Speed

Instructions counted by QEMU (`-icount shift=0`: a guest millisecond is a
million instructions) on the same machine (mps2-an500, Cortex-M7), against
MicroPython's QEMU port (commit cb9c46b, `ports/qemu BOARD=MPS2_AN500`,
double floats); millions of instructions, the start of a program
subtracted (the benchmarks are `tests/pycompat/bench`; they were run
through a development build of the shell that could run the engine):

| benchmark | engine | MicroPython | ratio |
|--|--:|--:|--:|
| b1_loop: `while i < 200000: i += 1` | 158 | 77.0 | 2.1 |
| b2_arith: integer arithmetic, 100,000 turns | 181 | 89.1 | 2.0 |
| b3_strbuild: building strings | 118 | 168.9 | 0.7 |
| b4_dict: 1,000 keys, 30,000 lookups | 129 | 317.4 | 0.4 |
| b5_calls: 30,000 calls and fib(20) | 74 | 44.0 | 1.7 |
| b6_list: a list of 3,000, sorted, a comprehension | 19 | 6.9 | 2.8 |
| b7_pystone: a pystone-like mix | 94 | 106.0 | 0.9 |
| b8_classes: attribute access and method calls | 80 | 31.2 | 2.6 |

The shell's evaluator as it is needed 43 million instructions for a loop
of 20,000 turns (b1 is ten times that), and its arithmetic, dictionary and
recursion benchmarks did not finish in 400 seconds or stopped at its limit
of 12 levels of recursion. The engine's recursion is limited by memory (900
levels on the QEMU board; MicroPython's QEMU port stops before 50).

## 4. How it works

| file | |
|--|--|
| `lib/py/obj.ad` | values, the heap, the collector, str/int/float/tuple/list/dict primitives |
| `lib/py/lex.ad`, `parse.ad` | the tokenizer and the parser, to a compact tree (6 words a node) |
| `lib/py/comp.ad`, `code.ad` | scopes (locals, cells, free variables), the compiler, the opcodes |
| `lib/py/vm.ad` | frames, calls, the dispatch loop, exceptions, generators |
| `lib/py/ops.ad` | attributes, operators, comparisons, iteration, repr/str, float to text |
| `lib/py/bi.ad`, `bi2.ad`, `bi3.ad` | start-up, the built-in functions, the methods of the built-in types, formatting |
| `lib/py/mod.ad`, `io.ad`, `pstruct.ad`, `frozen.ad` | import and the modules |

* **Values** are 32 bits: a small integer in the value itself (-2^30 ..
  2^30-1), or the offset of an object in the heap.
* **The heap** is one region the port gives (`pyport_mem`); objects are
  found by offset only, so the region may move and the collector may move
  objects.
* **The collector** marks from the roots and the VM's stack and slides the
  live objects down (mark-compact), only between instructions (at a loop's
  jump back and at a call), where every live value is on the VM's stack.
* **Code** is compiled one top-level statement at a time (the tree of each
  is dropped after it) to a stack bytecode in the manner of CPython before
  3.11; locals are slots, globals a dictionary.
* **Calls** do not recurse in native code: a call pushes a frame on the
  VM's stack. A generator is a frame copied out at each `yield` and back.
* **The port** is a handful of functions (`pyport_*`: memory, files,
  ticks, a shell command line for `os.system`): `tests/pycompat/host/
  host_rt.c` for the PC; hamsh's own in the next stage.

## 5. Testing

* `tests/pycompat/host.sh` builds the engine for the PC (the Adder
  compiler's x86-64 LLVM lane, `host/host_rt.c` as the port);
  `tests/pycompat/hostrun.py build/pyhost/pyhost` runs the corpus in
  seconds; `--check tests/pycompat/passing.txt` is `make test` part 13.
* `tests/pycompat/mpy_run.py FIRMWARE [--compare] FILE...` runs files on
  MicroPython's QEMU port (for the expected behaviour and the benchmarks).

## 6. The next stage: one language

* One grammar for the prompt and scripts: blocks indented or `{ }` (the
  brace on the same or the next line, the colon optional).
* The line dispatch: a keyword starts a statement; `name =`, augmented
  and unpacking assignments; `name(`, `name.`, `name[`, a literal or `(`
  start an expression (echoed at the prompt as Python's REPL does);
  anything else is a command with arguments, bash-style (pipes,
  redirections, `&`, globs, `$name`, `${expr}`, here-documents).
* Commands are values: an unbound name that is a command runs it in an
  expression; `files = ls -l /tmp` takes shell words after the `=`; the
  result iterates its lines, `str()` is the output, it is true when the
  status is 0, `.status`, `.lines`; `$( )` is the explicit capture.
* `|` between commands is a pipe, a value `|` a command feeds its text to
  the command, between values it is `or`.
* Names are variables first, then commands; `import` is Python's.
* Namespaces stay exactly as they are (`ns`, `ns clean`, templates as
  values, `enter`, `with bind(...)`, replaying `/proc/self/ns`), in both
  block forms; templates, processes and mounts are values of the engine.
* The QEMU boards and the Teensy run everything on the engine and the old
  evaluator is retired there; the Feather keeps today's hamsh (the engine
  is about 150 KB of code at -Oz there).
