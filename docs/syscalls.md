<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Hamnix Micro system calls

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status (version 0.7): emulator-tested (QEMU's Cortex-M7 and Cortex-M4
machines, Renode's nRF52840); the shell and a handful of programs have
also run on a real Feather nRF52840, which exercises the calls they
make and no others. The mechanism in context:
[`handbook.md`](handbook.md), section 7. This is the interface between unprivileged
code and the kernel: programs loaded from the file system (processes), and
the unprivileged threads that the kernel test image carries inside itself.

## How a call is made

A program calls `hmicro_syscall(nr, a0, a1, a2, a3, a4, a5)`, normally through
a wrapper: `user/rt/rt.ad` for programs (it supplies the `sys_*` names Hamnix
programs declare as `extern def`), `user/sys.ad` for threads inside the kernel
image. The stub is two instructions, `svc #0` and a return; all the work is in
the calling convention:

| Value | Where it is at the `svc` (Adder convention, every value 64 bits) |
|--|--|
| call number | `r0` (low word), `r1` (high word, ignored) |
| `a0` | `r2` (low), `r3` (high) |
| `a1` ... `a5` | the caller's stack, 8 bytes each, low word first |
| result | `r0` (low), `r1` (high) |

A C program can make the same call: declared with `uint64_t` parameters, the
C calling convention puts every value where Adder expects it
(`user/progs/crel.c`).

The processor pushes `r0`-`r3`, `r12`, `lr`, `pc` and `xPSR` onto the caller's
stack when it takes the exception, so the kernel finds the number and `a0` in
that frame and `a1`... directly above it (above the floating-point area too, if
the caller had floating-point state, and above one padding word if the stack
needed realigning). The kernel only reads as many stack arguments as the call
takes, and checks that they lie in memory the caller may read.

The call does not run inside the exception handler. The handler moves the
thread to its kernel stack, makes it privileged and returns to thread mode in
the kernel's dispatcher, so a system call is ordinary preemptible kernel code
and may block. A second, kernel-only `svc #1` returns to the caller. The
handler also keeps the caller's `r4`-`r11` in the thread structure: `rfork`
starts the child with a copy of them.

Results follow Hamnix's convention for its POSIX-shaped calls: zero or a
positive value on success, a negative Linux errno on failure, and an error
string per thread that `errstr` returns.

Pointer arguments from an unprivileged caller are checked against what the
memory protection unit lets that caller touch (`kernel/uaccess.ad`): for a
process its own memory block and nothing else; for a thread inside the kernel
image the shared arena, plus the image's code and constants for reading.
Anything else is `-EFAULT` (-14) and the kernel does not touch the memory.

## The table

Numbers are Hamnix's native numbers (`arch/x86/kernel/syscall.ad` at commit
`1c5d976a`) for every call both systems have, so a program written against
Hamnix's `sys_*` stubs keeps its meaning. Hamnix Micro-only calls start at 512.

### Files

| Nr | Wrapper | Behaviour | Compared with Hamnix |
|--|--|--|--|
| 0 | `sys_putc(c)` | one byte to the console | same |
| 2 | `sys_get_jiffies()` | 100 Hz ticks since boot | same |
| 5 | `sys_open(path)` | open for reading; a directory reads as `NAME\n` lines. Every path is looked up in the caller's namespace ([`namespaces.md`](namespaces.md)); a path that starts with `#` names a server directly (`#c/console`) | same; a union directory lists all its members (Hamnix: the first) |
| 6 | `sys_read(fd, buf, n)` | bytes read, 0 at end of file; blocks on the console and on an empty pipe | same |
| 7 | `sys_close(fd)` | | same |
| 8 | `sys_write(fd, buf, n)` | bytes written; blocks on a full pipe; `-EPIPE` (-32) when the pipe has no reader | since 2026-12-15 such a write through descriptor 1 or 2 also posts the note `sys: write on closed pipe` to the writer, which ends it with status 141 unless its note handler goes on (handbook 8.6e); Hamnix has no SIGPIPE |
| 9 | `sys_lseek(fd, off, whence)` | whence 0/1/2; `-ESPIPE` on devices and `/fd` names | same |
| 13 | `sys_open_write(path)` | create or truncate, open for writing | same |
| 16 | `sys_dup(fd)` | lowest free descriptor | same |
| 17 | `sys_dup2(old, new)` | | same |
| 19 | `sys_chdir(path)` | per process | same |
| 20 | `sys_getcwd(buf, n)` | bytes including the NUL | same |
| 21 | `sys_unlink(path)` | file or empty directory; **`-EBUSY` if the file is open or bound at an `/fd` name** | Hamnix removes an open file |
| 22 | `sys_mkdir(path)` | tmpfs, and a mounted 9P server (`Tcreate` with `DMDIR`) | same |
| 23 | `sys_read_nb(fd, buf, n)` | > 0 bytes, 0 = nothing yet, -1 = end of file | same contract |
| 260 | `sys_create(path, flags, mode)` | `mode & DMDIR` makes a directory, else create/truncate and open read-write | same |
| 261 | `sys_stat_p9(path, buf, n)` | a 9P2000 stat record; bytes written | same record layout; uid/gid are the string `hmicro`; times are seconds |
| 262 | `sys_fstat_p9(fd, buf, n)` | the same for a descriptor (the name is empty) | same |
| 263 | `sys_remove(path)` | as `unlink` | same |
| 265 | `sys_errstr(buf, n)` | copies the caller's last error string | read only; Hamnix can also install a string |
| 514 | `sys_rename(old, new)` | tmpfs only | Hamnix renames through `wstat` (266), which Hamnix Micro does not implement |
| 519 | `sys_open_mode(path, mode)` | open an existing file: mode 0 read, 1 write, 2 both, or-ed with 16 to truncate. Does not create (`exportfs` uses it). Or-ed with 128: append, as the shell's `>>`: every write goes to the end the file has at that moment, and a file that is not there is made (the shell's history file, since 2026-12-12) | Hamnix Micro only |

