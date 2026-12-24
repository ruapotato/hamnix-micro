<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Services

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Hamnix's shell has a service supervisor built in, and the shell here came
from Hamnix's, so Hamnix Micro has it too. Milestone 6 adds the two
things the supervisor asks the kernel for. **Emulators only** (starting a
service has not been confirmed on the real Feather). A session: [`tour.md`](tour.md), step 7.

```
hamsh$ mkdir /etc/services.d
hamsh$ echo "name: blink"            > /etc/services.d/blink.svc
hamsh$ echo "ns: init"              >> /etc/services.d/blink.svc
hamsh$ echo "exec: /bin/sleep 100"  >> /etc/services.d/blink.svc
hamsh$ echo "restart: on-failure"   >> /etc/services.d/blink.svc
hamsh$ svc start blink
hamsh$ svc status
blink  state=running  ns=init  pid=9  restart=on-failure  restarts=0  uptime=3s  exec=/bin/sleep 100
hamsh$ cat /proc/svc/blink           # the same line, from the kernel's copy
hamsh$ echo "stop blink" > /proc/svc/ctl     # a request from any process
hamsh$ svc stop blink ; svc restart blink ; service blink status
```

* A definition is a file of `key: value` lines: `name`, `ns` (`init`: the
  shell's own namespace; or the name of a namespace template made with
  `ns clean { }`), `exec`, and optionally `restart` (`always`,
  `on-failure`, `never`), `backoff_ms`, `backoff_max_ms`, `description`,
  `runlevel` (the levels it belongs to, `runlevel: 3 5`; 3 if not given),
  `enabled` (`yes`: started when one of its levels is entered; **`no` if
  not given**, unlike Hamnix), `release` (`release: PATH TEXT`: TEXT is
  written to PATH when the service has ended, for whatever reason: what
  gives back something it held).
