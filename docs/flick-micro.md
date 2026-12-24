<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Flick Micro: a gesture shell for the colour panel

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status (2026-12-01): implemented and emulator-tested (`make test-teensy`,
step `kitsys`); **never run on the kit**. Written first as the design note;
section 8 has the measured numbers. Kit and handheld only (Teensy 4.1 / i.MX RT1062, ST7796U 320 x 480, FT6336U
touch, CardKB, a built-in keyboard or the on-screen keyboard of section 6). The Feather nRF52840 build does not
get any of it.

Flick (David's Linux phone shell) gives the ideas and the look: a grid of
apps, edge swipes, cards for open apps, the dark palette (`#0a0a0f`
background, `#1a1a24` surfaces, `#4a9eff` primary, `#e94560` accent). No
Flick code is used. Flick's README still describes an orbital launcher;
that is not built.

## 1. Gestures and keys

The panel is used in **portrait**, 320 x 480. An edge swipe starts within
24 pixels of an edge and counts when the finger has travelled 60 pixels
(Flick: 40 and 100 on a phone; the 3.5-inch panel is smaller).

| Gesture | Where | Does | Key (CardKB Fn + digit = F1..F4) |
|--|--|--|--|
| tap | home | open the app (or bring it to the front if it runs); the Terminal's tile starts **another terminal** while fewer than six are open ("Terminal 2" ... "Terminal 6", each its own hamsh: section 5; David, 2026-12-12); an open one is reached through the open apps | arrows move the selection, Enter opens |
| swipe right, from the left edge | home or an app | **notifications** slide in from the left | F2 |
| swipe left, from the right edge | home or an app | **open apps** slide in from the right | F3 |
| swipe down, from the top edge | an app | **close** the app (its process ends) | F4 |
| swipe up, from the bottom edge, a full swipe (200 px or more) | an app, an area | **home**; the app keeps running (not in David's description; Flick has a bottom-edge gesture, and without it an app could only be left by closing it or through an area) | F1 |
| swipe up, from the bottom edge, a short swipe (60 to 199 px) | an app that takes text (the terminal, the editor, Files while a name is typed) | **the on-screen keyboard** comes up (as in Flick; David, 2026-12-02); the pill turns blue at 60 px and green at 200 px, so the finger can tell which it will get | |
| the opposite swipe | notifications, open apps | back where it came from | Esc (in an area) |
| swipe right, from the left edge, far (160 px or more: half the screen) | open apps | **home**, the grid of apps, wherever the open apps were entered from (David, 2026-12-11); a shorter one (60 to 159 px) is the opposite swipe above: back to the app it came from. The pill turns blue at 60 px and green at 160 px | F1 |
| swipe sideways | open apps | the row of cards follows the finger; let go after **20 px** or more and it moves on at least one card (as many as the finger went, to the nearest); let go **fast** (over 500 px a second) and it is flung on a card for every 300 px a second (1,000 px/s: three cards), to the end of the row at most, slowing to rest in at most three frames; under 20 px it goes back. A swipe that starts at the right edge moves the cards here too (David on the board, 2026-12-13: "you have to swipe way too much to switch between the cards"; until then the row followed the finger and came to rest with the nearest card in the middle, so a card took 45 px). Below | left, right |
| tap a card | open apps | switch to that app (its ✕: close it) | Enter |
| drag a card up | open apps | the card follows the finger, smaller and darker the further it goes; past 80 px its frame turns red and "let go to close" shows below it. Let go there: it flies off the top (two frames), the app closes and the cards beside it move into the gap (two frames); let go short of 80 px: it springs back (David, 2026-12-12: "there should be some amount of animation so you can tell that it's going to be closed"). Its ✕ and Del close it with the same flight | Del |
| tap a notification | notifications | dismiss it; "Clear all" dismisses all | Del, Enter |
| drag up or down, or fling | a list longer than its place: Music's files, the Audiobooks' library and chapters, the notifications, Files' entries, the editor's text, Phone's recent calls, Messages' conversations and a conversation's bubbles | the list follows the finger by the pixel and, let go while moving, runs on and slows down (section 1a) | up, down |
| tap the keyboard key in the status bar | the terminal | show or hide the on-screen keyboard (section 6) | (typing on the CardKB hides it) |
| (none) | anywhere | F10 gives the screen back to the console and ends flick | F10 |

### 1a. Home, close, back and lists: the same in every app

One page for what must not differ from app to app (checked app by app,
2026-12-15; the two tables are the whole of it).

| To | Touch | Key | In every app? |
|--|--|--|--|
| go **home** (the app runs on) | a full swipe up from the bottom edge (200 px; the pill turns green) | F1 | yes, and in the two areas; with the on-screen keyboard up as well (a short swipe there brings or keeps the keyboard) |
| **close** the app | a swipe down from the top edge; or its card's ✕, or its card flicked up, in the open apps | F4; Del on its card | yes. The editor with unsaved changes asks Save / Discard / Cancel first, whichever way it is closed. Music and Audiobooks stop their sound; a call is not ended by closing Phone |
| see the **notifications** / the **open apps** | a swipe from the left / right edge | F2 / F3 | yes, and from home |
| leave an area again | the opposite swipe | Esc | notifications and open apps |
| go **back** inside an app (a folder up, the book's page to the library, the chapter list to the book, a conversation to the list, a contact's page to the list) | the round button with the chevron at the top left of the window | Esc (Audiobooks, Messages, Contacts), Backspace or left (Files) | where there is a "back": Files, Audiobooks, Messages, Contacts, Phone's settings. There is no back gesture: the left edge is the notifications' everywhere |
| scroll a list | drag; let go while moving and it runs on | up / down choose a row, the list follows | Music, Audiobooks (library, chapters), notifications, Files, the editor (by rows of text), Phone's Recent, Messages (the conversations, a conversation's bubbles) and Contacts: every list (since 2026-12-24; Phone's and Messages' moved by a flick, when the finger lifted, until then) |
| the keyboard | its key in the status bar; a short swipe up from the bottom edge brings it, a swipe down on it hides it | typing on the CardKB hides it | the apps that take text: the terminal, the editor, Files, Messages and Contacts while something is typed |

| What is touched | Shows it | Does it |
|--|--|--|
| a tile, a button, a key, a row, a notification | lit while the finger is on it (a fifth of the way to white, or the row's surface colour); the look goes when the finger moves more than 14 px away | at the lift, if the finger has not moved more than 14 px |
| a list | follows the finger once it has moved more than 14 px up or down; a mark at the right edge shows where the box is in the list, while the list is longer than its box | let go at rest: stays; let go over 300 px a second: runs on, losing its speed over about a quarter of a second, to the list's end at most; a finger put on a list that runs on stops it and taps nothing |
| an edge | the pill follows the finger; blue when lifting will do it, green for the far action | at the lift |

The lists share one piece of code (`lib/flick/scroll.ad`; Files and the
editor have the same numbers in their own touch handling, which also does
their long press), the pressed look another (`sb_pressed`, `sb_btn` in
`lib/flick/sb.ad`). Phone's recent calls and Messages' conversations use
both since 2026-12-24, and their buttons and keys the pressed look; a
conversation's bubbles follow the finger through the same code, with ends
of their own (section 6e). Tested in `kitpolish` (section 6f), `kitphone`
and `kitphone2`.

**Swiping through the cards.** The first 14 pixels of a touch in the open
apps decide what it is (the tap distance): sideways, the cards follow the
finger; upwards, the card under it is lifted (closing it); less, it is a
tap. At the lift flick takes the finger's speed from the touch events' own
times (`/dev/draw/event`, the time of the touch panel's poll that saw each:
flick draws only 7-9 frames a second while the cards move, so its own clock
at the read would be up to a frame late): from its place 40 ms or more
before the last move to that move; a lift that comes more than 40 ms (two
polls) after the last move means the finger stopped first, and that time
counts, so a drag that stops and lets go moves by its distance only. The
touch panel's polling thread runs above the programs (priority 3, programs
4): below them it was not run while flick drew, and the end of a quick
swipe was seen a frame late, the lift at a place the finger had already
left (found in the emulator, 2026-12-13). Constants in `user/progs/flick.ad`:
`SW_STEP` 20, `SW_FLING_V` 800, `SW_CARD_V` 400, `SW_VEL_MS` 40. On the
glass, 2026-12-13, David: one card was a little tricky to get on this small
screen at 500 and 300; the one-card range is now wider (a swipe flings two
cards from 800 pixels a second, three from 1200).

**Fast edge swipes** (2026-12-17). A finger that starts a swipe at the
edge is moving when the touch panel first reports it, and the report comes
late: the FT6336U scans the glass on its own (its period taken as 8 to 17
ms; not measured) and the driver reads it every 20 ms, so the first point
flick gets can be 20 to 37 ms after the finger landed, at 1.5 px/ms 30 to
55 pixels in, past the 24-pixel edge. A model of it (the finger landing 0
to 12 px from the edge at a steady speed, the chip's scan and the poll at
random phases, 20,000 swipes a speed) missed the edge this often until
then, and with the rule below:

| speed (px/ms; 1 px = 0.15 mm) | 0.3 | 0.6 | 1.0 | 1.5 | 2.0 | 3.0 |
|--|--|--|--|--|--|--|
| missed before, scan every 8 / 17 ms | 0 / 0 % | 1 / 4 % | 17 / 19 % | 40 / 40 % | 55 / 55 % | 70 / 70 % |
| missed now | 0 / 0 % | 0 / 0 % | 0 / 1 % | 0 / 5 % | 8 / 12 % | 30 / 30 % |

The rule (`edge_late` in `user/progs/flick.ad`): at the first move after a
press that was not at an edge, a press seen within 48 pixels of the left,
right or bottom edge (`EDGE_FAST`) is an edge swipe from it when the finger
moves away from that edge faster than 0.25 px/ms (a pixel every 4 ms;
`EDGE_VMS`) and, at that speed, was within the 24 pixels one poll (20 ms,
`EDGE_BACK`) before the press was seen: the place extrapolated back along
the first two points, with their own times (`/dev/draw/event`'s). Not the
top edge: its swipe closes the app, and lists start under it; the bottom
edge only for a press that is not on a list, nor in Files or the editor,
whose rows and text are lists of their own (Music's list and Files', flung
up from the last row at y 440, went home in the first tries of it). A press then
lets go of the list or the button it was on, as one at the edge does; a
finger that lifts within 14 px is still a tap where it went down (a tap at
the edge always was one). Alternatives looked at: a faster poll while the
finger is down does nothing for the first point, which the idle poll finds;
a 10 ms poll throughout halves the lead and doubles the bus time (a poll is
about 0.8 ms of 100 kHz I2C, waited for at priority 3: 4 % of the processor
at 20 ms, 8 % at 10); a wider edge for every touch would take lists and
buttons from 24 to 48 px in from the edge. The cost of the rule: a swipe
that truly starts 24 to 48 px from a side edge and moves away from it fast
is taken as the edge's (in the open apps, a fast swipe to the right from
there goes back instead of moving the cards). Tested in `kitpolish` (the
touch model's `LATE`: the finger lands that long before the driver's first
read): from the left edge at 1.5 px/ms first seen at x 34, from the bottom
at 2 px/ms at y 448, from the right at 2 px/ms at x 280: the notifications,
home, the open apps (each did nothing before); as fast from x 60: nothing;
Music's list flung up from y 440 (1 px/ms): flung, not home;
the Audiobooks' back key and a list row tapped at x 26 with the finger
rolling 8 px inwards in 20 ms: taps. Emulator only.

In an app every key goes to the app (the terminal needs Esc, the arrows and
Ctrl, which the CardKB makes as Fn + a letter), so the shell's own keys are
F1..F4 (Fn+1..Fn+4 on the CardKB), which no program on this system reads.
On home and in the two areas the arrows, Enter, Esc and Del work as listed.
The handheld's keyboard sends the same bytes; dedicated keys can be mapped
onto F1..F4 in `keymap.ad`.

## 2. Screen layout (portrait 320 x 480)

```
 y   0 ┌──────────────────────────────┐
       │ 12:04      Home   .ıl 412K ▭ │  status bar, 20 px: clock (uptime until
 y  20 ├──────────────────────────────┤  the clock is set), title, the signal,
       │  ┌────┐    ┌────┐    ┌────┐  │  free memory, the battery (if any)
       │  │ >_ │    │ ⓘ  │    │ ◷  │  │
       │  └────┘    └────┘    └────┘  │  home: 3 columns x 4 rows of 106 x 102
       │ Terminal   System    Clock   │  cells; a 64 x 64 rounded tile, a
       │  ┌────┐    ┌────┐            │  32 x 32 icon in it, the name below
       │  │ ▦  │    │ ⚙  │            │
       │  └────┘    └────┘            │
       │   Calc      ...              │
       │                              │
 y 456 │         ○   ●   ○            │  where you are: notifications, home,
 y 468 │          ────────            │  open apps; the home bar
 y 480 └──────────────────────────────┘
```

Pictures from the emulator (the panel model's memory, `tests/imxrt/kitsys.sh`):
[home](img/flick-home.png), [notifications](img/flick-notifications.png),
[open apps](img/flick-apps.png), [open apps while scrolling](img/flick-apps-scroll.png),
[terminal](img/flick-terminal-echo.png), [terminal with the on-screen keyboard](img/flick-keyboard.png),
[Music](img/flick-music.png) (section 6b), [Files](img/flick-files.png) and
[the editor](img/flick-editor.png) (section 6d).

An app gets 320 x 460 below the status bar (whose title is then the app's
name). The terminal is 53 x 35 cells of 6 x 13 (53 x 20 while the on-screen
keyboard is up). Notifications are a list
of cards 300 x 54, 8 pixels apart (six visible; five under the now-playing
card, and the list then scrolls: until 2026-12-15 the sixth lay under
"Clear all"). A note keeps 71 characters: 40 fit a line of its card, a
longer text goes on on the second line, broken at a word, with its age at
the right.

The home screen's rows are 102 pixels apart from y 30 (104 from 36 until
2026-12-15: with the fourth row, which the phone's tiles brought, the hint
line stood one pixel under "Messages"; now twelve).

**The status bar**, left to right: the clock (the zone's time of day,
HH:MM, 24 hours; the time since the start, H:MM:SS, until the clock is
set); the title, centred; the keyboard's key (x 196..235) in an app that
takes text; then a bell (red: unread notifications), a phone (green: a
call is up), a note or a book (blue: playing, grey: paused); the signal
mark; the free memory in KB; the battery. The icons are 20 pixels apart
and end 6 pixels left of the number (4 left of the signal mark). As many
of them are drawn as fit right of the keyboard's key (without it: right of
the longest title), the bell first: with the key, the signal mark and the
battery all there, that is the bell alone.

