<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- Copyright (C) 2026 David Hamner -->
# Hamnix Micro audio

> **The Feather nRF52840 is retired** (2026-12-05, [`decisions/2026-12-05-feather-legacy.md`](decisions/2026-12-05-feather-legacy.md)). What this page says about it is a record of what ran there; the files it names for it (`soc/nrf52/`, `tests/nrf52/`, `boards/feather_nrf52840/`, `tools/hmflash.py`, `make test-nrf52`) are in the tag `feather-legacy`.

Status (2026-12-02): **built for the Teensy 4.1 (the hack tablet, decision
0011) and tested in the emulator; never heard.** Sound leaves through the
i.MX RT1062's MQS on pins 12 (left) and 10 (right) into the tablet's
headphone jack. Part A is what was built and how it is tested; A.10 is
MP3 (added 2026-12-02: minimp3 ported to Adder, bit for bit against the C
in the emulator). A.11 is the mixer (added 2026-12-13: several players at
once, each open of `/dev/audio` a stream; emulator only), A.12 the design
of recording for v2's microphone (not built), A.13 a call's sound for
the phone (path A built 2026-12-23, emulator only; [`phone.md`](phone.md)). Part B, sections 1 to 6, is
the design note of 2026-11-27, kept as written (where the build went
another way, A.9 says so). The nRF52840 has no audio.

## Part A: what is built

### A.1 The path

```
FILE.wav --play (a process)--> write(/dev/audio) --> its stream's ring, 6144
frames (139 ms at 44.1 kHz; the first stream's in ITCM, others' in PSRAM)
--DMA interrupt, audio_fill: each stream's volume and fades, resampled to
the output's rate, summed in 32 bits, clipped (A.11)--> DMA double
buffer, 2 x 256 frames --eDMA channel 0, 16 bits a request--> SAI3 TDR0
(FIFO 32 words, a request at 1 or fewer) --> MQS --> PWM on pins 12 / 10
--> RC filter --> 3.5 mm jack
```

| Piece | File | |
|--|--|--|
| streams and their rings, the mixer, files, volumes, fades, underrun count | `drivers/audio/audio.ad` | board-independent; the board gives the first ring's memory and a sink (start(rate), stop()) |
| MQS sink: PLL4, SAI3, eDMA, the DC ramp, the interrupt | `soc/imxrt1062/mqs.ad` | the route and values of PJRC's `AudioOutputMQS` (Teensy Audio library, MIT; values, not code: [`PROVENANCE.md`](PROVENANCE.md)) |
| SAI transmitter, eDMA channel | `soc/imxrt/sai.ad`, `soc/imxrt/edma.ad` | the IP blocks the RT1062 and RT1170 share |
| wiring | `boards/teensy41/devices.ad` (pins, `/dev/audio`), `link.ld` (`__audio_mem_*`), `vectors.S` (IRQ 0 = `dma0_irq_handler`) | |
| player | `user/progs/play.ad` | `play [-q] [-o OUT] [-t MS] [-s PCT] FILE...`, `play -i` / `-x FILE...` |
| MP3 decoder | `lib/mp3/minimp3.ad`, `lib/mp3/tables.ad` | minimp3 (CC0) in Adder, A.10 |
| MP3 tags, length, seeking | `lib/mp3/probe.ad`, `lib/mp3/seek.ad` | ID3v2, Xing/VBRI, the frame index |
| Music app | `lib/flick/music.ad` | [`flick-micro.md`](flick-micro.md), section 6b |
| Audiobooks app | `lib/flick/books.ad`, `lib/flick/media.ad` | [`flick-micro.md`](flick-micro.md), section 6c |

The DMA moves the samples; the processor touches them once per block of
256 frames (5.8 ms at 44.1 kHz, 172 interrupts a second), in the interrupt.
Playback therefore never blocks the shell: `play x.wav &`, or `play` in a
terminal and go on with something else; a writer waits only while the ring
is full.

### A.2 The clock tree, and why the core clock does not matter

Every audio clock comes from the **audio PLL (PLL4)**, which runs from the
24 MHz crystal and from nothing else; no audio clock is derived from
ARM_CLK, AHB or IPG. Changing the core clock (PLL1, the AHB/IPG dividers:
the power work's clock scaling) does not move the sample rate.

```
24 MHz crystal
  -> PLL4 = 24 MHz x (DIV + NUM / DENOM), 648..1296 MHz; post divider /1,
     MISC2 audio divider /1
  -> CSCMR1.SAI3_CLK_SEL = 2 (PLL4)
  -> CS1CDR: SAI3 pre-divider n1 (4, or 8 below ~10 kHz), divider n2 (1..64)
  -> SAI3 MCLK = 256 fs (MSEL 1); also the MQS's hmclk (GPR2 MQS_CLK_DIV 0,
     oversampling 32, as PJRC's)
  -> bit clock MCLK / 8 = 32 fs (TCR2.DIV 3)
  -> frame = 2 words of 16 bits = fs
```

n2 = 1 + 648 MHz / (256 fs n1), PLL4 = 256 fs n1 n2, DIV = PLL4 / 24 MHz,
NUM = the remainder in Hz, DENOM = 24,000,000 (a 30-bit field): **every
integer rate from 8000 to 48000 Hz is exact** (44100: PLL4 677.376 MHz,
n1 4, n2 15, PJRC's dividers; 48000: 688.128 MHz, 4, 14; 8000: 655.36 MHz,
8, 40). PJRC uses DENOM 10000 and a rounded NUM. The SAI3, MQS and DMA
clock gates are set to 11 (on in run and wait modes), so a WFI idle does
not stop playback; a STOP-mode suspend would. The microphone's SAI1 divides
the same PLL4 by the same n1 and n2 (A.12): the rate is then the first
one's, and PLL4 is powered down by the last of the two. `audio_busy()` says when the
output runs; power code that wants STOP mode should not enter it then.
The eDMA and the SAI's registers run on the bus clocks (IPG), which follow
the core clock; at the slowest level (24 MHz) the DMA's 176 KB/s at
44.1 kHz is still a small load. With the power work merged (the kernel's
governor, 600/396/132/24 MHz, WAIT mode in idle: [`power.md`](power.md)):
PLL4 is never touched by it; WAIT is woken by the DMA interrupt (the GPC
masks only IRQ 41), so idle needs nothing from the audio driver; and while
the output runs `drivers/audio/audio.ad` holds `power_cpu_floor(132 MHz)`
(given back when the output stops, also when it stops by itself after the
idle time): decoding 44.1 kHz PCM is about 21 M instructions a second
(A.7), most of 24 MHz but 16 % of 132 MHz, the level the governor picks
for that load anyway; the floor spares the ring the governor's 20 ms to
notice. The kit tests run on QEMU's one clock level, so the floor's effect
on the Teensy is untried.

### A.3 Memory

| | Bytes | Where |
|--|--|--|
| DMA double buffer | 2,048 | ITCM 0x1000 (`__audio_mem_start`) |
| ring, 6144 frames (139 ms at 44.1 kHz) | 24,576 | ITCM, after it (to 0x7800); 2 KB of ITCM stay free: the first stream's |
| a further stream's ring (A.11) | 24,576 each, while it plays | a block of the program arena, PSRAM first (`palloc_in(..., PA_EXT)`); given back when the stream ends |
| driver state | about 1,100 (4 streams of 192 bytes; was 360) | DTCM .bss |
| kernel heap | **0** | (the heap is the scarce memory on this board: with the terminal open a 3 KB thread already made `cat` fail to load, so there is none) |
| kernel code (flash) | 20.1 KB (audio.ad 15.9 KB of it, was 7.4 KB before the mixer) | audio.ad, mqs.ad, sai.ad, edma.ad, the board's part |
| `play` | 40.2 KB of code (in place from flash: 7.1 KB WAV, the rest MP3 and its 9.6 KB of tables, and WSOLA); 71 KB of data and 8 KB of stack in the arena while it runs (was 21 KB): the MP3 decoder's 35.8 KB (A.10), WSOLA's 13.3 KB, the probe's and index walk's 5 KB, and the WAV path's 12 KB | |
| flick's Music app | 7.8 KB of code, 1.7 KB of data | |
| flick's Audiobooks app | about 14 KB of code, 11.5 KB of data (lists, chapters, a 2 KB listing buffer, the shared probe's 5.4 KB) | flick's block: 40 KB |
| 12 icons | 3.9 KB of flash | |

ITCM was otherwise unused. The eDMA reaches the TCMs through the core's AHB
slave port; that it reads **ITCM** correctly has not been tried on a chip.
If it does not, the ring moves to DTCM by giving `audio_init` and
`mqs_init` a static array instead (costs 26 KB of kernel heap) or to OCRAM.
Nothing is cached (Hamnix Micro runs with the D-cache off); if the D-cache
is ever turned on, the DMA buffer must stay out of it (ITCM/DTCM are never
cached).

### A.4 The files

`/dev/audio` takes PCM, signed 16-bit little-endian, stereo interleaved, at
its stream's rate: **every open of the file is a stream** (A.11), and up
to four play at once. `/dev/audioctl` reads a line per item, then a line
per stream, oldest first:

```
state playing          (playing, paused, idle: running on silence, off)
rate 44100             (the output's rate the clocks make, read back from the registers)
vol 60                 (the master volume)
buffer 6144 queued 3172 low 1536     (a ring's frames; the most queued in a stream; the least any open stream had left)
played 441000          (frames sent with sound in them, since boot)
underruns 0 silence 0
irqs 1723 errors 0 starts 1
title A long tone      (the oldest stream's that has one, else the last set)
streams 2
stream 7 pid 31 rate 22050 vol 100 state playing queued 3172 low 1536 played 88200 underruns 0 title A long tone
stream 9 pid 40 rate 44100 vol 100 state playing queued 2300 low 2300 played 2992 underruns 0 title 
```

and takes one command a line:

