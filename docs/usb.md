<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# USB: the console on the chip's own port

On the Feather nRF52840 the console has two lines: the UART (P0.25 / P0.24,
the serial cable) and, since this version, the board's USB socket as a
CDC-ACM serial port (`/dev/ttyACM0` on Linux). Both are the same console:

* plain output goes to both lines; what is typed on either is input;
* the host tool `tools/hmterm.py` (the shared line: the terminal, the
  device's files as a 9P server, a PC directory mounted on the device,
  [`9p.md`](9p.md)) works on either. While it is connected, its frames go
  only to the line its handshake came on, and the other line is not
  listened to until it leaves.

**State: emulator only.** The driver has not run on a chip. Section 5 says
exactly what the emulator runs show and what they cannot; section 6 is the
plan for the first try on the board.

## 1. Using it

```sh
picocom -b 115200 /dev/ttyACM0                     # the console (the baud rate is ignored: this is USB)
python3 tools/hmterm.py --tty /dev/ttyACM0          # the same, with file transfer
python3 tools/hmterm.py --tty /dev/ttyACM0 --share DIR --9p tcp:5640
cat /dev/usb                                        # on the device: what the USB line is doing
```

`/dev/usb` (Feather only, read-only):

```
state configured            off (no VBUS) | powered | attached | configured
port_open 1                 a program on the host has the port open (DTR)
suspended 0
attaches 1                  times the pull-up was switched on
bus_resets 1
setups 14                   requests on endpoint 0
stalls 1                    of them refused (a host asks for things a device may refuse)
suspends 0
bytes_in 312                from the host
bytes_out 9120              to the host
dropped_out 0               output not sent: no program had the port open, or the host stopped reading
ready_timeouts 0            the controller did not report READY after ENABLE (should stay 0)
no_memory 0                 the 448 bytes could not be had when the cable went in
buffer_bytes 448
```

What does not work over this line:

* **`tools/hmflash.py`** (the firmware update): the flasher that takes the
  machine has a UART driver and nothing else, so an update needs the serial
  cable. The USB line is gone from the moment `halt fwupdate` is typed.
* **The boot messages**: the kernel prints them before a host has opened
  the port; they are on the UART only. Press Enter for a prompt.
* **`suspend`**: the USB interrupts are not wake sources. A host that
  talks to the device during a `suspend` gets no answer and will reset the
  port afterwards.
* A USB keyboard or stick plugged into the board: this is the *device*
  side of USB only.

To build without it: `CONSOLE_USB = 0` in
`boards/feather_nrf52840/board.ad`; the USB controller is then never
touched.

## 2. What the device is on the bus

| | |
|--|--|
| speed | full speed (12 Mbit/s), bus powered, 100 mA declared |
| IDs | vendor `0x1209`, product `0x0001` |
| class | CDC, communications interface ACM + data interface |
| endpoints | 0 (control, 64 bytes), `0x01` bulk OUT, `0x81` bulk IN (64 bytes), `0x82` interrupt IN (8 bytes, never used) |
| strings | "Hamnix Micro", "Hamnix Micro console", the chip's device id as 16 hex digits |

**The IDs are a test pair.** `1209:0001` is pid.codes' ID for testing:
anyone may use it at their desk, nobody may ship a product with it, and two
different devices that both use it cannot be told apart by a PC. Linux
binds its `cdc_acm` driver by class, so it does not care. A product needs
an ID of its own (pid.codes gives them to open hardware for free on
request; a USB-IF vendor ID costs money). Asking for one is the owner's
decision and has not been done.

## 3. How the driver works

`soc/nrf52/usbd.ad` (about 600 lines); the board's side is in
`boards/feather_nrf52840/board.ad`, the console's in
`drivers/tty/console.ad` (`console_line_input`, `console_line_rx`).

* **Power.** The chip has events for the USB supply (POWER: USBDETECTED,
  USBREMOVED, USBPWRRDY; interrupt 0). Without VBUS the controller is
  disabled and the driver holds no memory. When VBUS appears it allocates
  one block of 448 bytes (three 64-byte packet buffers and a 256-byte ring
  for output), enables the controller, and switches the pull-up on when
  the regulator is ready; when VBUS goes it undoes all of that. At start
  the controller is disabled first, whatever state a bootloader left it in.
* **One DMA transfer at a time.** The controller moves data between an
  endpoint and RAM only by a DMA transfer, and only one may run. The driver
  keeps a set of wanted transfers and starts the next when one ends
  (endpoint 0 first, then bulk OUT, then bulk IN).
* **Endpoint 0.** The host's request arrives in registers. Descriptors are
  constants in flash, copied a packet at a time into a RAM buffer (the DMA
  cannot read flash). Requests answered: the standard ones a CDC host
  sends, and CDC's `SET_LINE_CODING`, `GET_LINE_CODING`,
  `SET_CONTROL_LINE_STATE` and `SEND_BREAK`; everything else is stalled.
  The line coding is stored and returned, and means nothing.
* **Input.** A packet from the host waits in the endpoint until the driver
  fetches it. While the console's input ring is more than half full the
  driver does not fetch: the host is NAKed and tries again, which is USB's
  own flow control. No byte is lost on this line, and XON/XOFF is not
  involved.
