<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Graphics for Hamnix Micro: what Hamnix has, what carries over, and a plan

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status: a plan (2026-11-29). Nothing here is implemented. It reviews the
graphical stack of Hamnix (the x86 system) and proposes how Hamnix Micro
gets a colour screen, touch and windows on the development kit (Teensy 4.1,
ST7796U panel, FT6336U touch, CardKB-type keyboard) and later on the
handheld (decision 0010, `docs/decisions/0010-hamnix-handheld.md` in the
HackerSlide hardware repository).

References into Hamnix are to `~/Projects/Hamnix` at commit
`1c5d976ac08fa89d58eb6a703db5f4153c5398a9`, the commit this tree was forked
from ([`PROVENANCE.md`](PROVENANCE.md)); `path:N` is a line number at that
commit. Sizes are `wc -l` of the source and `size` of the x86-64 binaries
already in `~/Projects/Hamnix/build` (nothing was built for this review).

**The short answer.** Hamnix's newest display design, the *scene file*
(`docs/de_scene_file_arch.md`), fits a microcontroller better than it fits
a PC: a window is a short text display list in a file, the compositor
re-rasterizes only what changed, and pixel buffers are a cache that can be
dropped. Hamnix Micro should take that **design** and the pure display-list
builder `lib/hamscene.ad`, and write the rest small. Almost none of Hamnix's
implementation code carries over: it assumes 4 MiB pixel buffers per window,
32 windows of static rings, a buddy page allocator, x86 timers, PS/2 and
virtio-gpu. Fonts must be chosen with care: Hamnix's 8x16 console font is
labelled as taken from Linux (GPL-2.0).

## 1. What Hamnix has

### 1.1 The layers

```
 programs     hamtermscene, hamcalcscene, hamfmscene, hamdesktop, hampanelscene, ... (19 *scene.ad apps)
   │          pure app models: lib/ham2048core.ad, hamcalccore, hamsnakecore, hamtetriscore, ...
   │          toolkit: lib/hamui.ad (4432), lib/hamtextbox.ad (884), lib/hamsdl.ad (435)
   │          display-list builder: lib/hamscene.ad (946, pure)
   ▼ write("/dev/wsys/<wid>/scene"), write("commit" > ctl); read event, keys
 kernel       sys/src/9/port/devwsys.ad (15,961): window server + scene parser + rasterizer
   │          + damage + compositor + cursor + window chrome + focus routing + menus,
   │          notifications, lock screen, workspaces ...
   │          fonts: lib/font_ttf.ad (954) + lib/browserfonts.ad (embedded DejaVu subsets)
   ▼
 drivers      drivers/video/console/fb_text.ad (1482): GOP/multiboot linear frame buffer + text console
              drivers/video/fb_cdev.ad (1459): /dev/fb
              drivers/video/virtio_gpu.ad (1481): virtio-gpu 2D over PCI
              drivers/video/console/vga_text.ad (526): VGA text mode at 0xB8000
 input        drivers/input/atkbd.ad (2006): PS/2 keyboard;  drivers/input/auxmouse.ad (948): PS/2 mouse
              sys/src/9/port/devmouse.ad (1056): /dev/mouse;  devcons.ad:422 kbd_pump_to_compositor
              devkeymap.ad (83), devsnarf.ad (127, clipboard), devvt.ad (89)
 retired      user/hamUId.ad (31,217): the earlier pixel compositor; user/x11/* (a toy X11 server);
              lib/vk/* (a Vulkan-shaped 2D layer); Wayland pass-through (docs/wayland_passthrough_design.md)
```

### 1.2 Component by component

**Frame buffer and drivers.** Firmware hands Hamnix a linear frame buffer
(UEFI GOP or multiboot; `drivers/video/console/fb_text.ad:1-40` reads the
multiboot fields, `fb_init` at `:558`). `fb_text.ad` is an 8x16 text
console on it with a subset of ANSI escapes (`fb_putc` `:681`, `fb_scroll`
`:487`, a CUP self-test `:943`) and a "present shadow" for tear-free
updates (`fb_set_shadow` `:1110`, `fb_present_flush` `:1140`, row blits
with alpha `:1227`-`:1415`). `fb_cdev.ad` exposes it as `/dev/fb` (read: a
line `W H PITCH BPP PIXFMT`; write: RGBA8888 at an offset, `:1-25`).
`virtio_gpu.ad` drives QEMU's virtio-gpu over PCI with polled queues
(`:1-30`). `vga_text.ad` writes the CGA buffer and the CRTC ports 0x3D4/5.
All 32 bits per pixel internally.

**Drawing primitives and the rasterizer** live in the kernel, in
`devwsys.ad`: colour parsing `:9242`, rectangle fill `:9307`, anti-aliased
glyphs from the TrueType engine `:9527`-`:9541`, the scene rasterizer
`_wsys_rasterize_window_clip` `:9650`-`:10094` (verbs `clip` `:9737`,
`fill`/`rect` `:9803`, `stroke` `:9829`, `line` `:9862`, `text`/`glyphs`
`:9890`, `image` `:10019`). The same primitives exist a second time in
`lib/hamui_host.ad` (756), the *host* rasterizer that turns a display list
into a PPM on the developer's PC (now routed through `lib/vk/vk_2d.ad`).

