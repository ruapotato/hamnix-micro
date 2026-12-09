<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# A tour of Hamnix Micro

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

A session to type, about fifteen minutes, that shows what is different
about this system: files and pipes, `/proc`, a namespace of your own,
LEDs and a button as files, notes, a service, and the device's files used
from a PC over the serial cable. [`handbook.md`](handbook.md) explains
how each of these works.

## Where the output on this page comes from

**Every command and every output below is from an actual run of version
0.7 (commit `62f77a5`). None of it was typed on the real board for this
page.**

* The shell sessions were typed by a script at the **unchanged Feather
  image** (`build/feather-nrf52840/hmicro.elf`) **in Renode**, with this
  tree's model of the nRF52 UART (`tests/nrf52/renode_resc.sh`), in one
  session from boot, in the order shown.
* The PC commands in section 9 were run as `tools/hm9p.py --tcp
  HOST:PORT ...` against that same Renode session's serial socket. They
  are printed here with `--tty /dev/ttyUSB0`, which is what you type with
  a real board on a USB serial cable.
* The blocks marked **QEMU** were typed at `build/hmicro.elf` in
  `qemu-system-arm -M mps2-an500`.

Process ids and times will differ in your session.

What has been seen on the real Feather is listed in
[`boards/feather-nrf52840.md`](boards/feather-nrf52840.md). Of what this
tour does, that is: files, pipes and `/proc/version` as in step 1; a
faulting program as in step 3 (with the milestone-3 image); `bind` and
`unmount`; the blue LED and the button of step 5, by eye; notes and
`ctl` as in step 6; a 9P server mounted on the device as in step 8; and
`hm9p.py`'s `ls`, `cat`, `write`, `put` and `get` of step 9. The exact
commands of this page have not been typed there. Not confirmed on the
board: `ns { }` (step 4) and starting a service (step 7).

## 0. Getting a prompt

**On a Feather nRF52840.** Build, flash and wire it as the board page
says (a 3.3 V USB serial adapter on GND, the board's RX P0.24 and TX
P0.25; 115200 8N1). Then, for example:

```sh
picocom -b 115200 --flow x /dev/ttyUSB0      # leave with Ctrl-A Ctrl-X
```

**In QEMU**, with no hardware:

```sh
make run ADDER=/path/to/adder                # leave with Ctrl-A X, or type `halt`
```

Everything below works in QEMU as well, except where a step is marked
**Feather only**; QEMU has emulated devices of its own and an alternative
is given.

Press Enter. The prompt is `hamsh$ `. This is Hamnix's shell; `help`
lists what is there.

**On the Feather, memory is small.** Every file in `/` takes kernel
memory that programs also need to start. The tour removes its files as it
goes; if a command answers "cannot start" or "no space left", `rm` what
you made in `/tmp`.

## 1. Files and pipes

```
hamsh$ cat /proc/version
Hamnix Micro 0.7 (Adafruit Feather nRF52840 Express (Nordic nRF52840))
hamsh$ ls /
tmp
etc
home
dev
bin
proc
srv
fd
hamsh$ ls /bin | wc
38 38 198
```

`ls`, `wc` and the others are separate programs loaded from `/bin`, each
an isolated process. `/` is a RAM file system; `/bin` is a table of
programs inside the kernel image (in QEMU: 41 programs, and there is
also `/sd`, a FAT volume).

```
hamsh$ echo hello from the feather > /tmp/note
hamsh$ echo a second line >> /tmp/note
hamsh$ cat /tmp/note
hello from the feather
a second line
hamsh$ wc < /tmp/note
2 7 37
hamsh$ cat /tmp/note | tr a-z A-Z
HELLO FROM THE FEATHER
A SECOND LINE
hamsh$ ls /bin | grep e | head -3 | wc
3 3 17
```

The last line is the shell and four programs at once in 256 KB of RAM.
Their code runs from flash; each takes a few kilobytes of RAM for its
data and stack.

## 2. The kernel as files

```
hamsh$ ls /proc
version
uptime
tasks
meminfo
mounts
realtime
power
screen
keys
console
stacks
svc
5
20
```