### Processes

| Nr | Wrapper | Behaviour | Compared with Hamnix |
|--|--|--|--|
| 1 | `sys_exit(code)` | ends the calling **process**, every thread of it (as C's `exit`); descriptors, `/fd` names and memory are released when its last thread has ended, the code waits for `waitpid` | same |
| 4 | `sys_getpid()` | the process id: the id of the process's first thread (`gettid`, 515, is the calling thread's) | same |
| 10 | `sys_execve_env(path, argv, envp)` | replaces the caller's program; returns only on failure (`-ENOENT`, `-ENOEXEC` -8, `-ENOMEM`, `-E2BIG` -7, `-EINVAL` while the process has other threads) | same; the program must be a position-independent ELF for this machine |
| 12 | `sys_waitpid(pid)`, `sys_waitpid_nb_raw(pid, flags)` | the exit code of process `pid` once it has ended, and the process is gone; `flags` bit 0: `-EAGAIN` (-11) instead of waiting; `-ECHILD` (-10) for an unknown pid; -1 for a process of another user when the caller is not the host owner (collecting takes the process from whoever started it; also `waitpid_jc`) | same |
| 24 | `sys_yield()` | give up the rest of the time slice. **After 16 empty polls in a row** (a `read_nb` that found nothing, or a `waitpid_jc` that found its process still running) **it waits instead**: until console input arrives, a pipe is written, a process ends, or 250 ms pass. A read that returns data, or any write, ends the streak | Hamnix schedules cooperatively; Hamnix Micro also preempts. The wait exists because Hamnix's shell and editor wait for a key, and the shell for its foreground job, by polling and yielding; left alone that keeps the processor awake for ever |
| 256 | `sys_rfork(flags)` | **vfork**: with `RFPROC` the child runs on the parent's memory with its own descriptors and `/fd` names, and the parent is suspended until the child calls `exec` or `exit`; a child that has not exec'ed may itself `rfork`. `RFNOWAIT` (0x100) detaches the child. **Namespace:** shared with the parent by default; `RFNAMEG` (0x008) gives the child a copy (made only when one side changes it), `RFCNAMEG` (0x080) an empty one. Without `RFPROC`, `RFNAMEG` or `RFCNAMEG` changes the caller's own namespace that way and nothing else. Other flag bits are ignored | Hamnix copies the address space (copy on write); the namespace flags are the same |
| 288, 289 | `sys_getuid()`, `sys_getgid()` | 1: there is one user, the owner | same value for Hamnix's hostowner |
| 290 | `sys_setuid(uid)` | succeeds for the current uid only | |
| 297 | `sys_setpgid(pid, pgid)` | puts a process in a group (`pgid` 0: its own); children inherit it | same |
| 270 | `sys_notify(handler)` | notes posted to this process are handed to `handler(ureg, msg)`; 0 = none. [`notes.md`](notes.md) | same number and meaning; Hamnix calls the handler without arguments |
| 271 | `sys_noted(action)` | from a note handler: 0 (`NCONT`) goes on where the process was interrupted, 1 (`NDFLT`) takes the default action (the process ends). `-EINVAL` outside a handler | same; Hamnix treats `NSAVE`/`NRSTR` as `NCONT`, here anything but 1 is `NCONT` |
| 291 | `sys_svc_publish(name, payload)` | the shell's service supervisor records one service for `/proc/svc/NAME` (payload 0: remove). [`services.md`](services.md) | same call and payload |
| 296 | `sys_svc_ctl(verb, name, cap)` | the supervisor's mailbox: verbs 1..6 leave a request, 0 takes the next one, 7 fetches its name | same |
| 298 | `sys_tcsetpgrp(pgid)` | names the group that has the console: Ctrl-C posts the note `interrupt` to every process in it (exit code 130 for one without a handler) | Hamnix posts SIGINT; also Ctrl-Z |
| 299 | `sys_waitpid_jc(pid, &status)` | never waits: `pid` when the process has ended (`status = (code & 0xFF) << 8 \| 1`, and it is gone), 0 while it runs, `-ECHILD` | no stopped or continued states |
| 308 | `nanosleep({sec, nsec})` | rounded up to scheduler ticks (1 ms) | same structure |
| 516 | `sys_sleep_ms(ms)` | | Hamnix Micro only |
| 517 | `sys_spawn(path, argv)` | a new process running `path` with the caller's descriptors, `/fd` names, directory and namespace (shared, as after `rfork(RFPROC)`); returns its id. No fork involved: the native way to start a program | Hamnix Micro only (Hamnix retired its `spawn` call in favour of `rfork` + `exec`) |
| 518 | `halt(status)` | prints `[hmicro] exit status N` and resets the machine | Hamnix Micro only |
| 520 | `sys_suspend(ms, sources)` | stops the whole system until a wake source fires: `sources` bit 0 = a byte at the console, bit 1 = after `ms` milliseconds, bit 2 = the modem rings or has a message (beside one of the first two; ignored by a board that cannot). Returns the source that fired (1, 2 or 4); `-EINVAL` when nothing could end it or the board cannot suspend. The clock is moved by the time spent. See [`power.md`](power.md) | Hamnix Micro only |
| 521 | `hmicro_brk(end)`, `hmicro_brk_try(end)` | moves the end of the caller's block of memory to the address `end` (0 asks where it is) and returns the new end, at or above `end`: a block changes size in steps of an eighth of its MPU region. It grows and shrinks in place; `-ENOMEM` when the memory behind it is taken or its address does not suit the larger region. New memory reads as zeros. A program's heap is what lies between the end of its `.bss` and this address; one that wants room to grow can say so at link time (`GROW_<name>` in the Makefile), and the loader then places it where it can; where the block cannot grow, a heap goes on in pieces (533). The second argument of the call, 1 in `hmicro_brk_try`, makes it a try: a refusal for lack of room is then not counted in `/proc/meminfo`'s `ProgArenaFailed` (the caller goes on in a piece). `-EBUSY` from the run-time's `hmicro_brk` when its allocator (`sys_mmap`) has the block's end. The shell's arenas grow this way ([`shell-memory.md`](shell-memory.md)) **Not while in use:** a call that would give memory back (a shorter block, a piece freed, shortened or moved, the segment freed or moved) answers `-EBUSY` (-16) and changes nothing while a thread of the process, or a child of rfork that still runs on its memory, has a stack there or is inside a system call with its frame or an address argument there (`kernel/proc.ad` `_mem_busy`; since 2026-12-24: until then the memory went to the arena and the waiting call wrote into it afterwards). | Hamnix Micro only |