**The display protocol: scene files.** `docs/de_scene_file_arch.md` is the
contract (dated 2026-06-15; it replaced a pixel-pushing design). Each window
is a directory `/dev/wsys/<wid>/` with `scene` (the display list, written
whole), `ctl` (`commit`, geometry, z, `decorate`), `event` (pointer, focus,
resize lines), `keys` and `winid` (§3). The grammar (§4;
`lib/hamscene.ad:25-37`):

```
fill   x y w h #RRGGBB[AA]          rect  (alias)       stroke x y w h thick #RGB
line   x1 y1 x2 y2 thick #RGB       text  x y "s" #RGB  glyphs x y "s" #RGB [b]
clip   x y w h                      image x y w h NAME  damage x y w h
```

The client rewrites the whole list on change and writes `commit`; the
compositor reads it only then (atomic frames, §6), diffs it against the
previous list to find the damage rectangle (`_wsys_scene_line_extent`
`devwsys.ad:10915`, `_wsys_scene_commit_damage` `:11036`), re-rasterizes
that rectangle into the window's pixel cache, blits caches in z order
(`wsys_scene_present` `:10765`), draws title bars itself (server-side
decorations, §10; `:10264`-`:10508`) and the cursor last (§9; `:11354`,
`:11934`). Idle costs nothing; a moved window is a blit; caches can be
evicted and regenerated from the text (§8, §13). The debugging argument
(§14) is the one that matters most to us: the screen is a set of files one
can `cat`, `diff` and replay.

It is Plan 9-*shaped* (a file server per window, bound into the client's
namespace) but **not Plan 9's `/dev/draw`**: there is no image allocation,
no binary draw protocol, no `libdraw`, and no rio. The compositor is in the
kernel, not a user program.

The older protocols are still in `devwsys.ad`: per-window text/command
rings for headless shells (`:1-50`, `:801`-`:914`), a "blit" protocol with
pixel payloads (`B`/`D`/`C` verbs, `:56`-`:98`, parser `:7781`), and
markup layers (`:1955`-`:2160`, read by `user/hamUId.ad`).

**Fonts.** `fonts/` holds four DejaVu TrueType subsets (ASCII only, about
8 KB each) and three BDF bitmap fonts (`fonts/README.md`). `lib/font_ttf.ad`
is a from-scratch TrueType rasterizer in integer arithmetic with 4x4
supersampled anti-aliasing (`:1-30`); `lib/font_bdf.ad` parses BDF at run
time into tables (`:1-30`); `lib/browserfonts.ad` embeds the TTF bytes.
Since task #284 the compositor draws `text` *and* `glyphs` with the
proportional DejaVu Sans (`lib/hamtextbox.ad:1-25` explains the caret bug
this caused). The 8x16 bitmap is in three places:
`drivers/video/console/fb_font_8x16.S`, `user/hamUId.ad` (`_font_hex`) and
`lib/hamui_host_font.ad`. Licences: section 5.

**Input.** PS/2 through the i8042 (`atkbd.ad`, `auxmouse.ad`), a timer-tick
pump into the compositor (`devcons.ad:422`, `devmouse.ad:425`), `/dev/mouse`
as text lines `dx dy buttons dz` (`devmouse.ad:1-30`, read `:126`). The
compositor routes pointer events to the window under the pointer and keys to
the focused window (`wsys_route_mouse_abs` `devwsys.ad:13010`,
`wsys_route_key` `:13509`, `wsys_route_key_byte` `:13707`); key events
reach a window as `d <code>`/`u <code>` lines on `keys` (`:1806`-`:1901`),
pointer events as `m x y buttons dz` on `event` (`:8330`-`:8364`). Keys and
pointer in **two** files cost Hamnix a bug class: a program blocked on one
missed the other, which `lib/hamsceneloop.ad:1-30` works around with
non-blocking reads and a timed `waitfds`.

**Terminal.** `user/hamtermscene.ad` (2569) runs one `hamsh` over two pipes
(`_start_shell` `:862`), feeds its output through a VT subset
(`_term_feed` `:559`, scroll `:377`), keeps scrollback, does local line
editing and tab completion (`:1297`-`:1631`) and emits the grid as `glyphs`
lines (`_emit_scene` `:679`). Grid limits 160 x 40 (`:166`-`:169`).

**Toolkit and apps.** `lib/hamui.ad` (4432, 196 functions) is a retained
widget toolkit (labels, buttons `:527`-`:534`, alerts `:3198`, a file
chooser `:3495`); its header still documents the older layer protocol
(`:21`-`:59`) while its commit path writes scenes (`:105`, `:1660`).
`lib/hamsdl.ad` is an SDL-like game API over scenes. The game and
calculator models (`lib/ham2048core.ad` 1040, `hamcalccore.ad` 964,
`hamsnakecore.ad` 538, `hamtetriscore.ad` 694, `hamminescore.ad` 680) are
pure: they import only `lib.hamscene`.