* The supervisor is the interactive shell: services are its children, and
  it looks after them (restarts, the mailbox) whenever it waits at its
  prompt. A service started from a shell that then exits is nobody's,
  until the next boot shell takes it over (below, "When the boot shell
  ends").
* `svc status` shows `restart=` as the definition has it (since
  2026-12-24). `svc stop NAME` keeps a service down by putting "never" in
  force until its next start, and until then the status showed that:
  `restart=never` for a service defined `restart: always`.
* If `/var/log/svc` exists, a service's output goes to
  `/var/log/svc/NAME.log` (`mkdir /var ; mkdir /var/log ; mkdir
  /var/log/svc`); otherwise to the console.
* The Feather's shell has room for two services (`SVC_MAX` in its `shell.ad`).

## Runlevels (2026-12-11)

The shell that init starts at boot (**the boot shell**; init starts it with
`--boot`) enters a runlevel after `/etc/hamsh.rc` has run, and it alone:
not a shell started from a shell, not the shell of an ssh or cpu login, not
flick's terminal, not a script or `hamsh -c`.

| Level | |
|--|--|
| 3 | the console only: what every board boots to. The default |
| 5 | level 3 and **flick**, the touch shell, as a service ([`flick-micro.md`](flick-micro.md)) |
| 1, 2, 4 | nothing of their own: yours to use (`runlevel: 4` in a definition, `/etc/rc.d/rc.4`) |
| 0, 6 | every service stopped, then the machine halts as `halt 0` does: an emulator ends, a board starts again (no board here can switch itself off, so the two are the same) |

```
hamsh$ runlevel                   # any shell: "runlevel 3"
hamsh$ init 5                     # or telinit 5, svc runlevel 5: "[init] entering runlevel 5"
hamsh$ svc status flick
flick  state=running  ns=init  pid=8  restart=on-failure  restarts=0  uptime=2s  exec=/bin/flick  desc=Flick, the touch shell
hamsh$ init 3                     # flick stopped, the panel shows the console again
hamsh$ init default 5            # this board boots to 5 from now on (below)
```

* **The default** is taken at boot from the first of these that names a
  level 1 to 5 (the file's first character; no file, an empty one or
  anything else is passed over): **`/etc/runlevel`**, then
  **`/sd/etc/runlevel`** on the card, else 3. The entry at boot prints
  nothing. No image carries either file: every board boots to 3 until its
  user says otherwise.
* **`init default N`** (N 1 to 5; 2026-12-11) sets **this board's**
  default; the repository's stays 3. It writes the number where it lasts
  on the board and says where:

  ```
  hamsh$ init default 5
  init: default runlevel 5 written to /sd/etc/runlevel on the card; it takes effect at the next boot
  hamsh$ init default
  default runlevel 5 (/sd/etc/runlevel, on the card)
  ```

  | The board has | `init default N` writes | |
  |--|--|--|
  | a flash file system with an `etc` directory (`/n/flash/etc`: `/etc` is its union, [`flash.md`](flash.md)) | `/n/flash/etc/runlevel`, which is `/etc/runlevel` from the next boot on | "written to /etc/runlevel on the flash (/n/flash/etc/runlevel)" |
  | no such directory, a card at `/sd` | `/sd/etc/runlevel` (`/sd/etc` is made) | **the Teensy 4.1 today** |
  | neither | nothing: "init: default: nowhere to keep it: /etc has no flash member (no /n/flash/etc) and there is no card at /sd", status 1 | |

  The level the board is in does not change (`init N` does that). `init
  default` alone prints the default and its source: `(/etc/runlevel, on
  the flash)`, `(/sd/etc/runlevel, on the card)`, `(built in: ...)`, or,
  for an `/etc/runlevel` that is only in memory, `(/etc/runlevel, in
  memory: until the next restart; then 5 from /sd/etc/runlevel)`.
  `telinit default` is the same.
* **Why the card, on the Teensy.** The Teensy 4.1 has no flash file
  system (its only flash chip holds the image, and the Teensy loader
  erases that chip when it writes a new one: `tests/imxrt/check_boot.py`),
  so its `/etc` is memory and `echo 5 > /etc/runlevel` is gone at the next
  restart. The card is not touched by an upload: **a re-imaged board with
  the same card keeps its default**; a board without a card boots to 3. A
  card moved to another board takes the default with it. The kernel looks
  at the card before any process starts (`kernel/init.ad`: `vfs_fat_mount`
  comes before the first process), so the boot shell finds `/sd` mounted
  or absent and waits for nothing; without a card the cost is one failed
  open. (How long the kernel's own look at an empty socket takes on the
  real board, two commands that time out, was not measured.) Since 2026-12-12
  the Teensy has a flash file system for `/etc` (the chip's last 252 KB,
  [`flash.md`](flash.md) section 10; emulator-tested only): once `mkflashfs`
  and `mkdir /n/flash/etc` were run there, `init default N` writes
  `/etc/runlevel` on the flash, without a change to it.
* **Directories on the card.** `mkdir` works on `/sd` since 2026-12-11
  (`fs/fat.ad`, `fat_mkdir`; it was "read-only file system"): the new
  directory's name may be long, as a file's (`My Projects`; 8.3 only
  until the home directory moved to the card the same day). A directory is
  removed with `rmdir` or `rm -r` since 2026-12-12 (`fat_rmdir`), and since
  that day the driver keeps FAT32's count of free clusters (the FSInfo
  sector, written once at the end of every operation that took or freed a
  cluster) and looks for a free cluster from where it found the last one:
  `fsck.fat` has nothing to say about a card the device has written. The
  count is believed as it is found on the card; one that was wrong before
  (every card an older build wrote) stays wrong by as much until a PC's
  `fsck.fat -a` sets it right once.
* **Entering a level** (not 0 or 6): `/etc/rc.d/rc.N` is run in the boot
  shell if it exists (it must not call `init`: that is ignored while a
  level is being entered); every definition in `/etc/services.d` is read
  again; running services that do not belong to the level are stopped;
  enabled services that do are started.