A new program starts with every register zero that the kernel does not use
to pass something in (argc and argv in `r0`-`r3`, the static base in `r9` of
an RWPI program): the callee-saved core registers and all floating-point
registers and FPSCR, after `spawn` and after `exec`. A process never sees
floating-point values another process computed.

A process ended by Ctrl-C has exit code 130; by a note it does not catch
137 (`kill`), 130 (`interrupt`), 129 (`hangup`), 143 (`term`) or 128 (any
other text). A system call that was waiting when a note arrived for the
process's handler returns `-EINTR` (-4), error string `interrupted`.

A process ended by a fault has exit code 139 (memory access, including a stack
overflow), 135 (bus fault) or 132 (undefined instruction and other usage
faults): 128 plus the signal number a Unix shell would show. The kernel prints
one line naming the process.

### `/fd` names: pipes and redirections

Hamnix's shell does not build pipelines from `pipe` and `dup`. Every process
has sixteen names `/fd/0` ... `/fd/15`; each is bound to the console, one end
of a pipe, a file, or nothing, and a descriptor opened on `/fd/N` resolves the
name at every read and write, in the process that makes the call. So a parent
can redirect a child after the child exists. (In Hamnix the table of `/fd`
names belongs to the namespace group; in Hamnix Micro to the process.)

