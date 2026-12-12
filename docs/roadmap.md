<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
# Roadmap: the most capable microcontroller OS

David, 2026-12-03: "make a Linux like, Plan 9 like operating system that is as capable as possible running on the
hardware we are planning ... the king of microcontroller operating systems. A slimmer, more efficient Linux, and
fantastically Plan 9 like."

The hardware this aims at: the hack tablet (Teensy 4.1: RT1062 at 600 MHz, 1 MB SRAM, 8 MB flash, optional
8-16 MB PSRAM, microSD) and the v2 handheld (the same chip, 16 MB PSRAM, 16 MB flash, ESP32-C6 for Wi-Fi). The
Feather nRF52840, the small-memory proving ground until then, is legacy since 2026-12-05 (David's
ruling; only the tag `feather-legacy` builds it: [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)).
Leanness is still measured: on the Teensy's 1 MB of on-chip RAM and in QEMU's Cortex-M4F machine.

What "Plan 9 like" means here: everything is a file server; every process has its own namespace; 9P is the one
protocol between programs, devices and machines; the network is files (`/net`); remote resources are imported,
not special-cased. What "Linux like" means: a familiar shell and tools, users get real work done, it runs for
months, it is fast.

## Wave 1: make the tablet a real computer

| Item | Why | Notes |
|--|--|--|
| **PSRAM as process memory** (Teensy, v2) | 1 MB SRAM limits every program; 8-16 MB changes what can run (big editors, compilers, a browser-ish reader) | **Done 2026-12-03, emulator only**: FlexSPI2 as PJRC sets it up, the data cache on with RAM write-back, the arena's second range with placement by size or a per-program flag, `/proc/blocks`, `free` by pool; tested against register models and in QEMU with a PSRAM stand-in (handbook 5.1a-5.3). Left: the board |
| **Programs from the card** | `/bin` beyond the 8 MB flash image; install a program by copying a file | **Done 2026-12-03**: any file system (`/sd/bin`, `/tmp`, `/n/flash`, 9P), code loaded into RAM or PSRAM; the executable bit is a note naming the board, so another board's program is refused with a reason; `PATH=/bin:/sd/bin:/n/flash/bin` (handbook 5.4) |
| **Teensy USB device controller** (ChipIdea) — **done 2026-12-04, emulator only** | the USB modes, `/net` over USB and ssh on the tablet itself | `soc/imxrt1062/usbdc.ad`: every USB function of the Feather on the Teensy (serial console on `/dev/ttyACM0`, 9p, drive, mtp, net/ecm with netd and ssh), full speed forced, the data cache maintained around DMA, the program button and Teensy Loader untouched; tested against a register model of the controller at register level and as a whole system with the Feather's class tests unchanged (usb.md sections 6-8a). Left: the board (the checklist in usb.md 8a), high speed (the core's work listed in usb.md 7) |
| **Threads in a process** (Plan 9 `rfork` sharing memory) — **done 2026-12-03** | the Plan 9 answer to `select`/`poll`: netd would not need its netrx helper; servers handle many clients | `thr_create` with the caller's stack inside the block (a 256-byte MPU guard), `semacquire`/`semrelease`/`tsemacquire`, `threadint`, `thr_detach`; exit, faults and notes for the whole process; `/proc/N/threads`; `lib/thread.ad` (QLock without a system call when uncontended); netd's netrx is a thread now (handbook, section 6.7) |
| **9P done properly** — **done 2026-12-03** | 9P is the core of the system | 16 tags per connection (the Feather 4), `Tflush`, 16 connections (the Teensy 8, the Feather 6), msize 8 KB on the QEMU boards (the Teensy 4 KB: its kernel heap is what DTCM leaves), `/proc/9p`; exportfs serves many clients' requests at once with worker threads; `exportfs -a` authenticates clients with the ed25519 keys ssh uses (OpenSSH's `ssh-keygen -Y sign` on a PC). The kernel's client authenticating itself (`fauth`): done 2026-12-04 with `cpu` / `import` (9p.md) |
| **Runlevels: boot to the console or to flick** — **done 2026-12-11, emulator only** | the tablet should come up as a tablet when its owner wants that, and as a console otherwise | the boot shell enters `/etc/runlevel` (else 3) after `/etc/hamsh.rc`; 3 the console, 5 the console and flick as a service that is restarted if it dies; `init N`, `telinit N`, `runlevel`; `/etc/rc.d/rc.N`; [`services.md`](services.md). On the Teensy 2026-12-11: `init 5`, `init 3`, flick restarted. **`init default N`** (2026-12-11, emulators only) sets one board's default: `/etc/runlevel` where `/etc` has a flash member, else `/sd/etc/runlevel` on the card (the Teensy: no flash file system yet) |
| **A flash `/etc` on the Teensy 4.1** — **not started** | settings that last without a card: the default runlevel, `/etc/hamsh.rc`, `/etc/usb.conf`, keys | the board's only flash chip holds the image, and the Teensy loader erases what it writes over. PJRC leaves the top of the 8 MB chip to the program's own use (the 252 KB above the program area, where Teensyduino keeps its EEPROM emulation and LittleFS_Program lives): put the flash file system there ([`flash.md`](flash.md)) as `/n/flash`, with `/etc` and `/home` from it as on the QEMU boards; `init default N` then writes `/etc/runlevel` by itself (it already prefers a flash member). **Must be proven on the board first**: that an upload with the Teensy loader (and with `tools/t41flash.py`) leaves that area alone, also when the image grows; and writing the chip the code runs from needs the flash routines in RAM with interrupts off |

