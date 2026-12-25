<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Hamnix Micro on the Teensy 4.1

**Status: first run on the real board on 2026-12-04**; what ran is at the
top of [`teensy41-first-boot.md`](teensy41-first-boot.md), which also has
the wiring and what to type. Since the Feather nRF52840 was retired
(2026-12-05) the Teensy is the only real board on main. How the system
works in general is in [`../handbook.md`](../handbook.md). The rest of
this page was written before the board arrived: every piece that could be
checked without the board was checked (section 6), and section 5 is the
order in which the first power-up was to find out what works.

| | |
|--|--|
| Board | PJRC Teensy 4.1: NXP i.MX RT1062 (Cortex-M7, up to 600 MHz), 8 MiB QSPI flash (W25Q64JV), 1 MiB on-chip RAM, microSD socket, PSRAM on the bottom pads (one or two chips, found at start) |
| Kit | ST7796 3.5" panel as a second console, CardKB keyboard: wiring and the first power-up in [`teensy41-first-boot.md`](teensy41-first-boot.md) |
| Build | `make BOARD=teensy41 ADDER=../adder` → `build/teensy41/hmicro.hex` (and `.elf`, `.bin`) |
| Checks | `make test-teensy ADDER=../adder` (optionally `PJRC_CORES=<checkout of PaulStoffregen/cores>`) |
| Console | LPUART6 = the Teensy's `Serial1`: pin 1 TX, pin 0 RX, 115200 8N1, 3.3 V |
| LED | pin 13 (the orange LED) |
| Modem line | LPUART5 = `Serial8`: pin 35 TX, pin 34 RX, 115200 8N1, 3.3 V, as `/dev/eia2`; RTS 36, CTS 37, DTR 41, RI 31, reset 40, supply switch 30 (GPIOs, words of `/dev/eia2ctl`). No pin is touched until the line is used. Model-tested only: [`../phone.md`](../phone.md) 3a |
| Call sound | SAI2 as the slave of the modem's PCM clock: pin 4 BCLK, pin 3 frame sync, pin 5 data in, pin 2 data out, through a 1.8 V / 3.3 V translator (section 1a). Untouched until the first `call on`. Model-tested only: [`../audio.md`](../audio.md) A.13 |
| Storage | the built-in microSD socket at `/sd` (FAT32) |
| USB | the micro-USB socket as a USB device (since 2026-12-04, model-tested only): the console's second line as `/dev/ttyACM0` on a PC, and the functions of `/dev/usb/ctl` (9p, drive, mtp, net with ssh, ecm); full speed; [`../usb.md`](../usb.md), section 8a |

## 1. What you need

- A Teensy 4.1 and a USB cable (power and programming).
- A **3.3 V** USB-to-serial adapter (FTDI, CP2102, CH340 ...) for the
  console. The Teensy 4.1's pins are not 5 V tolerant. The USB port is a
  second console line too (`/dev/ttyACM0`) since 2026-12-04, but that has
  never run on a board: keep the UART for the first boots.
- PJRC's Teensy Loader (part of Teensyduino) or `teensy_loader_cli`.
- Optional: a microSD card formatted FAT32 (SDHC; FAT12/16 are not
  supported by the FAT code).

## 1a. The modem's PCM pins (a call's sound; 2026-12-23, not wired yet)

The EG25-G Mini PCIe card's PCM pins on the Teensy's SAI2
(`soc/imxrt1062/pcm.ad`, the pins in `boards/teensy41/modem.ad`; checked
against NXP's `fsl_iomuxc.h` and PJRC's pin table by
`tests/imxrt/check_pins.py`). The card's PCM side is **1.8 V**, the
Teensy's pins 3.3 V (a 1.8 V high is below the RT1062's 3.3 V input
threshold, and 3.3 V into the card's 1.8 V pins is too much): a level
translator, three lines towards the Teensy and one away.

| Teensy pin | Pad | SAI2 | Direction | Card pin (Mini PCIe) | |
|--|--|--|--|--|--|
| 4 | GPIO_EMC_06 | TX_BCLK | in | 45 PCM_CLK | 2048 kHz, the card's |
| 3 | GPIO_EMC_05 | TX_SYNC | in | 51 PCM_SYNC | 8 kHz, a pulse one clock long |
| 5 | GPIO_EMC_08 | RX_DATA0 | in | 47 PCM_DOUT | what the other side says |
| 2 | GPIO_EMC_04 | TX_DATA0 | out | 49 PCM_DIN | the microphone (1b; silence without one) |
| GND | | | | any GND | common with the translator and the card |

