<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# Outside apps in flick's launcher: full-screen handoff

Out of scope for the wasm/PLC work of 2026-12-21; noted for later.

**Today.** flick's home screen lists only its own apps (Terminal, System,
Clock, Calculator, Music, Audiobooks, Files, Editor, Phone, Messages), which
live in flick's process. A program that draws on `/dev/draw` (the PLC demo's
HMI, `docs/plc.md`) runs only with flick stopped (`init 3`), started from a
console shell. Started from flick's Terminal it would fight flick for the
screen: both commit to `/dev/draw`, both read `/dev/draw/event`, and the
HMI's `timeout 1` in `ctl` is the driver's one setting, flick's too.

**The idea.**

* flick reads a list of outside apps (e.g. `/etc/apps` or `/sd/apps/*`:
  name, icon, command line) and shows them as tiles beside its own.
* A tap starts the program; flick stops drawing and reading `event` while it
  runs, so the program owns the panel.
* When the program exits, flick draws again and takes the screen back.
* The PLC HMI needs no change.

**Where.** `user/progs/flick.ad` (Adder); a kit test (`tests/imxrt/kitsys.sh`
with a session) that taps the tile and photographs the PLC panel.

**Open point.** Going home while an app runs: flick keeps watching for an
edge swipe and ends the app (it must then share `event` with it), or the app
ends itself (the demo's `q`).

See also: [flick-windows-rio.md](flick-windows-rio.md), the larger step
that makes this one unneeded.
