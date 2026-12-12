<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Teensy 4.1 development kit: first boot

**First real boot: 2026-12-04** (main `5414cb2`, the kit with two 16 MB PSRAM chips; no panel, keyboard or card yet). What ran:

* The image boots to `hamsh$` on the UART and on USB (`1209:0001`, full speed, first time); `halt 0` restarts it and it comes back on USB; the USB serial number (the chip's ID) is the same over every restart.
* `psram: 2 chip(s): 16 MB (id 0xc9805d9d) + 16 MB`, test passed: 8 MB file data, 24 MB program memory. Data cache on: OCRAM 119 -> 533 MB/s read, PSRAM 10 -> 34 MB/s read (uncached PSRAM reads look slow; to look at).
* Clocks as the ROM leaves them: core 396 MHz; the governor's levels measured 600 / 396 / 132 / 24 MHz.
* Reset to prompt about 5.7 s: 2.5 s of LED stage flashes, 2.0 s PSRAM detection and test, 0.57 s panel set-up with no panel, 0.2 s shell start. Most of it can go (target: well under a second). Done the same day: see [the boot's time](#the-boots-time) below.
* The shell binary copied into `/tmp` (PSRAM) and compared with `cmp`: identical. Namespaces: a union bind in `ns { }`, an `ns clean` template with `enter`, `with bind(...)`, `/proc/self/ns`. `/dev/random` from the TRNG.
* USB drive (`usb set serial drive mtp`): the 64 KiB RAM disk is mounted by the desktop; 40 KB of random data written through the file system was found intact on the raw device (read with O_DIRECT). MTP: 200 KB both ways identical (about 300 KB/s to the board, 520 KB/s back). Found: a file over MTP is cut at 256 KB (`TMPFS_FILE_CAP`) and the PC is told it worked (fixed 2026-12-04: with PSRAM a file may fill the file-data heap, and a write that does not fit is answered Store_Full; docs/usb.md, mtpd); `ls FILE` printed the file's contents (fixed, be99f22). Checked again on the board with main `24b4714`: 1 MB of random data over MTP both ways identical (about 320 KB/s to the board, 570 KB/s back); a 9 MB file (more than the 8 MB of file data) is refused, the PC shows "Could not send object" and nothing is left in `/tmp`; `FileMax` 8188 kB; `echo before-halt; halt 0` delivers both lines over USB before the reset.

### The panel's first power-up (2026-12-11)

The 3.5" ST7796 module (14 pins: VCC GND LCD_CS LCD_RST LCD_RS SDI SCK LED
SDO CTP_SCL CTP_RST CTP_SDA CTP_INT SD_CS) was wired as section 1 said then
and showed its power-on noise: nothing was drawn.

**The fault.** Found from the panel's own read-back (RDDPM 0Ah, RDDMADCTL
0Bh, RDDCOLMOD 0Ch through SDO on pin 39, at 1 MHz): commands without
parameters arrived (SLPOUT, DISPON, INVON: power mode 0x9C); **no
parameter did** (MADCTL read 0x00, COLMOD 0x66: the reset values) and no
pixel landed. D/C worked (a command sent with D/C high was ignored). The
driver sent a command and its parameters as two SPI transfers, each a
continuous transfer of the LPSPI (`TCR.CONT`) with the LPSPI's own chip
select (PCS0 on pin 38), which rises between them; the panel drops a
command whose select rises before its parameters. Holding the select low
on a GPIO across the two transfers did **not** help either, so the
controller also does something on SCK or SOUT between two such transfers
(not looked at with a logic analyser; `soc/imxrt/lpspi.ad` has the
hypotheses, unverified). Two bytes in one transfer with D/C low both
arrived as commands; a bit-banged command + parameter with the select low
throughout landed (MADCTL 0x48 and 0x28, COLMOD 0x55 read back). One
continuous transfer opened and never closed made every read-back 0xFF (not
understood, not used).

