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
| tap | home | open the app (or bring it to the front if it runs) | arrows move the selection, Enter opens |
| swipe right, from the left edge | home or an app | **notifications** slide in from the left | F2 |
| swipe left, from the right edge | home or an app | **open apps** slide in from the right | F3 |
| swipe down, from the top edge | an app | **close** the app (its process ends) | F4 |
| swipe up, from the bottom edge, a full swipe (200 px or more) | an app, an area | **home**; the app keeps running (not in David's description; Flick has a bottom-edge gesture, and without it an app could only be left by closing it or through an area) | F1 |
| swipe up, from the bottom edge, a short swipe (60 to 199 px) | an app that takes text (the terminal, the editor, Files while a name is typed) | **the on-screen keyboard** comes up (as in Flick; David, 2026-12-02); the pill turns blue at 60 px and green at 200 px, so the finger can tell which it will get | |
| the opposite swipe | notifications, open apps | back where it came from | Esc (in an area) |
| swipe right, from the left edge, far (160 px or more: half the screen) | open apps | **home**, the grid of apps, wherever the open apps were entered from (David, 2026-12-11); a shorter one (60 to 159 px) is the opposite swipe above: back to the app it came from. The pill turns blue at 60 px and green at 160 px | F1 |
| drag sideways | open apps | scroll the row of cards; on lifting they come to rest with the nearest in the middle | left, right |
| tap a card | open apps | switch to that app (its ✕: close it) | Enter |
| flick a card up | open apps | close that app | Del |
| tap a notification | notifications | dismiss it; "Clear all" dismisses all | Del, Enter |
| tap the keyboard key in the status bar | the terminal | show or hide the on-screen keyboard (section 6) | (typing on the CardKB hides it) |
| (none) | anywhere | F10 gives the screen back to the console and ends flick | F10 |

In an app every key goes to the app (the terminal needs Esc, the arrows and
Ctrl, which the CardKB makes as Fn + a letter), so the shell's own keys are
F1..F4 (Fn+1..Fn+4 on the CardKB), which no program on this system reads.
On home and in the two areas the arrows, Enter, Esc and Del work as listed.
The handheld's keyboard sends the same bytes; dedicated keys can be mapped
onto F1..F4 in `keymap.ad`.

## 2. Screen layout (portrait 320 x 480)

```
 y   0 ┌──────────────────────────────┐
       │ 12:04      Home     412K ▮▮▮ │  status bar, 20 px: clock (uptime until
 y  20 ├──────────────────────────────┤  the clock is set), title, free memory,
       │  ┌────┐    ┌────┐    ┌────┐  │  battery placeholder
       │  │ >_ │    │ ⓘ  │    │ ◷  │  │
       │  └────┘    └────┘    └────┘  │  home: 3 columns x 4 rows of 106 x 104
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
of cards 300 x 54, 8 pixels apart (six visible).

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

## 3. Frame buffer or bands

| | Bytes | Where it could live |
|--|--|--|
| full frame, RGB565, 320 x 480 | 307,200 | 44 % of the 704 KB program arena, or PSRAM (not fitted on every kit); it does not fit the 172 KB kernel heap |
| one band of 16 rows, portrait (320 wide) | 10,240 | kernel heap |
| one band, landscape (480 wide; the console) | 15,360 | kernel heap (the buffer is sized for this) |
| `/dev/draw` in all: band 15 KB, two display lists of 8 KB (the new one and the one shown), two op tables of 256 x 24 bytes | 44,032 | taken at the first use: from the PSRAM's data heap on a board that has PSRAM (since 2026-12-11), else from the kernel heap |

What a frame buffer would buy is small: the panel keeps its own picture
(GRAM), so a frame buffer only saves re-rasterizing the damaged area, and
rasterizing is not where the time goes:

| | |
|--|--|
| SPI at 15 MHz (the ST7796S's write limit, `T41_PANEL_SPI_HZ`) | full screen 164 ms of bits; at 30 MHz 82 ms; at 40 MHz 61 ms. With the LPSPI's gaps between frames: 211 ms measured on the board in 8-bit frames (2026-12-11), about 178 ms expected in the 32-bit frames used now ([`boards/teensy41-first-boot.md`](boards/teensy41-first-boot.md) section 6) |
| rasterizing 320 x 480 at 600 MHz, about 20 cycles a pixel (fills, glyphs, blending, all ops tested per band) | about 5 ms |

**Decision: bands, no frame buffer.** The damage is what costs, so the
shell keeps it small: the display list is diffed op by op (common head and
tail, so inserting or removing one op only damages that op), up to four
damage rectangles are kept and only they are re-rasterized and sent. A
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
  blocking file of input lines (`k BYTE` keys, `t X Y 1|0` touch); while a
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
process. The shell is started with `COLUMNS=53` in its environment: its
line editor then wraps a line that is longer than the terminal is wide
itself, in rows of 52 characters, and repaints all its rows in place
(2026-12-11; until then a line that had reached the right edge was painted
again on a new row for every key). The second shell costs its data and stack only: programs run in
place from flash on the Teensy (the serial shell's block is 160 KB at the
prompt, `tests/imxrt/t41mem.sh`).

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
- **The end of a file**: when play has fed the whole file (it exits) and
  `/dev/audioctl` says `idle` or `off`, the next file starts; after the last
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

Not done: a previous button, seeking, shuffle, folders below `/sd/music`,
more than 16 files.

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
  has those chapters (their titles, their start times). Up to 12 books, 48
  chapters each. The library lists each with its place ("Chapter 3 of 3 at
  0:15, 2:00 in all") or "Not started"; tap one to open it.
- **The place** (chapter and time) of every book is kept on the card in
  `/sd/books/RESUME0.TXT` and `RESUME1.TXT`, written in turn, each with a
  sequence number and a checksum: a write cut by a power loss leaves the
  other one, a little older. It is written at every pause, skip, chapter
  change, speed change, at the end of a book and **every 10 s while it
  plays**, so a power cut loses at most 10 s. Opening a book takes up its
  place; play goes on from there (`play -t`, to the sample).
- **Controls**: play/pause; -30 s and +30 s, -10 s and +10 s (the small
  skip: `small N` in the resume file sets it, 5 to 60 s), across chapter
  and file boundaries (the book is one timeline); previous chapter (its
  start, or the one before within 3 s of it) and next; the chapter list
  (tap one to play it); the volume. Keys: space, left/right (30 s), `,`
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
- **Music and books** share `/dev/audio` through `lib/flick/media.ad`:
  `md_claim` before a play process starts; the one that had the sound
  pauses at its place.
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
files in subfolders, a scroll gesture for long lists (keys and taps on
the visible rows only).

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
`/n/flash` where there is one), one folder at a time:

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
- The listing holds 64 entries (and says how many more there are).

**The editor** edits one file at a time. Its toolbar holds the file's name
(yellow, with a `*`, while there are unsaved changes; a message for a few
moments after an action) and five buttons: Paste, Sel (a selection begins at
the cursor, for the arrow keys), Find, `#` (line numbers), Save; while text
is selected Copy, Cut, Paste, All, Done.

- **Text**: the terminal's 6 x 13 font, wrapped at a word (52 columns, 47
  with line numbers), tabs to the next multiple of 4, a CR before LF not
  shown. A **gap buffer** in flick's heap (below), at most **16 KB** of
  text (`ED_MAX`; what flick's 64 KB block leaves): a larger file opens
  read-only with its first 16 KB and says so ("too big: 16 of 43 KB", the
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
| `/bin/edit` | 1.2 KB of flash; a 10 KB block for the moment it runs |
| icons (2 at 32 pixels, 12 at 16) | 2.9 KB of the kernel's flash |
| kernel heap | nothing kept. Reading a folder takes the kernel's listing snapshot (8 KB) for a moment; `fs/hvfs.ad` now takes a quarter of that, down to 512 bytes, when the heap has no 8 KB piece (with the terminal open it has a few KB, in pieces), so folders list then too |

Files written to `/tmp` live in the kernel heap: with the terminal open a
few KB there leave no room for a third process (section 8), so the test
writes its files on the card.

The FAT driver learnt two things on the way (`fs/fat.ad`): the volume's
label is no longer listed as a file, and a name typed in small letters
keeps them (Windows NT's case flags, which its listing already read), so a
new `note.txt` does not come back as `NOTE.TXT`.

Not done: undo; copying text out of the terminal; folders copied (moved
only); dates on the card (the FAT driver writes none); a selection by
handles; more than 64 entries listed; files over 16 KB edited (only read).

## 7. Testing in the emulator

`tests/imxrt/kitsys.sh` builds the whole system for QEMU's Cortex-M7 board
with the Teensy's kernel heap and program arena, and the kit's three devices
as models on the board's buses: the ST7796 (fed by the unchanged driver),
the FT6336U and the CardKB (software I2C devices under the unchanged
drivers). Model files under `/dev/model/`:

- `touch`: `tap X Y`, `swipe X0 Y0 X1 Y1 [STEPS [MS]]`, `down X Y`,
  `move X Y`, `up`: a finger on the touch model, moved by a kernel thread
  at the given pace, read by the real driver's 20 ms poll;
- `cardkb`: `type TEXT`, `code N`: keys queued in the keyboard model;
- `panel`: `frame NAME` sends the panel's picture over the second UART
  (to a file), and reading it gives the model's counters.

`tests/display/kitframes.py` turns the frames into PNGs and the test checks
regions and pixels of them (and reads text back through the font). Files
and the editor have their part of the session and of the checks in files of
their own (`tests/imxrt/kitsys_files.sh`, `kitsys_files_check.py`);
`KITSYS_SESSION=FILE` runs a part alone (it then checks nothing).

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

So the shell is idle-cheap and every gesture's feedback is a few
milliseconds; switching screens costs most of a full frame, about 0.13 s at
the panel's rated clock. Scrolling the switcher runs at about 7 steps a
second at 15 MHz (15 at 30 MHz): each step redraws the whole card band,
because every card moves (the band is 384 rows since the cards have the
shape of an app's screen, 2026-12-11; it was 268 rows, 98 ms). Scrolling the terminal is the case hardware
scrolling would fix (section 3).

## 8a. The screen's power

No input for 30 s dims the backlight to 15 %; 60 s turns the screen off
(`/dev/draw/ctl` `blank`: backlight off, the ST7796 asleep, the touch panel
in its monitor mode, polled every 100 ms). A touch or a key turns it on and
does nothing else (a touch is swallowed to its lift); the next one acts.
While off flick draws nothing and wakes once a second. `flick -d DIM -o OFF`
sets the two times in seconds (0: never). The kit system test runs flick
with `-d 2 -o 6` and checks each state, the waking tap swallowed and the
next one opening the terminal ([`power.md`](power.md)).

## 9. Not done, and open points

- Outside apps (the rio trick over `/srv/flick`, section 4): not written;
  the apps live in flick's process.
- If flick dies, the panel keeps its last picture until a key is pressed:
  the first key after the reader of `/dev/draw/event` has ended gives the
  screen and the keyboard back to the console (tested: `kill` from the
  serial shell, then Enter on the CardKB). A touch does not.
- Ctrl-C (Fn+C) reaches hamsh in the terminal as a byte: it clears the line
  being typed, but a program the terminal's shell runs is not interrupted
  (notes go to the console's process group only). The terminal does not
  scroll back. The reverse history search (Ctrl-R) still paints one row: a
  match longer than the terminal runs over the edge.
- The gestures and the key map were tried only in the emulator: edge widths,
  distances and the touch panel's orientation on the kit (`touchctl`
  swap/flip, `portrait MADCTL`) are to be set on the real panel.
- A settings tile for the USB port: `lib/usbmode.ad` is the hook
  ([`usb.md`](usb.md), section 1): `usbmode_has("mtp")` lights a toggle,
  `usbmode_toggle("mtp")` turns the function on or off (`usb set ...`
  underneath; the port leaves the bus for about a second). Flick has no
  settings app to put it in yet; "Files to PC" (mtp), "USB network" (net)
  and "USB disk" (drive) are the three tiles it is made for. The Teensy
  needs its USB controller driver first.
