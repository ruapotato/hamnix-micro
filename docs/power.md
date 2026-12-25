<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Hamnix Micro power management

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status (2026-12-02): **no current has been measured on any board.** What
is measured is how often the processor wakes, which register values the
code leaves, and (on the Teensy's register models) the order of every
write. Every current below is an ESTIMATE from data sheets, and says so.

| Target | What runs | Checked how |
|--|--|--|
| Feather nRF52840 | REG1's DC/DC converter on; the 32 MHz crystal held only while USB has a supply; System ON sleep with the RTC tick (tickless idle, since 0.7); the CardKB poll backs off when no keyboard answers; `/dev/power/ctl` | **real board** (2026-12-02, section "Feather nRF52840"): DC/DC readback 1 and the system stable on it and on the LDO, 10.9 processor wake-ups a second at the shell (54 before), the crystal policy, every peripheral's ENABLE read back; Renode for the rest |
| Teensy 4.1 | the core clock in four levels (600, 396, 132, 24 MHz) chosen by the kernel's governor; GPT1 as the tick and the microsecond clock; tickless idle and WAIT mode in idle; by hand (2026-12-25, off at boot): the unused peripherals' clocks gated (`gate 1`), PLL2 off in long sleeps (`lpidle 1`); the panel's controller to sleep, the backlight on PWM, the touch panel in monitor mode; Flick dims and turns the screen off | **emulator only** (the parts have not arrived): register models that check the order of every write (`tests/imxrt/pwrtest.sh`, 41 checks), the kit test (14 checks on the screen's power), the whole kit system in QEMU (Flick's timeouts, 13 checks) |
| every board | the governor (`kernel/power.ad`) and `/dev/power/ctl` | QEMU kernel test (13 checks with a recorded four-level table) |

The scheduler's side of this is in [`handbook.md`](handbook.md),
sections 6.3 and 13. What needs the kit and a meter is the last section.

## Three levels

| Level | What stops | What wakes it | Who decides |
|--|--|--|--|
| **Idle** | the processor, and the periodic tick with it | any interrupt; the next timer that is due | the kernel, by itself, whenever nothing is runnable |
| **Suspend** | the whole system, scheduler included | a byte at the console, or a time; chosen by the caller. And the modem, when it rings or has a message (below) | a program: `suspend`, system call 520 |
| Off | everything, RAM included | reset or a pin | not implemented: it is a reboot |

## Idle: no tick while nothing runs

The scheduler's tick is 1 ms. Left running, it wakes an idle processor a
thousand times a second to find nothing to do. So when no thread is ready,
the idle thread (`kernel/sched/core.ad`, `_idle_main`):

1. masks interrupts with PRIMASK (an interrupt that becomes pending still
   ends the sleep, and is taken as soon as the mask is lifted, so nothing can
   slip in between the decision and the sleep);
2. looks up when the next timer is due (a sleeping thread, a timed wait);
3. asks the board to stop the tick until then: `board_tick_stop_for(ticks)`;
4. sleeps (`wfi`);
5. asks the board how many tick periods passed: `board_tick_resume()`, and
   moves the kernel's clock by that (`sched_ticks_skipped`), which also wakes
   whatever came due.

Timers still fire on exactly their tick, and the time stays right whether the
sleep ran its length or an interrupt ended it early.

| Board | How the tick is stopped |
|--|--|
| QEMU (`qemu-mps2`, `qemu-m4`) | SysTick is reloaded with the count up to the n-th tick, keeping its phase (`kernel/tickless.ad`); at most 0.67 s at a time (24 bits at 25 MHz) |
| Feather nRF52840 | RTC1's compare is aimed at the n-th tick; the chip sleeps in System ON with LFCLK and RTC1 running (`soc/nrf52/rtc.ad`); at most 60 s at a time |
| Teensy 4.1 | GPT1's compare is aimed at the n-th tick; it counts the 24 MHz oscillator (1 MHz after its prescaler), keeps counting in WAIT mode and wakes the chip from it (`soc/imxrt1062/gpt.ad`); at most 1000 s at a time. SysTick is not the tick any more: it stops with the core's clock in WAIT |

Two other things had to change, or the processor would not have slept:

- **Hamnix's shell and editor poll.** They wait for a key with `read_nb` +
  `yield` in a loop, and the shell waits for its foreground job with
  `waitpid_jc` + `yield`. On Hamnix that is cooperative scheduling; here it
  kept the processor at 100 % for ever. The kernel now turns the yield after
  16 empty polls in a row into a wait: until console input arrives, a pipe
  is written, a process ends, or 250 ms pass (`docs/syscalls.md`, `yield`).
  The sources are unchanged. An idle shell therefore wakes four times a
  second; that is the floor until the shell blocks in `read`.
- **The reaper thread** looked for work every 20 ms. It is woken when there
  is some, and otherwise looks once a second.

## Suspend

`suspend [SECONDS] [-n]`, or `sys_suspend(ms, sources)`: `sources` bit 0 = a
byte at the console wakes it, bit 1 = `ms` milliseconds, bit 2 = the modem
(with one of the other two; "The modem wakes it" below). The calling thread
stops the system with interrupts masked and hands over to the board
(`board_suspend`), which disables every interrupt except the wake sources at
the NVIC, sleeps, and reports why it woke and how long it was. The kernel
moves its clock by that time; timers that came due fire at once. The byte
that woke the system is not lost: its interrupt is taken on the way out.

| Board | Suspend |
|--|--|
| QEMU | SysTick is the only timer and has no low-power mode: it runs in the longest stretches it can count, only to keep the time (the processor wakes every 0.67 s). The modem (bit 2) is a byte on its line, UART3, on the M7 and M4 machines; the M33 machine ignores the bit |
| Feather nRF52840 | console is a wake source: UARTE0 keeps receiving, so the 32 MHz clock stays on. Console is not (`-n`): the receiver is stopped and the crystal released; only LFCLK and RTC1 run, and bytes sent meanwhile are lost. RTC1 wakes the processor every 128 s at most to be read before its 24 bits wrap. UNTESTED ON HARDWARE (`suspend` has not been run on the board) |
| Teensy 4.1 | not implemented (`-EINVAL`): it would be STOP mode, with the SNVS clock or the GPT to wake it and the erratum work that ARM power gating brings (ERR006223). Its sleep is the idle thread's WAIT mode (below), which any interrupt ends: the modem's ring line has one of its own since 2026-12-24 |

### The modem wakes it (2026-12-24, emulator only)

A phone that sleeps must not sleep through a call or a message. Until
this was built a suspended system did: `suspend 30 -n` with a call coming
in 2 s later ended by its timer 28 s after the phone began to ring
(`tests/phone/phone_test.py`, the run before the change).

Source bit 2 (value 4, `WAKE_RING`): the modem has something to say.
`suspend` asks for it always, with `-n` too, and says `woke: ring after N
ms`; a board that cannot do it ignores the bit, and the bit alone is no
wake source (the kernel wants the console or a time beside it, so that a
board without a modem cannot be put to sleep for ever).

| Board | What "the modem" is |
|--|--|
| QEMU M7, M4 | a byte on the modem's line (UART3, `/dev/eia2`). That line is polled, so its receive interrupt is nobody's: the board turns it on for the suspend alone and off again before interrupts are let in; the byte stays in the UART for the line's reader, and what the modem said is read as always (the call rings, the message is in the log). Any line the modem says by itself ends the sleep, not only a call's |
| Teensy 4.1 | the modem's **ring line** (RI: the card's pin 17 to Teensy pin 31, [`phone.md`](phone.md) 3a), which the module pulls low when a call or a message comes, before it says anything and also when it sleeps itself. Its falling edge is an interrupt (GPIO3's, IRQ 85; `rings` in `/dev/eia2ctl` counts them). Today that ends the idle thread's WAIT as every interrupt does, and so does the modem's first byte (LPUART5 keeps its clock in WAIT): nothing was missed there before either. The edge is for the day this board has a suspend: in STOP mode the UART's clock is off and a pin is what wakes the chip (GPIO3's interrupt left unmasked in the GPC) |

One thing the polled line taught: a byte that is **already in the UART**
when the suspend begins (the modem was in the middle of a line, the
reader had not looked yet) gets no interrupt any more, and the UART takes
no further byte until that one is read: the system slept through whatever
followed (in the test: 4 of 14 suspends begun under a 700-character line).
The board looks for it after turning the interrupt on, and such a suspend
ends at once, as woken by the modem. The same has to hold for any wake
source that is a level somebody else may already have taken note of: on
the Teensy a ring line that is already low when a suspend begins must end
it (written here for whoever builds that suspend; the edge alone would
not).

**The cost while nobody calls.** Nothing that can be shown: the Teensy's
ring pin had its pull-up before (100 kOhm to 3.3 V, the line's idle level:
no current through it), the interrupt is edge-triggered and asks for
nothing while the line rests (`rings 0` in the kit's phone session after
all its calls and messages, until the test moves the model's line: then
one for each time it comes on), and nothing polls. On the QEMU boards the UART's interrupt is on
only inside a suspend. What a meter would show on the board is not known.

What suspend does not do yet: switch off anything outside the chip (a
display's power, a radio), wake from a key matrix, or tell
drivers that it is happening. The hook has one place for each (`board_suspend`),
and no driver that would need it exists yet.

## A board's part

| Function | Purpose |
|--|--|
| `board_tick_stop_for(ticks)` | stop the periodic tick for up to `ticks` periods and arrange a wake-up at the end; 1 if done, 0 to keep the tick (then idle is an ordinary `wfi`) |
| `board_tick_resume()` | the tick periods that passed without a tick interrupt; restart the periodic tick |
| `board_suspend(ms, sources, res)` | sleep until a wake source fires; returns the source, `res[0]` = tick periods that passed, `res[1]` = times the processor woke; 0 = not supported |
| `board_cpu_levels()`, `board_cpu_level_hz(i)` | how many core clock levels, and each one's clock, fastest first (one on QEMU and the Feather) |
| `board_cpu_set_level(i)` | switch (interrupts off); the new clock, 0 if refused |
| `board_power_text(buf, cap, util)` | the board's own lines of `/dev/power/ctl` (readbacks, the current estimate) |
| `board_power_ctl(msg, n)` | the board's own words there; -2 when a word is not its own |

## Looking at it: `/dev/power/ctl`

`cat /dev/power/ctl` (the same text as `/proc/power`) shows the idle and
wake-up counters, then the clock (`cpu_hz`, `cpu_level`, `cpu_util_pct`:
how busy the last 20 ms were, `cpu_ms_<MHz>`: time spent at each level),
then the board's own lines (below). `idle_permille` is the idle residency
since start. `idlestat [SECONDS] [-p]` samples the counters across a sleep
and prints rates (`-p`: with the periodic tick left on, for comparison).
`cat /proc/uptime` gives seconds up and seconds idle.

Written words:

| Word | Meaning |
|--|--|
| `tickless 0`, `tickless 1` | keep the periodic tick while idle, or stop it (default) |
| `cpu auto` | the governor chooses the level (default) |
| `cpu MHZ` | pinned to the slowest level of at least MHZ; refused if there is none |
| `cpu floor MHZ` | the governor never goes below MHZ (0: no floor); also `power_cpu_floor(hz)` for drivers |
| `wait 0`, `wait 1` | Teensy: WAIT mode in the idle thread's long sleeps off, or on (default) |
| `lpidle 0`, `lpidle 1` | Teensy: the system PLL (PLL2) left on (default), or switched off for the idle thread's long sleeps and back before anything else runs ("PLL2 off in long sleeps" below). Never run on the board |
| `gate 0`, `gate 1` | Teensy: the clocks of the 56 peripherals this system never uses, as they were (default), or off (`soc/imxrt1062/ccgate.ad`: the unused UARTs, SPIs and I2Cs, CAN, the ADCs and comparators, the timers, FlexIO, the camera and LCD blocks, Ethernet, SPDIF, the second card slot); `gate:` and `ccgr:` (the eight CCGR words) in the read. Never run on the board: a `gate 1` that stops the console is undone by a power cycle |
| `measure` | Teensy: each clock level's core clock counted again (`measured_hz_*`; 40 ms with interrupts off) |
| `loader` | Teensy: restart into PJRC's bootloader for `teensy_loader_cli` (BKPT #251; [`boards/teensy41-first-boot.md`](boards/teensy41-first-boot.md)); QEMU: the same breakpoint, which ends in the fault report |
| `dcdc 0`, `dcdc 1` | Feather: REG1 on its LDO, or its DC/DC converter (default) |
| `hfxo auto`, `hfxo on`, `hfxo off` | Feather: the 32 MHz crystal held while USB has a supply (default), always, or never (refused while USB has a supply) |

## The CPU clock: the governor

`kernel/power.ad`. A board with more than one core clock level (the
Teensy 4.1) gets them switched by the kernel:

* after every tick and every stretch without ticks it measures how busy
  the processor was over the last 20 ticks (the idle thread's share of
  them), and picks **the slowest level at which that work would have kept
  the processor about 60 % busy**; 90 % busy or more goes to the fastest
  level at once;
* before the idle thread sleeps for 100 ticks or more, the slowest level
  (a sleeping processor gains nothing from a fast clock, and on the RT1062
  the ARM PLL and the buses keep drawing current in WAIT);
* never below a floor that a driver asks for (`power_cpu_floor(hz)`, 0 to
  give it back) or that `cpu floor MHZ` sets; `cpu MHZ` pins a level.

The switch runs with interrupts off, in the tick or the idle thread. On the
Teensy a change costs a PLL lock (tens of microseconds by NXP's lock-time
figure; not measured) when it goes to or from 600 or 396 MHz, and a DCDC
settling when the voltage rises. The QEMU kernel test checks the picks and
a live run against a recorded four-level table (busy loop: the fastest; a
300 ms sleep: the slowest; busy again within 60 ms; pinned; a floor).

## Teensy 4.1: clock levels

`soc/imxrt1062/clock.ad`, after PJRC's `set_arm_clock()`
(`teensy4/clockspeed.c`): the voltage is raised before a faster clock and
lowered after a slower one (DCDC_REG3.TRG, then STS_DC_OK); the core is
moved to PERIPH_CLK2 = the 24 MHz oscillator while the ARM PLL and the
dividers change; each mux and divider waits for its CDHIPR handshake bit;
the ARM PLL is selected again only after LOCK.

| Level | Source | Dividers | IPG | Core voltage |
|--|--|--|--|--|
| 600 MHz | ARM PLL 1200 MHz | ARM / 2, AHB / 1 | / 4 = 150 MHz | 1250 mV |
| 396 MHz | ARM PLL 792 MHz | ARM / 2 | / 3 = 132 MHz | 1150 mV |
| 132 MHz | PLL2 528 MHz, the ARM PLL OFF | AHB / 4 | / 1 = 132 MHz | 1150 mV |
| 24 MHz | the oscillator, the ARM PLL OFF | AHB / 1 | / 1 = 24 MHz | 950 mV |

Voltages: the data sheet's minimum for the clock (IMXRT1060CEC table 10:
1.25 V overdrive at 600 MHz, 1.15 V at 528 and at 132 MHz, 0.925 V at 24
MHz) and PJRC's settings (1250 mV above 528 MHz, 950 mV at 24 MHz; PJRC
also runs 132 to 240 MHz below 1.15 V, which the data sheet does not
allow, so this does not). The two slow levels leave the ARM PLL off, unlike
PJRC's: the PLLs are on VDD_HIGH_IN, 20.4 mA with the ARM PLL running in
AN12245's measurements.

At boot the report prints the clocks the boot ROM left, then the core goes
through every level, each **measured** against SysTick's 100 kHz reference
(DWT cycles per millisecond), and stays at 600 MHz:

```
clock levels, measured (DWT cycles per SysTick ms): 6000 3960 1320 240 (x 0.1 MHz); core at 1250 mV
```

(The numbers shown are what a correct board must print; the line has never
run.) The core clock is changed only when FlexSPI's clock root does not
follow it (`FLEXSPI_CLK_SEL` 1 to 3: the boot ROM's setting on the board is
not known; with 0 the board keeps one level and says so), and PERIPH_CLK2
is on the oscillator or not selected. The register models check, on every
write: voltage before frequency, no change to a clock in use, PERIPH_CLK2's
source changed only while it is not selected, handshakes awaited, the PLL
locked before it is selected, IPG never above 150 MHz and AHB never above
600 MHz; and that each change lands on its frequency by soc.ad's decoding
and by the model's own. A PLL that never locks leaves the core on the
oscillator at 950 mV, the time-out counted.

### Which peripheral runs from which clock (Teensy 4.1)

| Peripheral | Clock root | Follows the core clock? |
|--|--|--|
| LPUART6 (console), LPI2C1 (CardKB, touch) | the 24 MHz oscillator / 1 | no |
| GPT1 (tick, delays), PIT | PERCLK = the oscillator / 1 (set at boot, as PJRC's start-up) | no |
| LPSPI3 (panel), LPSPI4 | PLL2 / 4 = 132 MHz | no |
| uSDHC1 (microSD) | PLL2 PFD0 / 2 | no |
| FlexSPI (the program flash) | whatever the boot ROM chose; refused if it is the core's | must not |
| FlexSPI2 (PSRAM) | as `soc/imxrt1062/psram.ad` sets it | no |
| SAI3 / MQS (audio, `soc/imxrt1062/mqs.ad`) | PLL4, the audio PLL | no |
| FlexPWM1 (backlight) | IPG | **yes**: its frequency, not its duty (20 kHz at 150 MHz IPG, 3.2 kHz at 24 MHz) |
| every peripheral's registers | IPG (the bus) | yes, which only changes how fast a register access is |

Delays (`soc/imxrt/delay.ad`) count GPT1's microseconds once the tick has
started; before that, core cycles at 600 MHz (always long enough).

**The counter's wrap** (fixed 2026-12-07; it had not been reached on the
board): GPT1's count goes round every 71.6 minutes, CYCCNT every 7 s at
600 MHz. A distance between two counts is their `uint32` difference,
which wraps at 32 bits as in C (Adder since 2026-12-07; until then it was a
64-bit word, `2^64 - k` when the count went round, and the code cut it with
`cast[uint32]`). Before, the
tick handler (`_catch_up`) counted about 1.27 billion ticks at the wrap (the
kernel's clock jumping two weeks), and a delay that straddled it spun until
the count came round to its start again (71.6 minutes), because the
compiler also took the reference clock's result (a call through a
`Fn[uint32]`) as signed, an Adder bug now fixed. `tests/imxrt/pwrtest.sh`
runs the tick across the wrap; the USB system test runs `delay_us` across
its clock's wrap at boot.

**For the audio work (fw-audio):** this code never touches PLL4, PLL3 or
the SAI/MQS roots. The SAI's register bus is IPG and follows the core
clock; its bit clock does not. If decoding needs a minimum clock, call
`power_cpu_floor(hz)` (kernel/power.ad) while playing and `power_cpu_floor(0)`
after; without it the governor goes by load, which decoding counts as.
(Done, 2026-12-02: the sound output holds a 132 MHz floor while it runs and
gives it back when it stops; its DMA is IRQ 0: [`audio.md`](audio.md), A.2.)
GPT1 is IRQ 100 in `boards/teensy41/vectors.S`; the `.rept` blocks around
it were split, and the checker (`tests/imxrt/check_regs.py`) now expands the
table and checks each named handler's IRQ number, so a SAI entry can be
added the same way.

## Teensy 4.1: WAIT mode in idle

`soc/imxrt1062/lpm.ad`. When the idle thread sleeps with the tick stopped,
CCM_CLPCR is set to WAIT for that WFI and back to RUN after it: the CCM
then gates the ARM clock at its source; the PLLs, the oscillator and the
peripherals (their gates set to 3, "on in run and wait") keep running, so
nothing has to be restored. The GPC wakes it on any interrupt it does not
mask: IRQ 0 to 31 always (the console's LPUART6 is 25), and every other
one is unmasked but the erratum's IRQ 41, so whatever would end a plain
WFI ends WAIT (an audio driver waiting for its SAI or DMA interrupt needs
nothing of its own). The modem's ring line is IRQ 85 (GPIO3, pins 16 to
31): unmasked like the rest ("The modem wakes it" above).
`/dev/power/ctl` counts `wait_entries`, and since 2026-12-25 where the
idle thread's long sleeps went: `wait_ms` (tick periods slept in WAIT) and
`wfi_ms` (in a plain WFI, with `wait 0`); `plls_on` names the PLLs whose
registers say they are powered (`sys usb1` is what an idle Teensy should
show; `arm` beside them while the core is above 132 MHz; `audio` while
sound plays). `wait 0` turns WAIT off for comparison.

Errata (IMXRT1060CE, rev 1.3 / B rev 1.1):

* **ERR050143** (CCM: low-power mode entered before the CPU's WFI when the
  sequence is wrong; formerly ERR007265): worked around as NXP says: IRQ 41
  (GPR_IRQ) kept pending for ever with IOMUXC_GPR_GPR1.GINT (disabled in the
  NVIC), unmasked in the GPC just before CLPCR's LPM bits are set, masked
  right after. The other CLPCR bits are those of NXP's SDK for WAIT. The
  model fails a test when LPM is set with IRQ 41 masked.
* **ERR006223** (failure to resume from WAIT/STOP with power gating;
  workaround CCM_CCR.RBC_EN): does not apply, nothing is power gated.
* **ERR050235** (UART clock gate with CAN_CLK_SEL = 2): CAN's clock is not
  touched.

**Wake-up latency: not known.** Neither the data sheet nor AN12245 gives a
figure for WAIT exit (AN12245 only calls the deeper modes' exit "longer").
With the PLLs left running it is the CCM's clock restart; it has to be
measured (a pin toggled in the GPT handler against the compare's time).

## Teensy 4.1: PLL2 off in long sleeps (`lpidle 1`; 2026-12-25, register model only)

`soc/imxrt1062/lpidle.ad`. At its slowest level the core runs from the 24
MHz oscillator with the ARM PLL off, but two PLLs still run: PLL3 (USB1),
which the USB port needs and whose PFD0 clocks the flash the code runs
from (102.8 MHz on David's board), and **PLL2** (the system PLL, 528 MHz),
which only the panel's and the card's SPI, the card (uSDHC1, PFD0) and the
PSRAM (FlexSPI2) use: all driven by threads. The PLLs are the largest part
of an idle RT1062's current (IMXRT1060CEC table 13: 7.66 mA on VDD_HIGH_IN
with the system PLL alone, 0.31 mA with none and the regulators in their
weak mode), so with `lpidle 1` a sleep of 50 ticks or more at the 24 MHz
level goes like this, interrupts masked throughout:

1. FlexSPI2 into module stop; the clock gates of FlexSPI2, uSDHC1, LPSPI3
   and LPSPI4 off; PLL2's four PFDs gated; PLL2 bypassed, then powered
   down;
2. WAIT, as always;
3. PLL2 powered up, **LOCK waited for** (under 0.47 ms by the data sheet,
   table 16; timed: `lpidle_lock_us`), the bypass taken off, the PFDs'
   gates opened (the reference manual requires each to go 1 -> 0 after the
   lock), the four clock gates as they were, FlexSPI2 out of module stop
   and reset (NXP's order for a FlexSPI whose clock changed:
   `SwitchSystemClocks` in its `power_mode_switch` example). Then the tick
   is read and the system goes on.

It is refused, and the sleep is an ordinary one, when the sleep is short,
the core is not on the oscillator (sound playing keeps it at 132 MHz: so
never then), the flash is clocked from PLL2, PLL2 is not in its normal
state, the card or an SPI is in the middle of a command or the PSRAM's
controller is not idle: `lpidle_refused` counts each. USB is not touched:
its PLL stays, and its controller answers as before.

While the lock is waited for nothing else can run (every thread may touch
the PSRAM), and 0.47 ms is more than the 0.35 ms a UART's four-byte FIFO
holds at 115200 baud. The modem's UART is therefore polled in that wait
(its interrupt handler, called by hand: it only moves bytes to its ring).
The console's UART is not (its handler is the line discipline): text
pasted into a console that begins in such a sleep can lose a byte **if the
lock really takes more than 0.35 ms**; `lpidle_lock_us_max` says what it
took on the board. That, and nothing in the emulators, decides whether
this may be on by default.

If PLL2 does not lock again (tried twice): it stays bypassed, everything
on its main output runs from 24 MHz (the PSRAM and the SPIs, slowly), the
card's clock is gone (its commands time out), `lpidle` turns itself off,
`lpidle_lock_fails` counts, and the console says so.

What it saves is not known: the data sheet does not split VDD_HIGH_IN
between the PLLs, and PLL3 stays on. **The step after it was not built**:
PLL3 off as well, which is where the data sheet's "low power idle" (1.1
mA + 0.3 mA) is. It needs the flash's clock moved to the oscillator
(FLEXSPI_CLK_SEL 0 with SEMC's root on PERIPH_CLK, the switch made by code
in RAM with FlexSPI in module stop, as NXP's example does), the PSRAM's
clock moved too (FlexSPI2 has no oscillator source: it would run from the
bypassed PLL2), and USB given up for the time: with the cable in, which
is how this board is developed, it can never be entered, so it cannot be
tried where it would be watched. A wrong step there stops the flash under
the running code.

Tests: `tests/imxrt/pwrtest.sh` (62 checks): the model of PLL2, its PFDs
and its users' gates (`tests/imxrt/models/ccm_model.ad`) checks the order
of every write (no clock changed under an open gate, bypass before
power-down, bypass off only after LOCK, the PFDs opened after it, the
gates last); the refusals; a FlexSPI2 nobody set up; a PLL that never
locks. Four wrong orders put into the driver on purpose were each caught
(power-down before bypass, bypass off before the lock, PFDs not gated,
gates left open: 4 to 6 checks failed each).

## Teensy 4.1: a suspend with the screen off (the design; not built)

What `suspend` would be on this board, in the order it could be built.
Figures are the data sheet's (IMXRT1060CEC table 13), for the chip alone.

| Step | State | Chip, by the data sheet | Wakes it | Needs |
|--|--|--|--|--|
| today | WAIT at 24 MHz, PLL2 and PLL3 on | "system idle" is 4.04 + 7.66 mA with one PLL; this has two | any interrupt | |
| `lpidle 1` (built, off) | ... PLL2 off in long sleeps | less of the 7.66 mA; how much is not in the data sheet | any interrupt | the board's word on the lock's time |
| A | **low-power idle**: PLL3 off too, the flash on the oscillator, the regulators weak | 1.11 + 0.31 mA | any interrupt (WAIT) | below |
| B | **suspend**: STOP mode, the oscillator off, RAM kept | 0.19 + 0.03 mA ("suspend (DSM)": that row has the core power-gated and 64 KB kept; with all RAM kept and no power gating it is more, and not in the table) | only what the GPC sees without a clock | below |

**A, low-power idle.** Entered when the screen is off and has been for a
while, no sound, the card and the panel idle, and **no USB cable** (PLL3
is the USB PHY's: with the cable in, the level is not entered; a cable
plugged in must end it, which needs the VBUS detect interrupt). In RAM,
interrupts masked: FlexSPI (the flash) into module stop, its gate off,
SEMC's root to PERIPH_CLK and FLEXSPI_CLK_SEL to 0 with divider 1 (24
MHz: the W25Q64 reads at any clock below its 133), gate on, out of module
stop, software reset; then PLL3's PFDs gated, PLL3 bypassed and powered
down; PLL2 as `lpidle` does; the PSRAM's FlexSPI2 either stopped for the
whole stay (then nothing that lives in the PSRAM may run: flick, the
shell's block, the kernel's external heap: so the stay ends at the first
thread that is not the idle thread) or run from the bypassed PLL2 at 4.8
MHz. Leaving is the reverse, PLL3's lock (under 16 us) and PLL2's first.
What must be known first, on the board: that the flash reads at 24 MHz
with the boot header's sampling setting (`lpidle`'s way of finding out
does not apply: a failure here stops the code); the regulators' weak mode
and the RC oscillator are NXP's last 30 %: after everything else.

**B, suspend (`board_suspend`).** A's state, then STOP instead of WAIT.
The wake sources are the kernel's `WAKE_*` bits, each an interrupt the
GPC lets through with every clock off:

| Source | On this board | State |
|--|--|--|
| `WAKE_RING` (4): a call, a message | pin 31, GPIO3's interrupt (IRQ 85) | the interrupt exists (2026-12-24); a line already low when the suspend begins must end it at once (what the QEMU boards' suspend taught: "The modem wakes it"); afterwards phoned asks the call list and lists the store once, since the UART's first bytes are lost while the oscillator starts |
| `WAKE_TIMER` (2) | the SNVS clock's alarm (32 kHz, runs through STOP); GPT1 does not | `soc/imxrt1062/snvs.ad` reads and sets the clock; the alarm is not written |
| `WAKE_CONSOLE` (1) | the console's RX pin as a GPIO edge for the time of the suspend (its first byte only wakes); the USB console: not with the cable in | not written |
| a touch | the FT6336U's INT pin on a GPIO, the chip in monitor mode (0.22 mA) | not wired on the kit |
| a key | the CardKB has no interrupt line: a power key on a GPIO | no such key |