**The fix** (hardware-proven with a diagnostic build, then put in properly:
`boards/teensy41/panel.ad`, `drivers/display/st7796.ad`,
`soc/imxrt/lpspi.ad`): pin 38 is a **GPIO** chip select (GPIO1_IO28) that
the display driver raises and lowers at the start of every command and
leaves low through the command's parameters and pixel data; the LPSPI
sends plain frames (no continuous transfer). With that MADCTL 0x28 and
COLMOD 0x55 read back and the console is on the screen (the text read by
eye), at 1 MHz and at 15 MHz; a camera showed the same full screen of text
intact at 30 MHz too.

**Measured.** A full 480 x 320 redraw at 15 MHz (14.67 MHz on the wire) in
8-bit frames takes 211 ms of the display thread (the estimate was 177: it
left out the gaps between frames, section 6). Read-back is only right at a
low clock (garbage at 15 MHz, as the data sheet's 150 ns read cycle says).
Reading pixels back (RAMRD 2Eh) gave zeros and was not pursued.

**Touch.** The FT6336U did not answer on I2C until the module's **CTP_RST
was tied to 3.3 V** (left open the chip stays in reset). Then: chip 0x64,
vendor 0x11, events arriving; LPI2C1 works on the real chip.
`/dev/touchctl` showed `errors 5` and `dropped 7` after 23 events: the
dropped ones are a ring of 16 nobody was reading (23 - 16), the errors are
polls the chip did not answer (`drivers/input/ft6336.ad` has what they
mean; since then one unanswered poll no longer makes the driver look for
the chip anew).

**Why the tests did not see it.** The panel model took every byte the SPI
model shifted out, whatever the chip select did. Now the model takes a byte
only while its select is low and ends the command at a rising select, the
LPSPI model raises PCS after every frame that is not continuous, and the
test images drive the Teensy's own bus code (`boards/teensy41/panel.ad`).
The old driver against the new models: the panel checks fail (no
parameter, no pixel).

**Still not seen on hardware** (to check after the next flash, section 3):
pixel data as 32-bit transmit-only frames (`echo wide off >
/dev/screen/ctl` goes back to bytes), the read-back self-test's line,
`CFGR1.NOSTALL` clear, the changed `lpspi_transfer` (nothing uses it), the
touch driver's new handling of unanswered polls, touch coordinates and
orientation, backlight dimming, the panel's sleep and wake, `/dev/draw` and
flick on the real panel, the CardKB, the module's SD socket (`SD_CS`: not
used; the Teensy's own socket is).

### The boot's time

What the 5.7 s were, read from the code (every delay before the scheduler
is counted in cycles at 600 MHz while the core runs at the ROM's 396 MHz,
so each lasted 1.5 times what it asks):

| Part | Then | Since 2026-12-04 |
|--|--|--|
| LED stage flashes 2 and 3 | 2.8 s | off (`T41_STAGE_FLASHES = 1` for bring-up) |
| LED stage flash 4 (the "2.0 s" between `sd:` and `psram:`: it runs there, at the start of `board_late_init`) | 2.0 s | off |
| PSRAM detection and test (one word per 4 KB of the 32 MB written and read back, a walking bit) | about 10-30 ms (uncached FlexSPI reads) | the same: it is what keeps a bad chip out of the heap before anything is put there, and it is cheap; a fuller test would cost seconds every boot for a part that either answers or does not |
| panel reset and wake-up (5 + 1 + 3 x 120 + 20 ms of waits) | 0.57 s | in the display thread, sleeping: the console's text cells start at once, the panel shows them all when it is ready |
| clock table, four clock levels measured (4 x 10 ms), the ROM's clock measured (10 ms), four 256 KB memory-speed passes | about 0.1 s | off (`T41_BOOT_MEASURE = 1`, or `echo measure > /dev/power/ctl` for the levels) |
| the console output itself: 115200 baud is 87 us a byte, and every byte before the prompt is waited for | about 2,000 bytes, 0.17 s | about 1,100 bytes, 0.1 s: the clock table, the uSDHC clock and the cache line go to `/dev/kmesg` only |
| SD probe with no card (two 1 ms waits, then commands that time out in the controller after 64 card clocks) | about 3 ms | the same |
| the shell starting (its start-up lines, about 230 bytes, are most of it) | about 0.2 s measured | the same; its debug lines are the shell's to drop |

Expected now, reset to `hamsh$`: about 0.15 s (the boot ROM, then about
0.1 s of console bytes and 20-40 ms of work). The boot writes its own time
line into `/dev/kmesg`: `grep 'boot: ' /dev/kmesg` prints a line per stage,
in microseconds from the first instructions (the cycle counter at the
clock of the moment, then GPT1's 1 MHz count once the scheduler runs),
ending at `console: first read (the shell's prompt is out)`.

The rest of this page was written before the board arrived. This page is the plan for the first
power-up of the kit (a ProtoSupplies "Teensy 4.1 Fully Loaded" with 32 MB of
PSRAM, a 3.5" 320 x 480 ST7796U SPI panel with FT6336U touch, a CardKB-type
50-key I2C keyboard) and the record of what was checked without it.
The board's reference page is [`teensy41.md`](teensy41.md).

## 1. Wiring

All signals are 3.3 V. **The Teensy 4.1's pins are not 5 V tolerant.**

| Part | Its pin | Teensy 4.1 pin | Notes |
|--|--|--|--|
| USB-serial cable (PL2303, 3.3 V) | black, GND | GND | |
| | white (its RX, into the PC) | pin 1 (TX1) | LPUART6 = `Serial1`, 115200 8N1; checked on the real board 2026-12-04 (the colours were the other way round here before, and nothing arrived) |
| | green (its TX, out of the PC) | pin 0 (RX1) | |
| | red (5 V) | **not connected** | the Teensy is powered by its USB |
| Panel (14-pin header, by the module's own labels) | VCC | 3.3 V | the listing recommends 5 V; power it from 3.3 V, or measure that its logic outputs (SDO, CTP_INT, CTP_SDA) stay at 3.3 V before connecting them |
| | GND | GND | |
| | LCD_CS | pin 38 | **a GPIO** (GPIO1_IO28) since 2026-12-11, low from a command through its data; not the LPSPI's own chip select (the record above) |
| | LCD_RST | pin 8 | GPIO, active low |
| | LCD_RS | pin 9 | D/C, GPIO: 0 command, 1 data |
| | SDI (MOSI) | pin 26 | LPSPI3 SDO |
| | SCK | pin 27 | LPSPI3 SCK |
| | LED | pin 7 | the backlight: FlexPWM1 (dimming) |
| | SDO (MISO) | pin 39 | LPSPI3 SDI. Optional: the read-back self-test at the panel's start uses it (`panel: read back ...` in `/dev/kmesg`); without it the line says `no read line` and the panel works the same |
| | CTP_SCL | pin 19 | the same I2C bus as the keyboard; touch controller FT6336U at 0x38 |
| | CTP_RST | **3.3 V** | **required**: left open, the touch chip stays in reset and does not answer (found 2026-12-11). Not a Teensy pin: the driver never resets the chip |
| | CTP_SDA | pin 18 | |
| | CTP_INT | (not connected) | the touch panel is polled |
| | SD_CS | (not connected) | the module's SD socket is not used (the Teensy's own is); it shares SDI/SCK/SDO, so leave it unconnected or tie it to 3.3 V |
| CardKB (Grove cable) | GND (black) | GND | |
| | VCC (red) | 3.3 V | specified for 5 V; try 3.3 V first (its ATmega8A runs there at its clock, but this is untested), or use a level shifter |
| | SDA (yellow) | pin 18 | LPI2C1, 100 kHz, open drain with the Teensy's 22 k pull-ups |
| | SCL (white) | pin 19 | |

Why SPI1 (pins 26/27/39, with pin 38 beside them) and not the usual SPI on pins 10-13: pin 13 is
the LED, and the LED is the only thing that shows how far a boot got before
the console works.

## 2. Programming it

```sh
make BOARD=teensy41 ADDER=../adder
teensy_loader_cli --mcu=TEENSY41 -w -v build/teensy41/hmicro.hex
```

then press the program button on the Teensy (or open the `.hex` in PJRC's
Teensy Loader and press the button). After the write the loader restarts the
board. There is no reset button: to restart, power-cycle it, or `halt 0`.

What the loader does with the file (checked by `tests/imxrt/check_boot.py`
against `teensy_loader_cli.c`): it takes addresses from extended linear
address records only (type 4; a segment record would not be translated),
subtracts the FlexSPI base 0x60000000, writes 1024-byte blocks (always the
first, whose write erases the chip; then only blocks with data that is not
all 0xFF) and accepts up to 7936 KB. The image is about 715 KB.

**Without the button** (since 2026-12-04): when the Teensy runs Hamnix
Micro, `make BOARD=teensy41 flash` (tools/t41flash.py) finds it among the
`/dev/serial/by-id/usb-Hamnix_Micro_*` consoles (the one whose `uname -m`
says `teensy41`; a Feather is left alone), types `echo loader >
/dev/power/ctl` there and runs `teensy_loader_cli --mcu=TEENSY41 -w -v
build/teensy41/hmicro.hex`. With no such Teensy it waits for the button.
At the board's own prompt, `echo loader > /dev/power/ctl` or `halt loader`
does the same restart: interrupts off, the USB console and the UART
drained, then `BKPT #251`, which the Teensy's bootloader chip (an MKL02 on
the debug port) answers by restarting into PJRC's bootloader, as PJRC's own
core does (`_reboot_Teensyduino_`, teensy4/usb.c). A Teensy locked into
secure mode (OCOTP CFG5 bit 1) is refused: PJRC restarts those through the
NXP ROM instead, which is not done here. In QEMU the breakpoint ends in the
fault report (make test checks that the command reaches it).

**Recovery:** holding the program button for 13 to 17 seconds erases the
flash and restores PJRC's blink program (PJRC's Teensy 4.1 page). Nothing
Hamnix Micro does can prevent that.

