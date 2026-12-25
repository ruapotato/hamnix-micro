<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# hmfs: a copy-on-write file system for the card and the flash

Status: **design written 2026-12-13 before the code; emulator-tested only.**
In the system since 2026-12-13: the card's `/sd/hamnix.fs` at `/n/card`,
and hmfs as a choice for the flash (`mkflashfs -t hmfs`): section 9.
`fs/hmfs.ad` is new code written for this tree from this description (no
outside code; the idea of a checksummed copy-on-write tree with a
look-ahead allocator is the one littlefs, ZFS and WAFL are known for, and
none of their code or formats is used).

Why: the card is FAT, which has no journal: a write that a power cut or a
pulled card interrupts can leave a file cut short, a directory entry
pointing at the wrong clusters or clusters lost, and FAT keeps no owners or
modes. norfs ([`flash.md`](flash.md)) is power-safe but made for a few MB
of NOR flash: a name lookup reads the whole log, block numbers are 16 bits,
names stop at 63 bytes and its tricks (programming one byte to zero to mark
a record obsolete) need NOR. hmfs is one format for both kinds of device:

* the **card** (a block device of 512-byte sectors that can be rewritten
  in place, any number of times, one sector being the smallest write), and
* **NOR flash** (bits only go from 1 to 0 when programmed; an erase sets a
  whole sector, 4 KB here, back to 0xFF).

What it gives: a power cut at any moment leaves the last committed state;
names up to 255 bytes; an owner, a mode and a modification time on every
file and directory; every block checksummed from the top, so damage is
found, not read as data; erases spread round-robin on flash; RAM that does
not grow with the size of the device or the number of files.

## 1. The idea

Everything is a tree of blocks hanging from one small **commit record**.
Nothing that the newest commit record reaches is ever written again. A
change writes new copies of the blocks it changes, and new copies of every
block above them up to the top (copy-on-write), into blocks that nothing
reaches. Then one new commit record, in a slot of its own, says where the
new top is. That write is the commit; before it the old tree is the file
system, after it the new one. The blocks only the old tree reached are free
from then on.

Every pointer carries the CRC-32 of the block it points to, and the commit
record carries its own CRC. So:

* a commit record torn by a power cut fails its CRC, and mount takes the
  newest whole one: the state before;
* a block written halfway when the power went is not reached by any whole
  commit record (it was being written *before* its commit record);
* a block whose content changed since it was written (a bad card, a stray
  write) fails the CRC its pointer holds: the read is an I/O error, never
  wrong bytes.

There is nothing to replay and nothing to repair at mount: **mount writes
nothing**. It reads the commit slots, takes the newest valid record, and is
done.

## 2. The device

hmfs sees a device as `N` blocks of `B` bytes (`B` a power of two, 512 to
4096; on flash at least the erase sector, which is 4096 on the chips here).
Block 0 and block 1 are the **anchor**: the commit slots. Blocks 2 to N-1
hold everything else.

| | card (or a file holding one on the card) | NOR flash |
|--|--|--|
| block size `B` | 4096 (8 sectors) | 4096 (one erase sector) |
| commit slot | 512 bytes (one sector): 8 per anchor block | 64 bytes: 64 per anchor block |
| before a block is written | nothing | erased, if it is not blank already |
| a slot is reused | when the ring of 16 slots comes round | after its anchor block is erased (below) |

Rules the code keeps on both, which are what the power-cut argument needs:

1. A block that the committed tree reaches is never written or erased.
2. A block is written whole, once, after it was taken (and erased on
   flash), before anything that points to it is written.
3. A commit slot is written only when it does not hold the newest valid
   record, and on flash only when it is blank.

## 3. The on-device format

All numbers are little-endian. CRC-32 is zlib's (reflected, polynomial
0xEDB88320, initial value and final XOR 0xFFFFFFFF), the one norfs uses.
`F = B / 8` is the number of pointers in an index block.

### Pointer (8 bytes)

| Offset | Size | Field |
|--|--|--|
| 0 | 4 | block number; 0 = a hole (reads as zeros; block 0 is the anchor and is never pointed to) |
| 4 | 4 | CRC-32 of the whole block (`B` bytes) it points to; 0 for a hole |