| Command | Does |
|--|--|
| `rate 8000..48000` | the rate of the writing process's streams, from its next sample on (samples of the old rate queued in a stream play out first), and of those it opens later; also the rate of a stream whose writer set none (`echo rate 22050 > /dev/audioctl; cat x.raw > /dev/audio` as before) |
| `rate N mix` | the same rate, for a short sound to be mixed into whatever the output does (flick's chime and ring; since 2026-12-16, emulator only): its writer never waits for the output. A plain `rate N` stops an output that runs at another rate with nothing playing, so that it starts again at N, and waits for the sink's ramp down (0.1 s on MQS); a `mix` sound is resampled to the rate the output has instead, also while the output still ramps down after its idle time (the sink then turns its ramp round: `mqs_start` at the rate it runs at). A plain `rate N` takes it back |
| `title TEXT` | the same way: the writing process's streams |
| `vol 0..100` | the master volume (a square law: 50 is -12 dB) |
| `pause`, `resume`, `flush` | every stream (a stream opened after a pause plays: a notification while Music is paused is heard) |
| `stream ID vol N`, `stream ID pause`, `resume`, `flush` | one stream, ID from the read |
| `gain 0..100` | the microphone's gain (A.12; a square law: 100 is x 64) |
| `ring N` | the ring of the writing process's next reader of `/dev/audio`, in samples: a power of two, 4096..524288 (the default is 32768, 0.74 s at 44100 Hz; less is given when memory is short). `rec` asks for 262144 (2026-12-24, emulator only) |
| `idle MS` | how long the output runs on silence before it is switched off (default 2000) |

Read, `/dev/audio` is the microphone, and audioctl's last lines are its
(A.12).

In the Plan 9 way it needs no program: `echo vol 40 > /dev/audioctl`,
`cat x.raw > /dev/audio`, and two `cat`s at once mix.

- **Starting.** The output starts after a write of 256 frames or more (a
  player's blocks), or once a quarter of the ring is queued (`cat` writes
  32 frames at a time; starting on the first of them ran dry at once), or
  when audioctl is read or written. There is no timer for a short sound
  written in small pieces: a thread for it would cost kernel heap.
- **Underruns** play silence and are counted, for the stream and the
  device: an underrun is a silence after which more of the same stream
  is played (its writer was late); `silence` counts its frames. A stream
  with nothing playing (just begun, or run dry) is not started on less
  than a block (256 frames): it waits for a block's worth, for its end, or
  two blocks, whichever comes first. A writer that comes in small pieces
  (`cat`: 32 frames; hamsh's `file.write`: 64) would else have its first
  pieces played in a block of their own, silence after them, whenever the
  sink's interrupt falls between two of them: a click, and a second
  underrun of under a block (found 2026-12-14: the kit test's underrun
  part counted 2 underruns in 2 of 24 runs, 192 and 64 frames of the
  second half played first, then 64 and 192 frames of silence). A stream
  (re)begins with its first write or with a `rate`, `flush` or `title`
  command (every player writes them first), so the end of one file and the
  start of the next is not an underrun, and neither is the end of one
  program's stream and the start of another's.
- **Fades.** The gain moves at most a quarter of full scale per block: a
  start of the output, a resume, a pause and a volume change fade over up
  to 4 blocks (23 ms); pause fades out and then holds the ring; a flush
  fades the stream out within one block (5.8 ms) and then drops what it
  had queued. A stream that joins the running output comes in at its own
  first sample (unfaded: so a file goes out bit for bit) and leaves with
  its last.
- **Clicks at start and stop** (A.8): the MQS driver ramps the pins' DC
  level from 0 V to the middle (1.65 V) over 0.1 s before the first sample,
  and back before switching off.

### A.5 play

`play [-q] [-o OUT] [-t MS] [-s PCT] FILE...` plays WAV PCM 8-bit
(unsigned) and 16-bit, mono or stereo, IMA ADPCM (WAV format 0x11, 4 bits
a sample: a file a quarter the size of 16-bit PCM), mono or stereo, and MP3
(MPEG-1, 2 and 2.5 Layer III, CBR and VBR, mono and stereo: A.10). Mono is
doubled. Rates from 8000 to 48000 Hz go out as they are (the PLL makes
them exactly); a WAV file from 4000 to 192000 Hz outside that is resampled
to the nearest end (48000 or 8000 Hz) by linear interpolation (no filter);
others, 24/32-bit, float, other codecs, Layer I/II and more than two
channels are refused with a message and status 1. A file that is not
RIFF/WAVE is MP3 if an ID3v2 tag or two MPEG audio frames in a row are in
it. It writes `rate`, then `title` (an MP3's ID3 "artist - title", or the
file name without directory and extension), then the samples in blocks of
1024 frames. `-o OUT` writes the samples to a file instead, as fast as they
decode.

- `-t MS` starts MS milliseconds in, to the sample: WAV by seeking (an
  ADPCM block, then the samples before MS dropped); MP3 by the frame index
  (A.10), decoding from 10 frames before the frame (the bit reservoir and
  the filter banks fill) and dropping what comes before MS. The samples
  from there on are those of a decode from the start, bit for bit (tested).
- `-s PCT` plays at PCT % of the speed, 50 to 200, the pitch kept: WSOLA
  (waveform-similarity overlap-add) with 20 ms Hann-windowed segments put
  down every 10 ms, each taken from where the speed says, moved by up to
  8 ms to where it best continues the one before (normalised
  cross-correlation of the channels' sum, every 4th frame, every 2nd lag).
  Not with a resampled WAV. For speech (audiobooks) it is the usual method;
  for music with strong transients it can smear them slightly.
- `-i` prints the format, length and tags (ID3 title, artist, album, and
  the chapters of CHAP frames: every one, by its start, then its place in
  the tag, with its title's first 63 characters; until 2026-12-17 the
  tag's first 32 and 31 characters, emulator only) instead of playing; `-x` writes an MP3's
  index and prints its number of frames.

### A.6 Tests (all in `make test-teensy`, no board)

| Test | What it shows |
|--|--|
| `tests/imxrt/check_regs.py` | every SAI, eDMA, DMAMUX, CCM, CCM_ANALOG (PLL4) and GPR constant against NXP's `MIMXRT1062.h`, the DMA channel's vector, the DMAMUX source number (the checker now reads the TCD array and the request enum too) |
| `tests/imxrt/check_pins.py` | pins 10 and 12: `IOMUXC_GPIO_B0_00_MQS_RIGHT` / `B0_01_MQS_LEFT` |
| `drvtest` (register models) | the PLL4 plan for 8000..48000 Hz; 44.1 kHz = PJRC's dividers; the driver's reading of the clock registers and the **SAI model's own arithmetic** agree exactly at 44100, 48000, 22050, 8000 Hz; GPR1/GPR2, the gates, the SAI set-up and the eDMA TCD; the DC ramp up (18 blocks), 4096 frames through eDMA + SAI models in order with both channels in place and one interrupt a half buffer, the FIFO never empty; the ramp down to 0 V and the switch-off; stop |
| `kitsys` (the whole system in QEMU) | the real driver and `play` against the SAI3/eDMA models (`tests/imxrt/models/sai_model.ad`, `edma_model.ad`), the SAI model clocked by QEMU's TIMER0 at the rate the registers make, every frame it sends captured to a file through a UART; `tests/imxrt/audio_check.py` checks: 44.1 kHz 16-bit stereo (a marker of 4096 frames whose every sample differs, then a second of 1000 Hz left / 441 Hz right) **bit for bit**; IMA ADPCM stereo bit for bit against a Python decoder; 22.05 kHz 8-bit mono bit for bit; 96 kHz resampled to 48 kHz (the tone's frequency); the rate of each from the clock registers, exactly; no FIFO underflow, every DMA request served; an underrun forced with `cat` (both halves whole, silence between, exactly one underrun counted); the DC ramp at the start; refusals (24-bit, a missing file, rate 96000); the output off after the idle time |
| `kitsys` Music | 16 checks of frames and of `/dev/audioctl`: the list (long names), playing, home with the sound going on, the now-playing card, pause from the card, volume, next, playing on by itself, skipping a refused file, closing stops it ([`flick-micro.md`](flick-micro.md), 6b; frames in `docs/img/flick-music*.png`) |
| `kitsys` MP3 | four MP3s captured from the SAI3 model (MPEG-1 44.1 kHz joint stereo 128 kbps with an ID3 tag, MPEG-1 48 kHz plain stereo 160 kbps, MPEG-2 22.05 kHz mono VBR with a Xing header, MPEG-2.5 8 kHz mono) **bit for bit against minimp3 itself** compiled on the host (`tests/imxrt/mp3ref.c`, the same two macros, started where play starts), from the end of the output's fade-in to the end of the file, and play's frame count equal to the reference's; `play -t 1000` the same against the reference from 1 s on (so the start is to the sample); the rate from the clock registers; `play -i` (tags, chapters). The pass mark is bit-exact or at least 90 dB SNR; it is bit-exact. The MP3s are encoded in the test by the host's ffmpeg with libmp3lame (`tests/imxrt/mp3_gen.py`) or, without it, taken from `tests/imxrt/mp3vec/` (80 KB, synthetic, made the same way) |
| `kitsys` play -s | `play -s 150` on the 44.1 kHz stereo MP3: two thirds of the frames (within 2 %), the left tone still 1000 Hz and the right 441 Hz (WSOLA keeps the pitch) |
| `kitsys` Audiobooks | 37 checks: [`flick-micro.md`](flick-micro.md), 6c |
| `kitsys` mixer (A.11) | three streams (`play`s of 44.1 kHz noise) started one after another: every captured frame their exact sum, through one, two, three, two and one streams; two loud ones: the sum clipped to 16 bits; master `vol 50` and `stream ID vol 50` on a resampled 22.05 kHz stream while it plays, then `stream ID pause`: each at its gain exactly, then silence; a 22.05 kHz `play` over a 44.1 kHz one: the frames equal to the interpolation computed in Python; no underrun added; `/dev/audioctl`'s stream lines; flick's notification chime over Music (part `notify`: its two notes over the music's tone) |
| `drvtest`, `kitrec` and `kitcall` | the microphone (A.12) and a call's sound (A.13) |
| `tests/imxrt/audioload.sh` | the costs below, under `-icount` |

The data paths that matter (DMA half buffers, the ring's wrap, the
player's writes) are covered by the bit-for-bit checks: a lost, doubled or
swapped frame anywhere would fail them. What the models cannot show: the
analogue side, real bus timing, the eDMA reading ITCM, and anything the
models and the driver both get wrong in the same way (they are the same
reading of the reference manual and PJRC's code; the rate arithmetic at
least is computed twice, independently).

### A.7 CPU load

Counted in instructions under QEMU's `-icount shift=0` (`tests/imxrt/
audioload.sh`), turned into a share of a 600 MHz core at one instruction a
cycle (the M7 often does better; flash wait states and cache misses
worse): estimates, not measurements on the chip.

| Work | Instructions | At 600 MHz |
|--|--|--|
| `play`, 44.1 kHz 16-bit stereo PCM (read, parse, convert, write) | 19.2 M a second of sound | 3.2 % |
| `play`, 44.1 kHz IMA ADPCM stereo | 8.0 M a second | 1.3 % |
| `play`, 22.05 kHz 8-bit mono PCM | 1.7 M a second | 0.3 % |
| `play`, 96 kHz 16-bit mono, resampled to 48 kHz | 18.4 M a second | 3.1 % |
| `play`, MP3 44.1 kHz joint stereo 128 kbps | 27.9 M a second | 4.7 % |
| `play`, MP3 48 kHz stereo 160 kbps | 31.0 M a second | 5.2 % |
| `play`, MP3 22.05 kHz mono VBR | 12.1 M a second | 2.0 % |
| `play`, MP3 8 kHz mono 16 kbps | 5.2 M a second | 0.9 % |
| `play`, MP3 8 kHz mono 8 kbps (an audiobook chapter, 40 s) | 4.0 M a second | 0.7 % |
| `play -t 39000` into that chapter: the index written (555 frames walked) and the last second decoded | 11 M, once; 7 M with the index there | |
| interrupt (`audio_fill`), vol 100 (gain 1: a copy) | 6,169 a block of 256 frames, 1.06 M a second at 44.1 kHz (5,900 before the mixer) | 0.18 % |
| interrupt (`audio_fill`), vol below 100 (a multiply a sample) | 7,961 a block, 1.37 M a second (11,500 before the mixer: the sign extension is now a shift) | 0.23 % |
| interrupt, two streams mixed (A.11) | 21,767 a block, 3.75 M a second | 0.62 % |
| interrupt, three streams mixed | 30,525 a block, 5.26 M a second | 0.88 % |
| interrupt, two, the second a 22.05 kHz stream resampled | 31,047 a block, 5.35 M a second | 0.89 % |
| interrupt, three, two of them 8 kHz resampled | 44,844 a block, 7.73 M a second (75 us with interrupts held off, at 600 MHz) | 1.29 % |

The decoding figures are the whole run of `play -q -o /dev/null` between
two reads of /dev/ticks, so they include whatever else ran meanwhile (an
over-estimate); the interrupt figures are timed with interrupts held off.

So 44.1 kHz stereo 16-bit playback costs about 3.5 % (ADPCM: 1.7 %, MP3
5 %) of the processor;
the panel's drawing, not the sound, is what the CPU spends its time on.
The kernel's part is the interrupt (above) plus one `write` per 1024
frames (a memcpy into the ring). Reading the file from the SD card is in
the decoding figure as QEMU's RAM disk; the real uSDHC driver is polled
(176 KB/s for 44.1 kHz PCM, a quarter of that for ADPCM) and will add to it.

**The CPU floor while decoding MP3.** The output's 132 MHz floor (A.2) is
kept: 44.1 kHz stereo MP3 is 28 M instructions a second, 21 % of 132 MHz
at one instruction a cycle; the worst file the decoder takes (48 kHz
stereo 320 kbps, extrapolated from the 160 kbps figure by the Huffman
part's share) stays under 30 %. On the chip the tables are read from the
flash through the core's cache and the code runs in place from it (as for
every program): if the measured load at 132 MHz goes above about 50 %, the
floor in `drivers/audio/audio.ad` (`AU_CPU_FLOOR_HZ`) is the place to raise it
to 396 MHz; the governor raises the clock by itself above 60 % meanwhile.
WSOLA at 2x adds about the decoder's cost again (the decoder runs twice as
fast, plus the correlation search): about 70 M a second for 44.1 kHz
stereo, 13 % of 600 MHz, which the governor covers by going to 396 MHz.

### A.8 What needs the real kit

1. **That it plays at all**: PLL4 locks, the eDMA reads ITCM, the SAI
   clocks, MQS drives pins 10/12. `cat /dev/audioctl` shows `irqs` rising
   and `errors 0` while playing; `rate` is read back from the registers.
2. **Sound quality**: MQS is a 16-bit PWM (oversampling 32 here, as PJRC
   ships; GPR2 bit 26 selects 64, untried); expect hiss and some idle tones
   well below a line-out DAC. A proper headphone DAC/amplifier on SAI1 is
   the quality route if MQS disappoints.
3. **The RC filter and the jack.** Suggested starting point, per channel:
   pin -> 330 ohm -> node; node -> 10 nF to ground (2nd-order behaviour is
   not needed: with headphones on, the 16-32 ohm load dominates the node and
   the 330 ohm limits the pin's current to about 5 mA at full scale);
   node -> 47 uF (electrolytic or X5R, + towards the pin) -> jack tip/ring;
   jack side -> 10 kohm to ground (bleeds the capacitor, defines the plug's
   DC). Corners: 1/(2 pi 330 ohm 10 nF) = 48 kHz unloaded (it mainly
   keeps the PWM carrier, about 350 kHz, off a line input); with 32 ohm
   headphones the 47 uF gives a 1/(2 pi (330+32) ohm 47 uF) = 9 Hz high
   pass; level about 0.15 V peak into 32 ohm at full scale (about 0.3 mW,
   enough for typical 100 dB/mW headphones). For a line input (10 kohm
   and up) use 1 kohm and 3.3 nF and 4.7 uF. Measure the level, the hiss
   and the pin's current on the kit before fixing values.
4. **Pops**: the DC ramp (0.1 s each way) should leave a soft swish
   instead of a thump; whether 0.1 s is enough with a 47 uF coupling
   capacitor (time constant with 32 ohm about 17 ms) is for the ear. If
   not: a longer `MQS_RAMP_MS`, a larger `idle` (the output stays on
   between files), or a mute switch on the jack. Turning the board on and
   off still gives the pins' power-up step.
5. **Load**: the instruction counts above at the real clock, with the SD
   card's polled reads; the minimum `low` in audioctl while the panel
   redraws (the ring must not run dry while flick sends 164 ms frames).
6. **MP3 on the chip**: the decode at 132 MHz with the tables and code in
   the flash (cache misses, wait states), `low` in audioctl while an MP3
   plays and flick draws; the index walk of a long file over the SD card
   (a 1-hour 128 kbps file is 58 MB of reads, once); a real audiobook's
   MP3s (other encoders than LAME, odd ID3 tags).

### A.9 Where the build differs from the design note (part B)

- MQS straight to a jack instead of an I2S DAC or amplifier (the hack
  tablet's decision); SAI3 instead of SAI1.
- eDMA from the start, not FIFO interrupts first.
- The ring is 6144 frames in ITCM (139 ms), not 64 KB of kernel memory.
- The output starts by write size and fill level, not at half full.
- The rate is exact for every integer rate (PLL4 fraction), and `play`
  resamples only outside 8..48 kHz.
- MP3 came later (2026-12-02, A.10): minimp3 as recommended in section 3,
  ported to Adder rather than compiled as C.

### A.10 MP3

`lib/mp3/minimp3.ad` is **minimp3** (lieff/minimp3, CC0 1.0: a
public-domain dedication, no conditions; `third_party/minimp3/UPSTREAM`
records commit `48e3a085f0e1a99446b34614e1e7f17f09dc2e82` and the file
hashes, which `make test-teensy` checks) ported to Adder function for
function: the code path minimp3 compiles to with `MINIMP3_ONLY_MP3` and
`MINIMP3_NO_SIMD` (Layer III only, no SIMD), 16-bit output. Helix was not
used (RPSL/RCSL, section 3.1).

- **Float32 on the FPU**, in minimp3's order of operations (the M7's FPU
  does single precision in one cycle a multiply; fixed point would have
  meant a different decoder). Because of that the samples are minimp3's,
  bit for bit, not merely close: the emulator test compares them with the
  C header built on the host the same way (`tests/imxrt/mp3ref.c`).
- **Tables**: `scripts/mp3tables.py` copies each table out of the header,
  has the host's C compiler compile it (so a float constant gets exactly
  the bits C gives it) and writes the bytes into `lib/mp3/tables.ad` as
  read-only literals: 9.6 KB in the flash, none in RAM (a literal of 8
  bytes or more is 8-byte aligned on thumbv7em, so float and int16 loads
  from it are aligned). The test makes the file again and compares.
- **Memory** (the program's own arena block; no kernel heap): the decoder
  state 6.7 KB (`Mp3Dec`: overlap, filter-bank history, bit reservoir), its
  scratch 16.5 KB (one per program, in `.bss`; minimp3 puts it on the
  stack), a frame's samples 4.6 KB, the file window 8 KB: 35.8 KB. Code
  about 22 KB.
- **ID3v2** (2.3, 2.4) is skipped; its TIT2/TPE1/TALB and CHAP frames are
  read (as ASCII: other characters become '?'). A Xing/Info/VBRI frame is
  skipped (it carries no sound) and gives the number of frames, so a VBR
  file's length is exact. ID3v1 at the end stops the decoding.
- **Seeking**: `lib/mp3/seek.ad` walks the frame headers from the first
  audio frame (each says its length) and writes every 64th frame's offset
  to an index file beside the MP3, `DIR/XXXXXXXX.idx` (an FNV-1a hash of
  the name: the FAT driver creates 8.3 names only), with the MP3's length
  and first frame to check it by. A seek reads one entry and walks at most
  63 headers. The first seek into a file writes the index (a one-off read
  of the file); where it cannot be written, every seek walks from the
  start. Free-format streams are not indexed. An entry is used only when
  a frame of the stream is at its offset, inside the file: the index is a
  file on the card like any other, and one whose header is right and whose
  offsets are not made `play -t` play nothing until 2026-12-24, after a
  read a few hundred bytes before its buffer where an offset near 2^32
  wrapped (`tests/imxrt/kitidx.sh`, 3 checks).
- **Not done**: Layer I and II, gapless playback (the encoder's delay and
  padding, about 50 ms, are played), free-format seeking, ID3v2.2 tags
  (skipped, not read), the LAME tag's ReplayGain.
- **The compiler** needed one fix for the port (adder `f3adee6`): a float
  element of a local array, of a 1-D or 2-D array field of a class, or of
  a `Ptr[float]` field was refused by the LLVM lane or, for a 1-D float32
  field, loaded as an integer and its bit pattern converted (a silent
  miscompile). And the run-time got the float32 <-> int64 helpers
  (`__aeabi_l2f` and the like, `kernel/rt.ad`) that LLVM calls for a
  64-bit integer conversion.

### A.11 The mixer (2026-12-13, emulator only)

Roadmap wave 3, "Music plus notification sounds": several players at
once. Each open of `/dev/audio` is a **stream** (a dup or a fork shares
it, as it shares the open file: `fs/hvfs.ad` names the open file to the
driver during a write and at the close, `dt_snap`); a stream has its own
ring, rate, volume, pause and counters, and ends when its file is closed
and its ring has played out. The shell's redirections are `/fd` names
(`fs/hvfs.ad`), which have no open file of their own: `cat x.raw >
/dev/audio` is a stream of the `cat` process, which ends when the process
has ended and its ring has played out.

- **Rates.** The output runs at one rate: when it starts, the highest rate
  of the streams with something queued. A stream at another rate is
  resampled to it in the interrupt by linear interpolation (from silence
  before its first frame; no filter, so a downsampled stream can alias). A
  stream whose rate differs while nothing else is queued restarts the
  output at its own rate (a player's next file, as before the mixer), so a
  stream that plays alone goes out as it is, bit for bit, and every test
  of A.6 from before the mixer passes unchanged. A stream on its way out (fading after a
  flush, its file closed, its writer being killed: Music's "next" kills
  the play process, which may still put a block in) does not hold the
  output at its rate. A notification at 44.1
  kHz over Music at 22.05 kHz is resampled down; Music that starts while a
  notification at 44.1 kHz plays is resampled to 44.1 kHz until it is the
  only stream again at a file's start.
- **Volumes.** A stream's gain is its volume (100 when it starts) times the
  master's (`vol`), both Q15, a square law each; the sum of the streams in
  32 bits is clipped to 16. One stream at the output's rate is the old
  path (a copy at gain 1, a multiply below it); two or more, or one
  resampled, are summed 32 frames at a time in a 256-byte buffer on the
  interrupt's stack.
- **Rings.** The first stream takes the board's ring (ITCM); a further one
  a 24 KB block of the program arena, PSRAM first, taken at its first
  write and given back when it ends. A fifth stream, or one without
  memory for its ring, is refused (`EBUSY`, `ENOMEM`, with the reason in
  the error string). The kernel heap is not used.
- **Who controls what.** A player controls its own stream through
  `audioctl` with `rate` and `title` (they apply to the streams of the
  process that writes them: `play` writes them before its samples, and
  its stream takes them, even when another player starts at the same
  moment). Volume, pause, resume and flush without a stream number are
  the device's: flick's Music and Audiobooks write them from flick's
  process. `stream ID ...` is one stream, for a mixer program or the shell.
- **flick** (`lib/flick/media.ad`): Music and Audiobooks take their time
  and their "played out" from their own play process's stream line (its
  `played` and `rate`), so a notification's sound mixed in does not move a
  book's place or make Music wait. A line sent to the plumber's `notify`
  port (`echo notify Backup done > /mnt/plumb/send`) is posted as a
  notification with a chime: two notes, 880 Hz and 1320 Hz, 60 ms each,
  about -12 dB, made by flick (`md_chime`, no file) and written to
  `/dev/audio`, where it mixes over whatever plays. flick's own messages
  ("Now playing", "hamsh started") stay silent.
- **flick does not wait for the output** (2026-12-16, emulator only). The
  chime and the ring are written with `rate N mix`. Before, the chime's
  plain `rate 44100`, with Music paused on a 22050 Hz file and the output
  still running, stopped the output and waited in flick's loop for the
  sink's ramp down: 0.14 s by the driver's design (0.5 s in the kit's
  emulator, whose model stopped the bit clock before the ramp, so that
  `mqs_stop` ran to its bound; the model's `_k_stop` now stops the clock
  after it). A sound that came while the output ramped down after its idle
  time waited 40 to 50 ms for the ramp's end. Meanwhile flick read no port,
  and the plumber's port held one message: a second notification within
  that time was refused and lost. Now the port is a queue of eight
  (handbook 12b), flick takes every waiting line in one turn of its loop
  with one chime, and a `mix` sound's write returns at once (1 ms in the
  kit test, `tests/imxrt/audio_check.py` `mix_wait`: into the running
  22050 Hz output, and four sounds written where the sink is meant to be
  found, by the model's own report of it: as its ramp down begins, half way
  down, while it holds 0 V, and once it is off; the first three turn it
  round). The test waits for those places by the sound's clock (2026-12-16:
  timed by the system's clock, 2.08 to 2.33 s after the one before, the
  sounds all missed the ramp on a busy PC, whose emulator's sound clock
  falls behind the system's; `tests/imxrt/kitsys.sh`). What still waits, for the ramp, is a
  plain `rate N` (a player's file at another rate: 145 ms in the test).
  Costs on the Teensy: the kernel +1.9 KB of code and 48 bytes with the
  plumber's queue and the stat change of the same day; flick +0.3 KB.
- **Tests** (kitsys, `tests/imxrt/audio_check.py`): three `play`s of
  44.1 kHz noise (`/sd/mp3/mix`) started one after another, every captured
  frame their exact sum through one, two, three, two and one streams; two
  loud streams, the sum clipped; the master at 50 and a 22.05 kHz stream
  turned down to 50 while it plays, each at its gain exactly (after the
  block where the gain moves), then paused (silent within 4 blocks); a
  22.05 kHz `play` over a 44.1 kHz one, the frames equal to the
  interpolation computed in Python; no underrun counted in any of them;
  `/dev/audioctl`'s stream lines;
  flick's chime over Music (its two notes found in the capture over the
  music's tone); the underrun test writes both halves through one open
  file (two `cat`s are two streams now), the second half as its first 64
  frames, 8 ms of nothing (longer than a block), and the rest: one
  underrun, both halves whole (without the wait for a block's worth: two
  underruns every time).
- **CPU** (`tests/imxrt/audioload.sh`, A.7, under `-icount`: instructions,
  not the chip): one stream as before (6,169 instructions a block at gain
  1); two streams 21,767 a block (0.62 % of 600 MHz at 44.1 kHz), three
  30,525 (0.88 %), three with two of them resampled 44,844 (1.29 %, 75 us
  a block with interrupts held off). The decoders' cost (A.7) is per
  player and adds up: Music's MP3 and a notification are about 5 %.
- **Memory**: 768 bytes of driver state more (four streams of 192 bytes),
  a 24 KB arena block per further stream while it plays, no kernel heap;
  8.5 KB more kernel code (audio.ad 7.4 KB before, 15.9 KB now: its
  control file is most of it).
- **Not done**: a better resampler (polyphase) for music at a rate the
  output does not run at; per-stream volume for a player's own use
  (`play -v`); ducking (Music quieter while a notification sounds);
  stream classes (a notification that pause does not hold); a mixer page
  in flick.

### A.12 Recording (built 2026-12-23, emulator only)

**No microphone is wired yet**: everything here has run only against
register models and in the kit's emulator. The part to buy and its three
signal wires: [`boards/teensy41.md`](boards/teensy41.md) 1b.

```
 microphone --I2S, 24 bits in the left one of two 32-bit slots--> SAI1 receiver, data channel 1 (the clocks' master, 64 fs)
     --eDMA ch 3, 32 bits a request--> mic_buf 2 x 128 --interrupt each 2.9 ms--> cap_in: offset off, `gain`, cut to 16 bits
        --> a call, while one is on (call_up_in, A.13)
        --> each reader's ring (32768 samples, 0.74 s at 44.1 kHz), at the reader's rate --> read(/dev/audio)
```

| Piece | File | |
|--|--|--|
| readers, gain, resampling, overruns, `gain`, audioctl's `in` and `reader` lines | `drivers/audio/capture.ad` | board-independent; the board gives a source (`cap_init`: start(rate), stop()) that calls `cap_in` |
| `/dev/audio`'s read, one clock with the output | `drivers/audio/audio.ad` (`_au_rd`, `_mic_up`) | |
| SAI1, eDMA channel 3 (IRQ 3), PLL4 shared (`pll4_get`, `pll4_put` in `mqs.ad`) | `soc/imxrt1062/mic.ad`, `soc/imxrt/sai.ad` (`sai_mic_*`) | values as PJRC's I2S input |
| pins 21, 20, 6 | `boards/teensy41/mic.ad` | untouched until the first recording or call; `T41_MIC` 0 leaves it out |
| `rec` | `user/progs/rec.ad` | |

- **`rec [-q] [-2] [-r RATE] [-t SECONDS] -o FILE.wav`** records 16-bit
  PCM, mono (the tablet has one microphone; `-2`: both channels, the same)
  at 44100 Hz or RATE, for SECONDS (`2.5`) or until Ctrl-C. `play` and a
  PC read it. The file is whole after the time, after Ctrl-C and when the
  card is full; a `rec` that was killed leaves a header that says "to the
  end of the file", and `play` plays what is there. At the end it says how
  long and how loud (`peak N of 32767`), how many frames were lost if any,
  and `the microphone gives no signal` if it heard nothing at all. The
  microphone runs from rec's first read, before the file is made (no
  microphone, no file); when making the file kept the card busy for longer
  than the ring holds (an old recording of that name is freed first), the
  recording begins after it: what waited in the ring is dropped and the
  frames lost until then are not the recording's (2026-12-24, emulator
  only; until then such a recording said "frames lost" and had a jump
  0.7 s in). rec asks the driver for a ring of 262144 samples (`ring N`:
  5.9 s at 44100 Hz, 512 KB of the reader's memory) and writes the card
  32 KB at a time, each piece on sector boundaries of the file: a card
  that keeps its writer waiting for some hundred milliseconds now and
  then costs no frames (on the Teensy's card a 2 minute recording lost
  134,528 of 5,292,000 with the ring of 0.74 s and 8 KB pieces).
- **An open that reads is a capture stream**, as one that writes is a
  playing one: `cat /dev/audio > x.raw` records, signed 16-bit
  little-endian stereo (the one microphone in both channels), at the
  reading process's `rate`. Two at once, each with its own ring and rate;
  a third is refused (EBUSY, "two programs record already"), as is a board
  without a microphone (ENODEV). A read of up to 1024 frames comes back
  full; it waits for them.
- **The microphone runs from the first read to the last close**, and the
  close comes with the end of a process, killed or not. A reader through
  the shell's redirection (`head -c 4000 < /dev/audio`), which has no open
  file of its own, is found ended by the interrupt within 0.2 s. The first
  50 ms after a start are dropped (the microphones take 20 to 50 ms to
  wake).
- **A reader that falls behind loses frames**, counted; the interrupt
  never waits, and what is in the ring stays whole (the newest are lost,
  not the oldest, so there is one gap where the reader fell behind).
- **`gain 0..100`** to `/dev/audioctl`, a square law as `vol`: 100 is x 64
  (+36 dB), 50 x 16, 40 (the default) x 10.2, 12 or 13 about x 1. The
  microphones' full scale is 120 dB of sound, so speech at arm's length
  (about 60 dB) is 60 dB below it; the gain is put on the 24-bit sample,
  before it is cut to 16. The default is a guess until one is heard.
- **`/dev/audioctl`** ends with a line for the microphone and one per
  reader:

  ```
  in recording rate 44100 gain 40 peak 10005 signal yes readers 1 overruns 0 errors 0 starts 1
  reader 2 pid 31 rate 16000 queued 128 overruns 0 lost 0 read 44032
  ```

  `in`: `recording`, `off`, or `none` on a board without one; `peak`: the
  loudest sample since the last read (a meter that needs no ears);
  `signal none`: the last quarter of a second was one unchanging value.
- **Nothing wired**, or wired wrong, gives one value for ever: silence at
  the right rate (the Teensy makes the clocks), so nothing waits; `rec`
  and `signal none` say so. If the interface itself gives no samples for a
  second a read fails (EIO) instead of waiting.
- **One clock.** SAI1 and SAI3 divide the one PLL4 by the same two
  dividers, so microphone and output run at one rate, whichever started
  first, and never drift apart. PLL4 can give SAI1 every rate the output
  has, but the microphones want a bit clock of 2.048 MHz or more, 32 kHz x
  64: so while the microphone runs the rate is 44.1 to 48 kHz, as in a
  call. An output at a lower rate (a 22.05 kHz book) is started again at
  that rate when a recording begins, a gap of about 0.2 s in the music and
  no underrun, and streams are resampled meanwhile; the output's own rate
  comes back with the next file after it. With the output off the
  microphone runs at the reader's rate, or at 48 kHz for a reader at a
  whole fraction of it (8, 12, 16, 24 kHz), or at 44.1 kHz.
- **Resampling**: up by linear interpolation as the mixer's; down each
  frame is the mean of the samples over its time, which is only a mild
  low-pass (a 6 kHz tone read at 8 kHz comes out folded, 11 dB down). For
  speech to be kept, record at 44100.
- **In a call** the microphone goes to the modem by itself, and a
  recording works at the same time, from the same samples, whichever began
  first. It has the microphone only, not the other side; `call mute` does
  not silence it.
- **CPU** (`/dev/model/pcm benchin`, `-icount`): 4.4 M instructions a
  second with one reader at 44.1 kHz, 4.6 M with one at 16 kHz: **0.8 % of
  600 MHz**. The interrupts' entry (344 a second) is not in it.
- **Memory** (Teensy): 2.2 KB of kernel data, 64 KB of program memory
  (PSRAM first; less when memory is short, 8 KB at least) for each reader
  while it reads, no kernel heap; 11 KB more kernel code; `rec` 5.6 KB of
  flash, 14 KB of data and its stack while it runs.
- **Tests.** `tests/imxrt/drvtest.sh` (`test_mic`, 18 checks): SAI1, the
  pins, the eDMA against a model of the receiver and the microphone
  (`tests/imxrt/models/sai_mic_model.ad`); one PLL4 with the output at 641
  rates from 32 to 48 kHz, started and stopped in either order; a tone on a
  large offset at four reader's rates, to the frame; a fold; clipping;
  nothing wired; a full ring. `tests/imxrt/kitrec.sh` (`make test-teensy`,
  29 checks): the kit's system with `rec`, `cat` and the shell, the files
  read back out of the emulator and opened with Python's `wave`: length to
  the frame, 1000 Hz, its level, no step a sine has not; Ctrl-C; a killed
  recorder; a full card; two recorders and a third; a reader that stops;
  music and a call's sound under a recording; nothing wired; a clock that
  stands. `tests/imxrt/kitcall.sh`: the call's uplink through this driver,
  a recording in the call. Output, microphone and modem run on one
  emulated timer, and time is counted in its frames.

**Where the build went another way than the design** (of 2026-12-13):
a reader's line in audioctl is `reader ...`, not a `stream ...` line with
`in` or `out` in it, so that what reads the players' lines (Music) is not
told of recorders; these lines come last, after the players'. The down
resampling is a mean, not interpolation. The rest is as designed.

**Known risk, not solved: echo.** With the loudspeaker on, the microphone
hears it, and in a call the other side hears itself. Nothing here cancels
it; headphones avoid it, `call vol` lower helps, and the module's own echo
canceller may act on its PCM path ([`phone.md`](phone.md) 13 C). **Left**:
the hardware; noise suppression; a level that follows the voice; a
recorder app in flick.

### A.13 Call audio: path A built (2026-12-23, emulator only)

The tablet is to become a phone ([`phone.md`](phone.md)). What the other
side says comes out of the same speaker or headphones as Music, a book and
the chime, and the microphone goes to the modem. **Path A below is built
and tested in the emulators** (`drivers/audio/call.ad`,
`soc/imxrt1062/pcm.ad`, `soc/imxrt/sai.ad`'s receiver and slave mode, the
Teensy's pins in `boards/teensy41/modem.ad`); no modem is here yet (the
EG25-G Mini PCIe card, about a month away), nor a microphone (its driver
is A.12), and nothing of it has run on a chip. Path B (analogue, through
a codec) stays a design, after it. The design as it was written before the
build is kept at the end of this section, with where the build went
another way and why.

**A. The modem's PCM pins on SAI2.** The EG25-G gives the call as 16-bit
linear mono PCM at 8000 frames a second on its PCM pins (its hardware
design V1.0, 3.7, "primary mode": short frame sync, data driven on the
clock's rising edge and sampled on its falling edge, the MSB in the bit
after the sync pulse, 2048 kHz, master or slave). The module is the
clock's master (its default); the Teensy's SAI2 is the slave both ways.

```
 modem PCM_OUT --SAI2 RX (slave, synchronous to TX)--eDMA ch 1--> pcm_rx 2 x 32
     --interrupt each 4 ms--> call_down --> the down ring (512 frames) --audio_fill: call_tick + call_mix,
     interpolated 8 kHz -> the output's rate, at `call vol`, summed with what plays (turned down to `call duck`)--> SAI3/MQS
 microphone (A.12: cap_in, SAI1) --call_up_in, blocks at the output's rate--> 47-tap low-pass,
     linear interpolation to 8 kHz --> the up ring (512) --call_up_take--> pcm_tx 2 x 32 --eDMA ch 2--> SAI2 TX --> modem PCM_IN
```

| Piece | File | |
|--|--|--|
| the call's sound: rings, steering, the low-pass, `call ...` | `drivers/audio/call.ad` | board-independent; no kernel heap |
| the mixer's part | `drivers/audio/audio.ad` | `audio_fill` asks `call_tick` / `call_mix` each block; `call` lines of `/dev/audioctl` |
| SAI2 + two eDMA channels + their interrupts | `soc/imxrt1062/pcm.ad` | IRQ 1 (receive), IRQ 2 (transmit) |
| SAI receiver, both sides as slave | `soc/imxrt/sai.ad` (`sai_pcm_*`) | `edma_ring16_in` in `soc/imxrt/edma.ad` |
| the pins, the registration | `boards/teensy41/modem.ad` | pins 2-5, untouched until the first call |
| phoned | `user/progs/phoned.ad`, `lib/phone/at.ad` | `call on` / `call off` with the call; `AT+QDAI` at set-up |

- **phoned drives it.** When a call is connected (or held) phoned writes
  `call on` to `/dev/audioctl`; when it has ended, `call off`. The
  service's definition gives it back if phoned ends in a call (`release:
  /dev/audioctl call off`); started again, phoned finds the call and turns
  the sound on again. `phone mute on` writes `call mute on` (silence to
  the modem, from the driver) as well as asking the modem (`AT+CMUT=1`).
  At set-up phoned reads `AT+QDAI?` and, if it is not `1,0,0,4,0,0,1,1`
  (PCM out on the pins, "customer defined"; the module master; short
  sync; 2048 kHz; 16-bit linear; 8 kHz), writes that once; the module
  takes it at its next start ([AT] 12.7). `/phone/status` shows `pcm
  3,0,0,4,0,0,1,1 next 1,0,0,4,0,0,1,1` until then, or `... refused`.
- **`/dev/audioctl`** has a line for the call, and takes `call on|off`,
  `call vol N` (the call's own volume, a square law as `vol`; the master
  volume does not apply to it), `call duck N` (what plays meanwhile is
  turned down to that, 30 = -21 dB, ramped as a stream's volume is), `call
  mute on|off` (it ends with the call):

  ```
  call on rate 8000 vol 100 duck 30 mute off mic 44100 down 57216 played 55522 up 57216 fill 96 112 ms 13 14 ppm 217 -173 dry 0 0 over 1344 0 errors 0
  ```

  `mic`: the microphone's rate, `off`, or `none` on a board without one;
  `down`/`up`: frames from and to the modem; `fill`: frames in each ring;
  `ms`: their smoothed fill as time; `ppm`: the drift each side has found
  between the modem's clock and PLL4; `dry`, `over`: times a ring ran dry,
  frames it had no room for (each side); `errors`: the SAI's and DMA's.
  A board without the PCM interface refuses `call on` (EIO).
- **The output runs while a call lasts**, at 44.1 kHz at least (the
  microphone runs at the output's rate, one PLL4, and the low-pass is made
  for 44.1 to 48 kHz): an output at a lower rate (a 22.05 kHz file just
  played) is restarted at 44.1 kHz when the call begins, and a stream at
  another rate is resampled meanwhile instead of restarting the output.
- **Two clocks, steered.** The modem's frames come at the network's time,
  the output and the microphone run on PLL4. Each ring is kept at 112
  frames (14 ms) by its resampling step: a proportional and integral
  control of the ring's smoothed fill (0.19 s), so the integral part finds
  the drift and the fill comes back to the target whatever it is (up to
  2 %). What comes while the output does not take it (its restart) is
  dropped down to the target, not played late. In the driver test the
  modem's clock 200 ppm fast and 200 ppm slow, 18 s each: the 500 Hz the
  modem sends comes out at 500.06 Hz and 499.87 Hz at its level, the
  steering finds the drift within 40 ppm on each side (fast: +201 ppm
  down, -195 ppm up), neither ring ran dry or over.
- **The low-pass** before 8 kHz: 47 taps (Q15, symmetric: 24 multiplies),
  a Hamming-windowed sinc, cut-off 3300 Hz at 44.1 kHz (-3.5 dB at 3 kHz,
  -16 dB at 4 kHz, -60 dB from 5 kHz; worked out with numpy-free Python,
  the taps in `call.ad`); a 6 kHz tone of 10000 reaches the modem at 18
  (-55 dB). Then linear interpolation between two filtered samples at the
  fractional position. Up-sampling 8 kHz to the output is the mixer's
  linear interpolation (its images above 4 kHz not filtered).
- **The microphone** is A.12's (since 2026-12-23, later the same day): on
  by itself in a call, at the output's rate, its interrupt handing
  `call_up_in` blocks of 128 samples (`call_mic(start, stop)`). Muted, or
  on a board without one (`mic none`), or with nothing wired, silence goes
  up and nothing is counted dry.
- **Latency** (a marker after silence, the modem's frame to the output's
  pin, and the microphone's sample to the modem): 21.6 / 22.2 ms in the
  driver test, 21.1 / 21.4 ms in the kit's emulator (its clocks tick every
  0.5 ms). The rings' 14 ms are most of it; the rest are the DMA halves
  (4 ms), the output's other half buffer (5.8 ms) and the SAI's FIFO
  (transmit watermark 8 words, receive 0: every frame is moved at once).
- **CPU** (`/dev/model/pcm bench`, instructions under `-icount`, the
  interrupts' work for one second of a call: 8000 frames each way, 44.1 kHz
  out, the microphone at 44.1 kHz): 6.5 M instructions, **1.1 % of 600
  MHz**; most of it the low-pass (4.2 M; it was 8.7 M before the taps'
  symmetry and a history kept twice over, so a window is never split), the
  mix 2.1 M, the rest 0.2 M. The DMA interrupts' own work (500 a second)
  is not in it.
- **Memory** (Teensy): 3.9 KB more kernel .bss (the two rings 2 KB, the
  DMA halves 256 bytes, the history 256 bytes, `/dev/audioctl`'s text 1 KB
  now in .bss instead of the reader's stack, state), no heap; 8.3 KB more
  kernel code (call.ad, pcm.ad, the SAI receiver, the mixer's and
  audioctl's part); phoned +0.8 KB.
- **Tests.** `tests/imxrt/drvtest.sh` (`test_pcm`, 14 checks): SAI2 and the
  eDMA set up and torn down against the SAI2 model
  (`tests/imxrt/models/sai_pcm_model.ad`: both sides, their FIFOs and DMA
  requests, frames made by the modem's clock, the configuration the
  module's primary mode needs checked at every frame); whole calls with
  the clocks 200 ppm apart both ways; the latency; a 6 kHz tone; mute;
  the microphone's 2^32nd sample of one call (27 hours at 44.1 kHz: until
  2026-12-24 the up side's two 32-bit counts wrapped one before the
  other there, and the interrupt then made 780 million frames at once).
  `tests/imxrt/kitnomic.sh` (`make test-teensy`, 4 checks): the kit built
  without a microphone (`T41_MIC = 0` on the Teensy), `call on`, then
  `rate 22050`, `rate 48000` and a 22050 Hz file played: the output is
  started once and stays at 44.1 kHz (until 2026-12-24 `rate N`, which
  `play` writes before every file, stopped and started it in the call
  when no microphone held the clock: 4 starts in that session).
  `tests/imxrt/kitcall.sh` (`make test-teensy`, 18 checks): the kit's
  system with phoned and the emulated EG25-G (`tests/phone/modem.py`
  starts and stops its PCM clock with the call: 0xFF A / a on its wire,
  only while `AT+QDAI` makes it the master) on the SAI2 model
  (`tests/imxrt/kitsys/pcmkit.ad`): phoned sets `AT+QDAI`, a call dialled
  and answered turns the sound on, 500 Hz down and 1000 Hz up at their
  rates and levels, the clocks 150 ppm apart (both from one emulated
  timer, so that a busy PC cannot move them apart: `pcmkit.ad`, One clock;
  both sides find the drift), mute, music under
  the call turned down to 0.09, the latency, phoned killed in the call
  (released, then on again), the cost, hung up. The PC tests: phoned's
  `AT+QDAI` taken once and refused once (`qdai lock`, the manual's note 7).
- **Levels**: the card's PCM pins are 1.8 V, the Teensy's 3.3 V: a level
  translator on the four lines (the wiring:
  [`boards/teensy41.md`](boards/teensy41.md)).
- **For the first day with a module**: `call sync early|late` and `call
  edge rise|fall` set the SAI's bit timing at the next `call on` (its
  figure read as sync early, data on the rising edge); `peak` in the call
  line is the loudest sample each way since the line was last read, a
  meter that needs no ears. [`phone.md`](phone.md) 13 C.
- **Not done**: echo cancellation (the loudspeaker into the microphone:
  the other side hears itself; A.12),
  noise suppression, sidetone (the module's `AT+QSIDET` may do it on its
  side), 16 kHz (wideband: only for Quectel's ALC5616 codec, the manual's
  note 6), a better up-sampler than linear, the FIR in the M7's DSP
  instructions (SMLAD: about half its time), the headset and speaker route
  (below).

**Where the build went another way than the design written before it**
(the design follows, as it was):

1. *"The call is a stream (`stream ID vol N`)."* It is an input of the
   mixer of its own (`call.ad`), not one of the four player slots: a call
   must never be refused because four players hold the slots, its writer
   is an interrupt with no process or open file (what a stream is keyed
   by), and it needs the steering, which a stream does not have. Its
   volume is `call vol`.
2. *"The microphone is A.12's capture side."* A.12 was not built yet:
   `call.ad` has a small interface of its own (`call_mic`, `call_up_in`),
   which A.12's capture interrupt now feeds.
3. *"The two clocks ... steered by the ring's fill."* A proportional
   control alone settles off the target by about 3 frames per 200 ppm and
   was too slow or too jumpy for the kit's emulated clocks: built as a
   proportional and integral control, its fill measured once a block
   whatever the microphone's block size (measured at every 22-sample block
   of the kit's microphone model the integral wandered by 800 ppm).
4. *The rate*: not in the design; found in the kit test: after a 22.05
   kHz file the output kept that rate for the call, which halves the
   low-pass's cut-off. The output now runs at 44.1 kHz at least in a call.
5. *phone.md section 8 and 13 suggested `AT+QDAI=1,1,0,1,0,0,1,1`* (the
   module as slave at 256 kHz, the Teensy the master). Not taken: the
   module as master is its default, so the pins carry the call even if
   the firmware refuses the command, which the manual says R07 firmware
   (`EG25GGBR07...`, what the card is expected to have) may do (12.7, note
   7: "support automatically matching codec drivers, thus you cannot
   configure the digital audio interface with this command"). With the
   module as master the Teensy's side follows the network's clock and does
   the steering; a slave module would have to do it on its side, which
   its manual does not describe. Whether the default (`3,...`: its own
   codec on I2C) clocks the pins with no codec there is for the real card
   (phone.md 13).

*The design as written on 2026-12-14:*

The tablet is to become a phone ([`phone.md`](phone.md)): calls connect
today and nothing is heard. What the other side says has to come out of
the same speaker or headphones as Music, a book and the chime, and the
microphone has to reach the modem. Two ways; which one depends on the
modem's board, which is not chosen.

**A. The modem's PCM pins on a second SAI.** Both candidate modules give
the call as 16-bit linear mono PCM at 8 kHz frames, the module the clock's
master (the SIM7600 only so: 2048 kHz bit clock, short frame sync; the
EG25-G master or slave; [`phone.md`](phone.md) section 7 for the table and
where it is from). SAI1 and SAI2 are free (SAI3 is the MQS output).

```
 modem PCM_OUT --SAI1 RX (slave, the modem's clock)--eDMA--> a ring --> a stream of the mixer:
                                                             resampled 8 kHz -> the output's rate
                                                             in audio_fill, summed with the others --> SAI3/MQS
 microphone --(A.12: SAI RX on PLL4, or PDM)--> capture ring --low-pass, down to 8 kHz--> ring --eDMA--> SAI1 TX --> modem PCM_IN
```

- **The call is a stream.** `audio_fill` already resamples a stream at
  another rate to the output's by linear interpolation and sums it with
  its own volume (A.11); the only new thing is a stream whose writer is a
  DMA interrupt, not a program. Its volume is the call's volume
  (`stream ID vol N`), and the chime and the ring mix over it as over
  Music.
- **The microphone** is A.12's capture side, which is not built either;
  the call needs it first. From the capture ring to the modem the samples
  stay in the driver (`call on|off` to `/dev/audioctl`, written by phoned
  when a call connects and ends): 20 ms of sound through a program's read
  and write would be late whenever the program does not run.
- **Down-sampling** from the microphone's rate to 8 kHz needs a low-pass
  below 4 kHz before it (speech above it folds back as noise): a short
  FIR, 16 to 32 taps at 44.1 kHz in, a few hundred instructions a frame
  of 8 kHz. Up-sampling the other way is the mixer's interpolation;
  its images above 4 kHz are audible as a slight roughness and may want
  the same filter.
- **Two clocks.** The output and the microphone run on PLL4; the modem's
  frames on the network's time. Over a call they drift by some parts in
  10^5: the rings between the two fill or empty by a sample every few
  seconds. The stream's resampling step is steered by its ring's fill (the
  ring kept half full); the same on the way up. Not building this gives a
  click every few seconds, which is how it will be noticed.
- **The SAI as a slave**: `soc/imxrt/sai.ad` drives a transmitter as the
  clock's master today. It needs the receiver, bit clock and frame sync
  taken from the pins (`TCR2`/`RCR2` `BCD` = 0, `TCR4`/`RCR4` `FSD` = 0),
  the transmitter synchronous to the receiver, one word a frame, early
  frame sync of one bit (the modules' "short sync"), and a second and
  third eDMA channel. To be tested against the SAI model
  (`tests/imxrt/models/sai_model.ad`), which would get a clock source of
  its own that runs a little fast or slow.
- **Levels**: the modules' pins are 1.8 V.

**B. Analogue, through a codec.** The modem's (or its codec's) speaker
output goes into a line input of a codec on the Teensy's side, which mixes
it in the analogue domain into the same headphone and speaker amplifiers
that its DAC feeds; the microphone goes to the modem's microphone input.
The processor sees none of the call: no second SAI, no resampling, no
drift, and the call works with the audio driver stopped. It needs a codec
with an analogue bypass (the MQS output has no inputs at all: this path
means a codec and I2S output in place of MQS: Part B, 1.7), the
driver's mixer registers as `/dev/audioctl` lines (`line vol N`, `call
on|off` switching the bypass), and a layout that keeps the antenna's
bursts out of the microphone line.

**What it asks of this driver**, A or B: a capture side (A.12); for A a
second SAI as a slave with its two DMA channels, a stream fed by an
interrupt, the microphone-to-modem path with its filter and the
drift control; for B a codec driver. **Not attempted in either**: echo
cancellation (the speaker into the microphone: the other side hears
itself when the loudspeaker is on), noise suppression, sidetone.

**Headset detect.** The jack's switch contact on a GPIO, debounced, as a
line of `/dev/audioctl` (`out speaker|headphones`) that the sink follows
(the amplifier's enable pin; with a codec its output switch). `/phone/ctl`'s
`speaker on|off` then becomes a request to this driver during a call, and
plugging the headset in moves the call to it. A headset's own microphone
needs the codec's second input and its bias voltage.

## Part B: the design note of 2026-11-27

(Written before any code; unchanged below. Status then: design only.)


Status then: design only, written 2026-11-27 (nothing was built). This note proposes an I2S output path
for the nRF52840 and the i.MX RT1062, a `/dev/audio` interface, a first
decoder, and a staged plan. Section 5 lists what was not verified.

Every number is tagged: **[M]** measured by the cited source on hardware,
**[S]** published by the source from a simulator, **[C]** claimed by the
source without figures, **[E]** extrapolated here (not measured by anyone),
**[D]** derived here by arithmetic from a datasheet or source file. Tags
like [S1] point to the source list in section 6.

## 1. The I2S output path

### 1.1 Shape

```
file -> decoder process -> write(/dev/audio) -> kernel ring (s16le stereo)
     -> driver interrupt copies ring -> DMA block -> I2S/SAI -> DAC or amp
```

The ring always holds signed 16-bit little-endian interleaved stereo: what
the decoders produce, and on the nRF52840 also the DMA format (one 32-bit
word holds two 16-bit samples [S1]), so ring to DMA is a plain copy.

### 1.2 nRF52840 I2S

The chip has one I2S peripheral with EasyDMA and no DAC. The PDM peripheral
is an input (microphones) and is of no use for playback. Facts from the
product specification [S1]:

* Master mode generates MCK, LRCK and SCK. `MCK = 32 MHz / divider`
  (`CONFIG.MCKFREQ`), `LRCK = MCK / CONFIG.RATIO`,
  `SCK = 2 * LRCK * SWIDTH`. `CONFIG.MCKEN` must be set in master mode,
  whether or not the MCK pin is routed.
* `RATIO` must be at least `2 * SWIDTH` and a whole multiple of it.
* Sample widths 8, 16, 24 bits; original I2S or left/right aligned format.
* `TXD.PTR` is double-buffered. `RXTXD.MAXCNT` is the block length in
  32-bit words (two 16-bit samples, or one 24-bit sample sign-extended,
  per word). A `TXPTRUPD` event fires each time the hardware copies the
  pointer into its internal buffer; the driver then writes the pointer for
  the block after that. The buffer must be in Data RAM.
* The specification does not say what is sent if the pointer is not
  updated in time. The usual report is that the previous block repeats;
  this must be observed on hardware (section 5).

A driver therefore needs: pin selects (`PSEL.SCK`, `LRCK`, `SDOUT`,
optionally `MCK`), `CONFIG.MODE/TXEN/MCKEN/MCKFREQ/RATIO/SWIDTH/FORMAT/
CHANNELS`, two DMA blocks owned by the kernel, the `TXPTRUPD` and `STOPPED`
interrupts, `TASKS_START/STOP`, and a request for the crystal oscillator
(HFXO) while playing, because MCK is divided from HFCLK and the internal
RC oscillator is not accurate enough for pitch (accuracy figure not
re-checked, section 5).

**Reachable sample rates.** The MDK header in
`third_party/nordic-mdk-nrf52840` defines 13 dividers (8, 10, 11, 15, 16,
21, 23, 30, 31, 32, 42, 63, 125) and 9 ratios (32 to 512). The nRF52840
has no audio PLL (the fractional ACLK source belongs to the nRF5340), so
only quotients of 32 MHz exist. Best settings, computed from those two
lists [D]; the 16-bit rows for 16, 32 and 44.1 kHz match Nordic's own
example table [S1]:

| Wanted (Hz) | 16-bit: setting, actual, error | 24-bit: setting, actual, error |
|--|--|--|
| 8000 | DIV125 x32, 8000.0, exact | DIV21 x192, 7936.5, -0.79 % |
| 11025 | DIV15 x192, 11111.1, +0.78 % | same |
| 16000 | DIV63 x32, 15873.0, -0.79 % | DIV21 x96, 15873.0, -0.79 % |
| 22050 | DIV15 x96, 22222.2, +0.78 % | same |
| 24000 | DIV21 x64, 23809.5, -0.79 % | none within 7 % |
| 32000 | DIV31 x32, 32258.1, +0.81 % | DIV21 x48, 31746.0, -0.79 % |
| 44100 | DIV23 x32, 43478.3, **-1.41 %** | DIV15 x48, 44444.4, +0.78 % |
| 48000 | DIV21 x32, 47619.0, -0.79 % | none within 7 % |

Only 8 kHz (and 15625, 31250, 50000 Hz and similar) is exact. Consequences:

* 44.1 kHz material played as 16-bit runs 1.41 % slow, about 25 cents flat
  [D]. Audible next to a reference, tolerable for a hack pad's speaker.
* The 24-bit width halves the error (+0.78 %, 13 cents sharp) but doubles
  the DMA memory (one sample per 32-bit word) and needs a DAC that accepts
  48 bit clocks per frame.
* Exact rates need either a software resampler (44100 to 43478 is a ratio
  of about 1.0143; linear interpolation is cheap, a good polyphase filter
  is not) or an external master clock with the nRF52840 as I2S slave.
  Neither is proposed for the first version: the driver reports the actual
  rate and plays slightly off pitch.

### 1.3 i.MX RT1062 SAI

The RT1062 has SAI blocks with a 32-word transmit FIFO each
(`FSL_FEATURE_SAI_FIFO_COUNTn = 32` in the MCUX feature header already
downloaded for the port [D]) and a fractional audio PLL (PLL4), so 44.1
and 48 kHz are exact. The Teensy Audio library's `output_i2s.cpp` [S2] is
a working reference for SAI1 and shows everything a driver must do:

* Audio PLL: `24 MHz * (c0 + c1/c2)`, kept between 648 and 1296 MHz. For
  44.1 kHz its formula gives 24 MHz * 28.2240 = 677.376 MHz, then SAI1
  pre-divider 4 and divider 15, giving MCLK = 11.2896 MHz = 256 fs [D].
  For 48 kHz: 28.672, dividers 4 and 14, MCLK = 12.288 MHz [D].
* Clock root: `CCM_CSCMR1` SAI1 select = PLL4; `CCM_CS1CDR` pre-divider
  and divider; MCLK pin direction in `IOMUXC_GPR_GPR1`.
* Transmitter: `TCR2` bit clock divider (`DIV(1)`, MCLK/4 = 64 fs), master
  bit clock; `TCR4` frame of 2 words, 32-bit sync width, frame sync
  master; `TCR5` 32-bit words; `TCR1` watermark (it uses 28).
* Data: eDMA triggered by `DMAMUX_SOURCE_SAI1_TX`, half/complete
  interrupts refill the buffer.

Two ways to feed the FIFO:

| Method | Interrupt rate at 44.1 kHz stereo | Notes |
|--|--|--|
| FIFO request interrupt, watermark 16 | about 5500 /s [D] (16 of 88200 words/s) | simplest; fine for bring-up; underrun shows as the FIFO error flag |
| eDMA, two blocks of 256 frames | about 172 /s [D] | what the Teensy library does; needs an eDMA driver, a DMA-safe buffer and cache care on the M7 |

The SD driver in the tree avoids DMA today, so interrupt mode first and
eDMA second is the low-risk order. Hamnix Micro leaves the core at the boot ROM
clock; the audio PLL is separate from the core PLL, so audio clocking does
not depend on raising the core clock, but the decode budget does (2.4).
i.MX RT117x has the same SAI block with a different clock tree; not
studied.

### 1.4 Buffers, latency, underrun

One MP3 frame is 1152 samples: 26.1 ms at 44.1 kHz, 4608 bytes as 16-bit
stereo. The decoder produces audio in those bursts, so the ring must hold
more than one frame plus whatever stall has to be survived.

| Item | Proposed size | Time at 44.1 kHz | RAM |
|--|--|--|--|
| DMA block (two of them) | 256 stereo frames | 5.8 ms each | 2 x 1 KB |
| Ring, nRF52840 | 4096 frames | 93 ms | 16 KB |
| Ring, Teensy 4.1 | 16384 frames | 372 ms | 64 KB |

* Block size sets the interrupt deadline and rate. With double buffering
  the driver has one full block period (5.8 ms) to supply the next
  pointer, far longer than any interrupt latency the kernel should have,
  and 172 wake-ups per second, which matters once idle is tickless.
* Ring size sets how long the decoder may be late: time spent preempted,
  a slow SD read, a file-system operation. It is also the added latency,
  which is irrelevant for file playback and too long for interactive
  sound; a later low-latency mode can shrink the ring by a control message.
* nRF52840 specific: the file system is on internal flash. Internal flash
  page erase stalls the CPU for tens of milliseconds (figure quoted from
  memory, not re-checked). DMA keeps running during the stall but only the
  current and the already-latched block are safe, about 6 to 12 ms.
  Either no flash erase while audio plays, or partial erase, or larger
  blocks. This needs a decision before the driver is written.
* Underrun policy: the interrupt handler fills the missing part of a block
  with zeros, counts the event, and keeps the clocks running. It never
  blocks and never stops the peripheral on underrun.
* Start threshold: the driver starts the clocks only when the ring is half
  full, and stops them (and releases HFXO on the nRF52840) after the ring
  has been empty for a set time or on close after drain.

RAM is the constraint on the nRF52840, where the shell alone uses 104 KB
of data. Playback needs about 50 KB (decoder process about 30 KB, ring
16 KB, blocks 2 KB); check that against what is left beside a shell.

### 1.5 Where the decoder runs

In an unprivileged process, not in the kernel.

* A decoder parses untrusted files. MPU isolation is exactly the
  protection wanted; a decoder bug then ends one process with exit code
  139 and nothing else.
* It is C code under third_party; a process can already be a C program
  (`user/progs/crel.c`), and system calls may block, so `write` on a full
  ring is the natural pacing.
* The kernel side needs no thread. The interrupt handler copies at most
  1 KB from the ring into the next block and wakes a blocked writer when
  the ring falls below half. Waking at a low-water mark rather than per
  block batches the decoder's work and keeps wake-ups low.
* Priority: the decoder process above the shell and other interactive
  programs, below anything with a hard deadline (console line discipline,
  future radio work). With a 93 ms ring, the sum of all higher-priority
  run time inside any 93 ms window must stay below the ring's slack. The
  decoder must be given a floating-point context (minimp3 is
  single-precision float; the trap path already handles FP frames).
* Stack: minimp3 keeps about 16 KB of scratch on the stack (2.3). The
  process loader must be able to give one program a 20 KB stack.

### 1.6 `/dev/audio` and `/dev/audioctl`

Devices already live under `/dev`, and the system-call set follows Plan 9
habits, so two files in that style:

* `/dev/audio`: write-only for now. `write` accepts s16le stereo frames,
  blocks while the ring is full, returns a short count only on a signal
  or close. One opener at a time (`-EBUSY` for a second); no mixer.
* `/dev/audioctl`: text. Writes: `rate 44100`, `chans 2` (mono is
  duplicated by the driver), `vol 0..100` (a shift/multiply in the copy;
  the MAX98357A has no volume control of its own), `drain`, `flush`.
  Read returns one line each: requested and actual rate, ring size and
  fill, minimum fill since open, underrun count, blocks played. These
  counters are the debug aid for build-and-test without a reviewer.

No new system call is needed: the ring is kernel memory and data crosses
by copy in `write`, checked by `uaccess` like any other buffer.

### 1.7 External DAC and amplifier parts (examples only)

None of these is chosen; the "parts must be orderable" rule applies before
any goes on a board.

| Part | What it is | MCLK | Notes |
|--|--|--|--|
| MAX98357A | mono class-D amplifier with I2S input, drives a speaker directly | not needed [S3] | 8 to 96 kHz, 2.5 to 5.5 V, 16/24/32-bit I2S [S3]; about 3 W into 4 ohm at 5 V per listings quoting the datasheet; channel select and gain by pin strapping; no I2C |
| PCM5102A | stereo line-out DAC, 2.1 V RMS ground-centred | not needed: internal PLL derives it from BCK [S4] | 8 to 384 kHz, 3.3 V, TI status ACTIVE [S4]; needs a headphone or speaker amplifier after it; accepted BCK/LRCK ratios not re-checked |
| UDA1334A | stereo DAC with PLL locked to WS | not needed in audio mode [S5] | 16 to 100 kHz in two PLL ranges [S5]; old part, lifecycle not confirmed, check before use |

All three work from SCK/LRCK/SDOUT alone, which suits the nRF52840: MCK
need not be routed, and a DAC that locks to the bit clock tolerates the
off-nominal rates. Whether each accepts 32 bit clocks per frame is
unchecked (section 5). A MAX98357A breakout serves for the first test.

## 2. Software MP3 decode: is it feasible?

### 2.1 Published figures

"MHz" means the clock at which the decoder would use the whole CPU;
divide by the real clock for load. All are for stereo.

| Decoder | Platform | Stream | Figure | Tag, source |
|--|--|--|--|--|
| Helix fixed-point | ARM7TDMI, ARMulator, zero-wait memory | 44.1 kHz 128 kbps | 26 MHz | [S] [S6] |
| Helix | ARM9TDMI / ARM920T / ARM9E, StrongARM, XScale (same set-up) | 44.1 kHz 128 kbps | 21 / 24 / 17, 17, 17 MHz | [S] [S6] |
| Helix | ARM7TDMI ... XScale (same set-up) | 48 kHz 320 kbps | 30 / 24 / 27 / 20 / 20 / 20 MHz | [S] [S6] |
| Helix | AT91SAM7S256 (ARM7TDMI) at 54 MHz, code in flash | low bit rate | 16 ms per frame, i.e. about 61 % or 33 MHz [D] | [M] [S7] |
| Helix (Teensy codec library) | Teensy 3.x, Cortex-M4 | up to 320 kbps | "with only 48 MHz" | [C] [S8] |
| Helix | RP2040, Cortex-M0+ | 320 kbps | "without issues", no figures | [C] [S9] |
| minimp3, float | STM32F411, Cortex-M4F at 100 MHz | 128 kbps | about 30 % load, i.e. about 30 MHz | [M] one forum user [S10] |
| minimp3, float | same poster's estimate | 320 kbps | "maybe about 70M" | estimate by the poster, not measured [S10] |
| minimp3, float | RP2040 (no FPU) | any | "too slowly to practically use" | [C] [S9] |
| libmad (Rockbox build) | Sansa Clip v2, ARM9E at 40 MHz | LAME 128 kbps | 26.35 MHz | [M] [S11] |
| OpenCore pvmp3, fixed-point | ESP32-S3 (LX7) at 240 MHz | 48 kHz 128 / 320 kbps | 13.1x / 10.6x real time, i.e. about 18 / 23 MHz [D] | [M] [S12] |
| OpenCore pvmp3 | ESP32 (LX6) at 240 MHz | 48 kHz 128 kbps | 3.2x real time, about 75 MHz [D] | [M] [S12] |
| minimp3 | Intel i7-6700K | conformance vectors | 1.5 to 2.8 million clock ticks per second of audio | [M] [S13]; x86 with SSE, says nothing about Cortex-M |

Not found: any figure for an nRF52840 or a Cortex-M7, any ARM figure in
minimp3's own tables, any Teensy codec library load measurement.

### 2.2 What this means for the nRF52840 (Cortex-M4F, 64 MHz)

All of the following are extrapolations [E]; none is a measurement on the
target.

| Decoder | 128 kbps, 44.1 kHz | 320 kbps | Basis |
|--|--|--|--|
| Helix fixed-point | 27 to 41 % (17 to 26 MHz) | 31 to 47 % (20 to 30 MHz) | ARM9E and ARM7TDMI simulator figures taken as bounds for a Cortex-M4; consistent with the Teensy "48 MHz" claim |
| libmad | about 41 % (26 MHz) | no figure | ARM9E measurement in Rockbox's tuned build; upstream libmad on Thumb-2 may differ |
| minimp3 float | about 47 % (30 MHz) | about 110 % (70 MHz): **not real time** | one user's F411 measurement scaled linearly by clock; the 320 kbps input is itself that user's guess |

Reading: MP3 at ordinary bit rates looks feasible on the nRF52840 with
any of the three, at a third to a half of the CPU; minimp3 at 320 kbps is
doubtful. The sources disagree enough that the first hardware task is to
measure milliseconds per frame on the real chip (cycle counter around
the decode call). If it is too slow: mono or lower-bit-rate files (the
speaker does not justify 320 kbps), or a fixed-point decoder (section 3).

### 2.3 RAM and ROM

| Decoder | Static tables (ROM) | Code | Per-instance RAM | Tag, source |
|--|--|--|--|--|
| Helix | 13446 bytes | 20744 bytes (ARM, ADS) | 23816 bytes heap; no writable globals; excludes input and PCM buffers | published [S6] |
| Helix (Adafruit wrapper) | "about 32 KB of flash" together | | "about 32 KB of RAM" | [C] [S14] |
| minimp3 | in the code figure | "30 kb" binary, x86 [S13]; Thumb-2 size unknown | `mp3dec_t` 6668 bytes, plus about 16.2 KB scratch on the stack during a frame, total about 23 KB | [D] from the struct definitions in `minimp3.h`; not measured |
| libmad | not counted | not counted | about 30 KB: `sbsample` 9216, overlap 4608, `samples` 9216, `filter` 4096, main data 2567, plus stack | [D] from `frame.h`, `synth.h`, `stream.h` |
| OpenCore pvmp3 | no figure | no figure | about 21.3 KB state, 1.5 KB input, 4.5 KB PCM | [M] by the port's author [S12] |

Add to any of them: one PCM frame buffer (4608 bytes) and an input buffer
(a 320 kbps frame is at most 1441 bytes; 4 KB is enough to decode, and
minimp3-based players commonly use 16 KB for reliable resync). minimp3
needs only `memcpy`, `memmove` and `memset` from libc and no allocator
(checked in the header).

### 2.4 Cortex-M7 (Teensy 4.1)

No published Cortex-M7 MP3 figure was found. By extrapolation [E] from the
Cortex-M4 numbers, with no credit for the M7's better per-MHz performance,
30 to 70 MHz of work is 5 to 12 % of a 600 MHz core. Even the heaviest
case is easy. The open point is the clock Hamnix Micro actually runs at: the
core is left at whatever the boot ROM set, and if that is far below
600 MHz the margin shrinks in proportion. The boot banner reports the
measured clock; that number decides whether the clock set-up must come
before audio. The M7 has a double-precision FPU; minimp3 uses single
precision only, so the same build serves both chips.

## 3. Candidate decoders and licences

The project is AGPL-3.0-or-later. "Combinable" below means the code can
be linked into, or shipped as part of, an AGPL-3.0-or-later firmware
image. The FSF's licence list [S15] is the reference for the compatibility
statements; this is not legal advice.

| Decoder | Format | Licence (as read from the upstream files) | Combinable? | Technical notes |
|--|--|--|--|--|
| minimp3 | MP3, also layers I/II | CC0-1.0 [S13] | Yes. FSF: CC0 is GPL-compatible; it grants no patent licence, which matters little now (3.2) | single header, float, passes ISO conformance on all vectors per its README, no allocator |
| dr_mp3 | MP3 | public domain (Unlicense) or MIT-0, by choice; states it is based on minimp3 [S16] | Yes | minimp3's core plus a pull-style API, seeking and its own chunk buffers; larger, no gain for a streaming process |
| PDMP3 | MP3 layer III | public domain / Unlicense [S17] | Yes | thesis reference code: `pow()`, `sin()`, `cos()` in double precision at run time, static float work arrays, `malloc`; not designed for speed. Not suitable |
| libmad | MP3, layers I/II | GPL-2.0-or-later (`COPYRIGHT` says "version 2 ... or (at your option) any later version") [S18] | Yes: taken under GPL-3.0, and AGPL-3.0 section 13 permits combining with GPL-3.0 code; that part stays under the GPL. Plain GPL-2.0-only would not be combinable | 32-bit fixed-point, 24-bit output, mature; upstream dormant since 2004; ARM assembly multiply option |
| Helix MP3 | MP3 | RPSL 1.0, or RCSL for those who have signed it with RealNetworks [S6] | **No** (3.1) | best published figures for small ARM; widely used in hobby projects regardless |
| OpenCore pvmp3 | MP3 | Apache-2.0 (as stated by the esphome port [S12]; upstream file headers not read) | Yes: FSF lists Apache-2.0 as GPLv3-compatible | fixed-point; not in the brief, found during research; the fallback if float is too slow |
| stb_vorbis | Ogg Vorbis | public domain (Unlicense) or MIT [S19] | Yes | float; Vorbis needs per-stream codebooks and large windows, so RAM is well above MP3's; no figure verified. Rockbox's Tremor: 20.16 MHz on ARM9E at 128 kbps [M] [S11] |
| libopus | Opus | BSD-3-Clause plus patent grants; fixed-point build via `FIXED_POINT` [S20] | Yes | ESP32-S3 at 240 MHz, 48 kHz stereo music: 6.6x real time float, 5.8x fixed [M] [S21], i.e. about 36 to 41 MHz [D]; that port uses 80 to 150 KB state and a 120 KB pseudo-stack. Too heavy for the nRF52840 as packaged there |
| libFLAC | FLAC | BSD-3-Clause for the libraries (`COPYING.Xiph`) [S22] | Yes | integer only; Rockbox's own decoder: 7.1 to 7.7 MHz on ARM9E [M] [S11]. Cheap to decode, large files |
| dr_flac | FLAC | public domain (Unlicense) or MIT-0 [S16] | Yes | single header; block buffer RAM depends on the file's block size |
| WAV PCM, IMA ADPCM | uncompressed, 4:1 | own code | n/a | no third-party code; 176 KB/s for CD-quality PCM, which the small flash file system cannot hold for long, and the SD card can |

### 3.1 Helix: what the licence text says

Read from `RPSL.txt` in a mirror of the Helix source [S6]:

* Section 4.1: a derivative work that contains covered code must "be
  licensed as a whole ... under the terms of this License and no other
  license except as provided in Section 4.2".
* Section 4.2 exempts independently developed modules only if they are
  "wholly subject to one of the Compatible Source Licenses" in Exhibit B,
  while "all Covered Code must be subject to the terms of this License".
* Exhibit B (dated October 2002) lists the GPL and LGPL with a footnote
  warning that their reciprocal terms may prohibit the combination, and
  that applying "non RPSL license terms, including without limitation the
  GPL, to Covered Code is expressly forbidden". The AGPL is not listed.
* Section 11 ends the licence on patent action against the licensor;
  section 12.5(b) ends it if local law prevents compliance.

The AGPL requires the whole combined work to be under the AGPL; the RPSL
requires its part to stay under the RPSL only. Both cannot hold for one
linked image. The FSF lists the RPSL as a free but GPL-incompatible
licence for this reason and for its choice-of-venue clause [S15]. The
RCSL is a separate agreement with RealNetworks and is not an open
licence. Conclusion: Helix, and wrappers around it such as Adafruit_MP3
and the Teensy codec library's MP3 part, cannot go into Hamnix Micro. Whether a
separately loaded Helix program on the file system would count as mere
aggregation is a legal question this note does not rely on.

### 3.2 MP3 patents

Fraunhofer IIS states that the MP3 licensing programme of Technicolor and
Fraunhofer "has been terminated" on 23 April 2017 [S23]. The statement
does not itself say the patents expired; press coverage does (the last
US ones in 2017). No patent licence is believed necessary today.

### 3.3 Recommendation

First implementation: **WAV (PCM) playback, then minimp3**.

* WAV needs no decoder and proves the driver, the ring and `/dev/audio`
  in isolation.
* minimp3's licence is the simplest possible fit. It is one unmodified
  header for `third_party/minimp3/` with `LICENSE` and `UPSTREAM`, plus a
  three-line C file of ours that defines `MINIMP3_IMPLEMENTATION`.
* It is single-precision float, which both targets execute in hardware,
  needs no allocator, and its state is the smallest of the candidates.
* It ships conformance vectors with reference output, which the staged
  plan uses.

Known risk: CPU cost on the nRF52840 (about half the CPU at 128 kbps by
extrapolation, possibly not real time at 320 kbps). If measurement
confirms it: first constrain the files (bit rate, mono), then switch to
a fixed-point decoder with a compatible licence, OpenCore pvmp3 or
libmad, after measuring both. Helix is excluded on licence. FLAC
(dr_flac) is the sensible second format for the SD-card target; Vorbis
and Opus are not worth their RAM on the nRF52840.

## 4. Staged plan

| Stage | Build | Test without hardware | Needs hardware |
|--|--|--|--|
| 0 | Host harness: the minimp3 wrapper compiled for the host, decoding the upstream vectors and a few ordinary files to raw PCM | compare with the upstream reference PCM and with a second decoder on the host; accept a difference of 1 LSB (float rounding), not a hash | no |
| 1 | Kernel ring, `/dev/audio`, `/dev/audioctl`, and a **fake sink** driver: a timer-paced consumer that takes 256 frames per 5.8 ms and writes them to a file or debug channel as WAV | in QEMU/Renode: a process writes a known sine and a ramp; the dumped WAV must match byte for byte; blocking, short writes, close-with-drain, forced underrun (pause the writer) and the counters | no |
| 2 | WAV player program (header parse, `rate`/`chans` to ctl, copy loop) | plays into the fake sink; output equals the file's data chunk | no |
| 3 | minimp3 as a C process, 20 KB stack, FP context | in the emulator for both targets: decode the vectors from the file system into the fake sink; compare with stage 0 output within 1 LSB; check the stack high-water mark; instruction counts per frame as a rough cost only (emulators are not cycle-accurate) | no |
| 4 | nRF52840 I2S driver behind the same driver interface | register-level unit test of the rate table against the table in 1.2; emulator support for the I2S peripheral is unknown | Feather nRF52840 Express, I2S amplifier breakout: sine tone, LRCK measured, `TXPTRUPD` on a pin, deliberate late pointer to learn the underrun behaviour, flash erase during playback |
| 5 | MP3 on the nRF52840 | | milliseconds per frame by cycle counter at 64, 128, 192, 320 kbps; minimum ring fill; decide on fallbacks from the numbers |
| 6 | RT1062 SAI driver, interrupt mode, audio PLL | PLL and divider arithmetic checked by script against 1.3 | Teensy 4.1 with the same breakout; then eDMA |
| 7 | Later: volume ramp on start/stop, software resampler or 24-bit mode for the nRF52840 pitch error, FLAC, a mixer, capture | | |

Stages 0 to 3 give a tested playback path with no hardware. The driver
interface (start, stop, set rate returning the actual rate, next-block
callback) is fixed at stage 1, so all three sinks are interchangeable.

## 5. Open questions and what was NOT verified

* Decisions wanted: accept off-pitch playback on the nRF52840 at first;
  the nRF52840 RAM budget with a shell running; flash erase during
  playback; which DAC or amplifier goes on the board.
* **No CPU figure in this note was measured on an nRF52840 or an RT1062.**
  The nRF52840 loads in 2.2 and the Cortex-M7 loads in 2.4 are
  extrapolations.
* The minimp3 Cortex-M figure rests on one forum post by one user [S10];
  compiler, flags and file are unknown. Its 320 kbps number is a guess.
* Helix figures are from an ARM simulator with ideal memory, 2003 [S6].
  The Teensy codec library publishes no load figures; its "48 MHz" line
  is a claim. Frank Boesing's forum measurements were not found.
* Could not be fetched: the Rockbox wiki codec table (its numbers here
  come from the author's forum post [S11]), the MPlayer list thread,
  Silicon Labs AN1112 and Microchip AN1367 (Helix on EFM32 and PIC32),
  and the MAX98357A product page (its facts are from search summaries).
* minimp3 and libmad RAM figures are sums of struct fields read from the
  headers, not linker-map or run-time measurements. minimp3's Thumb-2
  code size is unknown.
* nRF52840: behaviour when `TXD.PTR` is not updated (repeat of the last
  block is hearsay); accuracy of HFCLK without the crystal; duration of
  the CPU stall on internal flash erase; I2S errata for the chip revision
  on the board; whether the emulator models I2S. None checked.
* DACs: accepted bit-clock-per-frame ratios (32 fs for the nRF52840 in
  16-bit mode, 48 fs in 24-bit mode) for all three parts; MAX98357A
  output power; UDA1334A lifecycle; stock for any of them.
* RT1062: the Teensy library code was read through a summarising fetch,
  `set_audioClock()` itself was not seen; register use must be redone
  from the reference manual. The actual boot ROM core clock is not known
  to this note. eDMA with the data cache on the M7 not studied. RT117x
  not studied.
* OpenCore pvmp3's Apache-2.0 licence is taken from the esphome
  component page, not from the upstream source files. Opus and FLAC
  figures are from other architectures (Xtensa, ARM9E).
* stb_vorbis and libopus RAM needs on Cortex-M: no figure verified.
* Whether a file-system-loaded C program with a 20 KB stack and
  floating point works today.

## 6. Sources

Fetched 2026-11-27. Downloaded copies used for [D] figures are in
`/var/tmp/hackerslide-agent/dl-audio-research/` (untrusted data).

* [S1] Nordic, nRF52840 Product Specification, I2S chapter: https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/i2s.html
* [S2] PJRC Teensy Audio library, `output_i2s.cpp`: https://github.com/PaulStoffregen/Audio/blob/master/output_i2s.cpp
* [S3] Analog Devices MAX98357A: https://www.analog.com/en/products/max98357a.html
* [S4] Texas Instruments PCM5102A: https://www.ti.com/product/PCM5102A
* [S5] NXP/Philips UDA1334ATS data sheet (mirror): https://www.farnell.com/datasheets/809141.pdf
* [S6] Helix fixed-point MP3 decoder, `docs/cpuusage.xls`, `docs/memory.xls`, `RPSL.txt`, `LICENSE.txt` (mirror): https://github.com/ultraembedded/libhelix-mp3
* [S7] mikrocontroller.net, ARM MP3/AAC Player: https://www.mikrocontroller.net/articles/ARM_MP3/AAC_Player
* [S8] Frank Boesing, Arduino-Teensy-Codec-lib README: https://github.com/FrankBoesing/Arduino-Teensy-Codec-lib
* [S9] minimp3 issue 110 (RP2040 reports): https://github.com/lieff/minimp3/issues/110
* [S10] ST community thread, post by AScha.3: https://community.st.com/others-hardware-and-software-57/optimizing-throughput-for-high-fidelity-320kbps-mp3-decoding-on-stm32-systems-167570
* [S11] Hydrogenaudio, "Codec performance comparison", posts by saratoga: https://hydrogenaudio.org/index.php?msg=713455
* [S12] esphome micro-mp3 (OpenCore fork), README and decode benchmark: https://components.espressif.com/components/esphome/micro-mp3/versions/0.4.0/examples/decode_benchmark
* [S13] minimp3 README, `minimp3.h`, `LICENSE`: https://github.com/lieff/minimp3
* [S14] Adafruit, Native MP3 decoding on Arduino: https://learn.adafruit.com/native-mp3-decoding-on-arduino/overview
* [S15] FSF licence list (RPSL, CC0, Unlicense, Modified BSD, Expat, Apache-2.0, AGPLv3 entries): https://www.gnu.org/licenses/license-list.en.html
* [S16] dr_libs, `dr_mp3.h` and `dr_flac.h`: https://github.com/mackron/dr_libs
* [S17] PDMP3, README and `pdmp3.c`: https://github.com/technosaurus/PDMP3
* [S18] libmad `README`, `COPYRIGHT`, headers (mirror): https://github.com/markjeee/libmad
* [S19] stb_vorbis: https://github.com/nothings/stb/blob/master/stb_vorbis.c
* [S20] libopus `COPYING` and `README`: https://github.com/xiph/opus
* [S21] esphome micro-opus decode benchmark: https://components.espressif.com/components/esphome/micro-opus/versions/0.4.0/examples/decode_benchmark
* [S22] FLAC `COPYING.Xiph` and README: https://github.com/xiph/flac
* [S23] Fraunhofer IIS, mp3: https://www.iis.fraunhofer.de/en/ff/amm/consumer-electronics/mp3.html
