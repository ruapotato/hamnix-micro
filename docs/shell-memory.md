<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# The shell's memory

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

`hamsh` is the largest thing in RAM on a small board. This page says how
much it takes, where the numbers come from, what was cut after version
0.8 and what each cut bought, how its memory grows and shrinks now, and
what happens when there is none. The last part is the same for the other
programs in `/bin`.

There were two passes. The first (sections 3 to 6) made the arenas a heap
and cut the block at an idle prompt from 112 KB to 48. The second
(section 7) took the shell's scratch buffers out of its static data, made
the named constants of the sources constants, gave `sort`, `vi`, `ls`,
`cp -r` and `exportfs` heaps that grow with their input, and took 13 KB
out of the kernel's static data: the block was 24 KB. A third pass
(section 9) compared everything with version 0.8 command by command and
gave memory back where smaller had cost function: the block is 28 KB.
Nothing was removed
to get there: the same 39 programs, the same built-in commands, the same
`help`.

**Everything here was measured in emulators** (QEMU's Cortex-M7 machine,
and the unchanged Feather image in Renode). None of it has been on the
real Feather yet.

## 1. Before and after, on the Feather nRF52840

| | Version 0.8 | First pass | Now |
|--|--:|--:|--:|
| the shell's code (in flash, costs no RAM) | 167,560 | 176,524 | 160,722 |
| its static data (`.data` + `.bss`) | 104,608 | 32,912 | 10,128 |
| its heap at an idle prompt | none | 7,512 | 6,000 |
| its stack | 8,192 | 8,192 | 8,192 |
| **its block of RAM at an idle prompt** | **114,688 (112 KB)** | **49,152 (48 KB)** | **24,576 (24 KB)** |
| `MemFree` at the first prompt (`cat /proc/meminfo`) | 77 kB | 144 kB | 176 kB |
| program arena free / largest free piece | 43 / 27 kB | 109 / 80 kB | 133 / 104 kB |
| the kernel's static data (`.data` + `.bss`; with flash storage and self-update, which came between the passes) | | 43,936 | 30,568 |
| the kernel heap (bytes) | | 57,488 | 67,456 |
| one line may use (values) | 256 cells, then an error | what is free: 510 cells in the heavy session | the same |
| a script (`source FILE`, `hamsh FILE`) | 1 KB at most | as long as memory allows | the same |
| a function calling itself | 1,400 bytes of stack a level: the fifth ran off the 8 KB (the shell ends with a fault) | 360 bytes a level: 12 levels, then an error | the same |
| a second shell beside the first | did not fit | fits | fits |
| `cp` with `exportfs` running and `/srv/pc` mounted | ENOMEM (also on the real board) | runs | runs |
| the block when the prompt comes back after a heavy line | | still grown until the next line is entered | 24 KB again |
| the Feather image: bytes left below the bootloader's limit | 36,512 | 22,816 (with flash storage and self-update) | 42,816 |

The kernel gives a block memory in eighths of an MPU region: steps of
4 KB up to 32 KB, of 8 KB up to 64, of 16 KB above. Stack, data and the
initial heap were chosen to fit six steps of 4 KB (24,320 of the 24,576
bytes). While a command runs the block grows by more steps, and it shrinks
again when the command line is done. In the heavy session of section 2 the
heap peaks at 31 KB (a block of 56 KB for that moment; 80 KB after the
first pass) and is 16 KB at the end, with eight functions and 33
variables defined (a block of 40 KB; it was 56).

## 2. How it is measured

Nothing is instrumented in an ordinary build. `make SHMEM_STAT=1` swaps two
files of the build tree:

* [`lib/shmemstat_on.ad`](../lib/shmemstat_on.ad) for the empty
  `lib/shmemstat.ad`: the shell then keeps the highest value of each
  counter (how far every arena was filled, the most one command line
  added, what was left after a collection, tokens per input, arguments
  per command), and when it runs `halt` or `memdump`, or ends, it prints
  them with a map of which 4-byte words of its `.data`/`.bss` are not
  zero. `.bss` starts as zeros and no buffer is cleared after use, so the
  last non-zero word of an array is how far it was ever filled.
* [`kernel/ustat_on.ad`](../kernel/ustat_on.ad) for the empty
  `kernel/ustat.ad`: the kernel prints, for every process that ends, the
  deepest its stack went and the size of its block.

