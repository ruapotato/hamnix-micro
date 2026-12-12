<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Namespaces

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status (version 0.7): emulator-tested (QEMU's Cortex-M7 and Cortex-M4
machines; the Feather nRF52840 image in Renode). On a real board only
this much has run: `bind /proc /tmp`, `ls /tmp` and `unmount /tmp` on a
Feather nRF52840 (2026-11-28). Unions, `ns { }`, the `rfork` flags and
`/proc/<pid>/ns` have not been typed there. The mechanism in the context
of the whole system: [`handbook.md`](handbook.md), section 9; a session:
[`tour.md`](tour.md), step 4.

Every Hamnix Micro process looks names up in
its own namespace: a small table that says which server stands behind which
name. `bind` and `mount` change the table of the process that calls them,
and nobody else's unless they share it. This is Plan 9's model as Hamnix
implements it (`sys/src/9/port/chan.ad`, `syschan.ad`, `fs/vfs.ad`
`resolve_path`); the flag values, the search order of a union, the argument
order of the system calls and the shell commands are Hamnix's. Where Hamnix Micro
differs it is listed at the end.

## Try it

Everything below can be typed at the `hamsh$` prompt (`make run`).

```
hamsh$ cat /proc/self/ns
bind '#t' /
bind '#c' /dev
bind '#r' /bin
bind '#p' /proc
bind '#s' /srv
bind '#f' /sd
bind '#f/home' /home
bind '#d' /fd
```

That is the boot namespace: seven servers bound to seven names, and the
card's `home` over `/home` (below; on a board without a card neither `/sd`
nor that line). A server is
named with `#` and a letter (quote it: `#` starts a comment in the shell):