* **`init N` from another shell** (a nested one, an ssh login) leaves the
  request in the supervisor's mailbox and says so; the boot shell takes it
  when it is next at its prompt. `runlevel` works everywhere (the kernel
  keeps the number: `svc_ctl` verbs 8 and 9).
* **`svc enable NAME` / `svc disable NAME`** rewrite the `enabled:` line
  of `/etc/services.d/NAME.svc` (for flick, whose definition is built into
  the shell, they write that file first).
* **flick's definition** is in the shell (`user/hamnix/hamsh.ad`,
  `_svc_builtin_text`), used on a board whose `/bin` has flick when
  `/etc/services.d/flick.svc` does not exist; a file of that name replaces
  it:

  ```
  name: flick
  ns: init
  exec: /bin/flick
  restart: on-failure
  release: /dev/draw/ctl console
  backoff_ms: 1000
  backoff_max_ms: 30000
  description: Flick, the touch shell
  runlevel: 5
  enabled: yes
  ```

  `ns: init`: the boot shell's namespace, as `flick &` typed at the
  console. `release`: when flick has ended, the panel goes back to the
  console's text. `on-failure`: a flick that dies or is killed is started
  again after 1 s (then 2, 4 ... 30 s if it keeps dying within a minute);
  one stopped by `svc stop` or by leaving level 5 stays down.
* **phoned's definition** (2026-12-15) is built in the same way, on a
  board whose `/bin` has phoned and only where a modem's line is
  configured: `/etc/phone.conf` or the card's `/sd/etc/phone.conf` exists
  ([`phone.md`](phone.md) 3b). Runlevels 3 and 5, `restart: on-failure`,
  2 s then up to 60 s between tries. Without that file there is no such
  service.
* **When the supervisor looks.** Only while the boot shell waits at its
  prompt (and between the commands of a typed line it does not). While a
  foreground program runs there (`vi`, a long `sleep`, a nested shell)
  nothing is restarted, no request from the mailbox is taken, and a
  service that ended is not noticed until the prompt is back. Over ssh or
  in flick's terminal you work in other shells, and the boot shell sits at
  its prompt.
* **Known limits.** `svc stop X ; svc start X` on one line leaves X
  stopped (the stop is only seen at the prompt; `svc restart X` waits).
  The supervisor holds 32 services (`SVC_MAX`); a 33rd definition is
  refused with "table full" (nothing forgets a definition once read).

## When the boot shell ends (2026-12-23, emulators only)

On the Teensy the boot shell is the console's (UART, USB and the panel's
text). However it ends (`exit`, killed, a fault), init starts another,
which enters the default level again. The services the old one started go
on running; until 2026-12-23 they were nobody's and the new shell started
its own beside them: at level 5 **two flicks** shared the panel, the touch
and the keys (found by w46 in every kitboot5 run). Now **the next boot
shell takes them over**:

* When it reads a service's definition for the first time (entering its
  level, or `svc start NAME`), it asks the kernel for that service's
  process (`svc_ctl` verb 10, `fs/svcfs.ad`): if the kernel's record of
  the service (`/proc/svc/NAME`, which the old shell kept) says it runs,
  and its process is still alive and nobody's (its parent ended), the
  process becomes the new shell's child (`proc_adopt`,
  `kernel/sched/core.ad`). The slot is running with that pid, the old
  start time and restart count; the shell does not start it again.
* So **flick is not restarted**: its apps stay as they were (an open app,
  a book's place, the terminal's text); `svc status flick` shows the same
  pid; killed afterwards, it is started again by the new shell as any
  service it started itself.
* A service whose process ended in the meantime is started again as
  before; so is one whose record says it was stopped or waiting to be
  restarted.
* The new shell then enters its level as always: a service taken over
  that does not belong to the default level is stopped (a flick of an
  `init 5` typed by hand, on a board whose default is 3).