* **Output.** Bytes go into the ring and from there in packets of up to 64.
  A full last packet is followed by an empty one, or the host would wait
  for more. If no program has the port open (DTR off), output for this
  line is dropped and counted. If the port is open but the host takes
  nothing for 20 ms, the writer stops waiting and output is dropped until
  the host takes a packet again: a stuck PC program cannot hang the
  console or the kernel.
* **Suspend** is noted (output for the line is dropped until the resume or
  a bus reset) and nothing else: the controller's low-power bit is not set
  yet, so a suspended port saves no power on the device's side.
* **The crystal** (HFXO) must run for USB; the kernel keeps it running
  anyway, except in `suspend`, where it is now kept while VBUS is there.

**Errata of the nRF52840** that the driver works around, with the register
writes Nordic documents (read in Nordic's own driver as documentation; no
code was taken): 171 ("USBD might not reach its active state") and 187
("USB cannot be enabled", chip revisions after the first) around enabling,
199 ("USBD cannot receive tasks during DMA") around every transfer. Not
applied: 166 (isochronous endpoints, unused) and 211 (re-enabling after a
suspend, which Nordic's driver also leaves off by default).

## 4. Cost

| | |
|--|--|
| code (flash) | about 5.1 KB (driver, `/dev/usb`, the console's second line) |
| static RAM | 165 bytes |
| RAM while a cable with VBUS is in | 448 bytes of kernel heap |
| RAM without VBUS | none |
| interrupts | POWER (0) and USBD (39) |

Note that on the Feather the USB socket is also the power supply: when the
board is powered from a PC, VBUS is there and the 448 bytes are in use.

## 5. What is proven, and where

**Checked against Nordic's device header** (`make test-nrf52`, step
`regs`): every register offset, interrupt number and bit mask the driver
uses, except the errata's undocumented registers.

**Run in Renode** (`tests/nrf52/usb_test.py`, step `renode_usb`: 47 checks
of its own, then the 33 of `tests/9p/mux_test.py` with the host tool on the
USB line), against `tests/nrf52/renode/HmNrfUsbd.cs`:

* a host enumerates the device: device descriptor (64 and 18 bytes asked),
  address, configuration descriptor (9 and 255 asked; parsed: two
  interfaces, four CDC descriptors, three endpoints), strings, a device
  qualifier (stalled), configuration 1, line coding set and read back, the
  port opened;
* the console on the USB line: commands, a pipeline, 400 lines of output
  complete and in order, a block of 40 commands pasted at once with no
  byte lost, host packets of 7 bytes;
* both lines at once;
* more requests (status, configuration, a descriptor cut short, clear
  halt), one that must stall and the one after it;
* output that ends in a full 64-byte packet is followed by an empty one;
* suspend and resume; the port closed (output on the UART is not held up,
  the bytes for USB are counted as dropped) and opened; the cable pulled
  (controller off, memory given back) and plugged in again;
* the shared console and 9P in both directions over the USB line;
* the model saw no rule broken: never two DMA transfers at once, errata
  199's write around each, buffers in RAM.

**What that is worth.** The model of the controller and of the host is
this tree's own, written from the same documents as the driver. The runs
show that the driver and the model agree and that the driver's logic holds
together. They do not show that the chip agrees. In particular, taken from
the documents and never seen on hardware:

* the order and timing of the POWER events, and that `USBREGSTATUS` reads
  as assumed when the cable was in before the reset;
* the three errata sequences (the model only checks that 199's write is
  made);
* that `SET_ADDRESS` needs nothing from the firmware;
* that a bulk OUT endpoint starts taking packets after a write to
  `SIZE.EPOUT`, and takes the next after a DMA transfer;
* data toggles (the model's host does not check them);
* real timing: the model's DMA takes 30 µs, its host sends one control
  stage per millisecond;
* the 20 ms rule for a host that stops reading, with a real PC;
* behaviour with a hub, a slow host, Windows or macOS.

## 5a. On the real Feather, 2026-11-29

The image of commit `43b860f` (byte for byte the one the suites built),
installed over the UART cable with `hmflash.py`, the board's USB socket on a
Linux PC (xhci, behind a hub), the UART cable still in:

* enumerates at the first try: `idVendor=1209, idProduct=0001`, the three
  strings, `cdc_acm ... ttyACM0`;
* the shell on `/dev/ttyACM0` answers commands; the UART line goes on working
  beside it;
* `hmterm.py --tty /dev/ttyACM0 ls /dev -- cat /proc/version -- get /bin/hamsh F`:
  166,116 bytes in under 1.6 s for the whole run (the same over the UART at
  115200: 16.9 s), the two files identical;
* `hmterm.py --tty /dev/ttyACM0 --9p tcp:5640` and Linux's own 9P client
  (`mount -t 9p`, as in [`9p.md`](9p.md)): as a user who is not root, a file
  created, read, renamed and removed in `tmp/`, `proc/version` read, the blue
  LED switched by writing to `dev/gpio/blue`; `bin/hamsh` read in 1.1 s;
* the host tool killed: after 8 s the console is plain again on both lines.

Seen on that first attach, and since explained: about 680 bytes came in
from the PC that nobody typed, and a second `hamsh` was running under the
first.  It was not ModemManager (its probes are a few dozen bytes: "AT" and
a QCDM frame).  A test script of ours had opened `/dev/ttyACM0` without
putting it into raw mode, and a Linux terminal line in its default mode
**echoes back everything the device prints**.  The shell read its own
prompt and banner as commands (`hamsh ...` starts a shell).  In the
emulator the same loop ran every name that `ls /bin` printed.

What the console does about it now (`drivers/tty/console.ad`, "the echo of
the other end"): input that is exactly the echo of what a process has just
written is held back (its first byte included, a CR too), and after eight
such bytes the line it came on is **muted**: no more output goes to it,
and what comes on it is ignored, until its host opens the port afresh
(DTR raised again, a bus reset, the cable), Ctrl-Q comes on it, or it has
been silent for half a second.  The other line, the shell and the line
being typed are not touched.  Only an echo that carries the line
discipline's mark (CR LF for a line end, `^X` for a control character)
counts: typed text never has it.  `/proc/console` counts it
(`echo_recognised`, `echo_muted_usb`, `echo_unmutes`, `echo_muted_bytes`),
`/dev/usb` shows `console_muted`; `echo echofilter
off > /dev/consctl` turns it off ([`handbook.md`](handbook.md), section 12).  `tests/shell/fuzz_console.py` (in `make test`) plays
such a PC, ModemManager's probes, a broken handshake of the host tool and
random bytes; afterwards the shell must answer, there must be one shell and
nothing may have been started.  `tests/nrf52/usb_test.py` has a USB host
that echoes everything back while commands are typed key by key on the
UART (and the other way round): every command answers byte for byte as
with the port closed, the echoing line is muted, one shell; opened afresh
it is heard again.  **Emulator only so far.**  It recognises
the echo of Linux's default line settings (CR as CR LF, a control character
as `^X`); a line set up otherwise is not recognised, so: open the port in
raw mode (`picocom`, `hmterm.py`, `stty -F /dev/ttyACM0 raw -echo`).

ModemManager does open every new ttyACM port and sends its probes, which
the shell answers with "command not found".
[`tools/99-hamnix-micro.rules`](../tools/99-hamnix-micro.rules) is a udev
rule that makes it leave `1209:0001` alone (nothing installs it; the two
commands are in the file).

Not tried on the board: `--share` over USB, the cable pulled and put back,
suspend and resume of the PC, Windows or macOS, a long session, writes
without retry from a non-blocking program (the first such write was refused
with EAGAIN and went through on the next try).

## 6. The first try on the board

The serial cable stays in for all of it: it is the console that is known
to work, and the only way to install images (`hmflash.py`).

1. **Install** the image over the serial cable as usual
   (`hmflash.py --tty /dev/ttyUSB0 hmicro.uf2`). The board is powered by
   USB, so the cable to the PC is already in.
2. **Look at the boot text** on the UART: `usb: VBUS is there: ...`. If it
   says `no VBUS`, the supply's status register does not read as assumed.
   If nothing comes after the line before it, the controller's enable
   sequence hangs the kernel: reset; the trial start of the update will
   then go back to the flasher by itself (do not confirm), and the old
   image can be installed again.
3. **On the PC**: `dmesg -w` while the board starts. Expected:
   `New USB device found, idVendor=1209, idProduct=0001`, the two strings,
   `cdc_acm ...: ttyACM0: USB ACM device`.
4. **On the device** (UART): `cat /dev/usb`.
5. **Open the port**: `picocom /dev/ttyACM0`, Enter, a prompt; a command;
   `seq 1 400`; paste a block of text.
6. **`hmterm.py --tty /dev/ttyACM0`**, then with `--share DIR`, then
   `--9p tcp:5640` and a Linux `mount -t 9p`.
7. Pull the USB cable only if the board has another supply (a battery on
   the JST socket); otherwise that is a power cut.

When it fails, what tells where:

| seen | look at |
|--|--|
| nothing in `dmesg` at all | `/dev/usb`: `state` (off: POWER events; powered: the regulator's ready event never came; attached but the PC is silent: pull-up, or the crystal) and `ready_timeouts` |
| `device descriptor read/64, error -71` or `-110` in `dmesg` | the PC sees the pull-up but endpoint 0 does not answer: `setups` (0: no SETUP event; more: the reply's DMA transfer) |
| `device not accepting address` | `SET_ADDRESS` is not as assumed (the firmware does nothing for it) |
| enumerates, `ttyACM0` appears, no prompt | `port_open`, `bytes_in`, `bytes_out`, `dropped_out` |
| works for a while, then stops | `bus_resets`, `suspends`; `lsusb -v -d 1209:0001` for what the PC read |
| `lsusb -v` shows wrong descriptors | compare with section 2 |

`lsusb -v -d 1209:0001` should show `bDeviceClass 2`, `bMaxPacketSize0 64`,
one configuration of 67 bytes with interfaces 0 (class 2, subclass 2) and
1 (class 10), and the three endpoints.
