<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Adafruit Feather nRF52840 Express: legacy

**Retired on 2026-12-05** (David's ruling: [`../decisions/2026-12-05-feather-legacy.md`](../decisions/2026-12-05-feather-legacy.md)).
The Feather (Nordic nRF52840, 64 MHz Cortex-M4F, 1 MB flash, 256 KB RAM)
was the first board Hamnix Micro ran on (0.7, 2026-11-28) and the
small-memory proving ground until then. Main no longer builds it.

The only supported Feather build is the tag **`feather-legacy`**
(commit `b1e3d23`): the last tree with the board building and gated
(`make test-nrf52` passed on `318bd2f`; the commits after it changed only
the Teensy's flash tool). It runs the old shell
(`user/hamnix/hamsh_feather.ad`, the 0.8 language), not the Python-language
hamsh of main.

## Building and flashing it

```sh
git clone https://github.com/ruapotato/hamnix-micro.git hamnix-micro-feather
cd hamnix-micro-feather
git checkout feather-legacy          # a detached HEAD: the legacy tree
make BOARD=feather-nrf52840 ADDER=../adder
```

The Adder compiler: the `cortex-m7` branch as it was on 2026-12-05 builds
it; a later compiler should too.

The first time (or to recover): double-tap the reset button and copy
`build/feather-nrf52840/hmicro.uf2` to the `FTHR840BOOT` drive. After that,
over the console cable without a button:

```sh
tools/hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2 build/feather-nrf52840/hmicro-overflow.bin
```

Console: UARTE0 on the header pins, board RX = P0.24, TX = P0.25, 115200
8N1, `picocom --flow x`; or the USB socket (CDC-ACM). In that tree,
`docs/boards/feather-nrf52840.md` is the full board page (pins, memory map,
the size limit, what ran on the real board), `docs/update.md` the
console-line updater (stage-0, the overflow part at 0xAD000) and
`make test-nrf52` the board's tests (register checks, Renode).

## What main kept from it

* The USB device stack and its class drivers (`drivers/usb/`, the Teensy's
  controller under it), and the USB class tests, which run against the
  Teensy now (`tests/usb/`, `tests/imxrt/usbsys.sh`).
* The device files the Feather's robot test exercised and no board on main
  registers yet: `drivers/adc`, `pwm`, `spi`, `uart` (the Teensy has all
  four peripherals).
* The Cortex-M4F path: `make test-m4` (QEMU `mps2-an386`: single-precision
  FPU, float64 in software through compiler-rt, the 8-region MPU).
* What the 256 KB board taught: the shell's growing arenas, the kernel
  heap's reserve, the measured stack sizes. The records of what ran on the
  Feather stay in the other docs (marked as such) and in [`../history.md`](../history.md).
