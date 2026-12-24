<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# wasm: WebAssembly programs

```
hamsh$ wasm /sd/WASM/HELLO.WSM one 'two words'
hello from wasm
  arg: one
  arg: two words
read back: written by wasm 42
slept ok
hamsh$ wasm /sd/WASM/FIB.WSM deep
wasm: /sd/WASM/FIB.WSM: [trap] stack overflow
```

`wasm FILE [ARG ...]` runs a WebAssembly module that was compiled for WASI
(wasm32-wasi, "preview 1"): a C program built on the PC with the ordinary
clang and wasi-libc, copied to the card, a flash file system or a 9P mount,
and run there like any other program: on QEMU's Cortex-M7 board
(2026-12-21) and on a real Teensy 4.1 (2026-12-23, section 5).

`wasm`, its library and this page are Yevhenii Ponomar's
([@gcoda](https://github.com/gcoda)).

## 1. What it is

`wasm` is an ordinary program in `/bin` (`user/progs/wasm.c`): the
interpreter **wasm3** (`third_party/wasm3`, MIT, unmodified) compiled into it,
with a small C library of its own (`lib/wasmrt`). So a WebAssembly program is
an ordinary process:

* its own MPU block: the module's linear memory, wasm3's compiled code and
  its stacks are that process's heap (`user/rt/rt.ad`'s allocator, which
  grows the block and takes pieces, handbook 5.3c);
* its own namespace: what it opens is looked up in the process's namespace,
  so `/dev`, `/proc`, `/srv` and `/n/...` are there as for any program, and
  `ns { bind ... ; wasm prog.wasm }` changes what it sees;
* the shell's job control: Ctrl-C ends it (status 130), `kill` and notes as
  for any process;
* a trap (out-of-bounds memory, `unreachable`, a recursion without end, a
  division by zero) ends the program with a message and status 1; the rest
  of the system does not notice.

The module is interpreted: wasm3 translates each function, the first time it
is called, into a list of operations and runs that. Expect a few times slower
than the same C compiled for the board.

## 2. Building a program

```sh
tools/wasm-sdk.sh                                  # once
build/wasm-sdk/wasm-cc -O2 -o hello.wasm hello.c
mcopy -i build/sd.img hello.wasm ::HELLO.WSM       # or cp over 9P, MTP, ...
```

`tools/wasm-sdk.sh` needs clang with `wasm-ld` (lld) and a WASI sysroot
(Fedora: `wasi-libc-devel wasi-libc-static`, at `/usr/wasm32-wasi`; Debian:
`wasi-libc libclang-rt-19-dev-wasm32`; any other: `WASI_SYSROOT=`). It makes `build/wasm-sdk/`:

* `libclang_rt.builtins-wasm32.a`: compiler-rt's builtins for wasm32, which
  wasi-libc calls (`__muloti4`, the long-double helpers of `printf`) and
  which distributions seldom ship; clang's own where it has them (Debian),
  else compiled from a sparse clone of LLVM's source at the tag of the clang
  in use (so that first run needs the network);
* `wasm-cc`: clang for wasm32-wasi with that library, a 16 KB wasm stack and
  128 KB of memory to start with (wasm-ld's own defaults, 64 KB of stack and
  2 pages, are a PC's). A program that needs more says so:
  `-Wl,-z,stack-size=65536 -Wl,--initial-memory=262144`; it can also grow
  its memory itself (`malloc` does, through `memory.grow`).

## 3. The system interface

A subset of WASI preview 1 (`wasi_snapshot_preview1`), each call on the
system calls of [`syscalls.md`](syscalls.md):

| WASI | here |
|--|--|
| `args_*` | the words after FILE; argv[0] is FILE |
| `environ_*` | empty |
| `proc_exit` | the process's exit status |
| `clock_time_get`, `clock_res_get` | every clock is the time since boot (`hmicro_ticks_us`), in microseconds; the date is a file, `/dev/time` |
| `poll_oneoff` | clock subscriptions only: `sleep`, `nanosleep`, `usleep` sleep in the kernel |
| `random_get` | `/dev/random`, the chip's generator; on a board without one (the QEMU machines) a splitmix64 stream seeded from the clock, **not cryptographic** |
| `sched_yield` | `sys_yield` |
| `fd_read`, `fd_write`, `fd_seek`, `fd_tell`, `fd_close` | the system's own fds; 0, 1, 2 are the process's |
| `fd_fdstat_get` | 0, 1 and 2 are character devices without seek, so wasi-libc's `isatty` is true and their output is line-buffered |
| `fd_filestat_get`, `path_filestat_get` | the 9P stat: size, directory or file, qid path as the inode, mtime |
| `fd_readdir` | a directory's `NAME\n` listing, the index of a name as its cookie |
| `fd_prestat_*`, `path_open` | one directory is pre-opened, fd 3: the root of the namespace |
| `path_create_directory`, `path_unlink_file`, `path_remove_directory`, `path_rename` | `sys_mkdir`, `sys_remove`, `sys_rename` |

Anything else a module imports is left unlinked: wasm3 traps if the program
calls it. **Paths:** wasi-libc turns a relative path into one relative to the
pre-opened directory, and that is the root, so a program is given absolute
paths: `wasm /bin/x.wasm /tmp/in.txt`, not `in.txt` from `/tmp`.

## 4. Memory

The runner is a 160 KB file, most of it code (wasm3 is most of it), and
runs with a 64 KB stack. A small program (the tests' `hello`: 128 KB of linear memory) is a
704 KB block on the QEMU board: the code of the runner, its stack, the
module's bytes, the linear memory, wasm3's operation pages (32 KB each) and
its 32 KB value stack (`wasm -s BYTES` sets that). wasm3 can reach some
50 KB of the native stack while it compiles a function; a wasm call chain
that would use more than 48 KB (`d_m3MaxNativeStack`, WASM_CFLAGS in the
Makefile) traps as a stack overflow instead of running off the block.

wasm3 understands the custom-page-sizes proposal (a memory of 1-byte pages),
which lets a module ask for less than one 64 KB page; clang does not emit it
yet.

## 5. Boards

| board | |
|--|--|
| QEMU Cortex-M7 (`qemu-mps2`) | in `/bin`; `make test` runs `tests/wasm/wasm_test.py` (25 checks) |
| QEMU Cortex-M4F (`qemu-m4`) | not built: wasm3's double-precision operations would need the soft-double library's `floor`, `sqrt` ... (`SOFT_DOUBLE`), which `lib/wasmrt/include/math.h` leaves to the FPU's instructions |
| Teensy 4.1 | in `/bin`; run by hand on the real board 2026-12-23 (not in `make test-teensy`): `hello`, `fib` (fib 27 in 437 ms), the trapped recursion, `files` (what does not depend on the test card), `bounds`, and `clock` (200,000 readings, none back). Its programs are RWPI, run in place from flash with no relocation at load time (handbook 5.4), and wasm3's operation tables are C tables of function pointers, which RWPI cannot initialise; so `wasm` alone is a PIE there (`PROGS_PIE` in `boards/teensy41/board.mk`, its run-time built again as PIE in `build/teensy41/upie`): the loader goes by the file's type, copies it into a block and relocates it. The copy is its whole image, 158 KB: code, constants, data, and also the tables only the loader reads (`.rel.dyn`, `.dynamic`, `.dynsym`: some 8 KB), which a PIE carries in its one segment. With the 64 KB stack that is a 256 KiB block, in PSRAM first (`EXTMEM_wasm`, as its size alone would choose); `tests/imxrt/check_rwpi.sh` checks it is a PIE with nothing but `R_ARM_RELATIVE` to relocate |

**The compiler.** wasm3 chains its operations with guaranteed tail calls
(`musttail`), which clang 19 cannot compile for ARM. The rest of the system
is still built with `clang`; for `wasm` alone the Makefile takes the first of
`clang`, `clang-22`, `clang-21`, `clang-20` that compiles
`scripts/musttail.c` (`WASM_CLANG=` chooses another).

**Left out of wasm3** (`WASM3_OFF` in the Makefile, 25 KB of code): 64-bit
memories, several memories, typed references with stack switching and
snapshots, gas metering, atomics, wide arithmetic. clang's wasm32-wasi
programs do not use them unless told to; a module that does is refused.

## 6. Tests

`tests/wasm/wasm_test.py`, run by `make test` (section 17 of
`tests/run_all.sh`): builds the SDK if it is missing (and reports "skipped"
without a wasm32 toolchain), compiles `tests/wasm/progs/*.c`, puts them on a
copy of the card and runs them: arguments, a file written and read back, the
clock and a sleep, the exit status; `fib 24` right; a recursion without end
trapped and the shell still there; a loop without end ended by Ctrl-C and no
process left; `readdir`, `stat` of a file, a directory and nothing,
mkdir/rename/unlink/rmdir, random bytes, a `/proc` file; the monotonic clock
read 200,000 times and never going back (it did, by up to a millisecond,
until the QEMU boards' `board_tick_frac_us` read the counter before the
pending tick, 2026-12-21); counts and lengths that wrap in 32 bits refused
(`bounds`: a trap or `EINVAL`, never work outside the module's memory);
results asked for at addresses that are no multiple of 4 (`bounds align`:
the runner stored them through typed pointers, and `fd_prestat_get` with
such an address ended it with a usage fault until 2026-12-24); a sleep of
2^64 - 1 ns lasts until Ctrl-C (it came back at once: the rounding wrapped);
`--help`; a file that
is not there and one that is not wasm. `make test` also checks that the
files of `third_party/wasm3` are the ones its UPSTREAM lists.

## 7. Next

* The Teensy: these tests in the kit's emulated images
  (`tests/imxrt/t41image.sh` with `wasm` in its PROGS and a card with the
  tests' modules), and see what PSRAM costs an interpreter whose code is
  in it; the code could run in place from flash if wasm3's
  function-pointer tables were fixed up at start instead (their addresses
  are link-time offsets from the code's start).
* An import module of Hamnix Micro's own beside WASI, for what is not a
  file: `/dev/draw`'s screen as shared memory for flick apps, notes, `rfork`.
* Less memory: a smaller wasm3 configuration (`d_m3CodePageAlignSize`,
  `d_m3MaxFunctionStackHeight`) for the Teensy's 704 KB of on-chip RAM.