| Nr | Wrapper | Behaviour |
|--|--|--|
| 278 | `sys_fdbind(pid, n, kind, arg)` | bind `/fd/n` of process `pid` (0 = the caller; otherwise a child of the caller). `kind`: 0 nothing, 1 console, 2 read end of pipe `arg`, 3 write end of pipe `arg`, 4 file channel `arg`, 5 whatever `/fd/arg` is bound to (dup), 6 file channel written at its end (append), 7 device or ROM-file channel `arg`. **A process can bind only what it holds** (`-EPERM` otherwise): a pipe it created with `pipechan` or already has at one of its names; a file it opened with `openchan` or already has bound. A child of `rfork` that has not exec'ed counts as its parent. A dup (5) of a file makes both names write at the end of the file, so `> file 2>&1` keeps the two streams in order |
| 280 | `sys_pipechan()` | a new pipe (4 KiB), as a slot number for `fdbind`; it lives while a name is bound to either end |
| 281 | `sys_openchan(path, mode)` | open a file as a channel for `fdbind`: mode 0 existing, 1 create or truncate, 2 create and keep. tmpfs files, devices, (mode 0) the programs under `/bin`, and files on a mounted 9P server (the channel is then an open file on the server, counted per `/fd` name it is bound at and clunked with the last; one the opener does not bind is closed at its next `openchan` or when it ends). The caller is granted the right to bind the result (until it ends or the file is removed; the kernel remembers 32 grants and overwrites the oldest) |
| 282 | `sys_nsid()` | the caller's namespace group, counted from 1: equal for processes that share a namespace |
| 287, 324 | `sys_fdslot_kind(pid, n)`, `sys_fdslot_arg(pid, n)` | what a name is bound to |

The bindings are copied to a child with every pipe end counted, and dropped
when the process ends; that is what delivers end-of-file to a reader and
`-EPIPE` to a writer.

One rule exists only because of vfork. Hamnix's shell binds a child's standard
streams *after* `rfork` + `exec` and relies on Hamnix's cooperative scheduler
not to run the child before the parent gives up the processor. Hamnix Micro
preempts, so a child that came from `rfork` is **held after `exec`** until its
parent next yields, waits, sleeps, reads or forks again. `sys_spawn` children
are not held.

### /proc

Text files rendered by the kernel when they are opened (`fs/procfs.ad`). They
are what Hamnix's `ps`, `free`, `df` and `date` read, with Hamnix Micro's content.
`/proc/<pid>/syscall` and `/proc/<pid>/mem` are the exceptions: a stream and
a window on memory (`kernel/ktrace.ad`).

