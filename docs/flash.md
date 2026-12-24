<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Flash: files that survive a reset

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status: **emulator-tested, and run on one real Feather.** The file system
and everything above it run in QEMU on a model of a NOR chip and are
tested there, power cuts included; the Feather nRF52840's driver for its
2 MB flash chip is tested against this tree's own models of the QSPI
peripheral and of the chip. On 2026-11-28 it also ran on the real chip
(format, files across resets, rewrites with erases, a full device: the
last section), with the builds `a1e9074` and `5ed0536`, which are from
before flash storage was merged into version 0.8 and the smaller shell.
**The merged system has run in emulators only**, and a power cut during a
write has never been tried on the chip. Section 9 is the order in which a
first try on a board was made, read-only steps first.

Until now every file lived in RAM. With a flash device a board has a second
place, `/n/flash`, whose files are there after a reset or a power cut.

Since 2026-12-13 the flash may hold **hmfs** instead of norfs
(`mkflashfs -t hmfs`; the copy-on-write file system the card's `/n/card`
uses, [`fs.md`](fs.md) section 9). norfs stays the default; the boot mounts
whichever of the two the flash holds, and what this page says of norfs's
format is about norfs.

```
hamsh$ mkflashfs                      # once: make the file system (refused unless the chip is blank)
hamsh$ echo remember this > /n/flash/note
hamsh$ cp /bin/hello /n/flash/hello
hamsh$ mkdir /n/flash/home /n/flash/etc
hamsh$ echo 'echo good morning' > /n/flash/etc/hamsh.rc
hamsh$ halt                           # or pull the plug
...
good morning                          # the shell ran /n/flash/etc/hamsh.rc
hamsh$ cat /n/flash/note
remember this
hamsh$ /n/flash/hello
hamsh$ df | grep flash
flash0      norfs       2024       24     2000   2% /n/flash
```

## 1. The pieces

| Piece | File | What |
|--|--|--|
| block layer | `drivers/flash/flash.ad` | one NOR device: `flash_read`, `flash_prog` (bits only clear), `flash_erase` (one sector to 0xFF), `flash_sync`, geometry |
| a chip in RAM | `drivers/flash/flash_ram.ad` | the QEMU boards' device and the tests': keeps NOR rules, counts erases, can fail the power in any program or erase operation |
| the Feather's chip | `soc/nrf52/qspi.ad` | a GD25Q16C on the nRF52840's QSPI peripheral (section 8) |
| file system | `fs/norfs.ad` | **norfs**: the format of section 5 |
| its place in the namespace | `fs/norvfs.ad`, hooks in `fs/hvfs.ad` | the server `#n`, bound at `/n/flash` |
| device files, boot, convention | `drivers/flash/flashfs.ad` | `/dev/flash`, `/dev/flashctl`, the mount at boot, `/home` and `/etc` |
| `mkflashfs` | `user/progs/mkflashfs.ad` | the format command (`-t hmfs`: hmfs, [`fs.md`](fs.md)) |
| PC tool | `tools/norfs.py` | reads, checks and builds images; shares no code with the kernel |

Which board has what: the QEMU boards (`qemu-mps2`, `qemu-m4`) a 1 MB chip
model in RAM (blank at every start unless the emulator is given an image:
`-device loader,file=chip.img,addr=0x20100000`); the Feather nRF52840 its
2 MB chip; the Teensy 4.1 the last 252 KB of the chip its image runs from
(since 2026-12-12; on the board the same day: section 10).

## 2. Using it

**At boot** the kernel looks at the device and prints one line:

```
flash: GD25Q16C on QSPI (single line), 2048 KB: file system mounted at /n/flash, 508 of 512 sectors free
flash: ram model, 1024 KB: not mounted (no Hamnix Micro flash file system on the device); nothing was written to it.  mkflashfs makes a file system
```

Looking only reads. **The kernel never formats and never writes to a
device that does not already hold a valid norfs**: a blank chip, a chip
with a FAT or CircuitPython's files on it, or one with anything else is
reported and left exactly as it is (the tests compare such a chip byte for
byte after the boot, a refused `mkflashfs` and a refused write). On a valid
norfs a mount may program a few bytes to zero to finish what a power cut
interrupted (section 4).

**`mkflashfs`** makes an empty file system and mounts it. Without an
argument it is refused unless every byte of the device is 0xFF. `mkflashfs
-f` erases whatever is there. It reads the whole device first (on the
Feather that takes on the order of ten seconds; an erase of a full chip up
to a few minutes more). In a shell that has changed its namespace the new
`/n/flash` may not appear: `bind '#n' /n/flash`. A `mkflashfs` that the
power interrupts leaves a device that is neither blank nor a file system:
it does not mount, and `mkflashfs -f` finishes the job.

**The convention**, applied by init before the first shell starts:

* if `/n/flash/home` is a directory it is bound over `/home`;
* if `/n/flash/etc` is a directory it is searched *before* `/etc` (a union:
  `bind /etc /etc ; bind -bc /n/flash/etc /etc`; the `c` since 2026-12-11,
  when a union without a `-c` member stopped taking new files). The shell runs
  `/etc/hamsh.rc` when it starts, so **`/n/flash/etc/hamsh.rc` is the
  device's start-up script**; `/etc/passwd` still comes from RAM unless the
  flash has one. A file created under `/etc` afterwards lands on the flash
  (the `-c` member of the union); a file that only RAM has is rewritten
  in RAM, as before.

