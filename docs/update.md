<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Updating the system over the console line

On the Adafruit Feather nRF52840 a new Hamnix Micro image can be installed
through the console's serial cable, and the board restarted into it, with
nobody pressing a button:

```sh
make BOARD=feather-nrf52840 ADDER=../adder
tools/hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2
```

**None of this has run on a real board.** Everything below has run in
Renode against this tree's models of the chip's flash controller, watchdog
and UART, and on the PC against a model of the flash controller; "What is
proven and what is assumed" at the end lists what that leaves open. The
first use on a board needs the bootloader's USB drive once, because the
layout of the application area changes ("First installation").

Only this board has it. `halt fwupdate` on any other board restarts it
with status 70.

## The parts

| Part | Where | What |
|--|--|--|
| stage-0 | `boot/nrf52/stage0.S`, 8 KB at the start of the application area (4,900 bytes used) | a vector table, a table of numbers, a reset stub that copies the flasher to RAM and enters it |
| the flasher | `boot/nrf52/flasher.c`, `hw_nrf52.h`, `crt.S`; a 4.7 KB blob inside stage-0 that runs from the top 16 KB of RAM | at every reset: checks the system image and starts it, or stays and speaks the protocol below on the console UART |
| the image table | 32 bytes at +0x100 of the system image (`boards/feather_nrf52840/vectors.S`) | magic, length, CRC-32, two state words |
| the kernel's side | `soc/nrf52/fwupdate.ad`, two lines in `board_halt` | `halt fwupdate`, `halt fwconfirm`: copy the flasher out of stage-0 to RAM and enter it; one line of the boot report |
| the host tool | `tools/hmflash.py` | everything from the PC |
| the build | `boot/nrf52/stage0.mk`, `scripts/mkfwimage.py` | `hmicro.bin`, `.hex`, `.uf2` = stage-0 + the system image with its length and CRC |

Nothing of the update is in the kernel image: the kernel carries no flash
code. The flasher exists once, in stage-0, and is used for all three
jobs.

## Flash layout

| Address | What | Written by an update? |
|--|--|--|
| 0x00000..0x26000 | MBR, SoftDevice | never |
| **0x26000..0x28000** | **stage-0** (4,900 bytes used) | only with `hmflash.py --update-stage0` |
| **0x28000..** | **the system image**: vector table, image table at 0x28100, kernel, unused space, `/bin` at 0x60000, `.data` values | yes |
| ..0xAD000 | erased | erased if not blank |
| 0xAD000.. | (bootloader 0.2.6 writes nothing here) application data, bootloader at 0xF4000, its settings | never |

The flasher changes flash in exactly two functions, `fl_erase_page` and
`fl_write_word` in `flasher.c`. Both refuse any address outside
0x26000..0xAD000, and outside 0x28000..0xAD000 unless stage-0 was unlocked
for this run, **before** they touch the flash controller. Whatever a host
sends, the bootloader, its settings page, the MBR, the SoftDevice and the
UICR are out of reach. As long as those are intact, a double tap on reset
and a copy of `hmicro.uf2` restores the board whatever happened to the
rest.

The image table:

