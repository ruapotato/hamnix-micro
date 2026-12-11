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
  prompt. A service started from a shell that then exits is nobody's.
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
hamsh$ echo 5 > /etc/runlevel     # the default from the next boot on
```

* **The default** is the first character of `/etc/runlevel`, if it is 1 to
  5; else 3 (no file, an empty one, anything else). The entry at boot
  prints nothing. No image carries the file: every board boots to 3 until
  its user says otherwise.
* **Where the file lasts.** Where `/etc` is the flash's union (a board with
  the flash file system and an `etc` directory on it: [`flash.md`](flash.md))
  a new file in `/etc` is made on the flash, and `echo 5 > /etc/runlevel`
  lasts over a restart. **The Teensy 4.1 has no flash file system** (its
  only flash chip holds the image, and the Teensy loader erases that chip
  when it writes a new one: `tests/imxrt/check_boot.py`), so there `/etc`
  is memory: the file is gone at the next restart and the board boots to 3
  again. The QEMU boards' chip model is blank at every start unless the
  emulator is given an image. So today a default of 5 cannot be kept on
  the one board that has a panel; where the Teensy should keep such a
  setting (and a command that sets it, `init default N`) is an open
  decision, 2026-12-11.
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
  refused with "table full" (nothing forgets a definition once read). On
  the Teensy the boot shell is the console's (UART, USB and the panel's
  text); if it is ended, init starts another, which enters the default
  level again, and the services of the old one are nobody's.

## What the kernel does (`fs/svcfs.ad`)

| | |
|--|--|
| `svc_publish(name, payload)` (291) | keeps the supervisor's record of a service (Hamnix's 400-byte block) for `/proc/svc/NAME`; payload 0 removes it. 136 bytes of kernel heap per published service, eight at most |
| `svc_ctl(verb, name, cap)` (296) | a mailbox of four requests: verbs 1..6 (start, stop, restart, enable, disable, runlevel) leave one, verb 0 takes the next (the shell polls at its prompt), verb 7 fetches its name |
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
= 5 at the next boot shell). Not yet on a board.

Tested in the shell sessions (`make test`, `make test-m4`: start, status,
`/proc/svc`, a stop through `/proc/svc/ctl`, `restart: always` restarting a
service that ends, its output in the log; `make test-nrf52`: start,
`/proc/svc/NAME`, stop through `ctl`).
