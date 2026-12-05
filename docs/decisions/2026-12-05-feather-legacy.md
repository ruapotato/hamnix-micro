<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# The Feather nRF52840 is retired (2026-12-05)

**Ruling (David, 2026-12-05):** the Adafruit Feather nRF52840 Express is
retired and classified as legacy. The only supported Feather build is the
tag `feather-legacy` (commit `b1e3d23`, annotated tag `725fa0e`), the last
tree with the Feather building and gated, with the old shell
`user/hamnix/hamsh_feather.ad`. Main no longer carries the board.

**Why:** hamsh became one language on the Python engine (lib/py), which
does not fit the Feather's 256 KB of RAM beside the kernel; keeping the
board meant keeping a second, frozen shell and a fourth test suite (Renode,
the nRF52 drivers, the stage-0 updater) for a board that is no longer the
target. The handheld is the Teensy 4.1 (v1) and an RT1062 board (v2).

**What it means on main:**

* Boards: QEMU `mps2-an500` (Cortex-M7), QEMU `mps2-an386` (Cortex-M4F),
  Teensy 4.1. The gate is `make test`, `make test-m4`, `make test-teensy`.
* Removed: the Feather board, the nRF52 drivers, stage-0 and the
  console-line updater (`tools/hmflash.py`, the overflow part, UF2), the
  Feather's tests and its Renode harness, Nordic's headers, the old shell.
* Kept: the USB stack and its class tests (the Teensy's), portable device
  files, the Cortex-M4F path in QEMU.
* The Feather's measurements and first-hardware records stay in the docs as
  history; [`../boards/feather-nrf52840.md`](../boards/feather-nrf52840.md)
  says how to check out, build and flash the legacy tree.
