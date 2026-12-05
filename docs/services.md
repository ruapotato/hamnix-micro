<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Services

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Hamnix's shell has a service supervisor built in, and since the shell here
is Hamnix's, unmodified, so does Hamnix Micro. Milestone 6 adds the two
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
  `on-failure`, `never`), `backoff_ms`, `backoff_max_ms`, `description`.
* The supervisor is the interactive shell: services are its children, and
  it looks after them (restarts, the mailbox) whenever it waits at its
  prompt. A service started from a shell that then exits is nobody's.
* If `/var/log/svc` exists, a service's output goes to
  `/var/log/svc/NAME.log` (`mkdir /var ; mkdir /var/log ; mkdir
  /var/log/svc`); otherwise to the console.
* The Feather's shell has room for two services (`SVC_MAX` in its `shell.ad`).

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
runlevels, `enable` and `disable` reach the shell's code but there are no
runlevel scripts.

Tested in the shell sessions (`make test`, `make test-m4`: start, status,
`/proc/svc`, a stop through `/proc/svc/ctl`, `restart: always` restarting a
service that ends, its output in the log; `make test-nrf52`: start,
`/proc/svc/NAME`, stop through `ctl`).
