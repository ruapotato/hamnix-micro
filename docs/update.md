<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Updating the system

**Teensy 4.1:** `make BOARD=teensy41 flash` (`tools/t41flash.py`). When the
Teensy runs Hamnix Micro on USB, the tool types `echo loader >
/dev/power/ctl` at its console and the board restarts into PJRC's
bootloader by itself; otherwise press the program button. Then
`teensy_loader_cli` writes `build/teensy41/hmicro.hex`. Details:
[`boards/teensy41-first-boot.md`](boards/teensy41-first-boot.md), section 2.

**QEMU boards:** nothing to install: `make run`, or the test scripts.

The console-line updater (stage-0, a flasher in the boot path, the
"overflow part" of `/bin` above the bootloader's limit, `tools/hmflash.py`)
was the Feather nRF52840's alone. The Feather is retired
([`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md));
that updater and its documentation are in the tag `feather-legacy`
(`docs/update.md` there).