* Only the boot shell takes over, and only a process that is nobody's: a
  login's shell (ssh, cpu) that defines a service never takes the
  console's, and a running boot shell's services are never anyone else's.
  Processes are never numbered twice, so a record's pid cannot name
  another program.
* Taken over: flick, phoned, and every service of `/etc/services.d`,
  whatever its namespace (for a service in a namespace of its own or of
  another user, the process taken over is the wrapper that waits for it,
  as the old shell had it). The kernel keeps a record for 32 services, as
  many as the shell's table.
* A taken-over service keeps the namespace and the open files it had: the
  old shell's namespace (`ns: init`), which was made the same way as the
  new one's.

Tested: `make test` and `make test-m4` (`tests/run_all.sh`): two services
of levels 3 and 4 running when the boot shell exits, one of them killed on
the exit's own line; the next boot shell has the first as its child, the
same process, `restarts=0`, and started the second again; three `sleep`s
run (the second's level-4 service among them), none twice.
`make test-teensy` (`tests/imxrt/kitboot5.sh`): flick at level 5 with
System open; the boot shell exits, the next one is killed at once (24 ms),
the third: one flick, the same process, the third shell's child, System
still on the panel; a swipe closes it (flick still takes touch); flick
killed: started again, one flick, `restarts=1`.

## What the kernel does (`fs/svcfs.ad`)

| | |
|--|--|
| `svc_publish(name, payload)` (291) | keeps the supervisor's record of a service (Hamnix's 400-byte block) for `/proc/svc/NAME`; payload 0 removes it. 136 bytes of kernel heap per published service, 32 at most (eight until 2026-12-23) |
| `svc_ctl(verb, name, cap)` (296) | a mailbox of four requests: verbs 1..6 (start, stop, restart, enable, disable, runlevel) leave one, verb 0 takes the next (the shell polls at its prompt), verb 7 fetches its name; verbs 8 and 9 the runlevel; verb 10 takes over the service NAME (a 48-byte buffer: the name in, the record's start time and restarts out; the pid, or 0) |
| `/proc/svc` | lists `ctl` and the published names |
| `/proc/svc/ctl` | write `start NAME`, `stop NAME`, `restart NAME` (one write: quote it for the shell's `echo`): the same mailbox. Being a file, it should also be reachable over 9P from a PC; that was not tried |

Different from Hamnix: its kernel keeps 13 KB of static tables for this;
the published `exec` line is cut at 63 characters here; any process may
poll the mailbox (Hamnix: process 1 only; here the shell is not process 1);
runlevels are below.

Tested: runlevels in the shell sessions of `make test` and `make test-m4`
(the default 3, `init 4` with an `rc.4` and two services, one failing at
once; `init 3`; enable and disable; a level out of range; 34 definitions;
`/etc/runlevel` read by the next boot shell) and in the kit's session of
`make test-teensy` (`init 5`: flick's home screen on the panel model;
`init 3`: the console's text back; a killed flick restarted; `/etc/runlevel`
= 5 at the next boot shell). On the Teensy 2026-12-11: `init 5`, `init 3`,
flick restarted.

`init default N`, emulators only (not yet on a board): on the card
(`tests/sd/runlevel_card.py`, both QEMU boards: written by the device, the
card's sectors saved from the emulator and read with mtools, a new
emulator with that card boots to the level, `/etc/runlevel` first, a card
written on the PC, no card); on the flash member of `/etc`
(`tests/flash/session.py`: written, read back from the saved chip with
`tools/norfs.py`, the next run boots to it); in the kit's session
(`init default 5`, the next boot shell starts flick from the card's file).

Tested in the shell sessions (`make test`, `make test-m4`: start, status,
`/proc/svc`, a stop through `/proc/svc/ctl`, `restart: always` restarting a
service that ends, its output in the log; `make test-nrf52`: start,
`/proc/svc/NAME`, stop through `ctl`).