With the switch off both are empty functions that the optimiser removes
(the shell's section sizes are the same with and without the calls).

[`tools/shmem_report.py`](../tools/shmem_report.py) turns a console log
and the shell's ELF file (its symbol table) into a table: every static
object, its size, the last byte used.
[`tests/shell/measure.sh`](../tests/shell/measure.sh) builds an
instrumented image in `build/shmem/<board>/`, types a session at it and
prints the table:

```sh
bash tests/shell/measure.sh qemu-mps2            # QEMU, Cortex-M7
bash tests/shell/measure.sh feather-nrf52840     # the Feather image in Renode (about 6 minutes)
bash tests/shell/measure.sh qemu-m4 tests/nrf52/session.txt   # another session
```

The sessions:

* **the test sessions** of `make test` (part 8, the shell; part 10, out of
  memory) and of `make test-nrf52` (`renode_session.sh`, `renode_mem.sh`,
  `renode_shellmem.sh`), run once with instrumented images;
* [`tests/shell/heavy_session.txt`](../tests/shell/heavy_session.txt): 192
  command lines of interactive use made deliberately heavy: the commands
  of [`tour.md`](tour.md), pipelines of six programs, loops of 100
  iterations, eight functions (two of them recursive), lists,
  dictionaries and comprehensions, globbing, `$( )`, aliases, history
  recall with the arrow keys, a sourced script, background jobs, a
  service, 9P. (The shell had no here-documents then.)
* [`tests/shell/tools_session.txt`](../tests/shell/tools_session.txt):
  every program in `/bin`, also with a command line of 400 characters.

## 3. What the shell used

### The arenas

In version 0.8 these were static arrays: 58,368 bytes on the Feather,
used or not, the collector's tables among them.

| Arena | 0.8 on the Feather | Most in the test sessions | Heavy session, Feather: peak / live after a collection / most one line added | Now: starts at, may grow to |
|--|--:|--:|--:|--:|
| strings (bytes) | 4,096 | 2,080 | 1,306 / 689 / 618 | 1,024, 65,536 |
| syntax nodes | 256 (48 bytes each) | 198 | 166 / 101 / 61 | 64 (37 bytes each), 4,096 |
| child links of nodes | 512 | 145 | 91 / 45 / 44 | 64, 8,192 |
| values | 256 (44 bytes each) | 81 | 510 / 135 / 402 | 64 (25 bytes each), 4,096 |
| list and dictionary elements | 256 | 34 | 197 / 120 / 100 | 32, 4,096 |
| variables | 256 | 2 | 33 | 32, 1,024 |
| a list being built (comprehension, `range`) | 256 | 34 | 100 | 16, 4,096 |
| tokens of one input | 128 (48 bytes with the saved copy) | 79 | 74 | 40 (31 bytes each), 4,096 |
| the collector's tables | 11,264, always | | needed during a collection only | borrowed above the heap while it runs |

"Most one line added" is the number that a static size has to cover,
because the collector ran between command lines, never inside one (it
also runs inside a line now, section 11):
`for i in range(100) { t = t + i * 2 }` needs 402 value cells. With 256
it ended in "value arena exhausted". On QEMU, where nothing was in the
way, a recursive `fib(14)` took 2,091 cells in one line.

The start sizes are a little above what an ordinary command line needs
(the test sessions' "most one line added": 42 nodes, 69 values, 287 bytes
of strings), so that typing commands does not grow anything; they also
made the block exactly 48 KB after the first pass. The limits only stop a
runaway script; what the system has free decides first. (The second pass
starts them a little lower, for a block of 24 KB: 48 nodes and child
links, 56 values, 24 variables, 24 tokens.)

### The static buffers

Every static object of 200 bytes or more in version 0.8's shell that was
not an arena (38,903 bytes; 7,189 more in 900 objects below 200 bytes).
"Most used" is the last byte ever written in the heavy session and the
test sessions.

| Buffer | 0.8 on the Feather | Most used | Now | What was done |
|--|--:|--:|--:|--|
| `envp_strs` | 1,792 | 684 | 0 | gone: a new program is handed the stored strings |
| `env_val` | 1,536 | 580 | 0 | `env_kv`, 1,792: one "NAME=value" string per variable |
| `hist_file_buf` | 1,072 | 0 | 0 | string arena, while the file is read |
| `capture_buf` | 1,024 | 36 | 0 | string arena: the output is read where it will stay |
| `concat_scratch` | 1,024 | 16 | 1024 | kept: the length a string value may have (1,023) |
| `fn_name` | 1,024 | 456 | 0 | interned strings (16 references of 4 bytes) |
| `fstr_buf` | 1,024 | 0 | 1024 | kept: the length a string value may have (1,023) |
| `glob_list` | 1,024 | 220 | 8 | string arena, while the names are matched |
| `hist_buf` | 1,024 | 1024 | 1024 | kept |
| `job_cmd` | 1,024 | 136 | 1024 | kept |
| `lex_word` | 1,024 | 76 | 1024 | kept: the length a string value may have (1,023) |
| `nlrender_buf` | 1,024 | 0 | 1024 | kept: the length a string value may have (1,023) |
| `rc_buf` | 1,024 | 0 | 0 | string arena, while the script runs |
| `render_buf` | 1,024 | 44 | 1024 | kept: the length a string value may have (1,023) |
| `setrender_buf` | 1,024 | 0 | 1024 | kept: the length a string value may have (1,023) |
| `src_buf` | 1,024 | 232 | 0 | string arena, while the script runs |
| `argstk` | 1,024 | 0 | 1024 | kept |
| `slice_buf` | 1,024 | 0 | 1024 | kept: the length a string value may have (1,023) |
| `strfn_a` | 1,024 | 44 | 1024 | kept: the length a string value may have (1,023) |
| `strfn_out` | 1,024 | 44 | 1024 | kept: the length a string value may have (1,023) |
| `p9_stat_buf` | 560 | 72 | 560 | kept |
| `argv_ptr` | 512 | 164 | 512 | kept |
| `cap_argv_save` | 512 | 12 | 256 | 32-bit entries |
| `cd_scratch` | 512 | 4 | 512 | kept |
| `cmp_list` | 512 | 8 | 512 | kept |
| `cmp_scan` | 512 | 0 | 0 | string arena, while the names are offered |
| `line_buf` | 512 | 152 | 512 | kept |
| `pwd_buf` | 512 | 4 | 0 | shares `cd_scratch` |
| `svc_cmd` | 512 | 16 | 512 | kept |
| `svc_def_buf` | 512 | 88 | 512 | kept |
| `svc_defs_list` | 512 | 0 | 0 | string arena, while the definitions load |
| `svc_pf_exec` | 512 | 28 | 512 | kept |
| `alias_saved` | 512 | 4 | 256 | 32-bit entries |
| `alias_words_scratch` | 512 | 4 | 512 | kept |
| `pex_word` | 512 | 0 | 512 | kept |
| `ed_buf` | 511 | 152 | 511 | kept |
| `svc_publish_buf` | 400 | 76 | 400 | kept |
| `hist_len` | 384 | 380 | 192 | 32-bit entries |
| `hist_off` | 384 | 380 | 192 | 32-bit entries |
| `envp_ptrs` | 264 | 28 | 264 | kept |
| `alias_name` | 256 | 12 | 128 | 32-bit entries |
| `alias_val` | 256 | 12 | 128 | 32-bit entries |
| `cmp_buf` | 256 | 4 | 256 | kept |
| `cmp_dir` | 256 | 4 | 256 | kept |
| `dir_stack` | 256 | 0 | 256 | kept |
| `env_name` | 256 | 104 | 256 | kept |
| `fn_node` | 256 | 32 | 64 | follows `FN_MAX` (16) |
| `glob_dir` | 256 | 4 | 256 | kept |
| `hist_path_buf` | 256 | 20 | 256 | kept |
| `newshell_passwd_buf` | 256 | 36 | 256 | kept |
| `passwd_home` | 256 | 8 | 64 | one entry: there is no /etc/passwd |
| `passwd_name` | 256 | 4 | 64 | one entry |
| `passwd_shell` | 256 | 12 | 64 | one entry |
| `pl_pids` | 256 | 24 | 256 | kept |
| `pl_pipe` | 256 | 20 | 256 | kept |
| `read_buf` | 256 | 0 | 256 | kept |
| `rs_query` | 256 | 0 | 256 | kept |
| `spawn_path` | 256 | 28 | 256 | kept |
| `str_rep_src` | 256 | 0 | 256 | kept |
| `svc_backoff_init` | 256 | 12 | 16 | follows `SVC_MAX` (2) |
| `svc_backoff_max` | 256 | 12 | 16 | follows `SVC_MAX` |
| `svc_backoff_ms` | 256 | 12 | 16 | follows `SVC_MAX` |
| `svc_last_start_j` | 256 | 12 | 16 | follows `SVC_MAX` |
| `svc_next_start_j` | 256 | 0 | 16 | follows `SVC_MAX` |
| `svc_spawn_argv_buf` | 256 | 28 | 256 | kept |
| `cmp_a` | 256 | 8 | 256 | kept |
| `cmp_b` | 256 | 8 | 256 | kept |
| `ind_stack` | 256 | 0 | 256 | kept |
| `strfn_b` | 256 | 4 | 256 | kept |

Nine buffers of 1 KB are untouched: they are the length a string value
may have while it is rendered, joined, sliced or formatted, and the
peaks above (60 bytes) say nothing about the longest string a script may
build. They cannot simply share one buffer either: several are in use at
once. That is the largest thing left.

## 4. What was done, and what each step bought

Static data of the shell on the Feather after each step (bytes):

| Step | `.data`+`.bss` after it | Saved |
|--|--:|--:|
| version 0.8 | 104,608 | |
| **The arenas are a heap** (section 5): 58 KB of static arrays, the collector's tables (11 KB) among them, become 9 KB of heap at the prompt (7.5 after the last step), and the tables exist during a collection only. With that, narrower elements: kinds, types and flags a byte, string offsets and counts 32 bits instead of 64, one column for a value's float and its second payload word. A value cell is 25 bytes (was 44), a node 37 (48), a token 31 (48) | 47,456 | 57,152 |
| **Files are read into the string arena**: scripts, the rc file, the history file, the output of `$( )`, the directory listing of a glob (five buffers of 1 KB, and their limits). **Tables follow their counts**: the service table was 32 entries wide on a board with `SVC_MAX` = 2, the job table 32 for 8 jobs, passwd 32, and 4 where one is enough. **Narrower entries**: history offsets and lengths, alias references, two saved argument vectors, 64 to 32 bits | 36,192 | 11,264 |
| **No second copy of the environment** (a variable is kept as the `NAME=value` string a new program is handed); function names are interned strings; `pwd` shares the other `getcwd` buffer | 33,936 | 2,256 |
| **The other directory listings** (tab completion, `/etc/services.d`) in the string arena too | 32,912 | 1,024 |

The last step was to choose the arenas' start sizes from what the test
sessions' command lines need, so that stack (8,192), static data (32,912)
and heap (7,512) fill six 8 KB steps: the block of 49,152 bytes.

The shell's code grew by 9.0 KB (flash): reaching an array through a
pointer costs a load more than reaching a static one, and there is the
heap's own code. The Feather image ends at 0xA65B8, 27,208 bytes below
its limit (it was 36,512).

## 5. The heap

```
the shell's block:
| stack 8 KB | .data .bss | strings | nodes | kids | values | elements | variables | lists | tokens |  free  |
base                      ^ end of .bss                                                            ^top    ^ end of the block
```

* **One heap, 33 arrays in 8 groups** (the parallel arrays of an arena
  have one capacity), one after the other, each on an 8-byte boundary
  (`shm_*` in [`user/hamnix/hamsh.ad`](../user/hamnix/hamsh.ad)).
* **Growing** an arena by half slides the arrays behind it up
  (`_shm_layout`). That is allowed because nothing keeps an *address*
  into them: nodes, values, elements, variables and tokens are indexes
  everywhere in the shell. Strings are the exception (`str_ptr()` hands
  out addresses and `argv` keeps them), so **the string arena is first**:
  it grows where it lies and never moves.
* **The memory comes from the kernel**: `hmicro_brk(end)` (system call
  521) moves the end of the caller's block in place, in steps of an
  eighth of its MPU region, and zeroes what it adds. A block must be
  aligned to the region that covers it, so the loader has to know when it
  *places* a program how large it may become: the shell says so in a note
  in its file (`GROW_hamsh` in `board.mk`: 128 KB on the Feather, 448 KB
  on the Teensy, 2 MB on QEMU), and is put where that alignment holds
  (0x20020000 on the Feather). The room behind it is a *reserve*
  (`mm/parena.ad`): other programs are placed outside it while there is
  an outside (on the Feather the 32 KB below the shell), and from its far
  end when there is not.
* **Giving back**: when a command line is done (and again at the top of
  the next, for what happened at the prompt in between), if an arena has
  grown, is three quarters full, or a line buffer was taken (section 7),
  the collector runs; then every arena is cut
  back to half again what is live (not below its start size) and the
  block's end moves down (`shm_trim`). The collector's tables are
  borrowed above the heap for the length of the collection.
* **Out of memory**: when the kernel cannot extend the block (something
  else lies behind it, or the arena is at its end), the allocation fails
  as a full arena did before: the statement ends with
  `hamsh: runtime error: out of memory (values)` (or strings, list
  elements, variables, syntax nodes), and the next line starts with a
  collection that returns the memory. An arena at its
  `SH_*_LIMIT` says "too many values (SH_VAL_LIMIT)" instead. A
  collection that cannot get its tables is skipped and counted
  (`arenas`: `nomem=`).
* **`arenas`** prints what each arena holds and its capacity, the heap in
  use and the block's room, the heap's peak, how often an arena grew and
  how often memory was refused.

A child of `rfork` runs on the shell's memory until it execs; a `brk`
from there changes the shell's block for both (`proc_brk`).

**The stack cannot grow**: it lies at the bottom of the block. An
ordinary command line uses 1,400 bytes of it on the Feather; a function
that calls itself used 1,400 more *per level*, 1,024 of them three
argument arrays of `call_user_fn` that are not needed while the body
runs. They are in a function of their own now and a level costs 360
bytes: the twelve levels the shell allows take 5,676 of the 8,192. The
places that count levels also look at the stack pointer and refuse to go
deeper when fewer than `SH_STACK_RESERVE` bytes are left (3,072 on the
Feather: the largest frame below such a place is `str.format`'s 2,176).

## 6. The other programs

What starting a program costs beyond the program: a kernel stack (3.5 KB
on the Feather, from the kernel heap; 1,768 bytes is the most one used),
a thread slot, 1 KB for the arguments during `exec`, and during `rfork`
a copy of the shell's stack in use (1.4 KB) until the child execs.
`rfork` copies nothing else: the child runs on the shell's memory. The
run-time every program links (`user/rt/`) has 16 bytes of data.

A program's block is its stack plus its static data, rounded up to
eighths of an MPU region. On the Feather (bytes; "used" is the deepest
the stack went in the Renode sessions, arguments included; `sort`, `vi`,
`ls`, `cp -r` and `exportfs` have a heap since the second pass, section 7,
and their block is what they start with):

| Program | 0.8: stack / data / block | First pass | Stack used now | Now: stack / data / block |
|--|--:|--:|--:|--:|
| `cat` | 4,096 / 144 / 5,120 | 2,048 / 144 / 2,560 | 504 | 2,048 / 144 / 2,560 |
| `cmp` (2026-12-01) | – | – | 880 | 2,048 / 16 / 2,560 |
| `cp` | 4,096 / 12,848 / 20,480 | 4,096 / 5,680 / 10,240 | 416 | 4,096 / 1,568 / 6,144; `-r` 512 more for each level |
| `cut` | 4,096 / 10,384 / 16,384 | 2,048 / 3,216 / 6,144 | 864 | 2,048 / 3,193 / 6,144 |
| `date` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 432 | 2,048 / 16 / 2,560 |
| `df` | 4,096 / 16 / 5,120 | 3,072 / 16 / 3,584 | 1,296 | 3,072 / 16 / 3,584 |
| `echo` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | not run | 2,048 / 16 / 2,560 |
| `exportfs` | 4,096 / 6,256 / 12,288 | 3,072 / 6,256 / 10,240 | 544 | 3,072 / 4,208 / 8,192; 10,240 with 16 fids |
| `free` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 896 | 2,048 / 16 / 2,560 |
| `grep` | 8,192 / 6,736 / 16,384 | 8,192 / 6,736 / 16,384 | 2,076 | 4,096 / 6,668 / 12,288 |
| `halt` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | not run | 2,048 / 16 / 2,560 |
| `hamsh` | 8,192 / 104,608 / 114,688 | 8,192 / 32,912 / 49,152 | 5,724 | 8,192 / 10,128 / 24,576 |
| `head` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 536 | 2,048 / 16 / 2,560 |
| `hello` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 912 | 2,048 / 16 / 2,560 |
| `help` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 240 | 2,048 / 16 / 2,560 |
| `idlestat` | 4,096 / 1,040 / 6,144 | 2,048 / 1,040 / 3,584 | 392 | 2,048 / 1,040 / 3,584 |
| `keypress` | 4,096 / 272 / 5,120 | 4,096 / 272 / 5,120 | not run | 4,096 / 272 / 5,120 |
| `kill` | 4,096 / 4,752 / 10,240 | 4,096 / 1,696 / 6,144 | not run | 4,096 / 1,680 / 6,144 |
| `ls` | 4,096 / 4,704 / 10,240 | 2,048 / 4,704 / 7,168 | 688 | 2,048 / 544 / 3,584; 5,120 for `/bin` |
| `mkdir` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 312 | 2,048 / 16 / 2,560 |
| `mv` | 4,096 / 4,112 / 10,240 | 2,048 / 1,040 / 3,584 | 312 | 2,048 / 1,040 / 3,584 |
| `notetest` | 4,096 / 1,184 / 6,144 | 4,096 / 1,184 / 6,144 | 4,016 | 4,096 / 1,184 / 6,144 |
| `od` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 536 | 2,048 / 16 / 2,560 |
| `ps` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 416 | 2,048 / 16 / 2,560 |
| `ptest` | 4,096 / 18,640 / 24,576 | 4,096 / 18,640 / 24,576 | 380 | 4,096 / 18,640 / 24,576 |
| `rm` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 344 | 2,048 / 16 / 2,560 |
| `seq` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 352 | 2,048 / 16 / 2,560 |
| `setdate` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 264 | 2,048 / 16 / 2,560 |
| `sleep` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 312 | 2,048 / 16 / 2,560 |
| `sort` | 4,096 / 16,864 / 24,576 | 2,048 / 16,864 / 20,480 | 632 | 2,048 / 108 / 3,584 and its input |
| `suspend` | 4,096 / 1,040 / 6,144 | 2,048 / 1,040 / 3,584 | 336 | 2,048 / 1,040 / 3,584 |
| `tail` | 4,096 / 12,320 / 20,480 | 2,048 / 3,104 / 6,144 | 272 | 2,048 / 3,088 / 6,144 |
| `tee` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 520 | 2,048 / 16 / 2,560 |
| `touch` | 4,096 / 16 / 5,120 | 2,048 / 16 / 2,560 | 264 | 2,048 / 16 / 2,560 |
| `tr` | 4,096 / 3,408 / 8,192 | 4,096 / 3,408 / 8,192 | 2,400 | 4,096 / 3,408 / 8,192 |
| `uname` (2026-12-01) | – | – | 608 | 2,048 / 16 / 2,560 |
| `uniq` | 4,096 / 2,112 / 7,168 | 2,048 / 2,112 / 5,120 | 592 | 2,048 / 2,096 / 5,120 |
| `uptime` (2026-12-01) | – | – | 680 | 2,048 / 16 / 2,560 |
| `vi` | 4,096 / 18,160 / 24,576 | 4,096 / 18,160 / 24,576 | 1,352 | 4,096 / 2,128 / 7,168 and 80 bytes a line (24,576 with 200) |
| `wc` | 4,096 / 16 / 5,120 | 3,072 / 16 / 3,584 | 1,436 | 3,072 / 48 / 3,584 |

The stacks: what a program used at most, plus 512 bytes for a longer
command line than the sessions had (the arguments are on the stack), plus
a quarter, rounded up to 1 KB. That is 2 KB for everything that used 912
bytes or less (the default was 4 KB), 3 KB for `wc` and `df`, and 4 KB
for `tr`. Left as they were: what was not exercised enough to cut: `cp -r`,
`vi`, `kill`, `keypress`, the test programs `ptest` and `notetest`.
`exportfs` got 3 KB although it used 536, because it is a server that
stays. `grep` had 8 KB and used 7,196 of them, 6.1 KB of that a 4 KB read
buffer and a table of 256 file names on its stack; since the second pass
it reads 1 KB at a time, leaves the names in `argv` and has 4 KB (2,076
used, which leaves its matcher, which recurses with the nesting of the
pattern, 3,000 bytes where it had 2,100).

The buffers: `cp` and `mv` copied through 4 KB (1 KB now: what one 9P
message and one tmpfs chunk hold here), `cp -r` kept 8 KB of directory
listings, `tail` 8 KB of input and 4 KB of line offsets, `cut` an 8 KB
line, `kill` a 4 KB listing of `/proc`. They are named sizes in
[`boards/<board>/progs.ad`](../boards/feather_nrf52840/progs.ad) now; the
QEMU boards and the Teensy keep the old values.

By the table, the six programs of `ls /bin | cat | cat | cat | cat | wc`
were 35.8 KB of program arena beside the shell, 21 KB after the first
pass, and are 18.9 KB.

## 7. The second pass

Static data of the shell on the Feather after each step (bytes), from
32,912:

| Step | `.data`+`.bss` after it | Saved |
|--|--:|--:|
| **Line buffers.** 34 scratch buffers (the text a value is rendered into, the operands and results of the string methods, slices, f-strings, the path a command is looked up at, glob and tab-completion names, a service definition while it is read ...) and the lambda argument stack are taken from the top of the string arena when a command line first touches them, and dropped when the line is done | 16,784 | 16,128 |
| **Kept strings.** The environment (two tables, 2 KB for eight variables), the text of each job (128 bytes for each of eight) and the command line and description of each service are strings in the arena, as long as they are, which the collector keeps. The history path, the lexer's indentation stack and the 9P stat record are line buffers | 11,904 | 4,880 |
| **Constants are constants** (the build, below): 306 named constants of the shell's sources were variables in `.data` | 10,128 | 1,776 |

**A line buffer** is 1 KB (or less) of the string arena, zeroed, on an
8-byte boundary, whose address holds until the command line is done: the
string arena is the first thing in the heap and never moves. A function
that uses one asks for it first (`sb_need`; the comment "line buffers" in
[`user/hamnix/hamsh.ad`](../user/hamnix/hamsh.ad) has the rule). A command
that touches none (most commands that only start a program touch the
256-byte path buffer) leaves the shell at its idle size while the program
runs; `echo $x` takes the 1 KB render buffer for the length of the line.
In the heavy session a line took at most 2.6 KB of them.

The price is a collection after every line that took one (440 in the
heavy session on the Feather; there were 134). With the arenas at their
sizes there that is short, and the constants (below) more than pay for
it: in Renode the heavy session costs the shell 1,403 clock ticks of
processor time where it cost 1,574. On QEMU, both builds run side by
side, 7,109 and 7,074: the same to within what that can measure.

No memory for a line buffer is the error "out of memory (strings)", which
ends the statement like any other runtime error. Until the statement
ends, the buffer is the one that stayed static, zeroed: the lexer's word
buffer. Two buffers can then be the same memory and hold nonsense, but
only text: no command is started and no variable set once an error is
raised. Tables of indexes or addresses (the argument vector, pipeline
process ids) are for that reason not line buffers.

The lambda argument stack had a fault of its own in Hamnix: with all 256
slots in use it called the function with part of its arguments. That, and
no memory for the stack, is an error now.

**The build.** Adder has no constants: `VT_INT: int32 = 1` is a variable,
in RAM, read wherever it is used. Before a module is compiled, one LLVM
step (`opt -passes=internalize,globalopt`; the `Makefile` says how the
names that must stay visible are found) makes every global that nothing
outside the module refers to local to it, and globalopt then sees which
are never written: they become numbers in the code, tables that are only
read go to flash, and what nothing uses is dropped. Functions keep their
names on purpose: a local function with one caller is always inlined and
its frame becomes part of the caller's, and every stack size in the board
files is a measurement of the code as it is laid out (with functions
local too, the kernel's exec path ran off its 2.5 KB stack). This is for
every program and for the kernel:

| Feather | before | after |
|--|--:|--:|
| the kernel's `.data` (initial values, also 3 KB of flash) | 3,112 | 80 |
| the kernel's code and constants | 184,920 | 171,464 |
| the shell's code (with the line buffers, which cost 3.9 KB of it) | 180,396 | 160,722 |
| `/bin`, 39 programs | 289,464 | 272,496 |
| the image's end, and what is left below 0xAD000 | 0xA76E0, 22,816 | 0xA28C0, 42,816 |

**The other programs.** `hmicro_heap(bytes)` in the run-time
(`user/rt/rt.ad`) makes the program's heap at least that long, with
`hmicro_brk`; a program that uses it has `GROW_<name>` in the build, which
says how large its block may become (`board.mk`: 32 KB for `sort` and
`vi` on the Feather, the room below the shell).

* `sort` read at most 4 KB and sorted at most 48 lines of at most 256
  bytes (static tables of 16.8 KB), and cut off what did not fit without
  a word. It reads its whole input into the heap and sorts a table of
  where each line is: 3.5 KB and its input. No memory is "sort: out of
  memory", status 2.
* `vi` held 200 lines of 80 bytes whatever it edited (18 KB): the lines
  are in the heap, which grows as lines are added. No memory for another
  line is what a full buffer was.
* `ls` had 4 KB for a listing, `cp` eight listings of 512 bytes for the
  levels of `cp -r`, `exportfs` 128 bytes of path for each of 16 fids:
  each takes what the directory, the depth or the fids in use need.
* `grep`: its stack, above.

**The kernel.** A slot of the thread table was 928 bytes, 512 of them its
`/fd` names, descriptors, working directory and error string: 8 KB for
the 16 slots of the Feather, used or not. Those are a block of the kernel
heap now, taken when a slot is claimed and given back when it is released
(`ProcExt`, `kernel/sched/core.ad`). The FAT driver's two sector buffers
and its long-name buffers (1.9 KB) are taken when a volume is mounted: a
board without a card does not hold them. With the constants, the kernel's
static data went from 43,936 to 30,568 bytes, and the kernel heap, which
is what is left of the 96 KB below the program arena, from 57,488 to
67,456 bytes.

## 8. Limits, and what is not tested

* Emulators only. The real Feather has run none of this, neither the first
  pass nor the second.
* The second pass changed how every image is built (the LLVM step of
  section 7) and where a thread's file state lies. The test suites pass
  except for timing checks of the 9P-over-serial test in Renode, which
  failed in the same way for the tree before this pass on the same busy
  host; the kernel's largest stack in the Feather session is 1,752 bytes
  of 2,560 (1,768 before), the shell's 5,724 of 8,192.
* A line buffer is found by rule, not by the compiler. The rule is now
  checked from the source for every path (`tests/shell/check_linebuf.py`,
  section 9), and a missed request would spoil one line's text instead of
  faulting.
* More background jobs start than before (ten `sleep 3 &` of fourteen
  where eight did): the thread table (16) is what ends it. The next line
  starts programs again (section 9).
* `arenas gc` in the middle of a line leaves the strings where they are
  while a line buffer is in use (it counts as `gcstrskip`).
* `sort`, `vi`, `ls`, `cp -r` and `exportfs` were tested with small inputs
  and with the sessions' directories. Out of memory in each was read, not
  run, except for `sort` (`tests/nrf52/renode_shellmem.sh`: 300 lines are
  sorted, 9,000 are refused).
* Another thread's `ProcExt` is looked at in one place (is this file open
  anywhere?), with interrupts off. A stale pointer to a released slot
  would now find a null pointer where it found old data.
* The numbers are from the sessions named in section 2. A script that
  builds long strings, or a program fed input the sessions did not have,
  can need more; the margins are stated above so that they can be argued
  with.
* The stack check (`SH_STACK_RESERVE`) went with the shell's own
  evaluator on 2026-12-05 (the language engine's calls do not use the
  native stack), and until 2026-12-24 nothing looked at the stack at all:
  input nested 100 brackets deep, or lists nested 3,000 deep and compared,
  ran off it and ended the shell. Since then the engine's parser, compiler
  and comparisons ask the shell before going deeper (`pyport_stack_low`:
  fewer than `SH_STACK_RESERVE` bytes left) and refuse with `SyntaxError:
  nested too deeply` or `RecursionError` (`tests/shell/diff/hamsh.ses`).
* A collection needs memory for its tables. The block now always holds
  that room (section 9), so a collection is never skipped for lack of it.
* A program placed behind the shell (a background job, a service) stops
  the shell's block from growing past it. Programs are placed below the
  shell or at the far end of the arena for that reason. Since 2026-12-14
  this no longer ends the shell's memory: section 12.
* The Teensy 4.1 and the QEMU boards use the same code with larger start
  sizes and limits (`boards/*/shell.ad`); they were not measured
  separately. The Teensy has never run at all.

## 9. The same as 0.8: how it is checked, and what it cost

After the two passes the question was no longer how small the shell is but
whether anything was lost on the way. The rule set for this pass: **where
smaller costs function, the memory is given back.** Version 0.8 (commit
`8833fee`, the shell with fixed tables) is the reference. All of this ran
in emulators only.

### The method

`tests/shell/diff/` (its `README.md` has the details) types sessions at the
shell one command at a time and records what every command printed and the
status it left. Two systems are then compared command by command:

| session | commands | what |
|--|--:|--|
| `lang.ses` | 312 | the language: arithmetic, every string and list function, dictionaries, sets, functions, defaults, recursion to and past the limit, lambdas, loops, `try`, 20 kinds of error |
| `shell.ses` | 258 | quoting, `${x:-y}`, `$( )`, globbing, redirections of every kind, pipelines of eight, the 41 built-in commands, `source` and `hamsh FILE` with multi-line scripts and errors, typed blocks, jobs, Ctrl-C, `read`, history, every editing key, reverse search, completion, `newshell`, a second shell |
| `tools.ses` | 331 | the 39 programs with their options, on ordinary and odd input; `vi` on a 260-line file; `cp -r`; the `ptest` cases; `notetest` |
| `sys.ses` | 218 | `/proc`, `/dev`, `bind` with every flag, `ns`, `ns clean`, a namespace replayed, 9P (twelve files over one mount, two users at once, a second mount), services, notes and `ctl`, forty files, 300-byte lines |

* **`make test` part 12** types the four sessions at the QEMU image and
  compares with what 0.8 printed on the same machine (recorded in
  `expected/`): **1,104 of 1,119 commands are answered exactly as 0.8
  answered them**; the other 15 are the intended differences below. A
  new difference fails the test.
* **On the Feather image** (Renode; by hand, `emu.sh feather`) the same
  sessions were run on 0.8's image and on this one, and this one was also
  compared with 0.8 *on QEMU*, where 0.8 had tables sixteen times larger:
  * `lang.ses`: all 312 commands as 0.8 on QEMU. 0.8's own Feather image
    differs in 12: it runs out of its 256 values and 16 functions.
  * `shell.ses`, `tools.ses`, `sys.ses`: against 0.8's Feather image 81
    commands differ, nearly all because 0.8 could not start the program
    (`OUT OF MEMORY loading /bin/ptest`, `/bin/vi`, `/bin/tail`, a second
    `hamsh`: its shell held 112 KB) and this tree can. Against 0.8 on
    QEMU 40 differ beyond the intended ones; each was read: the Feather
    has other programs in `/bin` (39, not 42) and other process numbers,
    its 16 process slots end a pipeline of eight where QEMU's 64 do not
    (0.8's Feather image ends it one program earlier), and its `/` holds
    32 files. No command was found that 0.8 answers and this tree does
    not.

### Intended differences (all of them)

| command | 0.8 | now | why |
|--|--|--|--|
| `cd -` | printed the directory it left | prints the one it enters | 0.8 printed from `$OLDPWD`'s own buffer after overwriting it |
| `arenas`, `arenas gc` | sizes of fixed tables | also `heap= peak= grows= nomem=` | the tables are a heap now |
| `seq 1 3000 \| tail -3` | 510 511 512 | 2998 2999 3000 | Hamnix's `tail` kept the first 8,192 bytes and 512 lines of its input and printed the end of *that*; it now keeps the end of its input |
| `tail +2`, `cut -f 3-` (which the shell passes as `3` and `-`) | the stray word was ignored, or refused | it is the file to read; a lone `-` is standard input | file arguments (flash-storage merge) |
| `help` | 18 lines | 20 | flash storage, new firmware |
| `sort` of lines longer than 256 bytes | cut at 256, silently | whole | `sort` reads into a heap now |
| `cmd < missing`, `cmd < /proc/version`, `cmd > /no/dir/f` | ran on the console (not in the compared sessions: 0.8 hangs) | an error before the program starts; `/proc` files are read | see below |
| `ls /dev` | | `flash`, `flashctl` too | flash storage |

Found on the way and not differences (0.8 does the same): keys typed while
a shell starts are thrown away; `read` wants a line feed; there is no `history`
command; `jobs` cannot be piped; a 1,023-byte limit on what one string
operation builds.

### What the comparison found, and what was done

| found | fix | cost |
|--|--|--|
| A line typed straight after a burst of more background jobs than fit (fourteen `sleep 3 &` on the Feather) could not start a program: ended jobs kept their process slots until a prompt collected them, and a job started while the job table was full was never collected at all (it stayed `ended` in `ps`) | ended jobs are collected before a program is started, on every path (`spawn_resolved`, `sh_rfork`), and jobs outside the table are remembered and collected too. Seen and confirmed on the real Feather | none |
| `cmd < FILE` ran `cmd` on the console when FILE could not be opened, or was a `/proc` file: it read the keyboard until Ctrl-C. `cmd > /no/dir/f` printed to the screen. 0.8 did the same | a `/proc` file can be read through `<`; every redirection is opened before the program is started, and one that cannot be is an error (`hamsh: cannot open F for reading: ...`), status 1, the program not started; the same in `$( )`, pipelines and background jobs (`tests/shell/diff/redirect.ses`) | none |
| **A shell that could not grow could not collect garbage either** (the collector borrowed its tables by growing the block): after one line that ran out of memory every later line failed, `kill` and `rm` too, until another process gave memory back. 0.8 had the tables as static arrays | the block is always kept as much longer than the arenas as a collection of them needs (`_shm_gc_room`) | 2.8 KB at the prompt |
| `ls` needed 512 bytes from the kernel before it listed anything, and said `listdir failed` without them | the first 512 bytes are part of `ls`; a listing cut short says "out of memory" | 512 bytes while `ls` runs |
| `tail` on the Feather kept 2,048 bytes and 128 lines (0.8: 8,192 and 512) and printed the wrong lines beyond, silently | a window on the end of the input, 2 KB in the program, grown up to 16 KB only when the lines asked for need it | none (its block is 3.5 KB) |
| `cut` on the Feather clipped lines at 1,024 bytes (0.8: 8,192) | 1 KB in the program, grown to 8 KB for a longer line | none for short lines |
| `cp -r` on the Feather listed 512 bytes of names per directory (0.8: 1,024) | 1,024 again | 512 bytes per level while it runs |
| a use of a line buffer without a request would have been a fault at address 0 | `tests/shell/check_linebuf.py` proves the rule from the source (68 functions, 297 uses, every path); the locals start as the emergency buffer | none |

So the shell at its prompt on the Feather is **28 KB**, not 24: the room
for the collector crosses a 4 KB step of the block. The rest of that step
went into larger starting arenas (1,536 bytes of strings, 64 nodes, 32
tokens), which is what the shell has to work with when the system has no
memory at all.

| | 0.8 | first pass | second pass | now |
|--|--:|--:|--:|--:|
| the shell's block at an idle prompt | 112 KB | 48 KB | 24 KB | **28 KB** |
| `MemFree` at the first prompt | 77 kB | 144 kB | 176 kB | 172 kB |

### Limits: none is lower

`gen_limits.py` writes a session for each of 30 limits and tries it at a
ladder of sizes; the table is the largest size that worked. On the QEMU
board `make test` checks every limit against what 0.8 managed there
(`expected/limits.min`). On the Feather images (Renode):

| limit | 0.8 on the Feather | now | |
|--|--:|--:|--|
| characters in one typed line | 510 | 510 |  |
| words of one command (a program) | 62 | 62 |  |
| variables | 250 | 1000+ |  |
| functions (def) | 16 | 16 |  |
| elements of one list | 50 | 1000 |  |
| elements a comprehension builds | 50 | 500 |  |
| entries of one dictionary | 50 | 500 |  |
| bytes of one string | 1000 | 1000 |  |
| turns of a loop on one line | 50 | 1000 |  |
| blocks inside blocks | 10 | 10 |  |
| brackets inside brackets | 8 | 8 |  |
| a function calling itself | 4 | 11 |  |
| programs in one pipeline | 8 | 8 |  |
| background jobs at once | 4 | 7 |  |
| aliases | 32 | 32 |  |
| exported variables (beside the ones the shell starts with) | 32 | 32+ |  |
| bytes of one exported value | 400 | 400+ |  |
| lines back that the Up key reaches | 36 | 36 |  |
| lines of a sourced script (12 bytes each) | 20 | 100 |  |
| statements of one function (in a sourced script) | 10 | 100 |  |
| names one pattern expands to | 10 | 10 |  |
| bytes of a path | 240 | 240 |  |
| bytes $( ) takes from a program | 292 | 23893+ |  |
| terms of one expression | 60 | 120 |  |
| lines `tail -N` gives back (of N + 50) | 200 | 1000+ |  |
| lines of input before a correct `tail -3` | 200 | 10000+ |  |
| bytes of a line `cut` handles whole | 7393 | 7393 |  |
| lines `sort` sorts | 48 | 1000 |  |
| lines through sort | uniq -c | wc | 48 | 2000+ |  |

(`+`: the largest size tried worked. Where both columns agree the limit
is one of the kernel, of the board's settings or of the language, not of
the shell's memory: 62 words because a program's arguments are 64 slots;
16 functions; ten names from one pattern because `/` on the Feather is a
table of 32 files.)

### Memory refused on purpose

`tests/shell/oom_inject.sh` (part of `make test`): an instrumented kernel
refuses every N-th growth of any block, as if the program memory were
full; the shell has the Feather's starting arenas.

* **N = 2, 3, 5, 7, 11** over `oom.ses` (23 groups of commands: loops,
  lists, strings, functions, `$( )`, globbing, pipelines, `sort`, `ls`,
  `grep`, `cp -r`, a sourced script, the editing keys, 9P, `vi`, jobs, a
  service, a namespace): a group either says "out of memory" or prints
  exactly what it prints with nothing refused; no fault; no restarted
  shell; afterwards the variables, the function and the alias defined
  before are intact and everything works again.
* **N = 1, nothing can grow at all** over `nogrow.ses`: three rounds of
  what one needs to look around and make room (`ls`, `cat`, `ps`, `jobs`,
  `kill`, `rm`, `cd`, `echo $x`, a small loop, a small function, `cp`,
  `mv`, completion, history, `svc status`, `free`): every command answers
  as it does with memory to spare, and "out of memory" is not printed
  once. Before the fixes above this run printed nothing else.

What it does not do: refuse the kernel's own allocations (test 12b does
that), or the loading of a program.

### A long session

`tests/shell/soak.py` (in `make test`: 5 rounds on QEMU; by hand on the
Feather image): 17 jobs (the ones above, plus processes that end while
`ps` and `/proc/tasks` are being read, a killed process's `/proc/PID`
files read afterwards, 25 programs started and ended in a row) in another
order every round. Every command must print what it printed in the first
round; the shell's heap at the prompt and the kernel's free heap must not
drift. On QEMU: 5 rounds, no problems. On the
Feather image: 4 rounds (361 commands), the shell's heap 6,592 bytes after
every round, its block 28 KB, the kernel's free heap 42 kB, `MemFree`
172 kB after every round, the shell's stack 5,736 of 8,192 bytes at most.

### What is still not reached

* Real hardware.
* `hamui`, `pygame`, `import`, `setuid`, `init`, `telinit`: typed, and
  they answer as in 0.8, but what they would do on a system that has them
  is not there to test.
* `newshell` beyond starting and leaving it (there is one user).
* Mount expressions as values, and service definitions with every key:
  the checker proves their line buffers, the sessions run the common keys.
* `exportfs` with all 16 fids in use, `cp -r` eight levels deep.
* Out of memory inside `vi` and `exportfs`: reached only when the every
  N-th refusal happens to fall there.
* A kernel test of its own for a thread slot released and claimed again
  while another thread looks at it: the soak does it from the prompt.

## 10. On the real Feather, 2026-11-28

The image of this commit's tree (identical, byte for byte, to the one the
suites built) was installed on a real Feather nRF52840 Express over the
console cable with `tools/hmflash.py` and tried by hand:

* `ps`: `hamsh` 28 KB; `/proc/meminfo`: `MemFree` 166 kB of 225 (version
  0.8 on the same board: the shell 112 KB);
* a script with a function written with indentation and one written with
  braces, the blue LED switched through `/dev/gpio/blue`;
* two bursts of fourteen `sleep 2 &`: the line typed next starts programs
  (`ls /bin | wc ; wc < /proc/version`), and `ps` shows no ended process
  left over (both were faults found on the board with the first image of
  this pass, and fixed);
* `cat < /proc/version`, `wc < /proc/meminfo`, `wc < /n/flash/hello`,
  `cat < /dev/gpio/button`: answered (the first two hung on the keyboard
  before the fix); `cat < /nope`: an error, status 127, `cat` not started.

Not tried on the board: the limits table, out of memory, the soak, `vi`,
`sort` of a large input, 9P with this image.

## 11. Loops and scripts: collected while they run (2026-12-01)

A loop's turns and a script's lines are one command line to the collector
of section 5, which runs when the line is done. Everything a turn made
stayed in the arenas until then: `for i in range(150) { echo ... > f ;
... }` took about 170 bytes of strings and values a turn, and a script run
by `hamsh FILE` or `source` kept all its lines made. On the Feather, a
second shell running such a loop of 150 turns in the background (the
CardKB/bus test of `renode_robot.sh` at first) ended with
`hamsh: runtime error: out of memory (strings)`.

**It was not a regression.** Version 0.8 had the same growth (its
`arenas` show it on QEMU: 4 values and 41 bytes a turn, reclaimed only at
the next line) and fixed tables: on the Feather its second shell does not
start at all (`exec: OUT OF MEMORY (ENOMEM) loading /bin/hamsh`), and the
same loop of 150 turns in the foreground ends with `value arena exhausted
(VAL_MAX=256 live cells)`. The smaller shell got further (the arenas grow)
and ran out later.

**Now** the collector also runs inside a line, at the end of every turn of
a loop (`for`, `while`) and of every statement of a block (a script's
lines, a function's body), when 2,048 bytes or more were made since it last
looked there (`gc_point` in `hamsh.ad`). Such a collection has floors: what
was made before the loop or block began is taken as live and stays where
it is, because the evaluator frames waiting further up (a function call
half evaluated, a list being built, the script's text) hold its numbers
and addresses; only what was made since is marked from the roots and
moved down. At that point every frame that made something since the
floor has returned, so whatever is not reachable is garbage. Line
buffers taken since the floor are given up with it (section 7).
`for i in range(...)` also counts instead of making the list of numbers
first (it was a value and an element a number: `range(5000)` was more
values than the shell may have).

| | before | now |
|--|--:|--:|
| `t = 0 ; for i in range(3000) { t = t + i ; s = "n$i" }`, values in use at its end (QEMU) | 9,005 | 37 |
| the same, string bytes | 24,331 | 1,529 |
| `while` of 2,000 turns making a list each | 12,008 values | 8 |
| on the Feather: a background shell, 300 turns of three programs, while the foreground one loops 3,000 times | out of memory at about 150 | runs; 8 values at its end |
| `for i in range(20000)` | too many values | runs |

The cost: 1,480 bytes of code in the Feather image (20,648 bytes were
left below the 0xAD000 limit, 19,168 now), 48 bytes of the shell's static
data, 24 bytes of stack for each block and loop being run (the deepest
the shell's stack went in `renode_shellmem.sh`, the recursion test: 6,108
bytes of 8,192, 5,532 before). The shell at its first prompt is the same
block of 28 KB (`ps`), its heap the same 7,352 bytes.

Tested by `tests/shell/loops.sh` (part 12 of `make test`, and on the
Feather image in Renode in `make test-nrf52`): loops of thousands of turns
in the foreground while a background shell runs one of 300 turns with
three programs a turn, a list that grows in a loop (what is live stays),
`$( )` in a loop, a sourced script; `arenas` after each shows a few dozen
values, and at the end the arenas hold what they held at the start.

Not changed: a script is still parsed whole before it runs, so its
syntax nodes are memory for as long as it runs (about 37 bytes a node, a
few nodes a line). A comprehension (`[f(x) for x in xs]`) is an
expression and is not collected inside.

## 12. When the block cannot grow: the arrays in a piece (2026-12-14)

On 2026-12-12 a shell on the Teensy was put in the 128 KB in front of
netd: its first `brk` failed and it ended with "hamsh: out of memory",
with 24 MB free. Better placement fixed that case
([`handbook.md`](handbook.md) 5.3); what remained was the rule behind it,
that a shell whose block cannot grow where it lies has no more memory.

Now the heap of section 5 has two forms:

```
in the block:   | stack | .data .bss | strings | nodes ... tokens, python | room |
with a piece:   | stack | .data .bss | strings |          a piece: | nodes ... tokens, python | room |
```

`_shm_layout` first tries the block, as before. When `hmicro_brk` refuses
(the memory behind the block is taken, or the block's address does not
suit a larger block), every array but the strings goes to a **piece**: a
block of the program arena of the shell's own, under its own MPU region
(`hmicro_piece`, system call 533; [`handbook.md`](handbook.md) 5.3a and
5.3c). The strings stay in the block, because they are reached by address
and must not move, and have all of it; the other arrays are reached by
index, so the move is one copy and `_shm_bind`. The piece grows where it
lies when it can and is moved by the kernel when it cannot (the arrays'
addresses follow); the collector's tables are borrowed above the arrays in
the piece, which then grows only where it lies. At the top of a command
line (`shm_trim`) the arrays come back into the block when the block can
be made to hold them, and the piece is given back.

The Python engine's region (the last array) is not moved for its own
sake: when it needs more than the block can give, it goes to the second
segment as before, and the other arrays stay in the block. Once the arrays
are in a piece it grows there with them; on a core with one piece a
process (QEMU's Cortex-M4F board) that is also what happens when no
second segment can be had.

What it costs: one failed `brk` at each command line while the shell is in
a piece (the try to come home), a copy of the arrays at each move (some
tens of kilobytes at a prompt), and on the Teensy arrays that may lie in
PSRAM, where a miss of the data cache costs ten times OCRAM's: a piece of
up to 256 KB goes to on-chip RAM first. "hamsh: out of memory" now means
what it says: no gap of the arena holds the arrays.

`sort`, `vi`, `ls`, `cp -r`, `tail`, `cut` and `exportfs` (section 6) keep
their one growing array (`hmicro_heap`); when the block cannot grow, the
array moves to a piece of its own and `hmicro_heap` returns the new
address. `ls`, `tail` and `cut` copied "the old buffer" when the address
changed; they now copy only out of their first, static buffer (the heap
brings its contents along), and `cp -r` takes its level's address again
after the level below has returned.

Tested in `tests/shell/oom_inject.sh`: with `brkfail-wall` the
instrumented kernel lets no block grow and gives pieces, and the session
of `tests/shell/diff/oom.ses` (23 groups: loops, comprehensions, lists,
dictionaries, strings, functions, pipelines, `sort`, `vi`, sourced
scripts, the Python engine) must answer exactly as with room to grow,
with no "out of memory" anywhere. And in the image with the Teensy's
memory and no PSRAM (`tests/imxrt/t41mem.sh`) the arena of 2026-12-12 is
made again with real processes: 128 KB free at +512 KB of the 704 KB, a
process right behind them. A second shell is put there, as every shell
was before 2026-12-12, runs a script of 402 lines and prints its sum,
with `hamsh (piece)` in `/proc/blocks` (a 128 KB piece at +256 KB).
Emulators only.

The shell's tries to grow its block are `hmicro_brk_try`: a refusal the
shell answers with a piece is not counted in `/proc/meminfo`'s
`ProgArenaFailed`.