The numbers are processes: the shell (5) and the `ls` that is listing
(20).

```
hamsh$ ps
--- /proc/version ---
Hamnix Micro 0.7 (Adafruit Feather nRF52840 Express (Nordic nRF52840))
--- /proc/uptime ---
17.48 17.40
--- /proc/tasks ---
  PID  PPID STATE PRI KIND  MEM-KB  KSTK  USTK  TIME-MS NAME
    1     0 ready   7 kern       0   132     0    17409 idle
    2     0 wait    6 kern       0    80     0        0 reaper
    3     0 wait    6 kern       0   120     0        0 led
    4     0 wait    2 kern       0  1120     0        2 init
    5     4 ready   4 proc     112  1232   832       46 hamsh
   22     5 run     4 proc       5  1288   384        2 ps
```

`ps` only prints files. Four kernel threads, the shell in a 112 KB block,
`ps` itself in 5 KB. `idle` has had the processor for 17.4 of 17.5
seconds.

```
hamsh$ cat /proc/meminfo
MemTotal:            216 kB
MemFree:              77 kB
KernelHeap:           56 kB
KernelHeapFree:       34 kB
KernelHeapPeak:       32 kB
KernelHeapBlock:      31 kB
FileData:              2 kB
KernelReserve:         8 kB
KernelStacks:         16 kB
ProgArena:           160 kB
ProgArenaFree:        43 kB
ProgArenaPeak:       128 kB
ProgArenaBlock:       27 kB
FileDataRefused:    0
KernelHeapFailed:   0
ProgArenaFailed:    0
```

Two pools: the kernel heap (kernel stacks, pipes, and the data of files
in `/`) and the program arena (one block per process). `KernelReserve` is
what files may not take, so that a program can still be started when `/`
is full.

## 3. A program that misbehaves

`ptest` is a test program. `peek` reads an address; 0x20000000 is kernel
memory.

```
hamsh$ ptest peek 20000000

*** Hamnix Micro: process 49 'ptest' ended: unprivileged access violation at 0x20000000, pc 0x000635fa, CFSR 0x00000082 ***
hamsh$ echo $status
139
```

The memory protection unit stopped it; the kernel ended that process and
nothing else. `ptest loop` computes for ever; Ctrl-C ends it:

```
hamsh$ ptest loop
^C
hamsh$ echo $status
130
```

## 4. A namespace of your own

Every process looks names up in its own table of bindings. This is the
shell's:

```
hamsh$ cat /proc/self/ns
bind '#t' /
bind '#c' /dev
bind '#r' /bin
bind '#p' /proc
bind '#s' /srv
bind '#d' /fd
```

`#t` is the RAM file system, `#c` the devices, `#r` the programs in the
image, and so on (in QEMU there is a seventh line, `bind '#f' /sd`; since
2026-12-08 every board has `bind '#c/plumb' /mnt/plumb`, the plumber, and
one with a network `bind '#c/net' /net`). The
output is a list of commands that would build the same namespace.

Make a directory with a program called `seq` in it that is really
`hello`, and put it in front of `/bin` **for one block only**:

```
hamsh$ mkdir /tmp/mybin
hamsh$ cat /bin/hello > /tmp/mybin/seq
hamsh$ seq 3
1
2
3
hamsh$ ns { bind -b /tmp/mybin /bin ; seq 3 }
hello from a loaded program
  arg: 3
hamsh$ seq 3
1
2
3
```

`ns { }` ran the block in a copy of the namespace. The bind was never
visible outside it. Without `ns { }` the bind changes the shell's own
namespace, and `/bin` becomes a *union* of two directories:

```
hamsh$ bind -b /tmp/mybin /bin
hamsh$ cat /proc/self/ns
bind '#t' /
bind '#c' /dev
bind '#r' /bin
bind '#p' /proc
bind '#s' /srv
bind '#d' /fd
bind -b '#t/tmp/mybin' /bin
hamsh$ ls /bin | wc
38 38 198
hamsh$ seq 3
hello from a loaded program
  arg: 3
hamsh$ unmount /tmp/mybin /bin
```

