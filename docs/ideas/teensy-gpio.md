<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# The Teensy 4.1's pins as files: /dev/gpio and /dev/gpioev

Out of scope for the PLC work of 2026-12-21; noted for later.

**Today.** `docs/devices.md` ("Which board has what"): `gpio/*` and
`gpioev/*` exist on the QEMU boards (eight emulated pins, 0-1 and 2-3 wired
together) and existed on the retired Feather (its real pins, PWM, servo,
ADC, SPI); the Teensy 4.1 has none. Its drivers are the panel, touch, audio,
the SD card, a UART (`eia2`) and USB.

**Why it matters.** It is the one gap between the PLC runtime and real I/O on
this board: `lib/plcrt`'s I/O table maps `%IX`/`%QX` variables to files
(`/dev/gpio/N`, read `0`/`1`, written `0`/`1`), so with the driver the
PLC demo runs without `sim` and nothing on the PLC side changes.

**What it takes.**

* `/dev/gpio/N` on the RT1062's GPIO ports by Teensy pin number (the
  pin-to-pad table, the IOMUXC mux and pad settings, direction set by the
  first write as on the QEMU boards); pins in use by the panel, SD, audio,
  USB and LPUART5 refused.
* `/dev/gpioev/N`: edges by the port's interrupt (rising, falling, both),
  one line an event, for event-driven inputs.
* A register model under `tests/imxrt/models/` and a kit test, as for the
  board's other drivers; then the real board.
* Later: PWM (FlexPWM / QTimer), ADC, as the Feather had.
