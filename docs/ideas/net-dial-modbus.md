<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# A dial helper for wasm programs, and Modbus TCP for the PLC

Out of scope for the PLC work of 2026-12-21; noted for later.

**Today.** The network is Plan 9's files (`docs/net.md`): open
`/net/tcp/clone` (the open file becomes conversation N's `ctl`), write
`connect A.B.C.D!PORT`, then read and write `/net/tcp/N/data`; UDP and ICMP
the same way, `/net/cs` for names. A wasm program can do all of it with the
WASI file calls the runner has, but wasi-libc's BSD sockets (`socket`,
`connect`) do not map to it, and nobody has run `/net` from wasm yet.
Networks: the QEMU board's LAN9118 (ssh, 9P, HTTP tested); on the Teensy,
Ethernet over the USB cable to a PC (emulator-tested; the board's own
Ethernet PHY has no driver).

**The idea.**

* `dial("tcp!host!port")`, `announce`, `listen` for C on wasm (a small
  file beside `lib/plcrt`, after Plan 9's dial and `lib/net/dial.ad`):
  `/net/cs` for the name, clone, `ctl`, `data`; first check that the
  runner's path_open passes the clone open through as it is.
* Modbus TCP client (and perhaps server) over it, as `plcrt` I/O sources:
  holding and input registers, coils, polled into the process image.
* A test on the QEMU board against a Modbus server on the PC side of the
  emulator's network.

**Related.** Slow network sources are the main reason for
[plc-task-groups.md](plc-task-groups.md).