`cat /proc/self/ns` shows the binds; nothing is bound if the directories
do not exist, so a fresh file system changes nothing until you `mkdir`
them (they take effect at the next boot).

**When data reaches the flash.** Creating, removing and renaming a file and
`mkdir` are on the flash when the command returns. What is written *into*
a file is committed when the file is closed (the shell closes a redirection
when the command ends; a program's files are closed when it ends), at
`halt`, and at `echo sync > /dev/flashctl`. Between those moments the
file's old content is what a reader, and a power cut, find.

**df** (`/proc/mounts`, the namespace's binds and mounts) shows the size, what is used and what a new file
could still take (`df -h` with a unit). `cat /dev/flashctl` has everything else:

```
device GD25Q16C on QSPI (single line), 2097152 bytes, sectors of 4096, pages of 256, jedec c84015
fs norfs, mounted at /n/flash
content norfs
sectors 512: free 507, log 2, data 3
bytes free for files 2044240 of 2072576
files 5, directories 2, live bytes in the log 2272
erases: least 0, most 1, all 3
io: reads 2661, programs 5, erases 0, errors 0
raw writes refused
```

Commands written to `/dev/flashctl` (one per write): `mount`, `unmount`,
`format`, `"format force"` (quoted: the shell's `echo` writes unquoted
words one by one), `sync`, `check` (reads the whole device and sets the
`content` line: `blank`, `norfs`, or `not blank, not a norfs`), `rawon`,
`rawoff`.

**`/dev/flash`** is the raw device, a seekable file of the device's size.
Reading is always allowed (`hm9p get /dev/flash backup.img` copies a whole
chip to the PC). Writing needs `rawon` and no mounted file system; a write
that begins on a sector boundary erases that sector first, so an image
written from offset 0 in order arrives as it is (`hm9p put backup.img
/dev/flash`).

A read or write of a file is done a block at a time (about 30 ms on the
Feather's chip) with the flash's lock released in between: a second
process's flash operation gets its turn, and Ctrl-C ends a long `cat` or
`cp` at the next block. `mkflashfs` and a mount are not interruptible.

**The PC tool**: `tools/norfs.py ls|cat|extract|check IMAGE` reads an image
(a backup, or the emulator's chip file); `tools/norfs.py build DIR IMAGE
[--size BYTES]` makes one from a directory.

After a device error (`flash: input/output error`, `errors` in
`/dev/flashctl` above 0) the file system stops writing; `echo unmount >
/dev/flashctl ; echo mount > /dev/flashctl` starts again from what is on
the chip.

## 3. What is guaranteed

The model of a power cut: it can come in any program or erase operation.
A program that is interrupted has cleared any subset of the bits it was
going to clear; an erase that is interrupted has turned any subset of the
sector's bytes to 0xFF and left the others. (Cells left *marginal*, reading
one way now and another later, are outside this model and outside what was
tested; see the limits.)

After a power cut at any moment:

1. **The device mounts.**
2. **Every file is in a state it was committed in**: the state before the
   operation the power interrupted, or the state after it. Never a mixture,
   never a file cut short in the middle of a write, never bytes that were
   not written to it.
3. **Create, mkdir, remove, rename** (also a rename that replaces a file)
   each happen completely or not at all.
4. **A file being rewritten** (`> file`, `cp`, an editor's save): the old
   content stays whole until the writer closes the file; then the new
   content is there whole. A cut before the close leaves the old file.
5. **A file being appended to** (`>> file`): after a cut the file is
   exactly what it was at the last close (or `sync`, or `halt`) of a
   writer: the old content plus all complete appends before that moment.
   What a writer has appended since is lost as a whole; no part of it and
   no garbage is in the file.
6. **A new file** exists, empty, from the moment it is created (the create
   is an operation of its own), and has its content from the close. A cut
   in between leaves an empty file.
7. **A write that fails for lack of space** makes its writer's close commit
   nothing: the file keeps the content it had. (`cp big /n/flash/x` on a
   full device leaves `x` as it was, or empty if it was new.)

And without a power cut:

8. **A full device can always be emptied**: removing a file programs one
   byte and needs no free space.
9. **What is programmed is read back** (2026-12-24, emulator only). A
   chip reports a program or an erase done whether or not every cell took
   it, and a worn cell does not. Until then nothing looked: a record or a
   block that had not arrived retired the one it replaced, and the file
   was gone at the next mount, old and new (in the test, at 24 of 24 and
   31 of 32 places a weak cell was put). Now a program whose bytes do not
   read back is a failed operation: the write returns an I/O error, the
   file keeps the state it had, nothing more is written until the next
   mount, and that mount goes on behind the place (when the torn record
   cannot even be zeroed, the rest of its sector is left unused). A free
   sector that an erase does not leave blank, or that does not take its
   header, is left out until the next mount and the next free one is
   taken; after a mount that found sectors a writer had taken and not
   committed, the next writer begins behind them. What this does not do: a
   worn sector is found again at every mount (one erase each time), and a
   file whose bytes meet a weak cell again is refused again; nothing is
   lost by either.
10. **Damage is detected, not repaired**: every sector header, record and
   data block has a CRC-32. A file whose record or block list fails its
   checksum cannot be opened, a damaged data block cannot be read (`EIO`),
   and the files beside it are not affected.

Proven how: section 7.

Limits, all checked for where they can be:

* names up to 63 bytes; a file up to about 8 MB (2 MB on a 2 MB chip: the
  device is the limit there); 8 files open on the flash at once, one of
  them writing to any one file; a file that is open cannot be removed or
  replaced (`EBUSY`), as on `/`;
* no hard links, no permissions, no sparse-file economy beyond whole
  blocks, no `ftruncate` (the kernel has no such call; `> file` truncates);
* a sector that wears out: an erase or program the chip reports as failed
  is an I/O error for the operation; one the chip reports as done but
  that does not read back is found (guarantee 9); neither is recorded on
  the chip as bad;
* looking a name up reads the log, so it costs time in proportion to the
  number of records in it (files, plus what compaction has not yet
  collected), not to the size of the device. Section 6.

## 4. How it works

The device is its erase sectors (4 KB on the chips here). A sector is
*free*, a *log* sector, or a *data* sector.

**The log** is a sequence of *records*, appended; only the newest log
sector, the *head*, grows. A record is one file or one directory: its name,
the id of the directory it is in, and either the file's bytes (a file of
up to 1024 bytes lives in its record) or the list of the data sectors that
hold its blocks. Exactly one record per file is *live*; the first byte of
a record is 0xFF while it is live, and programming that byte to 0 makes it
*obsolete*. Programming a byte to zero is always possible on NOR flash,
without an erase.

**A data sector** holds one block of one file (4048 bytes). It is written
once, front to back, while a writer has the file open, and then *sealed*:
whose block it is, its length and its checksum are programmed into the
sector's header. Nothing in a sealed sector changes again.

**Every change has the same shape.** What is new is written where nothing
refers to it: data sectors nobody points at, a record whose header is still
erased. Then the record's header is programmed, last; a header whose
checksum is right says the whole record is there. That is the commit. Then
the record it replaces is marked obsolete. A power cut before the header is
complete leaves the old state and some unreferenced bytes. A cut after it
leaves the new state and, at worst, the old record still marked live;
mount sees that the *last record written* has an older twin and marks the
twin (only the last record can be in that state, because the mark follows
its record at once).

* create, mkdir: one record.
* write and close: the new blocks go into free sectors (a block that is
  changed is written anew as a whole: copy-on-write; the old one stays
  until the commit); then one record with the new size and block list;
  then the old record is marked and the sectors only it pointed at are
  free.
* rename: one record with the new name and directory, naming the id of the
  file it replaces if there is one; then the old record and the replaced
  file's record are marked.
* remove: the record is marked. That is all.

**Space in the log** comes back by *compaction*: the live records of one
log sector are copied into a free sector, which names its source in its
header; then the source is killed by programming one byte of its header to
zero. Until that byte is programmed the copy is not valid (mount finds a
sector that claims to be the copy of a sector still alive, and discards
it), and afterwards the source is not, so there is no moment with two
valid versions and none with zero. A compaction takes one free sector and
gives one back, which is why one sector is always kept free for it; a
power cut in the middle costs nothing, however often it happens. A log
sector is compacted when the head is full and some sector is at least half
garbage, or when the device has no sector left to extend the log with.

**A record torn by a power cut** (its bytes partly programmed, its header
not valid) sits at the end of the head. Mount programs it to zero, all of
it, and the log goes on behind it; a word of zeros where a record should
start means "skip four bytes".

**An erase** is preceded by a mark: before a sector that might look alive
(anything but a blank one) is erased, the byte that says what it is is
programmed to zero, so that a half-finished erase cannot leave a sector
whose header survived and whose obsolete marks did not. A free sector is
checked to be blank before it is used and erased if it is not.

**Wear.** Free sectors are taken round-robin, so erases spread over the
free ones by themselves. Every sector's header carries its erase count.
Every 16 erases the least-erased sector *in use* is compared with the
most-erased sector of the device; if it is 8 or more behind, its content is
moved (a data block to the most-worn free sector, a log sector by
compaction) and it joins the free ones. Data that never changes therefore
does not keep its sectors young. Measured in the test: 4000 rewrites on a
64-sector device half of which holds one file that is never written:
4233 erases, 62 to 71 per sector.

**Free space.** Two sectors stay back from files: the one compaction
needs, and one so that the record that commits a file always has somewhere
to go. `df` shows what is left beyond them. Garbage in log sectors that
are less than half garbage is not collected until the device runs short.

## 5. The on-flash format

All numbers are little-endian. CRC-32 is zlib's (reflected, polynomial
0xEDB88320, initial value and final XOR 0xFFFFFFFF). `S` is the sector
size, `D = S - 48` the bytes of a sector after its header. Erased flash
reads 0xFF; "programmed to zero" means the byte reads 0x00.

### Sector header (48 bytes at the start of every sector)

| Offset | Size | Field | |
|--|--|--|--|
| 0 | 4 | magic | 0x53464E48 (the bytes `48 4E 46 53`) |
| 4 | 4 | erases | how often this sector has been erased |
| 8 | 4 | crc_a | CRC-32 of bytes 0..7 |
| 12 | 1 | kind | 0xFF free, 0x4D log, 0x44 data, 0x00 dead (about to be erased) |
| 13 | 3 | | zero |
| 16 | 4 | seq | log sectors: the sector's sequence number, 1 for the first, each new log sector one more than the highest so far; data sectors: 0 |
| 20 | 4 | gcsrc | log sectors made by compaction: the number of the sector whose records were copied here; otherwise 0xFFFFFFFF |
| 24 | 4 | gcseq | that sector's `seq` at the time; otherwise 0 |
| 28 | 4 | crc_b | CRC-32 of bytes 12..27 |
| 32 | 4 | id | **data sectors, the seal:** id of the file the block belongs to |
| 36 | 2 | index | which block of the file (0 = bytes 0..D-1) |
| 38 | 2 | length | bytes of the block that hold data, 1..D |
| 40 | 4 | dcrc | CRC-32 of those `length` bytes (which start at offset 48) |
| 44 | 4 | crc_c | CRC-32 of bytes 32..43 |

Bytes 0..11 are programmed right after an erase (or by `mkflashfs` on a
blank sector, with count 0), bytes 12..31 when the sector is taken into
use, bytes 32..47 when a data block is complete. A field not yet
programmed reads 0xFF and its checksum does not match.

A sector is a **log sector** if crc_a and crc_b are right and kind is
0x4D; **unless** `gcsrc` names a sector that is itself a log sector (crc_a
and crc_b right, kind 0x4D) with `seq == gcseq`: then this sector is an
unfinished copy and is not part of the file system. Everything that is
neither a valid log sector nor a data sector that a live record points at
is free, whatever it contains.

### Records (in log sectors, from offset 48)

A record starts at a multiple of 4 and is `(36 + nlen + plen + 3) & ~3`
bytes long: a 36-byte header, the name, the payload, 0xFF up to the next
multiple of 4.

| Offset | Size | Field | |
|--|--|--|--|
| 0 | 1 | live | 0xFF: live. Anything else: obsolete. Not covered by a checksum |
| 1 | 1 | type | 1 super, 2 directory, 3 file with its bytes in the record, 4 file with a block list |
| 2 | 1 | nlen | length of the name in bytes (the kernel accepts 1..63; 0 for the super record) |
| 3 | 1 | | zero |
| 4 | 2 | plen | length of the payload in bytes |
| 6 | 2 | perm | the file's or directory's owner and mode (since 2026-12-12, [`users.md`](users.md)): bit 15 set: the field is in use; bit 9: the owner is the user `none` (else the host owner); bits 8..0: the mode, `rwxrwxrwx`. **Zero in every record written before** (and by `tools/norfs.py build`): the host owner's, and the kernel treats such a file as `rw-------`, such a directory as `rwxr-xr-x`. Covered by hcrc like the rest of the header; a reader that does not know it ignores it |
| 8 | 4 | id | the file's or directory's id: 2 and up, never reused while a record with it exists (0 for the super record; 1 is the root directory, which has no record) |
| 12 | 4 | parent | id of the directory the name is in (1: the root) |
| 16 | 4 | size | the file's size in bytes (0 for a directory) |
| 20 | 4 | mtime | seconds since 1970 when the record was written, 0 if the clock was not set |
| 24 | 4 | repl | id of a file this record replaced besides its own predecessor (a rename onto an existing file), else 0 |
| 28 | 4 | pcrc | CRC-32 of the name followed by the payload |
| 32 | 4 | hcrc | CRC-32 of header bytes 1..31 |

Payload: type 3: the file's `size` bytes (`plen == size`, at most 1024 as
the kernel writes them). Type 4: `plen / 2` block pointers, 16 bits each:
the number of the data sector that holds that block, or 0xFFFF for a block
that was never written (it reads as zeros). Bytes of a block beyond the
`length` in its seal, but below the file's size, read as zeros too. Type 1,
the super record, exactly one live: 12 bytes: format version (1), sector
size, number of sectors. Type 2: none.

**Reading a log sector**: from offset 48, while a 36-byte header fits:
if the four bytes at the position are all zero, skip 4 bytes (a torn record
that mount zeroed); if the type is 0x00 or 0xFF or hcrc is wrong or the
record would run past the sector's end, stop (the rest of the sector is
not part of the log); otherwise it is a record, live or obsolete, and the
next one starts at the end of it.

### Reading a file system (what `tools/norfs.py` does)

1. Find the valid log sectors (above). No such sector: not a norfs.
2. Read their records. The *head* is the log sector with the highest
   `seq`; the last record in it, live or not, is the last record written.
3. Finish what a power cut left: every other live record with the same
   `id` as the last record, or with the id in its `repl` if that is not 0,
   is obsolete (the kernel programs their first byte to zero at mount; a
   reader just treats them so).
4. There must be a live super record whose version, sector size and
   sector count are right.
5. The live records of types 2, 3, 4 are the files and directories; `parent`
   makes the tree. A file's bytes are its payload (type 3) or its blocks
   (type 4); for each block check that the sector's seal has the file's
   `id` and the block's index, and that `dcrc` matches.

### Writing (for a tool that builds an image, or changes one)

A builder starts from 0xFF everywhere, gives every sector bytes 0..11
(erases 0), and writes log sectors with `seq` 1, 2, ... holding the super
record, then a record per directory and file, and sealed data sectors for
files above 1024 bytes; leave at least two sectors free.
`tools/norfs.py` (class `Builder`) is the example.

To change a mounted-elsewhere image the rules of section 4 apply: payload
before header, new record before the mark on the old one, an erase only of
sectors nothing live refers to, with the kind byte zeroed first.

## 6. Memory, speed, size

**RAM** (the Feather's numbers; static unless noted):

| | bytes |
|--|--|
| table of 8 open files | 768 |
| copy buffer, a record header being built, CRC table | 228 |
| driver and block layer state, the lock, counters, the device files' state | about 770 |
| **static, in all** (data and bss of the image, against the image without flash) | **1,768** |
| sector map: 2 bits per sector, from the kernel heap while mounted | 129 for 2 MB (512 sectors) |
| per file open for **writing**, from the heap until it is closed | its bytes if it is small (64 to 1024), or 2 bytes per 4 KB block (16 to about 1100 for a 2 MB file) |

Nothing is kept per file or per directory, and nothing per block except
while a file is being written. What scales with the device is the sector
map (1/16384 of its size). The kernel stack a process needs for the deepest
path (a rename that has to compact the log first, on the QSPI driver) is
about 2.0 KB of the Feather's 2.5 KB by adding up the frames; the most seen
in the Renode sessions is 1,768 bytes, the same as before the flash existed.

**Time.** Finding a name reads every record header in the log (36 bytes
each, plus the name where the length matches): one pass per path
component. Reading a file costs no search: the open file knows where its
record is, and a block's sector number is two bytes at a known place. A
block is read twice the first time a reader comes to it (once for its
checksum). Writing appends; a close writes one record. Mount reads every
sector header (48 bytes each) and every record header once.

On the Feather's driver (five data bytes per SPI transfer at 8 MHz):
measured on the board (2026-11-28), `check` read the whole chip (2 MB, in
128-byte pieces) in under 15 s, so at least 140 KB/s read; a file is read
at half of that the first time (each block once more for its checksum).
Writing was not timed; expect on the order of 20 KB/s, a mount in a fraction of a second, a sector erase 45 ms
(the data sheet's typical; 300 ms maximum), and the full read of the chip
that `mkflashfs` and `check` do about ten seconds.

**Code** on the Feather (`-Oz`): 30.7 KB of kernel text and constants (the
file system 18.7 KB, its glue and the hooks in the file layer 3.1 KB, the
device files, the boot part and the block layer 3.5 KB, the QSPI driver
with the board's part 3.3 KB, message texts 1.9 KB), and 1.9 KB for
`/bin/mkflashfs`. The image ends at 0xA2CC0: 41,792 bytes below the
bootloader's limit (0xAD000); the kernel's part ends 62,560 bytes before
`/bin` begins.

## 7. Tests

`make test` and `make test-m4`, part 11:

* **`tests/flash/fstest_main.ad`** (106 checks; the last two: worn cells, a weak one at 56 places of two rewrites and a sector that does not erase blank): norfs over the chip model
  with no other part of the kernel. Basics and refusals; **power cuts**: a
  workload of 150 steps (small and large files, appends, overwrites,
  renames, a rename that replaces, removes, directories, churn that forces
  compaction and wear moves) on a 20-sector device; for every step, the
  power is cut in every one of its program and erase operations, three
  ways (the operation not done; half done; torn at random), 11,607 cuts in
  all, one in three followed by a second cut during the mount; after each,
  the device must mount, hold exactly the files of the state before the
  step or the state after it, take a new file, give it back, remove it and
  mount again. A forced format cut in each of its operations (it leaves
  a device that does not mount and that only `mkflashfs -f` formats, never
  half a file system). Then: filled until refusal with large and with small files,
  remove, reuse; 300 small files; one file as large as the device takes;
  the wear run; a flipped bit in a small file, a block list and a data
  block.
* **`tests/flash/session.py`** (61 checks): the running system. The chip
  model's memory is saved from the emulator after `halt` and loaded into
  the next emulator: a blank chip, `mkflashfs`, redirections, `cp`, a
  program run from the flash, `vi`, `mv`, `rm`, a pipeline, `df`, 9P
  `put` from the host; after the restart everything is there, `/home` and
  `/etc` come from the flash and the start-up script ran, 9P `get`. An
  image built by `tools/norfs.py` is mounted and used by the kernel; every
  image the kernel leaves is read back by `tools/norfs.py` and compared. A
  chip with foreign data is not mounted, refuses `mkflashfs`, and is byte
  for byte unchanged; then an image is restored through `/dev/flash`.

`make test-nrf52`:

* **`tests/nrf52/qspitest.sh`** (56 checks): the QSPI driver against a
  register model of the peripheral and the chip in which time passes at
  every register access (section 8).
* **`tests/nrf52/renode_flash.sh`**: the Feather image in Renode with a
  QSPI and flash chip model added (`tests/nrf52/renode/HmNrfQspi.cs`), two
  runs on one chip file, and `tools/norfs.py` on the file.

What these do not prove: anything about a real chip. The power-cut model
is the one of section 3; the QSPI models are this tree's reading of the
documents.

## 8. The Feather's chip: `soc/nrf52/qspi.ad`

The Feather nRF52840 Express has a GigaDevice GD25Q16C (2 MB, 4 KB
sectors, 256-byte program pages, 100,000 erases per sector) on the
nRF52840's QSPI peripheral: SCK P0.19, CS P0.20, IO0..IO3 P0.17, P0.22,
P0.23, P0.21. The pin numbers are `g_ADigitalPinMap[PIN_QSPI_*]` of
Adafruit's `variants/feather_nrf52840_express/variant.cpp` and
`variant.h` (the Sense's are the same), extracted into
`tests/nrf52/feather_facts.txt` and compared with the board's constants by
`tests/nrf52/check_image.py`; the register addresses and bit positions are
checked against Nordic's header by `tests/nrf52/check_regs.py`.

The driver uses the peripheral in one way only: **custom instructions on a
single data line** (plain SPI: an opcode and up to eight more bytes per
transfer, 8 MHz). No quad mode, no DMA task, no execute-in-place, no
interrupt. That is the slowest way and the one with the least to get wrong
without a chip to try it on.

* The **quad-enable bit** of the chip (status byte 2, bit 1; CircuitPython
  sets it, a new chip has it clear) is read, reported in the boot line, and
  never changed: the driver writes no status register at all. Single-line
  transfers work with either setting provided IO2 (WP#) and IO3 (HOLD#) are
  high during a transfer, which the driver asks of the peripheral for
  every instruction.
* **Deep power-down**: the first thing sent is the wake-up command (0xAB),
  whatever state the chip is in.
* **Block protection**: if the chip's protection bits are set the device
  is read-only (`-30` from every program and erase) rather than silently
  not written.
* **Every wait is bounded**: the peripheral's answer (20 ms), a program
  (0.2 s), an erase (4 s). A chip that does not answer costs the boot two
  seconds at most and leaves the board without `/dev/flash`.
* **Holding the user switch at reset** skips the flash altogether (the
  boot line says so): the way out if this code misbehaves on real hardware.

What it relies on in the chip (standard for SPI NOR; all in the model):
the opcodes 0xAB, 0x9F, 0x05, 0x35, 0x06, 0x03, 0x02, 0x20; 24-bit
addresses, high byte first; status byte 1 with busy in bit 0, the write
enable latch in bit 1, protection in bits 2..6; that a program or erase
needs the latch and clears it; that a busy chip answers status reads and
ignores the rest; that a program must stay inside a 256-byte page; that
programming 0xFF changes nothing (such bytes are not sent). What it relies
on in the peripheral: the register layout of Nordic's header; the byte
order of the instruction data registers as in Nordic's `nrfx`; that an
`ACTIVATE` with the pins disconnected completes (`nrfx` does this before
every custom instruction as its workaround for the chip's anomaly 215, and
so does this driver).

Not done: quad or DMA transfers (speed), putting the chip into deep
power-down when idle and deactivating the peripheral (power: while the
peripheral is active the chip's 16 MHz clock domain stays on; not
measured), suspend of a long erase.

## 9. First try on a real Feather

In this order. Steps 1 to 4 write nothing to the chip.

1. **Build and flash** as usual (`make BOARD=feather-nrf52840`, the UF2 to
   the bootloader's drive). If the board does not come up to a prompt,
   **hold the user switch and tap reset**: the boot line then reads
   `flash: the user switch is held down: the flash chip is not touched`
   and the system is the one from before.
2. **Read the boot lines.** Expected:
   `flash: QSPI: JEDEC id 0xc84015, status 0x00 0x02 (quad-enable set; left as it is)`
   (status may differ; `0xc84015` is the GD25Q16C). Then either `not
   mounted (no Hamnix Micro flash file system on the device); nothing was
   written to it` or, on a chip with a norfs, `mounted`. If the id line
   says `no chip that answers like one`, stop: the driver does not reach
   the chip, and nothing below will work.
3. `cat /dev/flashctl`: geometry `2097152 bytes, sectors of 4096`,
   `programs 0, erases 0, errors 0`.
4. **Is the chip blank, and a backup.** `echo check > /dev/flashctl ; cat
   /dev/flashctl` (about ten seconds): `content blank` or `content not
   blank, not a norfs`. A chip that has run CircuitPython holds a FAT file
   system. To keep it, copy the chip to the PC first, with the serial
   cable (2 MB at 115200 baud: several minutes):
   `python3 tools/hm9p.py --tty /dev/ttyUSB0 get /dev/flash feather-flash-backup.img`
   and look at the copy on the PC (`file`, `hexdump -C | head`; a second
   `get` should be byte-identical: that also tests the read path).
5. **Only now something is written**: `mkflashfs` on a blank chip, or
   `mkflashfs -f` to erase what is there (a non-blank 2 MB chip: 512
   erases, half a minute to a few minutes).
   (Hamnix's `wc`, `head` and `od` read their standard input only, also
   for a file in RAM: `wc /n/flash/f` waits for the console until Ctrl-C.
   Write `wc < /n/flash/f` and `cat /n/flash/f | head -3`.)
6. `echo hello > /n/flash/hello ; cat /n/flash/hello ; cat /dev/flashctl`
   (`errors 0`), then `halt`, and after the reset `cat /n/flash/hello`.
   Then a power cycle instead of `halt`.
7. A larger file both ways from the PC and a comparison:
   `hm9p put FILE /n/flash/f`, reset, `hm9p get /n/flash/f`.
8. To put the backup back: `echo unmount > /dev/flashctl ; echo rawon >
   /dev/flashctl`, then `python3 tools/hm9p.py --tty /dev/ttyUSB0 put
   feather-flash-backup.img /dev/flash`.

Report what steps 2 to 4 print whatever happens; they are what tells
whether the driver's reading of the peripheral is right.

## 10. The Teensy 4.1: a flash `/etc` in the chip the system runs from

Status: **checked on a real Teensy 4.1 on 2026-12-12** (commit `763bad2`):
steps 1, 2, 4, 5 and 6 of "What must be looked at on a board" below, step 6
with `teensy_loader_cli` (what `make BOARD=teensy41 flash` uses). The flash
`/etc` works there and is still there after a restart and after an upload
of the image. **Not yet looked at on a board**: an upload with PJRC's
graphical Teensy Loader (step 6's second half), the host key across a
restart seen from a PC's ssh (step 7), and sound while the chip is written
(step 8). The emulator tests are as before.

**Why.** The Teensy's `/etc` was memory: the default runlevel had to live on
the card, and `/etc/ssh/host_ed25519`, the device's host key, was made anew
at every boot, so ssh and the encrypted 9P tools of a PC refused the
"changed" key after each restart. Now:

```
hamsh$ mkflashfs                # once per board: the file system in the chip's last 252 KB
hamsh$ mkdir /n/flash/etc       # ... and the directory that makes /etc last
hamsh$ halt                     # (or restart: the convention is applied at boot)
...
hamsh$ init default 5           # writes /etc/runlevel: on the flash
hamsh$ echo 'CST6CDT,M3.2.0,M11.1.0' > /dev/timezone     # kept in /etc/timezone: on the flash
```

and `/etc/hamsh.rc`, `/etc/usb.conf`, `/etc/net.conf`, `/etc/ssh/*` (the
host key, `authorized_keys`, `known_hosts`) written from then on are the
flash's, as on the QEMU boards (section 2: `/n/flash/etc` is searched
before `/etc` and takes new files). **Private keys are on the chip, not on
the removable card.** `/home` stays where it was (the card's `/sd/home`, or
memory): the flash has no `home` directory unless you make one, and 252 KB
is small (`mkdir /n/flash/home` would move `/home` there at the next boot).

**Where.** The one flash chip (a W25Q64JV, 8 MB, on FlexSPI1) holds the
image, which executes in place, and PJRC's loader erases what it writes
over. PJRC's layout leaves the top of the chip to a program's own data:

| Chip addresses | What | Who writes it |
|--|--|--|
| `0x000000`..`0x7BFFFF` (7936 KB) | the program area: this system's image (`boards/teensy41/link.ld`: `FLASH`, 7936 KB; the link fails if the image passes `0x7C0000`) | the loader |
| `0x7C0000`..`0x7FEFFF` (252 KB, 63 sectors of 4 KB) | where Teensyduino keeps its EEPROM emulation; here **the flash file system** (`/n/flash`) | this system |
| `0x7FF000`..`0x7FFFFF` (4 KB) | the bootloader's restore image | never this system |

The device the file system sees is exactly the 63 sectors
(`soc/imxrt1062/progflash.ad`; `cat /dev/flashctl`: 258048 bytes).

**Nothing outside the region is ever written**, by three checks that do not
depend on each other: the flash layer refuses an address past the device's
size; the driver refuses a range outside `[0, 0x3F000)` before it adds the
region's start; and the code that sends the chip's commands
(`soc/imxrt1062/flexnor.c`) refuses a chip address outside `[0x7C0000,
0x7FF000)` with constants of its own, before it writes a register. The
tests call each layer past the one above it.

**How the chip is written while the system runs from it.** While the chip
programs or erases it answers no read, so no instruction may be fetched
from it. The program and erase commands are a C function linked into RAM
(ITCM, 1.6 KB above the sound's memory; copied there at boot) that masks
interrupts, sends the command through FlexSPI's IP command interface (look-up
sequence 15, rewritten per command; the boot ROM's read sequence is not
touched), reads the chip's status until it is idle, empties FlexSPI's read
buffers and unmasks. The order of register accesses is that of PJRC's
EEPROM code, which does the same on every Teensy 4. A page program takes
about a millisecond, **a sector erase 45 ms as a rule and up to 0.4 s, with
interrupts off**: the clock's ticks of that time come late and sound stops
for it. norfs appends, so erases are rare (a format of a used chip: 63 of
them).

**A new image and the flash file system.** The region is not part of the
image (the `.hex` has no byte there). Whether a file system survives an
upload depends on what the loader erases:
PJRC documents that the EEPROM area is kept across uploads, and it is this
area. An emulator has no loader; **on the board (2026-12-12) an upload
with `teensy_loader_cli` left the file system as it was**. PJRC's
graphical Teensy Loader has not been tried. If it turned
out false for some loader, the best alternative is the one the kernel
already has: `/sd/etc` on the card for what is not secret (`init default`
falls back to it), and the host key lost at each upload (never at a
restart).
What the 15-second "restore" (holding the program button) does is erase
the whole chip: the file system is gone after it, as Teensyduino's EEPROM
is.

**What must be looked at on a board**, in this order (nothing is written
to the chip before step 4). Done on 2026-12-12: 1, 2, 4, 5, and 6 with
`teensy_loader_cli`; open: 6 with the graphical loader, 7, 8.

1. Boot the new image. The line `flash: program flash, the last 252 KB,
   252 KB: not mounted (...)` must appear, and nothing else must change
   (this boot only reads the chip as memory; no command is sent to it).
   `cat /dev/flashctl` then `echo check > /dev/flashctl ; cat /dev/flashctl`
   says whether the region is blank (`content blank`) or holds something
   (an Arduino sketch's EEPROM data: then decide whether it may go).
2. `hm9p get /dev/flash region-before.img` on the PC: a copy of the 252 KB
   (expect all `FF` on a board that never ran a sketch using EEPROM).
3. Note `cat /proc/version` and `cat /proc/uptime`: the system that runs
   now is what must still run after the next steps.
4. `mkflashfs` (programs a few pages; if the system hangs here the code in
   RAM or the command sequence is wrong: press the program button and load
   the previous image; nothing outside the region can have been written if
   the three checks hold, and the image is still what the loader wrote).
   Then `mkdir /n/flash/etc ; echo hello > /n/flash/note ; cat /n/flash/note`,
   `cat /dev/flashctl` (`io: ... errors 0`), `hm9p get /dev/flash
   region-after.img` and `tools/norfs.py check region-after.img` on the PC.
5. Restart (`halt`, or the power): `cat /n/flash/note`; the system boots
   as before (the image was not damaged).
6. **The loader:** upload the same image again with `make BOARD=teensy41
   flash` (tools/t41flash.py, teensy_loader_cli), boot, `cat /n/flash/note`.
   Then with PJRC's graphical Teensy Loader, if it is used. Then upload an
   image that is a different size (any other build). If the note is there
   each time, the region survives uploads.
7. `init default 3`, restart, `init default`: says `/etc/runlevel` on the
   flash. `ssh` to the device twice across a restart: the host key is the
   same (no "host key changed").
8. Sound: play a file and `echo x > /n/flash/t` meanwhile: a click of a
   millisecond is expected; `mkflashfs -f` (63 erases, each up to 0.4 s with
   interrupts off) is not for when something plays.

**Tests** (emulators): `tests/imxrt/flexnor.sh` (the driver and the very C
source that runs on the board, compiled so that its register accesses go
to a model of FlexSPI1 and the chip: 19 checks, the refusals of each layer
among them, a chip that never becomes idle); `tests/imxrt/check_ramfunc.py`
(the linked Teensy image: the code in RAM calls and reads nothing outside
its section, names no device but FlexSPI1, holds the region's two
bounds); `tests/imxrt/etc_test.py` (the kit's system image with the driver
over the model, the chip's region kept from one emulator to the next: a
blank chip left alone, `mkflashfs`, `/etc` on the flash, the runlevel, the
start-up script and a key file across restarts, a chip with foreign content
left byte for byte, `tools/norfs.py` on the saved chips; the model counts
any command outside the region, any register access with interrupts on
during an operation, any read of the chip while it is busy: all zero).
What the model cannot show: the real controller's timing, the chip's real
busy times, the loader.

## Run on the real Feather, 2026-11-28

Commits `a1e9074` and `5ed0536`, over the serial cable. The chip was blank.

* Boot: `flash: QSPI: JEDEC id 0xc84015, status 0x00 0x02 (quad-enable
  set; left as it is)`; not mounted, nothing written.
* `echo check > /dev/flashctl`: `content blank`, under 15 s for the chip.
* `mkflashfs`: mounted, `sectors 512: free 511, log 1, data 0`.
* Small files, `mkdir`, an 8,893-byte file (three data sectors), `ls`.
* After a reset and after reflashing the system: the files are there
  (`wc < /n/flash/home/big` gives `2000 2000 8893`), `/home` shows
  `/n/flash/home`, and the line in `/n/flash/etc/hamsh.rc` ran at shell
  start.
* `cp /bin/hamsh /n/flash/hamsh.copy` (about 170 KB): 5.6 s, about
  30 KB/s written. Fetched back to the PC with `hm9p.py get` and compared:
  identical. `rm` returned the space (`free 2000K`).
* `/dev/flashctl` throughout: `errors 0`, `erases 0` (the chip was blank,
  so nothing has needed an erase yet).

Not run on the chip: a power cut (as opposed to a reset), any erase or
compaction, a full device, Ctrl-C during a long copy, a program run from
flash (typed, output not captured).

A stall first reported from the board (`wc FILE`, `head FILE`, `od FILE`)
was not the flash: those programs read standard input only then (they
take a file argument since the merge).

Later the same day, commit `5ed0536` on the chip:

* 360 rewrites of one small file in loops: log compaction and the first
  real erases (`erases 4`), content right after each loop and after a
  reset (`halt 0`).
* The device filled with twelve copies of `/bin/hamsh` (170 KB each):
  `free 3K`, the thirteenth refused with "no space left" (the message
  then spoke of the kernel's memory, the tmpfs wording; since the merge
  a write to the flash says `no space left on the flash`, emulator-tested). All
  removed: `free 1996K`. A copy written onto the reused sectors
  (`erases 86` by then, `most 2`) fetched to the PC: identical.
  `errors 0` throughout.

Still not run on the chip: a power cut, Ctrl-C during a long copy.

Seen beside it: a nested shell loop of 10 x 20 literal items ended with
`hamsh: uncaught exception: value arena exhausted (VAL_MAX=256 live
cells)` on the Feather's shell configuration. That limit went with the
shell's growing heap ([`shell-memory.md`](shell-memory.md)), which has
run in emulators only.