### Commit record (64 bytes, at the start of a slot)

| Offset | Size | Field |
|--|--|--|
| 0 | 4 | magic 0x53464D48 (the bytes `48 4D 46 53`, "HMFS") |
| 4 | 4 | format version: 1 |
| 8 | 4 | seq: 1 for the record `mkfs` writes, one more for each commit |
| 12 | 1 | log2 of `B` |
| 13 | 1 | log2 of the slot size (6: 64 bytes, flash; 9: 512 bytes, card) |
| 14 | 1 | device kind: 1 NOR flash, 2 block device (both read the same way) |
| 15 | 1 | height of the inode file's tree (1 to 4) |
| 16 | 4 | `N`, blocks in the file system |
| 20 | 8 | pointer to the top of the inode file's tree |
| 28 | 4 | inode slots in the inode file (a multiple of `B / 128`) |
| 32 | 4 | blocks of the inode file's tree |
| 36 | 4 | blocks of all files' and directories' trees together |
| 40 | 4 | allocation cursor: where the search for a free block goes on |
| 44 | 4 | time of the commit, seconds since 1970 (0: the clock was not set) |
| 48 | 12 | zero |
| 60 | 4 | CRC-32 of bytes 0..59 |

Blocks in use are `2 + inode file's blocks + files' blocks`; `fsck` checks
that sum against a count of what the tree reaches. The rest of a slot is
zero on the card and 0xFF on flash, and is not read.

**The slots**: anchor block 0 holds slots 0..k-1, block 1 slots k..2k-1 (k =
`B` / slot size). **Mount** reads every slot and takes the valid record
(magic, version, CRC right) with the highest seq. No valid record: not an
hmfs. **The next commit** goes into the slot after the newest one, in ring
order. On flash: if that slot is not blank (a commit the power cut in the
middle left it partly programmed) the next blank one in the same anchor
block is taken; when the end of the anchor block is reached, the other
anchor block is erased first and the commit goes into its first slot. The
other block holds only older records, so a power cut during that erase
loses nothing; the newest record is in the block that is not erased.

### Trees

A file's bytes, a directory's entries and the inode file are each a
**tree**: an array of `K` top pointers and a height `h`. With `h = 1` the
top pointers point at the data blocks (block `i` of the content is
`top[i]`); with `h = 2` they point at index blocks of `F` pointers each,
which point at the data blocks; and so on. Block `i` is found by taking
the digits of `i` in base `F`, the top digit (below `K`) choosing the top
pointer. An inode has `K = 12` top pointers; the inode file has `K = 1`
(in the commit record). Content past the end of a tree, and holes, read as
zeros. A tree that needs more room grows a level: a new index block takes
the `K` top pointers as its first entries and becomes `top[0]`.

With `B = 4096` (`F = 512`): a file of up to 48 KB needs no index block,
24 MB one level, 12 GB two (sizes are 32 bits: 4 GB at most).

### Inode (128 bytes; inode `i` is at byte `128 * i` of the inode file)

| Offset | Size | Field |
|--|--|--|
| 0 | 1 | type: 0 free, 1 file, 2 directory |
| 1 | 1 | height of its tree; 0: a file's bytes are in the inode itself (bytes 32..127, files of up to 96 bytes) |
| 2 | 2 | mode: the nine bits `rwxrwxrwx` |
| 4 | 4 | owner: 1 the host owner, 2 the user none ([`users.md`](users.md)) |
| 8 | 4 | size in bytes (a directory: its blocks times `B`) |
| 12 | 4 | modification time, seconds since 1970 |
| 16 | 4 | blocks of its tree (data and index blocks) |
| 20 | 4 | the inode of the directory it is in (the root: 1) |
| 24 | 4 | generation: one more each time the slot is used for a new file (the 9P qid version) |
| 28 | 4 | zero |
| 32 | 96 | 12 top pointers, or the bytes of a file with height 0 |

Inode 0 is never used; inode 1 is the root directory. A free slot is all
zero but its generation. Free slots past the last inode block written are
holes of the inode file: growing the inode file costs nothing until an
inode there is written.

### Directory entries

A directory's content is a sequence of entries; none crosses a block
boundary, and each block starts with an entry.

