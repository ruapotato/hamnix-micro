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

**State: the Feather nRF52840 only, run on the real board on 2026-12-02
for every function** (section 9 has what was typed and what the PC said),
and emulator-tested in Renode (`make test-nrf52`, steps `renode_usb` and
`renode_usbfn`). The Teensy 4.1 has no controller driver yet; the
interface it needs is section 7.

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
`/net/ether0`). The nRF52840 has 7 IN and 7 OUT endpoints besides 0:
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
| speed | full speed (12 Mbit/s), bus powered, 100 mA declared |
| IDs | vendor `0x1209`, product `0x0001`: pid.codes' test pair (below) |
| device class | one CDC function alone (`serial`, `9p`, `net`, `ecm`): 2 (CDC); `drive` or `mtp` alone: 0; several: 0xEF/2/1 (interface association) |
| bcdDevice | 1.00 for `serial` alone; otherwise 2.xx with xx a bit per function (bit 1 serial, 2 9p, 3 drive, 4 mtp, 5 net, 6 ecm), so that a host that remembers drivers by hardware id (Windows) tells the lists apart |
| strings | 1 "Hamnix Micro", 2 "Hamnix Micro console" (`serial` alone) or "Hamnix Micro", 3 the serial number (16 hex digits), 5 "Hamnix Micro 9P" (the `9p` line's interface), 6 "MTP" (the `mtp` interface: what libmtp's probe looks for), 7 the host's MAC address (12 hex digits, CDC's iMACAddress) |
| interfaces and endpoints | in the order of the list, from 0 and 1; a two-interface function of a composite device has an interface association descriptor in front |

| function | interfaces | endpoints |
|--|--|--|
| serial, 9p | CDC communications (ACM: line coding, control line state), CDC data | interrupt IN 8 bytes (never used), bulk OUT and IN 64 |
| drive | mass storage, SCSI, bulk-only | bulk IN and OUT 64 |
| mtp | still image, PIMA 15740 (6/1/1), string "MTP" | bulk IN and OUT 64, interrupt IN 16 (events: none sent) |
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

## 3. The functions

### serial

