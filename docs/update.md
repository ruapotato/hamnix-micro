<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Updating the system over the console line

On the Adafruit Feather nRF52840 a new Hamnix Micro image can be installed
through the console's serial cable, and the board restarted into it, with
nobody pressing a button:

```sh
make BOARD=feather-nrf52840 ADDER=../adder
tools/hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2 build/feather-nrf52840/hmicro-overflow.bin
```

The system comes in two parts: the **base** (stage-0, the kernel, the
shell and a few programs, below 0xAD000: what a UF2 copy can install) and
the **overflow part** (most of `/bin`, at 0xAD000..0xEA000, which only
`hmflash.py` installs; "The overflow part" below). The base runs alone;
the overflow part adds programs when it is there and belongs to it.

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
| the overflow part | `soc/nrf52/overflow.ad`; `fs/hvfs.ad` (`rom_x_*`), `/proc/overflow` | at boot: check the part at 0xAD000 and add its programs to `/bin`, or say why not |
| the host tool | `tools/hmflash.py` | everything from the PC |
| the build | `boot/nrf52/stage0.mk`, `scripts/mkfwimage.py`, `scripts/mkoverflow.py` | `hmicro.bin`, `.hex`, `.uf2` = stage-0 + the system image with its length and CRC; `hmicro-overflow.bin`, `.hex` = the overflow part (no `.uf2`, on purpose) |

Nothing of the update is in the kernel image: the kernel carries no flash
code. The flasher exists once, in stage-0, and is used for all three
jobs.

## Flash layout