| Word | Content |
|--|--|
| 0 | magic 0x57464D48 ("HMFW") |
| 1 | 1 (the table's version) |
| 2 | length of the image in bytes from 0x28000 |
| 3 | CRC-32 (as zlib's) of those bytes without words 3, 4 and 5 |
| 4 | **tried**: 0xFFFFFFFF until stage-0 starts the image for the first time, then 0 |
| 5 | **confirmed**: 0 once the image is confirmed, else 0xFFFFFFFF |

The image's state follows from the last two: **confirmed** when word 5 is
0; **fresh** when both are 0xFFFFFFFF; **tried** for anything else. Each
of the two words is written once (twice only if a power cut interrupted
its write), within the two writes between erases that the product
specification allows for a flash word.

The unused space between the kernel and `/bin` is part of the image and of
its CRC, as 0xFF; so `hmicro.hex` and `hmicro.uf2` now define every byte
from 0x26000 to the end of the image (the `.uf2` is 174 KB longer than
before).

RAM: the flasher is linked for 0x2003C000..0x20040000, the end of the
program arena (4.7 KB of code and constants, 6.2 KB of buffers, the rest
stack). The kernel reserves nothing for it: `halt fwupdate` copies the
blob there after interrupts are off for good, over whatever process was
there. In normal operation the feature uses no RAM.

## What happens at a reset

Adafruit's bootloader starts an application by loading the stack pointer
and the reset address from the first two words of the application area:
stage-0's. The reset stub copies the flasher to RAM and enters it
(`FW_MODE_BOOT`). The flasher, interrupts off:

1. checks the image: magic and version, a sane length, the CRC-32 of the
   whole image (about a tenth of a second by arithmetic; not measured), a
   stack pointer in RAM and a reset address inside the image;
2. looks at its state:

| Image | State | Then |
|--|--|--|
| valid | confirmed | start it: set VTOR to its table, load its stack pointer, jump to its reset handler. No peripheral was touched |
| valid | fresh | start the watchdog (15 s; it cannot be stopped), write the "tried" word, start the image **on trial** |
| valid | tried | stay in the flasher ("the image was started on trial and did not confirm") |
| not valid | | stay in the flasher ("no valid system image in flash") |

When it stays, it takes the console UART (115200 8N1, polled), blinks the
red LED fast (a few times a second, where the system's heartbeat is once
a second), prints two lines of text and then waits for a host **for
as long as it takes**. It prints `[fw] flasher waiting (tools/hmflash.py)`
after every few seconds of silence. It never starts an image that failed
the check, and it never gives up waiting.

### The trial

A newly installed image is started once with the watchdog running. The new
system has to confirm itself: `halt fwconfirm` at its shell prompt, which
`hmflash.py` types as soon as it sees the prompt and has checked that the
system reports the CRC of the image it sent. That proves the new system
boots, runs programs, and has a console that works in both directions,
which is what the next update will need.

```
           hmflash: image written, state "fresh"
                         |  reset
                         v
   stage-0: valid + fresh -> watchdog on, "tried" := 0, start image
                         |
        +----------------+---------------------------+
        | system reaches its prompt                  | hangs, crashes, resets,
        | `halt fwconfirm`                           | no console, nobody confirms,
        v                                            | power cut
   flasher: "confirmed" := 0,                        v
   waits for the watchdog's reset          a reset (the watchdog's after
        |  (15 s after the start             15 s at the latest)
        v   at the latest)                           |
   stage-0: valid + confirmed                        v
   -> start image, no watchdog            stage-0: valid + tried
                                          -> flasher, waits for hmflash
```

Why the watchdog reset after the confirmation: a started nRF52840
watchdog cannot be stopped or reconfigured and keeps running through a
soft reset; only its own reset (or the reset pin, or a power cycle) clears
it. So after writing "confirmed" the flasher simply waits for it to
strike, and the system then starts clean, without a watchdog. The kernel
never has to feed one. An update therefore costs up to 15 s of waiting
after the confirmation. If the flasher finds the watchdog running (the
trial image reset itself), it feeds it for as long as it runs.

`hmflash.py --no-trial` writes the image as confirmed: no watchdog, no
confirmation, and nothing that brings the board back to its flasher if
that image does not start. An image copied to the bootloader's drive is
"confirmed" as built, for the same reason: there is no host to confirm it.

## What a power cut or a bad image does

| When | State afterwards | To recover |
|--|--|--|
| before the flasher erased anything | the old system starts | run `hmflash.py` again |
| after the table's page was erased, at any point until it is rewritten (including in the middle of an erase or of a page) | flasher: "no valid system image" | run `hmflash.py` again: pages that are already right are skipped |
| in the middle of the table's page | flasher: its magic word is the last word written in that page | the same |
| while stage-0 writes the "tried" word | still fresh (the trial starts at the next reset), or tried: flasher | nothing, or run `hmflash.py` again |
| during the trial | flasher: "started on trial and did not confirm" (the image itself is intact) | run `hmflash.py` again: only the table's page is rewritten, new trial |
| while the "confirmed" word is written | confirmed, or still tried: flasher | nothing, or run `hmflash.py` again |
| the new image hangs, crashes, or has a dead console | the watchdog resets it within 15 s of its start; flasher | install a good image with `hmflash.py` |
| the new image resets itself | flasher at once (it was tried); the watchdog is still running and the flasher feeds it | the same |
| the new image works but nobody confirms it in 15 s | the same | the same; or `--no-trial` |
| the host tool dies, the cable is pulled | flasher, waiting, in the middle of whatever it was | run `hmflash.py` again |
| `halt fwupdate` typed by hand with no host | flasher, waiting; nothing was erased | press reset: the system starts again. Or run `hmflash.py` |
| during `--update-stage0` | **possibly nothing that starts** | double-tap reset, copy `hmicro.uf2` |

The order that makes the first rows true is kept by the flasher itself,
not only by the tool: it refuses (`order`) to change a page of the image
other than the table's while a table (its magic word) is in flash. So the
table goes first, and comes back last.

What is **not** covered:

* A fault in stage-0 or in the flasher. They are 4.9 KB that every start
  now goes through. If stage-0 is wrong on the chip in a way the emulator
  does not show, the board does not start at all; the bootloader's drive
  recovers it.
* A half-written **word**. The models write a word or do not. On the
  chip a cut during the 41 µs of a word write leaves an undefined word.
  Everywhere in the image the CRC catches that. For the two state words
  the rules are chosen so that every outcome is one of the states the
  image had or was about to have: "tried" is anything but all ones,
  "confirmed" is exactly zero.
* An image that passes the trial and fails later. The trial ends with the
  first prompt and one command.
* A new image whose `halt fwupdate` is broken while everything else
  works: it would be confirmed, and the next update would need the
  bootloader's drive. `hmflash.py` does not test that path before
  confirming.
* Flash wear: a page is erased at most twice per update (the table's
  page; other pages once, and not at all if they do not change). The
  chip is specified for 10,000 erase cycles.

## The protocol

Strictly request and response: the host sends one frame and waits for the
answer. The nRF52840's processor is stalled while flash is erased (about
85 ms) or written (41 µs a word), and the UART would lose bytes sent
meanwhile; nothing is sent meanwhile.

A frame, in both directions, little-endian:

| Bytes | |
|--|--|
| 4 | sync: A5 48 46 5A from the host, A5 68 66 5A from the board |
| 1 | command; the answer has it with bit 7 set |
| 1 | sequence number; the answer repeats it |
| 2 | n, the payload's length (at most 4096) |
| 4 | argument; in an answer the status (low byte) and a detail |
| n | payload |
| 4 | CRC-32 of everything after the sync |

| Command | Argument, payload | Answer |
|--|--|--|
| 1 hello | | sixteen words (protocol 1, stage-0 version, page size, 0x26000, 0x28000, 0xAD000, largest payload, why the flasher runs, whether the image is valid and if not why, its state (fresh, tried, confirmed), length and CRC, watchdog running, stage-0 unlocked, receive errors), then a line of text that says it waits for ever and starts only a checked image |
| 2 crcs | address of a page; a count up to 256 | that many CRC-32s of whole pages (how the host finds out what differs without sending it) |
| 3 page | address of a page; its 4096 bytes | done: same / written / erased |
| 4 erase | address of a page | done: same (it was blank) / erased |
| 5 boot | the image's CRC | checks the image in flash as at a reset; if it is valid and has that CRC, answers and resets the chip |
| 6 unlock | a fixed key | stage-0's two pages may be written until the next reset |

Status: 0 ok; 1 the frame's CRC was wrong; 2 not understood; 3 range; 4
order; 5 the page did not erase; 6 it did not read back as sent; 7 the
flash controller did not become ready; 8 the image does not pass; 9 wrong
key.

What the flasher does with a page: the frame's CRC must be right (it
covers the address and the data), the address must be a page it may
write; if flash already holds exactly these bytes, nothing is written
("same"); if every word that differs is blank in flash, only those words
are written; otherwise the page is erased and written. Words that are
0xFFFFFFFF are not written. Then the page is read back and compared.