| Offset | Size | Field |
|--|--|--|
| 0 | 4 | inode; 0: unused room |
| 4 | 2 | length of the entry in bytes, up to the next entry or the end of the block (a multiple of 4, at least 8) |
| 6 | 1 | length of the name, 1..255 |
| 7 | 1 | type of the inode, as in the inode (so a listing needs no inode reads) |
| 8 | n | the name: any bytes but `/` and NUL; `.` and `..` are not stored |

An entry's own size is `8 + n` rounded up to 4; what its length field
covers beyond that is room for a new entry. Removing an entry adds its
length to the entry before it in the block (or, for the first entry of a
block, sets its inode to 0). There are no hard links: each inode is in
exactly one directory entry (the root in none), and its `parent` field
names that directory.

## 4. Operations

Each of these is **one commit**, so it happens whole or not at all, also
when it changes several directories (rename) or several inodes:

* **create, mkdir**: an inode slot (the first free one from a hint), the
  inode written, an entry in the parent directory.
* **remove**: the entry out of the parent, the inode slot freed. A
  directory must be empty. Its blocks are free after the commit.
* **rename**, also onto an existing file (which is removed in the same
  commit) or an empty directory, and from one directory to another. A
  directory cannot be moved into itself or below itself.
* **chmod**.
* **a file written and closed**: what is written into a file goes into
  blocks of its own private tree while the file is open; the close (and
  `sync`, `halt`) commits the new tree. Until then readers and a power cut
  see the old content, as on norfs (flash.md section 3, items 4 to 7).

A writer keeps one block in RAM (the one being written) and a short list
of the blocks it has written whose pointers are not yet in its private
tree; the list is written into the tree's index blocks when it is full
(32 entries) and at the commit, so a sequential write rewrites an index
block once per 32 data blocks rather than once per block.

**Free blocks** are not recorded anywhere: a block is free when the newest
commit record does not reach it and no open writer's private tree does.
The allocator keeps a **window** of up to 8192 blocks as a bitmap (1 KB):
it fills it by walking every tree (the index blocks and the inode file,
not the data) and marking what falls into the window, takes free blocks
from it in order, and moves the window on round the device when it is used
up. The **cursor** where it stopped is in each commit record, so on flash
the next block taken after a restart is the one after the last, and erases
go round the whole device. Blocks taken since the last commit are behind
the cursor, so the window does not offer them again unless it comes all
the way round without a commit in between; that is "no space".