## 3. What should happen

Open the console first: `picocom -b 115200 /dev/ttyUSB0`.

| What you see | Meaning |
|--|--|
| LED on at once, steady | the boot ROM started our image (`vectors.S`, the first instruction) |
| the banner `Hamnix Micro 0.8 (milestone 8) -- ARM Cortex-M7, Teensy 4.1 (NXP i.MX RT1062)` | the console works |
| `psram: 1 chip(s): 8 MB (id ...) at 0x70000000`, then `psram: test passed; 2 MB for file data, 6 MB of program memory` (two 8 MB chips: 4 and 12) | the PSRAM works (section 4) |
| `panel: ST7796 480 x 320 on LPSPI3 ... the console, 80 x 24` | the panel's console was started; the panel itself is reset and woken in the background (it says this even with no panel attached: the bus is write-only) |
| `panel: read back colmod 0x55 madctl 0x28 (ok)` (about 0.4 s later; `grep 'panel: read' /dev/kmesg`) | the panel took its settings: the write path works. `(MISMATCH)`: it answers with other values (the driver or the wiring of LCD_CS, LCD_RS, SDI, SCK); `(no read line)`: all 00 or FF, SDO is not wired or no panel is there |
| `keys: CardKB polled at 0x5F on I2C (pins 18/19)` | the keyboard is polled |
| `home: /home is /sd/home, on the card` | a card is in: the home directory (`cd`, `~`) is the folder `home` on the card, made if the card had none; what is saved there is there after a restart and on a PC. Without a card: `home: /home is in memory (no card): what is saved there is lost at a restart` ([`../namespaces.md`](../namespaces.md), "The home directory") |
| the LED blinks once a second | the scheduler runs |
| `hamsh$` on the UART **and** on the panel | the shell |