**The signal mark and the battery** (2026-12-16, emulator only; until then
a fixed green battery icon stood at the right and the bar had no signal
mark). flick reads both every 5 s while the screen is on, and at once when
phoned comes or goes, and draws the bar again only when one of them has
changed.

- **The signal** is there while phoned runs: four bars (2, 5, 8 and 11
  pixels tall) left of the free-memory number, as many white as
  `/phone/status`' `signal` says, the rest grey. Not registered (`reg`
  is not `home` or `roaming`: searching, denied, airplane mode, no SIM):
  all four grey and a small red x over them. Without phoned: no mark.
- **The battery** is drawn only when something knows its charge:
  `/dev/battery` first (a board with a fuel gauge: [`devices.md`](devices.md),
  `drivers/battery.ad`; its first word is the percent), else the `battery`
  line of `/phone/status` (the modem's supply as `AT+CBC` gives it,
  [`phone.md`](phone.md)). An outline of 16 x 10 with its pole, and inside
  it a bar of 1 to 12 pixels for the percent: green, yellow from 20 %, red
  from 10 %, blue while `/dev/battery` says `charging`. **With no source
  nothing is drawn** and the number stands at the right edge: the kit has
  no gauge and no battery, and a picture of a full one would say
  otherwise. A file that is not there, a read that fails and a `-` for the
  percent all count as no source.
- **Cost of a change**: a new level is one op that differs, the bar inside
  the outline (at most 12 x 6 pixels); a bar of the signal that changes is
  3 x 11 at most. When the battery or the mark comes or goes the ops after
  it in the list move and what follows it in the list is compared anew
  (once; section 8 has the numbers). Reading costs an open of `/dev/battery` (refused at once on
  a board without one) and, while phoned runs, one read of
  `/phone/status` every 5 s.

