<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# The shell's memory

`hamsh` is the largest thing in RAM on a small board. This page says how
much it takes, where the numbers come from, what was cut after version
0.8 and what each cut bought, how its memory grows and shrinks now, and
what happens when there is none. The last part is the same for the other
programs in `/bin`.

**Everything here was measured in emulators** (QEMU's Cortex-M7 machine,
and the unchanged Feather image in Renode). None of it has been on the
real Feather yet.

## 1. Before and after, on the Feather nRF52840

| | Version 0.8 | Now |
|--|--:|--:|
| the shell's code (in flash, costs no RAM) | 167,560 | 176,524 |
| its static data (`.data` + `.bss`) | 104,608 | 32,912 |
| its heap at an idle prompt | none | 7,512 |
| its stack | 8,192 | 8,192 |
| **its block of RAM at an idle prompt** | **114,688 (112 KB)** | **49,152 (48 KB)** |
| `MemFree` at the first prompt (`cat /proc/meminfo`) | 77 kB | 144 kB |
| program arena free / largest free piece | 43 / 27 kB | 109 / 80 kB |
| one line may use (values) | 256 cells, then an error | what is free: 510 cells in the heavy session |
| a script (`source FILE`, `hamsh FILE`) | 1 KB at most | as long as memory allows |
| a function calling itself | 1,400 bytes of stack a level: the fifth ran off the 8 KB (the shell ends with a fault) | 360 bytes a level: 12 levels, then an error |
| a second shell beside the first | did not fit | fits |
| `cp` with `exportfs` running and `/srv/pc` mounted | ENOMEM (also on the real board) | runs |

The block is 48 KB and not 48.6 because the kernel gives memory in eighths
of an MPU region (8 KB steps here): stack, data and the initial heap were
chosen to fit six of them. While a command runs the block grows by more
steps and shrinks again afterwards. In the heavy session of section 2 the
heap peaks at 30 KB (a block of 80 KB for that moment: above 64 KB the
steps are 16 KB) and is 15 KB at the end, with eight functions and 33
variables defined (a block of 56 KB).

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
  service, 9P. (The shell has no here-documents.)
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
because the collector runs between command lines, never inside one:
`for i in range(100) { t = t + i * 2 }` needs 402 value cells. With 256
it ended in "value arena exhausted". On QEMU, where nothing was in the
way, a recursive `fib(14)` took 2,091 cells in one line.

The start sizes are a little above what an ordinary command line needs
(the test sessions' "most one line added": 42 nodes, 69 values, 287 bytes
of strings), so that typing commands does not grow anything; they also
make the block exactly 48 KB. The limits only stop a runaway script; what
the system has free decides first.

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
* **Giving back**: at the top of a command line, when an arena has grown
  or is three quarters full, the collector runs; then every arena is cut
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
the stack went in the Renode sessions, arguments included):