Since 2026-12-04 the clock table, the uSDHC clock and the cache line go to
`/dev/kmesg` only (`cat /dev/kmesg`), and nothing is measured at boot.

**If the boot stops**, the LED stays on steady. `T41_STAGE_FLASHES = 1` in
`boards/teensy41/board.ad` brings back the first-boot stage flashes (2, 3
and 4 flashes after the RAM set-up, the console and the kernel; they cost
4.8 s). A fatal error always repeats its code forever: N short flashes and
a 1.5 s pause (3 = a fault before the scheduler). `T41_BOOT_MEASURE = 1`
brings back the boot measurements (each clock level, the ROM's core clock,
OCRAM and PSRAM speed with the data cache off and on); `echo measure >
/dev/power/ctl` measures the clock levels at any time.

Then try, at the prompt (on either the UART or the CardKB):

```
cat /proc/meminfo                 # PSRAM: the Ext lines
free                              # a row per pool: kernel, ram, psram, files
cat /proc/blocks                  # where each process is: the shell in ram
ls /bin | wc
cat /dev/screen/ctl               # size 480 320 depth 16 text 80 24 madctl 0x28 invert 1 ... errors 0 wide 1 readback ok colmod 0x55 madctl 0x28
cat /dev/screen/text              # what the panel shows, as text
```