**Open apps** is Flick's switcher (`AppSwitcherPanel` in Flick's
`shell.slint`), small: a row of cards **in the shape of an app's screen**
(David, 2026-12-11: until then a card was 256 x 264 and showed the top of
the screen), the middle one 256 x 385 (80 % of the width; a 24-pixel title
strip, then the app's whole 320 x 460 at 248 x 357, a 4-pixel frame) at
(32, 46), the others 90 pixels apart (35
% of a card's width) and smaller the further out they are (1 - 0.1 x distance, at
least 0.75), drawn furthest first so the middle one is on top and its
neighbours peek out at the sides. The hint "tap to switch, flick up to
close" is on the line above the cards (y 26), the three dots below them
where they are on every screen. A card is a title strip (the app's name,
✕) over a **preview of the app's screen**: the app's own display list drawn
again at the card's scale (0.78 in the middle) through a transform in the
scene builder, `clip`ped to the card. Text that would come out smaller than
the 6 x 13 font is drawn in a **small font** (2026-12-11: the public-domain
misc-fixed 4x6, `/dev/draw`'s op `small`): every character where the
scaled-down cell is (a pitch of 6 x the scale, in 1/256 pixel: 4.65 pixels
in the middle card, 4.16 in its neighbours), its baseline on the scaled
baseline, so the terminal's rows in a card are lines of what is on the
terminal, in their colours. The letters are 3 x 5 pixels: short words, a
prompt, a file list can be read, small punctuation only guessed. Below a
scale of 2/3 (a cell under 4 pixels wide: the outermost cards of four or
more, which the nearer ones mostly cover) a line of text is still a block
of its colour. Text outside the card's clip is left out of the list.
Larger text (the clock, the calculator's display, titles) keeps a whole
scale; icons use their 16-pixel versions. The previews are live (the clock ticks in its card). Coming from
an app, its window's four corners close in on the middle card in three
steps (only the corners are sent).

`/dev/draw` takes a list of at most **256 ops** (and 8 KB); a longer one is
refused whole and the screen stays as it was. Until 2026-12-12 that is what
the open apps did with every app open (David on the board: "it never loaded
properly"; eight previews, drawn furthest first, are far more than 256 ops,
and the entry animation's last step stayed on the screen). Now a card's
title and preview are drawn only where the card is **seen**: the screen,
less what its neighbours nearer the middle cover (a neighbour beside the
middle card shows a strip 32 pixels wide; the cards beyond are wholly
behind it and are left out), and the scene builder (`lib/flick/sb.ad`)
leaves out an op of a preview that falls wholly outside the clip. The
scene builder counts ops as well as bytes, so a list it writes is always
one `/dev/draw` takes; when the open apps still do not fit, flick builds
the list again with a preview in the middle card only, and then with none
(the app's icon in its place), rather than lose the middle card's.

When `/dev/draw` refuses a list all the same (a line that is not an op,
more than 256 ops, no memory for its band), flick says so once on its error
output ("flick: /dev/draw refused the screen: draw: line 31 is not an op")
and commits a screen of its own in its place: the bar and the reason; the
next input or the clock's next second builds the screen again (2026-12-12;
until then a refused list was silent, which is how the open apps' bug went
unseen). `flick -r N` spoils its first N screens on purpose, for the kit
test.

**The logo** (2026-12-17, emulator only). Until flick's first frame the
panel shows the boot splash, Hamnix's pig with "Hamnix Micro" under it
(the kernel's, in landscape: [`boards/teensy41.md`](boards/teensy41.md));
flick's first `portrait` and frame replace it. The System app shows the
same logo small, 34 x 48 in white at its top left, where the info icon in
a blue tile was: `/dev/draw`'s icon `hamnix` (`hamnix16` in the cards of
the open apps), made with the splash from `docs/img/logo.svg` at build
time (`scripts/logo2c.py`, `drivers/display/icons.c`). Checked pixel for
pixel in `kitboot5` (the splash) and `kitsys` (the System app).

![the boot splash](img/flick-boot-splash.png) ![the System app](img/flick-system.png)

## 3. Frame buffer or bands

| | Bytes | Where it could live |
|--|--|--|
| full frame, RGB565, 320 x 480 | 307,200 | 44 % of the 704 KB program arena, or PSRAM (not fitted on every kit); it does not fit the 172 KB kernel heap |
| one band of 16 rows, portrait (320 wide) | 10,240 | kernel heap |
| one band, landscape (480 wide; the console) | 15,360 | kernel heap (the buffer is sized for this) |
| `/dev/draw` in all: band 15 KB, two display lists of 8 KB (the new one and the one shown), two op tables of 256 x 24 bytes | 44,032 | taken at the first use: from the kernel heap's pool in PSRAM on a board that has PSRAM (since 2026-12-11), else from the kernel heap |

What a frame buffer would buy is small: the panel keeps its own picture
(GRAM), so a frame buffer only saves re-rasterizing the damaged area, and
rasterizing is not where the time goes:

| | |
|--|--|
| SPI at 15 MHz (the ST7796S's write limit, `T41_PANEL_SPI_HZ`) | full screen 164 ms of bits; at 30 MHz 82 ms; at 40 MHz 61 ms. With the LPSPI's gaps between frames: 211 ms measured on the board in 8-bit frames (2026-12-11), about 178 ms expected in the 32-bit frames used now ([`boards/teensy41-first-boot.md`](boards/teensy41-first-boot.md) section 6) |
| rasterizing 320 x 480 at 600 MHz, about 20 cycles a pixel (fills, glyphs, blending, all ops tested per band) | about 5 ms |

**Decision: bands, no frame buffer.** The damage is what costs, so the
shell keeps it small: the display list is diffed op by op (common head and
tail, so inserting or removing one op only damages that op), up to eight
damage rectangles (four until 2026-12-15: section 8) are kept and only they are re-rasterized and sent. A
frame buffer in PSRAM stays an option for an image-heavy app; nothing here
depends on it. *Measured*: section 8.

**Animations** are therefore small: during an edge swipe a 6-pixel bar
follows the finger along the edge (one narrow rectangle a step, about 3
KB of SPI); a pressed tile is drawn highlighted (64 x 64); the area or app
is drawn once when the gesture completes. No full-screen slides. The
ST7796's vertical scrolling (`VSCRDEF`/`VSCRSADD`) scrolls along the
480-pixel axis, which in portrait is the terminal's: a later step can
scroll the terminal in hardware and send one text row instead of the whole
terminal.

## 4. How apps draw

The scene file design of Hamnix ([`graphics-plan.md`](graphics-plan.md),
section 1.2) carries through:

- **`/dev/draw`** (kernel, `drivers/display/draw.ad`) is the screen: a
  display list in text (`scene`), `commit` in `ctl`, and `event`, one
  blocking file of input lines (`k BYTE` keys, `t X Y 1|0 MS` touch, MS
  the time of the poll that saw it, ms since boot; 2026-12-13); while a
  scene is shown the board sends the keyboard's bytes there instead of to
  the console (`draw_keyin`, `boards/teensy41/devices.ad`). New for the shell:
  `ctl` takes `portrait` / `landscape`; ops `rfill` (rounded), `line`,
  `big` (scaled text), `icon` (alpha masks in flash) and alpha on `fill`;
  `small x y p f "string" #RRGGBB` (2026-12-11), text in the 4 x 6 font
  with a pitch `p` and a first-cell fraction `f` in 1/256 pixel (the
  previews in the cards of the open apps).
- **Starting it.** `flick &` at the console, as before; or as the service
  of **runlevel 5** (2026-12-11, [`services.md`](services.md)): `init 5`
  starts it, `init 3` stops it and the panel shows the console again, and
  **`init default 5`** makes every later boot start it (on the Teensy the
  number is kept on the card, `/sd/etc/runlevel`: it has no flash file
  system yet; `init default 3` for the console again). As a service it is started again if it
  dies or is killed (after 1 s, more if it keeps dying), and the console
  has the panel meanwhile. The default stays 3: the console.
- **`flick`** (a program, `user/progs/flick.ad`) is the window server, in
  rio's position: it owns `/dev/draw`, reads `event`, recognises the
  gestures and composes. Every window is a display list in window
  coordinates, its scene file; flick translates and clips each into the one
  scene it commits.
- **Apps** are display-list producers. On this board, where every process
  costs a block of the arena, the first apps (terminal, system, clock,
  calculator) live in flick's process and write their scene into their
  window's buffer. The next step is the rio trick of the graphics plan
  (section 4.5): flick serves `/srv/flick` (9P) with a directory per window
  (`scene`, `ctl`, `event`) and starts an outside app with its window bound
  at `/dev/draw`, so a program written for `/dev/draw` runs full-screen
  alone and in a window under flick, unchanged. `cat /dev/draw/scene` shows
  the composed screen either way.
- **What shows the time is drawn again once a second** while the screen is
  on (flick's main loop wakes four times a second and at the second
  itself, since 2026-12-15: the time it shows changes within a tick of the
  clock's, 10 ms; before, at its first wake after the second began, up to
  250 ms later, by where the wakes happened to fall, so seconds looked
  uneven): the bar's clock and free memory; the Clock app; the System
  app, its numbers read again; in the open apps, the cards of those two
  when they are open; the notifications' "12 s ago". flick builds the whole
  list again and `/dev/draw` sends what differs, op by op, so the cost is
  the text that changed (section 8). The Clock app's time is an op a
  character for that reason: a second sends one digit's cell, 36 x 78, and
  not the whole time, 288 x 78. (From 2026-12-02 to 2026-12-14 all of this
  but the bar ran only when Music posted a notification, by a mistake of
  indentation: the Clock app's time stood still. Fixed and in the kit test
  2026-12-14, emulator only.)

## 5. The terminal

The terminal window starts `/bin/hamsh` as a child process: two pipes,
bound at the child's `/fd/0` and `/fd/1` (`/fd/2` a duplicate of 1), the
way the shell itself builds a pipeline (`sys_pipechan`, `sys_fdbind`,
`rfork` + `exec`). Keys go down the first pipe as the console would send
them (Fn + letter = Ctrl + letter); what hamsh writes comes back up the
second and is fed through a VT subset (CR, LF, BS, TAB, cursor movement
`ESC [ A B C D H`, erase `J K`, colours `m`) into a 53 x 35 cell grid, which
becomes `fill` (background runs) and `glyphs` (text runs) ops. Closing the
terminal (swipe down) closes the pipes and posts `kill` to the hamsh
process; what that shell was running, its child processes, get the note
`hangup` first and end with it (since 2026-12-24: until then a program that
ran when its terminal was closed ran on with no parent and no window).
**Ctrl-C** (Fn+C on the CardKB, ctrl and c on the on-screen keyboard) posts
the note `interrupt` to the programs the terminal's shell runs (its
children in `/proc/tasks`), as the console does for its own foreground job
and `cpu` for a session's, and sends the byte, at which the shell clears
its line (since 2026-12-24; emulator only, `kitphone2`). The shell itself
gets the note when it has a handler for it, that is while its own language
runs (a loop typed at the prompt, a script): flick writes `interrupt` to
its `/proc/PID/ctl`, a word that does nothing to a process without a note
handler, as the shell at its prompt is; the loop ends with
KeyboardInterrupt, as at the console. For the key to arrive at all the
CardKB's polling thread runs above the programs now (priority 3, as the
touch panel's; it had 5, below them, and while a program computed no key
was read: the loop could not be stopped from the keyboard, nor F1 take
the user home). The shell is started with
`HAMSH_BG=1`: it is not the console's shell and leaves the console's
foreground group alone (until 2026-12-24 it took the group whenever it ran
something, and Ctrl-C typed at the serial console ended the terminal's
job).
The shell is started with `COLUMNS=53` in its environment: its
line editor then wraps a line that is longer than the terminal is wide
itself, in rows of 52 characters, and repaints all its rows in place
(2026-12-11; until then a line that had reached the right edge was painted
again on a new row for every key). The second shell costs its data and stack only: programs run in
place from flash on the Teensy (the serial shell's block is 160 KB at the
prompt, `tests/imxrt/t41mem.sh`).

**Many colours.** A row is one op for every run of one colour, and
`/dev/draw` takes 256 ops and 8 KB for the whole screen (section 2): 34
rows of 26 runs are 884. Until 2026-12-15 such a list was cut where it was
full: the rows from the eleventh on were not drawn and neither was the
on-screen keyboard, whose ops come after the terminal's (seen in the
emulator, not reported from the board). Now the terminal counts what its
rows want before it draws (`term_draw`, `tm_budget`: 190 ops, 125 with the
keyboard up, 60 in a card) and, when that is too much, draws the rows with
the most runs plain, one op each in the terminal's own colour: those with
more than 16 runs, then 8, 4, 2, 1, until it fits. Every row stays
readable; the busiest lose their colours while they are on the screen. A
coloured `ls` (a few runs a row) is not touched.

**Several terminals** (David, 2026-12-12): the Terminal's tile starts a new
one each time, up to six (three until 2026-12-14), each with its own hamsh,
grid, card and title ("Terminal", "Terminal 2" ... "Terminal 6": the number
stays while it is open; a closed one's number is taken again by the next).
A seventh is refused with the notification "6 terminals are open: close one
first". A program sent to the terminal (Files, `plumb -p run`) goes to the
one in front, or starts one.

What sets the cap. It was the kernel heap: each terminal cost 15 KB of it
(its shell's 6 KB kernel stack, the two pipes' rings, the process), and on
the Teensy that heap is what is left of DTCM. Since 2026-12-14 the rings
are in the kernel heap's pool in PSRAM (handbook 5.3b) and a terminal
costs 7 KB on-chip: in the kit emulator six terminals leave 57 KB of it
free (three left 52 before; the session's rule is 40 KB at its fullest
point). And it
was flick's descriptors: each terminal kept one of the sixteen (its
output's pipe) beside the eleven flick holds for good, and Files' copy
needs two. Now a terminal keeps none: its output's pipe is opened for each
poll and its keys' pipe for each write, through `/fd` names of its own (a
descriptor opened through an `/fd` name goes through the name, so two
terminals cannot share one). Those names are the cap now: a process has
sixteen, flick's terminals take two each of the twelve above the standard
ones (`/fd/10` and `/fd/11` for the first, down to `/fd/4`, then
`/fd/12` to `/fd/15`), so six. Of the kernel's tables six terminals take
12 of 32 pipes (16 until 2026-12-14) and 6 of 32 thread slots. Each
shell's own 192 KB block goes to the on-chip program memory and, when that
is full, to the PSRAM. On a board without PSRAM a terminal costs 15 KB of
the on-chip heap as before and the terminal that does not fit is refused
("Terminal: hamsh could not be started").

## 6. The on-screen keyboard

Status (2026-12-02): emulator-tested (`kitsys`, 27 checks of its own). The
handheld may have no CardKB, so the terminal has to be usable by touch alone.
`lib/flick/osk.ad` is a phone-style keyboard docked at the bottom, portrait
like everything else: 320 x 198 from y 282, five rows of keys 34 pixels tall.

![the keyboard](img/flick-keyboard.png) ![a key held](img/flick-keyboard-press.png) ![shift](img/flick-keyboard-shift.png)
![the 123 layer](img/flick-keyboard-123.png) ![the #+= layer](img/flick-keyboard-sym2.png) ![after the session](img/flick-keyboard-sym.png)

(From the emulator: the keyboard; `e` held, its balloon; shift; the `123`
layer; the `#+=` layer; the commands the test typed; also
[hidden](img/flick-keyboard-hidden.png).)

```
 esc  tab  ctrl   <-   v    ^   ->   hide       row 0: 8 keys of 40
  q  w  e  r  t  y  u  i  o  p                  row 1: 10 of 32
    a  s  d  f  g  h  j  k  l                   row 2: 9 of 32
 shift  z  x  c  v  b  n  m  bksp               row 3
 123  -     space      .  /  enter              row 4
```

- **Layers.** Rows 1..3 are 26 character keys; three layers give them
  their characters: letters; `123` (`1234567890`, `| > < & ; $ ~ " '`,
  `( ) * ? ! = _`); `#+=` (`[ ] { } # @ % ^ + \`, `` ` , : < > | & ; $ ``,
  `( ) ' " ~ ! ?`). `-`, `.`, `/` and space are on row 4 in every layer.
  Every printable character a shell needs is there (the test types
  `echo '|><&;$~/\-_="`*?[]{}()#!@%^+'` and `echo "it's"`). The `123` key
  switches letters / symbols (it then reads `abc`); in the symbol layers
  shift's place switches `123` / `#+=`.
- **Modifiers.** Shift is one-shot (the next letter is a capital, the
  labels show capitals); shift twice within 0.4 s is caps lock (the key lit
  solid). Ctrl is one-shot: the next key goes as Ctrl + that key (a letter
  1..26, `@[\]^_` likewise, `?` 127).
- **Bytes.** A key types what the CardKB driver (`drivers/input/cardkb.ad`)
  makes for the same key: Enter 13, backspace 8, Esc 27, Tab 9, the arrows
  `ESC [ D B A C`, Ctrl + a letter 1..26. They go into flick's key handling
  where the keyboard's bytes from `/dev/draw/event` do (`key_byte`), so the
  terminal (and any app) cannot tell the two keyboards apart; an Esc waits
  for the 40 ms idle like a CardKB Esc.
- **When.** It is up while an app that takes text is in front: the
  terminal, the editor, Files while a name is typed (section 6d). Its own `hide` key
  (chevron) or the keyboard key in the status bar hides it; the status bar
  key brings it back (lit while it is up). A short swipe up from the
  bottom edge brings it up too, and a swipe down that starts on it hides
  it, as in Flick. A key typed on a real keyboard
  while it is up hides it: a CardKB is there. While it is up the terminal
  has 20 rows (it ends at y 282); going to 20 rows scrolls lines above the
  cursor out of the grid if the cursor was lower (there is no scrollback),
  going back to 35 adds blank rows.
- **Touch.** A finger down on a key shows it pressed (a lighter key and,
  for a character, a balloon above it with the character twice as large);
  the key is typed when the finger lifts without having moved more than the
  tap distance; moving away cancels it. The gaps belong to the nearest key.
  Edge swipes still work over the keyboard (a full swipe from the bottom edge
  goes home, from the side edges to the areas); a tap at an edge (`q`,
  `esc`, `123`) is still a tap.
- **Damage only.** The keyboard is always the same number of display-list
  ops (one background, two a key, two for the balloon, which are empty
  fills while nothing is pressed) in the same order, so `/dev/draw` diffs it
  pair by pair (section 3) and a keypress damages only the key and its
  balloon: 3,440 pixels, **3.7 ms** of SPI at 15 MHz, for the press, about
  the same for the release with the echoed character. Shift or a layer
  change redraws only the labels (they merge into a strip a row): about
  16,600 pixels, 18 ms. The keys' shapes are the same in every layer, so
  they are never redrawn. With the keyboard and a full terminal the scene is
  about 100 ops of the 256 `/dev/draw` takes.
- **Cost.** flick grows by 4.5 KB of code (run in place from flash) and
  0.4 KB of data; nine 16-pixel icons (Lucide: arrows, delete,
  corner-down-left, arrow-big-up, chevron-down, keyboard) are 1.2 KB of
  flash in the kernel. The arena block is unchanged (24 KB), so is the
  kernel heap.

Not done: key repeat (holding backspace types one), long-press accents,
landscape (by design: never), a `"` in the terminal's text still shows as
`'` (the scene grammar has no escape for `"`; on its key it is drawn as two
ticks).

## 6b. The Music app

Status (2026-12-02): emulator-tested (`kitsys`, 16 checks of its own);
never heard. A fifth tile, **Music** (violet, Lucide's `music`), opens
`lib/flick/music.ad`: the WAV and MP3 files of `/sd/music` and `/music`,
sorted, played by `/bin/play` as a child process on `/dev/audio`
([`audio.md`](audio.md)).

![the list](img/flick-music.png) ![playing](img/flick-music-playing.png) ![at home](img/flick-music-home.png)
![now playing in the notifications](img/flick-music-notification.png) ![paused](img/flick-music-paused.png) ![next](img/flick-music-next.png)

(From the emulator: the list; "A long tone" playing; home with the music
icon in the bar; the notifications with the now-playing card; paused from
the card; the next file.)

```
 ┌──────────────────────────────┐
 │ ┌────┐  A long tone          │  now playing: name (twice the font),
 │ │ ♪  │  Playing              │  state, time / length, a progress bar
 │ └────┘  0:02 / 0:08          │
 │ ━━━━━━━━━━──────────────────  │
 │ 7 files                      │
 │            ( ▶ )     (⏭)     │  play/pause, next
 │ [-]   🔈 ━━━━━━──────   [+]   │  volume (/dev/audioctl's vol)
 │ ─────────────────────────────│
 │ ♪ A long tone                │  the files; tap one to play it; the one
 │   Ab tone                    │  playing is blue, with a note
 │   adpcm ...                  │
 └──────────────────────────────┘
```

- **Playback is not the window's.** The samples come from the play process
  and leave by DMA, so they go on at home, in another app, in the
  notifications, and with the screen dark (the screen is not involved; the
  panel-sleep work that turns it off is elsewhere and was not tried
  together with this). A music note in the status bar (blue while playing,
  grey while paused) says something plays.
- **Notifications.** While Music plays or is paused a now-playing card sits
  above the notifications with play/pause and next; "Now playing: NAME"
  is posted at each file, "Music: cannot play NAME" for a file play
  refuses (it is skipped).
- **A notification from another program**: a line sent to the plumber's
  `notify` port (`echo notify Backup done > /mnt/plumb/send`) is posted
  with a short chime (two notes, `md_chime` in `lib/flick/media.ad`),
  which `/dev/audio` mixes over Music or a book (2026-12-13, emulator
  only; [`audio.md`](audio.md), A.11). flick's own notifications are
  silent. None is lost when several come at once (2026-12-16, emulator
  only): the port is a queue of eight, flick takes every waiting line in
  one turn of its loop with one chime, and the chime does not wait for
  the sound output (`rate 44100 mix`). Before, two notifications within
  about 0.3 s while Music was paused lost the second.
- **The end of a file**: when play has fed the whole file (it exits) and
  its stream has played out (its line in `/dev/audioctl` gone or nothing
  queued: a notification's sound playing at that moment does not hold the
  next file back), the next file starts; after the last
  it stops. Closing Music (swipe down from the top, F4) stops the sound and
  flushes the ring.
- **Keys** in the app: up/down choose a file, Enter plays it, space pauses
  or resumes, `n` or the right arrow the next file, `+` / `-` the volume.
- **Names**: long FAT names are listed as they are ("A long tone.wav"), and
  8.3 names stored with Windows' lower-case flags as lower case
  (`fs/fat.ad`'s listing learnt both for this; before, `ls /sd` showed
  `ALONGT~1.WAV`).
- **Cost**: flick grows by 7.8 KB of code (run in place from flash) and
  1.7 KB of data; the new icons (7 at 32 pixels, 5 at 16) add 3.9 KB to the
  kernel's flash. No kernel heap.

- **MP3** (2026-12-02): `.mp3` files are listed and played like WAVs, their
  length from the Xing header or the bitrate.
- **Sharing the sound with Audiobooks** (6c): starting a book pauses Music
  where it is (its play process ends; the play button starts one there,
  `play -t`), and starting Music pauses the book. The now-playing card is
  the one of whichever has the sound.
- **flick ending** (F10) stops Music (before, its play process went on
  with nobody to stop it).

- **The list** (2026-12-15): rows of 40 pixels (32 before), four in the
  box; it scrolls under the finger and runs on when flung (section 1a);
  the row under the finger is lit. Until then it showed five files and
  only the keys reached the others. A name longer than its place ends in
  "..." (in the head at 16 characters, in the list at 42).

- **Every sound file** of the folders is in the list, however many (since
  2026-12-16, emulator only; it listed 16 and left a seventeenth out
  without a word). The list is in order of the names (case ignored; names
  alike in their first 64 bytes: in the folder's own order). flick does
  not hold it: it holds a window of eight entries around the rows shown
  (each the first 64 bytes of the name, the folder and the place in the
  folder's listing: 536 bytes), and reads the folders again for the
  entries after or before one it has when the rows shown leave the window
  (every fourth or fifth row scrolled; a jump of n rows takes n/8 such
  readings). The file that plays is kept beside the window, the one after
  it is found by one reading when it ends, and a file's whole name (255
  bytes at most) is read from the folder when it is played. The memory is
  what sixteen paths took: flick's block is the same 80 KB. A file plumbed
  or tapped in Files makes its folder the list (any folder, a path of 255
  bytes). Tested with 20 files in `/sd/music` and a folder of 40 played
  through (`tests/imxrt/kitlists.sh`).

Not done: a previous button, seeking, shuffle, folders below `/sd/music`.

## 6c. The Audiobooks app

Status (2026-12-02): emulator-tested (`kitsys`, 37 checks of its own; the
MP3 decoding, `-t` and `-s` under it in `audio_check.py`); never heard. A sixth tile,
**Audiobooks** (teal, Lucide's `book-headphones`), opens
`lib/flick/books.ad`: the books in `/sd/books`, played by `/bin/play`
([`audio.md`](audio.md), A.5, A.10).

![the library](img/flick-books.png) ![a book](img/flick-books-player.png) ![playing](img/flick-books-playing.png)
![the chapters](img/flick-books-chapters.png) ![the sleep timer](img/flick-books-sleep.png) ![now playing](img/flick-books-notification.png)
![after a restart](img/flick-books-relaunch.png) ![taken up again](img/flick-books-resume.png)

(From the emulator: the library; a folder book opened; playing; the
chapter list in natural order; the sleep timer counting down; the book's
now-playing card; the library after flick was killed and started again,
with the place; the book opened there.)

```
 ┌──────────────────────────────┐
 │ (<)  Short Stories           │  back to the library; the book,
 │      Chapter 2 of 3  Playing │  the chapter, the state
 │          ┌──────┐            │
 │          │  🎧  │            │
 │          └──────┘            │
 │           2 Middle           │  the chapter's title
 │ ━━━━━━━━━━──────────────────  │  its time and what is left
 │ 0:17                   -0:23 │
 │ (|<) (↺)  ( ▶ )  (↻) (>|)    │  previous chapter, -30 s, play/pause,
 │     -30s          +30s       │  +30 s, next chapter
 │ [-10s] [☾ Sleep: off] [+10s] │  the small skip, the sleep timer
 │ [≡ Chapters]   [⏲ 1.0x]      │  the chapter list, the speed
 │ (-)  🔈 ━━━━━━━──────   (+)   │  the volume
 └──────────────────────────────┘
```

- **A book** is a folder of MP3 or WAV files, its chapters, in natural
  order ("2 Two" before "10 Ten", case ignored), or one file. One file
  with ID3 chapter frames (CHAP, which ffmpeg and audiobook tools write)
  has those chapters (their titles, their start times). **Any number** of
  books, files and chapter marks (since 2026-12-17, emulator only): the
  library, a book's files and a file's marks are each held as a window of
  their order, as Music's list is (section 6b): 12 books, 16 chapters at a
  time, each the first 63 bytes of its name (with a hash of the whole name
  and its length, what tells two apart and finds the whole name again in
  the folder when it is wanted) or a mark's start and title; when the
  rows shown leave the window the folder is read again (or the ID3 tag's
  CHAP frames, read one at a time: `lib/mp3/probe.ad` `mp3_chaps_next`)
  for the entries after or before one the window has. Which folders of
  `/sd/books` are books (a sound file in them) is learnt once when the app
  opens; the ones that are not are kept as 16 hashes (a library with more
  such folders looks into them at every reading). Opening a folder book
  reads its listing once and probes every file for its length (the
  book's); a file's length is probed again when it comes into the window.
  The chapter that plays has its start, length and title kept beside the
  window, so the list may be scrolled anywhere while a book plays. A skip
  across files walks their lengths from the one that plays (-10 s in a
  folder of 0.05 s files crosses 199 of them). In the Teensy kit's
  emulator, in guest time (measured 2026-12-17; the board is slower):
  opening the book of 500 files 55 ms (465 ms until the card's FAT code
  looked for a name from the one found last: each file's probe walked the
  folder from its start), a reading of its files while the list scrolls
  4 ms (15), of the library of 300 books 2 ms (4), opening the app 4 to
  9 ms. In order: natural order of
  the first 63 bytes of the names, then by length (names alike that far:
  as the hash falls); marks by their start, then their place in the tag.
  A book or a file whose path would be longer than 255 bytes cannot be
  opened, is not listed, and a notification says so ("Audiobooks: 2 names
  too long, not listed"). From 2026-12-16 to 2026-12-17 12 books, 48 files
  and 32 marks were kept, the names whole in 1000 and 3256 bytes, and a
  notification said how many more there were; until 2026-12-16 a book
  whose name had 40 bytes or more and a file whose name had 48 or more
  were left out without a word, as were a thirteenth book, a forty-ninth
  file, a thirty-third chapter mark, whatever a folder's listing had after
  its first 2 KB (1 KB for the library), and in the resume file the places
  after its first 1900 bytes. flick's data is 2.1 KB smaller than with
  the tables. The library lists each with its place ("Chapter 3 of 3 at
  0:15, 2:00 in all") or "Not started"; tap one to open it.
- **The place** (chapter and time) of every book is kept on the card in
  `/sd/books/RESUME0.TXT` and `RESUME1.TXT`, written in turn, each with a
  sequence number and a checksum: a write cut by a power loss leaves the
  other one, a little older. A book has a line there once it has been
  opened (before 2026-12-17 every book had one, "Not started" too); a save
  writes the open book's line and copies every other book's line from the
  newer file, a line at a time, so the number of books does not matter
  (the line of a book taken off the card stays). The library's rows read
  their places from the newer file when they come into the window. It is written at every pause, skip, chapter
  change, speed change, at the end of a book and **every 10 s while it
  plays**, so a power cut loses at most 10 s. Opening a book takes up its
  place; play goes on from there (`play -t`, to the sample).
- **Controls**: play/pause; -30 s and +30 s, -10 s and +10 s (the small
  skip: `small N` in the resume file sets it, 5 to 60 s), across chapter
  and file boundaries (the book is one timeline); previous chapter (its
  start, or the one before within 3 s of it) and next; the chapter list
  (tap one, or Enter, to play it from its start; play on a book less than
  0.5 s from its end starts it again from the beginning, but a chapter
  chosen in the list plays even then: its tail, and the book ends as
  usual. Until 2026-12-17, emulator only, a last chapter that short,
  chosen in the list, started the book again); the volume. Keys: space, left/right (30 s), `,`
  and `.` (the small skip), `[` and `]` (chapters), `s` sleep, `c` the
  list, `x` speed, `+`/`-`, Esc back.
- **The sleep timer**: off, 15, 30, 45, 60 minutes, end of chapter (tap to
  go round). The last 10 s fade out (the volume stepped down each second),
  then it pauses, puts the volume back and posts "Audiobooks: sleep timer,
  paused". At the end of a chapter that ends a file it stops when the file
  has played out, and the place is the next chapter's start. `flick -m MS`
  makes the timer's minute MS milliseconds (the test uses 0.4 s).
- **Speed** 0.8, 1.0, 1.2, 1.5, 1.75, 2.0 (tap to go round): `play -s`,
  WSOLA, the pitch kept ([`audio.md`](audio.md), A.5). Changing it while
  playing starts again at the place. The place then moves by the frames
  played times the speed (WSOLA takes its input at that pace, give or take
  8 ms). The test checks the frame count and the pitch of a tone at 1.5x,
  not how speech sounds: that is for the ear.
- **While away**: the sound goes on at home, in other apps and with the
  screen off. flick now calls the sound apps once a second whatever the
  screen does (before, Music's next file started only with the screen on):
  the next chapter starts, the place is saved, the timer runs. A
  now-playing card in the notifications (the book and chapter, -30 s,
  play/pause, +30 s) and the bar's icon (a book while the book has the
  sound).
- **Music and books** share the sound through `lib/flick/media.ad`:
  `md_claim` before a play process starts; the one that had the sound
  pauses at its place (the device would mix them, but nobody wants both).
  The place is the play process's start plus its own stream's frames
  played (its line in `/dev/audioctl`), so a notification's sound mixed in
  does not move it.
- **Seeking**: through the MP3's frame index (`lib/mp3/seek.ad`), written
  beside it on the first seek into a file (`/sd/books/XXXXXXXX.idx`). A
  seek in a chapter of 40 s costs 7 M instructions, 11 M the first time.
- **Closing** the app (swipe down, F4) stops the sound and keeps the place;
  F10 (flick ending) the same. A flick killed from outside leaves its play
  process running (paused or playing on); the test ends it as a power cut
  would.
- **Cost**: flick's code grows by about 14 KB (lib/flick/books.ad and
  media.ad, the MP3 probe), its data to 31 KB (the lists, a 2 KB listing
  buffer, the probe's 5.4 KB); its arena block is 40 KB. 11 new icons (3
  at 32 or 24 pixels, 8 at 16) in the kernel's flash.

Tested in `kitsys` (`tests/imxrt/kitsys_session.sh`, the Audiobooks part;
checks in `kitsys_check.py`): the tile and the library (a file and a
folder, "Not started"); opening a folder book; playing (`/dev/audioctl`:
the chapter's file at 8 kHz); +30 s twice, the second across into chapter
2, and the place in the resume file; -10 s; the chapter list in natural
order, the chapter playing marked, a tap playing chapter 3; the sleep
timer counting down, then paused with the volume back and the
notification; Music started while the book plays (Music has the sound),
the book paused by it, play again (the book has it back); the now-playing
card and pause from it; the place written; flick killed (and its play) and
started again: the library shows the place, the book opens at it to the
second, play goes on from there; closing stops the sound; with the screen
off (flick -o 2) chapter 1 runs out and chapter 2 starts by itself.

Not done: bookmarks, more than one place per book, sorting the library by
last played, a book's cover art (ID3 APIC), M4B/AAC files, chapters of
files in subfolders. (The library and the chapter list scroll under the
finger since 2026-12-15: section 1a.)

## 6d. Files and the editor

Status (2026-12-02): emulator-tested (`kitsys`, the checks of
`tests/imxrt/kitsys_files_check.py`, driven by touch and the on-screen
keyboard only: `tests/imxrt/kitsys_files.sh`); never run on the kit. Two
more tiles: **Files** (sky blue, Lucide's `folder`) and **Editor** (green,
`file-pen-line`), `lib/flick/files.ad` and `lib/flick/edit.ad`.

![Files at /](img/flick-files.png) ![a long press: the menu](img/flick-files-menu.png) ![a name typed](img/flick-files-name.png)
![delete asks first](img/flick-files-confirm.png) ![/bin](img/flick-files-bin.png) ![/sd/music](img/flick-files-music.png)

(From the emulator: Files at `/`; the menu of a long press on a file;
New folder, the name typed on the keyboard; Delete asks; `/bin`, read-only;
the card's music folder.)

![the editor](img/flick-editor.png) ![a word selected](img/flick-editor-select.png) ![find, line numbers](img/flick-editor-find.png)
![closing with unsaved changes](img/flick-editor-ask.png) ![a ctl file](img/flick-editor-ctl.png) ![opened from the terminal](img/flick-editor-term.png)
![a longer text, scrolled](img/flick-editor-scroll.png)

(The editor: text typed, the unsaved-changes marker; a long press selects a
word, the toolbar turns to Copy Cut Paste All Done; the find bar and line
numbers; swiping it closed with unsaved changes; `/dev/power/ctl`;
`edit FILE` typed in the terminal; a longer text dragged, wrapped at words.)

**Files** shows the namespace as flick's process sees it, from `/` (the
boot namespace's `/bin`, `/dev`, `/fd`, `/proc`, `/sd`, `/srv`, `/tmp`, and
`/n/flash` where there is one), one folder at a time. Names that start
with a dot (`~/.hamsh_history`) are not shown, as `ls` leaves them out
without `-a` (since 2026-12-12); there is no switch to show them:

```
 ┌──────────────────────────────┐
 │ (<)  /sd/music           (⋮) │  back (up a folder), the path, the menu button
 │      10 items                │  the number of entries, or the last message
 │ ──────────────────────────── │
 │ [♫]  A long tone.wav         │  an entry, 40 pixels: an icon by type
 │      172 KB                  │  (folder, text, audio, program, device),
 │ [♫]  Ab tone.wav             │  the name, the size and the date where the
 │      187 KB  2026-12-02 14:05│  file system keeps one (tmpfs, flash; FAT
 │ [≡]  note.md                 │  here does not), "read-only" for a file
 │      23 B                    │  without write permission
 └──────────────────────────────┘
```

- **Types** come from the stat record: a folder (`DMDIR`); a device
  (`DMDEVICE`: `/dev`, `/fd`; and `/srv`'s entries); audio (`.wav`,
  `.mp3`); a program (an execute bit: `/bin`); else text.
- **Touch.** Drag scrolls by the pixel, a fling goes on and slows down; a
  tap opens: a folder in place, a text file or a device's `ctl` file in the
  editor, a sound file in Music (the list becomes that folder's sound files,
  `mu_open` in `lib/flick/music.ad`), a program in the terminal (its path is
  typed at the terminal's shell, which is started if need be). Other device
  files are not opened ("use the terminal"): their reads wait for input
  (a key, a pin, a pipe) and flick must never wait. A long press gives the
  entry's menu (Open, Rename, Delete, Copy, Cut, then the folder's New
  folder, New file and, with something copied, Paste here); the menu
  button gives the folder's part. Delete asks first. A name is typed in a
  small dialog, the keyboard coming up for it. New file opens the new file
  in the editor.
- **Copy and paste.** Copy or Cut puts the file's path into the clipboard,
  marked as a file; Paste here copies it into the folder shown (or moves
  it: a rename where the file system has one, else a copy and a remove).
  A folder can be moved but not copied. The clipboard is the editor's too:
  Paste in the editor types the path.
- **Refusals.** A folder without write permission (`/`, `/bin`, `/dev`,
  `/proc`, the boot namespace's servers) refuses a change before it is
  tried ("/bin is read-only"); otherwise the kernel's error string is shown
  in red ("cannot make the folder: read-only file system" on the card: the
  FAT driver makes no folders; it has no rename either, so a rename there
  is a copy and a remove).
- **Keys**: up/down choose, Enter or right opens, backspace or left goes
  up, `m` the menu.
- **Any number of entries** (since 2026-12-17, emulator only): Files
  holds a window of 24 entries of the folder in the order shown, each the
  first 63 bytes of the name with a hash of the whole name and its length,
  its type, size and date, and reads the folder again when the rows shown
  leave it (as Music does, section 6b). Folders come first: which names
  are folders is learnt from one stat of each when the folder is listed
  (as `ls -l` does) and kept as 128 hashes (a folder with more folders
  stats again at every reading). A name of 63 bytes or more is read whole
  from the folder again when it is opened, renamed, deleted or copied.
  Files' tables in flick's heap are 3232 bytes (2688 before; flick's block
  with Files open is still 96 KB). Tested with 504 entries
  (`tests/imxrt/kitlists.sh`). How long it takes, in the Teensy kit's
  emulator, in guest time (a nanosecond an instruction: the Teensy's
  600 MHz core takes longer, and a real card's sector reads more again;
  measured 2026-12-17 with timing lines in a build of flick made for it):
  opening the card's folder of 504 entries 19 ms (158 ms until the card's
  FAT code looked for a name from the one found last, `fs/fat.ad`: each
  of the 504 stats walked the folder from its start); a reading of the
  folder while scrolling 5 ms on the average, 10 at most (9 and 10). From 2026-12-16 to 2026-12-17 the listing
  held 64 entries and 1216 bytes of names and said how many more there
  were ("and 440 more"); before, the rest was left out without a word. A name is whole (255 bytes; 63 were kept until
  2026-12-16 and a longer name was shown cut, a name no file has); a path
  is 127 bytes at most, and a folder or a file beyond that is refused with
  "path too long" (delete, rename and copy said nothing then). The editor
  refuses a path of more than 127 bytes too (it cut it, and Save wrote a
  file of the cut name).
- Since 2026-12-15: a name longer than the row ends in "..." (44
  characters); the date is the system zone's time, as the bar's clock and
  `ls -l` show it (it was UTC: 20:30 beside the bar's 14:30); back is a
  round button with a chevron, as in Audiobooks and Messages (section 1a),
  and the menu button shows that it is pressed.

**The editor** edits one file at a time. Its toolbar, 40 pixels tall,
holds the file's name (yellow, with a `*`, while there are unsaved
changes), under it the text's size in bytes (a message for a few moments
after an action), and five buttons of 38 x 32 pixels: Paste, Sel (a
selection begins at the cursor, for the arrow keys), Find, `#` (line
numbers), Save; while text is selected Copy, Cut, Paste, All, Done. (Until
2026-12-16 the toolbar was 28 pixels and its buttons 32 x 22, 34 x 28 to
the touch: small for a finger. The taller one costs a row of text: 32 rows
without the keyboard and 17 with it, from 33 and 18. Emulator only.) The buttons are at
x 124 + 39 i, a pixel apart, and a touch anywhere in the toolbar right of
x 122 is the nearest one's. The find bar's rows are 28 pixels as before.

- **Text**: the terminal's 6 x 13 font, wrapped at a word (52 columns, 47
  with line numbers), tabs to the next multiple of 4, a CR before LF not
  shown. A **gap buffer** in flick's heap (below), at most **16 KB** of
  text (`ED_MAX`; what flick's 64 KB block leaves): a larger file opens
  read-only with its first 16 KB and says so ("first 16 of 43 KB", the
  title then "(ro)"); typing past the limit says "full". Files without write permission (`/bin`, `/proc`) open
  read-only.
- **Touch**: a tap places the cursor; drag scrolls by whole rows, a fling
  goes on and slows; a long press selects the word under the finger and,
  moving on before lifting, the selection follows the finger; while text is
  selected a tap moves its end. That works on a 3.5-inch screen without
  handles. The side and bottom edges stay edge swipes once the finger
  travels; a finger held still there is the editor's (text starts at the
  left edge).
- **Keys**: the arrows (they extend a selection), Home, End, Enter, Tab,
  backspace; Esc ends a selection or the find bar; Ctrl+S save, Ctrl+F
  find, Ctrl+A all, Ctrl+C / X / V, Ctrl+L line numbers. The on-screen
  keyboard is up as for the terminal (a short swipe up brings it, a swipe
  down on it hides it).
- **Find and replace**: the find bar's field takes the typing; Enter or
  Next selects the next match (ignoring case, wrapping round); Repl opens a
  second field: Repl replaces the match and finds the next, All replaces
  every one.
- **The toolbar's text** (2026-12-15; two lines since 2026-12-16): the
  name has 19 characters left of the buttons and ends in "..." when it is
  longer (" (ro)" still shows; the name used to be copied whole into a
  buffer of 64 bytes, which a longer one overran). Under it, in grey, the
  text's size ("6 B": the bytes a save would write, counted as you type;
  one more op that differs at each key: a key's press and lift together
  sent 7,700 to 7,900 pixels where they sent 7,300 to 7,400 before).
  A message of up to 19 characters takes the size's place (the name
  stays); a longer one ("unsaved changes: save or close first", an error
  with the kernel's string) is shown whole in a strip over the window's
  last row for as long as it shows.
- **Saving**: Save (or Ctrl+S) writes the whole text (create and truncate;
  a device's `ctl` file is written without being created, so editing
  `/dev/power/ctl` and saving sends it a command). A buffer with no name
  (the editor opened from home) asks for a path first. Errors are the
  kernel's string.
- **Closing** it (swipe down from the top, F4, the card's x or a flick up
  in the switcher) with unsaved changes brings it to the front and asks
  Save / Discard / Cancel.
- **From the terminal**: `edit FILE` (`user/progs/edit.ad`) writes
  xterm's operating system command `ESC ] 51;edit;PATH BEL` (the path made
  absolute) to its output and ends; the terminal (`lib/flick/term.ad`) picks
  it out of the stream and flick opens the file in the editor. On the serial
  console it says to use flick's terminal (vi is there).
- **The clipboard** (`lib/flick/fheap.ad`, 2 KB) is shared by the editor,
  Files and the terminal: a long press in the terminal types it at the
  shell (a newline as Enter). Copying out of the terminal is not done.
- **Damage only.** The editor's display list has the same ops in the same
  order for every keystroke: per row of text a selection fill, a line
  number and the text (each an empty fill when there is none), one op for
  the cursor (behind the text) and the toolbar's. `/dev/draw` compares the
  lists op by op, so a key damages the row it changed and the cursor.
  Measured (`kitsys`, `/dev/draw/ctl`'s pixel counter):

  | Step | Pixels | SPI at 15 MHz |
  |--|--|--|
  | a key of the on-screen keyboard pressed in the editor (the key and its balloon) | about 3,440 | 3.7 ms |
  | ... lifted: the key, the balloon gone, the character in its row, the cursor moved | about 4,000 | 4.3 ms |

  (The counter read 4,298 and 4,870 pixels over two commits each; one of
  them was the clock's second in the status bar, 858 pixels.) A character
  typed on the CardKB costs the row and the cursor alone (computed: the
  row's text, at most 52 x 6 x 13 = 4,056 pixels, and two 2 x 13 cursors). Scrolling
  redraws every row (no hardware scrolling yet: section 3).

**Memory.** Files' tables, the editor's text and the clipboard are not in
flick's `.bss` and not in the kernel heap: they live in a heap behind
flick's `.bss` in its own block of the program arena, there only while
used (`lib/flick/fheap.ad`: the block's end moved with `hmicro_brk`). The
board's `GROW_flick` (64 KB) has the kernel place flick where its block
can grow to 64 KB, which is where it lay anyway (between the console
shell's 448 KB and the terminal's shell), so nothing else moves. (96 KB
would hold 32 KB of text, but flick then needs a 128 KB-aligned place, and
the terminal's shell is pushed into the room the console's shell keeps to
grow into: tried, and left.)

| | |
|--|--|
| flick's code | 68.1 to 104.8 KB (run in place from flash) |
| flick's data and .bss | 30.9 to 32.1 KB; its block is still 40 KB at home |
| Files open | the block 40 to 48 KB (its tables and buffers 2.6 KB, the clipboard's 2 KB) |
| the editor open | the block grows with the text in 8 KB steps, to 64 KB at the most (16 KB of text; its row tables and fields, 1 KB, in front of it); back when it closes |
| after both close | 48 KB while the clipboard holds something, else 40 KB |
| since six terminals (2026-12-14) | the grids of five more terminals are flick's static data: the block is 64 KB at home (48 with three, 2026-12-12), 80 with Files or the editor, and `GROW_flick` is 88 KB; all of it in PSRAM where there is some |
| since the phone's polish and the polish pass (both 2026-12-15) | the block is 80 KB at home and 96 KB with Files or the editor (section 6f has the arithmetic) |
| `GROW_flick` 112 KB (2026-12-16) | the largest block flick asks for: the editor's text at its 16 KB, 112 KB (measured in `kitsys_files`, a 43 KB file opened). It is no limit: it is how much room the kernel keeps free behind flick's block when it places it, so that Files' 96 KB and the editor's 112 KB can be grown into; at 88 KB the room beyond 88 was not kept and a program loaded after flick could take it. The same 128 KB alignment as at 88 (section 6f; emulator only) |
| `/bin/edit` | 1.2 KB of flash; a 10 KB block for the moment it runs |
| icons (2 at 32 pixels, 12 at 16) | 2.9 KB of the kernel's flash |
| kernel heap | nothing kept. Reading a folder takes the kernel's listing window (8 KB; the handbook's section 17, "How large a directory may be") for a moment; `fs/hvfs.ad` takes a quarter of that, down to 512 bytes, when the heap has no 8 KB piece (with the terminal open it has a few KB, in pieces), so folders list then too |

Files written to `/tmp` live in the kernel heap: with the terminal open a
few KB there leave no room for a third process (section 8), so the test
writes its files on the card.

The FAT driver learnt two things on the way (`fs/fat.ad`): the volume's
label is no longer listed as a file, and a name typed in small letters
keeps them (Windows NT's case flags, which its listing already read), so a
new `note.txt` does not come back as `NOTE.TXT`.

Not done: undo; copying text out of the terminal; folders copied (moved
only); dates on the card (the FAT driver writes none); a selection by
handles; files over 16 KB edited (only read). (More than 64 entries:
listed since 2026-12-17.)

## 6e. Phone and Messages

Status (2026-12-15): emulator-tested (`make test-teensy`, step `kitphone`,
against an emulated modem); the modem is not here yet, so never used.
Polished on 2026-12-15 (names, lists that move, counts, the call's bar, a
call that waits, airplane mode, UTF-8): the list after the pictures. Two more
tiles, the ninth and tenth: **Phone** (green, Lucide's `phone`) and
**Messages** (pink, `message-square`), `lib/flick/phone.ad` and
`lib/flick/msgs.ad`. The phone itself is `phoned`, a file server
([`phone.md`](phone.md)): the apps read and write its files, as `phone`
and `sms` at the shell do, and without phoned they say "phoned is not
running".

![the keypad](img/flick-phone.png) ![a number](img/flick-phone-number.png) ![a call](img/flick-phone-call.png)
![a call comes in](img/flick-phone-ring.png) ![recent calls](img/flick-phone-recent.png)
![the conversations](img/flick-msgs.png) ![a conversation](img/flick-msgs-thread.png) ![sent](img/flick-msgs-sent.png)

(From the emulator: the keypad; a number typed; the call, answered, Mute
and Speaker on; a call that comes in while the Clock is on the screen; the
recent calls; Messages' conversations, one unread; the conversation, the
keyboard up; a message sent.)

![a call behind the home screen](img/flick-phone-bar.png) ![a second call waits](img/flick-phone-waiting.png) ![a contact calls](img/flick-phone-ring-name.png) ![recent, with a name](img/flick-phone-recent-names.png)
![a name for a number](img/flick-msgs-name.png) ![two rows and their count](img/flick-msgs-long.png) ![accents, and a box](img/flick-msgs-utf8.png) ![ten conversations](img/flick-msgs-list.png)

(2026-12-15: a call is up and the home screen in front: the bar is green
and a tap on it returns, the Messages tile counts what is unread; a second
call while one is up; a contact calls; Recent with a name; a name being
given to a conversation's number; a text of two rows with what it takes;
accents drawn and a box for an emoji; ten conversations, eight on the
screen.)

```
 ┌──────────────────────────────┐     ┌──────────────────────────────┐
 │ T-Mobile                ▂▄▆█ │     │                              │
 │ [  Keypad  ] [  Recent  ]    │     │         +15551234567         │  the number
 │           5550129            │     │             0:42             │  the time (green), or
 │  ( 1 )    ( 2 )    ( 3 )     │     │                              │  "Dialing...", "Ringing..."
 │  ( 4 )    ( 5 )    ( 6 )     │     │   (mic)    (keys)   (spkr)   │
 │  ( 7 )    ( 8 )    ( 9 )     │     │   Mute      Keys   Speaker   │  lit when on
 │  ( * )    ( 0 )    ( # )     │     │                              │
 │  ( + )   (call)    (<x)      │     │           (hang up)          │  red
 └──────────────────────────────┘     └──────────────────────────────┘
```

- **Phone.** The line at the top is `/phone/status`' operator and signal
  (or "No service", "SIM absent", "Modem starting"), read again every
  second. **Keypad**: twelve keys, `+` (first place only), the green
  button dials (`dial N` to `/phone/ctl`; what phoned refuses is shown in
  red under the number: "no service"), backspace. **Recent**: the last
  seven lines of `/phone/log`, the newest first: Outgoing, Incoming (with
  the time it lasted), Missed, Declined; a tap puts the number on the
  keypad. Keys: digits, `*`, `#`, `+`, Backspace, Enter dials.
- **A call** (dialing, the other side ringing, connected) takes the app's
  window whichever view it had: the number, the state or the time since
  it was answered, **Mute** and **Speaker** (`mute on|off`, `speaker
  on|off` to `/phone/ctl`: both are the modem's and the audio path's
  business, [`phone.md`](phone.md) section 7; the buttons show what
  `/phone/call` says), **Keys** (the keypad: a tap is a DTMF tone, `dtmf
  K`), and the red button (`hangup`). A phone in the status bar says that a
  call is up while another app or home is on the screen. Closing the app
  does not end the call (`phone hangup`, or the app again). Keys: Esc or
  `h` hangs up, `m` mute, `s` speaker, digits are tones.
- **A call that comes in** takes the whole screen below the bar from
  whatever is on it, in every app, at home and in the two areas; the
  screen is turned on if it was dimmed or off. "Incoming call", the
  number ("Unknown" when it is withheld), **Decline** (red) and **Answer**
  (green); Enter answers, Esc declines; no gesture leaves it. Answer brings
  the Phone app to the front with the call. It **rings**: four notes
  (1175 and 880 Hz, 70 ms each, `md_ring` in `lib/flick/media.ad`) every
  two seconds into `/dev/audio`, mixed over Music or a book, which play on.
  flick reads `/phone/call` five times a second (one read of a file kept
  open: a 9P round trip to phoned): the screen is up 0.2 s after phoned
  knows of the call, a second with the screen off. A call that was missed
  is a notification ("Missed call: N", posted by phoned).
- **Messages.** The **conversations**: a row a number, the newest first
  (eight), with the last message's beginning and, in red, how many are
  unread; "not sent" for one whose last message failed. **New** asks for a
  number. A **conversation**: its last messages as bubbles, the newest
  lowest: theirs on the left, ours on the right (dimmed while it waits to
  be sent, red when it was not sent); under them the line being written
  and **Send**, above the on-screen keyboard, which comes up. Enter sends.
  Opening a conversation marks its messages read (`seen NUMBER` to
  `/phone/sms/ctl`). The phone in its corner calls the number. A message
  goes out as "to NUMBER, newline, text" written to `/phone/sms/send`;
  phoned queues it in its log and the bubble turns blue when the network
  took it.
- **A message that arrives** is a notification with the chime, as any
  program's (phoned sends it to the plumber's `notify` port), and Messages
  reads the log again.
- **Since 2026-12-15** ([`phone.md`](phone.md) 6, 6a):
  - **Names.** A number that is a line of `/home/phone/contacts` shows its
    name, the number under it: the call, the incoming call, Recent, the
    conversations, a conversation's head. The pencil in a conversation's
    head gives its number a name (or another, or none); **Name** beside a
    number typed on the keypad opens the Contacts app's form with the
    number in it (since 2026-12-24; Messages' name line until then).
  - **Lists move.** Recent (the last 32 calls, seven on the screen), the
    conversations (24, eight on the screen) and a conversation's bubbles
    move; a mark at the right edge says where what is shown is. Until
    2026-12-24 by a flick, when the finger lifted (a row for every 50
    pixels, three messages in a conversation); since then they follow the
    finger, below.
  - **Counts on the tiles**: messages not read, calls missed since Recent
    was last looked at; the Recent tab has the missed count too.
  - **A call behind another screen**: the whole status bar is green,
    `Call  Ada  0:42  - tap to return`, and a tap on it brings the call's
    screen back, which says "The call goes on when this app is closed".
  - **A second call while one is up** takes the screen as a call does:
    "Call waiting", the caller, "in a call with ...", **Decline** and
    **End + answer**.
  - **Airplane**, a button beside the signal in the Phone app.
  - **Writing**: up to three rows of the text are shown, and beside Send
    what it takes: `62/160  1 SMS`, `170/306  2 SMS` (459 characters at
    most).
  - **UTF-8**: accents (Latin-1), dashes, curly quotes, the euro sign are
    drawn; an emoji or any character the font has not is a hollow box, one
    cell wide. A bubble shows up to thirteen rows of 46 characters.
- **Lists follow the finger** (2026-12-24; emulator only). Recent and the
  conversations are lists as Music's is (`lib/flick/scroll.ad`, section
  1a): by the pixel once the finger has moved 14 pixels, flung when let go
  while moving, stopped by a finger put on them, a row lit while it is
  pressed. A conversation's bubbles follow the finger the same way; what
  is different is where they come from. Messages holds the bubbles that
  are on the screen (24 at most, as many as fill it: 4.8 KB of text, as
  the eight it held before; until then a conversation showed its last
  eight messages even where twenty short ones fit) and how far the lowest
  of them is pushed below the box; as the finger moves them, those that
  have left the box at the bottom are let go and older ones are read from
  the log at their places, three newer ones at a time the other way. Its
  ends: the newest message at the bottom, the oldest at the top of the
  box. A message that arrives while older ones are shown leaves them where
  they are; one that is sent shows the conversation's end. A conversation
  drawn in a card of the open apps keeps its place (the card's window is
  taller, and fitted to it a conversation scrolled back went to its newest
  message: found and fixed the same day, `kitphone`). The keys and
  buttons of Phone and Messages are lit while pressed. Tested: `kitphone`
  (a conversation 30 pixels down with the finger still on it, let go at
  rest 66 pixels down, flung to the oldest message; the conversations
  dragged past their end), `kitphone2` (ten recent calls: a row lit, 30
  pixels up under the finger, let go a row up, flung to the end, the last
  row tapped).
- **Contacts** (2026-12-24; emulator only), the eleventh tile (indigo,
  Lucide's `users`), `lib/flick/contacts.ad`: the list of
  `/home/phone/contacts` ([`phone.md`](phone.md) 6a) that the names in the
  other two apps come from.

  ![the Contacts tile](img/flick-home-contacts.png) ![the contacts](img/flick-contacts.png) ![a new contact](img/flick-contacts-new.png) ![a contact](img/flick-contacts-page.png) ![Delete asks](img/flick-contacts-delete.png)

  The **list**: the contacts by name, each with its first letter in a
  disc and its number under the name; it follows the finger (section 1a);
  **New**. A **contact's page**: the name, the number, **Call** (the
  number is dialled and the Phone app comes forward with the call),
  **Message** (its conversation in Messages), **Edit**, and **Delete**,
  which turns red and asks "Really delete": a second tap does it, a tap
  anywhere else does not. The **form** (New, Edit, and the Phone app's
  **Name**): a name and a number, the on-screen keyboard up; a tap on a
  line gives it the keys, Enter goes from the name to the number and from
  the number saves, Tab changes line, Esc and the back button leave
  without saving. The number takes digits, `*`, `#` and a leading `+`.
  What cannot be done is said in red under the lines ("a name, please",
  "the contacts could not be written"). The other apps see a change at
  once: Messages reads its names again, the Phone app at its next look.
  Cost: 6.9 KB of flick's code, 0.6 KB of its data, the icon 0.5 KB of the
  kernel's flash. Tested in `kitphone2`: three contacts in the file shown
  by name; one added through the form, its name and then its number
  changed (one line in the file, the new number), written to and called
  from its page (the modem dials it, the call shows the name), deleted in
  two taps; **Name** on the keypad opens the form with the number.
- **Drafts** (2026-12-24; emulator only). A text left unsent in a
  conversation (back to the list, another conversation, another app, the
  app closed, flick ended with F10) is kept: `/home/phone/drafts`, a line
  `NUMBER TEXT` a conversation, written when the conversation is left and
  only when the text changed. The conversation has it in its line again
  when it is opened, also after flick was started again or the power was
  cut; its row in the list says "Draft:" and the text in place of the
  last message. Sent or rubbed out, the line goes (and the file with its
  last line). The file holds 1 KB; when a draft does not fit, the oldest
  go. Until then the text stayed only while its conversation stayed open
  in flick's memory. Tested in `kitphone2`: "see you" typed, home: the
  file has it; the row says "Draft: see you"; the conversation has it
  again; sent: the modem has it and the file is gone; "later" left there,
  flick killed and started again: the conversation has "later".
- **The ring silenced** (2026-12-24; emulator only). On the screen of a
  call that comes in, a touch beside the two buttons, or any key but
  Enter and Esc, silences its ring: no more notes, "Silenced" where the
  screen said "tap here, or a key, to silence it", and the call rings on:
  Answer and Decline as before, the caller hears nothing of it. A call
  that waits beside a call is silenced the same way. The next call rings
  again. (`lib/flick/ring.ad`, which has the ring's timing since.) Tested
  in `kitphone2`, in what the sound output sent: both notes while it
  rings; a tap at the middle of the screen, then 4.5 s without one (two
  bursts would have come) while `/phone/call` still says ringing; Tab on
  the CardKB silences the next call, Esc then declines it.
- **A ring tone from a file** (2026-12-24; emulator only). The Phone
  app has **settings**, the key with the cog beside its two tabs (which
  are 124 pixels wide for it, 144 before): the ring tone, "The built-in
  notes" or one of the sound files of `/sd/ringtones` (WAV or MP3, the
  first eight); a tap chooses it, the blue mark moves to it and it is
  played once. The choice is one line in `/home/phone/ringtone`, the
  file's path, which any editor can write too (a file anywhere). A call
  then rings with the file: `/bin/play` plays it, again and again with a
  second between, mixed over Music or a book as the notes are, ended when
  the call is answered, declined, silenced or gone. No such file, or one
  `play` gives up on at once: the notes, for that call. The Settings app
  (section 6g) has the same choice.

  ![the Phone app's settings](img/flick-phone-tone.png) ![the ring, and how it is silenced](img/flick-phone-ring-hint.png) ![silenced](img/flick-phone-silenced.png)

  Cost: 3.0 KB of flick's code, 0.7 KB of its data (eight names, the
  path), a `play` process while it rings (10 KB of the kernel heap for
  its stacks, its block in the PSRAM). Tested in `kitphone2`: the
  settings list the notes and the card's two files; "Beep 500.wav"
  chosen: the file names it; a call: the output runs at the file's 22050
  Hz and its 500 Hz tone comes twice in 4 s, none of the notes.
- **A softer sound for a call that waits** (2026-12-24; emulator only).
  A second call beside the call rang as a call does, into the ear of
  whoever was on the call. Now: two notes of 440 Hz, 100 ms each and 100
  ms apart, at less than a third of the ring's level (2500 of 32768
  against 9000), every four seconds (`md_wait` in `lib/flick/media.ad`);
  never the ring tone's file. Tested in `kitphone2`: with a call up and a
  second one waiting, the 440 Hz notes are in what the sound output sent,
  at under 45 % of the ring's measured amplitude, and no note of the ring.
- **Limits.** One waiting
  call. A character outside the font is a box (it is whole in
  `/phone/sms/log` and at the other end).
- **Cost** (2026-12-15): flick's code 141,784 bytes (115,530 before the
  phone, 132,268 with its first two apps), run in place from flash; its
  data and tables 68,956 bytes (53,816 before the phone): the
  conversations (24), eight messages of 600 bytes, 32 calls, the contacts
  file (2 KB), the text being written. The glyphs for Latin-1 and the
  signs: 1.6 KB of the kernel's flash. No kernel heap; one more open file
  while phoned runs (`/phone/call`). On 2026-12-24, with the lists that
  follow the finger, Contacts, drafts, the ring and Settings (and the
  review's six fixes): 183,550 bytes of code (163,026 before), 69,632 of
  data and tables (66,176).

Tested in `kitphone` (`tests/imxrt/kitphone.sh`, 126 checks in
`kitphone_check.py`; the list of 2026-12-15 in [`phone.md`](phone.md) 9): the two tiles; the keypad, a number typed and
corrected, dialled (the emulated modem gets `ATD`); Dialing, Ringing, the
call's time counting; Mute and Speaker lit and in `/phone/call`; the keys
in the call (`AT+VTS`); the red button; Recent and a tap on it; a call
that comes in while the Clock is in front: its screen, a swipe and a tap
beside the buttons leave it there, the ring's two notes in what the sound
output sent, Answer (the Phone app in front with the call), the caller
hanging up; a second call declined; the call log; a message that
arrives: its notification, the conversation with its unread count, the
bubble, the keyboard up, the message read; "on my way" typed on the
on-screen keyboard and sent: the modem received it, the bubble on the
right, the log's flag.

Not done: contacts, scrolling, a second call while one is up, a ring from
a file, the ring silenced by a key, characters outside ASCII on the panel.

**The review of 2026-12-24** (`tests/imxrt/kitphone2.sh`, the same system
driven as an impatient user drives it; emulator only). What a user would
have met:

- **A call that comes in under a finger.** A finger that was down in an
  app or at home when the call's screen came, and lifted where Answer or
  Decline had appeared under it, answered or declined the call. And a
  finger that was down on the call's screen when the caller gave up, and
  then moved, pressed what was under that screen (a tile, a key). Now a
  finger that is down when the call's screen comes or goes is neither
  screen's: what it was doing is let go (a list, a pressed key, a card
  being lifted, an edge swipe) and it does nothing until it has lifted.
- **A message that arrives while its conversation is on the screen** is
  read: it stayed unread, on the Messages tile and in the list, until the
  conversation was left and opened again. A conversation in a card of the
  open apps, or behind a dark screen, does not count as looked at.
- **Fast double taps** (the second round of the same day). The green
  button tapped twice dialled and hung up: the call's screen comes at
  once, with the red button where the green one was. Taps in a dialled
  call's first 0.7 s are not taken. Contacts' Delete tapped twice deleted
  without the question being read: the second tap counts half a second
  after the first at the earliest. A tile tapped twice opens its app once
  (the second tap lands in the app); that was sound.
- **Five sounds ended within a second** would have left a play process
  unreaped (`md_kill` kept four and wrote the fifth over the fourth):
  mended from the source; eight quick taps on a ring tone's row did not
  bring it about in the emulator, before or after.
- **Driven and found sound** (the same round): a call that comes in over
  the editor with unsaved text (declined, the caller giving up, answered
  and ended: the text and its unsaved mark are there each time); with the
  on-screen keyboard up (the call's screen has no keyboard over its
  buttons, and keyboard and text are back after it); while Music plays
  (flick does not pause it: the ring is mixed over it, the mixer turns it
  down to about a tenth while the call is up, and it is back at its level
  when the call has ended: measured in what the sound output sent); with
  the screen dimmed and with it off (it lights, and the first touch on the
  call's screen counts).
- **Fifteen open apps.** With every app and six terminals open (fifteen
  cards) the cards' drawing order was written into room for thirteen: a
  tap on a card then did not open it.


## 6f. The polish pass of 2026-12-15

David, 2026-12-15: "we should polish the hell out of the software as best
we can now". Every app and gesture was gone through in the kit emulator and
its frames looked at; what was wrong or awkward and cheap to put right was
(emulator only: nothing of this was tried on the board):

- **Lists scroll under the finger and can be flung** wherever they are
  longer than their place, with one feel (section 1a): Music's files (the
  list showed five and only the keys reached the rest), the Audiobooks'
  library and chapter list, the notifications; Files and the editor did
  already.
- **What is touched shows it**: the calculator's keys, Music's and
  Audiobooks' buttons and rows, the notifications and their buttons, Files'
  menu button (home's tiles, Files' rows and the keyboard's keys did).
- **Text that does not fit ends in "..."** instead of stopping or running
  out of its box: a notification (now two lines), Music's title and file
  names, the Audiobooks' titles, Files' names, the editor's title. The cut
  is at a character, not inside one (text is UTF-8 since the same day:
  section 6e).
- **Names outside ASCII** (2026-12-17, emulator only;
  `tests/imxrt/kitutf8.sh`, pictures in `build/imxrt/kitutf8/frames`): a
  name an entry keeps only the beginning of (Files 63 bytes, Music 64,
  Audiobooks 63) was shown as its bytes, so half a character at the end
  was a box and, for a name of CJK characters, nothing said it was cut
  (63 bytes are 21 characters, fewer than a row holds): it is cut at a
  whole character now, "..." after it (`sb_name`, `sb_whole` in
  `lib/flick/sb.ad`). The smaller text of the open apps' cards counts
  characters, not bytes. The **terminal** shows Latin-1's letters (it
  showed every character outside ASCII as '?'), dashes, quotes and the
  ellipsis as the ASCII nearest them as before, and a hollow box for the
  rest, one cell a character, two cells (the box and a blank) for an East
  Asian wide one, as a PC's terminal gives it two columns and the shell's
  line editor counts it (2026-12-17) (a cell is a byte: 0xA1..0xFF
  Latin-1, 0x80 the box, `utf8_cell` in `lib/flick/term.ad`). ID3 tags are read into
  UTF-8 from all four of ID3's encodings (they were ASCII, '?' for the
  rest). The **editor** counts a character one column (it counted bytes:
  a row of CJK held 20 characters and broke the 21st in two), and Left,
  Right and Backspace take a whole character (section 6d).
- **The Clock** names the zone its time is in ("CST"; it said "UTC" under
  the zone's time). **Files' dates** are the zone's too.
- **The Calculator**: a number of more than 15 characters is drawn at twice
  the font instead of three times and fits the display (it ran out of it to
  the left); a result that does not fit 64 bits is "error" (it wrapped
  round and showed a wrong number).
- **Seconds are drawn at the second** (section 4).
- **The notifications** under the now-playing card: five fit, the box
  scrolls (the sixth lay under "Clear all"); "Clear all" is not shown when
  there is no note.
- **Home**: the hint clear of the fourth row. **The bar**: its icons clear
  of the number and of the keyboard's key (section 2).
- **The editor**: "Save as" has two buttons (an empty third stood between
  them); Sel's message fits; long messages are shown whole.
- **The terminal** with a screen of many colours (section 5).
- **`/dev/draw` keeps eight damage rectangles** (four before): the ages of
  six notifications cost 3,822 pixels a second instead of 9,996 (section
  8); 64 bytes of the kernel's `.bss`, no code.

Costs on the Teensy (beside the phone's polish of the same day, which this
was rebased on): flick's code 141,784 to 148,130 bytes (6.3 KB more, run
in place from flash), its data and `.bss` 68,956 to 69,292 bytes (336
more: the longer notes, the lists' places); no kernel heap; the kernel 64
bytes of `.bss` for the damage rectangles. **flick's block**: 80 KB at
home, as since the phone's polish; with Files open it is now 96 KB, not
80: the phone's tables had left 36 bytes of the 80 KB beside flick's data,
its 8 KB stack and Files' tables with the clipboard (4,736 bytes), and
these 336 bytes do not fit them. It is in PSRAM, and goes back to 80 KB
when Files closes. `GROW_flick` (88 KB, written for a flick of 64 KB at
home) was not changed: it wants a look now that flick is 80. (Looked at
2026-12-16: raised to 112 KB, the block with the editor full, not lowered:
the table above.)

Tested in `kitpolish` (`tests/imxrt/kitpolish.sh`, a step of `make
test-teensy`; its session `kitpolish_session.sh`, its checks
`kitpolish_check.py`): the home screen's hint; the Clock's zone, and three
seconds each drawn in the 0.3 s around its beginning and none in the 0.6 s
before; a calculator key lit under the finger, 17 digits in the display,
the overflow; Music's list pressed, dragged, at rest, flung to its end, its
last file tapped where it then is, the play button lit; six notifications
under the now-playing card, a long one on two lines, the box dragged, a
note lit and dismissed, a second's cost, "Clear all", a long one with
characters of two bytes; nine books and
twelve chapters scrolled and tapped at the end; Files' long name and date;
the editor's title, messages and "Save as"; a terminal of 34 rows of 26
colour runs with and without the keyboard; six notifications sent with no
time between them while Music is paused, none lost; a sound file with a
name of 75 bytes copied to the card, plumbed and played, then in Music's
list (2026-12-16, emulator only: Music kept a path in 64 bytes until then
and left a file with a longer one out of its list, and read only the first
511 bytes of the folder's listing; the paths lie one after the other in
the same memory now (976 bytes of paths), a name may have 255 bytes,
sixteen files as before, and when the names do not fit a notification
says that not all files are listed; flick's memory is what it was. Later
that day the sixteen went too: section 6b, "Every sound file").

Looked at and left (proposals, with mock pictures, in the handoff of
2026-12-15): every terminal started posts a notification. Two more of them
were built on 2026-12-16 (David's word): the editor's toolbar of 40 pixels
with buttons of 38 x 32 (section 6d), and the bar's signal mark and
battery (section 2). Not tried, for want of a way
in the emulator: the card pulled out while Files or Music is open.

## 6g. Settings

Status (2026-12-24): emulator-tested (`kitphone2`), never on the board. The
twelfth tile (slate, Lucide's `settings`), `lib/flick/settings.ad`: one
page, three things.

![Settings](img/flick-settings.png) ![the slider under the finger](img/flick-settings-drag.png)

- **Brightness.** A slider that follows the finger: the backlight while
  the screen is on, 10 to 100 per cent, written to `/dev/draw/ctl`
  (`backlight N`) as the finger moves, so the screen itself shows the
  setting. A finger that goes down on the slider's band is the app's
  until it lifts (as Files' and the editor's is); the track ends 40 pixels
  from each side, clear of the edge swipes. Left and right on a keyboard
  move it by ten. The dimmed level and the times (section 8a) are not
  settings yet, and the level is not kept over a restart: flick starts at
  what `/dev/draw` has.
- **USB port.** The three tiles [`usb.md`](usb.md) planned: **Files to
  PC** (`mtp`), **USB network** (`net`), **USB disk** (`drive`), lit while
  the port offers the function (`usbmode_has`), a tap turning it on or off
  (`usbmode_toggle`: `usb set ...` underneath; the port leaves the bus for
  about a second and flick waits for it). On a board without a USB device
  port the tiles are dim and the page says "this board has no USB device
  port": that is the only state the kit emulator has, so **a tap that
  changes the port has never run** (section 9).
- **Ring tone.** The Phone app's choice (section 6e): the built-in notes
  and the first three sound files of `/sd/ringtones`, the one chosen
  marked; a tap chooses and plays it once.

Cost: 3.9 KB of flick's code, 0.7 KB of its data. Tested in `kitphone2`:
the page; the slider dragged from the right end to the middle with the
finger still on it (`/dev/draw/ctl` says backlight 55, the knob under the
finger, "55 %") and swiped back (100); the ring tone set back to the notes
there (the file is gone, the mark moves); the USB tiles dim and a tap on
one changing nothing.

## 7. Testing in the emulator

The pictures in this document are frames the kit tests save (what the
emulated panel showed at that step). `tests/imxrt/docimg.sh` copies them
into `docs/img` after `make test-teensy` (or `kitsys.sh` and `kitphone.sh`)
and lists which frame each picture is; until 2026-12-16 they were copied by
hand, and many were older than the toolbar, the status bar and the lists
(made again that day).

`tests/imxrt/kitsys.sh` builds the whole system for QEMU's Cortex-M7 board
with the Teensy's kernel heap and program arena, and the kit's three devices
as models on the board's buses: the ST7796 (fed by the unchanged driver),
the FT6336U and the CardKB (software I2C devices under the unchanged
drivers). Model files under `/dev/model/`:

- `touch`: `tap X Y`, `swipe X0 Y0 X1 Y1 [STEPS [MS]]`, `down X Y`,
  `move X Y`, `up`: a finger on the touch model, read by the real driver's
  20 ms poll. The finger of a tap or a swipe moves by the system's clock,
  as a finger does: where it is is worked out from the time whenever the
  driver reads the chip, so the touch events' times, and a fling's speed,
  are the pace given whatever else has the processor (`swipe 100 240 160
  240 3 15` is 60 px in 45 ms: flick measures 1,000 or 1,500 px a second,
  by where the polls fall in it, and flings two or three cards). Until
  2026-12-14 the writing thread put the finger at each place between
  sleeps; it has flick's priority, and while flick drew each step waited
  up to a time slice (10 ms): the 45 ms swipe took 60 to 70, and for about
  a fifth of the places the 20 ms poll can have in it flick measured 500 px
  a second, one card: the kit test's fast swipe failed that often, on a
  busy host or not (3 of 24 runs). Since 2026-12-17 the gesture's clock
  starts at the driver's first read after the press, so the press is
  always seen where it was: on a busy PC an idle emulated system's clock
  jumps on by the time QEMU was not run, and a swipe from x 2 was first
  seen at x 27, past flick's 24-pixel edge (kitphone, 1 of 2 runs with
  `KITSYS_LATENESS=40:30`);
- `cardkb`: `type TEXT`, `code N`: keys queued in the keyboard model;
- `panel`: `frame NAME` sends the panel's picture over the second UART
  (to a file), and reading it gives the model's counters.

`tests/display/kitframes.py` turns the frames into PNGs and the test checks
regions and pixels of them (and reads text back through the font). Files
and the editor have their part of the session and of the checks in files of
their own (`tests/imxrt/kitsys_files.sh`, `kitsys_files_check.py`);
`KITSYS_SESSION=FILE` runs a part alone (it then checks nothing).

What goes on by itself is photographed twice, 2 s of the guest's time apart
(`twosec` in the session: System and Clock before Music is ever opened;
at the end, with the clock set, so that the bar changes only once a minute,
the notifications and Clock again): the times read from the pixels are 2 s
on, and the two seconds were two commits of no more than the changed text.
(A note's age was drawn again in the meantime only when something else
changed the screen: every second while the bar shows seconds, once a minute
with the clock set.) As the
other timed steps, it is one line and begins at a fixed place in a second
(0.5 s, slept to in the guest by `/dev/ticks`), so the host's load does not
move it against flick's once-a-second drawing.

The emulator is QEMU's Cortex-M7 board (the kit's chip is not modelled;
Renode is used for the Feather only). The panel model takes bytes as fast
as the driver sends them, so times below are computed from what was sent,
not measured.

## 8. Numbers (measured in the emulator, `tests/imxrt/kitsys.sh`)

Memory, with the Teensy's kernel heap (180 KB) and program arena (704 KB):

| | |
|--|--|
| flick | 25 KB of code (run in place from flash), a 24 KB block in the arena (15 KB of data and buffers, an 8 KB stack) |
| `/dev/draw` | 44,032 bytes from the first use on: of the PSRAM's data heap since 2026-12-11 (of the kernel heap before, and on a board without PSRAM). The two rows below were measured before that: the kernel heap has 44 KB more free now |
| at the home screen | kernel heap 56 KB free (peak use 143 KB), arena 534 KB free (the console's shell 160 KB, flick 24 KB) |
| with the terminal open (a second hamsh) | kernel heap **15 KB** free, arena 350 KB free |

The kernel heap is the tight one: each process costs a 16 KB kernel stack
there, and the files in `/` live in it too. A third process beside two
shells, or a larger file in `/tmp`, will not fit while the terminal is open.
Moving `/dev/draw`'s band (15 KB) and op tables (12 KB) to the unused ITCM
(28 KB) would give back 27 KB; PSRAM would remove the limit.

What a step sends to the panel (`/dev/draw/ctl`'s pixel counter; SPI time at
15 MHz, 16 bits a pixel; at 30 MHz half):

| Step | Pixels | SPI time |
|--|--|--|
| the whole screen (the first frame) | 153,600 | 164 ms |
| one second on home: the clock and free memory in the bar | 858 | 0.9 ms |
| ten seconds on home with phoned running, the minute not turned: the battery and the signal read twice, nothing changed (2026-12-16) | 0 | 0 |
| the bar's battery at a new level, 80 to 40 %: the bar inside the outline, 10 x 6 (a new level of the same length in pixels: a commit that sends nothing) | 60 | 0.06 ms |
| the bar's signal from four bars to one (computed: the three bars that change, 3 x 5, 3 x 8, 3 x 11; measured together with the free-memory number, which the test's own commands changed twice: 901 in 3 commits) | 72 | 0.08 ms |
| one second in the Clock app: one digit (36 x 78) and the bar's clock (two digits with the tens: 6,162; at a minute 11,778) | 3,354 | 3.6 ms |
| one second in the System app: the rows that changed (uptime; frames, pixels, last frame; at times the memory's) and the bar | 3,400 to 5,200 | 3.6 to 5.5 ms |
| one second in the notifications, one note: its age and the bar's clock (six notes: 3,822, 4.1 ms, the six ages and the clock, since `/dev/draw` keeps eight damage rectangles, 2026-12-15; with four it was 9,996, 10.7 ms: the ages were sent with what lies between them) | 1,170 | 1.2 ms |
| one second in the open apps, System's card in the middle and the Clock's beside it (the changed lines of a card lie close together and are sent as one rectangle; eight damage rectangles instead of four change nothing here) | 10,000 to 12,200 | 11 to 13 ms |
| one step of the edge-swipe pill | 2,992 | 3.2 ms |
| home to notifications | 125,058 | 133 ms |
| home to the terminal (with the on-screen keyboard) | about 158,000 | 169 ms |
| 14 keys typed on the CardKB and the command's output (the on-screen keyboard hides: the terminal redrawn where it was) | 88,500 | 94 ms |
| a key of the on-screen keyboard pressed (the key and its balloon) | 3,440 | 3.7 ms |
| ... lifted, and its character echoed by the terminal | about 5,000 | 5 ms |
| shift (the 26 letter labels) | about 16,600 | 18 ms |
| a terminal line scrolled (computed: the whole terminal is redrawn) | 320 x 455 = 145,600 | 155 ms |
| open apps: one scroll step (only the band of the cards, rows 44..432) | 122,880 | 131 ms |
| open apps: the entry animation, one step of the four corners (a separate run) | about 13,600 | 15 ms |
| an app to open apps: the animation and the switcher | about 163,000 | 174 ms |
| open apps: one step of a card dragged up (the card's band: its old and new place) | 99,176 | 106 ms |
| open apps: a card let go past 80 px: two frames of flight, two of the row closing up, at rest (6 or 7 commits with the one or two seconds that fall in the 2 s measured; a second is the bar's clock and, since 2026-12-14, System's and the Clock's cards drawn again, about 10,500 with all nine apps open; it was 546 and the whole 442,505) | 454,037 to 472,925 | 484 to 504 ms |
| open apps: a fast 60 px swipe, three cards flung: two steps following the finger, two frames of the fling (9/16 and 14/16 of the way), at rest (5 commits, about 98,000 each; with the second that falls in it, as above: 492,456 to 497,576) | 491,426 | 524 ms (315 ms after the lift) |

So the shell is idle-cheap and every gesture's feedback is a few
milliseconds; switching screens costs most of a full frame, about 0.13 s at
the panel's rated clock. Scrolling the switcher runs at about 7 steps a
second at 15 MHz (15 at 30 MHz): each step redraws the whole card band,
because every card moves (the band is 384 rows since the cards have the
shape of an app's screen, 2026-12-11; it was 268 rows, 98 ms). A card
dragged up costs about the same per step, its band (about 9 steps a second
at 15 MHz: the card follows the finger in visible steps); letting it go is
five frames, about half a second: two frames of flight show which way the
card went and two of the row show where the gap closed; each frame more
would add about 0.1 s to every close (not yet seen on the board).
A swipe through the cards is a step to the next card or a fling over
several, not a scroll the finger has to finish: let go after 20 px, the row
takes one frame half way and the last (about 0.2 s); a fling, two frames
slowing down and the last (about 0.3 s), whatever its length, since a frame
of the row costs the same at any distance (2026-12-13; pictures of a fling,
frame by frame, were made by slowing flick down in a copy, not in the test).
Scrolling the terminal is the case hardware scrolling would fix (section 3).

## 8a. The screen's power

No input for 30 s dims the backlight to 15 %; 60 s turns the screen off
(`/dev/draw/ctl` `blank`: backlight off, the ST7796 asleep, the touch panel
in its monitor mode, polled every 100 ms). A touch or a key turns it on and
does nothing else (a touch is swallowed to its lift); the next one acts.
While off flick draws nothing and wakes once a second. `flick -d DIM -o OFF`
sets the two times in seconds (0: never). The kit system test runs flick
with `-d 2 -o 6` and checks each state, the waking tap swallowed and the
next one opening the terminal ([`power.md`](power.md)). `flick --help` (or
`-h`) prints the usage and the options on standard output, status 0, as the
other programs do (since 2026-12-16, emulator only; before, the usage went
to standard error with status 2, as for an option it does not have).

## 9. Not done, and open points

- Outside apps (the rio trick over `/srv/flick`, section 4): not written;
  the apps live in flick's process.
- If flick dies, the panel keeps its last picture until a key is pressed or
  the glass is touched: the first key or touch after the reader of
  `/dev/draw/event` has ended gives the screen and the keyboard back to the
  console (tested: `kill` from the serial shell, then Enter on the CardKB
  in `kitsys`, a tap in `kitphone2`; a touch since 2026-12-24, emulator
  only: the touch driver's thread asks `/dev/draw` after a poll that saw a
  finger go down). Nothing starts flick again unless it runs as a service
  (runlevel 5).
- Ctrl-C (Fn+C) in the terminal interrupts the programs its shell runs and
  a loop of the shell's own language (section 5). `time.sleep()` and
  `input()` in such a loop raise KeyboardInterrupt only with the shell's
  own fix for that (another branch of the same day's review); without it
  the sleep returns early and the loop ends at its next turn, and
  `input()` raises EOFError. The terminal does
  not scroll back.
- The gestures and the key map were tried only in the emulator: edge widths,
  distances and the touch panel's orientation on the kit (`touchctl`
  swap/flip, `portrait MADCTL`) are to be set on the real panel.
- The settings tiles for the USB port are in the Settings app since
  2026-12-24 (section 6g), over `lib/usbmode.ad` as planned
  ([`usb.md`](usb.md), section 1). They were only ever drawn on a board
  without a USB device port (the kit emulator's): a tap that turns a
  function on or off (`usb set ...`, the port off the bus for about a
  second, flick waiting for it) has not run anywhere.
