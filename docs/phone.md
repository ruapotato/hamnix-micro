<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# The phone

Status (2026-12-15): **emulator only, all of it.** The hack tablet is to
become a phone prototype: an LTE modem with VoLTE on a serial line, calls
and text messages (David, 2026-12-14). The modem is to be a **Quectel
EG25-G Mini PCIe card** (its voice version; David, 2026-12-15): it is not
here yet, and nothing is wired. What is here was built and tested against
an emulated modem (section 9) that follows Quectel's manuals where they
say something, and guesses, marked as guesses, where they do not. What the
real module has to confirm is in section 8; **section 13 is the first day
with it**, step by step.

```
hamsh$ phoned &                          # owns the modem's line, serves /srv/phone
hamsh$ phone                             # the status and the call now
modem ready
model SIMCOM_SIM7600G-H
sim ready
reg home
operator T-Mobile
signal 4 -73 dBm
volte yes
battery - 3950 mV
unread 0
state idle
hamsh$ phone dial +15551234567           # ... phone hangup, phone answer
hamsh$ sms +15551234567 running late     # waits for the network: "sent"
sent
hamsh$ sms                               # the messages
1 *< +15551234567 ok, see you at 8
2  > +15551234567 running late
hamsh$ mkdir /phone ; mount /srv/phone /phone ; cat /phone/call
```

In flick: the **Phone** and **Messages** tiles (section 6), and a call that
comes in takes the screen from whatever is on it.

## 1. The pieces

```
 modem --UART, AT commands--> /dev/eia2 --> phoned --9P, /srv/phone--> /phone/ctl status call event log
 (emulated: tests/phone/modem.py)           |  lib/phone/at.ad  the AT state machine          sms/log send ctl
                                            |  lib/phone/pdu.ad SMS PDUs                          ^
                                            +--> /home/phone/sms.log, calls.log                   |
                                            +--> /mnt/plumb/send "notify ..." --> flick     phone, sms, flick's
                                                                                            Phone and Messages
```

| Piece | File | |
|--|--|--|
| the phone's file server | `user/progs/phoned.ad` | user space, as netd is the network's: one process, one more thread that reads the serial line |
| the AT state machine | `lib/phone/at.ad` | no input or output of its own: bytes and the time in, bytes and events out; the same code runs on the PC in the tests |
| SMS PDUs | `lib/phone/pdu.ad` | 3GPP TS 23.040, the alphabets of TS 23.038; text is UTF-8 on this side |
| the files from a program's side | `lib/phone/client.ad` | mounts `/srv/phone` at `/phone` when it is not there; used by the tools and flick |
| `phone`, `sms` | `user/progs/phone.ad`, `sms.ad` | the shell's tools |
| flick's apps | `lib/flick/phone.ad`, `lib/flick/msgs.ad` | section 6 |
| the modem's line on the Teensy | `/dev/eia2`, `/dev/eia2ctl`: `drivers/tty/lpuart_eia.ad` on LPUART5 (`boards/teensy41/modem.ad`) | interrupt-driven, with rings; RTS/CTS, DTR, RI, reset and the supply as words of the ctl file (section 3a); model-tested, no modem wired |
| the modem's line on the QEMU boards | `/dev/eia2`: `drivers/tty/cmsdk_eia.ad` on UART3 | polled |

Nothing of it is in the kernel but the Teensy's serial line (section 3a),
which touches no pin until it is used. A board without a modem pays for
three programs in `/bin` and that driver's code (section 11) and nothing
else: phoned is started by its user, or by the boot shell where a modem's
line is configured (section 3b), and by nothing where it is not.

## 2. The files

`phoned` posts its 9P connection as `/srv/phone`. A namespace that wants the
files mounts it (`mount /srv/phone /phone`, after `mkdir /phone`); `phone`,
`sms` and flick do that for themselves.

| File | Read | Write |
|--|--|--|
| `/phone/ctl` | the list of commands | one command a write (below); a command that cannot be done fails with the reason as the write's error (`echo dial 1 > /phone/ctl` prints it) |
| `/phone/status` | the modem and the network, a `key value` line each (below) | |
| `/phone/call` | the call now (below) | |
| `/phone/gps` | where the tablet is, by the modem's satellite receiver (`gps on` in `ctl`; section 8): one line, `fix LAT LON ALT HDOP TIME` (degrees with five decimals, south and west negative; metres above the sea; the horizontal dilution of precision; seconds since 1970 UTC, 0 unknown), `nofix`, or `off`. The modem is asked when the file is read from its start, and the read waits for its answer; a read within 5 s of an answer gets that answer; nothing is asked while the receiver is off | |
| `/phone/data` | the data connection's bytes, while it is connected (section 10a): pppd's | the same; one opener |
| `/phone/event` | **waits** until something happens, then gives one line (below); a reader gets what happened since it opened the file, eight events back at most | |
| `/phone/log` | the calls made, taken and missed, a line each, oldest first: `TIME KIND NUMBER SECONDS` | |
| `/phone/sms/log` | every message, a line each, oldest first: `ID FLAG TIME NUMBER TEXT` | |
| `/phone/sms/send` | | `to NUMBER`, a newline, the text: the message is queued and sent. One write is one message |
| `/phone/sms/ctl` | | `read ID`, `seen NUMBER` (every unread message of that number is read), `delete ID`, `forget NUMBER` (every message of that number) |
| `/phone/sms/threads` | the conversations, the newest first, 24 at most: `NUMBER UNREAD ID FLAG TIME TEXT`, the last four of its last message (TEXT its first 48 bytes) | |
| `/phone/sms/thread` | where the messages of the number last written here begin in `sms/log`: a decimal number a line, the oldest first, the last 128 | a number: its conversation is looked up (section 5a) |
| `/phone/at` | the answer to the last command written here, the modem's own lines | any AT command (120 characters): for the first days with a modem (`phone at 'AT+QNWINFO'`). The answer is there when the event `at` has come |

**`/phone/ctl`**

| Line | Does | AT command |
|--|--|--|
| `dial NUMBER` | a voice call; digits, `*`, `#`, a leading `+` | `ATD<number>;` |
| `answer` | takes the call that rings. With a call up and another waiting: ends the one and takes the other | `ATA`; `AT+CHLD=1` |
| `hangup` | ends the call, or declines the one that rings. With another waiting, only the call that is up ends, and the other then rings as a call does | `AT+CHUP` (`ATH` if that is refused); `AT+CHLD=1<n>` |
| `decline` | sends away the call that waits beside the call; without one, as `hangup` for a call that rings | `AT+CHLD=0` |
| `seen` | the missed calls have been looked at: `missed` in the status is 0 again, and a line of the call log says when | |
| `mute on\|off` | the microphone, at the modem | `AT+CMUT=1\|0` |
| `speaker on\|off` | noted in `/phone/call`; with `audio on` also the modem's own switch (section 8) | vendor's |
| `volume N` | how loud the other side is, 0 to 5, at the modem | `AT+CLVL=<n>` |
| `dtmf KEYS` | tones during a call: `0-9 * # A-D` | `AT+VTS=<key>` each (`AT+VTS="<key>"` for Quectel) |
| `airplane on\|off` | the radio off and on; the modem and its SIM stay awake | `AT+CFUN=4\|1` |
| `power off` | the modem powers down (it leaves the network first), and a second after it has said so its supply is switched off, where the board can (section 3a). A modem without such a command: the radio off, `AT+CFUN=0` | Quectel `AT+QPOWD=1`, SIMCom `AT+CPOF` |
| `power on` | the supply on and a pulse on the reset line, where the board has them; the modem is found and set up again | (`AT+CFUN=1` after `AT+CFUN=0`) |
| `restart` | the modem restarts | `AT+CFUN=1,1` |
| `volte on\|off\|auto` | VoLTE forced on, forced off, or as the carrier profile says; kept by the modem, in force after `restart` (Quectel only) | `AT+QCFG="ims",1\|2\|0` |
| `profile NAME\|auto` | the carrier profile (an "MBN file", `Commercial-TMO_VoLTE`), or the modem's own choice by the SIM; in force after `restart` (Quectel only) | `AT+QMBNCFG="AutoSel",0`, `"Deactivate"`, `"Select","NAME"`; `"AutoSel",1` |
| `gps on\|off` | the modem's satellite receiver; it stays as asked across a restart of the modem; `/phone/gps` says where it is (Quectel only) | `AT+QGPS=1`, `AT+QGPSEND` |
| `ussd CODE` | a code for the network (`*100#`); its answer is an event and a notification | `AT+CUSD=1,"<code>",15` |
| `pin CODE` | the SIM's PIN | `AT+CPIN="<code>"` |

**`/phone/status`**

```
modem ready            ready | starting (being found or set up) | absent (no answer) | off (power off)
model Quectel, EG25    what ATI says (its first two lines)
sim ready              ready | absent | pin | unknown
reg home               home | roaming | searching | denied | none | unknown   (+CREG and +CEREG: either saying "registered" is enough)
operator T-Mobile      (+COPS; - when not registered)
signal 4 -73 dBm       bars 0..4 and the level +CSQ stands for; "0 unknown" without service
volte yes              yes | no | unknown: the vendor's own question (section 8)
battery 87 3950 mV     percent and millivolts as +CBC gives them (the modem's supply); "-" for what it does not give; unknown
airplane off           on | off
store ok               ok | full: the modem's own message store (a message that cannot be kept here stays there)
profile Commercial-TMO_VoLTE   Quectel only: the carrier profile that is selected (- when none is)
pcm 3,0,0,4,0,0,1,1    Quectel only: the digital audio interface, AT+QDAI?'s answer (section 7); - when the card has none
gps off               Quectel only: the satellite receiver, on or off (gps on in ctl; /phone/gps)
unread 2               messages in the log that were not read
missed 1               calls missed since `seen` was last written to ctl
```

**`/phone/call`**

```
state active           idle | dialing | alerting (the other side rings) | ringing (a call comes in) | active
number +15551234567    - when the caller's number is withheld
dir out                out | in
secs 42                since it was answered (active), else since it began
mute off
speaker off
waiting +15558887777   only while a second call waits beside this one (- when its number is withheld)
```

and while there is no call, `state idle` and `last WHY`: how the last one
ended (`ended`, `hung up`, `busy`, `no answer`, `no carrier`, `missed`,
`declined`, `failed`, `no answer from the modem`, `modem restarted`,
`airplane mode`, `power off`). `state held` is a call the other side or
the network put on hold: this side holds none (section 12).

**`/phone/event`**, a line a read:

```
call ringing +15551234567     call dialing N, call alerting N, call active N, call idle N: /phone/call changed
sms in 12 +15551234567        a message arrived: its ID and sender
sms queued 13 +15551234567    a message was written to send
sms sent 13                   ... the network took it
sms failed 13 the network refused it: +CMS ERROR 500
call waiting +15558887777     a second call waits beside the call (its end is a line of /phone/log: missed or declined)
status                        /phone/status changed
ussd Your balance is 12.34    the network's answer to a code
clock set                     the system's clock was set from the network's time
at                            the answer to the command written to /phone/at is there
```

**The call log**, `/phone/log`: `TIME KIND NUMBER SECONDS`, TIME the second
the call began (since 1970, ten digits; zeros while the system's clock is
not set), KIND `out`, `in`, `missed` (the caller gave up) or `declined`
(hung up here while it rang), SECONDS how long it was connected. A line
whose KIND is `seen` (`1797266100 seen - 0`) is no call: the missed calls
before it have been looked at.

```
1797265812 out +15551234567 75
1797266001 missed +15557654321 0
```

**The messages**, `/phone/sms/log`: `ID FLAG TIME NUMBER TEXT`. ID is six
digits, counted up; FLAG one character: `u` came in, unread; `r` came in,
read; `q` waits to be sent; `s` sent; `f` was not sent; `d` deleted. TIME
is the service centre's time stamp of a message that came (UTC), the
system's clock for one that was written here. TEXT is the whole message
in UTF-8 on one line: a newline in it is written `\n`, a backslash `\\`.

```
000012 u 1797265800 +15551234567 ok, see you at 8
000013 s 1797265900 +15551234567 running late
```

The flag is the one byte that ever changes (column 8 of its line): the
files are otherwise only added to.

## 3. phoned