If the panel's colours are wrong or black shows as white:

```
echo invert off > /dev/screen/ctl     # IPS glass normally needs inversion ON
echo rgb > /dev/screen/ctl            # colour filter order (bgr is the default)
echo madctl 0xe8 > /dev/screen/ctl    # landscape the other way round (0x28 is the default)
```

If the screen shows garbage or nothing while `readback ok` is shown, send
the pixel data as plain bytes (the way proven on 2026-12-11) and compare:

```
echo wide off > /dev/screen/ctl       # 8-bit frames for pixel data; `wide on` is the default (32-bit frames)
```

## 4. PSRAM

`soc/imxrt1062/psram.ad`. Both chip types the Teensy 4.1 is sold with are
recognised by their ID (command 0x9F): AP Memory APS6404L (8 MB) and ISSI
IS66WVS16M8FBLL (16 MB; IS66WVS8M8 8 MB), one or two chips. The pads (with
SION), clock (FlexSPI2 root 105.6 MHz), timing, LUT and probe order are
PJRC's from its start-up code (`configure_external_ram`, checked value by
value in `kittest.sh`), which runs on every Teensy 4.1 with PSRAM. After a
quick test (a word in every 4 KB, a walking bit), a quarter holds **file
data** (files in `/` no longer compete with kernel stacks for the 180 KB
kernel heap) and the rest is **program memory**: the program arena's
second range. Big programs (a block that is or may grow to 128 KB) and
those marked for it (flick, play, edit) are put there first, the shell and
small commands in the on-chip 704 KB (handbook section 5.3).

Caches: after the PSRAM test the kernel turns the Cortex-M7's **data cache
on** (it was off until 2026-12-03), with OCRAM and PSRAM write-back,
write-allocate; TCM is never cached. The MPU keeps the 256 MB FlexSPI2
window closed except its first 32 MB, and FlexSPI2 answers every address of
those 32 MB (the last chip is mapped as 32 MB, a mirror past its end), so a
speculative read can never stall the bus. A process reaches only its own
block there. `T41_DCACHE = 0` in `boards/teensy41/board.ad` keeps the cache
off if it is suspected.

**To check on the board:** the `psram:` lines (chips and IDs as fitted);
that `memory speed` gives plausible numbers (from the data sheet, about
40 MB/s for PSRAM with the cache off; OCRAM several times faster; both
much faster within the cache); `cat /proc/blocks` while flick runs shows it
in `psram`; flick, Music and the editor behave as on a board without PSRAM;
and `cp /sd/bin/...` programs run (handbook 5.4).

## 5. The CardKB's keys