Kept and restored: all RAM stays (no power gating: ERR006223 does not
apply), so nothing of the kernel is saved; the clocks come back as in A;
the tick is restarted and the kernel's clock moved by the SNVS time that
passed (`sched_ticks_skipped`, as the QEMU boards do); sound must be off
(`audio_busy()`), the card and the panel idle, the modem left as it is
(its own sleep is `AT+QSCLK=1`, phoned's).

## Teensy 4.1: the screen

* **Panel**: `/dev/draw/ctl` `blank`: the backlight off, then the ST7796's
  DISPOFF and SLPIN, and 5 ms before any other command (data sheet V1.0);
  the controller's frame memory and serial interface keep working, so the
  picture is kept and may even be redrawn while off. `unblank`: SLPOUT, 120
  ms, DISPON, then the backlight: the old picture comes back without a
  pixel sent. The data sheet: 12 mA in normal mode, 25 uA asleep (not
  counting the backlight). The 120 ms waits sleep the thread once the
  scheduler runs.
* **Backlight**: pin 7 is FlexPWM1 submodule 3 channel B (ALT 6), 20 kHz,
  `backlight PERCENT` and `dim [PERCENT]` in `/dev/draw/ctl`. The panel
  module switches its LEDs (about 95 mA at full, LCDwiki's rating) with its
  own BSS138 MOSFET, the LED pin pulled up to 3.3 V on its board (the
  LCDwiki MSP3526 schematic these Hosyond modules copy), so the Teensy pin
  drives a gate and needs no transistor. If a module turns out to wire LED
  straight to 3.3 V, the LEDs cannot be dimmed without one added.
* **Touch**: while blank the FT6336U is put in its monitor mode
  (ID_G_PMODE = 1: 220 uA against 4.32 mA active, data sheet table 3-2)
  and polled every 100 ms instead of 20, so a touch still wakes the
  screen. Not hibernate (PMODE 3): only its reset line wakes it from
  that, and the kit does not wire it.
* **Keyboard**: the CardKB is polled every 100 ms while blank; with no
  keyboard answering for a second, every 250 ms (also on the Feather).
* **Flick**: no input for 30 s dims the screen to 15 %, 60 s turns it off
  (`flick -d DIM -o OFF`, seconds, 0 for never). A touch or a key turns it
  on and does nothing else; the next one acts. Flick draws nothing while
  the screen is off and wakes once a second. The console taking the screen
  back (Flick ended or killed) turns it on.

## Feather nRF52840

* **DC/DC (REG1)** on at boot: `power: REG1 DC/DC` in the boot report,
  `dcdc_reg1: 1` in `/dev/power/ctl`. The product specification forbids it
  without the LC filter on DCC/DEC4; the Feather's Raytac MDBT50Q-1MV2
  module has it inside ("RF (VDD) DC/DC inductor (Reg1) are already inside
  the module", Raytac spec ver. K, sections 3 and 8; Zephyr's board file for
  this Feather enables it too). Adafruit's bootloader and Arduino core leave
  the chip on the LDO. The PS's CoreMark figures at 64 MHz from flash:
  3.3 mA on DC/DC, 6.3 mA on the LDO. REG0 (VDDH) is not used on this board
  and not touched.
* **The 32 MHz crystal** is held only while USB has a supply (VBUS), or
  with `hfxo on`. Otherwise HFCLK runs from HFINT, which stops by itself
  when nothing needs it; the crystal costs its standby current (70 to 143
  uA, PS 5.4.4.2) for as long as it is held, asleep or not. The UART at
  115200 baud takes HFINT's error. `hfxo off` is refused while USB has a
  supply. A suspend that released it re-applies the policy afterwards.
* **Peripherals**: `/dev/power/ctl` reads back every peripheral's ENABLE.
  On the board: UARTE0 (the console) 8, TWIM0 6 (the CardKB's bus), USBD 1,
  **QSPI 1**, the rest 0. QSPI stays enabled because a norfs file system
  is mounted at `/n/flash` on the 2 MB flash. Deactivating it between uses
  (and the flash chip's deep power-down) is the next step, not taken here:
  a mistake in the flash driver could damage the files on it, and the PS
  gives no figure for an idle, enabled QSPI.
* **The console's receiver** stays on (it is the console; a byte that
  arrives while it is off is lost, which would break `hmflash.py` and 9P).
  `suspend -n` switches it off on request, as before.
* **Idle**: System ON with RTC1, tickless, as since 0.7. The CardKB's poll
  was the 20 ms wake-up: it backs off to 250 ms with no keyboard.
* **Errata checked** (nRF52840 errata, docs.nordicsemi.com): [89] (400 uA
  with TWIM/SPIM and GPIOTE) is fixed after Engineering A; [87] (an FPU
  interrupt pending wakes System ON idle) cannot end this idle's WFI,
  because the FPU's interrupt is disabled in the NVIC and WFI wakes only for
  enabled ones (the board's counters agree: 10.9 wake-ups a second);
  [246] (Rev 3: up to 350 uA extra after going to sleep; workaround: an
  undocumented register at 0x4007AC84 = 2 after reset) is NOT applied: the
  chip's revision on this Feather has not been read, and nrfx's own
  SystemInit (v2.11) does not apply it either. [195] (SPIM3) does not
  apply: SPIM3 is not used.

### Run on the real board (2026-12-02, the build of commit aebe106)

Installed with `hmflash.py` (trial, watchdog, confirmation: 83 s). Then:

```
dcdc_reg1:          1
hfclk_from_xtal:    1
hfxo_mode:          auto
hfxo_held:          1          (USB is attached: usb_state 3)
en_uarte0:          8
en_twim0:           6
en_qspi:            1
en_usbd:            1
cardkb_present:     0
cardkb_poll_ms:     250
hamsh$ idlestat 5
idlestat, tickless: 5002 ms, of them idle 4999
  processor wake-ups from sleep: 10.9 per second (55)
  tick interrupts taken:         0.5 per second (3)
```

Before (main, the same board, 3,384 s apart): 54 processor wake-ups a
second, the longest sleep 20 ms; after: 10.9, the longest 230 ms. `echo
hfxo off` was refused (USB attached); `dcdc 0` read back 0 and the system
ran programs on the LDO, `dcdc 1` read back 1; `cpu 600` was refused (one
level). Not tried on the board: HFINT as the console's clock (the board is
always on USB here, which holds the crystal), `suspend`.

## Estimates

Every figure here is from data sheets and application notes, **not
measured**; `/dev/power/ctl` computes the same model for the state the
system is in (`est_*` lines). Currents at the 3.3 V rail (the Teensy's
regulator is linear: the cell gives the same current).

| Part | Figure | Source |
|--|--|--|
| RT1062 running, DCDC_IN | 600 MHz 44.6 mA, 528 32.5, 132 11.8, 24 2.43 (396 interpolated: 25.6) | AN12245 rev 1 table 8 (code in place in flash) |
| RT1062 in WAIT, DCDC_IN | 5.65 mA, at most the running figure | AN12245 table 9, System Idle |
| RT1062 VDD_HIGH_IN | 20.4 mA with the ARM PLL; 7.66 mA with PLL2 and PLL3 only | AN12245 (600/528 rows); IMXRT1060CEC table 13 |
| ST7796S controller | 12 mA on, 0.025 mA asleep | ST7796S data sheet V1.0, 7.3 |
| Backlight | 95 mA at 100 %, times the PWM duty | LCDwiki MSP3526 |
| FT6336U | 4.32 mA active, 0.22 mA monitor | FT6336U data sheet table 3-2 |
| nRF52840 | 3.3 mA running (DC/DC), 6.3 mA (LDO); 3.16 uA System ON with RTC; crystal standby 80 uA | nRF52840 PS v1.8 |

Not counted anywhere: the Teensy's QSPI flash and PSRAM, the CardKB, the
audio amplifier and speaker, the regulators' own current, LEDs; on the
Feather the UART receiver (the PS gives no figure), USB, the NeoPixel.

**The hack tablet (Teensy 4.1 kit), with a 1,100 mAh usable cell:**

| Use | Assumed | Estimated current | Hours |
|--|--|--|--|
| Screen on, light use, backlight 100 % | core 90 % of the time at 24 MHz (asleep or not), 8 % at 132, 2 % at 600: 12 mA; panel 12; touch 4.3 | 123 mA | 9 |
| ... backlight 70 % | | 95 mA | 12 |
| ... backlight 50 % | | 76 mA | 14 |
| Screen off, audio playing | decoding ~15 % busy at 132 MHz (the governor's choice for that load): 14 mA; audio PLL and SAI ~1.5 mA (a guess); panel asleep, touch monitor 0.25 | 16 mA plus the amplifier and speaker | 69 without them; ~40 with 10 mA of amplifier and quiet speaker |
| Screen off, idle | 24 MHz, WAIT, the PLL2/PLL3 floor | 10.4 mA | 106 |

Against the goals: 10 h with the screen on needs at most 110 mA, which this
model meets below about 85 % backlight; 25 to 30 h of screen-off audio needs
at most 37 to 44 mA, met unless the amplifier and speaker take more than
about 20 mA on average. The largest single term the model cannot check is
VDD_HIGH_IN (the PLLs): it sets the 10 mA floor. Turning PLL2 and PLL3 off
while the screen is off (LPSPI and uSDHC1 are idle then; FlexSPI's root is
the open question) would reach AN12245's "low-power idle", 1.4 mA.

**Feather nRF52840 (the chip only):** at the shell, 99.9 % idle: about 85
uA with the crystal held (USB attached), about 5 uA with it released; the
board's own parts (regulator, NeoPixel, the UART receiver) are not in that.

## What only the kit and a meter can confirm

* Every current above, and so the battery hours: the core at each level,
  WAIT, the PLLs' share (VDD_HIGH_IN), the panel asleep, the backlight
  curve, the touch panel in monitor mode, the amplifier.
* That the boot ROM leaves FlexSPI on a root that does not follow the core
  (otherwise the Teensy keeps one level: the boot report says so), and the
  four measured level clocks of the boot report.
* The DCDC's settling and the PLL's lock times, and WAIT's wake-up latency.
* That the panel module's LED pin dims with PWM (the MOSFET), and the
  touch panel waking from monitor mode on a tap.
* That the CardKB keeps a key pressed while it is polled slowly.
* On the Feather: the current with DC/DC against LDO, with the crystal
  released, the UART receiver's share, the QSPI's.

## Measured (emulators)

All figures are counts of events, not current.

| Where | What | Tickless idle | Periodic tick |
|--|--|--|--|
| QEMU Cortex-M7, kernel test, instruction-counter clock | a thread sleeps 2000 ticks, nothing else runs | 0 tick interrupts, 5 wake-ups; an independent timer (CMSDK timer 0) measures 50,000,248 counts for the 50,000,000 of 2 s: 5 ppm | 2000 tick interrupts, 2000 wake-ups |
| QEMU Cortex-M7, shell session, real time | 3 s at the shell with `idlestat` asleep | about 5 wake-ups per second | about 1000 |
| Renode nRF52840 (the Feather image), shell session | the same | 6.6 wake-ups per second, 0.3 tick interrupts per second | 1000.3 |
| QEMU, kernel test | `suspend` 1500 ms by timer | clock moved 1500 ticks; the processor woke 3 times (SysTick's 0.67 s) | |
| Renode nRF52840 | `suspend 30`, a byte sent after 2 s | woke: console, after 2002 ms, the processor woken once | |
| Renode nRF52840 | `suspend 2 -n` (receiver off, crystal released) | woke: timer, after 2000 ms | |

The remaining wake-ups of an idle system are: the shell's poll (4 per
second), the reaper (1 per second), and on the Feather the LED heartbeat
thread (2 per second).

What the emulators cannot show: the currents themselves (the figures for
System ON sleep with the RTC running, and for the crystal oscillator and the
UARTE receiver, are in Nordic's product specification; none was looked up or
measured for this note), how long the crystal takes to come back, and
whether the first byte after a console wake is received intact. Those are
for the first board on the bench.