Still 38 names: `seq` is in both members and is listed once; the member
in front wins. Now the classic use of a union, a writable directory laid
over a read-only one. `/bin` is ROM:

```
hamsh$ echo x > /bin/scratch
echo: redirect: cannot open output file
hamsh$ bind -ac /tmp/mybin /bin
hamsh$ echo x > /bin/scratch
hamsh$ ls /tmp/mybin
seq
scratch
hamsh$ unmount /tmp/mybin /bin
hamsh$ rm /tmp/mybin/scratch
hamsh$ rm /tmp/mybin/seq
```

`-a` put `/tmp/mybin` after the ROM, and `c` says: creates go here.

A server can be used without any binding, by its `#` name (quote it: `#`
starts a comment). And `ns clean { }` starts from an empty namespace, in
which only what the block binds exists:

```
hamsh$ ls '#c'
console
null
zero
consctl
power
i2c
gpio
hamsh$ ns clean { bind '#c/gpio' /pins ; bind '#r' /bin ; ls / ; ls /pins | head -3 }
fd
pins
bin
red
blue
button
```

That block had three names in its whole world: the pins, the programs,
and the `/fd` the shell binds for the block's own output. (**Feather
only** as written; in QEMU `ls /pins` shows `0`, `1`, `2`.)

More: [`namespaces.md`](namespaces.md).

## 5. LEDs and a button as files (Feather only)

Drivers are files under `/dev`. On the Feather the files under
`/dev/gpio` are the chip's pins.

```
hamsh$ ls /dev/gpio
red
blue
button
2
3
4
5
6
7
8
10
11
12
13
14
15
26
27
28
30
40
41
42
47
hamsh$ cat /dev/gpio/blue
0
hamsh$ echo 1 > /dev/gpio/blue
hamsh$ cat /dev/gpio/blue
1
hamsh$ echo 0 > /dev/gpio/blue
hamsh$ cat /dev/gpio/button
1
hamsh$ echo 1 > /dev/gpio/red
```

On the board: `echo 1 > /dev/gpio/blue` should light the blue LED; `button` should read `0` while the user switch is held
(in Renode nobody holds it); and the red LED, which blinks once a second
as the board's sign of life, stops blinking and stays on at the first
write to `red`: from then on it belongs to whoever writes. (On the real
board the blue LED and the button have been confirmed by eye.) The numbers are header
pins by nRF pin number; [`devices.md`](devices.md) has the table.

Because `/dev` is a directory like any other, the pins can be given a
second name:

```
hamsh$ bind '#c/gpio' /led
hamsh$ echo 1 > /led/blue
hamsh$ cat /dev/gpio/42
1
hamsh$ unmount /led
hamsh$ echo 0 > /dev/gpio/blue
```

