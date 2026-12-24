<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Drivers as files

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status (version 0.7): emulator-tested. On the real Feather nRF52840
(2026-11-28) `/dev/gpio` listed its files and a write to `blue` read
back, and a GPIO file was written from a PC over 9P; the blue LED and
the user button were then confirmed by eye. No header pin has been
checked. Everything else
here drives emulated devices. See also [`handbook.md`](handbook.md),
section 8, and [`tour.md`](tour.md), step 5.

A Hamnix Micro driver is not reached through
a system call of its own. It puts files under `/dev` (the server `#c`), and
a program, or a line typed at the shell, reads and writes them. This is
Plan 9's way and what Hamnix's `dev*.ad` files do; the tree itself is
Hamnix Micro's.

```
hamsh$ ls /dev
console  null  zero  consctl  power  i2c  mux  wctl  plumb  model  sht4x  gpio  eia1  eia2  screen  keys
hamsh$ cat /dev/sht4x/temperature
24.998
hamsh$ echo 1 > /dev/gpio/2
hamsh$ cat /dev/gpio/3
1
```

(`ls` prints one name per line; the QEMU boards are shown. Which files
exist depends on the board, below.)

## The files

| File | Read | Write |
|--|--|--|
| `/dev/console` (`cons`), `null`, `zero` | as before | as before |
| `/dev/consctl` | | `echofilter off`, `echofilter on`: the console's filter for a PC port that echoes the output back ([`handbook.md`](handbook.md), section 12; default on). `rawon`, `rawoff` (Plan 9's), `wireon`, `wireoff`: the console's mode. In wire mode the console is a plain byte channel: no Ctrl-C, no CR before LF, nothing to the display; `exportfs /dev/console` uses it ([`9p.md`](9p.md)). Wire mode belongs to the process that wrote `wireon` and ends with it; `wireon N` also ends it after N seconds without a received byte (`wireon` alone: 30; `wireon 0`: no limit). Kernel messages and other processes' console output are held meanwhile |
| `/dev/wctl` | `COLS ROWS`: the size in characters of the terminal the reader writes to (its namespace group's, else the console's: [`handbook.md`](handbook.md) 12a) | `size COLS ROWS` |
| `/mnt/plumb/rules`, `send`, `edit`, `music`, `run`, `files` (`#c/plumb`, bound there at boot) | the plumber's rules; a port's waiting message | the rules; `PORT TEXT` to `send` ([`handbook.md`](handbook.md) 12b) |
| `/dev/mux/export`, `/dev/mux/pc` | bytes of 9P | bytes of 9P. Milestone 8: the two 9P channels of a console line shared with `tools/hmterm.py` on a PC ([`9p.md`](9p.md), "The console line shared"): `exportfs /dev/mux/export &` serves the device's tree to the PC; `/dev/mux/pc` leads to the PC's server and is posted as `/srv/pc` while a directory is shared. Both fail with an I/O error while no tool is attached |
| `/dev/eia1` | bytes that arrived on the second serial port (waits; 0 after 5 s of silence) | bytes to send. For 9P to another machine: `srv /dev/eia1 pc` ([`9p.md`](9p.md)) |
| `/dev/eia2` | the same, a third serial port (the QEMU boards' UART3; since 2026-12-14) | bytes to send. The modem's line: `phoned` opens it ([`phone.md`](phone.md)); in the tests an emulated modem is at its other end. On the Teensy 4.1 (since 2026-12-15): LPUART5, a read waits for the first byte for as long as it takes |
| `/dev/eia2ctl` (Teensy 4.1) | `baud 115200 flow off up 1`, the lines (`rts on cts on dtr on ri off reset off power on`), the counts (`rx N tx N overruns N dropped N errors N peak N throttled N stalled N irqs N`) | `baud N`, `flow on\|off`, `dtr on\|off`, `reset [MS]`, `power on\|off` ([`phone.md`](phone.md) 3a) |
| `/dev/power/ctl` | the idle and wake-up counters, the CPU clock and its governor, the board's readbacks and current estimate (the text of `/proc/power`; [`power.md`](power.md)) | `tickless 0\|1`, `cpu auto`, `cpu MHZ`, `cpu floor MHZ`; Teensy `wait 0\|1`; Feather `dcdc 0\|1`, `hfxo auto\|on\|off` |
| `/dev/i2c/0/ctl` | `addr 44 count 6`, then the result of the last transfer: `ok`, `nack`, or the bytes read in hexadecimal | `w ADDR BYTE...` write bytes; `r ADDR COUNT` read 1..32 bytes; `addr ADDR` and `count COUNT` set what `data` uses. Addresses and bytes are hexadecimal, counts decimal |
| `/dev/i2c/0/data` | one I2C read of `count` bytes from the current address (binary) | one I2C write of the bytes to it |
| `/dev/sht4x/temperature` | `25.000`: degrees Celsius; one measurement per open (about 10 ms) | |
| `/dev/sht4x/humidity` | `56.500`: percent relative humidity | |
| `/dev/sht4x/serial` | the sensor's serial number, 8 hexadecimal digits | |
| `/dev/gpio/<pin>` | `0` or `1`: the level an output is driven to, or the level at an input | `0`, `1` drive it (and make it an output); `in`, `out` |
| `/dev/gpioev/<pin>` | waits for the pin to change, then `LEVEL MS COUNT`: the new level, `/dev/ticks` at the change, how many changes the file has counted; then waits for the next (the file never ends: `head -1` for one change) | `rising`, `falling`, `both` (which changes count; default `both`), `pullup`, `pulldown`, `nopull`, `off` (stop watching; a waiting reader gets end of file) |
| `/dev/ticks` | the kernel's clock: milliseconds since it started | |
| `/dev/time` | `SECONDS NANOSECONDS TICKS HZ`: seconds and nanoseconds since 1970 (UTC; `0 0` while the clock is not set), the kernel's clock and its rate; Plan 9's `/dev/time` (handbook 8.8) | seconds since 1970 (`1797100800` or `1797100800.250`): set the clock, and the board's clock chip |
| `/dev/timezone` | the time zone: a POSIX TZ string (`UTC0` until one is given) | a TZ string: the zone from now on, kept in `/etc/timezone` |
| `/dev/user` | the calling process's user: `hmicro` (the host owner) or `none` ([`users.md`](users.md)) | `none`: the process becomes the user none, for good (Plan 9's); anything else is refused |
| `/dev/hostowner` | the host owner's name, `hmicro` | |
| `/dev/rtc` (Teensy 4.1) | the on-chip clock's seconds since 1970, or `unset` | seconds: set the chip alone |
| `/dev/battery` (a board with a fuel gauge; none has one yet) | `87 3950 discharging`: the charge in percent, the cell's millivolts, and `charging`, `discharging` or `full`; `-` in the place of what the gauge does not know; one reading a read. The read fails with `battery: no reading` while the gauge has nothing to say. The file is there only where a board's gauge driver called `battery_start` (`drivers/battery.ad`): on a board without a gauge there is no such file, and that is how a program knows there is no battery to show (flick's status bar: [`flick-micro.md`](flick-micro.md), section 2). Since 2026-12-16, emulator only: the Teensy kit has no gauge, and in its emulated system a model stands in (`echo 87 3950 discharging > /dev/model/battery`, `echo none > ...`: `tests/imxrt/kitsys/devices.ad`) | |
| `/dev/kmesg` | the kernel's messages: the last `KMESG_SIZE` bytes it printed (1 KB on the Feather, 4 KB on the others): the boot report, drivers' messages, fault reports, Ctrl-\'s state report; Linux's `dmesg`, Plan 9's `kmesg` (`kernel/print.ad`). Programs' own console output is not in it | a line of a program's, into the ring only (not to the console) |
| `/dev/random` | the chip's hardware random generator: the bytes asked for, new ones every read (the file never ends: `head -1 /dev/random \| od`); -5 when the generator does not answer. Feather and Teensy 4.1 ([`net.md`](net.md) section 7) | |
| `/dev/pwm/<unit>` | `period 1000`, then `ch C pin P us N` for each channel in use | `period US`; `pin CH PIN`, `pin CH off`; `duty CH N` (thousandths of the period); `us CH N` (microseconds high); `off` (all four channels, the unit stopped) |
| `/dev/servo/<n>` | `pin 6 us 1500 min 500 max 2500` | `pin PIN`; `N` (a pulse of N microseconds); `deg N` (0..180 across min..max); `min US`, `max US`; `off`. A pulse outside the limits is refused, not clipped |
| `/dev/adc/<pin>`, `adc/vdd`, `adc/battery` | millivolts, one conversion a read (`raw on`: the converter's number) | |
| `/dev/adc/ctl` | `gain 1/6 ref internal acq 10 bits 12 samples 1 raw off` | any of `gain 1/6`..`4`, `ref internal`/`vdd4`, `acq 3`..`40` (us), `bits 8`..`14`, `samples 1`..`256`, `raw on`/`off`, several on a line |
| `/dev/spi/0/ctl` | the settings (`pins 14 13 15 cs none mode 0 freq 1000000 order msb count 1 on at 1000000`), then `rx ...`: the bytes the last transfer clocked in (64 shown) | `pins SCK MOSI MISO`, `cs PIN`, `cs none`, `mode 0`..`3`, `freq HZ`, `order msb`/`lsb`, `count N`, `x BYTE...` (one transfer of up to 64 hexadecimal bytes), `off` |
| `/dev/spi/0/data` | the bytes the last transfer clocked in (binary); with none kept, a transfer of `count` bytes of FF | one transfer of the bytes written (chip select low for all of it); what came in is kept |
| `/dev/uart/1/ctl` | `baud 9600 pins 7 8 on`, then `rx N dropped N errors N tx N` | `baud N`, `pins TX RX`, `on`, `off` (8N1, no flow control) |
| `/dev/uart/1/data` | waits for at least one received byte, returns what is there | the bytes are sent; the write returns when they have left |
| `/dev/screen/ctl` | `size 800 480 depth 1 text 100 30 refreshes 12` | `refresh` sends the whole frame again; `clear` empties the text screen |
| `/dev/screen/text` | the characters on the text cells, a line per row | text for the screen, as the console would print it |
| `/dev/screen/data` | the frame buffer (800 x 480 at 1 bit: 48000 bytes, most significant bit left); seekable | pixels, shown at the next refresh, which the write requests |
| `/dev/keys` | | text, typed key by key on the emulated key matrix |
| `/dev/mouse` | Teensy 4.1: the panel's touch (FT6336U), Hamnix's absolute-pointer line: each read waits for the next touch event and returns `X Y BUTTONS 0 1` (screen pixels; BUTTONS 1 at the press and while moving, 0 at the lift, at the last place) | |
| `/dev/touchctl` | `chip 64 vendor 11 present 1 down 0 x 0 y 0 swap 1 flipx 0 flipy 0 events N dropped N errors N` | `swap 0\|1`, `flipx 0\|1`, `flipy 0\|1`: how the touch's native portrait frame maps to the screen |
| `/dev/draw/scene` | the display list on the screen | a display list, a line an op (`fill`, `rect`, `rfill`, `stroke`, `line`, `text`, `glyphs`, `big`, `small`, `icon`, `clip`: the header of `drivers/display/draw.ad`; [`graphics-plan.md`](graphics-plan.md) 4.4); a write at offset 0 starts a new one; shown at `commit` |
| `/dev/draw/ctl` | `size 480 320 depth 16 gen N ops N pixels N bands N console 0\|1 ... screen on\|dim\|off backlight N` | `commit` (the list written becomes the screen; the console stops drawing), `console` (the screen back to the console, and on), `noconsole`, `backlight PERCENT`, `dim [PERCENT]`, `blank`, `unblank` ([`power.md`](power.md)) |
| `/dev/audio` | | Teensy 4.1: PCM, signed 16-bit little-endian stereo (left, right), at audioctl's rate; a write waits only while the 139 ms ring is full; `cat x.raw > /dev/audio` plays raw PCM ([`audio.md`](audio.md)). Read: the microphone in the same format, at the reader's `rate`, two readers at once (`rec`, `cat /dev/audio > x.raw`; audio.md A.12; none is wired yet) |
| `/dev/audioctl` | `state playing\|paused\|idle\|off`, `rate`, `vol`, `buffer N queued N low N`, `played N`, `underruns N silence N`, `irqs N errors N starts N`, `title TEXT`, a line each; `call on\|off ...` (a call's sound, A.13); `in recording\|off\|none ...` and a `reader ...` line each (the microphone, A.12) | `rate 8000..48000`, `vol 0..100`, `gain 0..100` (the microphone's), `pause`, `resume`, `flush`, `idle MS`, `title TEXT`; `call on\|off`, `call vol N`, `call duck N`, `call mute on\|off`, `call sync early\|late`, `call edge rise\|fall` (2026-12-23, emulator only: [`audio.md`](audio.md) A.13) |
| `/dev/model/audio` | kit system test only: the rate the clock registers make (by the model's own arithmetic), the SAI and eDMA models' counters | `capture on\|off` (frames to a UART, a file), `bench N` |
| `/dev/flash` | the raw flash device, seekable ([`flash.md`](flash.md)) | only after `rawon` and with no file system mounted: a write that begins on a sector boundary erases the sector first |
| `/dev/flashctl` | geometry, JEDEC id, whether a file system is mounted and if not why, sector and erase counts | `mount`, `unmount`, `format`, `format force`, `sync`, `check`, `rawon`, `rawoff` |
| `/dev/model/sht4x` | `ticks 26214 32768 writes 4 reads 4` | `ticks T RH`: what the emulated sensor measures, in the data sheet's raw units (T = -45 + 175 * ticks / 65535 C, RH = -6 + 125 * ticks / 65535 %) |
| `/dev/model/gpio` | a line per emulated pin: `5 in 1` | `drive PIN LEVEL`: what the outside drives an input to |
| `/dev/usb/ctl` | the USB port's function list, its state, the serial number, each function's interfaces, endpoints and program ([`usb.md`](usb.md)) | `functions NAME...` (serial 9p drive mtp net ecm), `reenumerate`, `detach`, `attach`; the `usb` command and `/etc/usb.conf` use it |
| `/dev/usb/stats` | the counters (attaches, bus resets, setups, stalls, suspends, the console line's bytes and drops) | |
| `/dev/usb/9p`, `drive`, `mtp` | one transfer from the host per read | one transfer to the host per write: the data of the `9p`, `drive` and `mtp` functions, for `exportfs`, `usbdisk` and `mtpd` (one program each) |
| `/net/ether0/data` | one Ethernet frame per read (waits) | one frame per write: the `net`/`ecm` function's link ([`usb.md`](usb.md), "net and ecm") |
| `/net/ether0/addr`, `ctl` | this end's MAC address; the link, the host's MAC, counters | |
| `/dev/sd/data` | the card's sectors (whole sectors at multiples of 512), only while open: opening it takes `/sd` away from the device (refused while a file on `/sd` is open) until it is closed | the same; for `usbdisk /dev/sd/data` |
| `/dev/sd/ctl` | `sectors N`, `state exported|mounted at /sd|no card|no FAT volume` (`no card`: the socket is empty; the card is looked for again when a name on `/sd` is used) | |

A control file takes one command per write. A command it does not
understand fails with `-EINVAL`; the drivers of the robot files say what
they wanted (`echo: pwm: duty is 0..1000 (thousandths of the period)`), the
older ones "device: not understood". A device that does not answer is
`-EIO`. The shell's `echo` reports a write that fails and leaves status 1
(before this it ignored it).

`/proc/power`, `/proc/screen`, `/proc/keys` and `/proc/realtime` are still
there and behave as in milestone 4 (Hamnix's `date` reads
`/proc/realtime`).

## Which board has what

| | every board | QEMU (`qemu-mps2`, `qemu-m4`) | Feather nRF52840 | Teensy 4.1 |
|--|--|--|--|--|
| `power/ctl` | yes | | | |
| `i2c/0/ctl`, `data` | yes: the software bus of `drivers/i2c/bus.ad` | the emulated TCA8418 (0x34) and SHT4x (0x44) are on it | nothing answers (no nRF52 I2C driver yet) | nothing answers until LPI2C is registered as the bus's controller |
| `sht4x/*` | | Sensirion's C driver against the emulated sensor | | |
| `consctl` | yes | | | |
| `gpio/*` | | eight emulated pins, `0`-`1` and `2`-`3` wired together | **the real pins**: `red`, `blue`, `button`, and 21 pins by nRF number (below) | |
| `eia1`, `eia2` | | UART2 and UART3 of the machine | | `eia2` and `eia2ctl`: LPUART5 on pins 34/35 with its interrupt and rings, the modem's line ([`phone.md`](phone.md) 3a; register model only) |
| `screen/*`, `keys` | | the fake e-paper panel and the key matrix model | | |
| `flash`, `flashctl` | | a chip model in 1 MB of RAM | the 2 MB chip on QSPI (run on the chip: [`flash.md`](flash.md)) | |
| `gpioev/*` | | the eight emulated pins | the 21 header pins and `button` (GPIOTE port event) | |
| `ticks` | yes | | | |
| `random` | | | the RNG, bias correction on (run on the chip, 2026-12-03: [`net.md`](net.md) section 7) | the TRNG (register model only) |
| `pwm/*`, `servo/*` | | | `pwm/0`..`2` (PWM0..2), `servo/0`..`3` (PWM3's four channels) | |
| `adc/*` | | | AIN on P0.02 03 04 05 28 30 (A4 A5 A0 A1 A3 A2), `vdd`, `battery` (P0.29 behind its 1:2 divider) | |
| `spi/0/*` | | | SPIM2, default pins SCK 14 MOSI 13 MISO 15 (the header's) | |
| `mouse`, `touchctl` | | | | the FT6336U touch on the panel (I2C 0x38, polled) |
| `audio`, `audioctl` | | | | MQS on pins 12 (left) and 10 (right), SAI3 + eDMA from the audio PLL ([`audio.md`](audio.md)) |
| `draw/*` | | | | the ST7796 panel ([`graphics-plan.md`](graphics-plan.md) stage b, first step) |
| `uart/1/*` | | | UARTE1 on any two header pins | |
| `model/*` | | yes | | |
| `usb/*`, `net/ether0/*` | | | the chip's USB port ([`usb.md`](usb.md)) | (no USB controller driver yet) |
| `sd/*` | | the RAM disk QEMU loads | | the microSD card |

On hardware: the Feather's `gpio/*` files (the LEDs and the switch were
tried by hand) and its flash. **None of `gpioev`, `pwm`, `servo`, `adc`,
`spi`, `uart` has run on a chip**: they run in Renode against its GPIOTE
model and four models of this tree's own (below).

## Robot files on the Feather (gpioev, ticks, pwm, servo, adc, spi, uart)

These are the drivers for driving things: motors and servos through PWM,
sensors through the ADC and SPI, a GPS or a motor controller on a second
serial port, a bumper or an encoder through pin changes.  The file part is
board-independent (`drivers/gpio/gpiofs.ad`, `drivers/pwm/pwmfs.ad`,
`drivers/adc/adcfs.ad`, `drivers/spi/spifs.ad`, `drivers/uart/uartfs.ad`);
a board gives a few functions that program its hardware
(`boards/feather_nrf52840/devices.ad` with `soc/nrf52/gpiote.ad`,
`pwm.ad`, `saadc.ad`, `spim.ad`, `uarte1.ad`).  The other boards have none
of these files yet, except `gpioev` on the QEMU boards' emulated pins; a
board that wants them calls the same `*_init` functions with its own.

```sh
# a pin change, waited for (no polling: the processor sleeps meanwhile)
echo pullup > /dev/gpioev/26
head -1 /dev/gpioev/26            # "0 51234 1" when the pin is pulled low

# PWM: the red LED at a quarter
echo pin 0 47 > /dev/pwm/0
echo duty 0 250 > /dev/pwm/0

# a servo on pin 5, to the middle
echo pin 5 > /dev/servo/0
echo deg 90 > /dev/servo/0

# the battery, in millivolts
cat /dev/adc/battery

# a flash chip's id on SPI, chip select on pin 6
echo cs 6 > /dev/spi/0/ctl
echo x 9f 00 00 00 > /dev/spi/0/ctl ; cat /dev/spi/0/ctl

# a second serial port on pins 7 (TX) and 8 (RX)
echo pins 7 8 > /dev/uart/1/ctl ; echo baud 9600 > /dev/uart/1/ctl ; echo on > /dev/uart/1/ctl
echo hello > /dev/uart/1/data ; head -1 /dev/uart/1/data
```

**Who has a pin.**  `drivers/pins.ad` keeps one owner per pin: the board
(its console UART P0.24/25, the flash chip's six pins, the NeoPixel P0.16,
the 32 kHz crystal P0.00/01, reset P0.18), a PWM output, a servo, SPI or
the second UART.  A driver that wants a pin someone else has is refused
(`EBUSY`, with the owner's kind in the message), and while a driver has a
pin its `/dev/gpio` file refuses writes.  Plain GPIO claims nothing.  A
pin is given back by `off` (PWM channel, servo, SPI, UART).

**Memory.**  Nothing is allocated until a file is used: the pin-watch table
(8 pins, 192 bytes) at the first `gpioev` read or write, a PWM unit's state
(48 bytes) at its first write, the SPI bus's (288 bytes) at its first use
plus 512 bytes during a transfer, the UART's ring (256 bytes) between `on`
and `off`.  The ADC uses none.

**Pin changes.**  The nRF52 has a "sense" for every pin: while the pin is at
the sensed level its port's DETECT signal is high, and GPIOTE's PORT event
fires when DETECT goes high.  The driver senses the level the pin is *not*
at and turns the sense round at every change, so both edges are seen, from
any number of pins, with one interrupt and no clock (it wakes the chip
from sleep).  A change shorter than the interrupt's latency is seen as no
change; COUNT counts the changes the scan saw, which is not a pulse counter
for fast signals.

**PWM.**  A unit has one period (1 us .. 4 s; the counter's 15 bits and its
prescaler decide the resolution: 1/16 us up to 2 ms, coarser beyond) and
four outputs.  A new duty takes effect at the end of the current period;
a new pin or period stops the unit for a moment.  `duty 0 1000` is high for
the whole period.

**ADC.**  One conversion a read, the converter switched on only for it.
Full scale is reference / gain: 3.6 V with the defaults (0.6 V internal
reference, gain 1/6); a pin must not go above the supply.  The battery
file multiplies by two: the Feather's divider (two 100 kOhm resistors) on
P0.29, as Adafruit's `variant.h` says (`PIN_VBAT = A6 = P0.29`).  A source
of high impedance needs a longer `acq`.

**SPI.**  SPIM2 (SPIM0 and SPIM1 share addresses with the two I2C
controllers), up to 8 MHz; the nearest rate that is not faster is used and
`ctl` shows it (`on at 2000000`).  Every write to `data` is one transfer,
the chip select (if `cs` is set) low for all of it; to hold it low across
several transfers set `cs none` and drive the pin through `/dev/gpio`.
Drivers in the kernel use `spi_begin`, `spi_transfer`, `spi_end`
(`drivers/spi/spifs.ad`): a display driver will.

**The second UART.**  UARTE1 receives the way the console does
(`soc/nrf52/uarte1.ad`): two DMA buffers of 128 bytes, taken from the heap
while the port is on, filled by the hardware one after the other, with
TIMER2 counting the bytes through PPI, so the interrupt may be late by a
buffer's time (11 ms at 115200, 1.3 ms at 1 Mbaud) without a byte being
lost.  The file keeps received bytes in a ring of 1,024 bytes (from the
heap while the port is on) for its reader, which may be away that many
character times: 10 ms at 1 Mbaud, 89 ms at 115200; a writer to the port
lets a waiting reader in between its 32-byte chunks.  So, with no flow
control on the wire:

| | 115200 | 1 Mbaud |
|--|--:|--:|
| an interrupt may be late by (one DMA buffer, 128 characters) | 11 ms | 1.28 ms |
| a reader may be away for (the ring, 1,024 characters) | 89 ms | 10 ms |

Beyond that bytes are lost and counted: bytes the driver knows it lost (a
late handler) as `dropped` with an `error` each time, bytes that found the
ring full as `dropped`; framing and overrun errors as `errors`.  Until 2026-11-29 it received a byte per
interrupt into a one-byte buffer, and a handler late by one character time
read the next byte twice (tests/nrf52/renode_robot.sh caught it now and
then).  The emulator test sends 3,893 bytes at 115200 and at 1 Mbaud, the
second time with every interrupt 1 ms late, and checks every line; and a
third time 5 ms late at 1 Mbaud, past the limit, where the loss must be
counted.  This
driver has not run on a chip.

## On the real Feather, 2026-11-29

The image of commit `d7be350`, installed over the UART cable with
`hmflash.py` (no button), tried by hand with nothing wired to the pins:

| What | Result |
|--|--|
| `cat /dev/ticks` | milliseconds since the start |
| `cat /dev/adc/vdd` | 3304 (mV) |
| `cat /dev/adc/battery` | 4048 (mV), with the board on USB power; whether a cell was connected was not checked |
| `cat /dev/adc/ctl` | `gain 1/6 ref internal acq 10 bits 12 samples 1 raw off` |
| `echo pin 0 47 > /dev/pwm/0`, `echo duty 0 100 > /dev/pwm/0` | accepted, read back as set; whether the red LED dimmed was not seen (nobody at the board) |
| `servosweep -rate 42 500` | 1000 writes in 39 ms: **25,641 writes a second** from a compiled program |
| a shell loop of `echo 1 > /dev/gpio/blue ; echo 0 > /dev/gpio/blue`, 200 turns | 400 writes in 302 ms: **about 1,300 writes a second** |
| a shell loop of `v = $(cat /dev/adc/vdd)`, 100 turns | 468 ms: **about 210 reads a second** (each read starts `cat`) |

So on the chip: the shell for decisions at up to a few hundred a second,
compiled programs for tens of thousands, PWM and `gpioev` for anything that
must be exact.

Not tried on the board: `gpioev` (needs the switch pressed), a servo, SPI
and the second UART (need wiring), PWM on a pin someone watched.

## I2C and the CardKB keyboard (Feather, Teensy 4.1), 2026-11-29

`/dev/i2c/0` now has a real controller behind it on both boards: the
Feather's TWIM0 on **SDA P0.12, SCL P0.11** (the pins marked SDA and SCL;
the chip's own 13 k pull-ups, the Feather has none) and the Teensy 4.1's
LPI2C1 on pins 18 (SDA) and 19 (SCL), both at 100 kHz.

A CardKB-type keyboard on that bus (address 0x5F) is polled every 20 ms and
what it types is console input, beside the UART and USB. Wire its Grove
cable: black GND, red 3.3 V (the CardKB is specified for 5 V: try 3.3 V
first), yellow SDA, white SCL. The keys, including Fn + letter for Ctrl +
letter since it has no Ctrl key, are in
[`boards/teensy41-first-boot.md`](boards/teensy41-first-boot.md) section 5.
To see whether it answers: `echo "r 5f 1" > /dev/i2c/0/ctl ; cat /dev/i2c/0/ctl`
(`nack` when nothing is there).

**Neither has run on a chip.** The Teensy's LPI2C driver was tested against
a register model (`tests/imxrt/drvtest.sh`), and the CardKB's polling and the
touch controller through it (`tests/imxrt/kittest.sh`). The Feather's TWIM
driver runs in Renode against this tree's TWIM model
(`tests/nrf52/renode/HmNrfTwim.cs`: a CardKB at 0x5F and a 256-byte memory
at 0x50 on its bus; in `tests/nrf52/renode_robot.sh` only, the other
Renode machines have no TWIM and start without I2C, as before): register
reads and writes, a NACK, 32-byte transfers, keys typed on the CardKB
reaching the shell (a command, the up arrow, Fn+C as Ctrl-C), unplugging
and plugging it in again, and the shell using the bus while the CardKB is
polled. That last one found a bug: two threads on the bus interleaved their
transfers (the TWIM model saw a read started while the other thread's NACK
was unhandled); the bus now has a lock (`drivers/i2c/bus.ad`).

## A robot's brain: a walkthrough

A script that waits for the user switch, then steers a servo by a
potentiometer and stops when a bumper closes; `source` it, or put it in
`/n/flash/etc/hamsh.rc` to run at power-up.  (It is in
`tests/nrf52/robot_session.txt`, run in Renode with the models' voltages
and pins.)

```sh
echo pin 5 > /dev/servo/0
echo in > /dev/gpio/26 ; echo pullup > /dev/gpioev/26     # a bumper from pin 26 to ground
echo press the switch
head -1 /dev/gpioev/button                                # waits, asleep
for i in range(200) {
    if $(cat /dev/gpio/26) == "0" { echo BUMP ; break }
    mv = $(cat /dev/adc/4)                                # a potentiometer on A0: 0..3300 mV
    deg = int(mv) * 180 / 3300
    echo deg $deg > /dev/servo/0
    sleep 0.05
}
echo off > /dev/servo/0
```

The bumper is read in the loop: a background `head -1 /dev/gpioev/26 &&
...` is not possible, because the shell does not put an `&&` list in the
background as a whole.

The same from a PC: mount the board over 9P ([`9p.md`](9p.md); over USB
[`usb.md`](usb.md)) and the files are files there too:

```sh
python3 tools/hmterm.py --tty /dev/ttyACM0 --9p tcp:5640 &
sudo mount -t 9p -o trans=tcp,port=5640,version=9p2000,msize=8192,cache=none,access=any 127.0.0.1 /mnt/robot
echo deg 45 > /mnt/robot/dev/servo/0
cat /mnt/robot/dev/adc/battery
head -1 /mnt/robot/dev/gpioev/button         # waits on the PC for the board's switch
```

**How fast.**  A shell loop that writes a device file starts nothing, but
every `echo` opens the file, writes and closes it, and the shell interprets
the line each time; a compiled program opens the file once.  Measured in
Renode (the emulator's clock, not the chip's; "Loop rates" below has
the numbers), so for control: the shell for
decisions a few times to some tens of times a second, a compiled program
in `/bin` (as `servosweep`) for hundreds a second, and the hardware itself
(PWM, a pin event) for anything in microseconds.  A servo takes a new
position 50 times a second anyway.

`/bin/servosweep SERVO PIN [SWEEPS [STEP_DEG [STEP_MS]]]` swings a servo to
and fro; `servosweep -rate PIN COUNT` toggles a pin through its file COUNT
times and prints the writes per second (the Feather only).

### Loop rates

Measured in Renode on the unchanged Feather image, 2026-11-29
(`SESSION=tests/nrf52/rate_session.txt bash tests/nrf52/renode_robot.sh`).
The clock is `/dev/ticks`, i.e. **the emulated chip's**: Renode runs the
instructions at its own fixed rate, models no flash wait states, and its
ADC and SPI models of this tree's take no time at all.  So these numbers
compare the ways of doing a thing with each other; they are not the real
board's, which will be lower.

| Loop of 100 turns | emulated ms | per second |
|--|--:|--:|
| empty shell loop (`x = i`) | 5 | 20,000 |
| shell: `echo 1 > /dev/gpio/6 ; echo 0 > /dev/gpio/6` (200 writes) | 52 | 3,800 writes |
| shell: `v = $(cat /dev/gpio/6)` (a program started for each read) | 164 | 610 |
| shell: `v = $(cat /dev/adc/4)` | 166 | 600 |
| shell: ADC read, arithmetic, `echo deg N > /dev/servo/0` | 209 | 480 |
| compiled: `servosweep -rate 6 500` (1,000 writes to an open file) | 12 | 83,000 writes |

What that means for control loops: in the shell, writing a device file
costs a fraction of a millisecond, and reading one through `$(cat ...)`
costs a program start.  A shell loop that reads a sensor and sets an
output is good for tens to a few hundred turns a second; on the real chip
expect less.  A compiled program in `/bin` that keeps its files open does
roughly a hundred times more.  Anything that must be exact in microseconds
belongs to the hardware: PWM keeps its pulses without the processor, and
`gpioev` takes the change when it happens.  A servo only takes a new
position every 20 ms in any case.  **To do on the board:** the same session
by hand, to put the real numbers here.


## The Feather's pins

On the Feather nRF52840 the files under `/dev/gpio` are the chip's GPIO
registers (`boards/feather_nrf52840/devices.ad`; in the tests, Renode's
model of them; the comments below say what each line should do; on the real board
the blue LED and the button have been confirmed by eye):

```
hamsh$ echo 1 > /dev/gpio/blue        # the blue LED on
hamsh$ echo 0 > /dev/gpio/blue
hamsh$ echo 1 > /dev/gpio/red         # the red LED: stops blinking, stays on
hamsh$ cat /dev/gpio/button           # 1, or 0 while the user switch is held
hamsh$ echo 1 > /dev/gpio/26          # header pin D9 high
hamsh$ echo in > /dev/gpio/26 ; cat /dev/gpio/26
```

| File | Pin |
|--|--|
| `red` | the red LED: P1.15 on the Express (P1.09 on the Sense; `board.ad` finds which). It blinks as the board's sign of life **until something is written to this file**; from then on it belongs to whoever writes |
| `blue` | the blue LED, P1.10 (the Express's; not checked for the Sense) |
| `button` | the user switch, P1.02, pulled up: `1` released, `0` pressed. Cannot be written |
| `2 3 4 5 28 30` | A4 A5 A0 A1 A3 A2 |
| `6 7 8 26 27 40 41` | D11 D6 D12 D9 D10 D5 D13 |
| `10`, `11 12`, `13 14 15` | D2; SCL SDA; MOSI SCK MISO |
| `42`, `47` | the LEDs' pins by number |

A number is the nRF pin number, 32 x port + pin (P0.26 = 26, P1.15 = 47),
as in Adafruit's `variant.cpp`, from which the table was taken (read
2026-11-28; the two LED pins and the button are not among the constants
`tests/nrf52/check_image.py` compares). `1`/`0` make the pin an output with
standard drive; `in` an input without pull. Not files: the console's pins
(24, 25), the crystal's, reset, the QSPI flash's, the NeoPixel's. No
analog input, no PWM, no pull configuration, no waiting for an edge.

## A script that drives devices

`tests/scripts/devices.hsh` is run by the test suites of both QEMU boards
(typed into a file, then `hamsh /tmp/dev.hsh`). Part of it:

```
echo "ticks 26214 32768" > /dev/model/sht4x
cat /dev/sht4x/temperature
echo "w 44 89" > /dev/i2c/0/ctl
echo "r 44 6" > /dev/i2c/0/ctl
cat /dev/i2c/0/ctl
echo out > /dev/gpio/2
for v in [1, 0, 1] { echo $v > /dev/gpio/2 ; cat /dev/gpio/3 | tr 10 HL }
```

(`tr 10 HL`, not `tr 01 LH`: the shell reads `01` as the number 1.)

Because `/dev` is a directory in the namespace like any other, device
trees combine with `bind` ([`namespaces.md`](namespaces.md)): `bind -a
/tmp/mydev /dev` adds files of your own after the drivers', and a process
started in `ns clean { bind '#c/gpio' /pins ; ... }` sees the pins and no
other device.

## Writing a driver file

`fs/devtree.ad` is the registry. A driver registers a path below `/dev`
and up to two functions:

```python
from fs.devtree import devtree_add, devtree_text

def _rd(arg: uint64, buf: Ptr[uint8], n: uint64, pos: uint64) -> int64:
    text: Array[4, uint8]
    text[0] = 48 + cast[uint8](my_level(cast[uint32](arg)))
    text[1] = 10
    return devtree_text(&text[0], 2, buf, n, pos)     # the part a reader at pos gets

def _wr(arg: uint64, buf: Ptr[uint8], n: uint64, pos: uint64) -> int64:
    ...
    return cast[int64](n)       # bytes taken, or a negative errno

devtree_add("mydev/level", cast[uint64](&_rd), cast[uint64](&_wr), 3)
```

* The path is a string constant; directories exist because a file lies
  below them. 48 nodes in all (a family of numbered files is one).
* `rd` and `wr` run in the context of the process that reads or writes,
  outside the file system's lock: they may sleep (the SHT4x read does).
* A text file renders its text at every read and lets `devtree_text` cut out
  the part asked for; `cat` ends when a read at the end returns 0. Since
  2026-12-04 the part is cut from a copy of the text made at the open
  file's read at offset 0 (kept with the open file, freed at close; a read
  at 0 again makes a new one), as Plan 9's devices do: a text with counters
  in it, read in pieces (`cat` reads 128 bytes at a time), used to come out
  shifted where a counter had grown a digit between two reads
  (`/dev/power/ctl` printed "notot measured"). netd does the same for its
  9P files (`/net/ipifc`, `status`: one fid at a time). A read through an
  `/fd` name (`cmd < /dev/power/ctl`) still cuts each piece from a fresh
  text. A file
  that must not act twice (a measurement, a bus transfer) acts when `pos`
  is 0 and serves later positions from what it kept.
* `fs/devtree.ad` also has the small formatter (`dt_s`, `dt_u`, `dt_x2`) and
  the command scanner (`dt_word`, `dt_num`, `dt_end`) the drivers here use.
  The shell's `echo` writes its whole line in one write (it used to write
  every word on its own); a control file ignores a write that is only blanks.
* A family of numbered files is one node: `devtree_add("pwm/#", rd, wr,
  &mask)` is `pwm/N` for every bit N set in the uint64 at `mask`, and `rd`
  and `wr` get N as their argument.  A driver gives its own error text with
  `return dt_fail(-22, "pwm: duty is 0..1000")` (at most 63 characters).
* The files are opened like any device file: descriptors, `lseek` (not
  from the end), `stat`, and redirections (`echo x > /dev/...` goes through
  `openchan` and an `/fd` name).

The drivers of this milestone: `drivers/devfiles.ad` (power, consctl, and it
registers the I2C files), `drivers/tty/cmsdk_eia.ad`, `drivers/i2c/i2cfs.ad`, `drivers/i2c/sht4xfs.ad`,
`drivers/gpio/gpiofs.ad`, `drivers/display/dispfs.ad`; the models:
`drivers/i2c/sht4x_model.ad`, `drivers/gpio/gpio_model.ad`. A board binds
its own in `boards/<board>/devices.ad`, `board_devices_start()`.

## Limits

* One I2C bus, and no lock around it: a script and a driver talking to the
  same device at the same time see each other's transfers.
* The files have no permissions (there is one user) and no exclusive open.
* A pin change is reported by `gpioev`, but only as fast as an interrupt
  can follow: not a counter for fast pulses (an encoder at speed).
* The robot files (`gpioev`, `pwm`, `servo`, `adc`, `spi`, `uart`) exist
  only on the Feather (and `gpioev` on the QEMU boards' emulated pins).
* `/dev/screen/data` is the raw buffer of the panel driver model; nothing
  like Plan 9's `/dev/draw` exists.