## Wave 2: Plan 9 across machines

| Item | Why |
|--|--|
| **`cpu` / `import`** — **done 2026-12-04, emulator only** | run the device's programs with the PC's files at `/mnt/term`, or mount a PC's tree on the device over TCP: the Plan 9 way to make a small machine big. `mount ADDRESS OLD [SPEC]` (and `srv ADDRESS NAME`; the word `import` is left to the shell's Python imports) mounts a TCP call directly (netd's raw streams, `write_nb`); the kernel's client authenticates (`fauth`, the device's `/etc/ssh/id_ed25519`); `tools/hmcpu.py` (or `hm9p.py ... cpu`) runs hamsh on the device in `/mnt/term` with the PC's terminal as its console, Ctrl-C and the exit status included; the QEMU boards got a network (the MPS2's LAN9118) to test it; tested on all four lanes (9p.md, "Network mounts and cpu"). Left: the boards; names for HOST (the connection server, next item); the device as cpu's terminal (`cpu HOST` from one device to another) |
| **`ndb` and a connection server** (`/net/cs`, `/net/dns`) — **done 2026-12-04, emulator only** | names instead of addresses; DNS resolver as a file server. `/etc/ndb` in Plan 9's format, `/net/cs` and `/net/dns` served by netd itself (A records, three tries, a TTL cache), dial, `nc`, `ping`, `ssh` and `import` take names, `csquery`, `dnsquery`; tested with a fake DNS server on the emulated link (net.md 2a). Feather: netd +5.6 KB of code, block still 28 KB; kernel nothing. Left: PTR, AAAA (no IPv6 stack), DNS over TCP, the board |
| **`/dev/kmesg` ring, `/proc/N/syscall` trace, `/proc/N/mem`** — **done 2026-12-04, emulator only** | see what the kernel did; trace a program's system calls; a debugger reads memory through a file. The ring holds everything the kernel prints (1 KB on the Feather, 4 KB elsewhere); `/proc/N/syscall` is strace as a file with `trace CMD` / `trace -p PID` (Plan 9's `hang` + `start` in ctl to begin at the first instruction); `/proc/N/mem` reads only the process's own memory (handbook 5.6a). Feather kernel code +4.2 KB (room below `/bin` 35.7 KB), data +1.1 KB; Adder gained `@noinline` for it. Left: writing through `mem` (breakpoints), tracing a process's children, the board |
| **Window and terminal control files** (`/dev/wctl`, `consctl`, the terminal's size) — **done 2026-12-08, emulator only** | programs learn the 53-column terminal; raw mode as a file, the Plan 9 way. The shell asks for raw mode through `/dev/consctl` (init no longer sets it); `/dev/wctl` answers `COLS ROWS` per namespace group (flick's terminal says its 53 columns and its rows, the panel's console its own, a PC terminal 80 x 25 or what `size C R` says); `vi` and Python's `os.get_terminal_size()` read it (handbook 12a). Left: rio's window words (nothing to move or hide in flick), following the on-screen keyboard, asking a PC terminal for its size, the board |
| **Plumber-like messages** (`/mnt/plumb`) — **done 2026-12-08, emulator only** | Files opens what you tap through one rule file: text to the editor, audio to Music. `/mnt/plumb/rules`, `send` and the ports `edit`, `music`, `run`, `files`; `plumb FILE` at any prompt; flick reads the ports; without flick `plumb` runs the rule's command (handbook 12b). It is at Plan 9's `/mnt/plumb` in the boot namespace (the files are `#c/plumb`); a directory bound over `/mnt` afterwards hides it for that namespace until it is unmounted, as in Plan 9 (a name bound below a name that is then bound anew used to stay in sight: fixed with it). Left: attributes, queues, waiting readers, regular expressions, the board |

## Wave 3: Linux-grade everyday use

| Item | Why |
|--|--|
| A log-structured, power-safe file system for the card and flash (long names, permissions, crash safety) | FAT loses data on a power cut; norfs is small-flash only |
| Time: RTC kept, NTP over the network, time zones | correct dates on files and in `ls -l` |
| `scp`/`sftp`, `hget` (HTTP client), a small web server serving the namespace | moving files and talking to the web |
| Audio mixer (several players), recording | Music plus notification sounds; the mic on v2 |
| Users and permissions (Plan 9's host owner and `none`) | a remote login that is not the owner |
| **hamsh: one language, Python with commands in it** — **stage 1 (the engine) and stage 2 (the language at the prompt and in scripts, QEMU boards and Teensy) done 2026-12-04** | David, 2026-12-04: hamsh itself is Python, with commands as first-class parts of it (`files = ls -l /tmp`, `for f in files` with an indented or a `{ }` body), the same at the prompt and in scripts, so that MicroPython programs run with small edits at most (hamsh-python.md). Done: the engine (`lib/py`), the corpus `tests/pycompat` (349 of 450 on the PC build), the line dispatch, commands as values, `$( )` as command capture, command arguments as words, `V=x cmd`, namespaces through the shell's runtime, Ctrl-C in the language, `tests/shell/diff/hamsh.ses`. Next: speed, measured on the Teensy (David, 2026-12-05: match or beat MicroPython 1.29 on every benchmark of `tests/pycompat/bench` on the board; the target numbers in `tests/pycompat/bench/teensy`). 2026-12-05: the engine's heap goes to PSRAM through a process's second segment when the shell's on-chip block cannot hold it (handbook 5.3a), so b4, b6 and b7 no longer run out of memory there (emulator); the dispatch loop rewritten (32-bit locals, global and attribute hints, small-int and call fast paths): QEMU instructions down by 40 to 70 %, below MicroPython's on all 8 (hamsh-python.md, Speed). Next: the board's numbers. 2026-12-08: what real MicroPython programs use: `json`, `re`, `asyncio` with `async def` / `await`, `binascii`, `collections`, `io`, `errno`, `random` as modules written in Python and kept in flash; bytes and bytearray with str's methods; formatting as Python's; `yield from` passing `throw` and `close` on; the corpus at 383 of 455 (hamsh-python.md, Compatibility, with what is left out so that the shell stays as it is) |
| A small scripting language or Adder on the device | build and run programs on the tablet itself: the self-hosting goal (hamsh's engine is the scripting half) |

## Wave 4: v2 hardware

Wi-Fi through the ESP32-C6 as `/net/ether1` (the stack is already a file server), Bluetooth keyboards, the custom
keyboard matrix driver, fuel gauge as `/dev/battery`, power keys, suspend to RAM.

## Rules for every item

Each item is gated like everything else (the three test suites: `make test`, `test-m4`, `test-teensy`; the
real Teensy where it applies), costs are measured on the Teensy and in QEMU, and compiler bugs found on the
way are fixed in Adder.