| File | Content |
|--|--|
| `/proc/version` | system and board |
| `/proc/uptime` | seconds up, seconds idle |
| `/proc/tasks` | every thread and process: id, parent, state, priority, kind, memory block, kernel and user stack used, CPU time, name. A process's other threads have the kind `thr` and their process's id as parent |
| `/proc/<pid>/threads` | the threads of the process `<pid>` (any of their ids names it): id, state, kernel and own stack used, own stack's size, CPU time; the first line is the first thread |
| `/proc/<pid>/fd` | the open descriptors of the process `<pid>`, a line each: the number, `r`, `w` or `rw`, and the kind of file (`file` in `/`, `text` a snapshot such as a directory or a `/proc` file, `dev`, `rom`, `sd`, `flash`, `9p`, `sock`, `fd` an `/fd` name, `proc`); since 2026-12-09 |
| `/proc/9p` | the kernel's 9P connections: references, requests in flight now and at most, tags, requests sent, Tflush sent, interrupted callers, msize, whether the server has gone, the `/srv` name ([`9p.md`](9p.md)) |
| `/proc/meminfo` | `MemTotal` and `MemFree` (kernel heap plus program arena), then both separately with their peaks and largest free block, what the files in `/` hold (`FileData`) and the largest one may be (`FileMax`: the board's chunks per file, or all of the kernel heap's pool in external RAM where there is one: `KernelExt`, `KernelExtFree`, `KernelExtPeak`), the reserve they may not take (`KernelReserve`), the kernel stacks, and counts of refused and failed allocations |
| `/proc/kheap` | the kernel heap by class (who asked: kernel stacks, pipes, 9P messages, file data ...): bytes on-chip now and at most, bytes in the external pool (the Teensy's PSRAM), blocks, where the class may live; then both pools' sizes, free bytes and pieces, and the counters between them (handbook 5.3b); since 2026-12-14; like `/proc/prof` not in the listing of `/proc` |
| `/proc/stacks` | the high-water mark of every stack: the handler stack (and the boot code's use of it), each thread's kernel stack, each process's own |
| `/proc/mounts` | the reading process's namespace, as Linux's is its reader's mount namespace (Plan 9's own is `/proc/<pid>/ns`): a line for each bind and mount, in the order they were made, `device mountpoint type options size free` (since 2026-12-17; until then a fixed list of the boot's file systems, without 9P mounts, `/srv` or binds). `device` is the server's name for a bind of a whole server (`tmpfs` `dev` `rom` `fd` `proc` `srv` `sd0` `flash0` `card0`), `/srv/NAME` for a 9P mount (type `9p`), and the source as the namespace has it for a bind of a part of one (`#f/home`, `#t/tmp/x`: `df` leaves those out unless `-a`); `options` is `rw` or `ro`, then `,before` or `,after` for a member of a union, `,create`. The last two are in bytes where the file system can tell, `-` where it cannot (since 2026-12-16; `df` reads it); a bind of a part has its server's. The memory file system (`/`) holds what its files' pages take and could still have what the kernel would give a file's data (the pool it takes it from, less its reserve: it shares that memory with everything else); the card's FAT volume its clusters and the free count of its FSInfo sector, counted in the FAT once when the sector does not know it; the flash's norfs or hmfs and the card's hmfs what they say. `/bin`, `/dev`, `/fd`, `/proc`, `/srv`, a 9P mount: `- -`. The file has as many lines as the namespace has entries (it is made at the open, sized from the table). Emulator only |
| `/proc/realtime` | `YYYY-MM-DDTHH:MM:SSZ <seconds since 1970>`, or `unavailable 0` until the clock has been set. **Writing** a number of seconds sets it (`/bin/setdate`) |
| `/proc/power` | idle and wake-up counters ([`power.md`](power.md)). Writing `tickless 0` or `tickless 1` switches tickless idle |
| `/proc/screen` | the text on the display's character cells, or `no display` |
| `/proc/keys` | write-only, on a board with the emulated keyboard: the text written is typed through the key matrix model |
| `/proc/<pid>/ns` | the namespace of process `<pid>` as `bind` and `mount` commands in the order they were made; `self` stands for the reader ([`namespaces.md`](namespaces.md)) |
| `/proc/<pid>/note` | write-only: a note for process `<pid>`, any text; one write is one note ([`notes.md`](notes.md)). Hamnix's shell built-in `kill PID` writes `kill` here |
| `/proc/<pid>/ctl` | write-only: `kill`, `stop` (the process does not run until) `start`; `hang`: the process's next `exec` leaves it stopped before the new program's first instruction (a tracer then writes `start`); `interrupt`: the note `interrupt`, only when the process has a note handler (else the write fails and nothing is done) |
| `/proc/<pid>/syscall` | read: one line for every system call the process's threads finish while the file is open, as strace prints them: `92 write(1, "traced", 6) = 6` (the thread, the call, its arguments: a path as its string, a read's or write's data quoted, small numbers in decimal, the rest in hex; the result). A read waits for the next line; the file ends with the process. The process waits for room in the 1 KB ring while the reader is there, so nothing is lost while somebody reads. One reader per process, two processes at once; a process may not trace itself. `/bin/trace CMD` or `trace -p PID` ([`handbook.md`](handbook.md) 5.6a) |
| `/proc/<pid>/mem` | read: the process's memory, the position is the address (`seek`); only its own block (code and data of a copied program; data, heap, stacks) and the `/bin` code it runs in place from flash; anywhere else reads nothing. Read-only |
| `/proc/console` | the console's counters: bytes in, the input ring's peak, flow control, bytes dropped, the UART's overruns where the board counts them (and, for a driver that receives into DMA buffers, bytes lost there and `uart_resyncs`), 9P sessions on the console and how they ended, messages held back during them |
| `/proc/svc/NAME`, `/proc/svc/ctl` | the shell's service supervisor: one line per service it has published; `ctl` takes `start NAME`, `stop NAME`, `restart NAME` ([`services.md`](services.md)) |

### Memory and threads

| Nr | Wrapper | Behaviour |
|--|--|--|
| 302 | `sys_mmap(addr, len, prot, flags, fd, off)` | **anonymous memory only** (`fd` = -1). In a process this is not a system call: `user/rt/rt.ad` hands out the program's own heap, whose size is fixed when the program is linked (`HEAP_<name>` in the Makefile). In a thread of the kernel image it allocates from the shared arena |
| 304 | `sys_munmap(addr, len)` | frees a block `mmap` returned (whole blocks only) |
| 512 | `sys_thread_spawn(entry, arg, prio, stack)` | threads of the kernel image only (the tests); `-ENOSYS` in a process (a process uses 522) |
| 513 | `sys_thread_join(tid, &code)` | waits for thread `tid` to end and collects it, its exit code into `code`. In a process: only another thread of the same process that it made (not the first thread: that one is the process, its parent collects it); a detached one is only waited for (`code` 0). `-ESRCH`, `-EINTR` |
| 515 | `sys_gettid()` | the calling thread's id |
| 522 | `thr_create(entry, arg, stack, size)` | a new thread of the calling process: it starts unprivileged in `entry(arg)` (Thumb code; the Adder convention: `arg` in r0:r1; it must end with `thr_exit`, not return), on the stack `[stack, stack+size)`, which must lie in the caller's block, 8-byte aligned, at least 512 bytes. When `stack` is a multiple of 256 its lowest 256 bytes are a no-access MPU guard. It shares the process's block, descriptors, `/fd` names, directory, namespace and note handler, and starts with r9 = the caller's (an RWPI program's static base). Returns its id; `-EINVAL`, `-EAGAIN` (no thread slot or kernel stack) |
| 523 | `thr_exit(code)` | ends the calling thread; the process ends with its last thread (its exit code is that thread's unless `exit`, a fault or a kill decided it) |
| 524 | `semacquire(addr, block)` | Plan 9's: the 32-bit word at `addr` (aligned, in the caller's memory) is a semaphore. Takes one unit: 1 when it did; with `block` 0, 0 when there was none; otherwise waits for one. `-EINTR` when interrupted (a note, `threadint`) |
| 525 | `semrelease(addr, count)` | releases `count` units: each goes to a waiter, the longest waiting first, whose `semacquire` then returns 1 (the unit is handed over, so the releasing thread cannot take it back before the waiter runs: a `QLock` taken in a loop is shared turn and turn about); what is left is added to the word. Returns the word's new value. When nobody was waiting, the threads that poll (`read_nb` + `yield`) are woken, as by a pipe write |
| 526 | `tsemacquire(addr, ms)` | `semacquire` that waits at most `ms` milliseconds: 1, or 0 when the time ran out |
| 527 | `threadint(tid)` | another thread of the process gives up the wait it is in, inside a system call, with `-EINTR`; one that is not waiting gives up its next wait at once. `threadint(0)`: drop such an interrupt meant for the caller that it has not used (exportfs, after a flushed request) |
| 528 | `thr_detach(tid)` | nobody will join thread `tid`: when it ends its slot is freed at once instead of waiting as a zombie (`pthread_detach`) |
| 529 | `sys_write_nb(fd, buf, n)` | a pipe or socketpair end takes what fits now and never waits: the count, 0 when it is full (an empty poll, as a `read_nb` that found nothing); `-EPIPE` without a reader; anything else is written as by `write`. A read that empties a full pipe wakes the threads that poll. netd writes raw network streams this way ([`net.md`](net.md)) |
| 530 | `hmicro_seg(bytes, reach)` | the caller's second data segment: a block of memory of its own beside the one it was loaded into, made at least `bytes` long (0 frees it); returns its address. It resizes where it lies when it can and otherwise moves, the contents going with it (keep no pointer into it across the call); new memory reads as zeros; shrinking never moves it. `reach` (at most 64 MB) is how large it may become: a segment of up to `PROC_SEG_FAST` (256 KB) goes to on-chip RAM first where there is room, else to external RAM (the Teensy's PSRAM), placed where it can grow that far (since 2026-12-14: until then `reach` was read as 0, the call's second argument not being fetched from the caller's stack, and a segment was placed as if it would not grow). `-ENOMEM` (unchanged; also when every piece of the process is in use), `-EINVAL` over 64 MB, `-ENOSYS` without an MPU region for it. Threads and a vfork child share it; exec and exit free it. It is one of the process's pieces (533) ([`handbook.md`](handbook.md) 5.3a) `-EBUSY` while a thread still uses the memory that would be given back (see 521). | Hamnix Micro only |
| 531 | `hmicro_ticks_us()` | the kernel's clock in microseconds since boot: its ticks (1 ms) and the part of the current tick the board's timer has counted (SysTick on the QEMU boards, GPT1 on the Teensy); it never goes back (until 2026-12-21 the QEMU boards' could, by up to a millisecond, across a tick: the kernel tests' section 3 checks). One call, no file: `time.ticks_us()` in hamsh's Python (until 2026-12-07 that opened `/dev/ticks`, milliseconds through the file system's lock) | Hamnix Micro only |
| 532 | `chmod(path, mode)` | the nine permission bits of a file or directory in memory or on the flash, by its owner (Plan 9's `wstat`, the mode only); `-EPERM` for another user's file and for a file that has no mode of its own (a device, `/proc`, the card, a 9P mount) ([`users.md`](users.md)) | Hamnix Micro only |
| 533 | `hmicro_piece(op, a, b, c)` | the caller's pieces of memory beyond its block: blocks of the program arena of their own, each under its own MPU region (read/write, never executed), five a process on a core with 16 MPU regions, one on a core with 8. `op` 0: a new piece of `a` bytes, placed where it can grow to `b` in place (with `c` > 0: of `a` bytes, or half, and half again down to `c`, where there is no gap for more); returns its address. 1: the piece at address `a` made `b` bytes long where it lies, never moved (`b` = 0 frees it); returns its size. 2: the size of the piece at `a`; with `a` = 0 how many more pieces the process can have. 3: the piece at `a` (0: a new one) made `b` bytes long, moved when it cannot grow where it lies, the contents going with it; `c` is how large it may become; returns its address. Sizes in steps of an eighth of the piece's MPU region, 64 MB at most; new memory reads as zeros. `-ENOMEM` no memory or no piece left (the piece as it was), `-EINVAL` no piece at that address, `-ENOSYS` without an MPU region for pieces. Threads and a vfork child share them; exec and exit free them. The allocator (`sys_mmap`), `hmicro_heap` and the shell's arenas take them when the block cannot grow ([`handbook.md`](handbook.md) 5.3a, 5.3c) `-EBUSY` while a thread still uses the memory that would be given back (see 521). | Hamnix Micro only |

**Users** (since 2026-12-12, [`users.md`](users.md)): every call that takes
a path is checked against the file's owner and mode (`-EPERM`, "permission
denied"). `halt` (518), `suspend` (520), `svc_ctl` (296) and `svc_publish`
(291) are the host owner's; `setpgid` (297) on another user's process is
refused; `tcsetpgrp` (298) and `putc` (0) do nothing for another user;
`fdbind` (278) binds the console only for the host owner or a process that
holds it. `getuid` (288) is 1 for the host owner, 2 for `none`; a process
becomes `none` by writing to `/dev/user`, not by `setuid` (290).

`lib/thread.ad` wraps these for programs: `thr_new(fn, arg, stack_bytes)`
(the stack from the program's heap, with its guard), `thr_start` (on memory
the caller provides), `thr_join`, `thr_detach`, `thr_exit`, `thr_self`,
`threadint`, the semaphores with a user-space fast path, and `QLock`
(`qlock`, `qunlock`, `canqlock`): an uncontended lock or unlock makes no
system call. [`handbook.md`](handbook.md), section 6.7, has the model.

### Namespaces

[`namespaces.md`](namespaces.md) has the model, examples and the measured
cost.

| Nr | Wrapper | Behaviour | Compared with Hamnix |
|--|--|--|--|
| 257 | `sys_bind(new, old, flag)` | afterwards the name `new` leads to what `old` names now (`old`: a path, resolved at once, or a server name `#X/...`). `flag`: `MREPL` 0 replaces what is bound at `new`, `MBEFORE` 1 and `MAFTER` 2 add a union member in front or behind; `MCREATE` 4: creates go to this member; `MCACHE` 8: stored, no effect; `MRDONLY` 16: changes through this binding fail with `-EROFS` | same arguments, flags and search order; errors are errno values (Hamnix: -1) |
| 259 | `sys_unmount(new, old)` | `new` = 0: remove everything bound at `old`; else remove the one binding of a source and a mount point, in either order | Hamnix: mount point first |
| 285 | `sys_nslabel(op, label, to, from)` | op 0: label the newest binding at `to`; op 1: remove the binding carrying `label` | same; `from` is not needed |
| 258 | `sys_mount(srvfd, afd, old, flag, spec)` | attach the 9P2000 server reached through `srvfd` (a socketpair end, a raw network call, or an open device file that carries bytes both ways) at the name `old`, with `bind`'s flags; `Tversion` and `Tattach` are done before it returns. `afd`: -1, or the descriptor `fauth` gave for this transport (its fid is `Tattach`'s afid). `spec` (0 or "": the server's root) is the tree, `Tattach`'s aname; one tree per connection. On success `srvfd` is closed. Up to `P9C_MAX` servers at once (16; the Teensy 8, the Feather 6), each with `P9C_TAGS` requests in flight (16; the Feather 4) | same arguments; Hamnix leaves `srvfd` open |
| 268 | `sys_fauth(fd, aname)` | `Tversion` and `Tauth` on the 9P transport `fd` for the tree `aname`: a descriptor for the auth fid, whose reads and writes are `Tread` and `Twrite`; then `mount(fd, afd, ...)`. The server's error when it refuses ("authentication is not required": mount with `afd` -1). [`9p.md`](9p.md), "Authentication" | Plan 9's `fauth`; the number Hamnix reserved for it |
| 53 | `sys_socketpair(domain, type, protocol, sv)` | two descriptors, each reading what the other writes (two kernel pipes); the first three arguments are ignored | Hamnix's call, used by its servers the same way |
| 275 | `sys_srv_post(name, fd)` | leave the socketpair end `fd` (or a readable and writable device file) in `/srv` under `name`; `-EEXIST`, `-ENOSPC` (8 names) | Hamnix records the poster's descriptor number; here `/srv` holds the end itself until `rm /srv/name` |
| 276 | `sys_srv_open(name)` | a descriptor for what is posted as `/srv/name`, for `mount` | same |

### Accepted but empty

Any other number returns `-ENOSYS` (-38) with the error string `unknown
syscall` (Hamnix returns -1).

## What is deliberately different without an MMU

* **`rfork` is vfork.** A copy of the caller's memory cannot be made cheaply
  or transparently when every pointer is a physical address. The child gets
  its own descriptors and `/fd` names but runs in the parent's memory, on the
  parent's stack, until it calls `exec` or `exit`. The kernel copies the
  parent's stack aside and puts it back when the parent resumes, so nothing
  the child does to the stack survives; what it writes to globals does.
  A child that keeps running shell code instead of calling `exec` (a built-in
  inside a pipeline, a subshell block) therefore runs *as part of the parent's
  memory* and the parent waits for it.
* **A program's memory is fixed when it starts.** One block holds stack,
  code, data and heap; the stack size (`-z stack-size`) and heap size are
  link-time choices. There is no `brk`, and `mmap` cannot grow the block.
* **Programs are position-independent.** `exec` accepts ELF `ET_DYN` files
  with `R_ARM_RELATIVE` relocations only (`clang -fPIE`, `ld.lld -pie`;
  `user/rt/prog.ld`).
* **Namespaces are small.** A namespace is one heap block of packed
  entries, shared copy-on-write between the processes that have not changed
  it, where Hamnix has a 10 KB table per namespace
  ([`namespaces.md`](namespaces.md)).
* **9P is small too.** 16 requests in flight per connection and 16
  connections (the Feather: 4 and 6), `Tflush`, no cache; servers on the
  device can require authentication (`exportfs -a`), the kernel's client
  cannot authenticate yet ([`9p.md`](9p.md)).
* **Threads take their stack from the caller.** `thr_create` (522) needs
  the stack's address: a child cannot go on running on a copy of its
  parent's stack at the same addresses, so Plan 9's `rfork(RFMEM)` is not
  offered ([`handbook.md`](handbook.md), section 6.7).
* **Open modes.** As in Hamnix, `open` is read-only and `open_write` creates or
  truncates. The kernel-internal `vfs_open(path, mode)` also has read-write
  and append; `create` (260) and Hamnix Micro's `open_mode` (519) expose
  read-write to programs, and `open_mode` with 128 append (since 2026-12-12).
* **No signals; notes instead** ([`notes.md`](notes.md)). Ctrl-C at the
  console posts the note `interrupt` to the foreground group. A process
  without a note handler is ended by it (one running its own code at the
  next timer tick, one inside a system call when the call returns; a wait on
  the console, a pipe or a child gives up at once); a process that has
  called `notify` gets its handler called instead. Hamnix's shell names a
  group for a single foreground command but not for a pipeline, so with no
  group (or an empty one) Ctrl-C ends **the processes that a waiting process
  is waiting for** and that are still in its group: the stages of a pipeline,
  or a script's shell together with what it runs; a background job has its
  own group and is spared. Only when that finds nobody is Ctrl-C a byte for
  whoever reads the console (the shell's editor). A note written to
  `/proc/<pid>/note` is delivered the same way; the note `kill` cannot
  be caught.

## Not implemented (Hamnix has them)

`pipe` (14; use `pipechan` + `fdbind`), `kill` (15; write to `/proc/<pid>/note`),
`fd2path` (264), `wstat`/`fwstat` (266-267),
`setuid_auth` (300), `clock_gettime` (307),
`waitfds` (313), `listdir_records` (318), `chan_dir_mode` (319: `ls -l` falls
back to the plain listing), sockets, graphics, and the rest.
