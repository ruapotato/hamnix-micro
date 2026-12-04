<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Hamnix Micro on the Adafruit Feather nRF52840 Express

`make BOARD=feather-nrf52840` builds Hamnix Micro for the Adafruit Feather nRF52840
Express (product 4062: Nordic nRF52840, 64 MHz Cortex-M4F with a
single-precision FPU and an 8-region MPU, 1 MB flash, 256 KB RAM, 2 MB QSPI
flash, Adafruit's UF2 bootloader).

**This is the only board Hamnix Micro has run on.** Version 0.7 was
flashed and used on a Feather nRF52840 Express on 2026-11-28; "What has
run on the real board" below says exactly what. Everything else on this
page has run in Renode's nRF52840 machine and against register models
only, and is marked so. An emulator run is not proof that the board
behaves the same: both faults of the first day on hardware were invisible
in the emulators.

The page has two parts. **The first is the current reference**: pins,
flashing, the size limit, the build options, memory, what has and has not
run on the board, what is suspected. **The second, "History", is the lab
diary**: the first-boot debugging, the hazard audit and the milestone
sections, kept as they were written. Where the two differ, the reference
is the newer.

The Feather nRF52840 **Sense** has the same chip, the same TX/RX pins and
the same bootloader layout, but its red LED is on P1.09 and it has no
32 kHz crystal. Hamnix Micro reads the board id from the bootloader's
configuration block and picks the LED pin from that, and it runs the low-frequency clock
from the internal RC oscillator on both boards. Sense support is optional
and is even less tested than the Express: it has never run on a Sense.

## At a glance

| | |
|--|--|
| Build | `make BOARD=feather-nrf52840 ADDER=../adder` → `build/feather-nrf52840/hmicro.uf2` (and `.hex`, `.bin`, `.elf`) |
| Flash | double-tap reset, copy the `.uf2` to the `FTHR840BOOT` drive (section 3): the base. Once an image with a stage-0 (version 2 for the overflow part) is on the board: `tools/hmflash.py --tty /dev/ttyUSB0 build/feather-nrf52840/hmicro.uf2 build/feather-nrf52840/hmicro-overflow.bin` over the console cable, no button ([`../update.md`](../update.md)) |
| Console | UARTE0 on the header pins: **GND**, board **RX = P0.24**, board **TX = P0.25**; 115200 baud, 8N1, 3.3 V (section 2). The USB socket is a second console line (CDC-ACM, `/dev/ttyACM0`), and can offer a disk, MTP, Ethernet over USB and a 9P line besides (`usb set ...`): run on the real board, [`../usb.md`](../usb.md) |
| Flow control | XON/XOFF sent by default (`picocom --flow x`); an RTS line is optional ("Build options") |
| LEDs, button | red P1.15 (`/dev/gpio/red`; the heartbeat until something writes to it), blue P1.10 (`/dev/gpio/blue`), user switch P1.02 (`/dev/gpio/button`) |
| Tick | RTC1 on the 32 kHz RC oscillator (SysTick stops in sleep on this chip); tickless idle on |
| Programs | `/bin` runs in place from flash (RWPI); 40 programs: 8 in the base image, 32 in the overflow part at 0xAD000 (installed by `hmflash.py` only; without it the base runs alone) |
| Image | stage-0 at 0x26000 (8 KB), the base image at 0x28000..0x8BC70, which must end below **0xAD000**; the overflow part at 0xAD000..0xC6680; nothing is ever written at or above **0xEA000** ("Layout and the size limit") |
| RAM | kernel heap 67 KB, program arena 160 KB; the shell at its prompt is a 28 KB block of it |
| Checks without the board | `make test-nrf52 ADDER=../adder` (section 6) |
| Storage | none: no card socket; the 2 MB QSPI flash is not used |

## What has run on the real board

One board (Express, Adafruit bootloader 0.2.6 with SoftDevice S140
6.1.1), one day (2026-11-28), console on TX/RX at 115200 baud through a
USB serial cable. Three images got as far as a prompt. The full records
are in "History".

**Programs from any file system (2026-12-03, branch `psram`, installed
with `hmflash.py` over the serial cable):** `echo $PATH` gives
`/bin:/sd/bin:/n/flash/bin`; `/bin/hello` copied to `/tmp` runs from there
(its code loaded into RAM: status 3); `/bin/uname` copied to
`/n/flash/hmtest-uname` runs from the flash file system (then removed;
David's files there were not touched); a text file in `/tmp` is refused
with `exec: not a program (too short)` and status 126; the QEMU board's
`seq`, sent with `hm9p.py put` over the USB line, is refused with
`/tmp/qseq: exec: built for qemu-mps2, this is feather-nrf52840`, status
126; `cat /proc/blocks` lists the shell's 28 KB block at 0x20020000;
`free` and `/proc/meminfo` as before (no external RAM here). The kernel
costs 1,352 bytes of code for this (the room below `/bin` 51,696 ->
50,344 bytes; 80 of them are the check that refuses a directory, added
after this run).

**The milestone-3 image** (first run, after the layout was changed to fit
the bootloader's limit):

* the boot report (`part 0x00052840`, 256 KB RAM, HFCLK from the
  crystal);
* the shell, typing and echo, `ls /bin`, `echo one two three | wc`, a
  four-program pipeline, `echo saved > /tmp/f` and `cat`;
* `ptest peek 20000000` ending with status 139: the MPU, on the real
  Cortex-M4.
* It also showed the second fault: `sleep 2` never returned (the RTC
  compare race; fixed in `a2c97fd`).

**Version 0.7, commit `19614c0`**, both the image built with
`NRF_UARTE_RX=onebyte` and the default image (the DMA receive driver).
With both unless noted:

* boot, the shell, `/proc/version`, `/proc/console`;
* `sleep 2`, and `sleep 5 &` going from Running to Done in `jobs` (so
  the RTC compare fix and the start-up changes of milestone 6 hold);
* `/dev/gpio` lists `red`, `blue`, `button` and the 21 pins; a write to
  `blue` reads back (whether the LED lights was not confirmed by eye in
  this session; it was in the later one, below);
* `bind /proc /tmp`, `ls /tmp`, `unmount /tmp` (one-byte image);
* 9P over the console line with `tools/hm9p.py --tty /dev/ttyUSB0`:
  `ls`, `cat`, `write` to a GPIO file, `put` and `get` of a 4 KB text
  file (one-byte image) and of 9,000 random bytes plus `get /bin/vi`
  (default image), all byte-identical. `/proc/console` afterwards:
  12,290 bytes in, `uart_overruns 0`, `uart_bytes_lost 0`,
  `uart_resyncs 0`, `dropped 0`.

**Version 0.7, a later session the same day** (default image, typed over
the serial cable by a script; excerpts of what the board printed follow
the list):

* `notetest`: 10 of 10 checks; `/proc/N/ctl` `stop`, `start`, `kill`; a
  note written to `/proc/N/note`;
* the console's wire-mode timeout (`exportfs -t 3`);
* out of memory: a write refused, recovery with `rm`; 14 background jobs
  refused cleanly;
* two users of one 9P mount;
* the blue LED and the user button as `/dev/gpio` files, **confirmed by
  eye**.

```
hamsh$ notetest
...
note ok: a note interrupts a 20 s sleep: the handler runs, the system call returns early (43)
note ok: ctl kill ends a stopped process (137)
notes: all passed
hamsh$ exportfs -t 3 /dev/console
exportfs: 9P on the console until four zero bytes arrive
console: nothing received for 3 s: the 9P session is over
exportfs: the console is a console again
hamsh$ cp /tmp/a /tmp/d
cp: write: no space left (files in / share the kernel's memory: rm something; cat /proc/meminfo)
cp: short write to /tmp/d
hamsh$ echo still-starts ; wc < /tmp/a
still-starts
1500 1500 6393
hamsh$ for i in [1, 2, ... 14] { sleep 3 & }
exec: OUT OF MEMORY (ENOMEM) loading /bin/sleep - the machine is out of usable RAM; the binary is fine
hamsh: out of memory: no new process (rfork: out of process slots or memory)
hamsh: cannot start: sleep
hamsh$ echo after-bomb ; ls /bin | wc
after-bomb
38 38 198
hamsh$ cat /n/ex/big | wc &          (a mount of `exportfs -s ex /tmp/ex`)
hamsh$ cat /n/ex/big | wc
1500 1500 6393
1500 1500 6393
```

`/proc/meminfo` afterwards: `FileDataRefused 505`, `KernelHeapFailed 10`,
`ProgArenaFailed 3`. `/proc/stacks` on the board: handler stack 212 of
2,048 bytes; the most kernel stack an ended process used 1,304 of 2,560.
A stopped `sleep` showed as `wait` in `ps`, not `stop`. The owner switched
the blue LED on and off from the shell many times and read the button.

Not confirmed in that session: starting a real service; `rfork` with a
private namespace.

The record of the first 0.7 run does not include pipelines or the fault test
(`ptest peek 20000000`); those were seen with the milestone-3 image only.

**Power, 2026-12-02** (the build of `aebe106`, installed with
`hmflash.py`'s trial): REG1's DC/DC converter on (read back 1; programs
run on it and, after `dcdc 0`, on the LDO), the crystal held because USB
is attached, the CardKB's poll backed off to 250 ms with no keyboard: 10.9
processor wake-ups a second at the shell instead of 54
([`../power.md`](../power.md), "Feather nRF52840").

**USB functions, 2026-12-02** (the branch `usb`, installed with
`hmflash.py`'s trial): the USB port as `serial` (the console's line, as
before), and as one composite device of `serial drive mtp net`, then
`ecm` and `9p`, each checked with the PC's own tools: `lsusb -v`, the RAM
disk mounted read-only and read-write by udisks (a file written from the
PC came back identical after a re-enumeration), gvfs's MTP backend
listing, reading and (on `/tmp`) writing and deleting files, `ping -6` and
`ping` over CDC-NCM and CDC-ECM to `pingd` (since 2026-12-03 netd, the TCP/IP stack with ssh: [`../net.md`](../net.md)), `hm9p.py --raw` on the second
ttyACM ([`../usb.md`](../usb.md), section 9).

**Threads and 9P, 2026-12-03** (the branch `threads`, installed with
`hmflash.py` over the header UART, trial confirmed): `thrtest`, 15 of 15
checks (three threads and a lock, semaphores, `tsemacquire`'s timeout,
`threadint`, shared descriptors and directory, the last thread's exit
code, `exit(7)`, a fault and a stack-guard hit ending the whole process, a
note with and without a handler, `exec` refused, `/proc/N/threads`).
`thrtest bench` on the chip at 64 MHz: a thread made and joined in 555 µs
(its 3.5 KB kernel stack filled, its stack from the heap), a semaphore
round trip between two threads (two switches, four system calls) 115 µs,
an uncontended `qlock` + `qunlock` 1.4 µs (no system call).
`p9test 1`, 9 of 9: a read that exportfs answers only when data comes holds
up no other request on the mount; `Tflush` (the read interrupted with
`threadint`: it gave up at once, the server's worker was interrupted, its
`Rflush` came back, no tag left taken, the next read served); three reads
waiting in the server at once beside a fourth request (every one of the
Feather's 4 tags, `P9C_TAGS`, in flight); a second server mounted beside the first, both
served; every server ending when unmounted and removed from `/srv`.
Found on the way and fixed: p9test's fourth request queued behind two
workers that both waited for data only its caller would write (exportfs
now sends only pipes and devices to its workers), a file write refused by
the kernel heap's reserve with two exportfs running, and `exportfs -a`
overflowing a 4 KB stack while checking a signature (6 KB now; 4,696 bytes
used). With the build that was merged (2026-12-04: the lazily allocated
connection records, `KSTACK_THREAD`, exportfs interrupting a flushed
worker under its queue lock): `thrtest` 15 of 15 again, the bench the same
(555 µs, 114.5 µs, 1.49 µs), `p9test 1 2` and `p9test 2 3` all checks
(three reads waiting beside a fourth request, three servers mounted at
once); the board left in serial mode. **Authentication**: `hm9p.py --tty /dev/ttyUSB0 --key KEY` with a
throwaway ed25519 key in `/etc/ssh/authorized_keys` read `/proc/version`
and listed `/dev`; another key was refused ("the key is not in
/etc/ssh/authorized_keys"), no key was refused ("authentication
required"); the test key was removed afterwards. **netd with its reader
thread** (`usb set serial net`, a NetworkManager connection made for the
test and deleted afterwards): `ps` shows netd's 28 KB block and its `thr`
row (the reader's kernel stack 1,048 bytes used, its own stack 136 of
512), no netrx; the PC got 192.168.7.1 from netd's DHCP; `ping` 5 of 5,
1.1 ms, with 1,400 bytes 8.1 ms (netrx: 1.0-1.9 and 8.8 ms); a TCP stream
from the PC's `nc` to `nc -l` on the device arrived whole. Kernel heap free
with netd up: 21 KB of 61 (35 KB before netd started); program arena free
101 of 160 KB. After `usb set serial` the PC kept the old composite device
(the Feather reported "attached (not configured by a host), suspended",
also after `reenumerate`) until a `halt 0` restarted the board: then it
came back as the plain console.

**The pipeline-hang fix on the board** (2026-12-04, branch `hang`: exec
marks a vfork child done, held and counted in one critical section,
handbook 6.4; installed with `hmflash.py`, CRC 1566ec27):
`tests/shell/pipestress.py --serial /dev/ttyUSB0` typed 2,500 `free | wc
-l` lines one by one, each with the next line typed while it ran (the way
the hang showed: about one in 4,000 before the fix, in QEMU), and ran 500
turns of a shell loop with `free | wc -l` and `seq 1 100 | sort -r | head
-2 | wc` (1,000 pipelines): all finished. Ctrl-\ printed the kernel's
state (handbook 6.8). `/proc/stacks` afterwards: the deepest kernel stack an
ended process used 1,448 bytes of 2,560. The board left in serial mode
(`usb`: functions serial, configured).

## What does not work, and what has not been tried

**Does not work with bootloader 0.2.6: `halt uf2`.** The system restarts
into the bootloader (its NeoPixel shows red), but the bootloader's USB
never enumerates after a software reset, so no drive appears and the
board waits there until reset by hand. A double-tap of reset is the way
in. (Whether a newer bootloader behaves differently is not known here.)

**Bootloader 0.2.6 leaves its drive mode by itself after five minutes.**
The `FTHR840BOOT` drive is there for exactly 300 s after the double-tap
(a timer in the bootloader's `dfu_single_bank.c`, which runs whether or
not a valid system is installed); then the bootloader does a software
reset. Seen on the board: the drive vanished while a file was being
prepared. Copy the `.uf2` within five minutes of the double-tap.

**USB does not come up after any software reset with bootloader 0.2.6**,
not only after `halt uf2`. A board left in the bootloader by a software
reset (for example with an erased first page of the system, tried here
as a way to keep the drive open) sits there with the NeoPixel red and no
USB device until the reset button is pressed; one press then gives the
drive when no valid system is installed, a double-tap otherwise.

**Not yet run on the board** (all emulator-tested in Renode):

* starting a service (`svc start`);
* `rfork` with a private namespace: `ns { }`, `ns clean`; unions;
  `/proc/<pid>/ns`;
* a client killed in mid-session with the default 30 s timeout;
* Ctrl-C; a pasted block of text, with and without `picocom --flow x`;
  RTS flow control;
* `suspend`, `idlestat`; any measurement of current;
* `vi`;
* timing against a wall clock (`sleep`, `date`: the RC oscillator);
* the red LED's hand-over by eye; a header pin with a meter;
* `cat /proc/stacks` after a session (the `-Oz` build's stacks have only
  been measured in Renode);
* anything on a Feather nRF52840 Sense, or with a newer bootloader.

## Open suspicions

Things that reading the code against the chip's documented behaviour
suggests may go wrong on hardware, that no emulator here can show, and
that the board has not yet confirmed or refuted. The reasoning for each
is in "History" (milestone 6, "Suspected; not fixed, needs the board",
and milestone 7, "The UARTE receive path: what it relies on"). The
product specification was quoted from memory there; it was not
downloaded.

1. **The one-byte receive driver loses bytes when its interrupt is more
   than about 430 µs late** (five character times at 115200 baud; by
   arithmetic and in the register model). On the board one 4 KB `put`
   and `get` over 9P came back identical with that driver. That is one
   session, not a bound; the DMA driver is the default for this reason.
2. **The DMA receive driver relies on nine behaviours of the chip.** The
   0.7 run agrees with the first four as far as it goes: by the table's
   own "if it is not so" column, a wrong reading of rule 1 would have
   garbled the first prompt, and of rules 2 to 4 would have raised
   `uart_resyncs`; the prompt was readable and `uart_resyncs` was 0 after
   12,290 bytes. The run did not exercise a late interrupt, a line error
   (rule 6), a hold with RTS, or old bytes in the FIFO at start (rule 7).
3. **Echo in cooked mode comes from the receive handler** and cannot keep
   up with input at full line speed. Only matters to a program that
   writes `rawoff` to `/dev/consctl`; the shell runs the console raw.
4. **The clock runs from the uncalibrated RC oscillator**: `date` and
   `sleep` may be a few per cent off. Not measured.
5. **Erratum 87** (as remembered: a pending FPU exception flag keeps the
   processor from sleeping). Nothing clears FPSCR before WFI. If it
   applies, idle draws more current than the wake-up count suggests;
   nothing would malfunction.
6. With the console as a wake source the UARTE receiver, and with it the
   32 MHz crystal, stays on in idle and in `suspend`: milliamps, not
   microamps. `suspend -n` switches it off.
7. `uarte_rx_off` stops the receiver without FLUSHRX: up to four bytes
   that arrived around the stop may be delivered after `suspend -n`.
8. A line held low (an adapter plugged in but unpowered) reads as break:
   a framing error and a zero byte. Four zero bytes are also what ends a
   9P session.
9. All interrupts have one priority, so a console byte cannot interrupt
   the tick handler. `^C` and XOFF are still printed from handler
   context.
10. Whether Adafruit's bootloader leaves RTC1 with a non-zero count was
    never checked on the board; the driver no longer depends on it.
11. What `UICR.APPROTECT` holds on a given Feather is not known (section
    7).

## Build options

| Option | Values | Meaning |
|--|--|--|
| `NRF_UARTE_RX=` (make) | `dma` (default), `onebyte` | the console UART's receive driver. `dma`: `soc/nrf52/uarte.ad`, two 256-byte DMA buffers in turn, bytes counted by TIMER1 through PPI channels 0 and 1; the receive interrupt may be about 22 ms late at 115200 baud (by arithmetic; model- and Renode-tested). `onebyte`: `soc/nrf52/uarte_onebyte.ad`, one byte per DMA transfer; about 430 µs. **Both have run on the board.** `make BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte` is the way back if the console misbehaves |
| `NRF_APP_START=` (make) | `0x26000` (default), `0x27000` | where the bootloader starts applications: after SoftDevice S140 6.1.1, or 7.x. `FLASH ORIGIN` in `link.ld` must be changed to match; the link stops when the two disagree (section 3) |
| `CONSOLE_XONXOFF` (`board.ad`) | 1 (default), 0 | send XOFF when the input ring is half full and XON when it has drained. The terminal must honour it (`picocom --flow x`); one that does not just ignores the two bytes |
| `CONSOLE_RTS_PIN` (`board.ad`) | `0xFF` = none (default), a pin number | an RTS line to the adapter's CTS (for example 6 = P0.06, D11): the UARTE then stops the sender in hardware. Never run on the board |
| `CONSOLE_PPI_CH` (`board.ad`) | 0 (default) | the first of the two PPI channels the DMA receive driver uses |
| `OPT` (make) | `-Oz` (default here) | everything is compiled for size because of the limit below |
| `PROGS_SKIP` (`board.mk`) | `crel p9srv_demo srv` | programs left out of this board's `/bin` |

## Layout and the size limit

**Adafruit's bootloader 0.2.6 silently drops every UF2 block at or above
0xAD000.** An image that runs past it is flashed without any error and
then crashes at its first use of an initialised global (the first board's
reset loop; "History"). So the **base image** (stage-0, the kernel, the
base's `/bin`, `.data`'s values: everything a UF2 copy installs) must end
below 0xAD000: `__uf2_limit`, an ASSERT in
`boards/feather_nrf52840/link.ld` and a check in
`tests/nrf52/check_image.py`. Newer Adafruit bootloaders raise the limit to
0xED000; updating the bootloader is the board owner's decision, and the
image does not depend on it.

**Since 2026-12-01 the 244 KB above it are used too**, by the **overflow
part**: most of `/bin`, at 0xAD000..0xEA000, which only the self-update's
flasher writes (`tools/hmflash.py`; [`../update.md`](../update.md), "The
overflow part"). The rule of the self-update was "never write outside
0x26000..0xAD000", so that it never wrote what a UF2 copy could not put
right. It is now **"never write below 0x26000 or at or above 0xEA000"**:
the Arduino/CircuitPython data area at 0xEA000, the bootloader at 0xF4000
and its settings stay out of reach (the flasher refuses, `hmflash.py`
refuses before sending, `check_image.py` checks the bound against the
bootloader's sources). David, 2026-12-01: "That rule exists so we don't
make a bad image this would be the solution to allow for that rule to
change. Go ahead and implement it however you see fit." What keeps the old
rule's point: the base image is still the whole of a UF2 copy, it boots and
is usable alone (the shell, `halt`, `ls`, `cat`, `echo`, `ps`, `kill`, `rm`
and, since 2026-12-03, `exportfs` (since 2026-12-04 also `srv`, with network mounts, and `cpu`, 28 KB that would have taken the overflow part past 0xE0000) stay in it: `PROGS_BASE` in `board.mk`;
exportfs moved there when the threads and 9P work made the overflow part
pass 0xE0000, where `/bin`'s MPU window ends), and the kernel uses the overflow
part only when its header (magic, version, length, CRC) is right and names
the running base image's CRC and length. A UF2 copied after an overflow
install therefore gives the base system, with the part ignored and the
reason in `/proc/overflow` and the boot report.

Flash, at this commit (`llvm-nm build/feather-nrf52840/hmicro.elf`;
`scripts/mkoverflow.py` prints the overflow part's; measured after the everyday commands were merged):

| | address | bytes |
|--|--|--|
| MBR, SoftDevice S140 (not used, never written) | 0x00000..0x26000 | |
| stage-0 of the firmware self-update: reset stub and flasher, 5,156 bytes used ([`../update.md`](../update.md)) | 0x26000..0x28000 | 8,192 |
| vector table, image table, kernel code and constants (flash storage, USB, the robot drivers, the overflow check, threads and the 9P client included) | 0x28000..0x55E78 | 188,024 |
| unused (the `/bin` window starts on a 128 KB boundary for the MPU; kernel code may grow into it: **the kernel's room**) | 0x55E78..0x60000 | 41,352 |
| base `/bin`: 9 programs (`hamsh halt ls cat echo ps kill rm exportfs`), run in place | 0x60000..0x8D240 | 184,896 |
| `.data` initial values | 0x8D240..0x8D2C8 | 136 |
| **spare below 0xAD000** | 0x8D2C8..0xAD000 | **130,360** |
| **overflow part**: header, program table, 43 programs (197,432 bytes of files), run in place; it must end below 0xE0000, where `/bin`'s MPU window ends | 0xAD000..0xDD790 | 198,544 |
| spare in the overflow area | 0xDD790..0xEA000 | 51,312 |
| application data of the bootloader's layout, bootloader, settings (never written) | 0xEA000.. | |

`/dev/random` (2026-12-03, `soc/nrf52/rng.ad`) added 248 bytes of kernel
code: `__text_end` 0x5EE10 -> 0x5EF08, leaving 4,344 bytes of the kernel's
room (the table above is older).

**`-Oz` for the compiler too (2026-12-03).** Until then only clang was
given `-Oz`: clang compiling Adder's `.ll` takes `minsize`/`optsize` from the
IR, and the kernel's IR had neither (the programs' only `optsize`, from
`PROG_AFLAGS := --llvm-optsize`), so loops were still unrolled (the RNG's
wait loop four times over) and functions inlined with the speed threshold.
The Makefile now gives host_ac the same `-O` (`AOPT`), and every function
is `minsize optsize`, as clang makes C at `-Oz`. The same commit's numbers:

| | before | after |
|--|--|--|
| `__text_end` (kernel code and constants from 0x28000) | 0x5EF08 (225,032 bytes) | 0x53610 (177,680) |
| **the kernel's room** below 0x60000 | **4,344** | **51,696** |
| base `/bin` (8 programs; `hamsh` 172,396 -> 144,924) | | 27 KB less |
| all 51 programs, stripped | 389,668 | 342,676 |
| overflow part (43 programs) | 0xAD000..0xDF4C8 | 0xAD000..0xDABF8 |
| base image (stage-0 and the system, CRC'd length) | 414,464 | 386,112 |

On the real board (the same build installed with `tools/hmflash.py`):
`ssh -T` X25519 390 -> 410 ms, Ed25519 key 690 -> 710, sign 680 -> 710,
verify 1360 -> 1430 (about 5 % slower); an ssh login 3.75 -> 4.08 s;
`cat /bin/hamsh` through ssh about 132 -> 116 KB/s after the login.
`/proc/stacks` after ssh sessions: the most an ended process used of its
kernel stack 1,640 -> 1,632 bytes, the most user stack 4,816 -> 4,824 (ssh),
the handler stack 240 -> 264 of 2,048 (boot code 672 -> 832): the stack
sizes in this directory still hold. If the crypto's speed matters more than
its flash, `ssh` and `netd` could be built `-O2` (each program is one module;
at -O2 they are 3.7 and 2.7 KB larger): not done.

With the overflow part in use the MPU window of `/bin` is one 1 MB region
with sub-regions 3..6 enabled, 0x60000..0xE0000: the kernel's code below
it and the bootloader above it stay closed to processes.

RAM, at this commit:

| | address | bytes |
|--|--|--|
| `.data`, the tmpfs table (`.xbss`), `.bss` | 0x20000000..0x20009B58 | 3,040 + 4,864 + 31,864 (flash storage added 536 + 2,656; the addresses in the next four rows are 3,192 higher than shown and the kernel heap that much smaller: 52 kB in `/proc/meminfo`) |
| handler stack (MSP) | ..0x200096E0 | 2,048 |
| fault stack | ..0x20009EE0 | 2,048 |
| kernel heap | 0x20009EE0..0x20017F00 | 57,360 usable; 6,416 in use at boot (Renode) |
| shared user arena (unused in this image) | ..0x20018000 | 256 |
| program arena | 0x20018000..0x20040000 | 163,840 |

What takes memory at run time:

| What | From | Size |
|--|--|--|
| a process's kernel stack | kernel heap | 3,584 bytes (2,560 above its 1 KB guard) |
| kernel threads' stacks: idle, reaper, led, init | kernel heap | 2,048 + 2,048 + 2,048 + 3,072 |
| a pipe; an exec's argument buffer | kernel heap | 1,024; 1,024 for the call |
| a mounted 9P server's message buffer | kernel heap | 1,048 |
| a file in `/` | kernel heap | a 512-byte table at its first byte, then 1 KB per KB; 64 KB at most; 32 files; names up to 63 characters |
| the reserve file data may not take | kernel heap | 8,704 bytes free in one piece |
| a process's data and stack | program arena, one MPU block | `hamsh` 112 KB (at 0x20020000); `ptest` 24 KB; `ps`, `sleep` 5 KB (this commit, Renode). As measured at earlier milestones: `vi`, `sort` 24 KB; `tail`, `cp` 20 KB; `grep`, `cut` 16 KB; `exportfs`, `notetest` 12 KB; `ls` 10 KB; the small ones 5 KB |

**Since the shell's diet** (after version 0.8; measured in Renode, not yet
on the board; [`../shell-memory.md`](../shell-memory.md)): the shell is a
block of 48 KB at its prompt instead of 112 (8 KB of stack, 33 KB of
static data, 7 KB of heap), and its arenas grow while a line needs more
and give the memory back at the next prompt. Beside it the arena has
32 KB below and 80 KB above. A second shell fits (`hamsh FILE`), `cp`
starts with `exportfs` running and `/srv/pc` mounted (section "Version 0.8
on the real board": that failed), a script may be longer than 1 KB, a loop
may use more than 256 values, and a function may call itself twelve
levels deep. The small programs are 2.5 KB blocks instead of 5. What
still limits: sixteen threads and processes in all; one command line of
511 characters; 8 environment variables; 16 functions; and a block
behind the shell (a background job) stops it from growing past it.

**Since the second pass** (measured in Renode, not yet on the board;
[`../shell-memory.md`](../shell-memory.md), section 7): the shell is a
block of 28 KB at its prompt (8 KB of stack, 10 KB of static data, 10 KB
of heap: 7.4 of arenas and 2.8 kept free for the collector, section 9), also when the prompt comes back after a heavy line; beside it
the arena has 32 KB below and 104 KB above, and `MemFree` at the first
prompt is 172 kB (144 after the first pass, 77 in version 0.8). The
kernel's static data is 30,568 bytes (`.data` 80, the tmpfs table 4,864,
`.bss` 25,624: 0x20000000..0x20006768), the handler and fault stacks end
at 0x20007768, and the kernel heap is 0x20007770..0x20017F00, 67,472
bytes, 8,000 in use at boot. A thread's files, directory and error string
are 512 bytes of that heap for each thread that exists. `sort`, `vi`,
`ls`, `cp -r` and `exportfs` take the memory their input needs: `sort`
3.5 KB and its input (it was 20 KB, for at most 48 lines), `vi` 7 KB and
80 bytes a line (24 KB), `ls` 3.5 KB (7), `cp` 6 KB (10), `exportfs` 8 KB
(10), `grep` 12 KB (16). The RAM table above gives the addresses of
version 0.8 with flash storage.

The rows above about `hamsh` (112 KB) and the list that follows describe
version 0.8:

Beside the shell the arena has one 32 KB gap (below it) and one 16 KB
gap (above it). **What fits** (Renode): a pipeline of six small programs
beside the shell; the shell, `exportfs` and two `cat | wc` pipelines
reading through one 9P mount; the shell plus **one** of `vi`, `sort`,
`grep`, `ptest` (start the biggest stage of a pipeline first: `sort < f |
head`, not `cat f | sort`). **What does not:** a second shell (`hamsh
FILE` fails with ENOMEM; use `source FILE`); `cp` or `ptest` alongside
`grep` in one pipeline. Sixteen threads and processes in all. The shell's
own tables are small here (512-byte input lines, 128 tokens, 8
environment variables, 16 functions, a 2-line history): long or complex
scripts can hit "arena exhausted". Known and being worked on elsewhere:
the 2-line history is being fixed, and the shell's 112 KB (103 KB of it
fixed tables) is to go on a diet.

`cat /proc/meminfo` and `cat /proc/stacks` show the state on a running
system; `halt` prints a memory report. How these sizes were arrived at,
with the measurements and margins, is in "History" (7a and its updates;
the milestone-7 section has the stack table).

The pins as files (`/dev/gpio/red`, `blue`, `button`, 21 header pins):
[`../devices.md`](../devices.md), "The Feather's pins".

## 1. What you need

- The Feather nRF52840 Express and a USB cable. USB powers the board and
  talks to the bootloader. Hamnix Micro's USB port is a console line too
  ([`../usb.md`](../usb.md)), but the firmware update (`hmflash.py`) and
  the boot messages need the TX/RX header pins, so the console to rely on
  is the serial cable.
- A 3.3 V USB-to-serial adapter, the main console method (section 2). A
  Raspberry Pi 3 can stand in for it.
- On the PC: `make BOARD=feather-nrf52840` output, and `picocom` or `screen`.
- Optional: a Raspberry Pi Pico as an SWD probe (section 7).

## 2. Console wiring

The console is UARTE0 at **115200 baud, 8N1**, 3.3 V logic, no hardware
flow control by default (XON/XOFF is sent; "Build options"):

| Feather pin | nRF52840 | direction |
|--|--|--|
| **TX** | P0.25 | Hamnix Micro sends |
| **RX** | P0.24 | Hamnix Micro receives (pulled up inside, so an open input reads idle) |
| **GND** | | common ground |

(Adafruit's Arduino variant: Serial1 TX = D0 = P0.25, RX = D1 = P0.24;
`tests/nrf52/check_image.py` compares.)

### 2a. With a USB-to-serial adapter (main method)

1. Set the adapter to **3.3 V logic** (a jumper or switch on many adapters).
   5 V logic can damage the nRF52840.
2. Wire it **crossed over**:
   - adapter **TX** to Feather **RX**
   - adapter **RX** to Feather **TX**
   - adapter **GND** to Feather **GND**
3. **Do not connect the adapter's 5 V or VCC pin** while the Feather is
   powered from USB. Power the Feather from its own USB port.
4. On the Linux PC, your user must be in the `dialout` group (once:
   `sudo usermod -aG dialout $USER`, then log out and in again). Then:

   ```sh
   picocom -b 115200 /dev/ttyUSB0        # leave with Ctrl-A Ctrl-X
   # or
   screen /dev/ttyUSB0 115200            # leave with Ctrl-A k
   ```

   The adapter may appear as `/dev/ttyACM0` instead (`ls /dev/tty{USB,ACM}*`
   before and after plugging it in). Ctrl-C reaches Hamnix Micro through both
   programs.

### 2b. With a Raspberry Pi 3 (alternative)

The Pi 3's header UART is 3.3 V too. Wire it crossed over:

| Pi 3 header | | Feather |
|--|--|--|
| pin 8, GPIO14 (TXD) | to | **RX** |
| pin 10, GPIO15 (RXD) | to | **TX** |
| pin 6, GND | to | **GND** |

Do not connect the Pi's 5 V or 3.3 V pins to the Feather. Power the
Feather from USB. On the Pi:

1. `sudo raspi-config`, then *3 Interface Options*, then *I6 Serial Port*.
   Answer **No** to "Would you like a login shell to be accessible over
   serial?" and **Yes** to "Would you like the serial port hardware to be
   enabled?". Reboot. (This sets `enable_uart=1`. On a Pi 3 the header
   UART is the mini UART, whose baud rate follows the VPU clock, and
   `enable_uart=1` fixes that clock. To use the PL011 UART instead, add
   `dtoverlay=disable-bt` to `/boot/firmware/config.txt` and run
   `sudo systemctl disable hciuart`. Raspberry Pi's documentation,
   "Configure UARTs", covers both.)
2. `sudo apt install picocom` (or `screen`), then:

   ```sh
   picocom -b 115200 /dev/serial0
   # or
   screen /dev/serial0 115200
   ```

## 3. Flashing (UF2 drag and drop)

`make BOARD=feather-nrf52840` writes `build/feather-nrf52840/hmicro.uf2`
(and `.hex`, `.bin`, `.elf`).

1. Plug the Feather into USB and **double-tap its reset button** (two
   presses within half a second; the bootloader's window is 500 ms,
   `DFU_DBL_RESET_DELAY`). A USB drive appears. On the Express it is named **FTHR840BOOT**, on the Sense
   FTHRSNSBOOT. (The name comes from Adafruit's bootloader,
   `UF2_VOLUME_LABEL`. Some tutorials call it FEATHERBOOT.)
2. **Check `INFO_UF2.TXT` on the drive.** It must say `SoftDevice: S140 6.1.1`,
   which is what the Feather nRF52840 ships with: applications start at 0x26000.
   If it names S140 7.x, build with `make BOARD=feather-nrf52840
   NRF_APP_START=0x27000` instead (and change `FLASH ORIGIN` in
   `boards/feather_nrf52840/link.ld` to match; the link stops with an error
   when the two disagree).
3. Copy the file and flush:

   ```sh
   cp build/feather-nrf52840/hmicro.uf2 /media/$USER/FTHR840BOOT/ && sync
   ```

   The drive disappears and the board restarts into Hamnix Micro. An error from
   the file manager at that moment is normal.

What the UF2 file touches: only 0x26000 up to the end of the base image
(0x8BC70 at this commit; it must stay below 0xAD000, see "Layout and the
size limit"). It does not hold the overflow part (43 of the 52 programs):
after a first UF2 copy, or with a bootloader that cannot be reached over
the cable, the system runs with the base's 9 programs until
`tools/hmflash.py ... hmicro-overflow.bin` installs the rest. The MBR (0..0x1000), the SoftDevice (0x1000..0x26000), the
40 KB application-data area at 0xEA000, the bootloader at 0xF4000 and its
settings stay as they were (`tests/nrf52/check_image.py` checks every
block's address). To go back to Arduino or CircuitPython, double-tap reset
and copy their UF2 in the same way.

**Since the firmware self-update** ([`../update.md`](../update.md)) the
`.uf2` holds two things: stage-0 (8 KB at 0x26000: a reset stub and a
flasher) and behind it the system image at 0x28000, with a CRC that
stage-0 checks at every start. Once such an image is on the board, later
ones can be installed over the console cable with `tools/hmflash.py`, with
a trial start and a watchdog behind it. On 2026-11-28 that ran on the real
board (a dry run, then an update of 7 pages with trial and confirmation, 21 s:
[`../update.md`](../update.md)); a full different image, a power cut and a bad
image have run in the emulator only. The drive above stays the last resort.

Each later flash through the drive needs a double-tap, and the copy has to be made within
five minutes of it (bootloader 0.2.6 closes the drive after 300 s; "What
does not work"). A single tap of reset restarts Hamnix Micro.
The `halt` program (`halt 0` at the prompt) also restarts it, through the
bootloader. `halt uf2` is meant to restart into the bootloader's drive
without the button; **with bootloader 0.2.6 it does not work** (above).

## 4. What should happen at the first power-up

1. **The red LED (D3, P1.15) lights at once.** That is
   the very first thing Hamnix Micro does after setting up memory. If it stays
   dark, Hamnix Micro never ran (section 5, step 1).
2. Within a fraction of a second the console shows this (version 0.7
   in Renode, the shell's `[hamsh:stage-NN]` trace lines left out):

   ```
   Hamnix Micro 0.7 (milestone 7) -- ARM Cortex-M4F, Adafruit Feather nRF52840 Express (Nordic nRF52840)
   chip: part 0x00000000 variant 0x00000000, 0 KB RAM, 0 KB flash, device id 0x00000000 0x00000000
   reset reason 0x00000000, bootloader board id 0x00000000 (unknown: assuming the Express, red LED P1.15)
   clocks: HFCLK from the 32 MHz crystal, LFCLK from the RC oscillator
   /bin in place at 0x00060000..0x000a1990, MPU window 1024 KB
   memory: kernel heap 6416 of 57360 bytes in use at boot; program arena 0x20018000..0x20040000
   hamsh — Hamnix shell. Type 'help'.
   hamsh$
   ```

   In Renode the FICR, the reset reason and the bootloader's flash read zero.
   On the board expect `part 0x00052840`, `256 KB RAM, 1024 KB flash` (the
   first two were seen on the real board), a
   non-zero reset reason (bit 0 = the reset pin, bit 2 = a soft reset,
   0 after power-on), and `bootloader board id 0x239a0029 (Feather
   nRF52840 Express ...)`. "unknown" there means the bootloader has no
   configuration block at 0xFD800 (an old bootloader); the Express LED is
   used then.
3. **The red LED then blinks at 1 Hz**: the scheduler and its RTC1 tick are running.
4. `ls /bin`, `echo hi | wc`, `cat /bin/hello | wc` should work as in section 6
   ([`../tour.md`](../tour.md) has a longer session to type).
5. After a fatal kernel error the LED repeats N short flashes and a pause
   (N = the exit code, at most 9) instead of resetting. The report is on
   the console.

## 5. Bring-up checklist (in the order to check a new board)

For a board that has not run Hamnix Micro before. On the one board that
has, items 2, 3 and 5's pipelines and fault were seen ("What has run on
the real board"); the LED's behaviour (1, 4), Ctrl-C and timing (6) are
not in the records.

1. **LED on at power-up.** If it stays dark:
   - Is the UF2 right for the SoftDevice (step 2 of section 3)?
   - Does the bootloader start the image? Its rule (`bootloader_app_is_valid`)
     is word 0 in RAM and word 1 a Thumb address in the application area.
     `check_image.py` checks both.
   - Next look with SWD (section 7): halt the core, read PC, VTOR
     (0xE000ED08 should be 0x26000) and `CFSR` (0xE000ED28).
2. **Console output.** Check the wiring (crossed over, GND) and 115200 8N1.
   Garbage instead of text means the baud is wrong. Look for the clocks line:
   "HFXO did NOT start" means the core and the UART run on the internal
   oscillator (+-1.5 %), which usually still works at 115200.
3. **Typing.** Characters must echo (the shell echoes). If output works but
   input does not: the RX wire, or the UARTE receive interrupt (IRQ 2;
   `uarte_rx_irq_enable`).
4. **LED blinking at 1 Hz.** If it lights but never blinks, the scheduler
   tick (RTC1 on LFCLK) is not running. The clocks line says whether LFCLK started.
5. **Shell commands and pipelines** (`ls /bin | grep h | head -2 | wc`),
   then **Ctrl-C** on `ptest loop`, then **a fault** (`ptest peek 20000000`
   must end with status 139: the MPU, on the real M4).
6. **Timing.** `sleep`-like waits use the RTC1 tick, 1000 Hz on average, from
   the RC oscillator, which Hamnix Micro does not calibrate: expect an error of
   up to a few per cent against a wall clock (the product specification's
   LFRC tolerance).

## 6. What was checked without the board, and what was not

`make test-nrf52 ADDER=../adder` runs all of it: `tests/nrf52/run_all.sh`,
with logs in `build/nrf52/`.

| Check | What it covers |
|--|--|
| Renode 1.17.1 (`tests/nrf52/renode_session.sh`) | The unchanged ELF in Renode's nRF52840 models (Cortex-M4F, NVIC, MPU, UARTE0 with EasyDMA, RTC1, CLOCK, GPIO), started like the bootloader starts it (MSP and PC from 0x26000). A typed shell session: builtins, `ls`, pipelines of 2 to 5 programs beside the shell, a sixth refused cleanly, `>`, `>>`, `<`, cp/mkdir/rm, exit status, a program copied to /tmp and run from RAM, an MPU fault (139), Ctrl-C (130), a script with `source`, 12 pipelines in a loop, a second shell refused (ENOMEM), soft-double results equal to the Cortex-M7's hardware ones, `halt 0` |
| `check_regs.py` | Every register address, offset, bit field and value, and every interrupt number, against Nordic's `nrf52840.h`/`_bitfields.h` (the struct layouts computed and checked against the header's size comments); the vector count against the header's last IRQn. It found one error: the UARTE baud value (fixed) |
| `check_image.py` | Vector table at 0x26000, MSP and reset as the bootloader requires, no single-tap magic at 0x26200, HEX and UF2 only inside 0x26000..0xEA000, UF2 block format (also byte-identical to Microsoft's `uf2conv.py` output), the /bin MPU window, pins and bootloader constants against `feather_facts.txt` |
| `extract_facts.py` | Re-extracts those facts from Adafruit's bootloader and Arduino sources when `ADAFRUIT_BOOTLOADER=`/`ADAFRUIT_ARDUINO=` are given. The SoftDevice's own size word gives the application start (0x26000 for 6.1.1, 0x27000 for 7.3.0) |
| `drvtest.sh` | `soc/nrf52/rtc.ad` and `uarte.ad`, unchanged, in a QEMU image against register models (`tests/nrf52/models/`) in which time passes at every register access: the tick with the counter moving under the driver, the start after a bootloader that used RTC1, tickless stretches, `suspend`; UARTE receive into the two DMA buffers with the interrupt held off for a 300-byte burst's whole 26 ms, 20 ms late every time, 61 ms late (loss counted), hold and release, off and on, a framing error, a dead counter and a dead capture, transmit and its time-out. 73 checks. Run three more times against old drivers (two of the RTC, the one-byte UARTE), which must fail. The models are a reading of the product specification, not the chip |
| Renode with this tree's UARTE model (`renode_9p.sh`, `renode_mem.sh`, `renode_onebyte.sh`) | 9P from the host over the emulated console UART (24 checks), again with every UARTE interrupt 20 ms late; the one-byte image, which must break under that delay; out of memory and two users of one 9P mount; the one-byte image booting |
| code check | No double-precision FPU instruction anywhere (the M4F has none); the shell links compiler-rt's soft double; every program is an RWPI executable with no load-time relocation |

**Not covered by any of these:** Adafruit's bootloader itself (Renode starts the image
directly); real UART timing and the RX FIFO behaviour between two DMA
transfers; the crystal oscillators (Renode's CLOCK model just reports them
started); the RC oscillator's accuracy; sleep in WFI (the tick is RTC1
because SysTick stops in WFI on the nRF52; Renode models neither the stop
nor sleep, so this choice rests on the chip's documented behaviour, not on
the emulator); the FICR and UICR contents and the bootloader's
configuration block (they read zero in Renode); electrical levels; flash
wait states and the instruction cache; APPROTECT.

## 7. SWD debugging (optional)

The Feather has a **2x5 pin 0.05" SWD header** populated (Adafruit: "SWD
Connector"). It is the standard ARM 10-pin Cortex Debug layout: 1 VTref (3.3 V),
2 SWDIO, 3 GND, 4 SWCLK, 5 GND, 6 SWO, 7 key, 8 NC, 9 GND, 10 nRESET. Check the pin-1 mark on the board.

**A Raspberry Pi Pico as the probe**, with Raspberry Pi's `debugprobe`
firmware (MIT; github.com/raspberrypi/debugprobe):

1. Get `debugprobe_on_pico.uf2` from its releases page (or build it with
   `cmake -DPICO_BOARD=pico`). Hold BOOTSEL on the Pico, plug it in, and copy
   the file to the RPI-RP2 drive.
2. Wire it (`include/board_pico_config.h`): Pico **GP2 = SWCLK** to header
   pin 4, Pico **GP3 = SWDIO** to header pin 2, Pico GND to header pin 3,
   optionally Pico **GP1** (reset) to pin 10. The Pico's **GP4 (UART TX)
   and GP5 (UART RX)** are also a USB serial port: GP4 to Feather RX, GP5 to
   Feather TX, and the console appears as `/dev/ttyACM0`.
3. With OpenOCD:

   ```sh
   openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/nrf52.cfg
   # flash the HEX this way instead of UF2 (it covers only 0x26000..):
   openocd -f interface/cmsis-dap.cfg -c "transport select swd" -f target/nrf52.cfg \
           -c "program build/feather-nrf52840/hmicro.hex verify reset exit"
   ```

   Then `gdb-multiarch build/feather-nrf52840/hmicro.elf` with `target extended-remote :3333`.

**The QT Py RP2040** has no ready-made debugprobe build. It would need its own
board header (as `include/board_example_config.h`) naming two of its pads
as SWCLK and SWDIO, built with the Pico SDK. Not tried; use the Pico.

**APPROTECT.** nRF52840s from build code F on close the debug port at each
reset unless the running firmware opens it. Hamnix Micro does what Nordic's
start-up does: it copies `UICR.APPROTECT` into `APPROTECT.DISABLE`, so a
chip whose UICR holds 0x5A ("hardware disabled") stays open. What the UICR
of a given Feather holds is not known here (Adafruit's bootloader source
does not set it). If OpenOCD cannot connect, OpenOCD's `nrf52_recover`
command (in recent OpenOCD releases) opens the chip by **erasing all of
it, bootloader included**. The bootloader can then be
restored over SWD from Adafruit's `*_bootloader-*_s140_6.1.1.hex`.

## 8. How this board is put together

| Path | What |
|--|--|
| `boards/feather_nrf52840/` | `vectors.S` (64-entry table), `link.ld` (memory map above), `board.ad` (console, LED, tick, MPU window, memory report), `devices.ad` (the pins as files), `board.mk` (CPU, soft double, RWPI, stacks, UF2, the UARTE driver choice), `patches/` (size patches) |
| `soc/nrf52/` | UARTE (`uarte.ad`, `uarte_onebyte.ad`), GPIO, RTC tick, delays: IP shared by the nRF52 family |
| `soc/nrf52840/soc.ad` | addresses, IRQs, clock start, FICR, reset reason, APPROTECT |
| `scripts/mkuf2.py` | Intel HEX to UF2 |
| `tests/nrf52/` | the checks of section 6, the Renode platform, the session |
| `third_party/nordic-mdk-nrf52840/` | Nordic's device headers (BSD-3-Clause), read as data |
| `third_party/llvm-compiler-rt-builtins/` | soft double precision (Apache-2.0 WITH LLVM-exception) |

Differences from the Cortex-M7 boards, and why:

- **No double-precision FPU** (fpv4-sp-d16). float64 arithmetic calls
  compiler-rt's `__aeabi_d*`. The hard-float ABI and the Adder target are
  unchanged, since the M4F still has d0-d15 as register pairs.
- **8 MPU regions**, not 16: the kernel's plan uses 0..7 and the board adds
  none. Region rules are the same PMSAv7 ones (power-of-two size of at least 32
  bytes, aligned to its size, eight sub-regions from 256 bytes). The M4 has
  no cache and does not read speculatively, so no extra no-access regions
  are needed (the M7 Teensy needs them). Region 4 is, while a process
  runs, the read-only executable window over /bin.
- **The tick is RTC1**, because SysTick stops while the nRF52's CPU sleeps in WFI.
- **Programs are ROPI/RWPI** (`PROG_ABI=rwpi`): code runs in place from
  flash, r9 points at the data. See [`../porting.md`](../porting.md) and
  [`../handbook.md`](../handbook.md), "Loading a program".


# History

The lab diary of this port, oldest first, **as it was written at the
time**. Nothing below has been edited except the three notes in square
brackets that say where the record has since moved on. Statements such
as "nothing in this section has run on the board" were true when
written; "What has run on the real board" at the top of this page is the
current list. Section numbers in the text refer to this page's numbered
sections (2 wiring, 3 flashing, 4 first power-up, 5 bring-up checklist,
6 checks without the board, 7 SWD); "7a" is the memory section below.
Numbers in the older sections (image size, heap size, stack sizes) were
superseded by the later ones; the current ones are in "Layout and the
size limit" above.

Before the first board, the page began with this sentence: "Nothing here
has run on a Feather. Every hardware-facing piece is UNTESTED ON
HARDWARE. The same image, unchanged, boots and runs the whole shell
session in Renode's nRF52840 machine (section 6). That is the strongest
check available without the board. It is not proof that the board
behaves the same."

The table of section 6 described the driver test as it was in milestone
6, before the DMA receive driver existed, in this row:

| Check | What it covers |
|--|--|
| `drvtest.sh` (milestone 6) | `soc/nrf52/rtc.ad` and `uarte.ad`, unchanged, in a QEMU image against register models (`tests/nrf52/models/`) in which time passes at every register access: the tick with the counter moving under the driver, the start after a bootloader that used RTC1, tickless stretches, `suspend`; UARTE receive with a 5-byte hardware FIFO behind the one-byte transfers (a 300-byte burst with the interrupt on time, 0.5 ms late, 0.8 ms late), overrun and recovery, hold and release, off and on, transmit and its time-out. 57 checks. Run twice more against old versions of the RTC driver, which must fail. The models are a reading of the product specification, not the chip |

## The overflow part (2026-12-01)

The base image had 32 KB left below 0xAD000 and every new program ate into
it. David approved writing the 244 KB from 0xAD000 to 0xEA000 with the
self-update's flasher (quoted in "Layout and the size limit"). The rule
went from "never outside 0x26000..0xAD000" to "never below 0x26000 or at
or above 0xEA000"; stage-0 became version 2 (it has to be copied once
through the UF2 drive, or installed with `--update-stage0`, before an
overflow part can be installed). 32 programs, 103 KB, moved; the base's
spare grew from 32,056 to 136,080 bytes. The kernel's own room (below
0x60000) is not changed by this: 16,752 bytes at this commit. **Run in
Renode and on the PC only; not yet on the board.**

## First run on a real board (2026-11-28) and the old-bootloader limit

A Feather nRF52840 Express with **Adafruit bootloader 0.2.6** (2018,
`INFO_UF2.TXT`: "UF2 Bootloader 0.2.6 ... s140 6.1.1") did not start the
first images: the chip reset in a loop. The cause was not in the kernel.
Bootloader 0.2.6 has `USER_FLASH_END 0xAD000` (its `src/usb/uf2/uf2cfg.h`)
and **silently drops every UF2 block at or above 0xAD000**. The image then
ended at 0xBD000 with `/bin` at 0x80000, so the end of `/bin` and all of
`.data`'s initial values were never written: every initialised global read
as erased flash (0xFFFFFFFF) and the first register write through one
(`CLOCK_BASE + CLOCK_INTENCLR`) was a bus fault at 0xFFFFFFFE, then a CPU
lock-up reset. Renode loads the ELF, so it could not show this.

Fix: `/bin` moved to 0x60000 and the whole image must end below 0xAD000
(`__uf2_limit`: an ASSERT in `link.ld` and a check in
`tests/nrf52/check_image.py`). The MPU region for `/bin` is now computed
from where the table lies (`board_mpu_xip_*`), with the sub-regions outside
it disabled.

Run on that board with this layout, **milestone-3 image only** (console on
TX/RX at 115200 through a USB-serial cable): the boot report (`part
0x00052840`, 256 KB RAM, HFCLK from the crystal), the shell, typing and
echo, `ls /bin`, `echo one two three | wc`, a four-program pipeline,
`echo saved > /tmp/f` and `cat`, and `ptest peek 20000000` ending with
status 139 (the MPU on the real Cortex-M4). Not yet run on the board:
anything added in milestone 4 (the editor, the extra programs, tickless
idle and suspend, pasted input), Ctrl-C, timing accuracy, current draw.

Second fault found on the board (2026-11-28): `sleep 2` never returned and
`/proc/uptime` stood still. The RTC compare for the next tick could be
written when the counter had already moved to within one count of it, and
then COMPARE does not fire until the counter wraps (512 s). `_aim` in
`soc/nrf52/rtc.ad` now reads the counter back after the write and tries
again, and pends the interrupt if it cannot get 2 counts ahead. **This fix
has passed the emulator suites only; it has not run on the board yet.**
[Later the same day it did: `sleep 2` returned on the board with version
0.7; see the last section.]

`halt uf2` restarts into the bootloader's drive (GPREGRET = 0x57), so a new
image can be copied without the reset button. Also not yet tried on the
board. [Tried with version 0.7: it does not work with bootloader 0.2.6;
see the last section.]

How it was found without a debugger, for the next board: the bootloader's
drive exposes the application flash as `CURRENT.UF2`, so a build that
writes words into a reserved erased page (NVMC) at each start-up stage and
in the fault handler (exception number, CFSR, BFAR, stacked PC) can be read
back over USB after a double-tap.

Size is a constraint on such boards. The milestone-4 image ended at 0xaa288, 11 KB below the limit; the milestone-5 image is built with `-Oz` and ends at 0xa0af0, 49 KB below it (section 7a, "Milestone 5 update"). Newer Adafruit bootloaders
raise the limit to 0xED000; updating the bootloader is the board owner's
decision.

## 7a. Memory

(Milestone 7 changed the sizes in this section and in the updates after
it: the kernel heap is 57 KB, a process's kernel stack 3.5 KB, and a full
`/` is refused instead of taking the heap. See "Milestone 7" below; what
follows is kept as it was written.)

256 KB of RAM holds everything. Programs' **code stays in flash** (the
ROM table at 0x60000, run in place). Only their data and stacks are in RAM.
Figures from `make BOARD=feather-nrf52840` and the Renode session's memory
report (printed at `halt`):

| RAM | bytes |
|--|--|
| .data + .bss (thread table 16 x 816, tmpfs table 32 entries, open-file table, ...) | 1,712 + 11,008 + 24,424 |
| handler stack + fault stack | 8,192 + 2,048 |
| kernel heap (0x2000B920..0x20017F00) | 50,640 (7,216 in use at boot, 39,456 peak in the session) |
| program arena (0x20018000..0x20040000) | 163,840 |

| Program | code (flash) | data+bss | stack | block in the arena |
|--|--|--|--|--|
| hamsh | 208,406 | 104,144 | 8,192 (1,760 used) | 114,688 (7/8 of 128 KB, at 0x20020000) |
| grep | 10,555 | 6,736 | 8,192 (7,032 used) | 16,384 |
| ptest | 9,789 | 18,640 | 4,096 | 24,576 |
| cp | 3,631 | 12,848 | 4,096 | 20,480 |
| ls | 3,582 | 4,704 | 4,096 | 10,240 |
| cat, wc, echo, head, rm, mkdir, hello, halt | < 1,300 | < 150 | 4,096 | 5,120 |

Each process also takes a 4 KB kernel stack (up to 2,156 bytes used in the
session) and 816 bytes of thread table. Each pipe takes 1 KB, each KB of a
file in / takes a 1 KB chunk, and an exec takes a transient 1 KB argument
buffer, all from the kernel heap.

**What fits** (all checked in Renode): the kernel, the shell, and a
pipeline of **five programs** beside it (`ls /bin | cat | cat | cat | wc`,
`ls /bin | grep h | head -2 | wc`). A **sixth** program in a pipeline does
not fit: its kernel stack cannot be had, and the shell says "command not
found" for it. Small files in /: 32 entries, 64 KB per file at most.

**What does not fit:** a second shell (`hamsh FILE` fails with ENOMEM; use
`source FILE`); cp or ptest alongside grep in one pipeline (each needs the
one 32 KB-aligned gap); the shell at its Teensy or QEMU sizes. The board's
sizes in `boards/feather_nrf52840/shell.ad` make the shell's tables
smaller: 512-byte input lines, 128 tokens, 64 argv words, 8 environment
variables, 16 functions, a 2-line history, 4 KB of interned strings. grep's
regex is limited to 64 nodes. Long or complex scripts can hit "arena
exhausted". There is no /sd: the Feather has no card socket.

**The 2 MB QSPI flash holds files since the flash milestone**
([`docs/flash.md`](../flash.md): `/n/flash`, `/dev/flash`, `mkflashfs`;
its section 9 is the order for a first try on the board, read-only steps
first). The driver has run only against this tree's models, never on the
chip; holding the user switch at reset leaves the chip untouched. What
follows is the note from before, kept for the two things it also
mentions that were not done (programs run in place from the QSPI flash).
It is not needed for the shell and
coreutils, since code runs from the internal flash, which has about
236 KB free between the kernel (ending at 0x45098) and /bin (0x80000), and
180 KB above the image (0xBD000..0xEA000). What it would take, as read-only program storage or a small FAT:
a QSPI driver (`NRF_QSPI`: pins P0.19 SCK, P0.20 CS, P0.17/22/23/21 IO0-3
per Adafruit's variant; GD25Q16C commands), a block device for
`kernel/block/blk.ad`, and either (a) FAT on it, with programs loaded
from it copied into RAM (the RWPI loader already copies code when a file
is not in the ROM table), or (b) XIP: the QSPI peripheral maps the flash at
0x12000000 for execution, which would need a second MPU window and the
loader to run code there. Renode has no QSPI model, so either would be
untested.

### Milestone 4 update (measured in Renode, 2026-11-27)

| | bytes |
|--|--|
| flash: kernel text | 170,688 (was 126,920) |
| flash: `/bin`, 33 programs run in place | about 300,600 (was 247,976) |
| `.data` / `.bss` and tables | 1,888 / 36,488 |
| kernel heap | 49,408; 7,216 in use at boot; 39,000-42,700 at the session's peak |
| program arena | 163,840 (unchanged) |

Beside the shell (114,688 bytes) the arena has one 32 KB and one 16 KB gap.
New programs: `vi` 24 KB (it edits 200 lines of 79 characters here), `sort`
24 KB (48 lines), `tail` 20 KB, `cut` 16 KB, the rest 5-10 KB. So: the shell
plus **one** of `vi`, `sort`, `grep`, `ptest`; or a pipeline of small
programs (start the biggest stage first: `sort < f | head`, not
`cat f | sort`). The kernel heap is the binding limit late in a long
session: 4 KB per process, 1 KB per pipe, 2 KB and up per file in `/`.
The init thread's stack is 4 KB (2,460 bytes used). The halt report now
lists the kernel threads' stacks, the console's counters and a guard word
behind the UART's DMA buffer.

Power: tickless idle on RTC1 (about 6.6 processor wake-ups per second at an
idle shell in Renode, 1000 with the periodic tick); `suspend [SECONDS] [-n]`
(docs/power.md). Console flow control: XON/XOFF by default (`picocom --flow
x`), optional RTS (`CONSOLE_RTS_PIN` in `boards/feather_nrf52840/board.ad`).
All UNTESTED ON HARDWARE; add to the bring-up checklist: paste a block of
text, `idlestat 5`, `suspend 10`, `suspend 10 -n` with a current meter.

### Milestone 5 update: size, pins, 9P (measured in Renode, 2026-11-28)

**Nothing in this section has run on the board.** The image that ran on
the real Feather was built at `-O2`; this one is built at `-Oz` (every C
and Adder unit, kernel and programs), which changes inlining and stack use
everywhere. The emulator suites pass; the stacks measured in Renode are
below.

**Flash.** With namespaces, device files and 9P the `-O2` kernel grew to
228 KB and `/bin` to 323 KB: 70 KB over the bootloader's 0xAD000. Measured
alternatives for kernel / `/bin`: `-O2` 228 / 323 KB, `-Os` 164 / 323 KB,
`-Oz` 127 / 271 KB (the full program set). `board.mk` now sets `OPT ?= -Oz`.

| | address | bytes |
|--|--|--|
| kernel code and constants | 0x26000..0x44ff8 | 126,968 |
| unused (the `/bin` window must start on a 128 KB boundary for the MPU) | 0x44ff8..0x60000 | 110,600 |
| `/bin`: 37 programs, run in place | 0x60000..0xa0230 | 262,704 |
| `.data` initial values | 0xa0230..0xa0af0 | 2,240 |
| **spare below 0xAD000** | 0xa0af0..0xad000 | **50,448** |

Programs in `/bin` (bytes): hamsh 168,532; ptest 12,220; grep 10,180; vi
8,872; exportfs 8,284; sort 4,176; cut 3,928; ls 3,724; cp 3,412; kill
3,404; tr 3,272; idlestat 3,000; suspend 2,088; uniq 2,044; free 1,704;
help 1,624; wc 1,560; cat 1,388; mv 1,356; seq 1,240; tail 1,236; date
1,208; ps 1,196; sleep 1,096; keypress 1,080; head, df 984; tee 968;
setdate 952; touch 904; od 888; mkdir 856; rm 840; hello 728; echo 712;
halt, regprobe 568. **Left out:** `p9srv_demo` (10 KB; `exportfs` is the 9P
server here), `srv` (no second serial port as a file on this board), `crel`
(cannot be an RWPI program). Everything else fits, `vi` included. If room
is needed again: `ptest` (a test program) and `vi` are the largest after
the shell; moving `/bin` down to 0x40000 would need the kernel under
104 KB.

**RAM.** Kernel heap 48,064 bytes (was 49,408: the connection, `/srv`,
device and channel tables are static data), 7,440 in use at boot, 42,032
at the test session's peak. Each mounted 9P server takes a 1,048-byte
message buffer from it; `exportfs` runs in a 12 KB block of the program
arena. Beside the shell and a running `exportfs` there is room for the
small programs (`cat`, `ls`, `echo`, `wc`, `seq`, `ps`); `cp` and a
pipeline with `grep` failed for lack of memory, and `sort` and `vi`, which
need blocks at least as large, were not tried beside it. Stacks in the Renode session: init 1,648 of 3,072;
hamsh user 1,672 of 8,192, kernel 1,872 of 4,096; the largest kernel stack
of any process 1,904; largest user stack 7,140 of 8,192 (grep).

**Pins.** `/dev/gpio/red`, `blue`, `button` and the header pins by nRF
number are the GPIO registers ([`../devices.md`](../devices.md), "The
Feather's pins"):

```
hamsh$ echo 1 > /dev/gpio/blue     # blue LED on
hamsh$ echo 0 > /dev/gpio/blue
hamsh$ echo 1 > /dev/gpio/red      # red LED: stops blinking and stays on
hamsh$ cat /dev/gpio/button        # 1; 0 while the user switch is held
```

To check on the board: that the LEDs follow (both are active high per
Adafruit's `LED_STATE_ON 1`), that `button` reads 0 when pressed, and a
header pin with a meter.

**Namespaces and 9P at the prompt** ([`../namespaces.md`](../namespaces.md),
"On the Feather nRF52840"; [`../9p.md`](../9p.md)):

```
hamsh$ cat /proc/self/ns
hamsh$ ns { bind -b /tmp/mybin /bin ; seq 3 }
hamsh$ mkdir /tmp/ex ; echo one > /tmp/ex/a
hamsh$ exportfs -s ex /tmp/ex &
hamsh$ mount /srv/ex /n/ex ; cat /n/ex/a
hamsh$ unmount /n/ex ; rm /srv/ex
```

and from the PC, with nothing else on the serial port:

```
$ tools/hm9p.py --tty /dev/ttyUSB0 ls /dev -- cat /proc/version -- write /dev/gpio/blue 1
```

[This, the 9P session from the PC, ran on the board with version 0.7,
with both receive drivers; see the last section.]
The last is the least certain on real hardware: 9P requests of up to 280
bytes arrive in one burst at 115200 baud and the UARTE takes them a byte
per interrupt; Renode shows the protocol working on this image (16 checks,
`tests/nrf52/renode_9p.sh`), not the timing. If it fails on the board the
tool reports a timeout; since milestone 6 the console leaves wire mode by
itself after 30 s of silence (no reset needed). Add to the bring-up checklist: `help`; the LED commands above;
`cat /proc/self/ns`; the `ns { }` line; the `exportfs`/`mount` lines; then
`hm9p.py ... cat /proc/version` from the PC.

### Milestone 6: real-hardware hazard audit of this port (2026-11-28)

The RTC fault above was invisible in Renode because an emulator's clock
stands still while code runs. So the nRF52 code (`soc/nrf52/*`,
`boards/feather_nrf52840/*`, and the console's receive path up through
`drivers/tty/console.ad`) was read again against what Nordic's product
specification says the chip does (from memory of the specification: it was
not downloaded), looking for exactly that kind of thing. **None of this has
run on the board.** The findings are sorted by how much is known.

How to read "proven" here: `make test-nrf52` now runs the RTC and UARTE
drivers, unchanged, against register models in which time passes at every
register access (`tests/nrf52/drvtest.sh`, `tests/nrf52/models/`; 57
checks). The models are my reading of the specification, not the chip. The
RTC model does reproduce the fault the real board showed: the driver from
before the fix stops ticking in it (the suite runs that old driver and
requires the test to fail). That is the evidence that the model is not far
off; it is not proof about silicon.

**Fixed, and shown by the model test**

| # | Hazard | Fix |
|--|--|--|
| 1 | **The tick's start assumed COUNTER = 0 right after TASKS_CLEAR.** CLEAR and STOP act on the 32 kHz clock, 15 to 46 us after the write; the driver read COUNTER about a microsecond later. Adafruit's bootloader runs its timers on RTC1, so a count is left there. The driver would have extended that stale count across the clear (the clock jumps by up to 512 s, capped at 1000 ticks) and aimed the first compare behind the old count: no tick until the cleared counter got there, i.e. a boot that stalls for as long as the bootloader had been running. Whether the real bootloader leaves a non-zero count was not checked on the board; the driver no longer depends on it. | `rtc_tick_start` waits 100 us after STOP and after CLEAR and takes whatever COUNTER then reads as its zero (`rtc_base24`). Model test: a count of 5000 left, a counter left running, a count just below the 24-bit wrap. The test fails on the driver of `f9fee6f`. |
| 2 | PRESCALER was written directly after TASKS_STOP (it may only be written while the RTC is stopped, and STOP takes up to 46 us). Harmless as long as the old prescaler was 0 too. | The same wait. |
| 3 | The compare race of the first board run (`a2c97fd`: CC written within a count of COUNTER never fires). Not new, but until now untested. | Model test with one and two counter steps per register access and with the interrupt taken up to 1.5 ms late: 3000 ticks in 3 s, never more than 5 ms without one; tickless stretches and `suspend` likewise. The test fails on the driver from before `a2c97fd` (the tick stops, as on the board). |

**Fixed by reasoning; an emulator cannot show the fault**

| # | Hazard | Fix |
|--|--|--|
| 4 | **Flow control held the receiver at the moment it sent XOFF.** With the receiver held, the UARTE keeps only what its hardware FIFO holds (about five bytes). A terminal that honours XOFF stops late: a USB serial adapter first sends what is in its own buffer (tens of bytes or more). Everything after the fifth byte would have been an overrun, exactly in the situation flow control exists for (a pasted block). Renode hides it: its UART model simply stops delivering while the receiver is held. | Two levels (`drivers/tty/console.ad`): XOFF at 512 bytes of the 1024-byte input ring, the receiver held only at 760. In between there is room for 248 late bytes. With an RTS line configured the receiver is still held at once (RTS stops the sender within a byte). In wire mode (9P) no XOFF is sent at all: it would be a byte in the stream. |
| 5 | `rtc_suspend` cleared the compare event after it had checked that the new compare was still ahead. With the 30 us margin the check leaves, the clear could not really eat the new event; the order is now the safe one anyway (clear, then check). | Reordered. |
| 6 | A kernel message printed from an exception handler (a process's fault report, about 100 characters) holds every interrupt of the console's priority off for its whole length: 9 ms at 115200 baud, a hundred lost bytes if the host is sending. During a 9P session that would have corrupted the stream twice over. | In wire mode kernel messages and other processes' console output are held in a 512-byte buffer and printed afterwards (below). Outside wire mode this is unchanged: input typed while a fault report prints can be lost. |

**Suspected; not fixed, needs the board**

1. **Receive is one byte per DMA transfer.** Between ENDRX and the handler's
   STARTRX, bytes wait in the UARTE's FIFO. I take that FIFO as five bytes
   (what Zephyr's and Nordic's drivers assume; the specification promises
   four after STOPRX). So the receive interrupt may be held off for at most
   about five character times, **430 us at 115200 baud**; the model test
   shows the driver loses nothing at 6 bytes of delay and loses bytes,
   counts them and carries on at 9. What holds it off on the real system:
   kernel critical sections, the tick handler (same priority; it is short
   unless it has ticks to catch up on), and polled transmission from
   handler context. I did not measure the longest critical section. **A
   280-byte 9P request (24 ms on the line) therefore arrives intact only if
   no such stretch exceeds 430 us while it comes in.** The board will say:
   `cat /proc/console` now shows `uart_overruns` and `dropped` at any time
   (and `hm9p.py` reports a timeout). If overruns appear: set
   `CONSOLE_RTS_PIN` and wire RTS, or lower the baud rate. The proper cure,
   not attempted because neither emulator can test it, is a long DMA buffer
   with the ENDRX-STARTRX shortcut and a TIMER counting RXDRDY through PPI.
2. **Echo in cooked mode comes from the receive handler** and waits a
   character time per echoed character, so input at full line speed cannot
   be kept up with there (about 80 characters, by arithmetic). The system
   runs the console in raw mode, where the shell echoes from thread
   context, so this only concerns a program that writes `rawoff` to
   `/dev/consctl`.
3. **The clock runs from the uncalibrated RC oscillator** (a few per cent
   off, drifting with temperature; no calibration is ever started). `date`
   and `sleep` are that inaccurate. The Express has a 32.768 kHz crystal
   that is not used, so that the same image runs on the Sense.
4. **Erratum 87** (as I remember Nordic's errata for this chip: a pending
   FPU exception flag keeps the processor from sleeping). Nothing clears
   FPSCR before WFI. If it applies, tickless idle draws more current than
   Renode's wake-up count suggests; nothing would malfunction.
5. With the console as a wake source the UARTE receiver, and with it the
   32 MHz crystal, stays on in idle and in `suspend`: milliamps, not
   microamps. Known; `suspend -n` switches it off.
6. `uarte_rx_off` stops the receiver without FLUSHRX: up to four bytes that
   arrived around the stop may be delivered when it is switched on again
   after `suspend -n`.
7. A line held low (an adapter that is plugged in but unpowered) reads as
   break: a framing error, which the handler clears, and a zero byte. Four
   zero bytes are also what ends a 9P session.
8. All interrupts have one priority, so a console byte cannot interrupt the
   tick handler. After a long masked stretch the tick handler delivers up
   to 1000 ticks in one go (milliseconds).

**Read and found in order** (no change): every event is cleared before the
task that can raise it again is triggered, and each clear is followed by a
read of the peripheral or enough code before the handler returns; ENDRX is
cleared before STARTRX; ERRORSRC is cleared and reception goes on after an
overrun (model test); the interrupt lines are levels, so a wake-up that is
already pending ends the WFI of tickless idle and of `suspend` at once;
every wait for a flag has a bound (the clock starts, ENDTX, RXTO); the
receive interrupt is enabled before the NVIC line, the tick before the
first thread runs with interrupts on; `_now` (the 24-bit counter's
extension) is only called with interrupts masked or from the tick handler.

**exportfs on the console is safe to try now.** Wire mode ends by itself:
when the PC has been silent for 30 s (`exportfs -t N`, `hm9p.py --idle N`),
when `exportfs` ends however it ends, and `hm9p.py` sends the escape on its
way out after an error or Ctrl-C. A reset is no longer the way out.

**What milestone 6 costs on this board** (static RAM, measured from the
linked image): the thread table 768 bytes (48 per entry: a note's handler,
state and text), the buffer for held messages 512, the service mailbox and
table 248, the 9P connections 128, console state about 90. The kernel heap
is what is left of the kernel's RAM, so it shrank from 48,064 to 46,224
bytes; the shell session's peak is unchanged (42,032). A published service
takes 136 bytes of that heap. `/bin` grew by `notetest` (a 12 KB block when
it runs; two fit beside the shell). The image: kernel code and constants
137,384 bytes (126,968 in milestone 5), `/bin` 268,480 bytes with 38
programs, end of image 0xA21C0, **44,608 bytes to spare** below 0xAD000. **Not run on this image:** two
processes using one 9P mount at the same moment. Beside the shell and
`exportfs`, a second and third program need two more 4 KB kernel stacks,
which the heap does not have at that point; the test runs on the QEMU
boards only.

Add to the bring-up checklist: after any session, and after pasting text,
`cat /proc/console`; `notetest` (notes, section below in `docs/notes.md`);
`sleep 2 ; date` against a watch for a minute (the RC oscillator).

### Milestone 7 (2026-11-28): memory, stacks, the UARTE receive path, masked interrupts

**Nothing in this section has run on the board.** It is measured in Renode
and QEMU, or reasoned; each part says which.

#### Out of memory

Milestone 6 ended with this: during a 9P session a 6 KB file in `/tmp`
took the last of the kernel heap, and then nothing could be started, not
even `rm`. Where the memory comes from on this board:

| What | From | Size |
|--|--|--|
| a process's kernel stack | kernel heap | 3,584 bytes (was 4,096) |
| a kernel thread's stack (idle, reaper, led, init) | kernel heap | 2,048 + 2,048 + 2,048 + 3,072 |
| a pipe; an exec's argument buffer; rfork's copy of the caller's stack | kernel heap | 1,024; 1,024 (for the call); what the caller's stack holds (1.7 KB at most seen) |
| a mounted 9P server's message buffer | kernel heap | 1,048 |
| a file in `/`: a 512-byte table when it gets its first byte, then 1 KB per KB | kernel heap | |
| a process's stack and data | program arena (one MPU block each) | 5 KB (`cat`) to 112 KB (`hamsh`) |
| thread table, file table, tmpfs table, console ring, UARTE buffers | static | below |

So files and process starts compete for one heap. The fix is a **reserve**
(`mm/slab.ad`): an allocation for file data is refused when it would leave
less than 8,704 bytes free in one piece, which is what starting one
process takes there (a kernel stack, an argument buffer, and 4 KB for
rfork's stack copy, block headers and the gap in front of an aligned
stack). The kernel's own allocations are not limited; they are what the
reserve is for. I chose this over a fixed pool for files, and over moving
file data into the program arena: a pool takes its kilobytes from the heap
whether or not there are files, on a board where 9 KB decides whether a
9P session fits; and 1 KB chunks scattered through the program arena would
destroy the few 16 and 32 KB gaps that a process's MPU block needs. What
the choice costs: what a file may take depends on what is running (the
rule looks at the largest free block, and running processes' kernel
stacks are in that heap), and only ONE process's worth is kept back: with
`/` full, `rm` starts; a pipeline may be refused.

What a user sees (Renode, `tests/nrf52/renode_mem.sh`; the same on the
QEMU boards, `tests/run_all.sh` section 10):

```
hamsh$ cp /tmp/a /tmp/g
cp: write: no space left (files in / share the kernel's memory: rm something; cat /proc/meminfo)
cp: short write to /tmp/g
hamsh$ wc < /tmp/a                  # a program still starts
1500 1500 6393
hamsh$ rm /tmp/b ; seq 1 500 > /tmp/h    # and rm gives the memory back
hamsh$ for i in [1, 2, ..., 14] { sleep 3 & }
[1] 19
...
hamsh: out of memory: no new process (rfork: out of process slots or memory)
hamsh: cannot start: sleep
hamsh$ cat /proc/meminfo
KernelHeap:           56 kB
KernelHeapFree:       ...
KernelHeapBlock:      ...   the largest free block
FileData:             ...   what files in / hold
KernelReserve:         8 kB
KernelStacks:         ...
ProgArenaBlock:       ...   the largest gap in the program arena
FileDataRefused:    ...     allocations for files refused because of the reserve
KernelHeapFailed:   ...     allocations that found no memory at all
```

The first line of each refusal is the kernel's, written to the caller's
descriptor 2 once per run of failures (`kernel/syscall.ad`): `seq 1 9999 >
/tmp/f` used to end silently with half a file, because `seq` does not look
at what `write` returns. "cannot start" is the shell's (it said "command
not found"). Also new: a process that has ended gives its kernel stack
back at once (the reaper frees it) and not when its parent collects it, so
the finished stages of a pipeline and ended background jobs no longer hold
3.5 KB each.

With `/` full, when processes that are already running have used the
reserve as well, nothing new starts, `rm` included, until one of them
ends (Ctrl-C ends the foreground one). Not a way out: `echo > /tmp/file`
empties the file but keeps its memory (tried on the QEMU board; only
`rm` gives it back). Not tried: ending a background job from the shell in
that state (`echo kill > /proc/PID/ctl` is a built-in and a write, but
opening the file takes 2 KB of the same heap for a moment).

Proven in emulators: the fill, the refusal, the program that still starts,
`rm`, the burst of background jobs (all three boards); in the kernel
tests, every one of the 27 kernel allocations that a set of operations
makes (directory, file, `/proc`, pipe, thread, bind, three programs that
fork and pipe) failing in turn: every call returns, nothing faults,
nothing is left allocated. Not tested: the program arena's failure paths
beyond "a second shell does not fit" and the background jobs here; FAT's
allocations (no card on this board).

#### RAM, from measurements

`cat /proc/stacks` (new) shows the high-water mark of every stack; every
stack is filled with a pattern when it is made, the handler stack at reset
and again when the first thread starts. Measured over the Renode sessions
(`renode_session.sh`: shell, pipelines, vi, notes, 9P; `renode_mem.sh`),
this image:

| Stack | Was | Used at most | Now | Margin |
|--|--|--|--|--|
| handler stack (MSP; all exception handlers) | 8,192 | 252 by handlers, 364 by the boot code before them | 2,048 | 8 times the handlers' use (the sessions cannot reach every nesting: PendSV preempted by a device interrupt, a fault report) |
| kernel stack of a process (above its 1 KB guard) | 3,072 | 1,768 | 2,560 | measured + 25 % + 200 bytes (an interrupt's frame with floating-point state and a context save, taken at the deepest point) = 2,410 |
| init thread | 3,072 | 1,120 | 2,048 | 83 % |
| reaper thread | 2,048 | 296 | 1,024 | 3.4 times |
| idle, led threads | 1,024 | 132, 256 | 1,024 | unchanged (2 KB is the least a thread gets: 1 KB and the guard) |
| a program's own stack | 4,096 (hamsh, grep: 8,192) | 7,140 of 8,192 (grep), 1,664 (hamsh), 592 or less (the rest) | unchanged | |

The guards stay 1 KB: the largest kernel stack frame is 788 bytes
(`vfs_rename`; the build's listing), so an overflow cannot step over one.
A kernel stack that is too small after all ends its process with a
"stack overflow" report; it does not overwrite anything.

Also: file names in `/` are at most 63 characters here (Hamnix: 255). The
tmpfs table shrinks from 11,008 to 4,864 bytes, and nine name buffers on
kernel stacks by 192 bytes each, which is why the stacks above are
shallower than in milestone 6 (init: 1,648 then).

| RAM | Milestone 6 | Milestone 7 |
|--|--|--|
| `.data` + `.bss` (thread table, file tables, console ring, UARTE buffers, ...) | 2,304 + 39,296 | 2,504 + 34,072 |
| handler stack + fault stack | 8,192 + 2,048 | 2,048 + 2,048 |
| **kernel heap** | **46,224** | **57,360** |
| ... in use at boot | 7,440 | 6,416 |
| ... at the shell session's peak | 42,032 | 39,088 |
| program arena | 163,840 | 163,840 |

What fits that did not: a pipeline of six programs (milestone 6: five);
**two pipelines reading one file through one 9P mount at the same moment**
(the shell, `exportfs`, `cat | wc` twice: `renode_mem.sh`), which
milestone 6 could not run for lack of two kernel stacks. The other boards'
sizes are unchanged: their stacks are 16 KB and their heaps hundreds of
kilobytes; `/proc/stacks` is there for the day that matters (QEMU M7,
`-O2`: a process's kernel stack 2,516 of 15,360, the handler stack 148
bytes, the boot code 1,148).

#### The UARTE receive path: what it relies on

`soc/nrf52/uarte.ad` is new and is what the image is built from. The
driver of milestones 3 to 6 took one byte per DMA transfer and lost bytes
when the receive interrupt was more than about 430 us late; it is kept as
`soc/nrf52/uarte_onebyte.ad`, and

```
make BOARD=feather-nrf52840 NRF_UARTE_RX=onebyte
```

builds the image with it (`make test-nrf52` builds that image too and
boots it in Renode). **Use that if the console misbehaves on the board**:
the new path has never seen the chip.

The design: the receiver is started once, into a 256-byte buffer, with
the second buffer's address already in `RXD.PTR`. `SHORTS.ENDRX_STARTRX`
starts each next transfer in hardware; the handler only writes the address
for the transfer after. TIMER1 in counter mode counts `EVENTS_RXDRDY`
through PPI channel 0, and PPI channel 1 captures that count into `CC[1]`
at `EVENTS_ENDRX`. `RXDRDY` and `ENDRX` interrupt. The handler reads the
count and hands over the bytes between what it has delivered and the
count. Every buffer place holds a mark (0xA5) until the UARTE writes it
and again after the driver has read it.

It relies on these behaviours of the chip. Each is my reading of Nordic's
product specification (from memory: it was not downloaded), with what the
driver does if the reading is wrong where it can do anything:

| # | Relied on | If it is not so |
|--|--|--|
| 1 | `RXD.PTR` and `RXD.MAXCNT` are latched by STARTRX (double-buffered): written after `RXSTARTED`, they are for the next transfer. | Bytes go to the wrong buffer from the first one on: garbage at the first prompt. Nothing in the driver helps. Build `onebyte`. |
| 2 | The shortcut starts the next transfer without losing a byte that arrives at that instant (the UARTE's FIFO takes it). | A byte lost at every 256th: `uart_resyncs` in `/proc/console` grows with the traffic. |
| 3 | `EVENTS_RXDRDY` occurs once for every received byte while a DMA transfer runs, and PPI passes each to TIMER1's COUNT; a TIMER in counter mode, started, adds one per COUNT; CAPTURE[n] copies the count to CC[n]. | The count is behind or stands still. The driver then believes the buffer: a place that no longer holds the mark has been written. Bytes still arrive as typed (a received 0xA5 waits for the byte after it), and `uart_resyncs` counts every time. Model-tested with a counter that never counts. |
| 4 | The capture at ENDRX sees the count that includes the transfer's last byte. | If it is one short (or CC[1] is never written), the driver takes the transfer as ended one buffer after the last and counts a resync per buffer; reception is right. Model-tested with CC[1] dead. |
| 5 | A counted byte is in RAM within microseconds of its RXDRDY ("received, but potentially not yet transferred to Data RAM"), and the count is not behind the byte in RAM by more than that. | The newest byte, when its place still holds the mark, is read again up to 32 times with a register read in between before it is believed, and the count is given the same time before the buffer is believed instead. Longer than that: a byte read as 0xA5 (`unsettled` in the halt report), or a resync. |
| 6 | An error (framing, break, overrun) does not stop the transfer; its byte is stored and counted like any other, or neither. | Stored but not counted: rule 3's fallback. Counted but not stored: one byte too many is taken as arrived until the buffer ends, then CC[1] puts it right (a resync). |
| 7 | FLUSHRX, triggered once before the receiver starts, empties the FIFO into `RXD.PTR` and raises ENDRX (the driver waits at most 200 polls for it). | Old FIFO bytes go into the first buffer uncounted: rule 3's fallback delivers them. |
| 8 | TIMER1 and PPI channels 0 and 1 are free: the SoftDevice is not enabled when Adafruit's bootloader starts an application, and nothing else here uses a TIMER or PPI. | Another user of TIMER1 breaks the count. `CONSOLE_PPI_CH` in `board.ad` moves the channels; `uarte_rx_counter` names the timer. |
| 9 | The interrupt line is the OR of (event AND its INTEN bit), so an event that is set when the handler returns interrupts again. | A byte whose RXDRDY came while the handler ran would wait for the next byte. |

How late the handler may be: a buffer's worth, 256 character times, **22 ms
at 115200 baud**. Later than that, the transfer after next goes into the
same buffer again (the handler did not write the other address in time)
and whole buffers are lost; that is noticed from the count, added to
`uart_overruns` and `uart_bytes_lost`, and reception goes on. While the
console holds input off (a pasted block: the ring is full) the two buffers
go on filling, so about 500 bytes more are kept than before; with an RTS
line configured the shortcut is taken away during a hold, the receiver
stops at the end of its buffer and RTS stops the sender (model-tested
without the line itself, which no model here has).

What is shown, and where:

- **Register model with a running clock** (`tests/nrf52/drvtest.sh`, QEMU;
  73 checks with the RTC's): a 300-byte burst with the interrupt held off
  for all of its 26 ms; 1000 bytes with it 20 ms late every time; typed
  characters delivered one by one by their own interrupt; a byte that
  reaches RAM 12 us after its RXDRDY; 61 ms late: 512 bytes lost, counted,
  the rest in order; hold, release, off and on; a framing error; the dead
  counter and the dead capture of rules 3 and 4. The one-byte driver fails
  the 26 ms check (the suite requires that).
- **The real image in Renode** with this tree's UARTE model
  (`tests/nrf52/renode/HmNrfUarte.cs`: bytes at the baud rate, a five-byte
  FIFO, the shortcut, a terminal that honours XON/XOFF sixteen bytes
  late): the shell session, the paste, the 9P session from the host; the
  9P session again with **every UARTE interrupt 20 ms late**: nothing
  lost, 24 checks. The one-byte image breaks under that delay at the
  first typed line (the suite requires that too).
- Both models are my reading of the specification, written by the author
  of the driver. They show that the driver does what that reading asks.
  Renode's own UARTE could not be used (no shortcut, `RXD.PTR` taken when
  written, no baud rate), and Renode's PPI delivered the count after the
  byte, which the chip does not.

On the board, in this order: type at the prompt (rules 1, 3); `cat
/proc/console` (`uart_resyncs`, `uart_bytes_lost` and `uart_overruns`
should be 0); paste a few kilobytes of text with and without `picocom
--flow x`; `tools/hm9p.py --tty ... cat /proc/version -- ls /bin`, then
its `write` of a 1000-byte file. If anything is off: the one-byte build.

Unchanged from the audit above (still open): echo in cooked mode comes
from the receive handler; the RC oscillator; erratum 87; the receiver's
current in idle; a line held low reads as break.

#### How long interrupts stay masked

`make irqoff` builds the QEMU image (Cortex-M7, `-O2`) with every
outermost `cpu_irq_save ... cpu_irq_restore` timed per call site, runs a
shell session (pipelines, a 20,000-line file, a fault, Ctrl-C, 9P, eight
background jobs, a pasted block) under QEMU's instruction counter, and
prints the table. Instructions, not time (QEMU has no cycle model); on
this chip very roughly 40 to 60 instructions are a microsecond. Before and
after this milestone's changes, the longest section per call site:

| Opened in | Before | After | What it is |
|--|--|--|--|
| `_tmpfs_get_chunk` (through `spinlock_lock`) | 26,948 (every new chunk: 15,191 on average) | gone | a new 4 KiB file chunk zeroed with interrupts masked (1 KiB here). The "spinlock" masked interrupts although every tmpfs call is already under the file-system mutex; it no longer does. |
| `uart0_rx_handler` | 29,166 | 28,066 to 31,112 (three runs) | the receive handler emptying what arrived while it was away: about 40 instructions a byte, bounded by the input ring (760 bytes before it stops taking them). QEMU's UART has no baud rate and hands over a pasted block at once; on the chip the bound is what the DMA buffers hold, 512 bytes. Not shortened: a handler cannot let an interrupt of its own priority in. |
| `console_read` | 7,178 to 28,720 | 4,591 | copying up to a ring full to the reader, and taking what the UART holds when input is let go again: now 64 and 32 bytes to a section. |
| `dispcon_putc`, `_dc_main` | 11,353; 5,873 | the same | the display's text console (QEMU boards only: this board has no display): a scroll, a flush. Bounded by the screen; not shortened. |
| pipes, heap, process start and exit | 1,125 and less | the same | 1 KB copied per section; a first-fit walk; table scans. |

Two things the table cannot show, because they are in handlers that mask
nothing (QEMU's UART is instant, its tick never late), both changed:

- **A fault's report was printed by the fault handler**: about 110
  characters, polled, 9.5 ms at 115200 baud with every interrupt of the
  system waiting (hazard 6 of the audit above). The handler now records
  what happened in the thread's table entry and the report is printed in
  thread context by whoever collects the dead thread (its parent in
  `waitpid`, or the reaper), at the highest thread priority for its
  length: from the reaper's own low priority it came out in pieces on a
  busy system (the 9P test caught half a report). So a report still takes
  9.5 ms of this board's line during which no other thread runs; what has
  changed is that interrupts are served meanwhile.
- **The tick after a stall ran the tick handler once per missed tick**, up
  to 1000 times. `sched_tick_n(n)` does it in one pass.

Still printed from handler context: the three characters of `^C`, and XOFF.

#### What milestone 7 costs and gives on this board

Image: kernel code and constants 143,944 bytes (137,384 in milestone 6),
`/bin` 268,688 bytes with 38 programs, end of image 0xA2358,
**44,200 bytes to spare** below 0xAD000. Static RAM: the two receive
buffers and their guards 520 bytes, three words per thread for a fault's
report 192, against 6,144 saved in the tmpfs table.

Add to the bring-up checklist: the UARTE order above; `cat /proc/stacks`
after a session (compare with the table: the `-Oz` build's stacks have
only been measured in Renode); fill `/tmp` until `cp` says "no space",
then `rm`; `ptest peek 20000000` (the fault report now comes from thread
context).

### Version 0.8 on the real board (2026-11-28)

Commit `e3851cc`, default image, over the PL2303 cable at 115200 baud;
`tools/hmterm.py --tty /dev/ttyUSB0` driven through a pty by a script.

* `hmterm.py ... ls /dev -- cat /proc/version -- get /bin/hello`: the file
  byte-identical.
* `hmterm.py --share DIR --9p SOCK` as a terminal: `mount /srv/pc /n/pc`,
  `ls`, `cat /n/pc/readme` (a PC file read on the board), `echo
  from-the-feather > /n/pc/note` (arrived on the PC). Meanwhile
  `hm9p.py --bridge SOCK get /bin/hamsh` fetched the shell's 167 KB
  byte-identical while commands were typed and answered.
* `hmterm.py --share DIR` (no `--9p`): `cp /bin/hello /n/pc/hello`
  byte-identical on the PC; `/n/pc/pchello` (a program stored on the PC)
  ran, and ran by name after `bind -a /n/pc /bin`.
* After the tool left: a plain console at once. `/proc/console`:
  `mux_sessions 3`, `mux_errors 0`, `mux_frames_in 659`,
  `mux_frames_out 4815`, `uart_overruns 0`, `uart_bytes_lost 0`.
* `notetest` in the plain console: passed.

**Found: memory.** With `--9p` attached (so `exportfs /dev/mux/export`
is running, a 12 KB block) and `/srv/pc` mounted, `cp` could not be
loaded: `exec: OUT OF MEMORY (ENOMEM) loading /bin/cp`. The same `cp`
worked without `--9p`. The shell's 112 KB is what leaves so little.

Not run: the Linux kernel's own `mount -t 9p` (needs root), the host tool
killed in mid-session, a damaged frame on the real wire, the history ring
by hand.

### Milestone 8 (2026-11-28): the console line shared, history

**Written before the run above;** the figures are from Renode (this tree's
UARTE model, bytes at the baud rate) and arithmetic on the build.

`tools/hmterm.py` on the PC shares the console's UART between a terminal,
9P served by the board and 9P served by the PC
([`docs/9p.md`](../9p.md), "The console line shared", which also has the
commands to try on this board, in order). What it costs here:

| | bytes |
|--|--|
| kernel code and constants | 150,616 (milestone 7: 143,944): the frame code, `/dev/mux`, and the rest of this milestone |
| `/bin` | 276,272 (268,688): `exportfs` with `Twstat`, `notetest` with eight more cases, `hamsh`'s history, `help` |
| end of image | 0xA4160: **36,512 to spare** below 0xAD000 (44,200) |
| static RAM for the shared mode | 1,256: two 256-byte rings (the 9P channels), one frame being received (120), one frame of console text being built (120), echo and message staging (64 + 64), counters |
| kernel heap | 56,112 (57,360): the 1,256 above came out of it; nothing is allocated when the tool attaches |
| while attached | no memory; `mount /srv/pc` takes one 9P message buffer from the heap (1,048), `exportfs /dev/mux/export` its usual block of the program arena and a kernel stack |
| `hamsh` data + bss | 104,608 (104,144): the history ring |

The watchdog that ends a silent session runs in the reaper thread, whose
stack is 1,024 bytes: 184 of them used after the whole of
`tests/9p/mux_test.py` in Renode, which checks it (312 is the most seen,
in the shell session, for other work).

`exportfs` over the shared line uses its full message size (1,048), where
wire mode uses 280: the frames' windows do the flow control. Linux's 9P
client refuses a server whose message size is below 4096; the bridge in
`hmterm.py` deals with that (docs/9p.md).

**Shell history** was two lines here (two fixed slots of 511 bytes).
The board's `hamsh` patch now stores lines packed in a ring of 1,024
bytes: the last 48 commands or as many as fit (about 40 of 25 bytes each),
the oldest dropped when a new one needs room; a line longer than the ring
is not kept. Up and Down, Ctrl-R and the history file work as before
(`session.txt` types twelve commands and recalls the tenth-previous with
ten Up keys). The Teensy's patch has the same ring with 4 KB (it had four
slots of 2,047 bytes: 8 KB).

## Run on the real board, 2026-11-28 (version 0.7, commit 19614c0)

Flashed through the bootloader's drive and driven over the PL2303 serial
cable at 115200 baud. Both images were run: `NRF_UARTE_RX=onebyte` first,
then the default (double-buffered receive with the PPI/TIMER1 byte count).

Works on the chip, with both receive drivers unless noted:

* boot, the shell, `/proc/version`, `/proc/console`;
* `sleep 2`, and `sleep 5 &` going from Running to Done in `jobs`: the RTC
  compare fix of `a2c97fd` and the start-up changes of milestone 6 hold;
* `/dev/gpio` lists red, blue, button and the 21 pins; a write to `blue`
  reads back (whether the LED lights was not confirmed by eye);
* `bind /proc /tmp`, `ls /tmp`, `unmount /tmp` (one-byte image);
* 9P over the console line with `tools/hm9p.py --tty /dev/ttyUSB0`: `ls`,
  `cat`, `write` to a GPIO file, `put` and `get` of a 4 KB text file
  (one-byte image) and of 9,000 random bytes plus `get /bin/vi` (default
  image), all byte-identical. `/proc/console` afterwards: 12,290 bytes in,
  `uart_overruns 0`, `uart_bytes_lost 0`, `uart_resyncs 0`, `dropped 0`.

Does not work with bootloader 0.2.6: **`halt uf2`**. The system restarts
into the bootloader (its NeoPixel shows red), but the bootloader's USB never
enumerates after a software reset, so no drive appears and the board waits
there until reset by hand. A double-tap of reset is still the way in.

Not yet run on the board: notes, services, the out-of-memory tests, two
users of one mount, the wire-mode timeout, RTS flow control, `suspend`.
