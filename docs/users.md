<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Users and permissions: the host owner and `none`

Since 2026-12-12. Until then there was one user: every process could read
and write every file, end every process and stop the system, and a remote
login was the owner.

Status: **emulator-tested only; no outside review.** This is the Plan 9
model at its smallest, on chips without an MMU. Read "What is not
protected" before relying on it.

## The model

There are **two users**.

* The **host owner** is the user of the console, of flick and of
  everything the boot starts: init, the boot shell, the services, netd.
  Its name is `hmicro` (`cat /dev/hostowner`; what `ls -l` has always
  shown).
* **`none`** owns nothing and is let in almost nowhere: it is what a
  remote login is when its key says so. All logins as `none` are the same
  user: they can read each other's files in `/tmp` and end each other's
  processes.

There is no root, no setuid, no groups, no password, and no named users
beside these two (see the decisions at the end).

**Every process has a user**, its parent's. `cat /dev/user` says which.
**Becoming `none` is one-way**, Plan 9's way:

```
hamsh$ echo none > /dev/user        # this shell is none from here on, and what it starts
hamsh$ cat /dev/user
none
```

`newshell none` starts a shell as `none` (no password: anybody may
become `none`). Nothing else can be written to `/dev/user`, and nothing
turns `none` back into the owner. A process that becomes `none` gets a copy of its namespace for
itself (so that what it binds afterwards is not seen by the owner's
processes it shared a namespace with) and keeps what it has open: the
check is made when a file is opened, as everywhere.

**Every file has an owner and a mode**, the nine bits `ls -l` shows.
There are no groups: a user's group is that user alone, so the middle
three bits say nothing beyond the first three. The rule is one line
(`kernel/user.ad`, `user_may`):

> the file's owner needs the owner's bits; anybody else needs the others'.

It holds for the host owner too: it is not a superuser. A file of
`none`'s that others may not read, the owner cannot read or write. Two
things the owner can always do: act on any process through `/proc` (end
it, stop it, look into it), as Plan 9's host owner can; and **remove any
file or empty directory**, whoever owns it and wherever it is (the
machine's memory and flash are the owner's to clear: `rm -r /tmp/*` works
on what `none` left behind).

What is checked, and where (all of it in `fs/hvfs.ad`: `_may`,
`_may_parent`; the rule in `kernel/user.ad`):

| Operation | Needs |
|--|--|
| open for reading; run a program | read permission on the file (a program needs no `x`: what makes a file a program is its note, handbook 5.4) |
| open for writing, truncating, appending | write permission on the file |
| create a file or directory | write permission on the directory it goes into |
| remove, rename | write permission on the directory; and, unless the caller owns the directory, the name must be the caller's own (in `/tmp`, which everybody may write, nobody removes or renames another user's file). The host owner removes any name |
| list a directory | read permission on the directory (of a union directory: the members the caller may read) |
| `chmod MODE FILE` | being the file's owner |
| `stat`, `cd` | nothing |

A file's owner and mode **are what its stat record says**: the check asks
the same function `ls -l` asks, so what is listed is what is enforced.

## Which files have what

