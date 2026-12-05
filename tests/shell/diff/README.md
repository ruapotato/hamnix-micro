<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# The shell and the programs answer as version 0.8 did

Version 0.8 (commit `8833fee`) is the last one whose shell had tables of a
fixed size: 112 KB of RAM on the Feather, and nothing in it depended on
there being memory to grow into. Everything after it was made smaller.
These tests are how "smaller, and nothing lost" is checked and kept.

| file | what |
|--|--|
| `drive.py` | types a session at the shell, one command at a time; after each it types `echo QQQ-K $status`, so every command's output and status is a block of the transcript |
| `emu.sh` | the same in an emulator of your choice: `emu.sh qemu\|qemu-m4\|feather ELF SESSION OUT` |
| `lang.ses` | the language: numbers, strings and their methods, lists, dictionaries, sets, functions, recursion to the limit, lambdas, loops, errors (312 commands) |
| `shell.ses` | the shell: quoting, expansion, globbing, redirection, pipelines, the built-in commands, scripts (`source`, `hamsh FILE`, typed blocks), jobs, Ctrl-C, history, every editing key, reverse search, completion, `newshell`, a second shell |
| `tools.ses` | every program in `/bin` with its options, on ordinary and odd input; `vi` on a 260-line file; `cp -r`; every `ptest` case |
| `sys.ses` | `/proc`, `/dev`, namespaces (`bind`, `ns`, `ns clean`, replaying a namespace), 9P with twelve files open over one mount and two users at once, services, notes and `ctl`, forty files, 300-byte lines |
| `hamsh.ses` | hamsh as one language (2026-12-04): commands as values, the line dispatch, braces and indented blocks, command arguments as words (`tr 0-9 a-j`), `V=x cmd`, namespace templates, Ctrl-C in a loop at the prompt, in a loop of commands and in a script. `expected/hamsh.ref` is this tree's answer |
| `expected/NAME.ref` | what 0.8 printed for each (QEMU, Cortex-M7 board) |
| `intended/NAME.txt` | the commands this tree answers differently **on purpose**, each with the reason and with what it prints now |
| `compare.py` | compares a transcript with `expected/`, block by block; anything that differs and is not in `intended/` (or differs from what is recorded there) fails; an entry in `intended/` that no longer differs fails too |
| `gen_limits.py`, `limits_table.py` | 25 limits (words of a command, variables, functions, list length, nesting, recursion, pipeline length, jobs, aliases, history ...), each tried at a ladder of sizes; `expected/limits.min` is the largest size 0.8 managed on the QEMU board |
| `oom.ses`, `nogrow.ses`, `oom_check.py` | memory refused on purpose (`../oom_inject.sh`) |
| `redirect.ses` | redirections from and to tmpfs, `/proc`, `/dev`, `/bin`, a 9P mount, and ones that cannot be opened. `expected/redirect.ref` is **this tree's** answer, copied from `build/shelldiff/redirect.out` after reading it: 0.8 hangs on these lines |
| `run.sh` | `check`, `limits`, `record` |

`make test` runs `run.sh check`, `run.sh limits` and `../oom_inject.sh`
(part 12). Nothing of 0.8 is needed for that.

## What is normalised

Only what a session marks itself: `!mask` before a command replaces every
number in its output by `N` and squeezes blanks (process numbers, sizes,
addresses, times: `ps`, `free`, `/proc/meminfo`, fault reports); `!nout`
leaves the output out and keeps the status. One state is normalised under `!mask`:
the reaper thread's `ready` is shown as `wait`. It runs below every
process, and every process's end (to give its kernel stack back) and a
one-second timer wake it; whether it has had its turn by the time `ps`
looks depends on how fast the next line was typed, and was the "reaper
shows ready" flake of `sys.ses` and `tools.ses`. Everything else is compared
as printed, the echo of the typed line included.

## Recording `expected/` again

Only when a session file changes:

```sh
git worktree add ../fw-ref08 8833fee
(cd ../fw-ref08 && make ADDER=/path/to/adder)        # 0.8 for the QEMU board
bash tests/shell/diff/run.sh record ../fw-ref08
bash tests/shell/diff/run.sh check                   # then read every difference
python3 -I tests/shell/diff/compare.py --propose tests/shell/diff/expected/NAME.ref build/shelldiff/NAME.out
```

`--propose` prints the differing blocks in the form of `intended/NAME.txt`
with `TODO` for the reason. A difference goes into `intended/` only when
0.8's answer was a fault of 0.8 or the difference is a feature added since
(flash storage, a file argument); otherwise the tree is what gets fixed.

## On the Feather image

The same sessions and the limit sessions run on the Feather images of both
trees in Renode (`emu.sh feather`, from the top of each tree); the results
are in `docs/shell-memory.md`. They are not part of `make test-nrf52`:
each takes minutes, and 0.8's Feather image has to be built for it.

## Pitfalls found while writing the sessions (0.8 and this tree alike)

* Keys typed while a shell starts are thrown away: `!nowait hamsh ...`,
  `!sleep`, then `!unnest`.
* `read` wants a line feed, not a carriage return.
* There is no `history` command, `rm -r` or `kill -9`; `jobs` cannot be
  piped.