The CardKB has Shift, Sym and Fn but no Ctrl. `drivers/input/cardkb.ad`
turns its codes (from M5Stack's firmware) into what a terminal sends:

| Key | Sends |
|--|--|
| letters, digits, Shift, Sym | as printed on the keys |
| Del | Backspace (8); Shift+Del 127 |
| Enter | CR; Fn+Enter LF |
| Esc, Tab, Space | 27, 9, 32 |
| arrows | ESC [ A / B / C / D |
| **Fn + letter** | **Ctrl + letter**: Fn+C interrupt, Fn+D end of input, Fn+Z, Fn+R history search, Fn+A/E ... |
| Fn + left / right | Home / End (ESC [ H, ESC [ F) |
| Fn + up / down | Page up / down (ESC [ 5 ~, ESC [ 6 ~) |
| Fn + Del | Delete forward (ESC [ 3 ~) |
| Fn + 1 .. 0 | F1 .. F10 |
| Fn + , / . | < / > |

The keyboard is polled every 20 ms; it has no key-release and no interrupt.
If it is not plugged in, its reads are refused and counted, and polling
goes on, so it can be plugged in later.

## 6. Clocks for the panel

The RT1062 data sheet gives an **absolute maximum of 30 MHz** for LPSPI
(IMXRT1060CEC, table 57, note 1), and the ST7796S data sheet a serial write
cycle of at least 66 ns, that is **15 MHz** (read: 150 ns). The LPSPI clock
root is at its reference-manual maximum of 132 MHz (PLL2 / 4), so the
possible SCK steps are 66, 44, 33, 26.4, 22, 18.9, 16.5, 14.7 ... MHz; the
panel runs at 14.67 MHz (`T41_PANEL_SPI_HZ` = 15 MHz asked,
`boards/teensy41/panel.ad`: the highest step not above the data sheet's
limit) and is read back at 1 MHz (`T41_PANEL_READ_HZ`). On this board the
console also drew correctly at 30 MHz (2026-12-11, seen by camera: one
board, short wires, room temperature); many people run these panels at
40-80 MHz. Both are outside the panel's data sheet, so 15 MHz stays the
default.

What a full screen (307,200 bytes) costs: the LPSPI sends plain frames, and
between two frames it waits its three delays (17 root clocks here, nearly
two bit times). In 8-bit frames a byte takes 89 root clocks, 674 ns:
207 ms a screen, **211 ms measured** (2026-12-11). Pixel data now goes in
32-bit transmit-only frames, 76.25 clocks a byte: **178 ms expected, not
yet measured**; the bits alone would be 164 ms. The console sends only the
cells that changed (a keystroke is one 6 x 13 cell, 156 bytes) and redraws
the whole screen only to scroll.

## 7. What was checked without the board, and what was not

Checked (`make test-teensy`, logs in `build/imxrt/`):

* **Boot image** (`check_boot.py`, 52 checks): FCB, IVT, boot data, vector
  table against NXP's structure definitions; the FCB word for word against
  PJRC's Teensy 4.1 FCB; the HEX file against the loader's rules (record
  types, the translated window, the first block); the `/bin` window and its
  MPU region.
* **Pins** (`check_pins.py`): every pin-mux call of the board, its devices
  and the PSRAM driver against NXP's `fsl_iomuxc.h` and PJRC's pin table, every
  pad-control value composed from the header's fields, the panel's GPIO bits
  against the Teensy pins they claim to be.
* **Register constants** (`check_regs.py`): FlexSPI, CCM and LPSPI constants
  of the new code against `MIMXRT1062.h`.
* **Programs in place** (`t41mem.sh`): the Teensy's own `/bin`, RWPI, run in
  place in QEMU in the Teensy's memory map: the whole shell session of
  `make test`, and now a second shell beside the first.
* **Kit drivers** (`kittest.sh`): PSRAM detection against a FlexSPI2 model
  (two ISSI chips, one still in QPI mode from a warm restart; one AP Memory
  chip; none), the LUT and port set-up; the ST7796 initialisation order and
  the console drawn into a panel model, read back as text **from the
  model's pixels** and written as `build/imxrt/kit/panel.png`; the CardKB's
  codes. Since 2026-12-11 the test drives the Teensy's own panel bus code
  and the panel model minds its chip select as the real panel does (the
  record of the panel's first power-up, above). These models are my reading of the documents: they prove the drivers
  do what that reading requires, not that the reading is right. They found
  one real fault (an invisible cursor on blank lines), and missed the one
  that kept the real panel dark.

Not covered: whether the boot ROM accepts the image, the clocks it leaves,
FlexRAM's behaviour, the PSRAM's real timing at 105.6 MHz, the panel's real
initialisation needs (some modules want the vendor's extra registers set:
none are sent), its colour order and inversion, the CardKB at 3.3 V, the
real I2C timing, everything electrical. (Much of this has since been seen
on the board: the records at the top of this page.)
