<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 Yevhenii Ponomar -->
# Outside apps in flick windows: the rio trick

Out of scope for the wasm/PLC work of 2026-12-21; noted for later. It is
the plan of `docs/flick-micro.md` section 4 and is listed there under "Not
done" (section 9: "Outside apps (the rio trick over `/srv/flick`): not
written").

**The idea.** flick serves `/srv/flick` (9P) with a directory per window
(`scene`, `ctl`, `event`) and starts an outside app with its window bound at
`/dev/draw` in the app's namespace. The app then runs inside flick, with
flick's status bar and gestures, and the same program runs unchanged
full-screen without flick, because it only ever sees a `/dev/draw`.

**What it takes.**

* A 9P file server inside flick (lib/9p has the protocol).
* Each window's display list translated and clipped into the one scene flick
  commits (flick already composes its own apps' lists this way).
* Input routed: touch in window coordinates to the focused window's
  `event`, keys likewise; flick keeps its edge gestures.
* `ctl` per window: `commit` to flick, not the panel; `timeout` per reader
  (today `/dev/draw`'s is the driver's one setting).

**Why it matters here.** The PLC HMI (`docs/plc.md`) would run beside
flick's apps, in the launcher and the open-apps switcher, with no change to
`lib/plcrt/hmi.c`.

See also: [flick-launcher-handoff.md](flick-launcher-handoff.md), the
smaller step.
