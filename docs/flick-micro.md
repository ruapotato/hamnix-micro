<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Flick Micro: a gesture shell for the colour panel

Status: design note (2026-12-01), written before the code; the numbers
marked *measured* are filled in from the emulator as the stages land. Kit
and handheld only (Teensy 4.1 / i.MX RT1062, ST7796U 320 x 480, FT6336U
touch, CardKB or a built-in keyboard). The Feather nRF52840 build does not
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
| swipe up, from the bottom edge | an app, an area | **home**; the app keeps running | F1 |
| the opposite swipe | notifications, open apps | back where it came from | Esc (in an area) |
| tap a card | open apps | switch to that app | arrows + Enter |
| flick a card sideways (started away from an edge) | open apps | close that app | Del |
| tap a notification | notifications | dismiss it; "Clear" dismisses all | Del, Enter |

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

An app gets 320 x 460 below the status bar (whose title is then the app's
name). The terminal is 53 x 35 cells of 6 x 13. Notifications and open
apps are full-height lists: a header row, then cards 300 x 64, 8 pixels
apart (six visible).

## 3. Frame buffer or bands

| | Bytes | Where it could live |
|--|--|--|
| full frame, RGB565, 320 x 480 | 307,200 | 44 % of the 704 KB program arena, or PSRAM (not fitted on every kit); it does not fit the 172 KB kernel heap |
| one band of 16 rows, portrait (320 wide) | 10,240 | kernel heap |
| one band, landscape (480 wide; the console) | 15,360 | kernel heap (the buffer is sized for this) |
| `/dev/draw` in all: band 15 KB, two display lists of 8 KB (the new one and the one shown), two op tables of 256 x 16 bytes | 47,104 | kernel heap, taken at the first use |

What a frame buffer would buy is small: the panel keeps its own picture
(GRAM), so a frame buffer only saves re-rasterizing the damaged area, and
rasterizing is not where the time goes:

| | |
|--|--|
| SPI at 15 MHz (the ST7796S's write limit, `T41_PANEL_SPI_HZ`) | full screen 164 ms; at 30 MHz 82 ms; at 40 MHz 61 ms |
| rasterizing 320 x 480 at 600 MHz, about 20 cycles a pixel (fills, glyphs, blending, all ops tested per band) | about 5 ms |

**Decision: bands, no frame buffer.** The damage is what costs, so the
shell keeps it small: the display list is diffed op by op (common head and
tail, so inserting or removing one op only damages that op), up to four
damage rectangles are kept and only they are re-rasterized and sent. A
frame buffer in PSRAM stays an option for an image-heavy app; nothing here
depends on it. *Measured*: section 7.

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
  blocking file of input lines (`k BYTE` keys, `t X Y 1|0` touch), which
  takes the keyboard from the console while it is open. New for the shell:
  `ctl` takes `portrait` / `landscape`; ops `rfill` (rounded), `line`,
  `big` (scaled text), `icon` (alpha masks in flash) and alpha on `fill`.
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
process. The second shell costs its data and stack only: programs run in
place from flash on the Teensy (the serial shell's block is 160 KB at the
prompt, `tests/imxrt/t41mem.sh`).

## 6. Testing in the emulator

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
regions and pixels of them (and reads text back through the font).

## 7. Numbers

(Filled in from the emulator as the stages land.)