The console's second line (drivers/usb/acm.ad), as before: plain output
goes to both lines, what is typed on either is input; `tools/hmterm.py
--tty /dev/ttyACM0` shares it with 9P and file transfer
([`9p.md`](9p.md)). A packet from the host is fetched only while the
console's input ring has room (otherwise the host is NAKed: USB's flow
control, no byte lost); output goes through a 256-byte ring, is dropped
while no program has the port open (DTR) or the host has taken nothing for
20 ms. The console's echo filter (a PC line that echoes the device's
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
tools/hm9p.py --tty /dev/ttyACM1 --raw ls /dev -- get /bin/hamsh hamsh -- put note.txt /tmp/note
tools/hm9p.py --tty /dev/ttyACM1 --raw --listen tcp:5640 &          # for Linux's own client:
sudo mount -t 9p -o trans=tcp,port=5640,version=9p2000,msize=8192,cache=none,access=any 127.0.0.1 /mnt/hm
```

`--raw`: the line carries nothing but 9P (no `exportfs` command typed, no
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
programs. GET_MAX_LUN (one unit) and the bulk-only reset are answered by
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
  unique id, name). The class requests (GET_DEVICE_STATUS, CANCEL, DEVICE
  RESET) are the kernel's; CANCEL and RESET end a transfer under way with
  EPIPE and mtpd waits for the next command.
* Objects: a table of 96 files and folders (handle = entry), made as the
  PC lists folders, dropped when they have gone from the device; names up
  to 63 ASCII characters (others become `_`). No events (a file the
  device makes appears when the PC lists the folder again), no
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
                     driver in under this name: soc/nrf52/usbd.ad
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
  constant) to a bounce buffer first.
* **Power**: as before, the controller is enabled when VBUS appears and
  disabled when it goes; the crystal is held while VBUS is there
  ([`power.md`](power.md)).

## 5. Cost (Feather nRF52840)

| | |
|--|--|
| kernel code | the USB stack is 16.4 KB (was 5.0 KB for the serial line alone); the image's kernel code grew by 5.5 KB only, because the FAT file system, which this board cannot use (no block device), is now a stub here (`fs/fat_none.ad`, `BOARD_SWAPS`): 4.6 KB left below the `/bin` window (section 10) |
| static RAM | 1.3 KB more `.bss` (the endpoint-0 and descriptor buffers, the console's 64+64+256 bytes, the controller's state and its bounce buffer), always |
| kernel heap | 4 KB (two NTB buffers) while a network link is up; nothing else |
| programs (overflow part) | `usb` 3.5 KB, `usbdisk` 4.3 KB, `mtpd` 8.6 KB of flash (and `pingd`, 3.2 KB, until netd replaced it: [`net.md`](net.md)); running: usbdisk 28 KB of RAM (its 24 KiB disk), mtpd 10 KB, pingd 4 KB, exportfs 10 KB |
| interrupts | POWER (0) and USBD (39), as before |

## 6. Tests

* `make test-nrf52`, step `regs`: every register, bit and interrupt of
  `soc/nrf52/usbd.ad` against Nordic's header (the errata's registers
  excepted).
* Step `renode_usb` (`tests/nrf52/usb_test.py`, 59 checks): the serial
  line as before (enumeration, the console, flow control, suspend, the
  port closed, the cable pulled, an echoing host, the host tool and 9P on
  it).
* Step `renode_usbfn` (`tests/nrf52/usb_fn_test.py`, 56 checks): `usb set
  serial drive mtp net` (descriptors, associations, endpoints, the
  console on the composite device, the programs started); mass storage on
  usbdisk's RAM disk (GET_MAX_LUN, INQUIRY, READ CAPACITY, the FAT12 boot
  sector, README.TXT, WRITE read back, an unknown command and its sense, a
  padded failing read, MODE SENSE); MTP on /tmp (device info, storage,
  objects, GetObject whole and partial, SendObjectInfo/SendObject seen on
  the device, a property, DeleteObject, GET_DEVICE_STATUS); NCM
  (GET_NTB_PARAMETERS, SET_INTERFACE, the two notifications, ARP, an IPv4
  ping, an IPv6 neighbour solicitation and ping through netd, the
  counters, the namespace); refusals; `usb set serial 9p` with
  `tools/hm9p.py`'s client on the second line; `usb boot` with an
  `/etc/usb.conf`; back to `serial`; no broken rule of the model.
* The model (`tests/nrf52/renode/HmNrfUsbd.cs`) is this tree's own reading
  of Nordic's documents and USB's, with a host that enumerates any
  configuration, takes the first ACM pair as the console and lets the test
  drive other endpoints (`HostSend`, `HostRecv`, `HostCtl`,
  `ConfigDesc`). It shows that the driver and the model agree; the real
  board is section 9.
* `make test` (kernel tests in QEMU): the card's export through
  `/dev/sd/data` (refused with a file open; raw sectors while open, `/sd`
  not used; read afresh after).

## 7. The controller interface, and the Teensy 4.1

`drivers/usb/dc.ad` defines it (and is a do-nothing stand-in for boards
without a controller). A board swaps its driver in under that name in
`board.mk`:

```make
BOARD_SWAPS := drivers/usb/dc.ad=soc/nrf52/usbd.ad
```

so the core calls the chip's code directly. The interface is at the level
of **transfers**, as a ChipIdea/EHCI-style controller works (queue heads,
transfer descriptors); a packet-at-a-time controller (the nRF52840) cuts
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
now; the Teensy's when it has its driver).

**For the i.MX RT1062 (USB1, ChipIdea "USB OTG" in device mode)**, a
`soc/imxrt1062/usbdc.ad` would: enable USB1's PLL (PLL3, already running
for other roots on the Teensy) and the USBPHY1 (clear its power-down and
clock gate), reset the controller, set USBMODE to device mode with
setup lockout off, give ENDPOINTLISTADDR a 2 KB-aligned list of queue
heads (2 per endpoint) in non-cacheable RAM (OCRAM or DTCM, or clean and
invalidate the D-cache around every transfer: the M7 caches what DMA
sees), map `dc_ep_in/out` to one transfer descriptor each (up to 16 KB per
dTD, 5 page pointers; more chained), take SETUP packets from the queue
head's setup buffer with the tripwire (USBCMD.SUTW), prime with ENDPTPRIME,
and report ENDPTCOMPLETE as `usb_ev_in_done`/`usb_ev_out_done` with the
dTD's remaining bytes. VBUS: USB_OTG1's VBUS comparators (OTGSC). Two
things in the core then need work: **high speed** (480 Mbit/s: bulk
endpoints of 512 bytes, a device qualifier and an other-speed
configuration; the templates are full-speed only, and the core answers the
device qualifier with a stall, which a high-speed device must not), or
force full speed (PORTSC1.PFSC) for a first version; and NTBs larger than
2048 bytes are worth it at high speed. The Teensy's USB port is also its
programming port (the Teensy loader resets the chip by a request PJRC's
bootloader chip watches on the USB lines): a firmware there must not stop
that working; checking it was not part of this work.

## 8. How the nRF52840 driver works

`soc/nrf52/usbd.ad`; written from Nordic's product specification
(chapters USBD and POWER), the errata document and USB 2.0.

* **Power.** POWER's USBDETECTED / USBREMOVED / USBPWRRDY events
  (interrupt 0): the controller is enabled when VBUS appears and its
  regulator is ready (then `usb_ev_power(1)`), disabled when VBUS goes.
  At start it is disabled first, whatever a bootloader left.
* **One DMA transfer at a time.** Every move between an endpoint and RAM
  is an EasyDMA transfer of at most one 64-byte packet, and only one may
  run: the driver keeps a bit per endpoint and direction (`dc_want`) and
  starts the next when one ends, endpoint 0 first.
* **Endpoint 0.** SETUP in registers (EP0SETUP); data to the host one DMA
  transfer per packet, EP0DATADONE when the host took it, TASKS_EP0STATUS
  after the last; data from the host TASKS_EP0RCVOUT, EP0DATADONE, a DMA
  transfer, again until all is in. SET_ADDRESS is done by the controller.
* **IN**: a packet is loaded by DMA (ENDEPIN[n]), EPDATA with the
  endpoint's EPDATASTATUS bit says the host took it, then the next. A
  packet whose data is in flash goes through `dc_bounce`.
* **OUT**: EPDATA says a packet waits in the endpoint; it is fetched by
  DMA only while a transfer is posted (until then the host is NAKed); the
  endpoint takes the next packet after the DMA transfer that emptied it.
  A packet longer than what is left of the transfer is cut, so programs
  read whole packets or exactly what their protocol says comes.
* **Errata** worked around, with the register writes Nordic documents
  (read in Nordic's own driver as documentation; no code taken): 171 and
  187 around enabling, 199 around every DMA transfer. Not applied: 166
  (isochronous endpoints, unused) and 211 (re-enabling after a suspend,
  which Nordic's driver also leaves off by default).
* **Suspend** is noted (the console drops output for the line), nothing
  else: the controller's low-power bit is not set.

## 9. On the real Feather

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
`tests/shell/fuzz_console.py` and `tests/nrf52/usb_test.py` play such a
host. Open the port in raw mode (`picocom`, `hmterm.py`, `stty -F
/dev/ttyACM0 raw -echo`). ModemManager opens every new ttyACM and sends
its probes; `tools/99-hamnix-micro.rules` makes it leave `1209:0001`
alone (nothing installs it).

## 10. Not done, and why

* **The Teensy 4.1's controller driver** (section 7): not part of this
  work; the core, the classes and the programs are portable, and
  `/dev/sd/data` (the card's export) is in the kernel already and tested
  in QEMU.
* **High speed**: full speed only (the nRF52840 has nothing else).
* **RNDIS** for old Windows: not offered (a Microsoft protocol, not a USB
  class standard; NCM covers Windows 10/11, ECM macOS and Linux).
* **MS OS descriptors** (the 0xEE string, BOS/MS OS 2.0 compatible ids):
  none. Windows binds MTP and NCM by class; if a Windows version needs a
  compatible id for NCM in a composite device, that is where to add it.
* **MTP events, renames, dates, thumbnails**; free space is a guess.
* **A stall for programs**: usbdisk pads instead (allowed by BOT).
* **Kernel room**: the Feather's kernel code must stay below the `/bin`
  window at 0x60000 (an MPU sub-region boundary); 4.6 KB are left. The
  TCP/IP stack and SSH are therefore programs in the overflow part, a file
  server in user space as Plan 9 has it ([`net.md`](net.md)); the kernel
  did not grow.
* **IDs** of the product's own (section 2).