**Space kept back**: a write into a file is refused (no space) when fewer
than `R` blocks would be left (`R = 4`, or `N / 64` up to 16 on a large
device); create, mkdir, remove, rename, chmod and the commit of a close may
use those last blocks. Removing a file therefore always works on a full
device (it needs a new directory block, a new inode block and their index
blocks, and frees the file's blocks). A writer counts each block it took
since its last commit, also one it wrote twice; a file rewritten in place
over and over can therefore be refused somewhat before the device is full,
and is accepted again after its close.

## 5. What is guaranteed

The power-cut model: on the card, a write of sectors can stop at any
sector, and the sector being written when the power goes may hold any
mixture of old and new bytes or garbage; on flash, a program or erase can
stop at any byte, as in flash.md section 3. After a cut at any moment:

1. **The file system mounts**, and mount writes nothing.
2. **The state is the one of the last commit**, or of the commit the power
   interrupted if its record was whole: never a mixture of the two, never
   bytes nobody wrote. Each operation in section 4 is one commit.
3. **Every block that is read is checked** against the CRC in its
   pointer: data that changed after it was written is an I/O error.
4. **On flash, what is programmed is read back** (2026-12-25, emulator
   only). A chip reports a program done whether or not every cell took
   it, and a worn cell does not. Until then a block that had not arrived
   was recorded as checked and committed, and a commit record that had
   not arrived was taken for written (in the test, with a weak cell at 56
   places of two rewrites, the file was wrong or gone at all 56). A
   program that does not read back is a failed write: the operation
   returns an I/O error, nothing more is written until the next mount,
   and that mount has the last commit. A card's blocks are not read back
   when they are written (a card checks what it stores); they are checked
   when they are first read, as every block, and are no longer recorded
   as checked before that.

What is outside the model, as for norfs: flash cells left marginal by an
interrupted program or erase; a card whose own controller loses or garbles
sectors *other* than those being written when the power goes (cheap cards
can; FAT suffers the same), or writes them out of order. A card that is
pulled while it is written is a power cut of the card.

Limits: names up to 255 bytes; a file up to 4 GB; 8 files open at once on
all hmfs volumes together, one writer per file; a file that is open cannot
be removed or replaced (as norfs and `/`); no hard links, no symbolic
links; static data is not moved for wear (only the free blocks are
rotated through; norfs moves cold data, hmfs does not).

## 6. RAM and code

Measured on the Teensy 4.1 build (2026-12-13, `-O2`):

| | bytes |
|--|--|
| static: the table of 8 handles, the list of 16 blocks known to match their CRC, the CRC table, the state of the flash's and the card's volumes, the device files' | 2,120 (the image's `.bss` against the image without hmfs; hmfs's own share 1,259) |
| from the heap while any hmfs is mounted: one block buffer, a sector of card cache, a piece buffer and the walk's buffers | 5,632 (`kmalloc_data`: PSRAM where the board has it) |
| per mounted volume, from the heap: the allocator's window | 1,024 |
| per file open, from the heap: its inode | 128 |
| per file open for writing, from the heap: one block and the list of 32 pointers | `B` + 384 (4,480) |

Nothing scales with the number of files or the size of the device. A walk
of the trees (the allocator's window, fsck) uses the shared buffers, so the
kernel stack sees no recursion deeper than four short frames.

**Code**: 38.5 KB of kernel text for `fs/hmfs.ad` (the kernel's `.text`
grew by 46.8 KB with the glue: the card's file and its control lines, the
flash's choice, df); `/bin/mkhmfs` 3.9 KB, `/bin/fsck` 2.4 KB.

## 7. Tests

`tests/hmfs/hmtest_main.ad` (`make test` and `make test-m4`, part 11):
hmfs alone over the NOR chip model of `drivers/flash/flash_ram.ad` and over
a card model in RAM that can lose the power in any write. The heart is the
**power-cut run**: a scripted workload (small and large files, appends,
overwrites, files growing a tree level, long names, renames across
directories and onto existing files, removes, mkdir and rmdir, chmod); for
each step, the step is run once to count its device writes (flash: page
programs and erases; card: write commands), and then, for every `n` from 1
to that count and three ways of failing (the write not done, half done,
torn at random), the device is put back as it was before the step, the
step is run with the power failing in its `n`-th write, and the device is
mounted again: it must mount, hold exactly the state before the step or the
state after it, pass `fsck`, and take one more file; one cut in three is
followed by a second cut during that extra file.

Also: what is refused; a full device (writes refused, every file still
removable, space back); many files; files that need two and three index
levels; damaged blocks found (a flipped bit in data, in an inode block, in
an index block); the wear on flash (erase counts after a long run of
rewrites, the model's own count).

## 8. The PC tool

`tools/hmfs.py` (Python standard library only, written from this page, not
from the kernel's code):

```
hmfs.py ls IMAGE                 # mode, owner, size, path
hmfs.py cat IMAGE PATH
hmfs.py extract IMAGE DIR
hmfs.py check IMAGE              # the checks fsck makes; exit status 1 on a problem
hmfs.py mkfs IMAGE --size BYTES [--block BYTES] [--flash]
hmfs.py build DIR IMAGE --size BYTES [--block BYTES] [--flash]
```

## 9. In the system: `/n/card`, and the flash

**The card.** The card stays a FAT volume, which a PC reads and writes as
before; `/sd` is that volume, unchanged. hmfs lives in **one file on it,
`/sd/hamnix.fs`**, mounted at **`/n/card`** (the server `#h`):

```
hamsh$ mkhmfs                 # once: /sd/hamnix.fs, 64 MB of zeros, and an empty hmfs in it
mkhmfs: writing 64 MB of zeros to /sd/hamnix.fs................
mkhmfs: done
  hmfs /sd/hamnix.fs, mounted at /n/card: blocks 16384 of 4096 bytes, in use 3, ...
hamsh$ mkdir /n/card/projects
hamsh$ cp notes.txt '/n/card/projects/A long name, as long as 255 bytes.txt'
hamsh$ fsck card
/n/card: hmfs check: problems 0, files 1, directories 2, blocks 5
```

`mkhmfs -s MB` makes another size (1 to 4095 MB); `mkhmfs -f` makes a new,
empty file system in the file that is there. Why a file and not a
partition: nothing on the card has to be moved or repartitioned, a PC sees
one more file (it can copy the whole file system away as a backup, or put
an image made by `tools/hmfs.py build` there), and the card stays what it
is for everything else. The kernel finds the file's sectors once, when the
card is mounted (`fat_extents` in `fs/fat.ad`: up to 16 pieces; `mkhmfs`
writes the file in one go, which on a card that is not full gives one
piece), and from then on reads and writes those sectors in place: **the
FAT and the file's directory entry are never written for it**, so a power
cut during a write into `/n/card` cannot touch the FAT either. (Do not
change `hamnix.fs` from a PC while it is in the device; a PC that
defragments or rewrites the card moves it, which is fine while the card is
out.) While it is mounted at `/n/card` the device itself refuses
to remove `/sd/hamnix.fs` or to open it for writing through `/sd`
(2026-12-24: "hamnix.fs is mounted at /n/card"; `echo hmfs unmount >
/dev/sd/ctl` first): until then `rm /sd/hamnix.fs`, or a PC deleting the
file through MTP, freed its clusters while the mounted hmfs went on
writing them, into whatever files were made on the card next.

At boot, and whenever a card is put in, `/sd/hamnix.fs` is mounted if it
holds an hmfs (`sd: /sd/hamnix.fs is an hmfs: mounted at /n/card, N KB
free`); a card without one is not mentioned. When the card is pulled,
exported to a PC (the USB drive function; refused while a file on
`/n/card` is open) or changed, the volume is dropped before anything else
touches the card, and files open on it are dead. A name under `/n/card`
asks the card whether it is still there, as a name under `/sd` does.
`/n/card` keeps the flash's rules for when data is on the card: create,
remove, rename, mkdir and chmod when the command returns; what is written
into a file at its close, `sync` and `halt`.

`/dev/sd/ctl` has a line about it (`hmfs ... mounted at /n/card: blocks
...` or `hmfs not mounted: WHY`) and takes `hmfs mount`, `hmfs unmount`,
`hmfs format`, `"hmfs format force"`, `hmfs sync` and `hmfs check` (fsck's
work; the `hmfs check:` line). `df` has a `card0 /n/card hmfs` line.
Owners and modes are kept and checked as on the flash
([`users.md`](users.md)).

`/home` does not move: it stays where it was (the flash's, else the card's
`/sd/home`, else memory). Making `/n/card/home` the home directory is one
`bind /n/card/home /home` in `/etc/hamsh.rc` for whoever wants it.

**The flash.** `mkflashfs -t hmfs` makes an hmfs on the flash device in
place of norfs (`-f` as before when the device is not blank); the boot
mounts whichever of the two the flash holds, and `/dev/flashctl` says
which (`fs hmfs, mounted at /n/flash`, `content hmfs`) and takes `format
hmfs`, `"format hmfs force"` and `fsck`. On the Teensy the region and its
three independent checks are the same for both (flash.md section 10:
hmfs writes through the same flash layer and driver). **norfs stays the
default and stays readable**: a flash `/etc` made with norfs is mounted as
before and nothing converts it. To move it to hmfs (it is not needed):

```
hamsh$ mkdir /tmp/keep ; cp -r /n/flash/etc /tmp/keep/      # what /n/flash holds, into memory
hamsh$ mkflashfs -f -t hmfs                                  # the flash erased, hmfs made
hamsh$ cp -r /tmp/keep/etc /n/flash/                         # back
hamsh$ ls -l /n/flash/etc/ssh                                # cp keeps no modes:
hamsh$ chmod 600 /n/flash/etc/ssh/host_ed25519 /n/flash/etc/ssh/id_ed25519 /n/flash/etc/ssh/seed
```

(in one session, without a restart in between: memory does not survive
one; restart afterwards). `fsck` without an argument checks `/n/card` and, if it is an hmfs,
`/n/flash`.