```
phoned [-c FILE] [-d DEVICE] [-s DIRECTORY] [-p POLL_MS] [-w PART_WAIT_MS] [-a]
```

Its settings are a file's, **`/etc/phone.conf`**, or without one the
card's **`/sd/etc/phone.conf`** (the Teensy's `/etc` is memory until its
flash has an `etc`: [`services.md`](services.md)); `-c FILE` names
another. A `key value` line each, `#` for a comment; the options, kept
from before there was a file, come after it.

| `phone.conf` | Option | |
|--|--|--|
| `device /dev/eia2` | `-d` | the modem's serial line; `/dev/eia2` if not given |
| `vendor quectel` | | `quectel`, `simcom`, `generic`, or `auto` (the default: as `ATI` says) |
| `store DIR` | `-s` | where the two stores are kept. If not given: `/n/card/phone` when the card's own file system is mounted at `/n/card` ([`fs.md`](fs.md) section 9), else `/home/phone` (which is the card's `/sd/home/phone` where there is a card, and memory where there is none) |
| `poll SECONDS` | `-p` (ms) | how often signal, registration, operator, battery and VoLTE are asked for. If not given: every 15 s of a modem that reports nothing by itself, every 300 s of one that does (section 4) |
| `partwait SECONDS` | `-w` (ms) | how long the missing parts of a long message are waited for: 300 s |
| `audio on` | `-a` | the vendor's audio commands are sent (section 8); off, because where the call's sound goes is not decided (section 7) |
| `baud N`, `flow on` | | written to the line's ctl file (section 3a) before the modem is looked for; the modem's own rate and flow control are set by hand (`AT+IPR`, `AT+IFC`: section 13) |
| `sleep on` | | the modem's low power mode: section 4, "Sleep". `wake MS`: how long after DTR the first byte is sent (100) |
| `urcport uart1` | | Quectel: the port its unsolicited lines are to come out of (`uart1`, the main UART; `usbat`; `all`) |
| `clock off` | | the system's clock is not set from the network's time (it is, when it is not set, if nothing is said) |
| `reset off` | | a modem that has stopped answering does not get its reset line pulsed (it does if nothing is said, where the line has one) |

A line that is not understood is said and phoned does not start. Started
by its user: `phoned &` at the console, or as a service
([`services.md`](services.md)):

```
hamsh$ mkdir /etc/services.d
hamsh$ echo "name: phoned"         > /etc/services.d/phoned.svc
hamsh$ echo "ns: init"            >> /etc/services.d/phoned.svc
hamsh$ echo "exec: /bin/phoned"   >> /etc/services.d/phoned.svc
hamsh$ echo "restart: on-failure" >> /etc/services.d/phoned.svc
hamsh$ svc start phoned
```

**As a service: section 3b.**