**How programs talk to it.** Files only: open/read/write on `/dev/wsys/...`
(the toolkit's commit goes "via 9P", `lib/hamscene.ad:19`), plus one system
call for window allocation in the older path (`sys_wsys_alloc`,
`devwsys.ad:36-41`). No shared memory in the scene path; the `image` tier
uploads bitmaps out of band (`lib/hamscene.ad:34-36`).

### 1.3 Sizes and memory assumptions

| | Source lines | x86-64 binary (text / data / bss) |
|--|--|--|
| `devwsys.ad` (in the kernel) | 15,961 | part of a 13 MB kernel text |
| `user/hamtermscene.ad` | 2,569 | 94 KB / 67 KB / **5.3 MB** |
| `user/hamcalcscene` | | 110 KB / 3 KB / 145 KB |
| `user/hamfmscene`, `hampanelscene`, `hamdesktop` | | 154-202 KB / 68-71 KB / 5.3-6.3 MB each |
| `user/hamUId.ad` (retired) | 31,217 | 471 KB / 137 KB / 19.6 MB |
| `lib/font_ttf.ad` | 954 | scratch tables about 600 KB of bss (`:297`-`:357`: 4 x 16384 edges x 8 bytes) |

For scale: Hamnix's `hamsh` is 437 KB of x86 text; Hamnix Micro's is 192 KB
of Thumb-2 code on the Teensy (its sizes were also cut), so a rough factor
of one half from x86 text to Thumb-2 is a fair first guess.

What the design assumes about memory (`devwsys.ad`):

- 32 windows (`MAX_WINDOWS` `:267`), each with static rings of 64 + 16 + 4 +
  4 + 4 KB (`:801`-`:1065`): about 2.9 MB before any pixel.
- A 16 KB scene slot per window, 32 slots (`:8027`-`:8028`): 512 KB.
- A pixel cache per window of up to 1280 x 800 x 4 = 4 MB, allocated as one
  buddy block of order 10 (`:2030`-`:2033`, `:7031`-`:7050`); a full-screen
  1920 x 1080 cache needs 8.3 MB (`:9663`-`:9666`).
- A full-screen double-buffer "shadow" of up to 4 MB
  (`_wsys_shadow_init_if_needed` `:10624`; the arch doc §16b).
- 32-bit RGBA everywhere; image slots of 256 x 256 x 4 (`:7202`-`:7207`).
- Each scene app an ELF of about 10 MB loaded through the MMU (arch doc,
  "Memory budget").

### 1.4 What is x86-only or PC-sized

| Dependency | Where |
|--|--|
| Linear frame buffer from UEFI GOP / multiboot, 4 GB identity map | `fb_text.ad:9-40`, `arch/x86/boot/header.S`, `efi_stub.S` |
| VGA text mode, CRTC I/O ports | `vga_text.ad` |
| virtio-gpu over PCI (modern virtio transport) | `virtio_gpu.ad` |
| PS/2 i8042 keyboard and mouse | `atkbd.ad`, `auxmouse.ad` |
| x86 timers (`get_jiffies`, `tsc_monotonic_ns`) | imported at `devwsys.ad:230`-`:250` |
| Buddy page allocator (`alloc_pages`, order 10) and kmalloc sites | `devwsys.ad:139`-`:150` |
| MMU: large ELF programs, copy-on-write `fork`, `mmap` | the app binaries (bss of 5-20 MB) |
| A Vulkan-shaped layer | `devwsys.ad:154`, `:202`; `lib/hamui_host.ad:24`-`:45` |

No SSE dependence was found in the graphics code (the TrueType engine is
integer-only by design, `font_ttf.ad:21`); Adder source is portable, so
the problem is sizes and devices, not instructions.

## 2. What Hamnix Micro already has

Milestone 4 and 5 built a display path for the e-paper hack pad
([`display-input.md`](display-input.md)): `drivers/display/fb.ad` (1-2 bit
frame buffer with one dirty rectangle), `panel.ad` (a driver model for
panels that refresh slowly: `refresh`, `busy`, `sleep`, full/partial
policy), `textcon.ad` (100 x 30 cells, VT100 subset, a cell redrawn only
when it changes), `dispcon.ad` (a thread that flushes after 30 ms of
quiet), `fakepanel.ad` plus `tests/display/panel2png.py` (records replayed
into PNGs, text read back from pixels), `dispfs.ad` (`/dev/screen/ctl`,
`text`, `data`), and the key path `tca8418.ad` → `keymap.ad` → console
input. Fonts: font8x8 (public domain, `third_party/font8x8`). For the RT1062
there are `soc/imxrt/lpspi.ad` (polled, byte frames, model-tested) and
`lpi2c.ad`; `boards/teensy41/board.ad:276-298` sets up LPI2C1 (pins 18/19)
and LPSPI4 (pins 10-13) but neither is registered for use at boot.

So the colour work is a new panel kind and colour in the text screen, not a
new console.

## 3. Carry over, adapt, or rewrite

Effort is in rough working days for one developer, including the emulator
model and tests the tree requires, excluding waiting for hardware. RAM and
flash are estimates for the RT1062 (Thumb-2), to be replaced by
measurements.

| Hamnix component | Verdict | Why, and what changes | Days | RAM / flash on the RT1062 |
|--|--|--|--|--|
| Scene-file design (`docs/de_scene_file_arch.md`) | **carry over** (the design) | Text display list, atomic commit, damage by diff, caches that can be dropped, server-side window frames, one input stream per window: all of it suits a small machine with a slow panel and a slow link to the PC. Changes: one input file instead of `keys` + `event`; no per-window caches by default; fixed small limits | (design) | |
| `lib/hamscene.ad` (builder) | **carry over**, small edits | Pure, imports nothing (`:38-39`). Buffer 16 KB → a board size (`:102-106`); colours stay `#RRGGBB`; the icon helpers (`:509`-`:940`) optional | 0.5-1 | buffer 2-8 KB in the program; 6-10 KB code |
| App models (`lib/ham2048core.ad`, `hamcalccore`, `hamsnakecore`, `hamtetriscore`, `hamminescore`) | **carry over** (stage c demos) | Pure, only `lib.hamscene`; table sizes to check against the board | 0.5 each | 10-25 KB code each, under 4 KB data |
| Scene parser + rasterizer (`devwsys.ad:9242`-`:10094`) | **adapt** (rewrite after it) | Keep the verbs and their meaning; change: draw into a **band** buffer of RGB565 instead of a 32-bit per-window cache; bitmap fonts instead of TrueType; parse a list once at commit into a compact op table | 3-4 | band 15 KB; op table about 2x the scene text; 10-15 KB code |
| Damage by diff (`devwsys.ad:10915`-`:11196`) | **adapt** | Same idea; keep up to 4 rectangles instead of one bounding box (two far-apart changes otherwise repaint the middle over a slow SPI bus) | 1-2 | < 1 KB; 3 KB code |
| Focus and routing (`:13010`-`:13707`) | **adapt**, into the window manager (stage c) | Same rules (pointer/touch to the window hit, keys to the focused one, frame clicks are window operations); absolute touch in place of mouse; no cursor | 2 | in `wm` |
| Server-side frames (`:10264`-`:10508`) | **rewrite** small | A title bar of one text row and a close box; done by `wm` as scene primitives | 1 | in `wm` |
| `devwsys.ad` as a whole | **rewrite** | 16 k lines in the kernel, with menus, notifications, lock screen, workspaces, three older protocols, 32 x 92 KB static rings, 4 MB buffers, x86 imports | (sections 4.3-4.5) | |
| `user/hamUId.ad`, `user/x11/*`, `lib/vk/*`, Wayland | **leave** | Retired in Hamnix or PC-only | 0 | |
| `fb_text.ad` text console | **leave**; take ideas | Micro's `textcon.ad` is the better base (cell diff, 300 lines). Take the SGR colour handling and the CUP self-test idea (`:943`) | 0 | |
| `fb_cdev.ad` (`/dev/fb`) | **leave** | `/dev/screen/data` exists; on an SPI panel there is no frame buffer in RAM to expose (section 4.2) | 0 | |
| `virtio_gpu.ad`, `vga_text.ad` | **leave** | PCI and PC hardware; the QEMU boards Micro uses have no display. The PC display path is 9P (section 4.6) | 0 | |
| `atkbd.ad`, `auxmouse.ad` | **leave** | PS/2. New: CardKB and FT6336U drivers, and the handheld's direct scan | 0 | |
| `devmouse.ad` (`/dev/mouse` lines) | **adapt** the format | Keep text lines; absolute coordinates; touch as button 1 | 0.5 | |
| `lib/font_bdf.ad` (run-time BDF parser) | **adapt**: move to build time | Parsing BDF on the device wastes RAM; a host script turns a BDF into a constant table in flash | 0.5 | 0 RAM; 1.3 KB per 95-glyph 6x13 font |
| `lib/font_ttf.ad` (TrueType) | **later; adapt or replace** | Pure and integer-only, but about 600 KB of scratch (`:297-357`). Either shrink the edge tables (1-2 k edges, int32: about 30 KB) or render anti-aliased glyphs at fixed sizes into flash at build time (preferred: no run-time cost) | 2-3 | 0 RAM if pre-rendered; 10-20 KB flash per size |
| `fonts/*.bdf`, `fonts/*.ttf` | see section 5 | The 8x16 mono comes from a font labelled GPL-2.0; DejaVu needs its licence text | | |
| `user/hamtermscene.ad` (terminal) | **adapt** heavily (stage c) | Keep the pipe pair to `hamsh`, the VT feed (`:559`), scroll and the scene emit (`:679`); drop local line editing and tab completion (Micro's `hamsh` edits its own line on a raw console); grid and scrollback to board sizes (Hamnix: 5.3 MB bss) | 4-5 | 10-20 KB data + a second `hamsh` (section 4.5) |
| `lib/hamui.ad` (toolkit) | **rewrite** small | 4.4 k lines, mixed protocol generations, file chooser, alerts. Write a little one (label, button, list, text field, scroll) over `lib/hamscene.ad` | 5-8 | 15-25 KB code |
| `lib/hamtextbox.ad` | **later** | Its caret maths exists for proportional fonts; with monospace fonts not needed | 0 | |
| `lib/htermsel.ad`, `devsnarf.ad` (selection, clipboard) | **later; rewrite** | A Plan 9 `/dev/snarf` is a few dozen lines | 0.5 | 1-2 KB |
| `lib/hamsdl.ad` (game API) | **later; carry over** the core | Pure core (`:1-40`); the device backend is rewritten on the new files | 1-2 | |
| `lib/hamui_host.ad` (host rasterizer) | **adapt** as the PC side | The PC tools and tests of this tree are Python (stdlib only, like `panel2png.py`); write the rasterizer in Python from the same grammar rather than port the Adder one with its vk layer | 2 | (PC) |

## 4. A design for Hamnix Micro

### 4.1 Numbers that decide the design

| | |
|--|--|
| Panel | 320 x 480, 16 bits per pixel (RGB565, `COLMOD` 0x55): **307,200 bytes** per full frame. The ST7796U has its own frame memory (GRAM): the panel keeps the picture, and only changes need to be sent |
| SPI bandwidth | bytes/s = SCK / 8. 30 MHz: 3.75 MB/s, a full frame in 82 ms (12 frames/s). 60 MHz: 7.5 MB/s, 41 ms (24 frames/s). (60 MHz is 7.5 MB/s, not 4; about 4 MB/s is a 32 MHz clock or 60 MHz with large gaps between bytes) |
| What the SPI clock can be | The LPSPI root is set to PLL2 / 8 = 66 MHz (`soc/imxrt1062/soc.ad:365-370`), and SCK is at most the root / 2: **33 MHz** as configured. A faster root and the RT1062's LPSPI timing limit must be checked before planning on 60 MHz. The ST7796's own write-cycle limit is to be read from its data sheet; panels are commonly driven past it, which is a test, not a plan |
| A character cell | 6 x 13 x 2 = 156 bytes plus about 11 bytes of `CASET`/`RASET`/`RAMWR`: about 45 µs at 30 MHz. A full 80-column text row (480 x 13): 12.5 KB, 3.3 ms |
| Teensy RAM today ([`boards/teensy41.md`](boards/teensy41.md), section 7) | DTCM 288 KB (kernel heap 172 KB, shared with kernel stacks and `/tmp`), OCRAM 704 KB program arena (shell 313 KB + arenas; one shell only), ITCM 32 KB unused (first 4 KB a guard), PSRAM on FlexSPI2: **no driver** |
| PSRAM | APS6404L-class chips on FlexSPI2 at 0x70000000, quad SPI; at an 88 MHz clock about 44 MB/s raw, less in practice. Ten times the SPI panel's bandwidth, so a frame buffer in PSRAM is never the bottleneck for this panel |

Consequences:

1. **No full frame buffer is needed** for the console or for scene
   drawing. The panel's GRAM is the frame buffer; the system keeps the
   *description* of the screen (a text grid, display lists) and sends
   rectangles. A 300 KB RGB565 buffer would take 43 % of the program arena;
   it belongs in PSRAM if it is ever wanted (bitmap apps, read-back).
2. **Rendering in bands.** A damaged rectangle is rasterized a band at a
   time into a small buffer (480 x 16 x 2 = 15 KB), each band sent while the
   next is drawn (with DMA, later). The scene design makes this possible:
   because the display list is the source of truth, any band can be
   recomputed.
3. **The remote display is text.** A scene of a few KB crosses even the
   115200-baud console (11.5 KB/s) in a fraction of a second; a frame of
   pixels would take 27 s. This is why the display protocol should be the
   scene grammar and not pixels or Plan 9's binary draw protocol.

### 4.2 Panel drivers: a second kind

`panel.ad` models e-paper: slow refreshes, busy, partial/full. A TFT with
GRAM is a different kind and gets its own small interface beside it:

| Function | |
|--|--|
| `init()` | reset, `SLPOUT`, `COLMOD`=0x55, `MADCTL` (rotation), `INVON` if the IPS panel needs it, `DISPON`, backlight |
| `window(x, y, w, h)` | `CASET`, `RASET`, `RAMWR` |
| `pixels(p, n)` | n RGB565 pixels (data/command pin high); 16-bit LPSPI frames, then eDMA |
| `vscroll(top)` (optional) | `VSCRDEF`/`VSCRSADD`: hardware scrolling along the 480-pixel axis |
| `sleep()`, `backlight(level)` | |

`drivers/display/st7796.ad` implements it; a model
(`drivers/display/st7796_model.ad`) interprets the command stream into a
GRAM image and counts violations (a window outside the panel, pixels without
`RAMWR`), and `panel2png.py` learns a 16-bit record, so everything is
tested in QEMU as the e-paper path is. Board wiring for the kit: LPSPI4 (pins
10-13; pin 13 is also the LED, `boards/teensy41/board.ad:286-287`, so the
heartbeat moves or stops), and three GPIOs for D/C, reset and backlight. If
the module brings out the ST7796's TE pin, waiting on it removes tearing.

**The handheld and parallel panels.** If the handheld keeps an ST7796 on
SPI, nothing changes. Two better buses on the same chip, for later:

- the ST7796's 8080 parallel bus (8 or 16 bits) driven by **FlexIO** (NXP
  publishes FlexIO examples for MCU-interface LCDs): the panel still keeps
  GRAM, the code above stays, bandwidth rises to tens of MB/s;
- an RGB (DPI) panel on the **LCDIF**: the chip then scans a full frame
  buffer out of RAM continuously (480 x 320 x 2 at 60 Hz = 18.4 MB/s), which
  wants the buffer in OCRAM rather than shared PSRAM, and the **PXP** then
  earns its place: rectangle fills, blits, alpha blending, RGB888 to RGB565
  conversion and 90-degree rotation done by hardware while the processor
  sleeps. The scene design does not change; only the bottom layer (bands to
  GRAM becomes PXP composition into the scan-out buffer).

### 4.3 Stage a: the text console on the panel, CardKB as the console's keyboard

```
 console output ──► textcon (cells + colour) ──► cell runs ──► st7796: window + pixels ──► LPSPI4
                         ▲                        (no frame buffer)
 CardKB (I2C 0x5F) ──► cardkb.ad (poll) ──► key map ──► console input
```

- **Orientation and font.** The handheld is BlackBerry-style, screen above
  the keyboard, so the panel is landscape: 480 x 320. With a **6 x 13**
  font that is **80 x 24** cells exactly, the size `vi` already assumes
  ([`display-input.md`](display-input.md), "Known limits"). Font:
  the X11 misc-fixed 6x13 (public domain; section 5); font8x8 doubled
  (8 x 16, 60 x 20) stays as the fallback already in the tree.
- **`textcon.ad` generalized**: the cell drawer becomes a sink (e-paper:
  draw into `fb.ad`; TFT: draw a run of changed cells of one row as one
  window), cell attributes gain a 4-bit foreground and background (SGR 0, 1,
  7, 30-37, 40-47, 39, 49), and the grid keeps a copy of what is on the
  glass so that only cells that differ are sent.
- **Scrolling.** In landscape the panel cannot scroll in hardware (its
  scroll axis is the 480-pixel one). The console already decouples output
  from flushing (`dispcon.ad`: output goes into the grid at once, a thread
  sends what changed after 30 ms of quiet), so a fast `cat` costs one
  redraw per flush, not per line: at most about 82 ms per full screen at
  30 MHz, blank cells skipped. A portrait mode (`rotate` in `ctl`) can use
  `VSCRSADD` and scroll for free, at 53 x 36 cells.
- **CardKB** (`drivers/input/cardkb.ad`): I2C address 0x5F; a read returns
  one byte, 0 when no key was pressed; no interrupt line and no key
  release. So it is polled, by a thread every 20 ms, only on the kit (the
  handheld scans its switches directly and will have a key-down/key-up
  driver like `tca8418.ad`). Printable ASCII passes through; Enter, Tab,
  Esc and Backspace map to CR, TAB, ESC and DEL; the arrow and Fn codes
  (0x80 and above) map to VT100 sequences. The CardKB has no Ctrl key, so
  Ctrl-C and friends need an Fn combination; **the codes must be read off
  the real keyboard** before the map is final (the documented values are a
  starting point). Polling every 20 ms wakes the processor 50 times a
  second; the thread stops polling while the screen is off.
- **I2C**: register `lpi2c.ad` as the bus controller on the Teensy
  (`devices.md`, "Which board has what"); the CardKB (0x5F) and the touch
  controller (0x38) share LPI2C1.
- **Files**: `/dev/screen/ctl` reads `size 480 320 depth 16 text 80 24`;
  `/dev/screen/text` as today. `/dev/screen/data` has no buffer behind it:
  a read **renders** the requested bytes from the text grid (so a PC can
  take a screenshot over 9P without the panel's slow read-back); a write
  sends pixels straight to the panel and marks the cells under them as
  needing a redraw.
- **Cost**: RAM about 8 KB (two 80 x 24 grids of 2-byte cells, one run
  buffer of 480 x 13 x 2 = 12.5 KB if rows are sent whole, or 156 bytes if
  cell by cell; choose the cell run up to 16 cells: 2.5 KB). Flash about
  12-15 KB of code plus 1.3 KB of font.
- **Effort**: ST7796 driver and model 3 days; LPSPI 16-bit frames 1 day
  (eDMA 1-2 more, later); textcon sink and colour 2 days; CardKB driver,
  map, LPI2C registration 1.5 days; tests 1-2 days; bring-up on the kit 2-3
  days. **About 11-13 days.**

The Feather nRF52840 can run the same console on a small SPI panel if one
is ever attached (cells only, 4-6 KB of RAM); the draw device and windows
are not for it.

### 4.4 Stage b: the draw device and touch

**Status (2026-12-11):** a second font for scaled-down text, the
public-domain misc-fixed 4x6 (`third_party/misc-fixed-4x6`, 570 bytes of
flash), and its op: `small x y p f "string" #RRGGBB`, y the top of the
cells, the cell of character i at x + (f + i x p) / 256 (p the pitch,
256..4096, and f the first cell's fraction, 0..255, in 1/256 pixel): a
fractional pitch keeps the columns of 6 x 13 text where a scaled layout
has them (p = 6 x 256 x scale). flick's cards use it
([`flick-micro.md`](flick-micro.md), section 2). `clip` is done too.
**Status (2026-12-01, later):** the shell of [`flick-micro.md`](flick-micro.md)
runs on `/dev/draw` in the emulator: portrait, `rfill`, `line`, `big`,
`icon`, alpha, up to four damage rectangles and the event file
(`/dev/draw/event`, keys and touch) are done; `clip` and `image` are not.
**Earlier status (2026-12-01):** a first step exists, in the kit test only (not on a
panel): `drivers/display/draw.ad` (`/dev/draw/scene` and `ctl` with
`commit`, `console`, `noconsole`; `fill`/`rect`, `stroke`, `text`,
`glyphs`; bands of 16 rows; damage as the bounding box of the ops that
changed, compared by position in the list) and `drivers/input/ft6336.ad`
(polled, not on INT: the kit leaves INT unwired). The touch file is
`/dev/mouse` in Hamnix's absolute-pointer line (`X Y BUTTONS 0 1`, a read
waits) rather than the `/dev/touch` below; the event file, `clip`, `line`,
alpha, images and rotation are not done.

A kernel driver in `#c`, the scene grammar as its protocol:

| File | Read | Write |
|--|--|--|
| `/dev/draw/ctl` | `size 480 320 depth 16 gen 41 ops 63 bytes 2210 flushes 12 band-ms 3` | `commit` (the scene written so far becomes the screen), `console` / `noconsole` (give the screen back to the text console or take it), `rotate 0\|90\|180\|270`, `refresh` |
| `/dev/draw/scene` | the last committed display list (text) | a new display list, in one or more writes; takes effect at `commit` |
| `/dev/draw/event` | input, one line per event, **blocking**: `k BYTE` (a key, as the console would receive it), `t X Y 1` / `t X Y 0` (touch down/move, up), `r W H` (rotation changed) | lines of the same form: injected input (for tests and the PC) |
| `/dev/touch` | the raw controller: `X Y down` per read, or nothing | |

- **One input file**, blocking, keys and touch interleaved: Hamnix's
  two-file split forced polling (`lib/hamsceneloop.ad:1-30`), and a Micro
  process has no threads to wait on two.
- **Who owns the keyboard**: while a program has `/dev/draw/event` open,
  keys go there and not to the console; `console` in `ctl`, or closing the
  file, gives them back. The text console and the draw device share the
  panel the same way.
- **Pipeline at `commit`**: parse the text into an op table (kernel heap;
  bounded by a board size, 8 KB of text on the Teensy), diff it against the
  previous table → up to 4 damage rectangles, rasterize each band by band
  (every op clipped to the band) into the band buffer, send. Alpha blends
  in the band buffer. `text` and `glyphs` use the bitmap fonts of stage a
  (and 2x scaling for large text); anti-aliased type is a later option
  (section 3, `font_ttf.ad`).
- **Band buffer**: 15 KB. On the Teensy it fits in the unused ITCM (28 KB
  after the guard) or in DTCM; either is reachable by the eDMA through the
  core's slave port (to be confirmed in the reference manual before relying
  on it for DMA).
- **`image`** (the bitmap tier) waits for PSRAM: images are uploaded to
  `/dev/draw/image/NAME`, held in PSRAM, and `image x y w h NAME` blits
  them. Icons can be RGB565 constants in flash, read in place, with no RAM.
- **Touch** (`drivers/input/ft6336.ad`): I2C 0x38; on the INT pin's edge a
  thread reads `TD_STATUS` (0x02) and the first point (0x03-0x06: event
  flag, X, Y), maps it through the rotation and a calibration line in
  `ctl`, and posts `t X Y d` to the event stream. Interrupt-driven, so idle
  costs nothing. One touch point (the second is read but not used).
- **Cost**: RAM about 35 KB (band 15 KB, two op tables 2 x 8 KB in the
  kernel heap, rings 1 KB); flash 25-35 KB.
- **Effort**: op table and parser 2 days, rasterizer with bands and
  clipping 3 days, damage diff 1-2 days, files and console hand-over 2
  days, FT6336U driver and model 2 days, tests (golden PNGs from scenes,
  read back as in milestone 4) 2 days, bring-up 2 days. **About 14-15
  days.**

### 4.5 Stage c: windows

A **user program**, `wm`, in rio's position: it owns the kernel's
`/dev/draw` and serves a window system over 9P.

```
 term, calc, ... (each a process)              wm (a 9P server process)               kernel
 /dev/draw/scene ──bound by wm──► window 3's scene ┐
 /dev/draw/event ◄─────────────── routed input     ├─ compose: translate, clip, z order,
 /dev/draw/ctl   ─────────────── commit            │  frames ─────────► /dev/draw/scene + commit
                                                   └◄──────────────────  /dev/draw/event (keys, touch)
```

- **The rio trick**: `wm` starts each client in a namespace where *its*
  window's directory is bound on `/dev/draw` (`bind /mnt/wm/3 /dev/draw`).
  A program written against `/dev/draw` runs full-screen without `wm` and
  in a window under it, unchanged. Window control (`new`, `move`, `top`,
  `close`) is a `ctl` file of `wm`'s own; the window list is `ls`.
- **Composition** is text: `wm` rewrites each window's ops with its origin,
  adds a `clip` and a frame (title bar, close box), concatenates in z order
  and commits one scene. The kernel's damage diff then sends only what
  changed; a moved window is re-rasterized where it was and where it is
  (cheap at 480 x 320).
- **Routing** follows Hamnix (`devwsys.ad:13010`-`:13707`): touch to the
  window under the finger (a touch on a title bar is a window operation and
  is not forwarded), keys to the focused window, coordinates made
  window-local. On a 3.5-inch screen the default is one full-screen window
  at a time with a switcher, overlapping windows as an option.
- **Memory is the hard part.** On the Teensy a program's code is copied into
  the program arena (PIE loader), and the one shell already takes 313 KB of
  704 KB. `wm` (an estimated 40-60 KB) and one small client fit; a
  **terminal window needs a second `hamsh`, which does not fit without
  PSRAM** ([`boards/teensy41.md`](boards/teensy41.md), section 7, "One
  shell"). So stage c starts with the FlexSPI2 PSRAM driver and a decision
  on what moves there (program data and heaps first; scenes and images;
  code last, because code in PSRAM runs at cache-miss speed).
- **Effort**: PSRAM driver and arena placement 4-6 days; `wm` 10-15 days;
  terminal (from `hamtermscene.ad`) 4-5 days; small toolkit 5-8 days; two
  demo apps from the pure cores 1-2 days. **About 25-35 days.**

### 4.6 The screen on a PC before the panel is wired (drawterm-like)

Everything above is files, and the device's files already reach a PC:
`exportfs /dev/mux/export &` over the console line shared with
`tools/hmterm.py` ([`9p.md`](9p.md)). A new PC tool, `tools/hmscreen.py`
(Python standard library, Tk for the window):

1. polls `/dev/draw/ctl` a few times a second and reads `gen`;
2. when it changed, reads `/dev/draw/scene` and rasterizes it with the
   Python rasterizer of the tests (the same code that makes the golden
   PNGs, so the PC view and the tests cannot disagree);
3. turns PC key presses and mouse clicks into `k`/`t` lines written to
   `/dev/draw/event`.

Polling rather than a blocking read, because a 9P connection here carries
one request at a time and has no `Tflush` ([`9p.md`](9p.md)): a read that
waits for the next frame would hold up every other request on the mount.

For stage a the same tool shows `/dev/screen/text` (and colours from a
`/dev/screen/cells` file if wanted), which is enough to develop the
console's colour and layout. A board with **no panel** registers a null
panel: the draw device runs, the PC is its only screen. That is the first
target on the Teensy and in QEMU.

This is not Plan 9's drawterm, which works the other way round (the
terminal provides `/dev/draw` to programs on a CPU server) and speaks the
binary draw protocol. Implementing Plan 9's `/dev/draw` (images, screens,
layers; `libmemdraw`, `libmemlayer`, `devdraw`) would make Plan 9 programs
and drawterm usable, at the price of server-side images in RAM and a large
client library; that is not recommended for this hardware and can be
reconsidered once PSRAM exists.