It answers every frame whose CRC is right with one frame, and a frame
whose CRC is wrong with status 1 and no action. It sends no frame unasked;
its text lines never contain a sync. A frame that stops in the middle is
dropped after about 0.4 s without a byte (counted in polls of a loop: the
value is rough). A host can turn up at any time and say hello: the
flasher is always hunting for a sync between frames, and a host that gets
no answer twice sends 4 KB of zeros first, which ends any frame the
flasher may be in the middle of.

What `hmflash.py` does with it is in its `--help`: find the board (shell
prompt, flasher, or `hmterm.py`'s shared mode), hello, the CRCs of all 135
pages, erase the table's page, send the pages that differ, erase what is
not blank behind the image, send the table's page, boot, wait for the
prompt, compare the reported CRC, confirm, wait for the restart. A
request is repeated on a timeout or on status 1, 5, 6, 7. Its exit status:
0 the board runs the image; 1 arguments or file; 2 the board does not
answer; 3 the update or the trial failed.

`hmflash.py --dry-run` lists the pages that differ and writes nothing. It
has to enter the flasher to ask (so it restarts the system: `halt
fwupdate`, then `boot`).

## First installation, and the last resort

The first image with a stage-0 has to go on through the bootloader's
drive, as every image did before (the old image has no flasher, and the
layout changes):

1. double-tap reset; the `FTHR840BOOT` drive appears;
2. `cp build/feather-nrf52840/hmicro.uf2 /media/$USER/FTHR840BOOT/ && sync`.

The same two steps are the last resort whenever the board neither starts
nor answers `hmflash.py`.

What Adafruit's bootloader 0.2.6 accepts as an application (its sources,
tag 0.2.6, `lib/sdk11/components/libraries/bootloader_dfu/bootloader.c`,
`bootloader_app_is_valid`, and `src/usb/uf2/ghostfat.c`): the first word
of the application area is not 0xFFFFFFFF; its settings page says "bank 0
valid"; and a CRC-16 over the application only if the settings hold a CRC
other than 0. A UF2 copy ends with `update_status.app_crc = 0; // skip CRC
checking with uf2 upgrade`, so after a UF2 installation the bootloader
does not look at the contents again, and an image that changes underneath
it stays "valid". stage-0's first word (its stack pointer) is never
erased by a normal update. **If the application was ever installed
another way that stores a CRC (the bootloader's serial or Bluetooth DFU),
a self-update would make the bootloader refuse to start the application;
copying the `.uf2` once clears that.**

`hmicro.elf` is now the system image alone, with an image table that has
no CRC: do not flash it with a debug probe; flash `hmicro.hex`.

## Tests

| Test | What |
|--|--|
| `tests/nrf52/fwhost/run.sh` (`fwsim unit`) | `flasher.c` compiled for the PC: `fl_erase_page` and `fl_write_word` refuse 20 addresses outside the range (MBR, SoftDevice, the limit, bootloader, settings, UICR, RAM, peripherals, wrap-around), stage-0 while locked, unaligned addresses, and in every case have not written one register of the flash controller. 211 checks |
| the same (`test_hmflash.py`) | `hmflash.py`'s frames, the three file formats, the plan; its protocol code against the PC build of the flasher: install, resume, a damaged byte, power cuts, range and order rules, the state words; the command line with `--cmd`. 43 checks |
| `tests/nrf52/fwupdate_test.py` (step `fwupdate` of `make test-nrf52`; about seven minutes) | the Feather image in Renode with `hmflash.py` at the emulated UART: a full install into an erased area with the trial, the confirmation and the watchdog's restart; A → B from the shell; the same image again; a dry run; `hmterm.py`'s shared mode; the refusals; the host dying in mid-frame; damaged and short frames; ten power cuts (in an erase, in a page, in the table's page, at the "tried" word, during the trial, at the "confirmed" word, before anything was written); an image that hangs; an image that resets itself, so that the watchdog runs on into the flasher, which feeds it; stage-0 updated on request. After each: flash compared with the file bit for bit, the model's counters, stage-0's CRC. 88 checks |
| `tests/nrf52/check_image.py` | stage-0's vectors and table, the blob, that the flasher links entirely into its RAM region with no outside reference and no FPU instruction, the image table and its CRC, that every number shared between C, Adder and Python is the same |
| every other Renode test of `make test-nrf52` | now starts the way the board does: a stand-in for the bootloader (`tests/nrf52/fakeboot.S`), stage-0, the image check, the system |

The flash model (`tests/nrf52/renode/HmNrfNvmc.cs`, and the same rules in
`tests/nrf52/fwhost/fwsim.c`): flash changes only through the controller;
a write without WEN or an erase without EEN changes nothing and is
counted; a write only clears bits; an erase takes 85 ms and a word 41 µs
of READY = 0 (the model's processor is not stalled; it waits for READY as
the flasher does anyway); a third write to a word since its page's erase
is counted; every operation outside 0x26000..0xAD000 is counted; a power
cut can be placed at the n-th erase (the page is left as rubbish) or the
n-th word. The tests demand zero in each of those counters. Gaps of the
Renode model: between a reset and the first access to the flash controller
after it, a stray write to flash would go through unnoticed; the model's
processor is not stalled during an erase or a write; and only the
firmware-update tests run it in its strict mode, because watching every
access to flash slows the emulation enough to upset the timing of other
tests (in the other Renode tests the flash is watched only while the
controller is in write or erase mode).

## What is proven and what is assumed

**On the real Feather nRF52840 Express, 2026-11-28** (bootloader 0.2.6,
PL2303 cable at 115200, image of commit `8db6a6b` installed once through
the UF2 drive):

* the image starts through stage-0; the shell is 48 KB, `MemFree` 142 kB,
  the QSPI flash mounts with the files of the earlier build;
* `hmflash.py --tty /dev/ttyUSB0 --dry-run FILE`: the flasher is entered
  from the prompt, reports `valid, confirmed` and the image's CRC, lists
  pages, writes nothing, and the system starts again;
* `hmflash.py --tty /dev/ttyUSB0 FILE` with the same image: the table page
  and the page at the image's end rewritten, five stale pages behind the
  image erased (7 pages), the flasher's CRC check, the start on trial, the
  confirmation and the watchdog's restart: 21 s, no request repeated.

Not yet done on the board: an update to a different, full image; a power
cut; a bad image; `--update-stage0`.

Shown in the emulator and on the PC, with the models named above: the
rows of the table in "What a power cut or a bad image does", except the
last (a cut during `--update-stage0` was not tried) and except that of the
bad images only two were run: one that hangs in its reset handler and one
that resets itself at once. A crash, a dead console and a confirmation
that never comes end the same way as the hang, by the watchdog, and were
not run separately. Also shown: a normal update leaves stage-0 bit for bit
alone; nothing outside 0x26000..0xAD000 is written or erased.

**Assumed, not shown** (the real chip may differ; the flasher has never
run on one):

1. The polled UARTE receive: one byte per DMA transfer, ENDRX cleared
   before STARTRX, bytes in between kept by the UARTE's own FIFO. It is
   the register sequence of `soc/nrf52/uarte_onebyte.ad`, which has run
   on the board with interrupts; polled, with interrupts off, it has not.
2. Taking the UARTE over from the running kernel: STOPRX, wait for RXTO,
   STOPTX, wait for TXSTOPPED (both waits bounded), disable, configure,
   enable. The kernel's PPI channels and TIMER1 are left as they are.
3. Flash timing: 85 ms a page erase and 41 µs a word with the processor
   stalled; the host sends nothing during them. READY is polled with a
   bound. A whole image is about a minute at 115200 baud by arithmetic
   (0.36 s a page on the line, 0.13 s to erase and write it).
4. That code running from RAM with NVMC.CONFIG = WEN writes a flash word
   by a plain store, and reads it back afterwards through the data bus;
   the instruction cache is switched off first.
5. The watchdog: it starts the 32 kHz RC oscillator by itself; it keeps
   running, with its configuration, through SYSRESETREQ; its own reset
   clears it; RR[0] is enabled after reset. This is the product
   specification as remembered, not as read from a copy.
6. That a jump from the kernel's system-call handler into RAM, with the
   MPU switched off and PRIMASK set, runs: the flasher is then in handler
   mode until the reset.
7. The loop-counted times (the 0.4 s frame gap, the LED, the text line)
   are estimates from instruction counts.
8. Bootloader 0.2.6 as described under "First installation": read from
   its sources, not observed.
9. That the 16 KB at the top of RAM are free at a reset (the bootloader's
   double-reset word is at 0x20007F7C, far below).