| Program | 0.8: stack / data / block | Stack used | Now: stack / data / block |
|--|--:|--:|--:|
| `cat` | 4,096 / 144 / 5,120 | 504 | 2,048 / 144 / 2,560 |
| `cp` | 4,096 / 12,848 / 20,480 | 416 | 4,096 / 5,680 / 10,240 |
| `cut` | 4,096 / 10,384 / 16,384 | 856 | 2,048 / 3,216 / 6,144 |
| `date` | 4,096 / 16 / 5,120 | 432 | 2,048 / 16 / 2,560 |
| `df` | 4,096 / 16 / 5,120 | 1,296 | 3,072 / 16 / 3,584 |
| `echo` | 4,096 / 16 / 5,120 | not run | 2,048 / 16 / 2,560 |
| `exportfs` | 4,096 / 6,256 / 12,288 | 536 | 3,072 / 6,256 / 10,240 |
| `free` | 4,096 / 16 / 5,120 | 904 | 2,048 / 16 / 2,560 |
| `grep` | 8,192 / 6,736 / 16,384 | 7,196 | 8,192 / 6,736 / 16,384 |
| `halt` | 4,096 / 16 / 5,120 | not run | 2,048 / 16 / 2,560 |
| `hamsh` | 8,192 / 104,608 / 114,688 | 5,676 | 8,192 / 32,912 / 49,152 |
| `head` | 4,096 / 16 / 5,120 | 520 | 2,048 / 16 / 2,560 |
| `hello` | 4,096 / 16 / 5,120 | 912 | 2,048 / 16 / 2,560 |
| `help` | 4,096 / 16 / 5,120 | 240 | 2,048 / 16 / 2,560 |
| `idlestat` | 4,096 / 1,040 / 6,144 | 400 | 2,048 / 1,040 / 3,584 |
| `keypress` | 4,096 / 272 / 5,120 | not run | 4,096 / 272 / 5,120 |
| `kill` | 4,096 / 4,752 / 10,240 | not run | 4,096 / 1,696 / 6,144 |
| `ls` | 4,096 / 4,704 / 10,240 | 648 | 2,048 / 4,704 / 7,168 |
| `mkdir` | 4,096 / 16 / 5,120 | 312 | 2,048 / 16 / 2,560 |
| `mv` | 4,096 / 4,112 / 10,240 | 320 | 2,048 / 1,040 / 3,584 |
| `notetest` | 4,096 / 1,184 / 6,144 | 4,016 | 4,096 / 1,184 / 6,144 |
| `od` | 4,096 / 16 / 5,120 | 528 | 2,048 / 16 / 2,560 |
| `ps` | 4,096 / 16 / 5,120 | 416 | 2,048 / 16 / 2,560 |
| `ptest` | 4,096 / 18,640 / 24,576 | 380 | 4,096 / 18,640 / 24,576 |
| `rm` | 4,096 / 16 / 5,120 | 344 | 2,048 / 16 / 2,560 |
| `seq` | 4,096 / 16 / 5,120 | 352 | 2,048 / 16 / 2,560 |
| `setdate` | 4,096 / 16 / 5,120 | 264 | 2,048 / 16 / 2,560 |
| `sleep` | 4,096 / 16 / 5,120 | 312 | 2,048 / 16 / 2,560 |
| `sort` | 4,096 / 16,864 / 24,576 | 608 | 2,048 / 16,864 / 20,480 |
| `suspend` | 4,096 / 1,040 / 6,144 | 336 | 2,048 / 1,040 / 3,584 |
| `tail` | 4,096 / 12,320 / 20,480 | 280 | 2,048 / 3,104 / 6,144 |
| `tee` | 4,096 / 16 / 5,120 | 520 | 2,048 / 16 / 2,560 |
| `touch` | 4,096 / 16 / 5,120 | 264 | 2,048 / 16 / 2,560 |
| `tr` | 4,096 / 3,408 / 8,192 | 2,400 | 4,096 / 3,408 / 8,192 |
| `uniq` | 4,096 / 2,112 / 7,168 | 584 | 2,048 / 2,112 / 5,120 |
| `vi` | 4,096 / 18,160 / 24,576 | 1,352 | 4,096 / 18,160 / 24,576 |
| `wc` | 4,096 / 16 / 5,120 | 1,440 | 3,072 / 16 / 3,584 |

The stacks: what a program used at most, plus 512 bytes for a longer
command line than the sessions had (the arguments are on the stack), plus
a quarter, rounded up to 1 KB. That is 2 KB for everything that used 912
bytes or less (the default was 4 KB), 3 KB for `wc` and `df`, and 4 KB
for `tr`. Left as they were: `grep` (7,196 of 8,192: its matcher recurses;
this one is tight), and what was not exercised enough to cut: `cp -r`,
`vi`, `kill`, `keypress`, the test programs `ptest` and `notetest`.
`exportfs` got 3 KB although it used 536, because it is a server that
stays, and its block is the same 10 KB with 2 or 3.

The buffers: `cp` and `mv` copied through 4 KB (1 KB now: what one 9P
message and one tmpfs chunk hold here), `cp -r` kept 8 KB of directory
listings, `tail` 8 KB of input and 4 KB of line offsets, `cut` an 8 KB
line, `kill` a 4 KB listing of `/proc`. They are named sizes in
[`boards/<board>/progs.ad`](../boards/feather_nrf52840/progs.ad) now; the
QEMU boards and the Teensy keep the old values.

By the table, the six programs of `ls /bin | cat | cat | cat | cat | wc`
were 35.8 KB of program arena beside the shell and are 21 KB.

## 7. Limits, and what is not tested

* Emulators only. The real Feather has run none of this.
* The numbers are from the sessions named in section 2. A script that
  builds long strings, or a program fed input the sessions did not have,
  can need more; the margins are stated above so that they can be argued
  with.
* The stack check (`SH_STACK_RESERVE`) is not reached by any test since a
  recursion level became 360 bytes: the count of twelve levels comes
  first on every board. It was reached, and refused cleanly, when a level
  still cost 1,400 bytes.
* A collection needs memory for its tables (about a third of the arenas'
  size). When the block cannot grow for them the collection is skipped;
  a shell that is out of memory with a background program lying behind
  its block can then only shrink when that program ends.
* A program placed behind the shell (a background job, a service) stops
  the shell's block from growing past it. Programs are placed below the
  shell or at the far end of the arena for that reason, but a full arena
  is a full arena.
* The Teensy 4.1 and the QEMU boards use the same code with larger start
  sizes and limits (`boards/*/shell.ad`); they were not measured
  separately. The Teensy has never run at all.