- **Free on the kit**: not the microphone's (6, 20, 21: 1b), the panel's (8, 9, 26, 27, 38, 39, backlight 7),
  the touch's and CardKB's I2C (18, 19), the card's socket, MQS (10, 12),
  the console (0, 1), LPUART5 and the modem's lines (30, 31, 34-37, 40,
  41) or the LED (13). Pin 33 (SAI2's MCLK) is not used: the card makes
  the clock.
- **The translator**: one with a direction per line (three A-to-B, one
  B-to-A), 1.8 V on one side, 3.3 V on the other, good for 2 MHz: for
  example TI's SN74AXC4T774 (4 bits, a direction pin each). An
  auto-direction one (TXB0104) or a MOSFET board (BSS138) may also do at
  2 MHz but is less certain on a clock line. **Stock and price not
  checked**: David's to choose and order.
- **1.8 V**: the card has no 1.8 V pin; the translator's 1.8 V side needs
  a small regulator from 3.3 V (for example a 1.8 V LDO such as the
  AP2112K-1.8; stock not checked).
- **The card's pins 45-51** may not be reachable on a Mini PCIe to USB
  adapter (most wire only USB, the SIM and power): a breakout that brings
  out every pin, or wires on the socket ([`../phone.md`](../phone.md) 13 C).
- The first day with the card, step by step: [`../phone.md`](../phone.md)
  section 13 C.

## 1b. The microphone (2026-12-23, not bought or wired yet)

An I2S MEMS microphone on the Teensy's SAI1 receiver
(`soc/imxrt1062/mic.ad`, the pins in `boards/teensy41/mic.ad`; checked
against NXP's `fsl_iomuxc.h` and PJRC's pin table by
`tests/imxrt/check_pins.py`). What it does: [`../audio.md`](../audio.md)
A.12. Three signals and power, 3.3 V, no parts between:

| Teensy pin | Pad | SAI1 | Direction | PUI board's pad | Adafruit 3421's pin |
|--|--|--|--|--|--|
| 21 | GPIO_AD_B1_11 | RX_BCLK | out | SCK | BCLK |
| 20 | GPIO_AD_B1_10 | RX_SYNC | out | WS | LRCL |
| 6 | GPIO_B0_10 | RX_DATA1 | in, 100 k down | DATA | DOUT |
| 3.3V | | | | VDD | 3V |
| GND | | | | GND, **L/R** and **CONFIG** | GND and **SEL** |

- **L/R (SEL) to GND** puts it in the left slot, the one the driver takes:
  at 3.3 V it records silence (`signal none`), and left open anything. **CONFIG to
  GND** on the PUI board ("Pull to ground. The state of this pin is used
  at power-up").
- **3.3 V only**, never 5 V. Wires as short as the case allows (10 cm or
  less: the bit clock is 2.8 MHz), GND beside SCK. If the board has no
  capacitor at VDD, 0.1 uF from VDD to GND there. The 100 k pull-down the
  datasheets ask for on DATA is the Teensy pin's own.
- **The hole is on the back** (bottom port) of both boards: that side
  faces out, not covered or glued over, and away from the loudspeaker.
- **Why pin 6.** SAI1's usual input, pin 8 (PJRC's IN1), is the panel's
  reset, and its other pad, pin 38, the panel's chip select. The RT1062's
  SAI1 has four receive channels; channel 1 is on pin 6 (the pad's name in
  `fsl_iomuxc.h` is `SAI1_TX_DATA03`: one pin, transmit channel 3 or
  receive channel 1; its input's daisy chain is
  `SAI1_RX_DATA1_SELECT_INPUT`, and PJRC's Audio library receives there,
  `input_i2s_quad.cpp`). Channel 3 on pin 32 would do as well.
- **Free**: 6, 20 and 21 are not the panel's (7, 8, 9, 26, 27, 38, 39), the
  touch's and CardKB's (18, 19), the card's, MQS's (10, 12), the console's
  (0, 1), the modem's (30, 31, 34-37, 40, 41), its PCM's (2-5), PSRAM's or
  the LED's (13). Still free after it: 14-17, 22-25, 28, 29, 32, 33.
- Pins 20 and 21 stay as they are until the first recording or call; then
  they are clock outputs, also with no microphone wired.

**Which microphone.** Seen on 2026-12-23; nothing bought:

| | Part | Price | Stock that day | |
|--|--|--|--|--|
| **buy** | **PUI Audio DMM-4026-B-I2S-EB-R**, a 18 x 20 mm board with seven solder pads (2.5 mm apart, 0.9 mm holes) | $3.75 | [DigiKey](https://www.digikey.com/en/products/detail/pui-audio-inc/DMM-4026-B-I2S-EB-R/12315316): 241, status Active | 64 dB(A), 1.5 to 3.6 V, bit clock 2.048 to 4.096 MHz |
| or | Adafruit 3421 (SPH0645LM4H), 16.7 x 12.7 mm, holes for a pin header | $6.95 | [Adafruit](https://www.adafruit.com/product/3421): in stock; [DigiKey](https://www.digikey.com/en/products/detail/adafruit-industries-llc/3421/6691114): 2,897, Active | 65 dB(A), the same clocks. The board is sold, but its **chip is obsolete** at DigiKey: these are the last |

  Not the ICS-43434 (Adafruit 6049, $8.95, in stock): Adafruit's page says
  the chip is discontinued. The driver works with any of the three.

- **I2S, not PDM or analogue.** A PDM microphone (Adafruit 3492, $4.95)
  needs only two wires, but its 1-bit stream must be filtered down in
  software (as PJRC's `AudioInputPDM` does), more work for the processor
  and more code than this whole driver, for the same sound. An analogue
  one (an electret with a MAX9814) needs the ADC, a timer to pace it at
  PLL4's rate, and a quiet supply beside a modem that sends in bursts. I2S gives
  finished 24-bit samples over three wires.
- **What only the hardware can tell**: both boards' microphones change
  their data just after the bit clock's rising edge and the SAI samples on
  that edge, so it takes the bit before the change: a full clock of setup,
  and a hold time that is only the wires' and the chip's delay (7 ns or
  more by the SPH0645's datasheet, not given in PUI's; what the RT1062's
  input needs was not looked up). If recordings are loud noise instead of sound, look
  there first. Then: the gain that suits a voice, the hiss, how much of
  the loudspeaker it hears.

First sound, at the shell: `rec -t 3 -o /sd/x.wav` while speaking: it ends
with `peak N of 32767`, some thousands for a voice; `play /sd/x.wav`.
`the microphone gives no signal`: L/R not at GND, DATA not on pin 6, or no
3.3 V. [`../phone.md`](../phone.md) 13 C has it before a call.

## 2. Console wiring

| Adapter | Teensy 4.1 |
|--|--|
| RX | pin 1 (TX1) |
| TX | pin 0 (RX1) |
| GND | GND |

Do not connect the adapter's 5 V or 3.3 V output to the Teensy while it is
powered over USB. Then, for example: `picocom -b 115200 /dev/ttyUSB0`.

## 3. Flashing

```sh
make BOARD=teensy41 ADDER=../adder
teensy_loader_cli --mcu=TEENSY41 -w -v build/teensy41/hmicro.hex
```

then press the **program button** on the Teensy (PJRC: "Pressing the button
puts Teensy into programming mode. It is not a 'reset button'"). `-w` waits
for the bootloader to appear. `-s` (soft reboot) does not work: it asks
Teensyduino's serial firmware (`16C0:0483`) to reboot, and Hamnix Micro's
USB device is `1209:0001` and does not answer PJRC's request
([`../usb.md`](../usb.md), sections 2 and 7). The button works whatever
the system does with USB: PJRC's bootloader chip takes the RT1062 over. The Teensy Loader
GUI works the same way: open the `.hex`, press the button. After
programming, the loader restarts the board. The Teensy 4.1 has no reset
signal; to restart, power-cycle it.

The HEX file covers 0x60000000 to the end of the image (about 380 KB),
inside the 7936 KB the loader accepts (PJRC reserves the top 256 KB of the
flash for EEPROM emulation and the restore program).

**Recovery:** holding the program button for 13 to 17 seconds makes the
Teensy erase its flash and restore PJRC's LED-blink program (PJRC's Teensy
4.1 page). Nothing Hamnix Micro does can prevent that; a bad image cannot brick
the board.

## 4. What should happen at the first power-up

In this order. Each step tells you how far the boot got:

1. **The LED lights at once** (within milliseconds of power or of the end of
   programming). `board_reset_early` (boards/teensy41/vectors.S) turns it on
   before anything else. **If it never lights**, the boot ROM did not start
   the image: the boot header, the flash contents, or the image's entry.
2. **The banner on the console:**
   `Hamnix Micro 0.7 (milestone 7) -- ARM Cortex-M7, Teensy 4.1 (NXP i.MX RT1062)`.
   **If the LED is on but nothing arrives**, the code runs but the console does
   not: wiring, baud rate, the LPUART6 clock root or the pin mux. The kernel
   carries on regardless (a character that cannot be sent is dropped after
   10 ms), so step 5 still tells you whether the rest boots: slowly, as
   the boot report's ~1,500 characters then take up to 15 s.
3. The file system: either `sd: card of N MiB ...` (a card), or
   `sd: no usable card (error N at CMDm); /sd is empty until one is put in`.
   Without a card the latter is expected and harmless: the card is looked
   for again when a name on `/sd` is used (`namespaces.md`, "The card comes
   and goes"). Since 2026-12-14 these lines come late in the boot, from the
   init thread, after the USB line and the panel were started ("The card
   through a reset" below).
4. **The boot report**, for example (values are what the ROM leaves; these
   are the first real measurements of the board; since 2026-12-04 it is in
   `/dev/kmesg` only, and the measured lines need `T41_BOOT_MEASURE = 1`):
   ```
   clocks as the boot ROM left them (computed from CCM registers):
     PLL1 (ARM)  ...
     core/AHB    ...
     ...
   core clock measured (DWT cycles per SysTick ms): ...
   SYST_CALIB ...  FlexRAM GPR17 555AAAAB GPR16 ... GPR14 ...
   ```
   The two core-clock numbers should agree (one comes from the clock
   registers, the other from counting cycles against SysTick's 100 kHz
   reference). GPR17 should read `555AAAAB`. Then the core is taken
   through its four clock levels, each measured the same way, and left at
   600 MHz ([`../power.md`](../power.md)):
   `clock levels, measured (DWT cycles per SysTick ms): 6000 3960 1320 240 (x 0.1 MHz); core at 1250 mV`.
   Other numbers there, `TIME-OUTS`, or `clock: scaling off` mean the
   clock code met something the models did not have: the board still runs
   (at whatever clock the line names).
5. **The LED starts blinking once a second**: the scheduler runs (a kernel
   thread toggles it every 500 ms).
6. **The shell**: `hamsh — Hamnix shell. Type 'help'.` and the prompt
   `hamsh$ `. Try `ls /bin`, `echo hi | wc`, `ls /sd`.

**A fatal error** prints the fault report on the console and then, instead of
resetting, the LED repeats N short flashes and a pause, N being the exit
code (3 for a fault before the scheduler, the code of `hmicro_exit`
otherwise). `halt` resets the board (exit status 0).

## 5. Bring-up checklist (UNTESTED items, in the order to check them)

| # | Item | How to see it | What it rests on now |
|--|--|--|--|
| 1 | The boot ROM accepts the FCB/IVT/boot data and jumps to `Reset_Handler` | LED on | check_boot.py: 47 checks against NXP's structures; the FCB is word for word PJRC's Teensy 4.1 FCB |
| 2 | FlexRAM reconfiguration (GPR17/16/14) before the stack is used | reaching step 2 at all; GPR17 in the report | PJRC's start-up does the same three writes; the bank word is checked against the linker script |
| 3 | `.data` copy from flash, `.bss`/`.xbss` cleared in DTCM | the banner (strings are in flash, but the console state is in `.bss`) | same code as QEMU, different addresses |
| 4 | Watchdogs, SysTick, NVIC reset, I-cache on (`imxrt1062_system_init`) | the system stays up longer than 16 s (WDOG power-down counter) | follows NXP's `SystemInit` |
| 5 | LPUART6: clock root on the 24 MHz oscillator, clock gate, pins 0/1, 115200 | readable banner | driver tested against a register model; constants, gate and pin mux checked against NXP's files and PJRC's pin table |
| 6 | Console input by interrupt (IRQ 25) | typing at the prompt echoes | vector-table entry checked; the handler sequence tested against the model |
| 7 | SysTick on its 100 kHz reference; the scheduler tick | LED blinking at 1 Hz (measure it: 500 ms on, 500 ms off) | PJRC's start-up uses the same reference at 100 kHz |
| 8 | The ROM's clocks | the boot report; compare with a scope on a pin if in doubt | clock arithmetic tested with PJRC's 600 MHz settings and others |
| 9 | MPU: the plan, the regions over FlexSPI2 and SEMC | no fault at start; a process that faults is reported (`ptest peek 20000000`) | same MPU code as QEMU (where isolation is tested), regions per board |
| 10 | Program loading into OCRAM, I-cache invalidated after loading | `ls /bin` runs (every program is loaded, then executed) | loader tested in QEMU; I-cache invalidate is the ARM-documented sequence |
| 11 | The shell in a 448 KB block, programs beside it | the prompt; `ls /bin \| grep h \| head -2 \| wc` | the exact Teensy binaries run in QEMU in the Teensy's memory map (tests/imxrt/t41mem.sh) |
| 12 | uSDHC1 root (PLL2 PFD0 = 396 MHz / 2), pads, card identification | `fat: mounted`; `ls /sd`, `cat` a file | the uSDHC and SD driver passed 21 checks per card against QEMU's own uSDHC and SD card models; pads and clock as SdFat on the Teensy 4.1 |
| 13 | Writing the card | `cp /sd/X /sd/Y`, check on a PC | write path tested against QEMU's card model, written blocks checked from the host |
| 14 | LPI2C1 on pins 18/19 (`t41_i2c_init`) | a device answering (not used at boot) | driver tested against a model, both NACK behaviours |
| 15 | LPSPI4 on pins 10-13 (`t41_spi_init`) | a logic analyser (not used at boot; pin 13 is then no longer the LED) | driver tested against a model |
| 16 | The TRNG behind `/dev/random` (`soc/imxrt1062/trng.ad`, started at boot) | `head -4 /dev/random \| od` prints hex, different every time; `ssh -K` gives no warning | driver tested against a register model (six checks: set-up, ENT word order, block boundaries, ERR, a dead TRNG); sequence as PJRC's core (reset defaults in program mode, then SAMP_MODE 2) |
| 17 | PSRAM: FlexSPI2 set-up, the chips found, the start-up test (`soc/imxrt1062/psram.ad`) | `psram: N chip(s) ... test passed; X MB for the kernel (pipes, 9P, files), Y MB of program memory`; `cat /proc/meminfo` (Ext lines), `free` | the FlexSPI2 register model (sequence, LUT, probe of one or two chips of either make, a chip left in QPI mode) and PJRC's values one by one (kittest.sh); PJRC's start-up runs the same sequence on every Teensy 4.1 |
| 18 | The data cache on, RAM write-back (`dcache_enable`, `MPU_RAM_ATTR`) | `cache: ... data cache on`; `memory speed` lines plausible; programs loaded from the card run (the clean before the I-cache invalidate) | a model of the M7's cache registers (the enable and clean sequences); never on a core: the first thing to switch off (`T41_DCACHE`) if anything is odd |
| 19 | Programs in PSRAM; programs from the card (`/sd/bin` on `PATH`, the board note) | `cat /proc/blocks` with flick open (it is in `psram`); `cp /bin/uname /sd/bin/u; u`; a program built for another board refused with its reason | QEMU with a stand-in for the PSRAM below the arena (t41mem.sh, kitsys.sh) |
| 20 | The USB device (`soc/imxrt1062/usbdc.ad`): enumeration, the console on `/dev/ttyACM0`, the program button still entering the bootloader, the functions, the cache with DMA | the eleven steps at the end of section 8a of [`../usb.md`](../usb.md) | a register model of the controller and PHY: the driver alone (usbdctest.sh, 52 checks) and the whole system with a Python host and the Feather's class tests (usbsys.sh) |

## 6. What was checked without the board, and what was not

Checked (`make test-teensy`, logs in `build/imxrt/`):

- **Boot header** (`tests/imxrt/check_boot.py`): the FCB, IVT, boot data and
  vector table decoded from the linked image against the structure
  definitions in NXP's `evkmimxrt1060_flexspi_nor_config.h` and
  `fsl_flexspi_nor_boot.h` (offsets computed from the C structs and compared
  with NXP's own offset comments), the read sequence decoded instruction by
  instruction, the HEX file against the binary, every load address in
  flash, the FlexRAM word against the linker's layout, and the FCB against
  PJRC's.
- **Register constants** (`check_regs.py`): every upper-case constant of the
  i.MX RT Adder code against `MIMXRT1062.h` and `fsl_clock.h`, or marked
  `unchecked:` with a reason. It found a wrong clock-gate shift.
- **Pins** (`check_pins.py`): every pin-mux call against NXP's
  `fsl_iomuxc.h` tuple and PJRC's Teensy 4.1 pin table; every pad-control
  value composed from the header's field masks. It found a wrong I2C pad
  value.
- **uSDHC + SD card** (`usdhc_qemu.sh`): the unchanged drivers against
  QEMU's i.MX uSDHC model and SD card model (written by QEMU's developers,
  so not my reading of the manual), SDSC, SDHC and no card.
- **LPUART, LPI2C, LPSPI, GPIO, IOMUXC, clock arithmetic** (`drvtest.sh`):
  against register models I wrote from the reference manual. That proves
  the drivers do what my reading of the manual requires, not that my reading
  is right. They found three driver bugs. The TRNG (`/dev/random`) is
  tested the same way (`tests/imxrt/models/trng_model.ad`).
- **Memory** (`t41mem.sh`): the exact `/bin` of the Teensy image, the
  Teensy's tmpfs size, in QEMU with the Teensy's kernel heap (176,176 bytes)
  and program arena (704 KB at a 1 MB boundary), through the shell session
  of `make test`: 26 checks, including a four-stage pipeline beside the
  shell, a 40,000-byte file copied card -> tmpfs -> card, a script run with
  `source`, 12 pipelines in a loop, and a second shell refused cleanly
  (ENOMEM, status 12). This test found two problems that would have stopped
  the board: the general heap's in-band headers made a 448 KB block at the
  arena's start impossible (no shell at all), and page-aligned tmpfs chunks
  fragmented the kernel heap until no program could start after a 40 KB
  file was written. Both are fixed (`mm/parena.ad`, `mm/page_alloc.ad`).

Not covered by anything here: the boot ROM's acceptance of the image, the
clocks the ROM leaves, FlexRAM behaviour, pin electrical behaviour (drive,
pull-ups, levels), all timing (baud rate on the wire, I2C/SPI clocks, SD
clock and its signal integrity), the real LPUART/LPI2C/LPSPI behaviour
where the manual is ambiguous, cache effects (the D-cache is off; the
I-cache is on), interrupt latency, and every real card's behaviour.

## 7. Memory

| Region | Address | Size | Use |
|--|--|--|--|
| Flash | 0x60000000 | 7936 KB usable | boot header, code, constants, the programs of `/bin` (read in place) |
| ITCM | 0x00000000 | 32 KB | the first 4 KB is the null-pointer guard; unused |
| DTCM | 0x20000000 | 288 KB | kernel `.data`/`.bss` (~40 KB, 25 KB of it the thread table), tmpfs table (44 KB), stacks (18 KB), kernel heap (172 KB): kernel stacks of threads and processes (6 KB each: 5 KB above the guard, 2.6 KB the deepest use measured), pipes, **the data of files in `/`** |
| OCRAM | 0x20200000 | 704 KB | the program arena (OCRAM2 512 KB + 6 FlexRAM banks as OCRAM) |

The shell (with the sizes in `boards/teensy41/shell.ad`) is
192 KB of code, 89 KB of static data and a 32 KB stack (313 KB), plus its
arenas, which are a heap that grows and shrinks
([`../shell-memory.md`](../shell-memory.md)): a block under a 512 KB MPU
region, which must start at 0x20200000 and may grow to 448 KB, 7/8 of the
region (`GROW_hamsh` in `board.mk`). Until version 0.8 the block was
always 448 KB (219 KB of fixed tables). That leaves at least 256 KB for
the programs it runs; `grep` (with the sizes in `progs.ad`) is the
largest at 192 KB.

Consequences, each a limit of this board without PSRAM:

- **One shell.** A second `hamsh` (a script run as `hamsh FILE`) does not
  fit; `source FILE` runs a script in the running shell.
- **Files in `/` (tmpfs) share the kernel heap** with kernel stacks: a few
  tens of KB of files in `/tmp` is the practical limit (a file is at most
  256 KB by `boards/teensy41/config.ad`). Large files belong on `/sd`.
- The shell's limits are 1/16 of Hamnix's (256 AST nodes and values, 8 KB of
  strings, 256 tokens per input line, 4 lines of history): enough for
  interactive use and short scripts; a long script can hit "arena
  exhausted".

**PSRAM** (an 8 MB APS6404L on the Teensy 4.1's pads, on FlexSPI2 at
0x70000000) removes the second and the size of programs as limits: since
2026-12-03 it is program memory and file data (the section at the end of
this page). It is **not required** for the shell and the coreutils at the
sizes above; it **is** required for the compiler on the device
(milestone-3 report, section 14) and for anything with a working set
beyond ~256 KB.

### Milestone 4 update

The image is 463,944 bytes of text, 2,400 of data, 101,424 of bss; 33
programs. `vi` holds 1024 lines of 127 characters here and `sort` 256 lines
(`boards/teensy41/progs.ad`). Not on this board yet: tickless idle and suspend (the hooks
say "not supported": SysTick here counts a 100 kHz reference; a GPT would be
the time base), hardware console flow control (no RTS on the three-wire
cable; since 2026-11-29 the console sends XOFF when its input ring is half
full and, nearly full, stops taking bytes from the LPUART without leaving
its interrupt asserting: tested against the LPUART register model only), the display and keyboard stacks (no driver for a real panel or the
scanner's bus). Nothing new was exercised for this board beyond the build
and its existing checks.


### Programs in place, PSRAM, the kit (2026-11-29)

* **Programs run in place from flash** (`PROG_ABI := rwpi`, as on the
  Feather): `/bin` is a ROM table on a 128 KB boundary (0x60060000 in this
  build), opened read-only and executable to processes by MPU region 4. A
  process's block holds only its stack, data and heap. Measured in
  `t41mem.sh` (QEMU, the Teensy's memory map, the same binaries): the shell
  at the prompt is a **160 KB** block (before: 192 KB of code + 89 KB of
  data + 32 KB of stack = 313 KB at least, in a 448 KB block), the program
  arena has 534 KB of its 704 KB free at the prompt, and **a second shell
  fits** beside the first (`hamsh FILE`, which before failed with ENOMEM).
  `crel` (a test of PIE relocations) is not built here.
* **PSRAM** (`soc/imxrt1062/psram.ad`): 8 or 16 MB chips, one or two; half
  for file data, half as a second program arena
  ([`teensy41-first-boot.md`](teensy41-first-boot.md) section 4).
* **Panel and keyboard**: the ST7796 on LPSPI3 as a second console (80 x 24,
  colour), `/dev/screen/ctl` and `/dev/screen/text`; the CardKB on LPI2C1 as
  console input; LPI2C1 is now the controller behind `/dev/i2c/0`.
  **On the real panel since 2026-12-11**: the console shows, after a fault
  the models had not caught. The panel's chip select (pin 38) is a GPIO of
  the display driver, low from a command through its parameters and pixel
  data, and the LPSPI sends plain frames (8-bit for commands, 32-bit
  transmit-only for pixel data); with the LPSPI's own chip select no
  parameter and no pixel reached the panel. At its start the driver reads
  the pixel format and MADCTL back (pin 39, at 1 MHz) and says `panel: read
  back colmod 0x55 madctl 0x28 (ok)` in `/dev/kmesg`; `/dev/screen/ctl`
  shows the same, and `wide off` there sends pixel data as bytes. The
  record, the wiring by the module's labels and what is still unverified:
  [`teensy41-first-boot.md`](teensy41-first-boot.md). The bus code is
  `boards/teensy41/panel.ad`; the test images run that same file against
  models that mind the chip select.
  **The boot splash** (2026-12-17, emulator only): when the panel comes up
  (about 0.39 s after the reset: its reset and wake-up are 386 ms of
  waits), it shows the Hamnix logo with "Hamnix Micro" under it, white on
  black, instead of the console's text, until flick draws its first frame
  (`drivers/display/ccon.ad`). The picture is drawn in place of the black
  fill the panel had before, row by row in one window: the same 307,200
  bytes on the bus, so no time is added there (in the kit emulator the
  boot to flick's first frame went from 506.8 to 507.1 ms of guest time:
  the logo's decoding). At runlevel 3 the boot shell has entered its level
  before the panel is up, and the console shows at once, as before; the
  splash also ends at a key on the CardKB, at the boot shell entering any
  level but 5 (`init 3`), and at a write to `/dev/screen/ctl` (whose `splash`
  shows it again; the file reads `splash 0` or `1`). The logo is
  `docs/img/logo.svg`, made into 1,631 bytes of runs, 1 bit a pixel, 168 x
  240, at build time by `scripts/logo2c.py` (with `rsvg-convert`).
  `grep boot: /dev/kmesg` has `panel: the boot splash drawn` and `draw: the
  first frame drawn`.

  ![the boot splash on the ST7796 model](../img/flick-boot-splash.png)
  What the panel model shows is saved as a picture: `make test-teensy`
  writes every `dump_panel("tag")` of `tests/imxrt/kittest_main.ad` as
  `build/imxrt/kit/<tag>.png` (`tests/display/rgb565png.py`), for example

  ![the console on the ST7796 model](../img/teensy-panel-console.png)
* **Touch**: the panel's FT6336U (I2C 0x38, on pins 18/19 with the CardKB),
  polled every 20 ms by a thread (`drivers/input/ft6336.ad`; its INT pin is
  not wired on the kit). `/dev/mouse` gives one line an event, in Hamnix's
  absolute form `X Y BUTTONS 0 1` (screen pixels, 1 while touched, 0 at
  the lift), and waits when there is none; `/dev/touchctl` shows the chip
  and maps the touch's portrait frame to the landscape screen (`swap 1` by
  default; `flipx`, `flipy` if the glass turns out mirrored on the board).
  Tested against a register model of the chip on the LPI2C model
  (`tests/imxrt/models/ft6336_model.ad`). On the real chip since
  2026-12-11: it answers (chip 0x64, vendor 0x11) and events arrive, **once
  the module's CTP_RST pin is tied to 3.3 V**; coordinates and orientation
  are not checked there yet. `/dev/touchctl`'s `errors` are polls the chip
  did not answer (one is only counted; five in a row and the chip is looked
  for anew), `dropped` events pushed out of the ring of 16 unread.
* **`/dev/draw`** (graphics stage b, first step: [`../graphics-plan.md`](../graphics-plan.md)
  4.4): a display list in Hamnix's scene grammar (`fill`/`rect`, `stroke`,
  `text`, `glyphs`, colours `#RRGGBB`) written to `/dev/draw/scene` and
  shown at `echo commit > /dev/draw/ctl`, drawn into the panel's own memory
  in bands of 16 rows; only the ops that changed are drawn again; `echo
  console > /dev/draw/ctl` gives the screen back to the console. 26 KB of
  kernel heap from the first use. Tested in the kit test, picture
  `build/imxrt/kit/draw.png`.
* **LPSPI clock root**: 132 MHz (was 66), the reference manual's limit.
* **First-boot LED stages**: 2, 3, 4 flashes after the RAM set-up, the
  console and the kernel; off since 2026-12-04 (`T41_STAGE_FLASHES = 1`
  for bring-up), with the boot measurements (`T41_BOOT_MEASURE`): the boot
  is about 0.15 s instead of 5.7 s ([`teensy41-first-boot.md`](teensy41-first-boot.md#the-boots-time)).

## 8. Notes for the HackerSlide board (i.MX RT1176)

`soc/imxrt/` (LPUART, LPI2C, LPSPI, GPIO, uSDHC, IOMUXC call form, delay)
is meant to be shared. `check_regs.py --compare` against NXP's
`MIMXRT1176_cm7.h` (same SDK commit): 182 of its constants are identical
there, none differ; the RT1176's uSDHC has two registers more
(`STROBE_DLL_CTRL/STATUS`) and **no burst-length fields in WTMK_LVL**
(`RD_BRST_LEN`/`WR_BRST_LEN` are absent from its header: write 0 there on
the RT1176). The LPUART, LPI2C, LPSPI and GPIO register blocks are identical
in layout.

Not shared, per SoC (a `soc/imxrt1176/` next to `soc/imxrt1062/`): the clock
controller (the RT1176's CCM has `CLOCK_ROOTn` registers and LPCG gates, not
CCGRs and CSCDRs), IOMUXC pad names and pad-control bits, FlexRAM control
(GPR registers differ), the watchdog set, the boot header's flash
configuration, the vector table length, and the M7's maximum clock for
`delay_init` (1000 MHz).


### Power (2026-12-02; emulator only)

[`../power.md`](../power.md) has it all. In short: the core clock in four
levels (600, 396, 132, 24 MHz; PJRC's `set_arm_clock` order with the
DCDC), chosen by the kernel's governor; **GPT1 is the scheduler's tick**
and the delays' microsecond clock (SysTick stops in WAIT mode), with
tickless idle and WAIT mode (ERR050143's workaround) in idle; the
backlight on pin 7 is now FlexPWM1's output (dimming), the panel's
controller sleeps when Flick blanks the screen, the touch panel goes to
its monitor mode. Checked against register models that check the order of
every write (`tests/imxrt/pwrtest.sh`), never on a board. The boot report
gains the measured clock of each level; `cat /dev/power/ctl` shows the
clock, WAIT entries and an estimated current.


### PSRAM as program memory, programs from the card (2026-12-03; emulator only)

* **PSRAM** (`soc/imxrt1062/psram.ad`, set up as PJRC's
  `configure_external_ram`, now including SION on its pads): 0, 8, 16 or
  32 MB found at start. After the start-up test a quarter is the kernel
  heap's second pool (pipe rings, 9P messages, file data: handbook 5.3b;
  emulator only), the rest the program arena's second range
  (`mm/slab.ad kmem_add_ext`). Placement (`kernel/proc.ad _place`): a block
  that is or may grow to 128 KB, and flick, play and edit (`EXTMEM_` in
  `board.mk`), go to PSRAM first; the shell (`FASTMEM_hamsh`) and small
  commands to the 704 KB of OCRAM; either falls back to the other.
  `/proc/meminfo` has `ExtRAM`, `ExtArena*`, `KernelExt*`; `/proc/kheap` the kernel heap by class and pool; `free` a row per
  pool; `/proc/blocks` says where each process is.
* **The data cache is on** (it was off): OCRAM and PSRAM write-back,
  write-allocate (`MPU_RAM_ATTR`), TCM uncached; loaded code is cleaned out
  of it before the I-cache is invalidated. The boot report measures both
  memories with the cache off and on. `T41_DCACHE = 0` turns it off.
* **Programs from the card**: `PATH` is `/bin:/sd/bin:/n/flash/bin`; `cp prog
  /sd/bin/` installs a program (`build/teensy41/user/prog`). A program's
  file carries a note naming its board; one without it, or for another
  board, is refused with the reason (`exec: built for feather-nrf52840,
  this is teensy41`). Its code is loaded into RAM (OCRAM or PSRAM);
  `/bin` still runs in place from flash.
* Tested: the FlexSPI2 and cache register models (kittest.sh); QEMU with
  the Teensy's memory and a 7 MB PSRAM stand-in just below the arena
  (QEMU has no memory at 0x70000000): `t41mem.sh` with and without it, and
  the kit system test (`kitsys.sh`) with it, flick and play running from
  it.
* Costs (against main before it): the kernel's code 8,736 bytes more
  (500,328 -> 509,064: the cache routines, the boot report's speed test,
  the arena's second range, the program note check, `/proc/blocks`), its
  RAM 24 bytes more; every program 40 bytes more (its note), `/bin` 6,992
  bytes in all.

### The Python engine's heap in PSRAM (2026-12-05; emulator only)

* A process may have a **second segment** (`hmicro_seg`, system call 530;
  handbook 5.3a): a block of its own beside the one it was loaded into,
  under MPU region 10 (region 4 is the `/bin` window here). The shell
  stays in on-chip RAM (`FASTMEM_hamsh`); when its block cannot grow for
  the Python engine, the engine's heap moves to the segment, which goes
  to PSRAM (up to `SH_PY_SEG`, 16 MB). The board measurement of
  2026-12-05 (`tests/pycompat/bench/teensy`) had b4, b6 and b7 run out of
  heap in a second shell (`hamsh FILE.py`) with 24 MB of PSRAM free.
* Tested in QEMU with the Teensy's memory and the PSRAM stand-in
  (`t41mem.sh`: `ptest seg`, a second shell's 1.2 MB list in PSRAM; the
  benchmarks with `bench.py --check` in that image, a step of `make
  test-teensy`).

### The USB device controller (2026-12-04; emulator only)

* `soc/imxrt1062/usbdc.ad`: USB1 (ChipIdea) as a USB device behind the
  portable core's controller interface (`drivers/usb/dc.ad`), so the
  Teensy has what the Feather has: `usb`, `/dev/usb/ctl`, `/etc/usb.conf`,
  the functions serial, 9p, drive, mtp, net and ecm, netd and ssh on
  `/net/ether0`. Full speed (forced; why, and what high speed would take:
  [`../usb.md`](../usb.md), section 7). IDs `1209:0001` as on the Feather,
  not PJRC's. The serial number is the RT1062's unique id (OCOTP).
* The board: the console's second line on USB (`CONSOLE_USB` in
  `board.ad`, as the Feather's), USB_OTG1 at IRQ 113, `usb_init` at the
  end of `board_late_init` (after the data cache is on), `usb`, `usbdisk`
  and `mtpd` in `/bin`; `board_halt` lets the USB line's last output go
  before a reset.
* Memory: DMA buffers and the queue heads. The kernel's are in DTCM
  (never cached); programs' buffers in OCRAM, PSRAM or flash are cleaned
  before the controller reads them and cleaned, invalidated and
  invalidated again around its writes; an OUT buffer not on a cache line
  goes through a 64-byte bounce buffer (section 8a of usb.md).
  `soc/imxrt1062/dmamap.ad` says what is cached.
* The program button and Teensy Loader keep working (usb.md, section 7);
  the soft reboot does not.
* Memory budget: `usb set serial drive mtp net` starts usbdisk (64 KiB RAM
  disk), mtpd and netd beside the 448 KiB shell. With PSRAM that fits;
  on-chip alone it does not: in the emulator without the PSRAM stand-in
  the shell's next program was refused (ENOMEM) and mtpd's files ran out
  of kernel heap. A Teensy without PSRAM should offer one or two of those
  functions at a time.
* Tested: `make test-teensy` steps `usbdc` and `usbsys` (usb.md, section
  6); never on a board.
* Costs: the kernel's code +30.0 KB, `.bss` +2.2 KB (so the kernel heap,
  what DTCM leaves, 182,592 -> 180,304 bytes), and 1.5 KB of that heap
  while the system runs (usb.md, section 5).

### The card through a reset (2026-12-14; emulator only)

The card keeps its 3.3 V while the processor is reset (the program button,
`halt`, `halt loader`, a fault), and its state with it. A reset in the
middle of a write leaves it receiving blocks that never come (the "rcv"
state of the SD specification) or programming, with DATA0 held low; the
next boot's first commands then meet a card that is not idle.

* **At the boot** (`drivers/sd/sd.ad`, `_sd_recover`): after the
  controller's reset (SYS_CTRL RSTA) and its 80 clocks, and before CMD0,
  the driver sends CMD12 (STOP_TRANSMISSION; a card in a transfer answers
  and leaves it, any other ignores it), then waits for DATA0 to go high, one
  second at most, with 80 clocks every millisecond; if the card was busy and
  had not answered, CMD12 once more. Only then CMD0 and the identification
  as before. A card just powered costs one unanswered command more (160
  microseconds at 400 kHz).
* **What it says.** A card that was found busy or in a transfer:
  `sd: the card was left in a transfer (it answered CMD12), DATA0 low for N ms more: recovered`
  (or `left busy, ...`), before the `sd: card of ...` line. A card that
  keeps DATA0 low for the whole second:
  `sd: a card holds DATA0 low and does not let go (1000 ms waited): no /sd until it does, or after the power was off`,
  once; the boot goes on without `/sd`, and while the card does that,
  looking for it again (every second while `/sd` is used) costs a
  millisecond, not a second. `grep sd: /dev/kmesg` shows all of it.
* **A busy card is not a pulled card, and a card that never finishes does
  not take the system with it** (2026-12-24; emulator only, written after
  the real card was lost to the first and then hung the console with the
  second). A card answers CMD13 while it programs, and a real one that has
  been written a lot is busy with its own housekeeping for a second and
  more when it chooses. The driver gave a busy card half a second, called
  the write failed, sent it a CMD12 it had no use for and took it for
  pulled. Now:
  - a card that answers CMD13, or holds DATA0 low, is there;
  - after every write, and after a read or write that failed, it is waited
    for until it is back in the transfer state: 60 s (8 s until
    2026-12-25, with the locks held; see the next point), asking
    every 100 us and after 100 ms every millisecond; nothing but CMD13 is
    sent meanwhile (and CMD12 to a card found in a transfer that broke
    off). A write whose data was sent and whose card is still busy is not
    sent again; one that failed otherwise is tried once more;
  - CMD12 goes out as an abort command (it does not wait for the data
    line it is meant to free);
  - when the wait runs out the card is **hung**: every read and write fails
    at once, with no command and no wait, so the shell and everything
    that is not on the card go on. `/sd` and `/n/card` answer "the card is
    busy and does not answer"; `/dev/kmesg` has one line. While `/sd` is
    used the card is probed, once a second at most (CMD13; CMD12 if it
    says it is in a transfer, or says nothing and holds DATA0): when it
    is in the transfer state again it is back, with its file system as it
    was (`sd: the card answers again, after N s`); when it answers
    nothing and holds nothing it was pulled.
* **A slow card keeps nobody but those who need it** (2026-12-25;
  emulator only; the real card had begun to take 15 to 30 s for every
  small write). Past the first tenth of a second the driver waits for a
  busy card with nothing held: between two questions to the card (CMD13,
  every 5 ms) it lets go of the card's lock and of the file system's and
  sleeps (`kernel/block/blk.ad` `blk_wait`, `fs/hvfs.ad` `_card_pause`).
  The shell, `/bin`, `/tmp`, the network and everything else that is not
  on the card go on meanwhile. Whoever else wants the card waits the same
  way, with nothing held, behind the one whose write the card is busy
  with, each in its turn; nothing but that one's CMD13 reaches a card
  that programs. Ctrl-C (or a kill) ends any of these waits: a writer's
  write fails with an I/O error and the card is waited for by whoever
  needs it next; a waiter's request fails with "interrupted (the card was
  busy)". The wait is 60 s before the card is called hung (it was 8 s,
  with the file system's lock held for all of them).
  Still with the locks held: the first 100 ms of every busy. A shell
  whose home is on the card writes its history line there at every
  command, and waits for the card like any other writer.
* **`halt` waits for a card that is still writing** (2026-12-25): no new
  command to the card begins once `halt` (or the loader's reset) has
  started, the write under way is let finish, and the card is asked until
  it is done, 60 s at most (`halt: the card is still writing: waited for
  (60 s at most)`, then `halt: the card is done, after N ms`). Until then
  the card's lock was waited for 3 s and the reset went on, into a write
  that a slow card had not finished.
* **`/dev/sd/ctl`** never sends the card anything. Its `state` line says
  `busy since N s` for a hung card, and the driver adds its notes: `card
  ready | unsettled | hung`, `card CMD13 last said: prg (state 7, status
  0x...), DATA0 then 0 now 0` (the state the card last reported: tran 4,
  data 5, rcv 6, prg 7; or `no answer`), `card last failure: CMDn error
  -E`, and `card waits over 100 ms N longest ms M retries R hung H probes
  P recoveries at boot B`.
* **Every wait is bounded** (each is a count of microseconds: 100 ms for
  a command or a line, 10 s for a data block, 100 ms for a busy with the locks held, 60 s (asleep) for a
  card to be ready again, a second for ACMD41 and for DATA0 at the boot). None runs with
  interrupts masked: the card code is a thread's, and the USB controller
  is served by its interrupt meanwhile.
* **The card is looked at after the boot's first part**, by the init
  thread (`fs/hvfs.ad`, `vfs_card_boot`; `boot: N us init: the card looked
  at (/sd)` in `/dev/kmesg`), not in `kernel_init` as until now: the USB
  line, the panel and the scheduler are started first, whatever the card
  does. `/sd`, `/n/card` and the card's `/home` are there before the shell,
  as before.
* **The system's own resets leave the card idle.** `halt`, `halt loader`
  and `echo loader > /dev/power/ctl` first let the command to the card that
  is under way end and keep any other from beginning
  (`kernel/block/blk.ad`, `blk_quiesce`: the block layer's lock, waited for
  3 s at most); `halt` commits `/n/card` before that. The caller goes to
  priority 1 for it, so it is the first the lock is handed to. (When this
  was written the kernel's locks were not handed over: a program that
  writes the card in a loop holds this one nearly all of its time and took
  it again at once, and a waiter of the same priority did not get it in
  3 s; any other program that wanted the card meanwhile waited as long.
  Since 2026-12-14 a lock goes to the longest waiter of the highest
  priority at unlock, `kernel/sync.ad`, and such a waiter has it after the
  one command under way: the kernel tests' `mutex: handed over` checks,
  and `test_quiesce` passes with the priority left alone too.) The program
  button and a fault cannot ask: the recovery above is for them.
* **Tests** (`make test-teensy`): `sdtest` (the drivers against
  `tests/imxrt/models/usdhc_model.ad`: a card left in a multi-block write
  or read, one that hears only CMD12 there, one busy and deaf for 300 ms,
  one that needs clocks to finish, one stuck for ever, an empty socket,
  the controller left busy) and `sdsys` (the Teensy's image and card code
  over that model: the boot with each of those cards, and `halt` typed
  while a program writes the card: the reset finds the card idle); in
  `make test`, the kernel test's `test_quiesce`.
* **Cost** on the Teensy: 1,456 bytes of code, 40 of `.bss`.
* **Not known**: what real cards do. The model is this tree's reading of
  the specification with the behaviours cards are reported to have; no
  card was looked at with an analyser. The board has to say whether the
  recovery line ever appears and whether a reset in a write was what left
  the USB port dead on 2026-12-14 (the old driver, against the model, did
  not hang: it reported no card within milliseconds).