| Name | Server |
|--|--|
| `#t` | the RAM file system (Hamnix's tmpfs) |
| `#c` | devices: `console`, `null`, `zero`, and the driver trees of [`devices.md`](devices.md) |
| `#r` | the programs built into the kernel image, read in place |
| `#p` | `/proc` |
| `#d` | the `/fd` names of the process that looks |
| `#f` | the FAT volume, on a board that has one |
| `#s` | `/srv`: where 9P servers post themselves ([`9p.md`](9p.md)) |
| `#n` | the flash file system, bound at `/n/flash` when the board's flash device holds one ([`flash.md`](flash.md)) |

A server can be used without a name in the namespace: `ls '#c'`,
`cat '#p/version'`.

### The home directory

`/home` is where `cd` and `~` go (`$HOME`), where the shell keeps its
history file (written as each line is entered: handbook 8.6c), and where
a program saves "in the home directory". What is behind it is decided once, by the kernel, before the
first process starts (`init/main.ad`), and said in one line on the
console before the shell's first:

| The board has | `/home` is | The boot line |
|--|--|--|
| a flash file system with a directory `home` ([`flash.md`](flash.md)) | `bind '#n/home' /home`: the flash | (none) |
| else a card with a FAT volume, mounted at boot | `bind '#f/home' /home`: the card's `/sd/home`, made on the card if it has none (2026-12-11) | `home: /home is /sd/home, on the card` |
| neither | the RAM file system | `home: /home is in memory (no card): what is saved there is lost at a restart` |
| a card whose `home` could not be made (a full volume, a *file* named `home`) | the RAM file system | `home: /home is in memory (/sd/home could not be made on the card: is it full, is home a file?): what is saved there is lost at a restart` |

So on the Teensy 4.1 (no flash file system) a file written in `~` with a
card in the socket is a file in `home/` on the card: there after a
restart, and readable on a PC. It is a plain bind, not a union: the ROM
ships nothing in `/home`, so there is nothing of the RAM file system's to
keep visible. Names on the card may be long and directories can be made
there (`mkdir ~/My Projects`; `fs/fat.ad`). A card put in after the boot
is not looked at; while the card is exported to a PC as a USB drive
([`usb.md`](usb.md)) `/home` answers "no FAT volume" as `/sd` does, and
is the card's again when the PC lets go. `/etc` stays memory on such a
board (the default runlevel is read from `/sd/etc/runlevel`:
[`services.md`](services.md)). To have a memory `/home` for a session
although a card is in: `bind '#t/home' /home`.

### bind

`bind SOURCE NAME` makes `NAME` lead to what `SOURCE` names now.

```
hamsh$ mkdir /tmp/a
hamsh$ echo hello > /tmp/a/greeting
hamsh$ mkdir /tmp/x
hamsh$ bind /tmp/a /tmp/x
hamsh$ cat /tmp/x/greeting
hello
hamsh$ unmount /tmp/x
```

The mount point need not exist. `bind '#c' /n/devices` works although there
is no `/n`: the namespace supplies it (`ls /n` lists `devices`).

The source is resolved when the bind is made and stored as a server name
(`/proc/self/ns` shows `bind '#t/tmp/a' /tmp/x`), so a later change of the
namespace does not redirect an existing binding.

### Union directories

`-b` puts the source before what is already at the name, `-a` after it;
plain `bind` replaces everything there.

```
hamsh$ mkdir /tmp/b
hamsh$ echo other > /tmp/b/extra
hamsh$ bind /tmp/a /tmp/x
hamsh$ bind -a /tmp/b /tmp/x
hamsh$ ls /tmp/x
greeting
extra
```

A directory that nothing was bound at stays a member of the union the
first `-a` or `-b` makes there, as in Plan 9 (since 2026-12-09; before,
the union was the bound things alone and the directory's own files went
out of sight):

```
hamsh$ unmount /tmp/x
hamsh$ echo mine > /tmp/x/own
hamsh$ bind -a /tmp/b /tmp/x        # /tmp/x itself first, then /tmp/b
hamsh$ ls /tmp/x
own
extra
hamsh$ unmount /tmp/x               # /tmp/x is the directory again
hamsh$ bind -b /tmp/b /tmp/x        # /tmp/b first, then /tmp/x itself
```

The directory is kept as what the name led to when the bind was made (an
entry of its own in the table, which `/proc/<pid>/ns` does not print: the
`bind -a` line makes it again). It goes with the last member bound there
(`unmount /tmp/b /tmp/x`) or with all of them (`unmount /tmp/x`), and a
plain `bind` at the name replaces it with the rest. It is never the `-c`
member, as in Plan 9 (whose `cmount` adds the old directory with no
flags): `bind -ac /tmp/b /tmp/x` sends creates to `/tmp/b`, and after
`bind -a /tmp/b /tmp/x` a new file in `/tmp/x` is refused. To keep
creating in the directory itself, bind it onto itself with `-c` first
(Plan 9's idiom): `bind -c /tmp/x /tmp/x ; bind -a /tmp/b /tmp/x`. A name that is
no directory (the mount point need not exist) has only what is bound at it.
`mount -a /srv/name /tmp/x` adds a 9P server as a member the same way
([`9p.md`](9p.md)).

* **Lookup** tries the members in order: `-b` members, the most recently
  bound first; then the plain one (or the directory that was there); then
  `-a` members in the order bound. The
  first member that has the name wins.
* **Listing** is every member's names, in that order, each name once.
* **Creating** follows Plan 9 (David, 2026-12-11). A name that a member
  has is opened where it is (`>` truncates it there, `>>` appends there).
  A new name goes to the first member, in search order, that was bound
  with `c` in its flag (`-bc`, `-ac`, `-c`); if that member refuses, no
  other is tried. A union with no such member takes no new names:

  ```
  hamsh$ bind -a /tmp/b /tmp/x
  hamsh$ echo hi > /tmp/x/new
  echo: redirect: cannot open output file: mounted directory forbids creation (union has no -c member)
  ```

  The error is EACCES (-13) with the error string `mounted directory
  forbids creation (union has no -c member)`; `touch`, `mkdir`, `cp`, `mv`
  and `tee` print it, Python's `open` raises `OSError` 13. This holds for
  the names of the union directory itself: a file made in a directory
  below it (`/tmp/x/sub/new`) is made where the lookup leads. A name with
  one thing bound at it (a plain `bind`, a `mount`, every name of the boot
  namespace) is no union and takes creates with or without `-c` (Plan 9
  wants `-c` there too; see the differences). Renaming creates nothing and
  is as before. Until 2026-12-11 a create in a union without a `-c` member
  went to the first member, and a `-c` member took the create of a name
  another member had (so `>>` to such a name began a new file).
  A writable directory laid over a read-only one:

```
hamsh$ mkdir /tmp/mybin
hamsh$ bind -bc /tmp/mybin /bin
hamsh$ cp /bin/hello /bin/hi        # lands in /tmp/mybin; /bin itself is ROM
hamsh$ hi
```

* `-r` (`-br`, `-ar`) makes a read-only view: reading works, every change
  through that name fails with "read-only binding".

### A namespace for one command, or for a block

`ns { ... }` runs the block in a copy of the namespace; binds made inside
are gone at the closing brace, and were never visible outside.

```
hamsh$ cp /bin/hello /tmp/mybin/seq
hamsh$ ns { bind -b /tmp/mybin /bin ; seq 3 }
hello from a loaded program
  arg: 3
hamsh$ seq 3
1
2
3
```

`ns clean { ... }` starts from nothing: only what the block binds exists.
A block assigned to a name is a template that `enter` runs something in:

```
hamsh$ box = ns clean { bind '#t/tmp/a' / ; bind '#r' /bin }
hamsh$ enter box { ls / }
greeting
fd
bin
hamsh$ enter box { cat /tmp/a/greeting }
cat: cannot open /tmp/a/greeting: file does not exist
```

(The shell itself binds `/fd` in a clean namespace, for the block's
standard streams.) `with bind("/tmp/b", "/tmp/x") as p { ... }` binds in
the shell's own namespace and unbinds at the end of the block.

### Looking at namespaces

`/proc/<pid>/ns` is the namespace of process `<pid>`, `/proc/self/ns` the
reader's own. The text is a list of commands; run in an empty namespace
they build the same one:

```
hamsh$ cat /proc/self/ns > /tmp/saved
hamsh$ echo 'ns clean {' > /tmp/replay
hamsh$ cat /tmp/saved >> /tmp/replay
hamsh$ echo 'cat /proc/self/ns' >> /tmp/replay
hamsh$ echo '}' >> /tmp/replay
hamsh$ echo 'exit 0' >> /tmp/replay
hamsh$ hamsh /tmp/replay
```

### On the Feather nRF52840

The same commands work there (the image in Renode; on the real board
only a plain `bind`, `ls` and `unmount` have been typed so far).
RAM is the limit: every file in `/` is kernel heap, and a block inside `ns
{ }` runs in a child that borrows the shell's memory, so keep the files
small and remove them afterwards.

```
hamsh$ cat /proc/self/ns                      # six lines: no /sd
hamsh$ mkdir /tmp/mybin
hamsh$ cat /bin/hello > /tmp/mybin/seq        # (cp needs a 20 KB block; cat does not)
hamsh$ ns { bind -b /tmp/mybin /bin ; seq 3 } # seq is hello in there
hamsh$ seq 3                                  # ... and seq out here
hamsh$ ns clean { bind '#c/gpio' /pins ; bind '#r' /bin ; ls /pins }
hamsh$ bind '#c/gpio' /led                    # the pins under a second name
hamsh$ echo 1 > /led/blue                     # the blue LED
hamsh$ unmount /led
```

## How it works

`fs/ns.ad` holds the tables, `fs/hvfs.ad` uses them. A path a process
passes to `open`, `stat`, `exec`, `chdir`, ... is made absolute and
canonical, and then:

1. The deepest bound name that covers the path is found (`/tmp/x` covers
   `/tmp/x/greeting`; `/` covers everything else). A path that nothing
   covers does not exist: there is no global root behind the namespace.
   A name that was bound below a name which was bound anew afterwards
   (`bind A /mnt/x`, then `bind DIR /mnt`) is out of sight while that
   later bind stands: `/mnt` is DIR, as in Plan 9; `unmount /mnt` brings
   `/mnt/x` back (since 2026-12-08; a union bind, `-a` or `-b`, hides
   nothing, and neither does a bind of `/`: names bound before the root
   stay).
2. The bindings at that name are the union. Each member turns the path into
   a server name by replacing the covered part: `#t/tmp/a/greeting`.
3. The members are asked in search order whether the name exists; the first
   that has it is used. If none has it: for a create, the first `-c`
   member's name, or the refusal above when the name would be new in a
   union without one; otherwise the first member's name (the open fails
   there).
4. The server name becomes a key in Hamnix's backend table
   (`fs/vfs_mount.ad`), which routes it to the file system's code.

### Who shares what

| | Namespace of the new process |
|--|--|
| `spawn`, `rfork(RFPROC)` | the same one: a bind by either is seen by both |
| `rfork(RFPROC \| RFNAMEG)` | a copy |
| `rfork(RFPROC \| RFCNAMEG)` | empty |
| `rfork(RFNAMEG)`, `rfork(RFCNAMEG)` without `RFPROC` | the caller itself gets a copy, or an empty one |

Hamnix's shell passes `RFNAMEG` for every command it starts, so every
command would carry a copy. Hamnix Micro copies on write: a "copy" is a new
8-byte group entry that points at the same table, and the table is
duplicated only when one of its users binds or unmounts.

### What it costs (measured, `make test` part 5)

| | bytes |
|--|--|
| per thread: its group number | 4 (in the thread table; a thread's entry is 864 bytes in all) |
| namespace groups | 8 each, 32 of them: 256 bytes of static data |
| the boot namespace, 9 binds (the six of every board, the card, the network, the plumber; 7 before them) | 184 bytes of table (122) |
| ... and the card's `home` over `/home`, where there is a card and no flash home (2026-12-11) | 24 bytes more (by the rule two rows down; not measured) |
| a process that inherits its namespace (`RFNAMEG` or not) | 0 bytes of heap |
| the first bind in an inherited namespace (a private copy) | one heap block: 16 bytes of header plus the table, rounded up to 64; 224 bytes of heap for 8 binds |
| one more bind | 9 bytes + the two names + 3 (30 bytes for `/tmp/nsu` -> `#t/tmp/nsb`); the block grows by 64 bytes when it is full |
| the first `-a`/`-b` at a directory nothing is bound at | one more entry of that size, for the directory itself |
| limit of one table | 4096 bytes (about 225 short binds); 1024 on the Feather nRF52840 |

## System calls

| Nr | Call | |
|--|--|--|
| 257 | `bind(new, old, flag)` | afterwards the name `new` leads to what `old` names. The shell's `bind SRC DST` calls `bind(DST, SRC, flag)`: in Hamnix `new` is the mount point |
| 258 | `mount(srvfd, afd, old, flag, spec)` | attach the 9P server reached through descriptor `srvfd` at `old` ([`9p.md`](9p.md)) |
| 259 | `unmount(new, old)` | `new` = 0: remove everything bound at `old`. Otherwise remove the one binding of source and mount point, given in either order |
| 285 | `nslabel(op, label, to, from)` | 0: label the newest binding at `to` (`mount ... as LABEL`); 1: remove the binding with that label (`unmount LABEL`) |
| 256 | `rfork(flags)` | `RFNAMEG` 0x008, `RFCNAMEG` 0x080, above |
| 282 | `nsid()` | a number that is the same for processes sharing a namespace |

Flags: `MREPL` 0, `MBEFORE` 1, `MAFTER` 2; or-ed in: `MCREATE` 4, `MCACHE`
8 (stored, no effect, as in Hamnix), `MRDONLY` 16.

Errors are negative errno values with an error string, as everywhere in
Hamnix Micro: `bind failed: source does not resolve in this namespace` (-2),
`mount table full` (-28), `unmount failed: not mounted` (-2),
`read-only binding` (-30).

## Differences from Hamnix

* **The table.** Hamnix's `Pgrp` is a fixed 10 KB structure of 32 entries
  with two 128-byte paths each, copied whole by `rfork(RFNAMEG)`. Hamnix Micro
  packs the entries into one heap block that grows, shares it copy-on-write,
  and limits it by bytes, not entries. `fs/ns.ad` is therefore new code, not
  a copy of `chan.ad`; `fs/vfs_mount.ad` (the backend table underneath) is
  Hamnix's file, unmodified.
* **Creates in a union** are Plan 9's since 2026-12-11 (above), with its
  error text. What is left of the difference: Plan 9 asks for `-c` at
  every mount point, also one with a single thing bound at it (`bind A B`
  alone forbids creation in B there); here such a name takes creates, or
  the boot namespace and every plain `bind` and `mount` in use would need
  the flag. And a new name in a directory *below* a union with a `-c`
  member is made under that member (Plan 9: in the member that has the
  directory). Hamnix sends every create to the `-c` member, also for a
  name another member has, and to the first member when there is none.
* **Order of a union** is the order of the binds. Hamnix orders by table
  slot, which is the same until a slot freed by `unmount` is reused.
* **Directory reads merge** all members of a union (Plan 9). Hamnix lists
  the first member that has the directory, plus the mount points below it.
* **`bind` freezes its source to the member that has it.** Hamnix always
  takes the first member of the source's union, whether the name exists
  there or not.
* **`/proc/<pid>/ns` prints commands the shell reads back**
  (`bind -b '#t/tmp/a' /tmp/x`). Hamnix prints `bind /tmp/x #t/tmp/a -b`:
  mount point first, flags last, unquoted.
* **`unmount(new, old)`** takes its two names in either order; Hamnix's
  kernel wants the mount point first, the reverse of Plan 9 and of the
  shell's usage line.
* **Error returns** are negative errno values (Hamnix: -1); error strings
  hold 63 characters, so Hamnix's longer bind message is shortened.
* **Server letters** are Hamnix Micro's: there is no cpio root (`#r` is the ROM
  program table), no `#e`, `#b`, `#I`; the root of the boot namespace is
  `#t`. Hamnix's named partition stacks (`#distro`, `#by-id`), resource caps
  per namespace and the dentry cache do not exist here.
* **`/fd` names are per process**, not per namespace group as in Hamnix;
  `rfork` always copies them.
* **`rfork` is still vfork.** `ns { }` and `enter` run their block in a
  child that borrows the shell's memory while the shell waits; a child of
  `rfork` may itself `rfork` now (that is what a command inside such a
  block does).
