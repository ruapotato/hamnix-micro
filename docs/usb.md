<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# USB: what the device's own port offers a PC

The chip's USB port is a USB **device** that offers a list of **functions**,
chosen at run time:

| function | what the PC sees | on the device | PC side |
|--|--|--|--|
| `serial` (the default) | a serial port (CDC-ACM) | the console's second line | `/dev/ttyACM0`, `picocom`, `tools/hmterm.py` |
| `9p` | a second serial port | `/dev/usb/9p`; `exportfs` serves the device's files on it | `tools/hm9p.py --raw`, or Linux's own 9P client through `hm9p.py --listen` |
| `drive` | a disk (USB mass storage, bulk-only, SCSI) | `/dev/usb/drive`; `usbdisk` serves a block device | every OS mounts it: `udisksctl`, the file manager |
| `mtp` | a "phone" (MTP 1.1) with the device's files | `/dev/usb/mtp`; `mtpd` serves a directory tree | Linux: gvfs (`gio`), `jmtpfs`; Windows: Explorer; macOS: a third-party app |
| `net` | an Ethernet interface (CDC-NCM) | `/net/ether0` (frames); `netd`, the TCP/IP stack, on it: ping, TCP, UDP, DHCP for the PC, ssh ([`net.md`](net.md)) | Linux `cdc_ncm` (`enx02...`), Windows 10/11's NCM driver |
| `ecm` | the same as CDC-ECM | `/net/ether0` | Linux `cdc_ether`, macOS |

A list of several is one **composite** device: `usb set serial drive mtp
net` gives the PC a serial port, a disk, an MTP device and a network
interface at once. Without `serial` the USB line is no console (the UART
still is).

**State: the Teensy 4.1** has its controller driver since 2026-12-04
(`soc/imxrt1062/usbdc.ad`, section 8a), emulator-tested against a register
model of the RT1062's controller (`make test-teensy`, steps `usbdc` and
`usbsys`; section 6); the console, the drive and MTP have run on the real
Teensy (`docs/boards/teensy41-first-boot.md`). The class drivers ran every
function on a real board first on the Feather nRF52840 (2026-12-02,
section 9); the Feather is retired since 2026-12-05 (tag `feather-legacy`).

## 1. Choosing the functions

Four ways, all ending in `/dev/usb/ctl`:

```sh
usb                                  # the state (cat /dev/usb/ctl)
usb set serial net mtp               # offer these, start the programs they need
usb set -n serial mtp                # the same, starting no programs
mtpd -r /n/flash &                   # ... then start your own
usb start                            # start the programs that are missing
usb reenumerate                      # leave the bus and come back
usb detach ; usb attach              # the pull-up off and on
echo functions serial drive > /dev/usb/ctl     # the kernel's own interface (no programs started)
```

**At boot**, if `/etc/usb.conf` exists, init runs `usb boot` before the
shell starts: it sets the list and starts the programs. Keep the file in
`/n/flash/etc/usb.conf` (`/etc` is the flash's `etc` and RAM's,
[`flash.md`](flash.md)). Without the file the port comes up as `serial`
alone, byte for byte the device of milestone 7.

```
# /etc/usb.conf: '#' starts a comment
functions serial net mtp
mtp /n/flash          mtpd's arguments: the directory it shows (-r: read-only)
drive /dev/sd/data    usbdisk's arguments: a device, or nothing for its RAM disk (-r: read-only)
9p /                  the directory exportfs serves
net 192.168.7.2       netd's arguments (its IPv4 address); "net none": no program
```

**From a settings screen** (Flick): `lib/usbmode.ad` is the hook.
`usbmode_has("mtp")` says whether a toggle is lit, `usbmode_toggle("mtp")`
adds or removes the function (the list kept in the order serial 9p drive
mtp net ecm) by running `usb set ...`, `usbmode_get` and `usbmode_set`
read and write the whole list. Flick itself has no tile for it yet: the
Flick apps work is changing `user/progs/flick.ad`, and three tiles ("Files
to PC" = mtp, "USB network" = net, "USB disk" = drive) are a few lines
there with this library.

**What changing the list does.** The device takes its pull-up away (the PC
sees it go), waits 300 ms, builds the new descriptors and comes back; the
PC enumerates a new device. A program whose function stays in the list
keeps running (its reads wait until the PC has configured the device
again); one whose function was taken out gets ENODEV and ends. A list
with the same functions again (`usb reenumerate`) gives the same
descriptors, and Linux then treats it as a reset of the device it knows:
the drivers rebind, nothing is new.

**Limits.** Each function once; `net` and `ecm` not together (one
`/net/ether0`). The nRF52840 has 7 IN and 7 OUT endpoints besides 0, and
so has the RT1062 (8 endpoint numbers):
`serial`, `9p`, `mtp`, `net` and `ecm` take 2 IN and 1 OUT each, `drive`
1 and 1. So `serial drive mtp net` (7 IN) fits and `serial 9p drive mtp
net` does not; `/dev/usb/ctl` refuses it and says why.

### /dev/usb/ctl

```
functions serial drive mtp net
state configured                    off (no VBUS) | powered | attached | configured [, suspended]
serial B6DF068B3E18A405             the USB serial number (the chip's device id)
endpoints in 7 out 4 of 7, interfaces 6
serial: interface 0, endpoints 81 82 01, port open
drive: interface 2, endpoints 83 02, program attached, in 1798 out 34614
mtp: interface 3, endpoints 84 85 03, program attached, in 0 out 0
net: interface 4, endpoints 86 87 04, program attached, link up, ncm
```

Written: `functions NAME...` (or `set NAME...`), `reenumerate`,
`detach`, `attach`. `/dev/usb/stats` has the counters (attaches, bus
resets, setup packets, stalls, suspends, the console line's bytes and
drops).

## 2. What the device is on the bus

| | |
|--|--|
| speed | full speed (12 Mbit/s), bus powered, 100 mA declared; on the Teensy too, forced (section 7) |
| IDs | vendor `0x1209`, product `0x0001`: pid.codes' test pair (below), on both boards |
| device class | one CDC function alone (`serial`, `9p`, `net`, `ecm`): 2 (CDC); `drive` or `mtp` alone: 0; several: 0xEF/2/1 (interface association) |
| bcdDevice | 1.00 for `serial` alone; otherwise 2.xx with xx a bit per function (bit 1 serial, 2 9p, 3 drive, 4 mtp, 5 net, 6 ecm), so that a host that remembers drivers by hardware id (Windows) tells the lists apart |
| strings | 1 "Hamnix Micro", 2 "Hamnix Micro console" (`serial` alone) or "Hamnix Micro", 3 the serial number (16 hex digits), 5 "Hamnix Micro 9P" (the `9p` line's interface), 6 "MTP" (the `mtp` interface: what libmtp's probe looks for), 7 the host's MAC address (12 hex digits, CDC's iMACAddress) |
| interfaces and endpoints | in the order of the list, from 0 and 1; a two-interface function of a composite device has an interface association descriptor in front |

| function | interfaces | endpoints |
|--|--|--|
| serial, 9p | CDC communications (ACM: line coding, control line state), CDC data | interrupt IN 8 bytes (never used), bulk OUT and IN 64 |
| drive | mass storage, SCSI, bulk-only | bulk IN and OUT 64 |
| mtp | still image, PIMA 15740 (6/1/1), string "MTP" | bulk IN and OUT 64, interrupt IN 16 (events: `/dev/usb/mtpevent`) |
| net | CDC communications (NCM 1.0: header, union, Ethernet networking with the MAC string and 1514-byte segments, NCM), CDC data with alternate settings 0 (no endpoints) and 1 | interrupt IN 16, bulk IN and OUT 64 |
| ecm | the same with ECM (subclass 6, no NCM descriptor) | the same |

`lsusb -v -d 1209:0001` on the real board, `serial drive mtp net`: section 9.

**The IDs are a test pair.** `1209:0001` is pid.codes' ID for testing:
anyone may use it at their desk, nobody may ship a product with it, and two
different devices that both use it cannot be told apart by a PC. Linux
binds its drivers by class, so it does not care. A product needs an ID of
its own (pid.codes gives them to open hardware for free on request; a
USB-IF vendor ID costs money). Asking for one is the owner's decision and
has not been done.