| Where | Owner and mode |
|--|--|
| memory (`/tmp`, `/etc`, `/home` in memory, the rest of `/`) | each file has its own: the user who made it; `rw-r--r--` for a file, `rwxr-xr-x` for a directory; `chmod` changes it. `/tmp` is `rwxrwxrwx`; everything else the boot makes is the owner's |
| the flash file system (`/n/flash`, and `/etc`, `/home` on it) | each file has its own, kept in its record (two bytes that were zero: [`flash.md`](flash.md)). **A file written before 2026-12-12 has none: it is the owner's, `rw-------`** (a directory `rwxr-xr-x`), so nothing on an existing chip opens up to `none` by itself; `chmod 644 FILE` as the owner where `none` should read |
| the card (`/sd`: FAT) | **FAT cannot hold owners or modes. The whole card is the host owner's: `rw-------`, `rwx------`.** `none` cannot read, list, write or run anything on it |
| `/bin` (the programs in the image) | the owner's, `r-xr-xr-x`: everybody reads and runs them |
| `/dev` | the owner's, `rw-------`, except the files everybody needs: `null`, `user`, `wctl` (`rw-rw-rw-`); `zero`, `ticks`, `time`, `timezone`, `random`, `hostowner` (`rw-r--r--`). So `/dev/flash*`, `/dev/draw`, `/dev/screen`, `/dev/audio`, `/dev/kmesg`, the console, GPIO, I2C, USB and the card's block device are the owner's alone; `none` reads the clock and cannot set it |
| `/proc/N/*` | the process's user's. `note` `--w-------`, `ctl` `rw-------`, `mem`, `syscall`, `fd` `r--------`; `ns` and `threads` `r--r--r--`. The host owner counts as every process's user here |
| `/proc/*` (the system's) | `r--r--r--`; `realtime` and `power` are written by the owner; `keys`, `prof` and `svc/ctl` are the owner's alone |
| `/srv/NAME` | the user's who posted it, `rw-------`: a posted connection (the network's, a mounted PC's) is not somebody else's to mount |
| a 9P mount (`/net`, `/n/host`, `/mnt/term`, any `mount`) | the user's who mounted it, and nobody else's. The files' own modes are the server's business; the kernel does not interpret them. So **`none` has no network** (`/net` is the owner's mount) and does not see a PC directory the owner mounted |
| `/fd/N` | the calling process's own names |

For the files the kernel makes up (devices, `/proc`, `/bin`, `/fd`) the
host owner is not held to the bits: they describe the file, and the file
itself refuses what it cannot do, with its own words ("read-only file
system").

## System calls

Beside the file checks (`kernel/syscall.ad`):

* `halt`, `suspend`, the service supervisor (`svc`, `init N`,
  `/proc/svc/ctl`): the host owner only.
* `setpgid` on another process: the same user, or the host owner.
* `waitpid`, `waitpid_jc` (collecting a process and its exit code): the
  same user, or the host owner. (Until 2026-12-24 `none` could collect
  the owner's processes: the owner's shell then found its job gone.)
* `tcsetpgrp` (whose group Ctrl-C at the console goes to): changes
  nothing unless the host owner calls it.
* A byte written to the console past the descriptors (`putc`): dropped
  unless the host owner sends it.
* `fdbind`: the console is bound only by the host owner, or by a process
  that holds it already. A device file or a memory file bound at an `/fd`
  name is checked against the file's mode **at every read and write**
  through the name (the bind takes a number, and a number can be
  guessed; a file opened for reading could be bound and then written).

## Logins: a key decides

`/etc/ssh/authorized_keys` (ssh's server, `cpu -R`, `exportfs -a` all
read it) names the user of each key:

```
ssh-ed25519 AAAA... david@pc               # the host owner, as before
user=none ssh-ed25519 AAAA... a-guest      # the user none
```

A line that starts with the key's type logs in as the owner: **every
existing file works as before**. `user=none` in front makes the login
`none`. Any other word in front makes the line let nobody in (as before).
The first line that holds the key decides. The user name the caller gives
(`hamnix@`) is not looked at.

* **ssh**: the session's shell (or command) is started as `none`; if the
  process cannot become `none` there is no session. Its home is `/tmp`.
* **`cpu -R`**: the session is `none`'s, and the caller's own tree at
  `/mnt/term` is mounted by it as `none` (after the device proved itself
  to the caller with its own key, which `none` could not read).
* **`exportfs -a`** (9P over the network, `hm9p.py --net`): the
  connection is served as the user of the first key it accepted; for
  `none` the server process becomes `none` before it serves anything. A
  second key of another user on the same connection is refused.
* 9P through ssh (`hm9p.py --ssh`) is an ssh command: `none`'s if the key
  is.
* **scp and sftp** (the ssh server's `sftp` subsystem, `sftpd`,
  [`net.md`](net.md) 2b): the same; `none` copies into and out of `/tmp`
  and reads what everybody may read.

The private keys in `/etc/ssh` (`host_ed25519`, `id_ed25519`) are made
`rw-------` before the key is written into them, when ssh or the 9P
programs make them. **A key file you put there yourself** (`cp`, `echo`)
is `rw-r--r--` like every new file: `chmod 600` it (`scp` gives a new file
the mode of the PC's file, after a moment of `rw-r--r--`). `authorized_keys`
and `/etc/ssh` itself are the owner's to write.

## What `none` can and cannot do

Can: run the programs of `/bin`; read what is world-readable (`/etc/passwd`,
`/proc/tasks`, the clock); make, write and remove its own files in `/tmp`;
change its own namespace; end its own processes.

Cannot (each is tested, `tests/users/users_test.py`): read or write the
owner's files that are not world-readable, or any file on the card; write
anything outside `/tmp`; remove or rename the owner's files in `/tmp`;
read `/etc/ssh/host_ed25519`, write `authorized_keys`; open
`/dev/flash*`, the screen, the console, `kmesg`; set the clock or the
zone; end, stop, trace or read the memory of the owner's processes; stop
or suspend the system; start or stop a service or change the runlevel;
use the network or the owner's mounts; mount what the owner posted in
`/srv`.

## The MPU: what it gives and what it does not

These chips have no MMU. They have a memory protection unit, and the
kernel uses it for every program (`kernel/mpu.ad`, handbook 5.2):

* **Gives.** A process can touch its own block of RAM (code, data, stack),
  its pieces of memory beyond the block if it has any (the second segment is one), and, on a board whose programs run
  from flash, the window of `/bin` (read-only). Nothing else: not the
  kernel's memory, not another process's, not a device register, not the
  RAM the QEMU boards' flash and card live in, and not the Teensy's flash
  file system region (`0x607C0000`..`0x607FEFFF` is outside the `/bin`
  window: `tests/imxrt/check_mpu_flashfs.py` checks that on the linked
  image). So a program of `none`'s reaches files only through system
  calls, where the checks are.
* **Does not give.** Anything inside a process (its code is writable by
  itself). Anything against a kernel bug: one wrong check or one bad
  pointer accepted from a program and the process has everything, and
  nothing here has had an outside review. Anything against hardware: a
  card is read in any PC; the flash chip, keys included, is read with a
  debug probe or PJRC's loader. Keys are not encrypted at rest.

## What is not protected

Every path known not to be covered:

1. **Running out.** No quotas. `none` can fill `/tmp` (which is kernel
   memory), start processes until the table is full, take every pipe,
   namespace group, `/srv` slot and 9P connection, and spin the
   processor. A login as `none` can make the device useless until the
   owner ends its processes.
2. **Directories are not searched.** Only the file's own mode is asked
   (and the directory's for listing, creating and removing). A file whose
   mode allows reading is read by its name even inside a directory that
   may not be listed. Protect the file, not its directory.
3. **Names and sizes.** `stat` needs no permission: whether a name
   exists, its size and date, also on the card and in directories that
   cannot be listed. `/proc/tasks`, `/proc/N/ns`, `/proc/N/threads`,
   `/proc/meminfo`, `/proc/9p`, `/proc/svc/*` are world-readable: `none`
   sees what runs and how the owner's namespaces are built.
   `fdslot_kind` and `fdslot_arg` answer for any process (what kind of
   thing is at its `/fd` names, not the thing).
4. **What is open stays open.** A process that becomes `none`, and a
   child that inherits pipes and open files from an owner's process,
   keeps using them. The programs that let callers in (ssh, cpu,
   exportfs) become `none` before they start or serve anything for the
   caller; a shell that becomes `none` at the console keeps the console.
5. **`none` is one user.** Two logins as `none` are not protected from
   each other, and `none`'s history file is `/tmp/.hamsh_history`.
6. **The card and 9P mounts are all or nothing**: the owner's (or the
   mounter's), whole. The modes a 9P server reports are not enforced by
   the kernel; the server sees every request as the kernel's one
   connection.
7. **Listeners without authentication** (`exportfs` without `-a`, a
   program of your own behind `listen` in `/etc/net.conf`, `httpd -o`)
   run as the host owner for whoever calls. `httpd` without `-o` becomes
   `none` first ([`net.md`](net.md) 2b).
8. **A new file is `rw-r--r--` for a moment** before a `chmod` narrows it
   (there is no mode argument to create, no umask). The key files are
   made empty, narrowed, then written.
9. **The flash record of a file written by an older system** has no
   mode: it counts as the owner's, private. An older system that reads a
   chip written by this one ignores the modes.
10. **`fstat`** (the stat of an open descriptor) reports a nominal mode
    for flash and card files, not the record's. Nothing is decided by it.
11. **Timing, and the shared random pool**: not considered.

## Tests

`tests/users/users_test.py` (`make test` and `make test-m4`, section 11i;
65 checks):
the owner's listings (true modes), then a shell that becomes `none` at
the console tries each forbidden thing and is refused with "permission
denied" (or the call's own refusal), while what it may do works (a
redirection the shell cannot open says "redirect: cannot open output
file: permission denied", `ls` "ls: /sd: permission denied": 2026-12-12,
until then "cannot open output file" and "listdir failed"); `usertest`
(a program in `/bin`) tries the system calls a shell cannot: halt,
suspend, the supervisor, setpgid, `/proc/PID/*`, a memory file opened for
reading and written through an `/fd` name, every device number bound at an
`/fd` name; afterwards the owner's files, process and system are as they
were, and the owner removes `none`'s files and ends its process. The flash
file system's owners and modes across a restart, `chmod`, and a chip
written before modes existed. `tests/9p/net9p_test.py` (the M7 board and
the Teensy's image): a key with `user=none` logs in over ssh, over 9P
(`hm9p.py --net`) and over `cpu` as `none` and is refused the host key,
`authorized_keys` and `halt`; the owner's key behaves as before.

## Decisions taken (and what was left out)

* **Two users, no named users.** The task allowed "none or a named
  user"; named users need a user table in the kernel, owners by name on
  the flash, and a way for the owner to hand out an identity (Plan 9's
  `/dev/caphash`). None of it is needed for "a remote login that is not
  the owner".
* **The host owner's name is `hmicro`** (what stat always said);
  `/etc/passwd` still calls uid 1 `live` (Hamnix's line, used for the
  home directory only).
* **The card is the owner's alone**, rather than world-readable.
* **`none` has no network.**
* **A flash file from before has mode `rw-------`**, rather than
  `rw-r--r--`: private keys written by an older system are on such
  chips.
* **No directory search permission** (item 2 above).
* **"Sticky" everywhere**: a name is removed or renamed by its owner or
  the directory's, in every directory, not only `/tmp`.
* **The host owner removes anything** (but reads and writes only what the
  modes allow): otherwise a directory `none` made in `/tmp` could not be
  cleared.
* **`kill` in the shell** now says "permission denied" with status 1 for
  another user's process (it was silent, status 0, for every failure).