### 4.7 The stages in one table

| Stage | Delivers | Needs first | Days | RAM / flash |
|--|--|--|--|--|
| a | Console on the ST7796 (80 x 24, colour), CardKB as the console's keyboard, `/dev/screen/*`, PC text mirror | LPSPI 16-bit, LPI2C registered | 11-13 | ~8 KB / ~15 KB |
| b | `/dev/draw` (scene grammar, bands, damage), touch, `/dev/draw/event`, `hmscreen.py` | stage a | 14-15 | ~35 KB / ~30 KB |
| c | `wm`, windows, terminal window, toolkit, two apps | stage b, **PSRAM driver** | 25-35 | `wm` 60-100 KB in the arena, clients 30-60 KB each, a second shell 313 KB (PSRAM) |

## 5. Licences

Hamnix Micro is AGPL-3.0-or-later and records every copied file in
[`PROVENANCE.md`](PROVENANCE.md).

| Item | Licence found | Can it be copied here? |
|--|--|--|
| Hamnix source (`lib/hamscene.ad`, app cores, any file adapted) | GPL-3.0-or-later (`~/Projects/Hamnix/LICENSE`, David Hamner's project; the file's copyright line still reads "2024-2025 Pynux Contributors", its predecessor) | **Yes**, as the files already taken (GPLv3 section 13). Each one gets its origin header and a row in `PROVENANCE.md` at commit `1c5d976a` |
| `drivers/video/console/fb_font_8x16.S` (the 8x16 VGA font) | Its header: "Derived from Linux's lib/fonts/font_8x16.c (VGA ROM 8x16 font, GPL-2.0)" (`:4-8`). That Linux file is GPL-2.0-only, which cannot be combined with (A)GPL-3.0 | **No.** The argument that a typeface bitmap is not copyrightable holds in the US, not everywhere, and the file itself says GPL-2.0 |
| `fonts/hamnix-mono-8x16.bdf`, `lib/hamui_host_font.ad`, the `_font_hex` table in `user/hamUId.ad` | `fonts/README.md` says public domain (IBM VGA ROM shapes); the generator takes the data from `user/hamUId.ad` (`scripts/gen_bdf_fonts.py:1-40`), whose own origin is not recorded | **Not without tracing the data.** Treat as the Linux font above until shown otherwise |
| `fonts/hamnix-sans-6x10.bdf`, `hamnix-serif-6x12.bdf` | Generated from a stencil table in `scripts/gen_bdf_fonts.py` (David's code; declared public domain) | Yes; but they are crude 5x7 shapes, not a good terminal font |
| `fonts/dejavu-*.ttf` | Bitstream Vera licence with DejaVu's changes in the public domain: free to use, modify, embed and redistribute; the copyright and licence notice must accompany the fonts; modified versions may not be called "Bitstream" or "Vera"; the fonts may not be sold by themselves. **Hamnix does not ship the licence text** beside them | Yes, if the upstream licence file is fetched from DejaVu and kept beside them (as `third_party/font8x8/LICENSE` is). Only if anti-aliased type is wanted (stage c) |
| `third_party/font8x8` (already here) | Public domain (Daniel Hepper; sources Marcel Sondaar and IBM's VGA fonts) | Already used |
| Proposed: X11 misc-fixed **6x13** (Markus Kuhn's ucs-fonts / xorg `font-misc-misc`) | Public domain ("Public domain font. Share and enjoy.") | Yes. Record upstream, commit and sha256 in `third_party/` as for font8x8; check the statement in the exact file fetched |
| Alternatives: Spleen (6x12, 8x16), Terminus | BSD-2-Clause; SIL OFL 1.1 | Yes; OFL fonts stay under OFL inside an AGPL tree (the OFL allows bundling with software) |

Convert whichever bitmap font is chosen at build time into a constant table
in flash (a script beside `tests/display/panel2png.py`), and let the tests
read the same table back to check the text on the screen, as milestone 4
does with font8x8.

## 6. Open points

- The SPI clock the panel takes reliably, and the LPSPI root for more than
  33 MHz: measured on the kit.
- The CardKB's codes for arrows, Fn and Sym combinations: read off the
  keyboard.
- Whether the panel module brings out TE.
- PSRAM chips on the ordered board (size, number), and FlexSPI2 timing.
- Whether eDMA can read the band buffer in ITCM or DTCM (reference manual).
- Landscape (80 x 24, no hardware scroll) or portrait (53 x 36, hardware
  scroll) for the console: decided with the handheld's layout.