**Not PJRC's IDs on the Teensy.** Teensyduino's serial firmware is
`16C0:0483`: a vendor ID that belongs to Van Ooijen Technische
Informatica, which hands out product IDs under it, and a product ID
allocated to PJRC for its own firmware. Nothing gives another firmware the
right to use it, and a Teensy that says `16C0:0483` while not running
Teensyduino would mislead PJRC's tools (Teensy Loader and
`teensy_loader_cli` look for PJRC's IDs to send their reboot request, which this
system does not answer). So the Teensy uses the same test pair as the
Feather. A PC does not care: Linux binds `cdc_acm` by class, and the
serial function appears as `/dev/ttyACM0` exactly as Teensyduino's does
(with `/dev/serial/by-id/usb-Hamnix_Micro_Hamnix_Micro_console_<serial>-if00`;
the serial number is the RT1062's unique id from OCOTP, 16 hex digits).
What is lost is only Teensy Loader's automatic reboot into the bootloader:
press the program button (section 7).

## 3. The functions

### serial

The console's second line (drivers/usb/acm.ad), as before: plain output
goes to both lines, what is typed on either is input; `tools/hmterm.py
--tty /dev/ttyACM0` shares it with 9P and file transfer
([`9p.md`](9p.md)). A packet from the host is fetched only while the
console's input ring has room (otherwise the host is NAKed: USB's flow
control, no byte lost); output goes through a 256-byte ring, is dropped
while no program has the port open (DTR) or the host has taken nothing for
20 ms. Before a reset or a fatal halt the ring is drained
(`usb_cons_drain`, from the board's halt on the Feather and the Teensy):
the halt waits until the host has taken everything, counted in the host's
time, the frame numbers its start-of-frame packets carry (`dc_frame`), not
in the device's clock. It gives up after 20 of the host's frames with
nothing taken (20 ms on a real bus), when the port closes or the bus is
suspended or reset, and, for a bus that died without either, after 1 s with
not one frame. So a halt's last words, the `[hmicro] exit status N` a host
tool waits for, reach a host that is slow but alive.

The Teensy's USB test in QEMU (`tests/imxrt/usbsys_renode.py`, `make
test-teensy` step `usbsys`) failed about two runs in three on a loaded PC
until 2026-12-04, with the end of a halt's output missing. The device had
drained its ring: the model of the controller had handed the last packet to
QEMU's UART to the Python host, and QEMU, ended by the reset (`-no-reboot`),
dropped what it had not yet passed to the host's socket (the same happened
to text on the other UART). The image's halt therefore ends with a
handshake on the link: `B` to the host, which answers `b` when it has read
everything before it (`ub_bye_start` in `tests/imxrt/models/usb_model.ad`),
and only then resets. The host tells the model of its frames every 10 ms
(`F` with a count: FRINDEX), and `T41USB_STALL=MS` makes it stop for MS
milliseconds every 200 ms, as a Python process on a loaded PC does.

**What the test does not leave to timing** (2026-12-05: the usbsys step had
been the suite's recurring failure on a loaded PC):

* The host's frames are **paced by the device**: the model answers each `F`
  with `f` when it has taken it, and the host lets at most two `F` (20 ms of
  frames) be on their way. Before, the host wrote a frame's IN tokens every
  millisecond whatever the link could carry (QEMU's UART, about 4 KB/s, less
  when the PC is loaded): seconds of tokens queued in front of a SETUP, and
  the device was told of frames it had not yet seen. A control request's
  time limit (3 s) counts frames that happened, not the wall clock.
* **IN tokens wait for the driver within their frame** (`ub_icredit` in the
  model): tokens that found nothing primed are served when the driver primes
  before the host's next frame of tokens. Over the link a frame's tokens
  come in one burst before the driver has run; without this the frames passed
  with nothing taken, the console's writer (`_host_wait`, 20 such frames)
  took the host for gone and dropped output: a frame of the host tool's
  shared line failed its check.
* **A SETUP behind a bus reset waits** until the driver's reset handling is
  over (it cleared USBSTS.URI and then read ENDPTSETUPSTAT, which it writes
  back): a host waits 10 ms after a reset; over the link both can come at
  once, and the driver's reset handling cleared the SETUP (a GET_DESCRIPTOR
  unanswered for seconds after a replug).
* **No packet crosses a reset or a detach**: the host takes nothing from the
  device between its own reset (or the cable pulled) and the device's word
  that it saw it; packets still on the slow link from before reached the
  host as data of the next configuration (a wrong toggle, the rest of a READ
  as the INQUIRY's answer).
* **The stand-in host never blocks on a busy test**: console bytes for the
  test are queued and sent as it reads them (a blocking send while the test
  waited for the monitor stopped both: "the monitor does not answer").
* The **echoing PC port** is the stand-in host's own (`TtyEcho`, on the USB
  line and the UART), immediate as Linux's line discipline is, not the test
  script's, which a loaded PC made later than the console's filter looks
  (200 ms); and the filter counts the USB line in the host's frames, not the
  device's milliseconds: a host stalled between taking the output and
  echoing it (`TtyEcho true MS`: MS ms without frames, the UART going on)
  still has its echo recognised; the test echoes one burst of output 1 s
  late (until 2026-12-05 such an echo came after the window and its CR ran
  the line being typed; `/proc/console` shows each line's clock,
  `echo_clock_uart` and `echo_clock_usb`); the test waits until the host has nothing queued (`HostPending`)
  before it opens the port afresh, and waits for the driver's events
  (`port_open`, `port_opens` in `/dev/usb/stats`, the controller off) instead
  of fixed pauses.
* The **echo checks wait in the device's clocks** (2026-12-08), not the
  PC's. The filter remembers the first bytes printed after a line was
  still, for 200 ms on the UART and 200 of the host's frames on USB, and
  forgets them only when both are over. The test left the lines still for
  half a second of the PC's time before it switched an echo on; on a loaded
  PC that was fewer than 200 frames (the stand-in host's frames are paced by
  the device and come as its process gets to run), the last command's
  output was still the remembered head, and the echo of the next key's
  redraw was not its echo: the CR LF was given back as two Enters and the
  rest typed in (the 300 ms check, and once the UART's: 9 runs of this part
  in 82 at load 40 on 12 processors, 9 in 36 on the commit before the
  console's last changes, none in 24 at load 20). Now the test asks the
  device for its milliseconds and the frames it has seen (`sysbus.usbd
  DeviceClock`: the model answers over the link) and waits for 300 of each
  with no byte on either line (`still()`); a typed command's end is its
  prompt and then such a stillness, not "nothing for 0.5 s here" (which
  once came in the middle of the typing: the reference session ended at
  `x = 6 ; e`); and the one burst is let go by the test (the command loops
  until `/dev/usb/stats` counts one more SETUP, which the host sends once
  the echo is on and the lines are still) instead of coming after `sleep
  5`, within which the echo had to be switched on. Nothing the checks
  assert changed. These were faults in the test: a real host's frames are
  milliseconds.
* **A muted line's silence is counted in the line's clock** (2026-12-08; a
  fix in the system). A muted line is heard again at the first byte after
  half a second of silence, "after which nothing can be an echo any more".
  That half second was the device's, while an echo comes back in the
  host's time: the stalled host took the burst, and in a later packet the
  prompt after it; the burst's echo muted the line, the prompt's echo came
  a second later, counted as a byte after the silence, and was typed in;
  its redraws were echoed in turn (the "one burst" check, 1 run in 48 at
  load 40 once the waits above were the device's, and the likely cause of
  the failure this was looked into for). The silence and the most a muted
  line may drop (2 s) are now the line's clock, the host's frames on USB,
  with 5 s of the device's for a clock that has stopped, as the window and
  the hold have been since 2026-12-05. The test has the host stop when its
  echo is out (`sysbus.usbd Stall echo`) and send a command 600 of the
  device's milliseconds and none of its frames later: dropped; on the code
  before, typed in and run, every time.
* The **full last packet** is made certain (`HoldIn`: the host does not poll
  the console's endpoint while a line is written), not hoped for.
* The console's writer counts the host's **idle frames from its last packet
  taken**, and reads the frame number before it polls the controller
  (`drivers/usb/acm.ad`, `_host_wait`): frames reported in a burst were all
  counted as idle, the writer gave the host up and dropped output, and a
  frame of the host tool's shared line broke. `/dev/usb/stats` now has
  `gave_up`, `gave_up_no_frames` and `lost_open` (bytes a reader with the
  port open missed), and `port_opens`.
* **A suspend never strands the console's output**: a transfer that ends in
  the controller poll that also reports the suspend cannot start the next
  one; the resume starts it, and a writer facing a full ring with nothing in
  flight starts it first (until 2026-12-05 the line stayed dead until a
  replug, every byte dropped). The controller driver also takes a suspend
  and a resume latched together in the right order (it ends resumed). The
  model reproduces the poll on demand (`sysbus.usbd Suspend late`).
* **Every NTB of a transfer is taken** (`drivers/usb/net.ad`): a host that
  sends an NTB of whole packets without an empty packet after it puts two in
  one transfer; the second's frames were lost (the test's bridge to passt
  does that).
* A **write after a reset the program did not see** is refused
  (`drivers/usb/raw.ad`, `r_rgen`): the rest of a 64 KiB READ, written after
  a bus reset that came between two of usbdisk's writes, reached the host as
  the answer to its next INQUIRY. This one is a fix in the system, not in the
  test: a real host would have seen the same.
* **The writer's wait no longer hangs at its clock's wrap** (2026-12-07;
  about 2 runs in 25 under load, the host tool's session over USB dying
  mid-run and the USB line silent after it): `_host_wait` sleeps 50 us at a
  time with `delay_us`, which counts on the board's microsecond clock (the
  GPT on the Teensy, QEMU's timer in this test, wrapping after 171 s). A
  delay that straddled the wrap compared the count's difference signed (an
  Adder bug: a call through a `Fn[uint32]` had no known type) and spun until
  the clock came round to its start, 171 s here and 71.6 minutes on the
  board. A fix in the system (and the compiler), not the test: on the board
  the console, and anything else that waits, would have hung for 71.6
  minutes once an hour and a bit. The test image runs `delay_us` across its
  clock's wrap at boot (`usb_t41_test.py` checks the 52 clock reads it
  takes), and `pwrtest.sh` the GPT tick across its counter's wrap.

The console's echo filter (a PC line that echoes the device's
output back is muted) is in `drivers/tty/console.ad`; see section 9 for
why it exists.

Not over this line: `tools/hmflash.py` (the update needs the UART cable:
the flasher has a UART driver only), the boot messages (printed before a
host opened the port), `suspend` (USB interrupts do not wake it).

### 9p

A second CDC-ACM line whose bytes are `/dev/usb/9p`. `usb set ... 9p`
starts `exportfs /dev/usb/9p`, which serves the device's files on it with
its full message size (USB holds a sender off by itself). On the PC it is
the second ttyACM, or the one whose `/dev/serial/by-id/` name ends in
`-if02` (or whichever interface number `usb` shows):

```sh
tools/hm9p.py ls /dev                        # finds the 9P port itself (2026-12-11: docs/9p.md, "in one line")
tools/hm9p.py mount ~/hm                     # the device's tree as a directory of the PC (FUSE, no root)
tools/hm9p.py --tty /dev/ttyACM1 --raw ls /dev -- get /bin/hamsh hamsh -- put note.txt /tmp/note
tools/hm9p.py --tty /dev/ttyACM1 --raw --listen tcp:5640 &          # for Linux's own client:
sudo mount -t 9p -o trans=tcp,port=5640,version=9p2000,msize=8192,cache=none,access=any 127.0.0.1 /mnt/hm
```

`exportfs DIR` in a shell (no device named) serves that shell's namespace
on this line, when no other exportfs has it (`usb set -n serial 9p` offers
the line without starting one). `--raw`: the line carries nothing but 9P (no `exportfs` command typed, no
end marker). `--listen` relays whole messages and shows the Feather's
message size (1048) as 4096, which Linux insists on; the I/O unit in
`Ropen` keeps Linux's reads and writes short enough ([`9p.md`](9p.md) has
the same trick in `hmterm.py`). The other direction works too: `srv
/dev/usb/9p pc ; mount /srv/pc /n/pc` on the device and `tools/hm9pd.py` on
the PC (stop `exportfs` first: one program has the file).

When the PC opens or closes the port (DTR changes), the kernel ends the
read under way with EIO and drops what is left of the last packet, and
`exportfs` forgets the old client: the next byte starts a message.
ModemManager probes every new ttyACM with AT commands; `exportfs` takes
them for a broken message and starts afresh when the real client opens
the port. `tools/99-hamnix-micro.rules` stops ModemManager from looking
(installing it needs root).

### drive

USB mass storage, bulk-only transport, SCSI transparent command set.
`usbdisk` (user/progs/usbdisk.ad) speaks it on `/dev/usb/drive`:

* **`usbdisk`** alone exports a RAM disk in its own memory (`USBDISK_KB`,
  `boards/*/progs.ad`: 24 KiB on the Feather, so that its block stays
  within 32 KiB beside the shell), with a FAT12 file system made at start
  (label HAMNIX-RAM, a README.TXT). What the PC writes is kept while
  usbdisk runs (also across a change of the function list) and is gone
  when it ends. This is the Feather's drive: it has no card.
* **`usbdisk /dev/sd/data`** exports the microSD card (the Teensy 4.1's
  `/sd`), its size from `/dev/sd/ctl` ("sectors N").
* **`-r`**: read-only (MODE SENSE says write-protected, writes fail with
  DATA PROTECT).

**A file system is never used by the PC and the device at once.** Opening
`/dev/sd/data` exports the card (`fs/hvfs.ad`, `_sd_oc`): it is refused
(EBUSY) while a file on `/sd` is open; otherwise `/sd` is taken away from
the device (it answers "no FAT volume") until the file is closed, which
also happens when usbdisk ends or is killed, and then the volume is read
afresh (the PC may have changed or reformatted it). Reads and writes of
`/dev/sd/data` are refused while it is not exported (a shell redirection,
which does not open the file the usual way). `cat /dev/sd/ctl` says
`state exported`, `mounted at /sd` or `no FAT volume`. The kernel test
image checks all of it (`make test`, ktest "sd export").

**The Feather's flash chip is not exported this way**, and must not be:
its file system (norfs) is not FAT, and a PC that writes raw blocks to it
could ruin it. Its files go to a PC through `mtp` (or `9p`).

SCSI commands: TEST UNIT READY, REQUEST SENSE (fixed format), INQUIRY
(removable, "Hamnix RAM disk" or "block device"), MODE SENSE 6 and 10
(a header, the write-protect bit), PREVENT ALLOW MEDIUM REMOVAL, START
STOP UNIT, READ CAPACITY 10, READ FORMAT CAPACITIES, READ 10, WRITE 10,
VERIFY 10, SYNCHRONIZE CACHE 10; anything else fails with ILLEGAL REQUEST,
INVALID COMMAND OPERATION CODE (how a PC learns what a disk cannot do; the
ATA pass-through probes of udisks get this). An IN data stage the command
does not fill is padded with zeros and its residue reported in the CSW
(BOT 6.7.2), instead of stalling: the endpoint interface has no stall for
programs. An OUT data stage longer than a WRITE's blocks is read to its
end and dropped, its residue reported (2026-12-24; until then the rest
stayed unread and was taken for the next command block). GET_MAX_LUN (one unit) and the bulk-only reset are answered by
the kernel; the reset ends a transfer under way with EPIPE and usbdisk
waits for the next command.

### mtp

MTP 1.1 (PIMA 15740 with Microsoft's extension), `mtpd`
(user/progs/mtpd.ad) on `/dev/usb/mtp`: the PC sees the device's FILES,
at file level, while the device goes on using them (unlike `drive`).

* **`mtpd [-r] [DIR]`**: DIR is the one storage (default `/n/flash` if
  the flash has a file system, else `/tmp`), named after its last
  component ("flash", "tmp"); `-r` read-only (the storage says so, and
  sending or deleting is refused).
* Operations: GetDeviceInfo, OpenSession, CloseSession, GetStorageIDs,
  GetStorageInfo, GetObjectHandles (of a folder, of the root, or all),
  GetObjectInfo, GetObject, GetPartialObject, DeleteObject (a file, or an
  empty folder), SendObjectInfo + SendObject (files and folders),
  GetDevicePropDesc/Value (the friendly name), and the object properties a
  Windows host asks for (GetObjectPropsSupported, GetObjectPropDesc,
  GetObjectPropValue: storage, format, protection, size, file name, parent,
  unique id, name). A SendObject whose data the file system does not all
  take (the storage is full, or the file would be larger than a file there
  may be: `FileMax` in `/proc/meminfo` for `/tmp`) is answered Store_Full
  (0x200C), any other write error General_Error, and the partial file is
  removed: the PC reports the failure (until 2026-12-04 the rest was
  dropped, OK was sent and a cut file stayed: found on the real Teensy with
  a 1 MB file cut at 256 KB). The class requests (GET_DEVICE_STATUS, CANCEL, DEVICE
  RESET) are the kernel's; CANCEL and RESET end a transfer under way with
  EPIPE and mtpd waits for the next command.
* Objects: as many as the folders hold (since 2026-12-17; emulator only).
  Handle n is record n of an index, `/tmp/.mtpd.obj` (16 bytes a record:
  parent, size, where the name is in `/tmp/.mtpd.nam`, its length, a hash
  of it, flags), made as the PC lists folders: a folder's listing is read
  a piece at a time and its names matched with the index 64 at a time, in
  one pass over it each, by hash, then by name; names that have gone from
  the device are dropped. A handle is never given to another object while
  a session lasts (OpenSession starts the index again), so the PC may keep
  them. The index is in `/tmp` whatever the storage is (RAM; PSRAM on the
  Teensy: about 16 bytes and the name's for each file or folder listed,
  in pages of 4 KB, and two of the 128 entries `/tmp` has there), and
  `mtpd` leaves its two files out of what it shows; it removes them when
  the USB function goes. If `/tmp` has no room for a record the PC is not
  shown that file, said once on `mtpd`'s error output. Until then: a table
  of 96 files and folders and 1536 bytes of names in `mtpd`'s memory, and
  a folder with more was shown in part (said on the error output). Paths
  of 255 bytes (191 until then). A name sent by the PC (SendObjectInfo)
  is taken whole, up to the 254 characters an MTP string holds (since
  2026-12-17, emulator only; it was cut to 63); the file or folder is
  made right then, so a name longer than the file system takes (63 bytes
  on norfs, 255 in the RAM file system, hmfs and FAT) or a path of more
  than 255 bytes is refused with Invalid_Dataset (0xA806), said on
  `mtpd`'s error output, and nothing is made.
* Names outside ASCII (since 2026-12-17, emulator only; until then each
  such character became `_`): an MTP string is UTF-16, the system's
  names are UTF-8 (lib/utf8.ad converts both ways). The 254 of an MTP
  string are UTF-16 units (a character beyond U+FFFF, an emoji, is two:
  a surrogate pair), the system's 255 are bytes of UTF-8 (an accented
  letter is two, a CJK character three, an emoji four): 254 units can be
  762 bytes, and a name of more than 255 bytes is refused as one too
  long (Invalid_Dataset, said on the error output), never cut. Half a
  surrogate pair alone becomes U+FFFD; `/` and control characters `_`.
  To the PC: a byte of a name on the device that is not UTF-8 is U+FFFD;
  a name of more than 254 units (255 bytes of ASCII) is shown as its
  first 254, cut at a character. A file the PC sends is made and
  written write-only (2026-12-17; it was opened for reading and writing,
  which the card's FAT refuses: `mtp /sd` took no file from a PC). MTP
  onto the card is in `usb_fn_test.py` since then (emulator only; the
  USB system test had no card until 2026-12-17, now a FAT32 image at
  `/sd`, as the kit tests have): with `mtp /sd` a file the PC sends
  across six clusters, a name with accents, CJK and an emoji, one of
  200 characters, a folder named in CJK with a name of 214 bytes in it,
  read back whole and in part, the card then read on the PC (its
  long-name slots, mtools, `fsck.fat -n`: nothing), all deleted again;
  with mtpd opening files read-write as before, five of those checks
  fail. `mtpd`
  on the Teensy: 12.9 KB of code and 3.7 KB of static data (11.6 KB
  before UTF-16 was converted; 9.3 KB and 6.0 KB with the table).
* Events (since 2026-12-17, emulator only): ObjectAdded when a file the
  PC sent has its data in (a folder: when it is made), ObjectRemoved when
  the PC deleted one, or when a SendObject was refused and the object
  its SendObjectInfo made went again, and StoreFull when the storage
  had no room. So a PC's other windows and programs on the same device
  see the change. `mtpd` writes each event (16 bytes: an MTP event
  container with one parameter, the transaction of the operation) to
  `/dev/usb/mtpevent`; the kernel queues up to 4 and sends them on the
  function's interrupt endpoint as the host polls, each followed by an
  empty packet (it is a whole packet of 16, and libmtp reads events into
  24 bytes); a write never waits for the host: with 4 waiting (a host
  that reads no events) it fails with EAGAIN and that event is dropped.
  Not sent: events for what the device itself changes (a file made in
  the shell appears when the PC lists the folder again). Teensy: the kernel
  about 1 KB of code and 72 bytes of data, `mtpd` 0.4 KB of code. No
  thumbnails, no renames, no dates; free space is a fixed guess (1 MiB of
  2 MiB: the system has no statfs).

| PC | |
|--|--|
| Linux | libmtp-based tools: gvfs (the file manager; `gio mount -li` shows "Hamnix Micro", `gio mount mtp://Hamnix_Micro_Hamnix_Micro_<serial>/`, then `gio list`, `gio copy`, `gio mkdir`, `gio remove`, and `/run/user/<uid>/gvfs/mtp:host=.../`), `jmtpfs`, `mtp-detect` from mtp-tools. libmtp's udev rules recognise the device by its interface (class 6/1/1, string "MTP") and give the logged-in user access. Run on the real board with gvfs (section 9) |
| Windows | Explorer, as a portable device: Windows' MTP driver (WPD) binds to the class 6/1/1 interface. Not tried |
| macOS | no MTP of its own: OpenMTP, Android File Transfer or similar. Not tried |

### net and ecm

Ethernet between the PC and the device: CDC-NCM 1.0 (`net`) or CDC-ECM
(`ecm`), the device's end as `/net/ether0` (drivers/usb/net.ad), Plan 9's
ether device in small. **This is the interface for the TCP/IP stack**
(and SSH on top of it) that comes next:

| file | |
|--|--|
| `/net/ether0/data` | `read`: one frame per read (destination MAC, source MAC, type, payload: 14..1514 bytes, no FCS; a shorter buffer gets the frame's start), waits for one. `write`: one frame per write, 14..1514 bytes, returns when it is on its way to the host (the next write waits for the one before). While the link is down (no host, or the host has not selected the data interface's alternate setting 1) reads wait and written frames are dropped and counted, like Ethernet without carrier. With `net`/`ecm` not in the function list both fail with ENODEV ("no network function on the USB port"). Several programs may open it; each frame goes to one reader, so one reader at a time (netd's reader thread is that reader; it was the helper netrx until 2026-12-03) |
| `/net/ether0/addr` | this end's MAC address, 12 hex digits and a newline (`06df068b3e18`) |
| `/net/ether0/ctl` | read: `link up|down`, `ncm|ecm`, `addr`, `host` (the PC's MAC), `mtu 1514`, counters `in_frames`, `in_bytes`, `in_bad`, `out_frames`, `out_bytes`, `out_dropped`, `no_memory`. Nothing to write yet |

The files are `#c/net/ether0/*`, bound at `/net` in the boot namespace.

**Addresses.** Both ends get locally administered MACs made from the
chip's device id: the PC's interface `02:xx:xx:xx:xx:xx` (the descriptors'
iMACAddress; Linux names it `enx02xxxxxxxxxx`), the device `06:` and the
same five bytes. `netd` (user/progs/netd.ad; started by `usb set ... net`
unless `/etc/usb.conf` says `net none`) is the TCP/IP stack on this
interface: IPv4 (default 192.168.7.2/24, and a DHCP server that gives the
PC 192.168.7.1), TCP, UDP, ICMP, and the neighbour solicitations and ICMPv6
echo of the link-local address `fe80::` + EUI-64 of the MAC
(`fe80::4df:6ff:fe8b:3e18` for `06df068b3e18`), with ssh listening on port
22. [`net.md`](net.md) has all of it. (Until 2026-12-03 a placeholder,
`pingd`, answered ARP and ping only.)

**NCM, as done here.** Transfers are 16-bit NTBs of at most 2048 bytes
both ways (`GET_NTB_PARAMETERS`; Linux's minimum), and the device asks
for at most one datagram per NTB from the host. One 2048-byte buffer each
way is all the RAM it takes (kernel heap, while the link is up); a frame to
the host goes one per NTB (NTH16 + NDP16 + the frame at offset 28). While
a received NTB holds frames not yet read no new transfer is posted: the
host is NAKed, nothing is dropped here. The link comes up when the host
selects alternate setting 1; the device then sends
CONNECTION_SPEED_CHANGE (12 Mbit/s) and NETWORK_CONNECTION, without which
Linux keeps the carrier off. The optional requests are not offered
(`bmNetworkCapabilities` 0); the SETs a host sends anyway are accepted.
ECM: a transfer is a frame (usbnet may add one pad byte, which IP ignores).

| PC | |
|--|--|
| Linux | `cdc_ncm` (net), `cdc_ether` (ecm): `enx02...`, link up. Run on the real board with both (section 9). NetworkManager on this desktop leaves the new interface unconfigured, so it has no address and sends nothing: give it one (an IPv6 link-local is enough: `nmcli connection add save no type ethernet ifname enx02... ipv4.method disabled ipv6.method link-local` and `nmcli connection up`; or `sudo ip addr add 192.168.7.1/24 dev enx02...`) and `ping -6 fe80::4df:6ff:fe8b:3e18%enx02...` / `ping 192.168.7.2` |
| Windows | Windows 11 and recent Windows 10 ship Microsoft's NCM host driver (UsbNcm), which binds to the NCM interface; Windows 7, 8.1 and early 10 have no NCM driver: they need RNDIS, which this device does not offer (Microsoft's own, not a standard; left out on purpose), or a vendor NCM driver. Not tried |
| macOS | ECM is built in: use `ecm`. Recent macOS has NCM too. Not tried |

## 4. How the stack is built

```
 /dev/usb/ctl, /etc/usb.conf, usb, lib/usbmode.ad
                     |
 drivers/usb/usb.ad  the core: the function list, descriptors built from
                     templates, endpoint 0 and the standard requests, class
                     requests to the function that owns the interface,
                     transfer ends to the function that owns the endpoint
   |-- acm.ad        serial (the console's ring) and 9p (line coding, DTR)
   |-- raw.ad        9p, drive, mtp: the data files, MSC and MTP class requests
   |-- net.ad        net, ecm: NTBs and frames, /net/ether0
   |
 drivers/usb/dc.ad   the controller interface (section 7); a board swaps its
                     driver in under this name: soc/imxrt1062/usbdc.ad
                     (Teensy)
```

* **Descriptors** are templates per function with interface numbers from
  0 and logical endpoints (IN 1 data, IN 2 notifications, OUT 1 data);
  `_build` copies them into one RAM buffer, adds an interface association
  where needed and makes the numbers absolute (the interface fields, the
  CDC union and call-management descriptors, the endpoint addresses). The
  device descriptor is built beside it.
* **Programs speak the protocols** where a protocol is a program's job
  (Plan 9's way, as its USB stack has the host side's drivers in user
  space): mass storage and MTP are `usbdisk` and `mtpd` over data files;
  the kernel keeps only what must answer within a control transfer (the
  class requests). A read of a data file is one OUT transfer, a write one
  IN transfer, DMA'd straight to and from the program's buffer. Errors:
  EIO (the host reset or reconfigured; go on), EPIPE (the class's reset:
  start again with the next command), ENODEV (the function left the list:
  end), EBUSY at open (another program has it; the kernel's
  `devtree_set_oc` open/close hook, also used by `/dev/sd/data`).
* **No DMA from flash**: the nRF52840's EasyDMA reads RAM only, so the
  controller copies a packet whose data is in flash (a program's string
  constant) to a bounce buffer first. The RT1062's controller is a bus
  master that reaches flash and PSRAM; there the question is the data
  cache (section 8a).
* **Power**: as before, the controller is enabled when VBUS appears and
  disabled when it goes; the crystal is held while VBUS is there
  ([`power.md`](power.md)).

## 5. Cost

**Feather nRF52840** (retired 2026-12-05; the record of its build):

| | |
|--|--|
| kernel code | the USB stack is 16.4 KB (was 5.0 KB for the serial line alone); the image's kernel code grew by 5.5 KB only, because the FAT file system, which this board cannot use (no block device), is now a stub here (`fs/fat_none.ad`, `BOARD_SWAPS`): 4.6 KB left below the `/bin` window (section 10) |
| static RAM | 1.3 KB more `.bss` (the endpoint-0 and descriptor buffers, the console's 64+64+256 bytes, the controller's state and its bounce buffer), always |
| kernel heap | 4 KB (two NTB buffers) while a network link is up; nothing else |
| programs (overflow part) | `usb` 3.5 KB, `usbdisk` 4.3 KB, `mtpd` 8.6 KB of flash (and `pingd`, 3.2 KB, until netd replaced it: [`net.md`](net.md)); running: usbdisk 28 KB of RAM (its 24 KiB disk), mtpd 10 KB, pingd 4 KB, exportfs 10 KB |
| interrupts | POWER (0) and USBD (39), as before |

**Teensy 4.1** (2026-12-04, `-O2` as the rest of its kernel):

| | |
|--|--|
| kernel code | +30.0 KB (`hmicro.o` text 657,745 -> 687,736 bytes: the core, the class drivers and `soc/imxrt1062/usbdc.ad`; this board had the stand-in `dc.ad` before, so the core's code was mostly dropped by the linker); the image +41.5 KB with `usb`, `usbdisk` and `mtpd` in `/bin` (`PROGS_BOARD`). The flash has 7.9 MB |
| static RAM (DTCM) | +2.2 KB `.bss`: the core's buffers as on the Feather, the driver's per-queue state and 512 bytes of bounce buffers (64 per OUT endpoint). The kernel heap is what DTCM leaves, so it is that much smaller: 182,592 -> 180,304 bytes |
| kernel heap (DTCM) | 1.5 KB from `dc_start` on, for good: 16 queue heads and 16 transfer descriptors in one block aligned to 2 KB (the heap may keep the gap in front for others); 4 KB more (two NTB buffers) while a network link is up |
| interrupts | USB_OTG1 (113), priority 0x80 |
| CPU | an interrupt per transfer of up to 16 KB, not per packet (the controller moves the packets by DMA); OUT into a buffer of the program arena that does not start on a cache line costs an interrupt and a 64-byte copy per packet (section 8a) |

## 6. Tests

* The class tests, `tests/usb/usb_test.py` (the serial line: enumeration,
  the console, flow control, suspend, the port closed, the cable pulled, an
  echoing host, the host tool and 9P on it), `tests/usb/usb_fn_test.py`
  (`usb set serial drive mtp net`: mass storage, MTP, NCM with netd, 9P on
  a second line, `usb boot`, MTP onto the card, back to `serial`) and `tests/usb/net_test.py`
  (netd over CDC-NCM), were written for the Feather in Renode against this
  tree's C# model of the nRF52840's controller and its host; since the
  Feather was retired (2026-12-05; the model and the Renode steps are in
  the tag `feather-legacy`) they run against the Teensy's driver only
  (below).
* `make test` (kernel tests in QEMU): the card's export through
  `/dev/sd/data` (refused with a file open; raw sectors while open, `/sd`
  not used; read afresh after).

**Teensy 4.1** (`make test-teensy`; emulator only):

* Step `regs`: every register, bit and interrupt of
  `soc/imxrt1062/usbdc.ad` against NXP's MIMXRT1062.h (the USB, USBPHY,
  PMU, OCOTP and CCM_ANALOG blocks; `devheader.py` now reads the header's
  anonymous unions, as DEVICEADDR/ENDPTLISTADDR are), the vector table's
  `board_usb1_handler` at USB_OTG1_IRQn (113).
* Step `usbdc` (`tests/imxrt/usbdctest.sh`, 52 checks): the driver,
  compiled unchanged, against the register model of the RT1062's USB1
  controller and PHY (`tests/imxrt/models/usb_model.ad`) and the M7's
  cache registers; the core replaced by a recorder of its callbacks, the
  test playing core and host. The start-up from a PLL3 that is off and
  from a controller a bootloader left running (the 25 ms pause), the
  PMU, clock gate, PHY, USBMODE, queue heads, PFSC, interrupts; attach,
  bus reset at full speed though the host offers high speed; SETUP through
  the tripwire, endpoint 0's data and status stages both ways, a request's
  empty packet, SET_ADDRESS after its status stage, a stall and the next
  SETUP clearing it; endpoint types (the unused halves bulk); OUT straight
  into cached memory on cache lines (cleaned and invalidated before,
  invalidated after), through the bounce buffer off a line, a packet
  longer than what is left cut, a short packet, NAK while nothing is
  posted; IN of 40000 bytes as three dTDs, each cleaned, the empty
  packet's own dTD with and without zlp, a transfer of nothing, the
  toggles; stall and clear both ways (DATA0 after), abort, a bus reset with
  a transfer posted, suspend, resume, VBUS gone and back; no rule of the
  model broken.
* Step `usbsys` (`tests/imxrt/usbsys.sh`): the Teensy's system image in
  QEMU (its memory, kernel, programs and USB driver, as `kitsys.sh` builds
  it) against the same model, whose bus is QEMU's second UART to a USB host
  written in Python (`tests/imxrt/usbsys_renode.py`). That host answers
  Renode's monitor commands and logs like the retired Feather's C# host,
  so **`tests/usb/usb_test.py`, `usb_fn_test.py` and `net_test.py` run**
  (`RENODE` points at the stand-in; `usb_fn_test.py` learned that the
  Teensy's RAM disk is 64 KiB). It also keeps the data toggles both ways,
  offers high speed at every reset, and the model checks the cache's
  maintenance on the program arena (the window that is OCRAM on the
  Teensy) for every transfer that uses it. Then
  `tests/imxrt/usb_t41_test.py`: full speed forced, the serial number from
  OCOTP, mass storage on 64 KiB transfers (four 16 KiB dTDs) both ways, a
  halt set and cleared by the host in a transfer, a bus reset and a pulled
  cable in the middle of 64 KiB transfers (usbdisk goes on), NCM's empty
  packet after an NTB of whole packets, no wrong toggle, no broken rule.
* What these cannot show: that the chip agrees with my reading of NXP's
  manual (the model and the driver were written from the same reading),
  anything electrical (the PHY's calibration, the signal at high or full
  speed, VBUS detection thresholds), timing (the model's host takes a
  frame's worth of packets a millisecond; host-to-device bytes cross
  QEMU's one-byte UART, about 4 KB/s, so throughput measured there says
  nothing about the chip: device-to-host ran at 254 KB/s, the host's
  pace), and Windows or macOS hosts.

## 7. The controller interface, and the Teensy 4.1

`drivers/usb/dc.ad` defines it (and is a do-nothing stand-in for boards
without a controller). A board swaps its driver in under that name in
`board.mk`:

```make
BOARD_SWAPS += drivers/usb/dc.ad=soc/imxrt1062/usbdc.ad
```

so the core calls the chip's code directly. The interface is at the level
of **transfers**, as a ChipIdea/EHCI-style controller works (queue heads,
transfer descriptors); a packet-at-a-time controller (the retired Feather's nRF52840) cuts
transfers into packets itself.

| the core calls | |
|--|--|
| `dc_start()` | once: controller off, supply events armed; later `usb_ev_power(1)` |
| `dc_attach(on)` | D+ pull-up on/off (after `usb_ev_power(1)`) |
| `dc_ep0_in(buf, len, zlp)` | control data stage to the host, any length; the controller does the status stage after the last packet |
| `dc_ep0_out(buf, len)` | control data stage from the host (len <= 64), then `usb_ev_ep0_out_done()`; the core answers with `dc_ep0_status()` or `dc_ep0_stall()` |
| `dc_ep0_status()`, `dc_ep0_stall()` | end / refuse a request |
| `dc_set_address(a)` | at SET_ADDRESS (ChipIdea: write DEVICEADDR with USBADRA so it takes effect after the status stage; nRF: nothing) |
| `dc_ep_config(ep, type, maxpkt)` | enable (2 bulk, 3 interrupt) or disable (0); toggle DATA0, not halted, nothing queued |
| `dc_ep_in(ep, buf, len, zlp)` | IN transfer (len 0: one empty packet; zlp: an empty packet after a full last one); `usb_ev_in_done(ep)` |
| `dc_ep_out(ep, buf, max)` | OUT transfer, ends at a short packet or max bytes; `usb_ev_out_done(ep, n)`; the host is NAKed until one is posted |
| `dc_ep_abort(ep)` | forget a transfer, no done call, buf free on return |
| `dc_ep_stall(ep, on)` | halt / clear (toggle DATA0) |
| `dc_poll()`, `dc_delay_us(us)` | handle events with interrupts off (a writer that waits); a busy wait |
| `dc_frame()` | the host's frame number, 11 bits, from its start-of-frame packets (nRF: FRAMECNTR; RT1062: FRINDEX[13:3]): the clock a writer waiting for the host counts in |
| `dc_devid(i)` | the chip's unique id for the serial number (nRF: FICR DEVICEID; RT1062: OCOTP CFG1/CFG0), the word holding hex digit i of 16 |

| the controller calls (interrupts masked) | |
|--|--|
| `usb_ev_power(on)` | VBUS and controller ready / gone (transfers forgotten) |
| `usb_ev_reset()` | bus reset (transfers forgotten, endpoints but 0 disabled) |
| `usb_ev_suspend(on)` | bus idle / resumed |
| `usb_ev_setup(p)` | a SETUP packet, 8 bytes |
| `usb_ev_ep0_out_done()`, `usb_ev_in_done(ep)`, `usb_ev_out_done(ep, n)` | ends |

Plus `dc_ready_fail`, `dc_dma_wait` (counters for `/dev/usb/stats`) and
`DC_EP_MAX` (endpoints per direction).

The programs (`usb`, `usbdisk`, `mtpd`, and netd's) are built for a board
with a controller driver: `PROGS_BOARD` in its `board.mk` (the Feather's
and, since 2026-12-04, the Teensy's).

**The i.MX RT1062 (Teensy 4.1)** has its driver since 2026-12-04:
`soc/imxrt1062/usbdc.ad`, swapped in by `boards/teensy41/board.mk`
(`BOARD_SWAPS += drivers/usb/dc.ad=soc/imxrt1062/usbdc.ad`); section 8a
says how it works. The board wires the console's second line, the
interrupt (USB_OTG1, 113) and `usb_init` as the Feather does
(`boards/teensy41/board.ad`); `usb`, `usbdisk` and `mtpd` are in its
`/bin`. Two decisions:

* **Full speed, forced** (`PORTSC1.PFSC`; `USBDC_FULL_SPEED` in the
  driver). The controller and the PHY are high-speed parts and
  Teensyduino runs this port at 480 Mbit/s, so high speed is what the
  board is built for. But the core's descriptors are full-speed ones
  (bulk endpoints of 64 bytes, interrupt intervals in milliseconds, a
  stalled device qualifier), and so are the class drivers and programs
  that run on both boards: the console's and the 9p line's receive
  buffers are one 64-byte packet, usbdisk pads a data stage only when it
  ended on a 64-byte packet, mtpd ends a container of whole 64-byte
  packets with an empty one. At high speed (512-byte packets) each of
  those is wrong in a way that loses or corrupts data, and every one of
  them is shared with the Feather, whose verified behaviour would have to
  be tested again on the board. Full speed changes none of it and gives
  about 1 MB/s, which the console, 9P, MTP, ssh and NCM networking do not
  notice; only `drive` (the card as a disk) is slow, 100 MB in about two
  minutes. **High speed is therefore not a cheap option** and is not
  offered as one; the driver itself is ready for it (packet sizes come
  from `dc_ep_config`, transfers are cut into 16 KB dTDs, the speed is
  read after each reset into `dc_speed`). What it takes: the descriptors
  built per speed after the reset (512-byte bulk packets, interrupt
  `bInterval` as 2^(n-1) microframes), the device qualifier and the
  other-speed configuration answered (the core stalls them now), the
  packet-sized buffers in acm.ad and raw.ad sized for 512, usbdisk's
  padding rule and mtpd's empty-packet rule told the packet size (a
  `maxpacket` line in `/dev/usb/ctl`), NCM's connection speed 480 Mbit/s
  and larger NTBs, the bounce buffers 512 bytes, then
  `USBDC_FULL_SPEED = 0`, and the Feather's functions on its board again.
* **The Teensy loader keeps working.** The Teensy's USB socket is also
  its programming port: pressing the program button makes PJRC's
  bootloader chip (an MKL02 on the board) take the RT1062 over through its
  debug connection (JTAG, as PJRC describes the board) and reset it into PJRC's bootloader, which then
  enumerates on this same socket. That does not depend on anything the
  firmware does with USB, and this system never touches the JTAG pads
  (GPIO_AD_B0_06..11). The driver resets whatever the bootloader left of
  the controller at start and keeps the pull-up off 25 ms then, as PJRC's
  own start-up does, so a PC sees the bootloader's device go before ours
  comes. Not done: PJRC's soft reboot request (Teensyduino's firmware
  goes to the bootloader, `bkpt #251`, when a host sets 134 baud on its
  serial port; Teensy Loader sends that to PJRC's own IDs only). A
  `stty -F /dev/ttyACM0 134` therefore does nothing here; press the
  button. Adding it is a few lines in acm.ad's SET_LINE_CODING (an
  equivalent hook for the Feather's 1200-baud UF2 convention would sit in
  the same place) if it is wanted.

## 8. The nRF52840 driver (retired)

The Feather's controller driver (`soc/nrf52/usbd.ad`: one 64-byte EasyDMA
transfer at a time, endpoint 0 through EP0SETUP/EP0DATADONE, Nordic's
errata 171, 187 and 199 worked around) is in the tag `feather-legacy`,
with its description in this file there. It is the example of a
packet-at-a-time controller under the transfer-level interface of
section 7.

## 8a. How the RT1062 driver works

`soc/imxrt1062/usbdc.ad`; written from NXP's i.MX RT1060 reference manual
(rev. 3: 42.5.5 the device data structures, 42.5.6 the device operational
model, the register chapters; 43 USBPHY; 14 PLL_USB1; 16.6.2 PMU_REG_3P0)
and USB 2.0, with register values and the start-up's order read in PJRC's
Teensy 4 core as facts ([`PROVENANCE.md`](PROVENANCE.md)).

* **Start** (`dc_start`, once): the USBOH3 clock gate and OCOTP's; PLL3
  (the USB PLL, which the boot ROM leaves running and other clock roots
  use) finished step by step as PJRC's `usb_pll_start` does: enabled,
  powered, locked, not bypassed, its USB clocks on; never powered down,
  and a PLL3 in its 528 MHz mode is left alone and counted
  (`ready_timeouts` in `/dev/usb/stats`). The 3.0 V regulator that powers
  the PHY from VBUS (PMU_REG_3P0: 3.000 V, brown-out offset 6, linear
  regulator on: PJRC's value). The PHY and the controller reset
  (USBPHY_CTRL.SFTRST, USBCMD.RST), 25 ms with the pull-up off if a
  bootloader had the controller running; the PHY's clock gate off and all
  of it powered (PWD = 0); USBMODE device mode with setup lockout off;
  BURSTSIZE 0x0404 (PJRC's); USBCMD 0 (interrupt threshold 0, not
  running); PORTSC1.PFSC (full speed); OTGSC's B-session-valid interrupt;
  USBINTR: transfers, errors, port change, reset, suspend, system error.
  If VBUS is there, `usb_ev_power(1)`, and the core turns the pull-up on
  (USBCMD.RS).
* **Memory.** 16 queue heads (dQH, 64 bytes each, two per endpoint, the
  list 2 KB aligned at ENDPOINTLISTADDR) and 16 transfer descriptors
  (dTD, 32 bytes, one per endpoint and direction) in one kernel-heap block:
  DTCM, which the M7 never caches and the controller's DMA reaches (PJRC's
  queue heads are in DTCM too).
* **Transfers.** One dTD per endpoint and direction at a time, primed on
  an empty queue (42.5.6.6.3, case 1: the dQH's next pointer, its status
  cleared, ENDPTPRIME), interrupt on complete, reported by ENDPTCOMPLETE;
  the bytes moved are the dTD's total minus what is left in its token. A
  transfer of the interface (raw.ad's reads and writes go up to 1 MB) is
  cut into dTDs of at most 16 KB (the most five page pointers reach from
  any offset), each but the last a whole number of packets, re-primed
  from the completion: the host sees one transfer. The queue heads say
  ZLT = 1 (no automatic empty packet); the interface's `zlp` is a dTD of
  its own after a full last packet.
* **OUT always asks for whole packets.** The controller treats a packet
  longer than what is left of the dTD as an error (42.5.6.4.1: a "long
  packet": data buffer error, the endpoint flushed), while the interface
  promises that such a packet is cut. So the rest of a transfer shorter
  than a packet goes through a packet-sized bounce buffer (64 bytes per
  OUT endpoint, in DTCM) and only the bytes wanted are copied out.
* **The data cache.** It is on, and OCRAM (the program arena), PSRAM and
  flash are write-back (`soc/imxrt1062/dmamap.ad` says which memory is
  cached). Programs' buffers are there; the kernel's (the console's
  packets, NTBs, endpoint 0's) are in DTCM and need nothing. Before an IN
  dTD is primed its lines are cleaned (`dcache_clean_dma`: DCCMVAC). An
  OUT dTD straight into cached memory needs its buffer to start and end
  on cache lines (32 bytes): its lines are cleaned and invalidated before
  (`dcache_flush_dma`, DCCIMVAC: nothing dirty can be written back over
  the DMA's data later) and invalidated after (`dcache_inval_dma`,
  DCIMVAC: a line the core fetched meanwhile holds old bytes). An OUT
  buffer in cached memory that is not on a cache line goes through the
  bounce buffer a packet at a time, so no line is ever shared between the
  DMA and other data of the program (another thread of it may be writing
  next to the buffer). usbdisk's and mtpd's buffers are not on cache
  lines (Adder aligns globals to 8): their OUT data is copied, one
  interrupt per 64-byte packet, which full speed allows easily.
* **Endpoint 0.** SETUP from the RX queue head's setup buffer with the
  tripwire (42.5.6.4.2.1: ENDPTSETUPSTAT acknowledged, USBCMD.SUTW set,
  the 8 bytes copied, SUTW read back; again if a new SETUP came); then
  both directions flushed (a new SETUP ends whatever endpoint 0 did). A
  data stage to the host is followed by the status dTD from the host,
  primed when the data is taken; data from the host by the core's
  `dc_ep0_status()`, an empty dTD to the host. SET_ADDRESS writes
  DEVICEADDR with USBADRA (the controller takes the address after the
  status stage) and primes that stage itself. A stall sets both
  directions' stall bits in one write (written again until it sticks or a
  SETUP came: the bit can read back clear for a few clocks after a SETUP);
  the next SETUP clears it.
* **Other endpoints.** `dc_ep_config` sets the queue head (packet size,
  ZLT) and ENDPTCTRLn (type, enable, data toggle reset); an unused half of
  an endpoint gets the bulk type, never the reset value's control.
  `dc_ep_stall(ep, 0)` clears the stall bit and resets the toggle in one
  write. `dc_ep_abort` flushes (ENDPTFLUSH until ENDPTSTAT lets go, again
  if a packet was in progress: `dma_waits` in `/dev/usb/stats`).
* **Events.** `dc_poll` (the interrupt handler, or a writer waiting with
  interrupts off): OTGSC's BSVIS (VBUS came or went: `usb_ev_power`; when
  it goes, the pull-up off and every transfer forgotten), USBSTS cleared
  as read; a bus reset (URI: setup flags cleared, every prime flushed,
  endpoints 1..7 disabled, `usb_ev_reset`); a port change (the speed into
  `dc_speed`; the end of a suspend: `usb_ev_suspend(0)`); suspend (SLI:
  `usb_ev_suspend(1)`); then SETUPs first and completions after
  (42.5.6.7). A USB error interrupt (a dTD that ended in error) is handled
  as a completion of every busy queue, the bytes moved counted.
* **Speed**: full, forced (section 7). **Suspend** is reported to the
  core, nothing else (PORTSC1.PHCD, the PHY's low-power clock gate, is not
  used). **Clock levels**: the controller's bus clock follows the core's
  level (the governor goes down to 24 MHz); 12 Mbit/s needs far less, but
  this has not been seen on a board (checklist below).

**For the first real Teensy USB test** (the order to try; each line says
what it rests on now: only the model):

| # | What | How to see it |
|--|--|--|
| 1 | Boot with the USB cable in: `usb: VBUS is there: the console is also a USB serial port (CDC-ACM, 1209:0001, full speed)` in the boot report | the UART console (Serial1) as before; if it says `no VBUS`, OTGSC.BSV did not see VBUS (the PHY's VBUS comparators; `cat /dev/usb/ctl` says `state off (no VBUS)`) |
| 2 | Enumeration | on the PC: `dmesg -w` shows `new full-speed USB device`, `idVendor=1209, idProduct=0001`, `Product: Hamnix Micro console`, `cdc_acm ... ttyACM0`; `lsusb -v -d 1209:0001` as in section 9. If nothing appears: `cat /dev/usb/stats` (bus_resets 0: the host never saw the pull-up: PHY power, PLL3's USB clocks, PMU_REG_3P0); `ready_timeouts` > 0: PLL3 did not lock or the controller's reset did not end |
| 3 | The serial number | `ls /dev/serial/by-id/`: `usb-Hamnix_Micro_Hamnix_Micro_console_<16 hex digits>-if00`, the same after every reset (OCOTP CFG1/CFG0; the OCOTP clock gate) |
| 4 | The console on `/dev/ttyACM0` | `picocom /dev/ttyACM0` (no baud rate needed), Enter: `hamsh$`; `seq 1 2000` arrives whole; paste a block of 40 lines: all run (flow control by NAK) |
| 5 | The Teensy loader still works | with the system running and the USB console open, press the program button: Teensy Loader sees the bootloader and can program; `teensy_loader_cli --mcu=TEENSY41 -w build/teensy41/hmicro.hex` then the button. Try it also while `usb set serial drive mtp net` is active and while a transfer runs |
| 6 | The data cache with DMA | `usb set serial drive` (usbdisk's RAM disk) and `usb set -n serial drive ; usbdisk /dev/sd/data`: copy a file of a few MB to and from the PC and compare (`cmp`); MTP (`usb set serial mtp`, `gio copy` both ways, `cmp`). A wrong byte here points at cache maintenance (`T41_DCACHE` off in `board.ad` is the quick cross-check) |
| 7 | DMA from flash and PSRAM | `usb set -n serial 9p` (no exportfs), `cat /dev/ttyACM1` on the PC, then on the device `hello > /dev/usb/9p`: hello runs in place from flash and its greeting is a constant there, so the controller reads flash. For PSRAM: a build with `EXTMEM_exportfs := 1` (boards/teensy41/board.mk) puts exportfs's buffers there; `usb set serial 9p` and `hm9p.py --tty /dev/ttyACM1 --raw put`/`get` of a few MB, `cmp`. That the RT1062's DMA masters reach FlexSPI and FlexSPI2 is the manual's bus structure; not seen |
| 8 | Networking | `usb set serial net`; on the PC `ip link` shows `enx02...`; give it an address (section 3); `ping 192.168.7.2`, `ssh` to it ([`net.md`](net.md)) |
| 9 | Suspend, the cable, a hub | suspend the PC and wake it (`/dev/usb/stats` suspends; the console works after); pull and plug the cable (`attaches` counts up); through a USB hub |
| 10 | Clock levels | with the governor moving the core between 600 and 24 MHz (`cat /proc/power`), the console and a `drive` copy keep working; if not, the USB controller needs a higher bus clock while configured (a floor for the governor) |
| 11 | Throughput | `dd`-like copies over `drive` and 9P: at full speed expect up to about 1 MB/s; the model cannot say anything about it |

## 9. On the real Feather (a record; the board is retired)

### 2026-12-04: after the Teensy's driver

The Teensy work changed shared code (the serial number now comes from the
controller driver, `dc_devid`; usbdisk drops a command whose transfer the
host lost), so the Feather got its build of that branch with
`tools/hmflash.py` (base and overflow part, on trial and confirmed) and
the checks again with the PC's own tools: `serial` as before (`lsusb`:
class 2, `bcdDevice 1.00`, "Hamnix Micro console", serial
`B6DF068B3E18A405`, the same as before); `usb set -n serial drive mtp net`
with `usbdisk -r`, `mtpd -r /n/flash` and `netd` (class 239/2/1,
`bcdDevice 2.3a`, `wTotalLength 0x00d5`, the six interfaces; `sdb 24K RO`
mounted by the desktop and `README.TXT` read; gvfs's MTP volume
`mtp://Hamnix_Micro_Hamnix_Micro_B6DF068B3E18A405/`;
`enx02df068b3e18 UP LOWER_UP`); usbdisk read-write: a 6000-byte random
file and a text file written from the PC, identical after a
re-enumeration; `usb set serial 9p`: `hm9p.py --raw` listed `/dev/usb`,
read `/proc/version`, and `get /bin/hamsh` (145,052 bytes) compared
identical; `usb set serial` again, the board left so.

### 2026-12-02: every function

The image of this work (the branch `usb`, installed with `tools/hmflash.py`
over the UART cable, on trial and confirmed), the Feather's USB socket on
this Linux PC (xhci, behind hubs), the UART cable in for commands. The
PC's own tools only, as the user who is logged in (no root).

**`serial` (the default)**: `lsusb -v` shows `bDeviceClass 2`,
`bcdDevice 1.00`, `iProduct "Hamnix Micro console"`, `wTotalLength
0x0043`, 2 interfaces, serial `B6DF068B3E18A405`; `cdc_acm` gives
`/dev/ttyACM0`; the shell on it answers; `/dev/usb/ctl` says
`functions serial`, `configured`, `port open`.

**`usb set -n serial drive mtp net`** (then `usbdisk -r &`, `mtpd -r
/n/flash &`, `pingd &`): a new device; `lsusb -v`: class 239/2/1
(interface association), `bcdDevice 2.3a`, `iProduct "Hamnix Micro"`,
`wTotalLength 0x00d5`, 6 interfaces, two IADs, the classes and endpoints of
section 2. The drivers bound: `cdc_acm` (1.0, 1.1), `usb-storage` (1.2),
none on the MTP interface (libmtp's udev rules: `ID_MTP_DEVICE=1`,
`uaccess`), `cdc_ncm` (1.4, 1.5) as `enx02df068b3e18`, UP, LOWER_UP. The
console on `/dev/ttyACM0` works in the composite device.

**drive**: `sdb 24K RM 1 RO 1 HAMNIX-RAM`, mounted read-only at
`/media/HAMNIX-RAM` by this desktop's automounter (udisks);
`README.TXT` reads as made. Then usbdisk read-write and a new list (`usb
set -n serial drive`): `sdc ... RO 0`, mounted read-write; a 6000-byte
random file and a text file written from the PC, synced; after one more
re-enumeration (`usb set -n serial drive net`: the PC reads the disk
afresh as `sdd`) the file compares identical and the text is there: the
writes reached the device's RAM.

**mtp** (`mtpd -r /n/flash`): gvfs's MTP volume monitor shows "Hamnix
Micro" (`gio mount -li`, `activation_root=mtp://Hamnix_Micro_Hamnix_Micro_B6DF068B3E18A405/`);
`gio mount` and `gio list` show the storage `flash` and in it `hello`,
`home`, `etc`; `gio cat` reads `hello` and `etc/hamsh.rc`, and the same
files read through `/run/user/1000/gvfs/mtp:host=...`; `gio copy` to it
is refused ("Could not send object info": read-only) and `/n/flash` is
unchanged. Then `mtpd /tmp` (writes only to RAM): `gio copy` of an
8893-byte file off the device compares identical; a 9000-byte random file
copied to it is on the device (`wc`: 9000) and comes back identical; `gio
mkdir` makes a folder there; `gio remove` deletes both. (The first image
named the storage by its path, "/n/flash", and gvfs could not open a
folder whose name has slashes: the name is now the last component.)

**net**: the interface had no address (NetworkManager here leaves it
unconfigured); with a temporary, unsaved NetworkManager connection
(`ipv6.method link-local`, later also `ipv4 192.168.7.1/24`, deleted
afterwards): `ping -6 fe80::4df:6ff:fe8b:3e18%enx02df068b3e18`: 4 of 4,
0.9 to 1.6 ms; with 1400 bytes of payload (NTBs of 23 packets) 5 of 5,
8 ms; 20 pings of 1000 bytes 5 a second, 20 of 20; the PC's neighbour
table has `06:df:06:8b:3e:18 REACHABLE`; `ping 192.168.7.2` (ARP and
ICMP): 4 of 4. `/net/ether0/ctl`: `link up, ncm`, 52 frames in, 35 out,
`in_bad 0`.

**ecm** (`usb set serial ecm`): `cdc_ether` binds, the same interface name,
`ping -6 -s 1200`: 4 of 4, 7 ms.

**9p** (`usb set serial 9p`): a second ttyACM (`...-if02 -> ttyACM1`),
exportfs started; `hm9p.py --tty /dev/ttyACM1 --raw ls /dev/usb -- cat
/proc/version -- stat /bin/hamsh` answers; a 20,000-byte file put to
`/tmp` and got back, and `/bin/hamsh` (172,204 bytes) got, all identical,
in 0.67 s for the whole run.

Then `usb set serial`: the device of before.

Not tried on the board: Windows and macOS hosts; `jmtpfs` and mtp-tools
(not installed here); Linux's kernel 9P client (`mount -t 9p` needs root);
a card export (the Feather has no card); suspend and resume of the PC with
the functions; the cable pulled while a program is in a transfer; a long
session; throughput measurements other than the 9P run.

### 2026-11-29: the serial line

The serial line's first run (commit `43b860f`): enumerated at the first
try, the shell on `/dev/ttyACM0`, `hmterm.py` over it (166,116 bytes in
under 1.6 s, 16.9 s over the UART), Linux's 9P client through `hmterm.py
--9p`. Seen on that first attach: a test script had opened
`/dev/ttyACM0` without raw mode, and a Linux terminal line in its default
mode **echoes back everything the device prints**: the shell read its own
prompt and banner as commands. The console's echo filter
(`drivers/tty/console.ad`, "the echo of the other end"; `/proc/console`
counts it, `/dev/usb/ctl` shows a muted line, `echo echofilter off >
/dev/consctl` turns it off, [`handbook.md`](handbook.md) section 12)
mutes a line whose host echoes until its host opens the port afresh;
`tests/shell/fuzz_console.py` and `tests/usb/usb_test.py` play such a
host. Open the port in raw mode (`picocom`, `hmterm.py`, `stty -F
/dev/ttyACM0 raw -echo`). ModemManager opens every new ttyACM and sends
its probes; `tools/99-hamnix-micro.rules` makes it leave `1209:0001`
alone (nothing installs it).

## 10. Not done, and why

* **The Teensy 4.1 on real hardware**: its driver exists (section 8a)
  and has met only a register model; the checklist at the end of 8a is
  for the first run.
* **High speed**: full speed only (the nRF52840 has nothing else; the
  Teensy is forced to it until the core's work in section 7 is done).
* **PJRC's soft reboot request** (134 baud) on the Teensy: not answered;
  the program button works (section 7).
* **RNDIS** for old Windows: not offered (a Microsoft protocol, not a USB
  class standard; NCM covers Windows 10/11, ECM macOS and Linux).
* **MS OS descriptors** (the 0xEE string, BOS/MS OS 2.0 compatible ids):
  none. Windows binds MTP and NCM by class; if a Windows version needs a
  compatible id for NCM in a composite device, that is where to add it.
* **MTP events for the device's own changes, renames, dates,
  thumbnails**; free space is a guess.
* **A stall for programs**: usbdisk pads instead (allowed by BOT).
* **Kernel room**: the Feather's kernel code must stay below the `/bin`
  window at 0x60000 (an MPU sub-region boundary); 4.6 KB are left. The
  TCP/IP stack and SSH are therefore programs in the overflow part, a file
  server in user space as Plan 9 has it ([`net.md`](net.md)); the kernel
  did not grow.
* **IDs** of the product's own (section 2).