| Address | What | Written by an update? |
|--|--|--|
| 0x00000..0x26000 | MBR, SoftDevice | never |
| **0x26000..0x28000** | **stage-0** (5,028 bytes used) | only with `hmflash.py --update-stage0` |
| **0x28000..** | **the base image**: vector table, image table at 0x28100, kernel, unused space, `/bin` (the base's programs) at 0x60000, `.data` values | yes |
| ..0xAD000 | erased | erased if not blank |
| **0xAD000..** | **the overflow part**: header, program table, programs (only when one is installed; bootloader 0.2.6 writes nothing from here on) | yes, when an overflow part is given (or `--erase-overflow`) |
| ..0xEA000 | erased | erased if not blank, when the overflow part is written |
| 0xEA000.. | application data (Arduino, CircuitPython), bootloader at 0xF4000, its settings | **never** |

**The rule: nothing below 0x26000 and nothing at or above 0xEA000 is
ever written.** The flasher changes flash in exactly two functions,
`fl_erase_page` and `fl_write_word` in `flasher.c`. Both refuse any
address outside 0x26000..0xEA000, and outside 0x28000..0xEA000 unless
stage-0 was unlocked for this run, **before** they touch the flash
controller. Whatever a host sends, the Arduino data area, the bootloader,
its settings page, the MBR, the SoftDevice and the UICR are out of reach.
As long as those are intact, a double tap on reset and a copy of
`hmicro.uf2` restores the board whatever happened to the rest.

The bound is defined once, `FW_WRITE_END` in `boot/nrf52/fwimage.h`.
`scripts/mkfwimage.py`, `scripts/mkoverflow.py`, `tools/hmflash.py`,
`soc/nrf52/overflow.ad` and the test models carry copies, and
`tests/nrf52/check_image.py` compares every one with it, and it with the
start of the bootloader's application-data area as the bootloader's
sources give it (0xF4000 - 40 KB). `hmflash.py` refuses such an address
itself, before a frame is sent; the flasher refuses it again; the flash
models of the tests count any write or erase outside and the tests demand
zero.

Until 2026-12-01 the rule was "never outside 0x26000..0xAD000": the
self-update wrote nothing that the bootloader's UF2 drive could not
rewrite, so a UF2 copy always gave a known state. The 244 KB from 0xAD000
to 0xEA000 were unused. David approved the change on 2026-12-01: "That
rule exists so we don't make a bad image this would be the solution to
allow for that rule to change. Go ahead and implement it however you see
fit." What keeps the old rule's guarantee: the base image is still the
whole of what a UF2 copy writes, it boots and is usable alone, and the
kernel uses the overflow part only when its header says it belongs to the
running base; so a UF2 copy still gives a known, working state, with the
overflow part left in flash and ignored (or used again, if the same
build's base is copied).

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

## The overflow part

Adafruit's bootloader 0.2.6 (on the first Feather) drops every UF2 block at
or above 0xAD000, so a UF2 file can only install 0x26000..0xAD000. The
flasher writes flash itself and is not bound by that. The build therefore
makes two parts:

* the **base** (`hmicro.uf2`, `.hex`, `.bin`): stage-0 and the system
  image, which must end below 0xAD000 (`__uf2_limit` in `link.ld`); its
  `/bin` holds the programs of `PROGS_BASE` in
  `boards/feather_nrf52840/board.mk`: `hamsh halt ls cat echo ps kill rm exportfs srv cpu usb netd`,
  the shell, what is needed to look around, update and recover, the
  9P server, and since 2026-12-04 srv (network mounts) and cpu, usb and netd (netd grew
  with its names: net.md 2a); they keep the overflow part below 0xE0000;
* the **overflow part** (`hmicro-overflow.bin`, `.hex`;
  `scripts/mkoverflow.py`), from 0xAD000, at most to 0xEA000: a header
  and a second program table for `/bin` with every other program, run in
  place from there like the base's.

At this commit the base image ends at 0x8BC70 (136,080 bytes below 0xAD000
to spare; it ended at 0xA52C8 with 32,056 to spare before), and the
overflow part holds 32 programs (103,208 bytes of files) in
0xAD000..0xC6680, 104,064 of its 249,856 bytes. The kernel itself stays in
the base; its room is below the `/bin` window at 0x60000 (16,752 bytes left;
the overflow does not change that).

There is deliberately no `hmicro-overflow.uf2`: bootloader 0.2.6 would
drop all of it without a word. A newer bootloader (limit 0xED000) would
write it, which would do no harm, but nothing relies on that.

The header, at 0xAD000 (`FW_OVF_*` in `fwimage.h`):

| Word | Content |
|--|--|
| 0 | magic 0x564F4D48 ("HMOV") |
| 1 | 1 (the format's version) |
| 2 | length in bytes from 0xAD000, header included, a multiple of 4 |
| 3 | CRC-32 (as zlib's) of those bytes without this word |
| 4 | the CRC word of the base image it was built with (the base's table, word 3) |
| 5 | that base image's length (its table, word 2) |
| 6 | where its program table lies, from 0xAD000 (32: right behind the header) |
| 7 | how many programs (at most 64) |

The program table has the format of the base's (`scripts/mkromfs.sh`):
four words per program, {name address, file address, size, 0}; each file
on an 8-byte boundary.

**At boot** (`soc/nrf52/overflow.ad`, from `board_late_init`, before
`init` starts the shell) the kernel uses the part only when all of this
holds, in this order: the area is not erased; the magic is there; the
version is 1; the length lies inside the area; words 4 and 5 are the
running base image's CRC and length; the CRC over the part is right; every
entry of the table lies inside the part. Then its programs follow the
base's in `/bin`, and the MPU window of `/bin` (`board_xip_hi`) reaches to
its end: one 1 MB region with 128 KB sub-regions, 0x60000..0xE0000 with
this part (the kernel's code below 0x60000 and the bootloader at 0xF4000
stay closed to processes; `check_image.py` checks both). Otherwise the
base system runs exactly as with the area erased, and says why:

```
overflow: ok, 32 programs in /bin from 0x000ad000..0x000c6680, CRC 0x4a08dba1
overflow: none (the area at 0x000ad000 is erased); /bin has the base image's programs only
overflow: IGNORED: built for another base image (base CRC 0x..., this base 0x...); the base system runs without it (cat /proc/overflow)
```

and `/proc/overflow` (key: value lines; `state` and `reason` first):

| `state` | `reason` | Typical cause |
|--|--|--|
| `ok` | `ok` | the part of this build |
| `none` | `erased (no overflow part installed)` | a first UF2 copy; `hmflash.py --erase-overflow` |
| `ignored` | `built for another base image` | **a fresh UF2 copied after an overflow install** (another build's base); a base-only `hmflash.py` update |
| `ignored` | `incomplete: its header has no magic word ...` | **a power cut or a dead host during the header's page** |
| `ignored` | `CRC mismatch: the part is incomplete or damaged` | a damaged page; a part written by hand |
| `ignored` | `no overflow header ...`, `... another format version`, `the header's length is out of range`, `its program table is not sound` | something else in the area; a newer build's format |

Further lines: `area`, `area_end`, `this_base_crc`, `this_base_length`,
`base_programs`, and what the header says (`length`, `crc`, `base_crc`,
`base_length`, `programs`; `crc_found` for a CRC mismatch, `bad_entry`
for a bad table), `end` and `used`. Other boards: `state: none`, "this
board has no overflow part".

**Installing.** `hmflash.py` takes the base, the overflow part, or both
(two file arguments), and `--erase-overflow`:

1. It refuses a pair from two builds (the part's words 4 and 5 against
   the base file) and a part alone that does not belong to the base in
   flash, before anything is written (status 1).
2. The overflow part goes **first**, while the old base image is still
   whole: its header's page is erased, the other pages are written, the
   pages behind it erased, and the header's page written last, with its
   magic word last of all. The flasher keeps that order itself: it refuses
   (`order`) to change a page behind the header's while a header (its
   magic) is in flash, as it does for the base's table. A power cut
   anywhere in this leaves the old base, which starts by itself at the next
   reset and ignores the area (no header, an incomplete one, or one that
   names the new base).
3. Then the base as before (table page erased first, back last).
4. Whenever a new overflow part was written, the base starts **on trial**:
   with a new base anyway; with the part alone, the base's table page is
   read back (`READ`) and rewritten as "fresh". The trial is what it is for
   the base: the system must reach its prompt and confirm itself within
   15 s, or the watchdog brings the board back to the flasher.
5. Before confirming, `hmflash.py` checks the boot report: the image CRC,
   as before, and the `overflow:` line. A base that works is confirmed
   even when it did not take the part: the board then runs the base alone,
   and `hmflash.py` fails with status 3 and the reason. A bad overflow
   part therefore never keeps the board from a working system: the base
   does not need it, the kernel ignores one that does not pass, and a
   part that passes with a broken program breaks that program only (the
   tests run one whose `seq` is all undefined instructions).

`--erase-overflow` erases the area (the header's page first) and starts
the base again without a trial; the base never depends on the part.

**Stage-0 version 2** is needed for any of this (it writes up to 0xEA000;
version 1 stopped at 0xAD000). `hmflash.py` sees the version in the
flasher's hello and refuses an overflow part on a version-1 stage-0 with
a message: copy the build's `hmicro.uf2` to the bootloader's drive once
(it carries the new stage-0), or `--update-stage0`.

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
| while the overflow part is written (in the erase of its header's page, in its pages, in its header's page): it goes before anything of the base | **the old base system starts by itself**; it ignores the area: "none" (header erased), "incomplete" (the header's magic, written last, missing), rubbish ("no overflow header"), or a whole part that names the new base | run `hmflash.py` again |
| a base copied through the UF2 drive after an overflow install, or a base-only `hmflash.py` | that base runs; the part in flash names another base and is ignored ("built for another base image") | install the overflow part of the same build: `hmflash.py ... hmicro-overflow.bin` |
| the overflow part passes its check but one of its programs is broken | the system runs; that program faults like any faulting program | install a good part |

The order that makes the first rows true is kept by the flasher itself,
not only by the tool: it refuses (`order`) to change a page of the image
other than the table's while a table (its magic word) is in flash. So the
table goes first, and comes back last. The same holds for the overflow
part's header.

What is **not** covered:

* A fault in stage-0 or in the flasher. They are 5 KB that every start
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
| 1 hello | | sixteen words (protocol 1, stage-0 version, page size, 0x26000, 0x28000, 0xAD000 (where the base image must end), largest payload, why the flasher runs, whether the image is valid and if not why, its state (fresh, tried, confirmed), length and CRC, watchdog running, stage-0 unlocked, receive errors, 0xEA000 (the bound; 0 from a version-1 stage-0)), then a line of text that says it waits for ever and starts only a checked image |
| 2 crcs | address of a page; a count up to 256 | that many CRC-32s of whole pages below 0xEA000 (how the host finds out what differs without sending it) |
| 3 page | address of a page; its 4096 bytes | done: same / written / erased |
| 4 erase | address of a page | done: same (it was blank) / erased |
| 5 boot | the image's CRC | checks the image in flash as at a reset; if it is valid and has that CRC, answers and resets the chip |
| 6 unlock | a fixed key | stage-0's two pages may be written until the next reset |
| 7 read | a word address in 0x26000..0xEA000; a count, a multiple of 4, up to 1024 | those bytes of flash (stage-0 version 2; for the base's table page, rewritten "fresh" when only the overflow part changes) |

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
pages of the base area (196 with the overflow area), the overflow part
first if one is given (erase its header's page, send the pages that
differ, erase what is not blank behind it, send the header's page), erase
the table's page, send the pages that differ, erase what is not blank
behind the image, send the table's page, boot, wait for the prompt,
compare the reported CRC (and the `overflow:` line), confirm, wait for the
restart. A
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
nor answers `hmflash.py`. They also bring stage-0 version 2, which the
overflow part needs; then `hmflash.py --tty ... hmicro-overflow.bin` adds
the overflow part. A UF2 copy never touches the overflow area: a part
left there from another build is ignored by the new base (and the base
runs alone); one from the same build is used again.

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
| `tests/nrf52/fwhost/run.sh` (`fwsim unit`) | `flasher.c` compiled for the PC: `fl_erase_page` and `fl_write_word` refuse 22 addresses outside the range (MBR, SoftDevice, the bound 0xEA000 and the Arduino data area behind it, bootloader, settings, UICR, RAM, peripherals, wrap-around), stage-0 while locked, unaligned addresses, and in every case have not written one register of the flash controller; they write and erase at eight addresses inside, the overflow area's among them. The model's own bound is written out (0xEA000) and compared with `fwimage.h` at compile time. 263 checks |
| the same (`test_hmflash.py`) | `hmflash.py`'s frames, the file formats, the plan; its protocol code against the PC build of the flasher: install, resume, a damaged byte, power cuts, range and order rules, the state words; `hmflash.py`'s own refusal of 0xEA000 and up (no frame sent); READ and its limits; the overflow part: install, the order rule for its header, a part for another base, a longer and a shorter part, erasing, seven power cuts while it is written (the base always starts; the kernel's rules, in Python, always ignore the part), the base's table page read back and rewritten for a trial; the command line with `--cmd`: both parts, the part alone, a part of another build refused, `--erase-overflow`. 70 checks |
| `tests/nrf52/fwupdate_test.py` (step `fwupdate` of `make test-nrf52`; about seventeen minutes) | the Feather image in Renode with `hmflash.py` at the emulated UART: a full install into an erased area with the trial, the confirmation and the watchdog's restart; A → B from the shell; the same image again; a dry run; `hmterm.py`'s shared mode; the refusals; the host dying in mid-frame; damaged and short frames; ten power cuts (in an erase, in a page, in the table's page, at the "tried" word, during the trial, at the "confirmed" word, before anything was written); an image that hangs; an image that resets itself, so that the watchdog runs on into the flasher, which feeds it; stage-0 updated on request. After each: flash compared with the file bit for bit, the model's counters, stage-0's CRC. Group `overflow`: the base alone with the area erased (`/proc/overflow` "none", a moved program not found); base and part in one run with the trial; the same again (nothing written); a base-only update to another base, as a UF2 copy would do (the part ignored, "built for another base image"); the matching part alone (the base's table page read back, a trial); a part of another build alone refused; a part of another build and a damaged one written past `hmflash.py` (ignored, with the reason); `--erase-overflow`; four power cuts in the part's write (the base starts by itself and ignores it), then completed; a part with a broken program (the trial confirms, the program faults, the system goes on); nothing from 0xEA000 on ever written: 40 checks, about ten minutes. 129 checks in all |
| `tests/nrf52/check_image.py` | stage-0's vectors and table, the blob, that the flasher links entirely into its RAM region with no outside reference and no FPU instruction, the image table and its CRC, that every number shared between C, Adder and Python is the same |
| every other Renode test of `make test-nrf52` | now starts the way the board does: a stand-in for the bootloader (`tests/nrf52/fakeboot.S`), stage-0, the image check, the system |

The flash model (`tests/nrf52/renode/HmNrfNvmc.cs`, and the same rules in
`tests/nrf52/fwhost/fwsim.c`): flash changes only through the controller;
a write without WEN or an erase without EEN changes nothing and is
counted; a write only clears bits; an erase takes 85 ms and a word 41 µs
of READY = 0 (the model's processor is not stalled; it waits for READY as
the flasher does anyway); a third write to a word since its page's erase
is counted; every operation outside 0x26000..0xEA000 is counted; a power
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
cut; a bad image; `--update-stage0`; **anything of the overflow part**
(stage-0 version 2, writes above 0xAD000, the kernel's check, programs run
from 0xAD000 on: emulator and PC only).

Shown in the emulator and on the PC, with the models named above: the
rows of the table in "What a power cut or a bad image does", except the
last (a cut during `--update-stage0` was not tried) and except that of the
bad images only two were run: one that hangs in its reset handler and one
that resets itself at once. A crash, a dead console and a confirmation
that never comes end the same way as the hang, by the watchdog, and were
not run separately. Also shown: a normal update leaves stage-0 bit for bit
alone; nothing outside 0x26000..0xEA000 is written or erased (before
the overflow part: 0x26000..0xAD000). The overflow part's rows of that
table were all run in Renode (the real kernel's check, the real flasher)
and the power cuts also on the PC.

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