(Pin 42 is P1.10, the blue LED's pin by number.)

**QEMU** has eight emulated pins instead, with 2 wired to 3, and an
emulated temperature sensor:

```
hamsh$ ls /dev/gpio
0
1
2
3
4
5
6
7
hamsh$ echo 1 > /dev/gpio/2
hamsh$ cat /dev/gpio/3
1
hamsh$ echo 0 > /dev/gpio/2
hamsh$ cat /dev/gpio/3
0
hamsh$ cat /dev/model/gpio
0 in 0
1 in 0
2 out 0
3 in 0
4 in 0
5 in 0
6 in 0
7 in 0
hamsh$ cat /dev/sht4x/temperature
-45.000
```

(-45.000 is what the emulated sensor reports until something is written
to `/dev/model/sht4x`; see [`devices.md`](devices.md).)

## 6. Notes: talking to a running process

A note is a short text posted to a process by writing to a file. Start a
program that loops, in the background, and look at it:

```
hamsh$ ptest loop &
[1] 51
hamsh$ ps
--- /proc/version ---
Hamnix Micro 0.7 (Adafruit Feather nRF52840 Express (Nordic nRF52840))
--- /proc/uptime ---
68.34 64.83
--- /proc/tasks ---
  PID  PPID STATE PRI KIND  MEM-KB  KSTK  USTK  TIME-MS NAME
    1     0 ready   7 kern       0   132     0    64837 idle
    2     0 ready   6 kern       0    80     0        0 reaper
   51     5 ready   4 proc      24  1288   340     1252 ptest
    4     0 wait    2 kern       0  1120     0        2 init
    5     4 ready   4 proc     112  1520   832      188 hamsh
   52     5 run     4 proc       5  1288   384        1 ps
```

(The `led` thread is gone: it ended when step 5 wrote to
`/dev/gpio/red`.) Use the process id your shell printed in place of 51.
`ctl` takes `stop`, `start` and `kill`:

```
hamsh$ echo stop > /proc/51/ctl
hamsh$ ps
...
   51     5 stop    4 proc      24  1288   340     2482 ptest
...
hamsh$ echo start > /proc/51/ctl
hamsh$ echo kill > /proc/51/note
hamsh$ jobs
[1]+ Done ptest loop
```

(Of the second `ps` only the line that changed is shown.) `kill` ends any
process. Any other text is a note too, and a program can catch it.
`notetest catch` installs a handler and computes until a note arrives:

```
hamsh$ notetest catch &
[2] 56
hamsh$ echo hello > /proc/56/note
notetest: note 'hello'
[2]+ Done notetest catch
```

A process without a handler is ended by a note. Ctrl-C is the note
`interrupt`. More: [`notes.md`](notes.md).

While nothing runs, the processor sleeps and the 1000 Hz tick is stopped:

```
hamsh$ idlestat 3
idlestat, tickless: 3001 ms, of them idle 3000
  processor wake-ups from sleep: 4.9 per second (15)
  tick interrupts taken:         0.3 per second (1)
  ticks skipped asleep:          999.6 per second (3000)
  context switches:              10.3 per second (31)
```

(Renode's count of wake-ups. No current has been measured on a board.)

## 7. A service

The shell supervises services. A definition is a file of `key: value`
lines:

```
hamsh$ mkdir /etc/services.d
hamsh$ echo "name: nap" > /etc/services.d/nap.svc
hamsh$ echo "ns: init" >> /etc/services.d/nap.svc
hamsh$ echo "exec: /bin/sleep 100" >> /etc/services.d/nap.svc
hamsh$ echo "restart: on-failure" >> /etc/services.d/nap.svc
hamsh$ svc start nap
hamsh$ svc status
nap  state=running  ns=init  pid=58  restart=on-failure  restarts=0  uptime=1s  exec=/bin/sleep 100
```

The kernel keeps a copy of that record as a file, and a control file that
any process can write a request to:

```
hamsh$ ls /proc/svc
ctl
nap
hamsh$ cat /proc/svc/nap
nap  state=running  ns=init  pid=58  restart=on-failure  restarts=0  uptime=3s  exec=/bin/sleep 100
hamsh$ echo "stop nap" > /proc/svc/ctl
hamsh$ svc status
nap  state=stopped  ns=init  pid=0  restart=never  restarts=0  exec=/bin/sleep 100
```

(Wait a second or two between the `echo` and the `svc status`: the shell
takes requests from the mailbox when it is at its prompt.) More:
[`services.md`](services.md).

## 8. 9P: one program serving files to another

`exportfs` is a file server that is an ordinary program. It posts itself
in `/srv`; `mount` attaches it at a name; from then on everything below
that name is 9P requests to it.

```
hamsh$ mkdir /tmp/ex
hamsh$ echo one > /tmp/ex/a
hamsh$ exportfs -s ex /tmp/ex &
[3] 62
hamsh$ ls /srv
ex
hamsh$ mount /srv/ex /n/ex
hamsh$ ls /n/ex
a
hamsh$ cat /n/ex/a
one
hamsh$ echo written through 9P > /n/ex/new
hamsh$ cat /tmp/ex/new
written through 9P
hamsh$ cat /proc/self/ns
bind '#t' /
bind '#c' /dev
bind '#r' /bin
bind '#p' /proc
bind '#s' /srv
bind '#d' /fd
mount /srv/ex /n/ex
```

There was no `/n` before; the namespace supplies it. The file written
through the mount is in the directory the server exports. Unmount, and
remove the posted name; the server sees its connection close and ends:

```
hamsh$ unmount /n/ex
hamsh$ rm /srv/ex
hamsh$ jobs
[3]+ Done exportfs -s ex /tmp/ex
hamsh$ rm /tmp/ex/new
hamsh$ rm /tmp/ex/a
hamsh$ rm /tmp/ex
```

## 9. The device's files from the PC

The same server can speak over the console's own serial line. Leave the
terminal program (the PC tool needs the port to itself) with the device
at its prompt. `tools/hm9p.py` types `exportfs /dev/console` at the
shell, speaks 9P, and gives the console back when it is done. It needs
only Python 3.

```
$ tools/hm9p.py --tty /dev/ttyUSB0 ls /dev -- cat /proc/version
-        0 console
-        0 null
-        0 zero
-        0 consctl
d        0 power
d        0 i2c
d        0 gpio
Hamnix Micro 0.7 (Adafruit Feather nRF52840 Express (Nordic nRF52840))
```

Several commands in one session are separated by a lone `--`. Switch the
blue LED from the PC and read it back, and read the button
(**Feather only**):

```
$ tools/hm9p.py --tty /dev/ttyUSB0 write /dev/gpio/blue 1 -- cat /dev/gpio/blue -- cat /dev/gpio/button
1
1
```

Pull the file from step 1, push a file, list `/tmp`:

```
$ echo written on the PC > from-pc.txt
$ tools/hm9p.py --tty /dev/ttyUSB0 get /tmp/note note-from-feather.txt -- put from-pc.txt /tmp/from-pc -- ls /tmp
-       37 note
d        0 mybin
-       18 from-pc
$ cat note-from-feather.txt
hello from the feather
a second line
```

A program can be pulled out of the device's `/bin` as well:

```
$ tools/hm9p.py --tty /dev/ttyUSB0 get /bin/hello hello-from-feather -- stat /bin/hamsh
hamsh mode 555 length 168644 qid.path 0x2016
$ cmp hello-from-feather build/feather-nrf52840/user/hello && echo identical
identical
```

Back in the terminal program, the shell is where it was, the LED file
still reads 1, and the file from the PC is there:

```
hamsh$ cat /dev/gpio/blue
1
hamsh$ cat /tmp/from-pc
written on the PC
hamsh$ cat /proc/console
mode:               0
bytes_in:           3109
rx_interrupts:      2965
ring_peak:          37
sender_held_off:    0
dropped:            0
uart_overruns:      0
uart_other_errors:  0
uart_bytes_lost:    0
uart_resyncs:       0
wire_sessions:      4
wire_timeouts:      0
wire_orphaned:      0
held_bytes:         0
held_dropped:       0
```

`wire_sessions: 4` are the four `hm9p.py` runs. On a real board
`uart_overruns`, `uart_bytes_lost` and `dropped` are the numbers to look
at after any transfer; they should be 0.

**QEMU.** There the tool starts the emulator itself and talks to its
standard input and output (run from the firmware directory, after
`make`):

```
$ tools/hm9p.py --cmd "qemu-system-arm -M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -device loader,file=build/sd.img,addr=0x20200000 -kernel build/hmicro.elf" ls /dev -- cat /proc/version -- write /dev/gpio/2 1 -- cat /dev/gpio/3
-        0 console
-        0 null
-        0 zero
-        0 consctl
d        0 power
d        0 i2c
d        0 model
d        0 sht4x
d        0 gpio
-        0 eia1
d        0 screen
-        0 keys
Hamnix Micro 0.7 (QEMU mps2-an500)
1
```

If the tool is killed or the cable pulled in mid-session, the device
takes its console back by itself after 30 seconds of silence. More,
including the other direction (a PC's directory mounted on the device,
QEMU boards only): [`9p.md`](9p.md).

## Where to go from here

* `vi /tmp/x` is Hamnix's editor; `:q!` leaves it.
* `cat /proc/stacks`, `cat /proc/power`, `help`.
* `halt` restarts the system (and ends a QEMU run).
* Write a program: the README, "Writing a program".
* How it all works: [`handbook.md`](handbook.md).