**The modem's lines** (where the serial line has a ctl file: the
Teensy's, section 3a). A modem that has stopped answering (`modem absent`:
five `AT`s without an answer) has its **reset line pulsed**, at once,
then 30 s later, then 60, 120 ... up to every 10 minutes while it stays
silent, and is looked for again. `power
off` switches its **supply** off a second after it said `POWERED DOWN` (or
65 s after the command if it never says so: Quectel's manual 1.8); `power
on` switches it on and pulses the reset line. With `sleep on`, **DTR** is
taken away when nothing has been asked of the modem for 5 s and nothing is
to be for 5 more, and given back, `wake` milliseconds before the first
byte, when there is something to ask.

**The clock.** If the system's clock is not set when phoned starts (a
Teensy whose on-chip clock lost its battery), the network's time is asked
for once the modem is registered and the clock is set from it: Quectel's
`AT+QLTS=1` (UTC as the network last said it, counted on: its manual 6.8),
the others' `AT+CCLK?`. A network that has not said yet (`+QLTS: ""`) is
asked again every 10 s, 30 times. The time zone is not touched
(`/dev/timezone` is the user's).

**What it keeps.** `sms.log` and `calls.log` in its directory. They are
read through once at the start (the next ID, the unread count, the messages
that still wait to be sent), and nothing of them is held in memory
afterwards: a read of `/phone/sms/log` is a read of the file. So the
messages and the call log are there after phoned is started again and
after a restart of the system; a message written to `send` while there was
no network, or just before the power went, is sent afterwards (its line
has the flag `q`). Tested: section 9.

**Messages are never only in memory.** A message that arrives stays in the
modem's own store until its line is in `sms.log`; only then is it removed
from the modem (`AT+CMGD`). If the line cannot be written (the card is full
or gone) the message stays in the modem and is taken again half a minute
later. phoned ending at the wrong moment can make a message appear twice
(written here, not yet removed there), never not at all.

**Memory.** phoned holds no message and no list: the engine's line and
transmit buffers, one PDU, the 9P message buffers, eight event lines: 14
KB of data (section 11).

## 3a. The modem's line on the Teensy

**Not on hardware: no modem is wired.** Tested against the LPUART's
register model, and in the kit's emulator with the emulated modem at the
model's other end (section 9).

`/dev/eia2` is LPUART5, the Teensy 4.1's `Serial8`
(`drivers/tty/lpuart_eia.ad`; the pins in `boards/teensy41/modem.ad`, each
a constant or one line there). The wiring to an EG25-G Mini PCIe card,
whose UART and control pins are **3.3 V** (its hardware design V1.0, table 8
and section 3.9: no level shifter on these; its PCM pins are 1.8 V,
section 7):

| Teensy pin | | Card pin | | Needed |
|--|--|--|--|--|
| 35 (TX8) | LPUART5 TX | 11 UART_RX | | yes |
| 34 (RX8) | LPUART5 RX | 13 UART_TX | | yes |
| GND | | any GND | | yes |
| 36 | RTS, a GPIO, low = "send" | 23 UART_CTS | | for `flow on` |
| 37 | CTS, a GPIO, low = "send" | 25 UART_RTS | | for `flow on` |
| 41 | DTR, low = "stay awake" | 31 DTR | | for the modem's sleep (`AT+QSCLK=1`) |
| 31 | RI, low = a call or a message | 17 RI | | to wake the tablet: its falling edge interrupts ([`power.md`](power.md), "The modem wakes it") |
| 40 | reset, open drain, low = reset | 22 PERST# | | to restart a modem that stopped answering |
| 30 | high = on | the enable of a switch in the card's 3.3 V supply | | to really turn it off; a Mini PCIe card has no power key |

LPUART5's own RTS and CTS pads are the PSRAM's data lines on the Teensy
4.1, so RTS and CTS are GPIOs moved and read by the driver. Nothing touches
any of these pins until the line is first used: a Teensy without a modem
has them as before.

```
hamsh$ cat /dev/eia2ctl
baud 115200 flow off up 1
rts on cts on dtr on ri off reset off power on
rx 4017 tx 1370 overruns 0 dropped 0 errors 0 peak 58 throttled 0 stalled 0 irqs 4017 rings 0
hamsh$ echo reset > /dev/eia2ctl        # the reset line held 300 ms (reset MS: another time)
```

| `/dev/eia2ctl` | |
|--|--|
| `baud N` | 9600 to 921600; 115200 at the start, the EG25-G's default (`AT+IPR`) |
| `flow on\|off` | RTS/CTS. Off at the start: RTS stays on, CTS is not looked at |
| `dtr on\|off` | on at the start |
| `reset [MS]` | the reset line held for MS milliseconds (300: PERST# wants 150 to 460) |
| `power on\|off` | the supply switch |

`on` and `off` are what a line means; which level that is, is the board's
business. A line a board has not got reads `-`. `rings` counts the times
the ring line came on: its falling edge is an interrupt of its own
(2026-12-24), which ends the processor's sleep; the driver does nothing
else with it (what the modem then says comes as bytes).

**Receiving** is by interrupt into a ring of 2048 bytes (178 ms at 115200
baud); a read of `/dev/eia2` waits for the first byte and returns what is
there. The UART's own FIFO holds four bytes: the interrupt may be held off
for 350 us before a byte is lost, and `overruns` counts the times that
happened; `dropped` counts bytes that found the ring full, `peak` is the
fullest it has been. With `flow on`, RTS is taken away at three quarters
of the ring and given back at a half (`throttled`). **Sending**: a write
goes into a ring of 256 bytes that the transmit interrupt empties and
returns when the last byte has gone to the transmitter; with `flow on` a
write that finds CTS away looks again every millisecond (`stalled`) and
fails after a second without a byte moving. No polling otherwise: an idle
line costs nothing (the QEMU boards' polled driver wakes the processor 230
times a second with phoned waiting on it).

The phone's own choice is `flow off`: AT commands are short, the modem's
longest answer (a full message store listed) is 7 KB at 11.5 KB a second,
and phoned's reader takes bytes as they come (the kit's whole test
session: 4017 bytes in, the ring never fuller than 58). `overruns` and
`dropped` on the board will say whether that holds; `/etc/phone.conf` can
turn flow control on (section 3).

## 3b. phoned as a service

The boot shell has a definition of phoned built in, as it has flick's
([`services.md`](services.md)):

```
name: phoned
ns: init
exec: /bin/phoned
restart: on-failure
backoff_ms: 2000
backoff_max_ms: 60000
description: the phone
runlevel: 3 5
enabled: yes
```

It is there only on a board whose `/bin` has phoned **and where a modem's
line is configured: `/etc/phone.conf` exists, or the card's
`/sd/etc/phone.conf`**. No such file: no service, nothing is started, and
`svc status` does not list it. With the file, phoned is started when the
boot shell enters runlevel 3 or 5 (at every boot), started again 2 s after
it died (then 4, 8 ... 60 s if it keeps dying), and stays down after `svc
stop phoned`. A file `/etc/services.d/phoned.svc` takes the built-in
one's place.

```
hamsh$ mkdir /sd/etc ; echo 'device /dev/eia2' > /sd/etc/phone.conf    # once; an empty file would do
hamsh$ svc start phoned          # or restart the board
hamsh$ svc status phoned
phoned  state=running  ns=init  pid=7  restart=on-failure  restarts=0  uptime=3s  exec=/bin/phoned  desc=the phone
```

A program that uses the phone finds a phoned that was started again by
itself (`phone`, `sms`, flick: they mount `/srv/phone` anew when `/phone`
answers no more); a shell that mounted `/phone` by hand mounts it again.
The supervisor is the boot shell and looks after its services while it
waits at its prompt ([`services.md`](services.md), "When the supervisor
looks"): a phoned that dies while a program runs in the foreground at the
console is started when that program ends.

## 4. The AT state machine

`lib/phone/at.ad`. The rules it keeps:

- **One command, one answer.** A command is sent only when the one before
  has its final result: `OK`, `ERROR`, `+CME ERROR: n`, `+CMS ERROR: n`,
  and for `ATD` and `ATA` also `NO CARRIER`, `BUSY`, `NO ANSWER`, `NO
  DIALTONE`.
- **Unsolicited lines come at any time**, also between the lines of an
  answer: every line is taken for what it is by its own text (`RING`,
  `+CLIP:`, `+CMTI:`, `+CMT:`, `+CREG:`, `+CUSD:`, `NO CARRIER`, the
  vendors' `VOICE CALL: BEGIN / END`, `RDY`), and a line nobody knows is
  counted and passed over. `+CREG: 1` (unsolicited) and `+CREG: 1,1` (the
  answer to the question) say the same thing and are read the same way.
- **A PDU is known by its shape**: the line after `+CMGR:`, `+CMGL:` or
  `+CMT:` is taken as the PDU only if it is hexadecimal and as long as the
  line before said.
- **Bytes that are no text are dropped**; a line longer than any line a
  modem sends (720 bytes) is dropped whole.
- **A command that gets no answer in its time** (5 s; 20 s for the message
  list, 30 s for `ATD` and `+COPS?`, 60 s for a message handed to the
  network, 20 s for `ATA` and `AT+CHUP`) ends as failed: a dial ends the call with `last no answer from
  the modem`, a message is `sms failed`. Then **the line is found again**:
  `AT` until `OK`, and the whole set-up once more, because the modem may
  have restarted. An answer that is only late must not be taken for the
  next command's: the commands whose answers may still come are counted,
  and the set-up begins when each has answered or its 5 s are over.
- **A modem that restarted** says `RDY` (or `+CFUN: 1` with no `RDY`
  before it), or gives itself away by echoing a command although echo was
  turned off: the call that was up is ended (`last modem restarted`) and
  the set-up is made again. The lines a Quectel module prints after `RDY`
  (`+CFUN: 1`, `+CPIN: READY`, `+QUSIM: 1`, `+QIND: SMS DONE`, `+QIND: PB
  DONE`: its manual's table 24) are one start, not several; if the SMS
  commands of the set-up were refused because they came before `SMS DONE`,
  the set-up is made once more when that line comes.
- **No answer to five `AT`s**: `modem absent`; it is asked again every 3 s
  and set up when it appears (and its reset line is pulsed: section 3).
- **What the calls are is asked of the list**, `AT+CLCC`: it is the one
  place that says it for every modem. *When* it is asked depends on the
  modem. One that reports a call's changes by itself (Quectel's `^DSCI`,
  its `+QIND: "ccinfo"`, `+CCWA` for a call that waits) is asked at each
  such line, and every 10 s besides in case one was lost; the report's own
  numbers are not relied on. One that reports nothing is asked every
  second while there is a call (and for no longer), until it has reported
  that call once. A call that stops ringing without a word is `missed` at
  the next look. A line of the list that is no voice call is passed over
  (Quectel lists the LTE data connection as call 1: its manual 7.16).
- **A second call** while one is up waits (`+CLCC`'s state 5): it is the
  `waiting` line of `/phone/call`. `decline` sends it away (`AT+CHLD=0`),
  `answer` ends the call and takes it (`AT+CHLD=1`), `hangup` ends only the
  call that is up (`AT+CHLD=1<n>`) and the other then rings as a call
  does. This side never holds a call (section 12). A call that waited and
  is gone has its own line in the call log, `missed` or `declined`.
- **Registered** is what `+CREG` or `+CEREG` says, whichever says so: on a
  network with LTE and nothing else a modem may never register for
  circuit-switched service.
- **Messages**: section 5.

The set-up, in order: `ATE0`, `AT+CMEE=1`, `ATI` (which names the vendor),
`AT+CPIN?`, `AT+CLIP=1`, `AT+CREG=1`, `AT+CEREG=1`, `AT+COPS=3,0`,
`AT+CMGF=0`, `AT+CPMS="ME","ME","ME"`, `AT+CNMI=2,1,0,0,0`, `AT+CCWA=1` (a
refusal of any of the last six is passed over), the vendor's own (section
8), `AT+CLCC` (a call that is up already is taken up), `AT+CMGL=4` (the
messages that arrived while nobody listened).

**How often the modem is asked anything.** A round of questions is
`AT+CSQ`, `AT+CREG?`, `AT+CEREG?`, `AT+COPS?` while registered, `AT+CBC`,
the vendor's VoLTE question, and `AT+CPIN?` while the SIM is not ready or
there is no service. A command the modem refuses is not asked again. A
round is made after the set-up, **whenever the registration changes** (the
modem says so itself: `+CREG`, `+CEREG`), and on a timer: every **15 s**
of a modem that reports nothing else, every **300 s** of one that reports
its signal by itself (Quectel: `+QIND: "csq"`; SIMCom: `+CSQ` with
`AT+AUTOCSQ=1,1`), in case a line was lost. So an EG25-G that sits
registered with nothing happening is asked six questions every five
minutes and nothing between (tested: no command in 280 s); a weaker
signal, a call, a message, a lost network, a SIM taken out (where the
card's socket tells the module) come as lines of its own. VoLTE has no
line of its own in Quectel's manual: `volte` is as old as the last round.

**Sleep** (`sleep on`; Quectel's manual 13.5). `AT+QSCLK=1` in the set-up
lets the module sleep whenever DTR is away; phoned takes DTR away after 5
s with nothing to say and gives it back before it speaks (section 3). The
module wakes by itself for what the network sends and says it as always:
its lines are read, and answered with DTR back. Not measured: how long
after DTR the module's UART listens (`wake`, 100 ms, is a guess), what it
draws asleep, and whether its first line after waking is whole. The
tablet's own sleep is ended by the modem since 2026-12-24
([`power.md`](power.md), "The modem wakes it": a suspended system by the
modem's first byte on the QEMU boards; on the Teensy the ring line has
its interrupt, and the suspend it is for is not built, section 10).

## 5. Text messages

**PDU mode only** (`AT+CMGF=0`): text mode cannot carry every character or
a long message's parts, and its answers differ by vendor.

- **Alphabets.** A message goes out in the GSM 7 bit default alphabet with
  its extension table (`^ { } \ [ ~ ] |` and the euro sign count two) when
  every character is in it: 160 characters, or parts of 153. Otherwise as
  UCS2 (UTF-16): 70 units, or parts of 67; a character outside the BMP is
  two. A part never ends inside an escape pair or a surrogate pair. Coming
  in, the same two and 8-bit data (taken as Latin-1); the text in the log
  is UTF-8.
- **Long messages** go out with a concatenation header (8-bit reference),
  8 parts at most: 1224 characters of the default alphabet, 536 UCS2
  units. `send` takes 700 bytes of UTF-8 a message.
- **Coming in.** `+CMTI` names a place in the modem's store; `AT+CMGR`
  reads it; the line is written; `AT+CMGD` clears the place. The **parts of
  a long message stay in the modem** until all are there, in whatever order
  they come, and are then read in order and written as one line: no text
  is held in memory (the table of waiting parts has 12 places). Parts
  that never come are waited for 5 minutes (`-w`); then what is there is
  written, with ` [a part of this message never came]` at its end. A
  modem that hands messages over with `+CMT` instead is understood too (a
  long message then arrives as its parts).
- **A place in the modem's store is used again** as soon as it is cleared,
  and the answer to `AT+CMGD` can be lost. So a place that is to be cleared
  is remembered with a hash of its PDU; a `+CMTI` for it says that it was
  cleared and holds a new message; and after the line was lost, the store
  is listed before anything is cleared, and a place whose PDU is another
  one is not touched. (Found by the fuzzed runs: before, a restart at the
  wrong moment deleted a message nobody had read.)
- **Going out.** `AT+CMGS=<length>`, the modem's prompt, the PDU and
  Ctrl-Z, `+CMGS: <reference>` and `OK`; one part at a time. Nothing is
  sent twice: a part that gets no answer makes the message `failed`
  (it may have gone out all the same), and the user sends it again.
- **Not done**: status reports (asked for by nobody, dropped if they
  come), cell broadcast (dropped), a validity period (the network's
  default), the service centre's number (the SIM's), MMS and RCS.

## 5a. A long log: the conversations, a conversation, the power cut

`sms.log` is one file that only grows (a flag is the one byte that ever
changes). Three things follow from that.

**The conversations and one conversation are phoned's to find.** A program
that wants the list of conversations does not read the log through: it
reads `/phone/sms/threads`, which phoned makes by reading `sms.log` itself
(512 bytes a read of the card, no 9P message a piece): each number's last
message and its count of unread ones, the 24 that spoke last, the newest
first. A conversation's messages are found the same way: the number is
written to `/phone/sms/thread`, and what is read back is where each of its
messages begins in `/phone/sms/log` (the last 128); the reader takes the
six or eight it shows from the log at those places, and others when the
user moves back. Nothing is kept between two readings: no index file that
could disagree with the log, no table that grows with it (2.4 KB for the
conversations' text, 1.9 KB for the places and their text).

Measured in the emulator (QEMU, the card a RAM disk; the board's own
clock), a log of **1000 messages** of 40 numbers, 111 KB:

| | |
|--|--|
| phoned starts (it reads the log through once: the next ID, the unread count, what still waits to be sent) | 0.2 to 0.3 s |
| a program reads the whole log through 9P (what Messages did until 2026-12-15) | 590 to 780 ms |
| ... `/phone/sms/threads` | 175 to 195 ms |
| ... one conversation: its places, and eight of its messages | 100 to 130 ms |

On the Teensy the card is slower than a RAM disk and the processor
faster: to be measured there (`time cat /phone/sms/threads > /dev/null`).
While phoned reads the log it does nothing else (a third of a second at
most here); what the modem says meanwhile waits in the serial line's ring.

**The power may go at any moment.** A message's line is written with one
`write` and the file closed; the modem's copy is removed only after that.
A line the power cut short is found at the next start (the log's last line
has no end): it gets its end and the flag `d`, and the message, which the
modem still has, is taken again. So a message is in the log whole, or in
the modem, or both (then it appears twice), never in neither. Tested: 40
messages arriving, the emulator stopped dead when 30, 17 and 5 of them
were still the modem's, each time a new emulator with the card as it was:
every whole line of the log on the card is a message's line, and at the
end all 120 are there (`tests/phone/biglog_test.py`). Where the card's own
file system is mounted (`/n/card`, hmfs: a file's new content is there
after its close or not at all), the stores are kept there by themselves
(section 3, `store`).

**The card full, or gone.** A message that cannot be written stays in the
modem and is taken again half a minute later; `store full` in the status
says when the modem's own store has filled meanwhile (Quectel's `+QIND:
"smsfull"`), and the network keeps what the modem cannot take.

## 6. Flick

`lib/flick/phone.ad`, `lib/flick/msgs.ad`; [`flick-micro.md`](flick-micro.md)
section 6e has the layout and the pictures. Both are files' users: they read
`/phone/call`, `/phone/status`, `/phone/log` and `/phone/sms/log` and write
`/phone/ctl`, `/phone/sms/send` and `/phone/sms/ctl`.

- **Phone**: a keypad (a number is typed and dialled), the recent calls
  (the last 32, seven on the screen, the list follows the finger; a tap
  puts the number on the keypad), and while a call is up the call: the name or
  number, the time, Mute, Keys (DTMF), Speaker, and the red button. An
  **Airplane** button beside the signal (`airplane on|off`). **Name** beside
  a typed number gives it a name (the Contacts app's form, the number in
  it).
- **A call that comes in** takes the screen from whatever is on it (the
  screen is turned on if it was off): the name or number, Answer, Decline.
  flick reads `/phone/call` five times a second, so the screen is up 0.2 s
  after phoned knows of the call (a second with the screen off). It
  **rings**: a burst of four notes every two seconds through `/dev/audio`,
  which mixes it over Music or a book ([`audio.md`](audio.md) A.11). A
  touch beside the two buttons, or any key but Enter and Esc, **silences**
  that call's ring: the call rings on without its sound ("Silenced" on
  its screen) and can still be answered or declined; the next call rings
  again (`lib/flick/ring.ad`). The **ring tone** is a setting:
  `/home/phone/ringtone`, flick's own file, one line, the path of a sound
  file (WAV or MP3, what `play` plays), which a call then rings with:
  played by `/bin/play`, again and again with a second between, mixed over
  what plays as the notes are. No file or an empty one: the built-in
  notes; a file that is not there, or that `play` gives up on at once:
  the notes, for that call. The Phone app's settings (the key beside its
  two tabs) list the built-in notes and the sound files of
  `/sd/ringtones` (the first eight); a tap chooses one and plays it once
  (the Settings app has the same list).
- **A second call while one is up** takes the screen the same way: "Call
  waiting", the caller, whom the call is with, **Decline** and **End +
  answer** (the call that is up is ended and the other taken: this side
  holds none). It does not ring: two soft notes (440 Hz, 100 ms each, at
  less than a third of the ring's level) every four seconds, whatever the
  ring tone is; silenced as the ring is.
- **A call behind another screen.** Closing the Phone app, or going home,
  does not end a call, and the call's own screen says so. While a call is
  up and anything else is in front, the **whole status bar is green**:
  `Call  Ada  0:42  - tap to return`; a tap on it brings the call's screen
  back.
- **Messages**: the conversations, the newest first, with their unread
  counts, eight on the screen, the list following the finger (from
  `/phone/sms/threads`); a conversation as bubbles that follow the
  finger, older ones read as they come into view (their places from
  `/phone/sms/thread`); the text being
  written on up to three rows, with what it takes beside it (`152/160  1
  SMS`, `170/306  2 SMS`: the device's own plan of the message, section
  5), 459 characters at most; New, for a number typed. A text that is
  left unsent (back to the list, another conversation, another app, the
  app closed) is a **draft**: a line `NUMBER TEXT` of
  `/home/phone/drafts`, flick's own file (phoned does not read it), which
  the conversation has again when it is opened, also after flick was
  started again; its row in the list says "Draft:". Sending the text, or
  rubbing it out, takes the line out. The file holds 1 KB: when a new
  draft does not fit, the oldest go.
- **Names** (section 6a): wherever a number is a contact, its name is
  shown, the number under it: the call's screen, the incoming call, Recent,
  the conversations, a conversation's head, the notification of a message
  or a missed call.
- **Contacts** (section 6a; `lib/flick/contacts.ad`, 2026-12-24): the
  contacts file as a list by name; a contact's page with **Call**
  (`dial N`, the Phone app in front), **Message** (its conversation in
  Messages), **Edit** and **Delete**; **New**.
- **Counts on the tiles**: messages not read on Messages, calls missed
  since Recent was last looked at on Phone (`unread`, `missed` of
  `/phone/status`).
- **Text is UTF-8 from end to end.** `/dev/draw` draws ASCII, Latin-1
  (U+00A0 to U+00FF) and the dashes, curly quotes, bullet, ellipsis, euro
  and trade mark signs with the panel font's own glyphs (misc-fixed 6x13
  has them; 107 glyphs more, 1.6 KB of flash); **any other character, an
  emoji, is a hollow box**, one cell wide, not a `?` a byte; joiners and
  variation selectors take no room. The log keeps every message whole
  whatever the screen can show.
- **A message that arrives** is a notification with the chime, through the
  plumber's `notify` port as any program's ([`handbook.md`](handbook.md)
  12b): phoned sends `notify NAME-OR-NUMBER: the text's beginning`. A
  missed call and the network's answer to a USSD code are notifications
  too.

## 6a. Contacts

`/home/phone/contacts`, a plain text file, a line a contact:

```
+15551234567 Ada Lovelace
5550100 The office
```

the number, a blank, the name (the rest of the line, UTF-8). Any editor
changes it. In flick, since 2026-12-24, the **Contacts** app (the eleventh
tile) is its list: the contacts by name (letters of either case together;
the file's own order is not changed), the number under each, the list
following the finger; **New** and a contact's **Edit** are a form of two
lines, the name and the number, with the on-screen keyboard (Enter goes
from the name to the number, and from the number saves); a contact's page
has **Call**, **Message** and **Delete**, which asks once more. A contact
is its number: one saved under a number that has a name already gives
that number the new name, and a number that is changed takes its line
with it. The app shows the first 128 lines that are contacts. Also: the
pencil in a conversation's head (Messages) asks for a name for that
number, changes it, or with an empty line takes it away; **Name** beside a
number typed on the Phone app's keypad opens the form with the number in
it. Two numbers are the same when their digits are, or when both have
ten digits or more and their last ten are the same (`+15551234567` is
`5551234567`). The file is read whole (2 KB, about 80 contacts; a longer
one is read that far and not written by the apps) by whoever needs a
name: flick, and phoned for its notifications (`lib/phone/contacts.ad`).
`/phone/log` and `/phone/sms/log` hold numbers only.

## 7. Call audio (built 2026-12-23, emulator only)

**Path A is built** ([`audio.md`](audio.md) A.13 has all of it): the
EG25-G's PCM pins on the Teensy's SAI2, the module the clock's master and
the Teensy the slave, 16-bit mono at 8 kHz both ways by eDMA; what the
other side says is mixed into the output with Music and the chime (which
are turned down while the call lasts), and the microphone (its driver
built the same day, audio.md A.12; none is wired yet) goes to the modem
through a low-pass and a steered resampler. phoned
writes `call on` / `call off` to `/dev/audioctl` as a call connects and
ends, `call mute on|off` with `mute`, and sets the module's digital audio
interface at set-up (`AT+QDAI=1,0,0,4,0,0,1,1`, in force at its next
start; `/phone/status`: `pcm 3,0,0,4,0,0,1,1 next 1,0,0,4,0,0,1,1`, or
`refused`). Tested against register models and the emulated modem
(`tests/imxrt/drvtest.sh`, `tests/imxrt/kitcall.sh`); nothing of it on a
chip. The wiring: [`boards/teensy41.md`](boards/teensy41.md); the first
day with the card: section 13 C. With a loudspeaker the microphone hears
the other side and sends it back: no echo is cancelled here (a known
risk: headphones, or the module's own canceller, 13 C).

What follows is the design as it was written on 2026-12-14 (where the
build differs, audio.md A.13 says so):

**A. Digital: the modem's PCM pins on a second SAI.** Both candidate
modules have a PCM interface, 16-bit linear, mono, 8 kHz frames (whether
and how either gives 16 kHz, the wideband that VoLTE carries, is to be
confirmed):

| | SIM7600 family | EG25-G |
|--|--|--|
| clock and frame | the module's (master, fixed), 2048 kHz, short frame sync | master or slave; 128 kHz to 2048 kHz; short sync (primary mode), long sync as master only |
| levels | 1.8 V (the module's other I/O; its PCM table does not say) | 1.8 V |
| note | | on the Mini PCIe card the PCM pins work only on the "Telematics" version |

(From the modules' hardware design manuals, as read on 2026-12-14; section
8.) The RT1062 has SAI1 and SAI2 free (SAI3 is the MQS output). The modem
is the clock's master, so the SAI runs as a slave in both directions, with
its receiver and transmitter synchronous: one more clock domain, which the
8 kHz frames bring with them and which is not PLL4's.

- **Down** (what the other side says): the SAI's receive DMA fills a ring
  that is a **stream of the mixer** like any player's (`audio_fill`
  resamples it to the output's rate by linear interpolation, as it does a
  22 kHz file today), so the call, the chime and whatever else plays come
  out of the same speaker or headphones, each with its own volume.
- **Up** (the microphone): the capture side of A.12 (`audio_capture`, an
  open of `/dev/audio` for reading), resampled down to the modem's 8 or 16
  kHz with a low-pass before the decimation, into the SAI's transmit DMA.
  The path from microphone to modem stays in the driver (a `call on` to
  `/dev/audioctl`), not in a program that reads and writes: 20 ms frames
  through two system calls each way would work, and would stop when the
  program is paged out by a busy system.
- **The two clocks drift**: the microphone's codec or MEMS microphone runs
  on PLL4, the modem's frames on the network's clock. The resamplers'
  ratio is steered by the fill of the two rings (a slow control loop: a
  few parts in 10^5), or frames are dropped and repeated, which at 8 kHz is
  heard as a click every few seconds. To be measured, not guessed.
- **Level shifting**: 1.8 V to the Teensy's 3.3 V on four lines.

**B. Analogue: through a codec's line input and output.** The module's
analogue audio (the SIM7600 needs an external codec such as the NAU8810 on
its PCM pins for that; a breakout that has one gives microphone and
speaker pins) is wired to a codec on the Teensy's side: the modem's speaker
output into a line input that the codec mixes to the headphone and speaker
outputs, the microphone to the modem's microphone input. Nothing passes
through the processor: no second SAI, no resampling, no drift, and the
call's volume is the codec's mixer register. The costs: a codec with an
analogue bypass path (the MQS output has none), analogue wiring next to a
transmitter that sends bursts (TDMA noise was GSM's; LTE is kinder, but the
layout decides), and the call cannot be recorded or processed.

**What the audio driver needs** for A: a capture side (A.12, not built), a
second SAI as a slave (soc/imxrt/sai.ad drives only a transmitter as
master today), a stream whose source is a DMA ring instead of a program's
writes, and the microphone-to-modem path. For B: the codec's driver and its
mixer registers as `/dev/audioctl` lines.

**Not attempted in either**: echo cancellation and noise suppression (with
the loudspeaker on, the other side hears itself; the SIM7600 has an echo
canceller of its own, `AT+CECM` in its audio application note: whether it
acts on the PCM pins' path is to be tried), sidetone (hearing oneself in
the earpiece), resampling better than linear interpolation.

**Headset detect**: the jack's switch contact on a GPIO, as a line of
`/dev/audioctl` (`out headphones|speaker`) that the driver follows by
switching the amplifier; `speaker on|off` of `/phone/ctl` then asks the
audio driver for the route during a call (today phoned only notes it, and
with `-a` tells the modem). A headset's microphone (the fourth ring) needs
the codec's second input and its bias.

**Mute** is asked of the modem today (`AT+CMUT`); on path A it should be
ours (silence into the transmit ring): the SIM7600 manual at hand does not
list `AT+CMUT`.

## 8. The EG25-G's own commands, and what the real one must confirm

From Quectel's **"EC2x&EG9x&EG2x-G&EM05 Series AT Commands Manual" V2.0**
(2021-02-24; **[AT]**) and **"... QCFG AT Commands Manual" V1.0**
(2022-05-30; **[QCFG]**), and for the satellite receiver its **"EC2x&EG9x&EG2x-G&EM05 Series
GNSS Application Note" V1.3** (2020-09-04; **[GNSS]**), read from copies in the agents' scratch folders
(not in this repository: Quectel's documents are theirs; the sections are
named so that anyone's copy will do). Every one is in `vq_*` of
`lib/phone/at.ad`, and answered by the personality `quectel` of
`tests/phone/modem.py`.

| What | Command, and what comes back | Where | When phoned sends it |
|--|--|--|--|
| the vendor | `ATI` -> `Quectel`, `EG25`, `Revision: EG25GGBR07A08M2G` | [AT] 2.1 | set-up |
| where unsolicited lines go | `AT+QURCCFG="urcport"` -> `+QURCCFG: "urcport","usbat"`; `AT+QURCCFG="urcport","uart1"`. **The default is the USB AT port** ([AT] 2.26 note 1): on the UART nothing would ever ring. Kept by the module, so it is asked every time and written only when it is another | [AT] 2.25 | set-up |
| the signal by itself | `AT+QINDCFG="csq",1` -> `+QIND: "csq",<rssi>,<ber>` when it changes | [AT] 4.3 | set-up (not kept by the module) |
| a full message store | `AT+QINDCFG="smsfull",1` -> `+QIND: "smsfull","ME"` | [AT] 4.3 | set-up |
| a call's changes | `AT^DSCI=1` -> `^DSCI: <id>,<dir>,<stat>,<type>,<number>,<num_type>,<tone_info>`, stat 1 hold, 2 original, 3 connect, 4 incoming, 5 waiting, 6 end, 7 alerting; type 1 is the data connection | [AT] 7.23 | set-up (not kept) |
| ... the other way | `AT+QINDCFG="ccinfo",1` -> `+QIND: "ccinfo",<id>,<dir>,<state>,<mode>,<mpty>,<number>,<type>`: understood if it comes, not turned on (the manual does not list its states) | [AT] 4.3 | never |
| a call that waits | `AT+CCWA=1` -> `+CCWA: "<number>",<type>,<class>`; `AT+CHLD=0`, `=1`, `=1<n>` | [AT] 11.2, 11.3 | set-up; `decline`, `answer`, `hangup` |
| the list of calls | `AT+CLCC` -> `+CLCC: <id>,<dir>,<stat>,<mode>,<mpty>,"<number>",<type>`; `+CLCC: 1,0,0,1,0,"",128` is the "PS call in LTE mode" | [AT] 7.16 | at every report, and every 10 s of a call |
| registration | `AT+CREG=1`, `AT+CEREG=1` -> `+CREG: <stat>`, `+CEREG: <stat>` | [AT] 6.2, 10.14 | set-up |
| VoLTE now | `AT+QCFG="ims"` -> `+QCFG: "ims",<ims_conf>,<volte_cap>`: conf 0 as the profile says, 1 on, 2 off; cap 1: VoLTE is there | [QCFG] 7.6 | every round |
| VoLTE on, off | `AT+QCFG="ims",1\|2\|0`; "takes effect after the module is rebooted", kept | [QCFG] 7.6 | `volte on\|off\|auto` |
| the carrier profile | `AT+QMBNCFG="List"` -> `+QMBNCFG: "List",<index>,<selected>,<activated>,"<name>",...`; `"AutoSel",0`, `"Deactivate"`, `"Select","<name>"` | [AT] 4.4.1 to 4.4.4 | set-up (the selected one is `profile` in the status); `profile NAME\|auto` |
| the SIM taken out | `+QSIMSTAT: <enable>,<inserted>`, `+CPIN: NOT READY`: read if they come. Turning them on (`AT+QSIMSTAT=1`, and `AT+QSIMDET` for the socket's switch) is the board's matter: by hand, section 13 | [AT] 5.11, 5.10 | never |
| the time | `AT+QLTS=1` -> `+QLTS: "2026/12/14,16:30:05-28,0"` (UTC, zone in quarter hours); `+QLTS: ""` before the network said | [AT] 6.8 | once, when the clock is not set |
| DTMF | `AT+VTS="5"`: "the string should be enclosed in quotation marks" | [AT] 12.4 | `dtmf` |
| mute, loudness | `AT+CMUT=1\|0` ("must be set during the call", not kept), `AT+CLVL=0..5` (kept, default 3) | [AT] 12.2, 12.1 | `mute`, `volume` |
| speaker or earpiece | `AT+QAUDMOD=2` (the speaker's echo canceller and gains), `=0` (the handset's); 3 turns all processing off | [AT] 12.6 | `speaker`, with `audio on` only |
| the digital audio interface | `AT+QDAI?` -> `+QDAI: 3,0,0,4,0,0,1,1` (the default: Quectel's codec, master); `AT+QDAI=1,0,0,4,0,0,1,1`: PCM on the pins ("customer defined"), the module master, short sync, 2048 kHz, 16-bit linear, 8 kHz; "takes effect after module is rebooted", kept; note 7: R07 firmware "support automatically matching codec drivers, thus you cannot configure the digital audio interface with this command" | [AT] 12.7 | set-up: read, and written once when it is another (2026-12-23; `pcm ... next ...` or `... refused` in the status) |
| side tone | `AT+QSIDET=<gain>` (0 to 65535, default 0, not kept) | [AT] 12.9 | never (by hand) |
| low power | `AT+QSCLK=1`: sleeps while DTR (and WAKEUP_IN) are high | [AT] 13.5 | set-up, `=1` with `sleep on`, else `=0` |
| power down | `AT+QPOWD=1` -> `OK`, then `POWERED DOWN`; the supply may go a second later, or after 65 s without it | [AT] 13.1, 1.8 | `power off` |
| restart | `AT+CFUN=1,1`; airplane mode `AT+CFUN=4`, `=1` | [AT] 2.22 | `restart`, `airplane` |
| what it says when it starts | `RDY`, `+CFUN: 1`, `+CPIN: READY`, `+QIND: SMS DONE`, `+QIND: PB DONE` (and `+QUSIM: 1`) | [AT] 15.6, table 24 | read at any time |
| the message store | `AT+CPMS="ME","ME","ME"`; `+CPMS: "ME",0,255,...` in its example | [AT] 9.4 | set-up |
| the satellite receiver | `AT+QGPS=1` (stand-alone, fixing until turned off; "the configurations will not be saved": on again after a restart of the module); `AT+QGPSEND`; `AT+QGPSLOC=2` -> `+QGPSLOC: <UTC>,<latitude>,<longitude>,<HDOP>,<altitude>,<fix>,<COG>,<spkm>,<spkn>,<date>,<nsat>`, UTC `hhmmss.sss`, the date `ddmmyy`, mode 2's latitude and longitude `(-)dd.ddddd`, `(-)ddd.ddddd`; errors `+CME ERROR:` 504 session is ongoing (on already), 505 session not active (off), 516 not fixed now. Every field that goes into `/phone/gps` must be a number (digits, a point, a minus) or the line is `nofix`. NMEA sentences go to the USB port unless `AT+QGPSCFG="outport","uartdebug"`: not used | Quectel's **"EC2x&EG9x&EG2x-G&EM05 Series GNSS Application Note" V1.3** (2020-09-04; **[GNSS]**) 2.4, 2.5, 2.6, chapter 4, 2.2.1 | `gps on\|off`; a read of `/phone/gps` |

SIMCom's (SIM7500 and SIM7600 series AT command manual V2.00) stay as they
were, for a module that is not the one chosen: `VOICE CALL: BEGIN` / `END`,
`+CBC: 3.950V`, `AT+CPOF`, `AT+CPCMREG` and `AT+CSDVC` with `audio on`,
`AT+CIREG?` for VoLTE (TS 27.007's; not in that manual), and, new,
`AT+AUTOCSQ=1,1` (its 3.2.9) for the signal by itself.

**Not in the manuals, so guessed, and to be seen on the module:**

1. Whether `RDY` and the lines after it come out of the UART at all while
   the port of unsolicited lines is still the USB's. (phoned does not need
   them: a modem that restarted is also known by its echo.)
2. How long after power the module takes commands (about 12 s is said),
   and what it answers to the SMS commands before `+QIND: SMS DONE` (the
   emulated one refuses them with `+CMS ERROR: 314`; phoned then makes the
   set-up once more after `SMS DONE`, whatever the refusal was).
3. Whether `^DSCI` is there in this firmware (R07) and comes on the UART.
   If it never comes, nothing breaks: phoned then asks the list every
   second during a call, as it does of any modem.
4. `+QIND: "ccinfo"`'s states (not listed in [AT] 4.3). Not relied on.
5. Whether `+CREG` or `+CEREG` (or both) says "registered" on T-Mobile:
   either is taken.
6. Whether a call the other side ends says `NO CARRIER`, a `^DSCI` with
   6, or both: all are taken.
7. Whether `AT+CHUP` ends a call that waits too (taken so here: `hangup`
   with a call waiting uses `AT+CHLD=1<n>` instead).
8. Whether `AT+CMUT` and `AT+CLVL` act on the PCM pins' path.
9. After `AT+QPOWD`: whether a pulse on PERST# starts the module again, or
   only its supply does (`power on` does both).
10. `AT+QSCLK=1` and DTR: the time from DTR low to a listening UART, and
    the current asleep (section 4, "Sleep").
11. Whether the card's SIM socket has the switch `AT+QSIMDET` needs.
12. Whether `"ME"` is the store that fills, and how many it holds.
13. The call's sound (section 7, audio.md A.13), none of it in the
    manuals: whether `AT+QDAI=` is refused on this firmware (note 7 says
    R07 may); whether the default `3,...` (its own codec, on I2C) clocks
    the PCM pins at all with no codec there; whether the clock and sync
    run only during a call (the emulated modem: only then) or always;
    whether PCM_DOUT carries the call with `AT+CLVL` and `AT+CMUT` acting
    on it; the bit timing (the hardware design's figure 7 read as: sync
    high for one clock, MSB on the next: the SAI's FSE, BCP 0).

## 9. The emulated modem and the tests

`tests/phone/modem.py` is the modem: the AT commands above with their
answers and unsolicited lines, text and PDU mode, a store for messages,
calls that a script moves (`ring N`, `remote answer`, `sms N TEXT`, `reset`,
`hang`, `sim absent`, `reg 2`, `csreg 0`, `nitz off`, `storecap N`, `slow
MS`, `drop N`, `fragment on`, `fuzz SEED RATE`: its head has the list), a
second call that waits, and three **personalities**: `generic` (TS 27.007
and 27.005 and nothing else), `simcom`, and **`quectel`**, the EG25-G as
its manuals describe it: unsolicited lines go nowhere until
`AT+QURCCFG="urcport"` says the UART; a restart is a second of silence,
then `RDY`, `+CFUN: 1`, `+CPIN: READY`, `+QUSIM: 1`, `+QIND: SMS DONE`,
`+QIND: PB DONE`, with the SMS commands refused before `SMS DONE`;
`^DSCI`, `+QIND: "csq"`, `"smsfull"`, `"ccinfo"`, `+CCWA`, `+QSIMSTAT`;
the data connection as call 1 of `+CLCC`; `AT+QCFG="ims"` and
`AT+QMBNCFG`, in force after a restart; `AT+QLTS`; `AT+VTS` refused
without its quotation marks; `AT+QSCLK` with DTR (asleep, it takes no
byte); `AT+QPOWD` and `POWERED DOWN`. What the manuals do not say is
guessed there and listed in section 8. On a Unix socket it is a QEMU
board's UART (with `--lines` the wire also carries the reset line, the
supply and DTR, as the kit's emulator sends them); in the PC tests it is
called directly. Its SMS codec (`tests/phone/smspdu.py`) was written apart
from the device's, from the same specifications.

| Test | Where | What |
|--|--|--|
| `tests/phone/smspdu.py` | `make test` | the PC's codec: known PDUs, packing, round trips of every kind of text (36 checks) |
| `tests/phone/host_test.py` | `make test` | `lib/phone` compiled for the PC (`tests/phone/host.sh`), the modem at its other end, in a time of the test's own. The codec: known PDUs, and 317 texts encoded and decoded by both sides, byte for byte. 89 checks of scenarios on the generic modem: calls both ways and every way they end, messages (alphabets, parts in any order, a part that never comes, `+CMT`, a full store at the start, a message that cannot be kept), garbage, a lost command, a slow modem, answers a byte at a time, a restart in a call and a silent one, no modem, no SIM, a PIN, no service, roaming, power off and on, both vendors. **On each of the three personalities** (31 checks each): a call out with the list asked for at the modem's reports and every 10 s (Quectel: 4 to 10 times in 35 s) or every second (the others), calls in answered, missed and declined, messages of every kind, the network's time, a restart in a call, the SIM out and in, service lost and found within 5 s, airplane mode, a raw command. **The satellite receiver** (11): on, no fix, a fix north and south, lines that are no `+QGPSLOC`, on when it is on, the module restarting, the receiver off behind phoned's back, off; refused on a modem that is not Quectel's. **A second call** on two of them (11 each): declined, taken, the first hung up, the caller giving up. **The EG25-G's own** (31): the port of unsolicited lines, nothing asked for 280 s and one round at 300, a signal change with no command, `+CREG: 0` with `+CEREG: 1`, the data connection in the list, a restart's lines and the set-up made once more after `SMS DONE`, VoLTE and the carrier profile across restarts, the SIM's own report, the store full and emptied, power down with and without `POWERED DOWN`, no time from the network yet. **1000 fuzzed runs** on a personality drawn each time: noise and unsolicited lines between the lines of every answer, lost commands and restarts at random, calls and messages both ways; afterwards every message that came is there once and whole, every message sent went out once or was said to have failed, no call is left and the status is the modem's |
| `tests/phone/phone_test.py` | `make test` (the generic modem), `make test-m4` (**the EG25-G**) | phoned in the system, the modem on `/dev/eia2`: the files, `phone` and `sms`, the clock set from the network's time, `phone at`, calls, the missed count and `seen`, a second call declined, airplane mode, messages, events, marking and deleting, phoned killed and started again (a queued message is sent), the modem restarting, a restart of the whole system with the card kept; the system suspended: a call and a message end the sleep and are there, also when the suspend begins in the middle of one of the modem's lines; 9P written by hand to `/srv/phone` (`p9test -x phone ctl`: a walk of 200 names, a write cut off before its count) refused, phoned serving on; `/phone/gps` (the EG25-G: on, no fix, a fix, three reads one question, 5 s later another, off; the generic modem: refused with the reason) (54 checks) |
| `tests/phone/biglog_test.py` | `make test`, `make test-m4` | section 5a: phoned on a log of 1000 messages (the conversations, a conversation's places, how long each takes against reading the whole log), and the emulator stopped dead three times while 40 messages are being taken from the modem (10 checks) |
| `tests/imxrt/drvtest.sh` (`test_eia`) | `make test-teensy` | the Teensy's line driver against the LPUART's register model: start, receive, an overrun of the FIFO, a full ring, RTS at three quarters and a half, the transmit ring and its interrupt, CTS away and back, another baud rate, the ring line's count (16 checks; the pin's falling-edge interrupt against the GPIO model: `test_gpio`) |
| `tests/imxrt/drvtest.sh` (`test_pcm`) | `make test-teensy` | the call's sound on SAI2 against its register model and the eDMA model: set-up, whole calls with the clocks 200 ppm apart, the latency, the low-pass, mute, the bit-timing knobs, a call's 2^32nd microphone sample (14 checks; [`audio.md`](audio.md) A.13) |
| `tests/imxrt/kitcall.sh` | `make test-teensy` | the kit's system with phoned and the emulated EG25-G on `/dev/eia2` and on the SAI2 model of its PCM pins: `AT+QDAI` set and in force after `phone restart`, a call's sound each way at its rate and level, the clocks apart, mute, music turned down under it, the latency, phoned killed in a call, the meter, the cost (18 checks) |
| `tests/imxrt/kitphone.sh` | `make test-teensy` | **on the Teensy's line driver, phoned started by the boot shell** (the card has `etc/phone.conf`: `poll 20`, `sleep on`): `/dev/eia2` is `drivers/tty/lpuart_eia.ad` over the LPUART model, whose wire is an emulated UART with the emulated modem (as an EG25-G) behind it; the reset line, the supply and DTR reach the modem (`modem.py --lines`). The Teensy's image with flick, by touch (126 checks): dial from the Phone app, the screen of a call that comes in, answer, hang up, a message that arrives shown in Messages with its notification, a message written on the on-screen keyboard received by the modem, the ring's sound; a name given to a number and shown everywhere; a text of two rows and its count; accents and a box for an emoji; a conversation and a list longer than the screen, flicked; the tiles' counts; the green bar of a call behind the home screen and the tap that returns; a second call declined; airplane mode; the modem hung (its reset line pulsed), powered off and on (its supply switched), asleep between questions (DTR; no byte lost); the ring line's interrupt (`rings`: none while nobody rings, one each time the line comes on); phoned killed and started again by the boot shell, flick finding it |

The fuzzed runs found what the scenarios did not: an answer that comes
after its command was given up was taken for the next command's (a whole
set-up shifted by one), a `> ` prompt followed at once by an unsolicited
line, the call list starving everything else on a slow modem, a place of
the message store reused before its clearing was confirmed.

## 10. What is left

- **Everything on the board with the modem**: section 13.
- **A suspend on the Teensy** (STOP mode: [`power.md`](power.md)). The
  modem ends a sleep since 2026-12-24: a suspended QEMU system wakes at
  its first byte, and the Teensy's ring line (pin 31) has an interrupt of
  its own (`rings` in `/dev/eia2ctl`), which ends the idle thread's WAIT.
  The Teensy has no suspend yet; when it has, that interrupt is its wake
  source, a ring line that is already low when the suspend begins must
  end it at once, and phoned should then ask for the call list and list
  the message store once (the UART may have lost the line that said so
  while the chip woke; today phoned lists the store at its start and when
  the modem says it is full).
- **Call audio** on the card: section 13 C. Built for path A in the
  emulators (section 7), the microphone's driver too (audio.md A.12: one
  to buy and wire, [`boards/teensy41.md`](boards/teensy41.md) 1b); echo
  cancellation and the headset's route are not.
- **Mobile data**: section 10a (the transport decided and the first build, 2026-12-25, emulator only).
- **GNSS: built 2026-12-24, emulator only** (`gps on|off` in `/phone/ctl`,
  `/phone/gps`, `phone gps`: sections 2 and 8; `AT+QGPSLOC=2`, whose
  degrees need no arithmetic here, where the design said `=0`). Left: the
  card on the bench (section 13 D): the antenna connector is the card's
  third (GNSS), and an active antenna needs the module's bias, a setting
  the application note at hand does not have; assisted start (the note's
  `AT+QGPS=2` and its SUPL and XTRA commands), the speed and course the
  line also carries, the system's clock from the satellites, a map.
- **flick**: conference calls and holding a call.
- **phoned ends on a 9P message whose size field is impossible** (under 7 or over 1056 bytes: the stream cannot be found again after it), as netd does: whoever may open `/srv/phone` (its poster's user, [`users.md`](users.md)) can end it that way, and the boot shell starts it again. Messages that are only wrong inside (too short for their type, a walk of more than 16 names) are answered with an error since 2026-12-24; until then 200 names walked ended phoned with a fault.
- **A modem that restarts is set up twice** where its SMS commands were
  refused the first time (section 4): `modem starting` shows for a second
  or two more, and a call is refused in that time.
- **A service is looked after while the boot shell is at its prompt**: a
  phoned that died is started again 2 s later at the earliest, and after
  the foreground program at the console has ended at the latest
  (section 3b).
- **VoLTE's state by itself.** No unsolicited line for the IMS
  registration is in Quectel's manual: `volte` is asked every round.
- **A log beyond some thousands of messages**: phoned reads it through for
  the conversations and for a conversation (section 5a: a third of a
  second for 1000 in the emulator). Past that the answer is a second file
  of places written beside the log, not more reading.

## 10a. Mobile data (2026-12-25: emulator only, all of it; the card is not here)

The aim: with the EG25-G fitted, the tablet has an IP connection over the
cellular network through netd, so that `ping`, `hget`, `ssh` and `sntp`
work without the USB cable.

### The transport, and why

Two ways were open (section 10 had them as a plan):

| | PPP on the UART, under TS 27.010's multiplexer | The card's USB (ECM, RNDIS or QMI) on the Teensy's host port |
|--|--|--|
| wiring | none new: the UART of section 3a | the card's USB pair to the Teensy's five host pads, and its VBUS |
| software that does not exist yet | the multiplexer in phoned, PPP, a second interface in netd | a USB **host** stack (the tree has the device side only: `soc/imxrt1062/usbdc.ad`), a hub-less enumeration, a CDC class driver, then the same second interface in netd; the AT commands move to the card's USB serial function |
| speed | the UART's: see below | the network's (the card is Cat 4: 150 Mbit/s down) |
| can be tested before the card is here | yes, all of it: the modem model speaks both | not the host controller |

**Built: PPP under the multiplexer.** It needs no wiring, phoned already
owns the line, and calls, messages and the satellite receiver keep their
AT channel while data flows. USB stays the way to speed, later.

**What the UART gives.** The card's main UART goes to **230400 bit/s**
(EG25-G Mini PCIe hardware design V1.0, table 2 and section 3.7: 9600 to
230400, 115200 by default; the module itself would do more, the card's
level shifter does not: `AT+IPR` in the AT manual lists up to 4 Mbit/s for
the module). 8N1 is ten bits a byte:

| line speed | bytes/s on the wire | after the multiplexer (6 bytes a frame of up to 127) and PPP (8 bytes a packet, 1 % of escapes) | 2 MB takes |
|--|--|--|--|
| 115200 (the default; what the multiplexer's set-up names) | 11,520 | about 10.8 KB/s (87 kbit/s) | 3 min 10 s |
| 230400 (the card's most) | 23,040 | about 21.7 KB/s (173 kbit/s) | 1 min 35 s |

That is a modem of the nineties on an LTE radio, and it is enough for what
was asked: a ping, the clock by SNTP, ssh, a web page or a file of some
hundreds of kilobytes. It is **not** enough for a system image or for
audio over the network; that is USB's job. The line must run with RTS/CTS
(`flow on`, pins 36 and 37) at these rates: a packet arrives in 45 ms and
the driver's receive ring holds 2048 bytes.

**Is the multiplexer there?** The hardware design marks CMUX "under
development" (2019). Quectel's AT manual V2.0 says only that `AT+IPR`
cannot change the rate "in multiplex mode"; an EC21 answers `AT+CMUX=?`
with `+CMUX: (0),(0-2),(1-7),(1-32768),(1-255),(0-100),(2-255),(1-255),(1-7)`
(Quectel's forum, "Documentation for CMUX mode": basic mode only), and
Zephyr's cellular modem driver runs the EG25-G with
`AT+CMUX=0,0,5,127,10,3,30,10,2`, AT commands on channel 1 and
`ATD*99***1#` on channel 2. That is what phoned sends. **The real card has
to confirm it** (section 13); if it refuses, the fallback is PPP alone on
the UART with the AT channel taken back by DTR for a call (PPP application
note V1.0, 4.1: `AT&D1`, the ring line says that something waits), which
is not built.

**PPP** by Quectel's PPP application note V1.0 (EC2x, EG9x, EM05): the APN
set with `AT+CGDCONT=1,"IP","APN"`, `ATD*99#`, `CONNECT`, then LCP, PAP or
CHAP (0xc023, 0xc223) and IPCP "on the basis of standard Point-to-Point
Protocol"; ended with an LCP Terminate-Request. T-Mobile's APN
(`fast.t-mobile.com`) wants no name or password; the module asks for one
all the same, and takes any.

### What is built

```
hamsh$ echo 'apn fast.t-mobile.com' >> /etc/phone.conf     # once; then phoned again
hamsh$ phone data on                                       # or `data on` in /etc/phone.conf
hamsh$ phone status | grep data
data up 10.20.30.40 dns 10.64.0.53 10.64.0.54
hamsh$ ping example.org ; hget http://example.org/ ; sntp pool.ntp.org ; ssh pc
hamsh$ phone data off
```

```
 modem ==UART, frames of TS 27.010==> phoned --+-- channel 1: AT commands, as before (lib/phone/at.ad)
                                               +-- channel 2: ATD*99***1#, then the file /phone/data
 /phone/data <--> pppd (LCP, PAP or CHAP, IPCP) <--> /net/pkt: netd's packet interface (net.md 4a)
```

| Piece | File | |
|--|--|--|
| the multiplexer | `lib/phone/cmux.ad` | TS 27.010's basic option: frames in and out, nothing else; no table for its FCS (it covers three bytes of a frame) |
| the data connection | `user/progs/phoned.ad` (`data_*`, `mux_*`) | below |
| PPP | `user/progs/pppd.ad` | its own program, started by phoned at `CONNECT`, gone with the connection |
| the interface | `user/progs/netd.ad` (`/net/pkt`; [`net.md`](net.md) 4a) | a link of IP packets served by a program, the way Plan 9's `pkt` medium is |

**Off until asked.** Nothing of it runs, and the line is plain, until
`data on` is written to `/phone/ctl` (`phone data on`) or stands in
`/etc/phone.conf`. Without an `apn NAME` line there it is refused in
words. Then phoned

1. sends `AT+CMUX=0,0,5,127,10,3,30,10,2` through the AT engine and, at
   its `OK`, opens channels 0, 1 and 2 (SABM, UA; a second each, three
   tries), says each channel's lines are ready (MSC), and from there on
   wraps what the engine sends in frames of channel 1 and gives it what
   arrives there: the engine does not notice. A modem that answers
   `ERROR` leaves everything as it was, and `/phone/status` says
   `data failed: the modem refused AT+CMUX (the multiplexer)`;
2. on channel 2: `AT+CGDCONT=1,"IP","APN"`, `ATD*99***1#`; at `CONNECT`
   the channel's bytes are the file **`/phone/data`** (one opener; a read
   waits for bytes, a write sends them; 1 KB waits for the reader) and
   **pppd** is started (`-u NAME -p PASSWORD` from the `apnuser` and
   `apnpass` lines, if any);
3. pppd agrees the link (a receive unit of 1024 bytes: a packet is one
   message of netd's file server; no escapes beyond the frame's own; PAP,
   or CHAP with MD5, when the network asks; an address and two DNS
   servers from IPCP), starts `netd -p` if no netd runs (no USB network:
   the case this is for), brings netd's packet interface up, and tells
   phoned: **`data up ADDRESS dns A B`** in `/phone/status`, the event
   `data up ...`.

`data off` closes channel 2, which hangs the connection up; pppd reads
the end of `/phone/data` and goes, and netd's interface with it. The
multiplexer stays (channel 2 is opened again at the next `data on`); a
modem that restarts ends it (the engine loses the modem: the line is
plain again), and a phoned that starts sends the multiplexer's close-down, once,
frame to a modem that does not answer within 3 s, in case an earlier
phoned left it in frames. The network's `NO CARRIER`, pppd dying, an
attempt that fails: dialed again after 5 or 10 s while data is on, after
a minute from the third failure in a row. `/phone/status`'s `data` line:
`off`, `waiting`, `dialing`, `connected` (PPP is being agreed), `up ...`,
`failed: WHY`. The modem is not put to sleep (`sleep on`) while the line
carries frames.

**Tested** by `tests/phone/data_test.py` (QEMU's M7 board with **no
Ethernet**, the emulated EG25-G whose model got the multiplexer, a PPP
server and a small internet: `tests/phone/modemdata.py`): off until
asked; the whole set-up; a ping; a name by the network's DNS server and
a page of 21 KB fetched with hget, the same bytes; sntp; a call taken, a
message in and one out while data is up; off, on again, the network
ending it; PAP with a name and password, and wrong ones; a modem that
refuses `AT+CMUX`.

### What only the real card can show

- that `AT+CMUX=0,0,5,127,10,3,30,10,2` is taken on its main UART, and what
  it does with channel 2 closed (DISC) in data state: the model hangs up,
  as a dropped DTR would;
- whether unsolicited lines (`RING`, `+CMTI`) come on channel 1 with the
  port of `AT+QURCCFG` as it is set today (`uart1`), or need another word;
- that it honours a receive unit of 1024 (it must not send larger frames;
  TCP is safe either way: this side offers a segment size of 984);
- the authentication it asks for (the model asks CHAP, as Qualcomm's
  modems do), and that T-Mobile's APN needs no name;
- 230400 bit/s (`baud 230400` and `AT+IPR`), with `flow on`: nothing here
  changes the modem's speed yet, the line runs at phoned's `baud`;
- its sleep (`AT+QSCLK`) with the multiplexer on;
- on the kit's emulator the wire's 0xFF is the escape of the modem's
  control lines (`modem.py --lines`), so PPP's bytes cannot cross it:
  the data test runs on the QEMU board's plain UART only.

### What is left

IPv6; `AT+IPR` and the speed; the PPP-without-multiplexer fallback;
flick (a switch, the bar's mark); netd keeps running after `data off`
(192 KB on the M7 board) when pppd had to start it; a firewall of any
kind (a listener of netd answers on the cellular address too, where the
carrier lets a call in); the USB transport.

## 11. What it costs

Measured 2026-12-14 on the Teensy 4.1's build (programs run in place from
flash there; emulator only); phoned's line again on 2026-12-15, with the
EG25-G's commands, the second call, the settings file, `/phone/at`, the
clock and the modem's lines in it:

| | Flash | RAM while it runs |
|--|--|--|
| `phoned` | 59.5 KB (43.0 KB on 2026-12-14) | 28 KB of program memory (24.0 KB of buffers and tables, of which the conversations' text 2.4 KB and a conversation's places 1.9 KB, the contacts file 2.1 KB, the settings file's text 0.5 KB, the answer to `/phone/at` 0.8 KB; a 4 KB stack) and **15 KB of the kernel heap** (its process and its reader thread, each with a kernel stack; the 9P connection and the mount) |
| `phone`, `sms` | 3.1 KB, 3.7 KB | while they run |
| flick: Phone, Messages, the ring | 26.3 KB (its code 115,530 -> 141,784 bytes; 16.7 KB of it on 2026-12-14) | 15.1 KB of its data (24 conversations, eight messages of 600 bytes, 32 calls, the contacts file, the text being written; 4.0 KB on 2026-12-14); one more open file (`/phone/call`) |
| six icons | 2.9 KB in the kernel's flash | |
| flick on 2026-12-24: the lists that follow the finger, Contacts, drafts, the ring (silenced, from a file, the waiting call's notes), Settings, six fixes | 20.5 KB (its code 163,026 -> 183,550 bytes: the fixes and the lists 3.7, Contacts 6.9, drafts and the silenced ring 2.1, the ring tone and its settings 3.0, the waiting call's notes 0.4, the Settings app 3.9, the second round 0.7) | 3.5 KB of its data (66,176 -> 69,632 bytes: the drafts file 1.0 KB, the ring tone's names and path 0.7, Contacts' places and form 0.6, Settings 0.7, the lists 0.3); while a call rings with a file, a `play` process |
| two icons more (`users`, `settings` at 16 pixels) | 0.6 KB in the kernel's flash | |

The image grew by 69 KB on 2026-12-14 (2,224,116 -> 2,293,188 bytes of
the 8 MB) and is 2,331,700 bytes on 2026-12-15 (39 KB more: the line's
driver 8.6, phoned 16.5, flick 9.5, the glyphs 1.6, `phone` 0.4); a board
without a modem pays that and nothing else. The 15 KB of kernel heap
are a tenth of what the Teensy has (160 KB): 6 KB of it is the reader
thread, which a read of the serial line that does not wait would save. On
the QEMU boards, which copy programs into RAM, phoned's block is 96 KB on
the M7 machine and 112 KB on the M4 (2026-12-24, `make test` prints it: the
satellite receiver took the M4 build over one of the arena's 16 KB steps;
it was 64 KB on 2026-12-15). The satellite receiver costs 3.3 KB of
phoned's flash and 280 bytes of its memory on the Teensy (text 60,782 ->
64,036 bytes, data and bss 23,980 -> 24,268), and nothing of the modem
while it is off.
The QEMU boards' serial driver is polled: an idle system with phoned
waiting on the line wakes 230 times a second there (1000 before the
driver learnt to look less often at a silent line); the Teensy's is
interrupt-driven (section 3a). It costs 8.6 KB of the kernel's flash
(7.2 KB of it the driver, a third of that the text of its ctl file), 232
bytes of kernel data, and 2.3 KB of kernel heap for its two rings from
the first use of the line on (2026-12-15).

## 12. Choices that could have gone the other way

- **Two files, `call` and `event`**, not one that both shows the state and
  waits: `cat /phone/call` ends, as a status file's read should, and
  `/phone/event` is the one that waits.
- **The message log is one file of lines**, not a directory of a file a
  message: a conversation list needs every message's header, and a
  directory of thousands of files on FAT is slow and costs a cluster a
  message.
- **One write to `send` is one message.** A message in several writes
  would need an end mark.
- **Messages go out in PDU mode even when plain ASCII.**
- **Enter sends** in Messages (there is no way to type a newline there).
- **phoned is a service only where `phone.conf` exists** (section 3b):
  the file is the switch, on the card where a board's `/etc` is memory.
  No image carries one.
- **`power off` powers the module down** (`AT+QPOWD`) and switches its
  supply off; `airplane on` is the radio alone (`AT+CFUN=4`). Until
  2026-12-15 `power off` was `AT+CFUN=0`, which it still is for a modem
  that has no command to power down.
- **This side holds no call.** A second call can be declined, or taken in
  place of the first: no hold, no swapping, no conference. Fewer states
  to get wrong on a 320-pixel screen; `AT+CHLD=2` is there when wanted.
- **What the calls are is always asked of `+CLCC`**, also on a modem that
  reports changes by itself: one more command at each change (five or six
  a call), and no state machine that trusts the order of a vendor's
  lines. The reports say when to ask.
- **A round of questions every 5 minutes** even of a modem that reports
  everything: a line lost on the wire would otherwise be wrong for ever.
  `poll` in `phone.conf` sets another time.
- **The clock is set from the network only when it is not set at all.** It
  is not corrected afterwards, and the time zone is left alone.
- **`/phone/at` takes any command**, also one that breaks phoned's
  set-up (`ATE1`, another `AT+CNMI`): it is for the bench. phoned notices
  an echo and sets the modem up again.
- **`/phone/ctl` is writable by everyone who has the mount**, as `/net` is:
  the mount is its owner's ([`users.md`](users.md)), so `none` has no phone.

## 13. The first day with the real EG25-G

Nothing below has been done: it is the order to do it in. Write down what
the module prints, with the time: section 8's list of guesses is what the
notes will settle.

### A. On the PC (the card in its USB adapter, both antennas on)

The AT port is the third serial port the card shows (`/dev/ttyUSB2`),
115200 baud: `picocom -b 115200 --logfile eg25-day1.log /dev/ttyUSB2`.
Before the SIM goes in, steps 1 to 3 (five minutes, inside the seller's
return window).

| # | Type | Want | If not |
|--|--|--|--|
| 1 | read the label | `EG25GGB...` or `EG25GGC...` | `EG25GGD` is data only: send it back |
| 2 | `ATI`, `AT+QGMR`, `AT+CGSN` | `Quectel`, `EG25`, `Revision: EG25GGBR07A08M2G` (or `GGC`); the full version and the IMEI in the notes | |
| 3 | `AT+QDAI?` | a line of numbers (`+QDAI: 3,0,0,4,0,0,1,1`): the card has digital audio | `ERROR`: a data-only card |
| 4 | SIM in. `AT+CPIN?`, `AT+QCCID`, `AT+CSQ`, `AT+COPS?` | `READY`, the SIM's number, a signal above 10, `T-Mobile` | |
| 5 | `AT+CREG?`, `AT+CEREG?`, `AT+QNWINFO` | `+CEREG: 0,1`; note what `+CREG` says (guess 5 of section 8); `"FDD LTE","310260","LTE BAND 2"` (or 4, 12, 66) | |
| 6 | `AT+QMBNCFG="List"` | the row `Commercial-TMO_VoLTE` with `1,1` (selected, activated) | `AT+QMBNCFG="AutoSel",0`, `AT+QMBNCFG="Deactivate"`, `AT+QMBNCFG="Select","Commercial-TMO_VoLTE"`, `AT+CFUN=1,1` |
| 7 | `AT+QCFG="ims"` (a minute or two after registering) | `+QCFG: "ims",1,1` or `0,1`: the second number is VoLTE | `AT+QCFG="ims",1`, `AT+CFUN=1,1`, ask again. Still `x,0`: stop, see `VOICE.md`'s stop rule |
| 8 | `AT+CFUN=1,1` and watch | every line after it and the seconds between: `RDY`, `+CFUN: 1`, `+CPIN: READY`, `+QUSIM: 1`, `+QIND: SMS DONE`, `+QIND: PB DONE` (guesses 1, 2) | |
| 9 | `ATE0`, `AT+CMEE=1`, `AT+CLIP=1`, `AT^DSCI=1`, `AT+CCWA=1`, `AT+QINDCFG="csq",1` | `OK` each (guess 3: is `^DSCI` taken) | note which is refused: phoned passes a refusal over |
| 10 | `ATD<a number of yours>;` then `AT+CLCC` while it rings, answer it, `AT+CLCC` again | `OK` at once; `^DSCI: 2,0,2,...`, `...,7,...`, `...,3,...` as it goes; `+CLCC: 1,0,0,1,0,"",128` and `+CLCC: 2,0,0,0,0,"<number>",129` | no `^DSCI`: note it (phoned then asks every second) |
| 11 | `AT+VTS="5"`, `AT+CMUT=1`, `AT+CMUT=0`, `AT+CLVL?`, then `AT+CHUP` | `OK` each; the other phone hears the tone; which lines the hang-up prints | |
| 12 | call the SIM from the other phone | `RING`, `+CLIP: "<number>",...`, `^DSCI: 2,1,4,...`; `ATA` answers; hang up at the other end: `NO CARRIER`, `^DSCI ...,6,...` or both (guess 6) | |
| 13 | during a call, call the SIM from a third phone | `+CCWA: "<number>",129,1`; `AT+CLCC` shows state 5; `AT+CHLD=0` sends it away | no `+CCWA`: call waiting is off at the network (`AT+CCWA=1,1` turns it on) |
| 14 | `AT+CMGF=0`, `AT+CPMS?`, `AT+CNMI=2,1,0,0,0`; send the SIM a message | `+CPMS: "ME",0,255,...` (guess 12); `+CMTI: "ME",0`; `AT+CMGR=0` prints a line of hex; `AT+CMGD=0` | |
| 15 | `AT+CMGF=1`, `AT+CMGS="<number>"`, text, Ctrl-Z; then `AT+CMGF=0` | `+CMGS: <n>`, `OK`; it arrives | |
| 16 | `AT+QLTS=1`, `AT+CCLK?` | `+QLTS: "2027/01/..,..:..:..-28,0"`: UTC now | `+QLTS: ""`: not yet; again in a minute |
| 17 | `AT+IPR?`, `AT+IFC?`, `AT+QSIMDET?`, `AT+QCFG="risignaltype"`, `AT+QCFG="urc/ri/ring"` | `115200`, `0,0`; the rest in the notes | `AT+IPR=115200` (kept by the module) |
| 18 | `AT+QURCCFG="urcport","all"` | `OK`: unsolicited lines now come out of the UART **and** this USB port, so the PC can watch what the Teensy gets | |
| 19 | leave it registered two hours; step 10 at 30, 60 and 120 minutes | no `+CEREG: 3` (denied); the calls connect | `VOICE.md`'s stop rule |

Not on the first day: `AT+QSCLK=1`, the satellite receiver (part D). The call's sound is part C
(phoned sets `AT+QDAI` by itself; on the PC it can be tried first, C 1).


### B. On the Teensy

The card stays in its USB adapter, powered from a USB charger or the PC
(which can go on watching the USB AT port). Three wires, 3.3 V signals
(section 3a): **Teensy pin 35 (TX8) to the card's pin 11**, **pin 34
(RX8) to pin 13**, **GND to GND**; with a fourth, **pin 40 to pin 22**
(PERST#), phoned can reset it. Before the first wire: a meter on the
card's pin 13 while it idles must read about 3.3 V (not 1.8: then stop, a
level shifter is needed, and the hardware manual's table 8 is wrong for
this card).

| # | At the Teensy's shell | Want | If not |
|--|--|--|--|
| 1 | `cat /dev/eia2ctl` | `baud 115200 flow off up 0`, the lines `?`: nothing was touched | no such file: an image from before 2026-12-15 |
| 2 | a wire from pin 35 to pin 34, nothing else; `cat /dev/eia2 &` then `echo hello > /dev/eia2`; `cat /dev/eia2ctl` | `hello` printed; `rx 6 tx 6 overruns 0 dropped 0 errors 0`: the driver's first bytes on the chip | nothing: the pins, the mux (`boards/teensy41/modem.ad`); errors: the baud rate's clock |
| 3 | `kill` that `cat`, the wire off, the modem's three wires on | | |
| 4 | `echo 'urcport all' > /etc/phone.conf ; phoned &` then `phone` after 10 s | `modem ready`, `model Quectel, EG25`, `sim ready`, `reg home`, `operator T-Mobile`, a signal, `volte yes`, `profile Commercial-TMO_VoLTE`, `pcm ...` | `modem absent`: TX and RX swapped, or no common ground; `starting` for ever: `phone at ATI` and read |
| 5 | `cat /dev/eia2ctl` | `overruns 0 dropped 0 errors 0`; `peak` far below 2048 | overruns: note how many per minute; `flow on` in `phone.conf` needs pins 36 and 37 wired (section 3a) |
| 6 | `phone at 'AT+QCFG="ims"'`, `phone at AT+QNWINFO` | the modem's own lines | |
| 7 | `phone dial <number>`, `phone` while it rings and when answered, `phone dtmf 5`, `phone hangup`, `phone log` | `state dialing`, `alerting`, `active` within a second or two of the other phone; the log's line with the time | states late by up to 10 s: `^DSCI` never comes after having come once (guess 3) |
| 8 | call it; `phone` ; `phone answer`; hang up at the other end | `state ringing` with the number; `active`; `idle`, `last ended` | |
| 9 | `sms <number> hello from the tablet`; send it one; `sms` | `sent`; the message listed, `*` unread | |
| 10 | `init 5`: flick. Phone: dial, a call in over another app; Messages: read, answer | as `docs/flick-micro.md` 6e shows it from the emulator | |
| 11 | `phone airplane on`, `phone`, `phone airplane off` | `reg none`, then `home` within 10 s | |
| 12 | `phone restart` and watch `phone` | `modem starting`, then `ready` in about 20 s | |
| 13 | with pin 40 wired: `echo reset > /dev/eia2ctl` | the same | |
| 14 | an hour idle, then `cat /dev/eia2ctl` and `phone at AT+CSQ` | `rx` a few hundred bytes (a round every 5 minutes), nothing lost | |
| 15 | with pin 31 wired to the card's pin 17 (RI): `cat /dev/eia2ctl`, call the tablet, send it a message, `cat /dev/eia2ctl` after each | `ri off` at rest and `rings` unchanged over a quiet minute; `rings` one more (or one a ring: `AT+QCFG="urc/ri/ring"` says which) for the call, one more for the message | `rings` climbing by itself: the pin floats (is it wired? its pull-up is 100 kOhm) or the card's RI idles low: say so, the edge is then the wrong one (`boards/teensy41/modem.ad`) |

Then, to keep it: `mkdir /sd/etc ; cp /etc/phone.conf /sd/etc/phone.conf`
(the card is where a Teensy's settings last), and phoned as a service.

### C. The call's sound (section 7; audio.md A.13)

Built and tested only against models: this is where the real card
answers what the manuals do not (section 8, guess 13). **First, the
hardware question only the card and its adapter answer: are its pins 45,
47, 49 and 51 reachable?** A Mini PCIe to USB adapter usually wires USB,
the SIM and power only; the PCM pins then need a Mini PCIe breakout that
brings out every pin (or wires on the adapter's socket). The card gives
no 1.8 V: the translator's 1.8 V side needs its own regulator (from the
Teensy's 3.3 V). Two numbers on the bench are worth more than anything
below: the PCM clock's frequency and when it runs.

| # | Do | Want | If not |
|--|--|--|--|
| 1 | on the PC: `AT+QDAI?`, then `AT+QDAI=1,0,0,4,0,0,1,1`, `AT+CFUN=1,1`, `AT+QDAI?` | `OK`, and `+QDAI: 1,0,0,4,0,0,1,1` after the restart | `ERROR`: the manual's note 7 (R07 matches codecs by itself): note it; the default `3,0,0,4,0,0,1,1` is also master, 2048 kHz, short sync, so go on and see whether the pins carry the call anyway (2) |
| 2 | a scope or logic analyser (1.8 V logic) on pins 45 (PCM_CLK) and 51 (PCM_SYNC): idle, then during a call | 2.048 MHz and 8.000 kHz; note whether they run between calls (the emulated modem clocks only during a call); the sync high for one clock period | no clock at all: not the Telematics (voice) version, or `3,...` without its codec does not clock: try 1 again; another frequency: note it (the SAI follows any clock, only the 8 kHz frame rate matters) |
| 3 | the analyser on pin 47 (PCM_DOUT) beside the clock and sync, during a call with someone talking or a DTMF key pressed at the other end | data changes on the clock's **rising** edge; the MSB in the clock period **after** the sync pulse (the hardware design's figure 7) | changes on the falling edge: `echo call edge fall > /dev/audioctl`; the MSB in the same period as the sync: `echo call sync late > /dev/audioctl` (both take effect at the next call) |
| 4 | the translator wired (below), the Teensy running with phoned (part B); `phone` | `pcm 1,0,0,4,0,0,1,1` (or `... next ...` until the card restarts) | |
| 5 | `cat /dev/audioctl` with no call | `call off ... mic off ... errors 0`, and `in off ...` | `mic none`: an image built without the microphone (`T41_MIC` 0) |
| 6 | `phone dial <number>`; when answered, `cat /dev/audioctl` twice, 1 s apart | `call on`; `down` and `up` grow by about 8000 a second; `fill` near 112 each way; `dry 0 0`, `errors 0` | `down` not growing: no clock at the Teensy (the translator's direction, pins 3 and 4); `errors` growing: sync errors (another frame rate than 8 kHz?), note the number |
| 7 | during the call, with a key pressed on the other phone (a DTMF tone into the call): `grep ^call /dev/audioctl` | `peak` (the loudest sample from the modem since the last read) jumps from near 0 to thousands while the key is held | always large and noisy, speech or not: the bit timing (3); always 0: PCM_DOUT not reaching pin 5 |
| 8 | let the call run 10 minutes; `grep ^call /dev/audioctl` now and then | `ppm` settles at a few tens to a hundred or two (the network's clock against the Teensy's crystal); `dry` and `over` stay at what they were 10 s into the call | `ppm` at +-20000 or growing: the frame rate is not 8 kHz: note `down` per second |
| 9 | `phone mute on`, `phone mute off` during the call | `mute on` in the call line, then `off` | |
| 10 | hang up | `call off`; the clock on pin 45 stops (or not: note it, 2) | |

**The microphone** needs no modem: do M1 to M3 the day it comes (wiring:
[`boards/teensy41.md`](boards/teensy41.md) 1b, SCK 21, WS 20, DATA 6, 3.3 V,
GND, its L/R and CONFIG to GND). M4 on want steps 1 to 8 done.

| # | Do | Want | If not |
|--|--|--|--|
| M1 | `rec -t 3 -o /sd/x.wav`, speaking at arm's length | `rec: /sd/x.wav: 3.000 s, 44100 Hz mono, peak N of 32767`, N some thousands | `the microphone gives no signal`: L/R not at GND, DATA not on pin 6, no 3.3 V; `gives no samples`: the driver, not the wiring: note `grep ^in /dev/audioctl` |
| M2 | `play /sd/x.wav`, or the file on the PC | the voice, at its pitch | loud noise that follows the voice: the bit timing (1b, what only the hardware can tell); a scope on 21, 20 and 6 |
| M3 | `cat /dev/audio > /dev/null &`, then `grep ^in /dev/audioctl` while speaking, and silent | `peak` below about 20000 with a loud voice near it, tens to a few hundred in a quiet room | `echo gain N > /dev/audioctl` (default 40; 57 is twice as loud, 28 half); note the N that suits, for the default |
| M4 | a call; `grep ^call /dev/audioctl` while speaking | `mic 44100`; the second `peak` jumps with the voice; `dry 0 0` | `mic off`: note `grep ^in` and `errors` |
| M5 | the other side listens | your voice, not cut or crackling | crackling: `dry`, `over`, `errors` in the notes; faint or harsh: `gain` |
| M6 | the same with the loudspeaker instead of headphones | **the other side will hear itself**: nothing here cancels it | how bad, at which `call vol`; then `phone at AT+QEEC?`, whether the module's own canceller changes it |
| M7 | `rec -t 5 -o /sd/c.wav &` in the call | your side only, whole; the call goes on | |
| M8 | `phone mute on` | the other side hears nothing (a recording still does) | |

**Wiring** (Teensy pin, the card's pin, direction; [`boards/teensy41.md`](boards/teensy41.md)):
pin 4 <- 45 PCM_CLK, pin 3 <- 51 PCM_SYNC, pin 5 <- 47 PCM_DOUT, pin 2 ->
49 PCM_DIN, through a level translator (1.8 V on the card's side, 3.3 V
on the Teensy's), its grounds common with the card's.

**What only the card can answer** (none of it changes the design; each
has a knob or a note): whether `AT+QDAI=` is taken on its firmware;
whether the default interface clocks the pins; whether the clock runs
between calls; the exact edge and sync timing; whether `AT+CLVL` and
`AT+CMUT` act on PCM_DOUT; the clocks' real drift (`ppm`); how loud the
network's speech is at PCM_DOUT (`call vol` and the master volume to
taste); whether the card's own echo canceller (`AT+QEEC`, `AT+QAUDMOD`)
acts on the PCM path (M6).

### D. Where it is: the satellite receiver (section 8, [GNSS])

An antenna on the card's third connector (GNSS), near a window. On the PC
first (part A's terminal), then at the Teensy's shell.

| # | Do | Want | If not |
|--|--|--|--|
| G1 | PC: `AT+QGPS?` | `+QGPS: 0` | 1: something turned it on (`AT+QGPSCFG="autogps"`): `AT+QGPSEND` |
| G2 | PC: `AT+QGPS=1`, then `AT+QGPSLOC=2` every 10 s | `OK`; `+CME ERROR: 516` (not fixed now) for the first minute or so of a cold start, then `+QGPSLOC: hhmmss.sss,dd.ddddd,ddd.ddddd,HDOP,altitude,fix,...,ddmmyy,nn` | 516 for more than five minutes outdoors: the antenna (passive, or active without its supply: the module's bias is a setting to find in its hardware manual), the connector; `+CME ERROR: 505`: it is not on; another code: the note's chapter 4 |
| G3 | PC: write the line down; `AT+QGPSEND` | `OK` | |
| G4 | Teensy: `phone gps` | `off` | |
| G5 | `phone gps on`, `phone status` | `gps on` | `phone: this modem has no satellite receiver that phoned knows`: `ATI` did not say Quectel (`vendor quectel` in `phone.conf`) |
| G6 | `phone gps`, again after a minute | `nofix`, then `fix LAT LON ALT HDOP TIME` with G2's place (south and west negative) and a TIME that `date` agrees with | `nofix` for ever while G2 worked: read `phone at AT+QGPSLOC=2` and compare the line's shape with section 8: a field phoned does not take for a number makes it `nofix` |
| G7 | `phone restart`, then `phone status` and `phone gps` | `gps on` again once the modem is ready (the module forgets it; phoned turns it on again) | |
| G8 | `phone gps off`, `phone gps` | `off`; with an ammeter in the card's supply: what the receiver drew | |
