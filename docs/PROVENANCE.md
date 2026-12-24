# Where the code came from

Hamnix Micro is a fork of [Hamnix](https://github.com/HamnixOS/Hamnix), David
Hamner's x86-64 operating system written in the same language, Adder.  The
files below were taken from Hamnix at commit
`1c5d976ac08fa89d58eb6a703db5f4153c5398a9` (licence GPL-3.0-or-later,
Copyright David Hamner; Hamnix Micro is AGPL-3.0-or-later, and GPLv3
section 13 allows the combination).  Everything else in this tree was
written for Hamnix Micro.

They are ordinary source files here.  Until version 0.8 they were kept as
byte-identical copies, checked by hash, and changed only by patch files
applied at build time (one set per board); that scheme is gone.  A file is
edited in place, and what differs between boards is a named size in the
board's directory (`boards/<board>/config.ad` for the kernel, `progs.ad` for
programs, `shell.ad` for the shell).  The first line of each file still names
its origin.

To see what has changed in a file since it was taken: drop its first three
lines (the origin header) and compare with `git show 1c5d976a:<Hamnix path>`
in a Hamnix checkout.  A fix made in Hamnix is taken by hand, like a change
from any other related project.

| File here | Hamnix path | State when the patch scheme was retired |
|---|---|---|
| `fs/tmpfs.ad` | `fs/tmpfs.ad` | table, chunk and name sizes come from the board (board.config) |
| `fs/vfs_mount.ad` | `fs/vfs_mount.ad` | as taken |
| `lib/p9dir.ad` | `lib/p9dir.ad` | as taken |
| `lib/9p/9p.ad` | `lib/9p/9p.ad` | as taken |
| `user/hamnix/echo.ad` | `user/echo.ad` | as taken |
| `user/hamnix/cat.ad` | `user/cat.ad` | as taken |
| `user/hamnix/ls.ad` | `user/ls.ad` | listing buffer size comes from the board (board.progs) |
| `user/hamnix/cp.ad` | `user/cp.ad` | as taken |
| `user/hamnix/rm.ad` | `user/rm.ad` | as taken |
| `user/hamnix/mkdir.ad` | `user/mkdir.ad` | as taken |
| `user/hamnix/wc.ad` | `user/wc.ad` | as taken |
| `user/hamnix/head.ad` | `user/head.ad` | as taken |
| `user/hamnix/grep.ad` | `user/grep.ad` | buffer sizes come from the board (board.progs) |
| `user/hamnix/hamsh.ad` | `user/hamsh.ad` | arena and buffer sizes come from the board (board.shell); history is a packed ring |
| `lib/p9.ad` | `lib/p9.ad` | as taken |
| `lib/perror.ad` | `lib/perror.ad` | as taken |
| `lib/regex.ad` | `lib/regex.ad` | table sizes come from the board (board.progs) |
| `lib/hamcomplete.ad` | `lib/hamcomplete.ad` | as taken |
| `lib/passwd/passwd.ad` | `lib/passwd/passwd.ad` | table size comes from the board (board.progs) |
| `fs/fat.ad` | `fs/fat.ad` | 8.3 conversion refuses a name that is not 8.3 (it cut it); create, write and remove find an entry by its long or short name, create makes long-name slots, remove removes them; names up to 255 (2026-12-04); `fat_mkdir`: a directory, with long-name slots when its name needs them (`_fat_put_long_entry`, split from `_fat_create_long`); `fat_listdir` leaves out a directory's `.` and `..` entries (2026-12-11); the FAT sector read last, one data sector and the place in four files' chains are kept between calls, whole sectors are read into the caller's memory and written from it, a chain is freed a FAT sector at a time, a file's new cluster is not zeroed, cluster numbers and the boot sector are checked (2026-12-24) |
| `user/hamnix/mv.ad` | `user/mv.ad` | as taken |
| `user/hamnix/touch.ad` | `user/touch.ad` | as taken |
| `user/hamnix/tail.ad` | `user/tail.ad` | as taken |
| `user/hamnix/sort.ad` | `user/sort.ad` | buffer sizes come from the board (board.progs) |
| `user/hamnix/uniq.ad` | `user/uniq.ad` | as taken |
| `user/hamnix/tr.ad` | `user/tr.ad` | as taken |
| `user/hamnix/date.ad` | `user/date.ad` | as taken |
| `user/hamnix/df.ad` | `user/df.ad` | as taken |
| `user/hamnix/free.ad` | `user/free.ad` | as taken |
| `user/hamnix/ps.ad` | `user/ps.ad` | as taken |
| `user/hamnix/kill.ad` | `user/kill.ad` | as taken |
| `user/hamnix/od.ad` | `user/od.ad` | as taken |
| `user/hamnix/tee.ad` | `user/tee.ad` | as taken |
| `user/hamnix/cut.ad` | `user/cut.ad` | as taken |
| `user/hamnix/seq.ad` | `user/seq.ad` | as taken |
| `user/hamnix/vi.ad` | `user/vi.ad` | line store size comes from the board (board.progs) |
| `user/hamnix/p9srv_demo.ad` | `user/p9srv_demo.ad` | as taken |

`make test` (part 2) checks that every file in this table exists and names
its origin, that no patch files are left, and that every board's
`config.ad`, `progs.ad` and `shell.ad` define the same names.

## Other sources used for the Teensy 4.1 kit (2026-11-29)

Not files from Hamnix; listed here so that every outside source is in one
place.

* The font of the colour panel console: X.Org `font/misc-misc`, commit
  c4e2af05583764fae3d0b2aa20d5c93b031cbcbf, public domain ("Public domain
  font.  Share and enjoy."), kept unmodified in third_party/misc-fixed-6x13
  (hashes in its UPSTREAM); scripts/bdf2c.py turns its printable ASCII into
  the glyph table of drivers/display/font6x13.c at build time.
* The small font of /dev/draw (op `small`, 2026-12-11): 4x6.bdf of the same
  repository at the same commit, public domain (the same statement in the
  file), kept unmodified in third_party/misc-fixed-4x6 (hashes and how the
  file was checked in its UPSTREAM); scripts/bdf2c.py makes the glyph table
  of drivers/display/font4x6.c at build time.
* The PSRAM pad, clock and timing values of soc/imxrt1062/psram.ad: PJRC's
  Teensy 4.1 start-up, teensy4/startup.c (configure_external_ram) in
  PaulStoffregen/cores: register values, facts about what runs on every
  Teensy 4.1 with PSRAM, cited where used; no code copied.  Checked again
  on 2026-12-03 against cores commit 27adf00 (configure_external_ram,
  flexspi2_psram_size): the probe order, the LUT, the values of MCR0-2,
  AHBCR, the AHB buffers, FLSHCR1/2 and the clock are the same, and the
  pads' SION bit (mux value 0x18) was added from it; tests/imxrt/kittest_main.ad
  checks each value.  Licence of that file: MIT with PJRC's added clause
  (Copyright (c) 2019 PJRC.COM, LLC; "If the Software is incorporated into
  a build system that allows selection among a list of target devices,
  then similar target devices manufactured by PJRC.COM must be included in
  the list ... and selectable in the same manner").  Hamnix Micro takes
  facts (register values and their order), not code, and builds for the
  Teensy 4.1 itself, a PJRC device.
* The data cache's enable and clean sequences in soc/imxrt1062/soc.ad
  (dcache_enable, dcache_disable, dcache_clean_range): the ARMv7-M
  architecture reference manual (B2.2, B4.8) in the order of ARM's CMSIS
  core_cm7.h SCB_EnableDCache / SCB_CleanDCache_by_Addr (Apache-2.0); no
  code copied.
* The CardKB's key codes in drivers/input/cardkb.ad: M5Stack's CardKB
  firmware (M5-ProductExampleCodes, Unit/CARDKB/firmware_328p/
  CardKeyBoard.ino, its KeyMap table): the values the keyboard sends; no
  code copied.
* The ST7796 commands and timing of drivers/display/st7796.ad: the Sitronix
  ST7796S data sheet V1.0.
* The LPSPI and clock-root limits: NXP IMXRT1060CEC rev 0.1 (table 57) and
  the i.MX RT1060 reference manual rev 3 (table 14-5).

## The gesture shell (2026-12-01)

* Icons: Lucide (lucide-static 0.460.0 on npm), ISC licence; 53 SVG files
  (four of them, for the Phone and Messages apps, fetched 2026-12-14)
  kept unmodified in third_party/lucide with the licence and hashes in its
  UPSTREAM (`make test-teensy` checks them). scripts/lucide2mask.py draws
  them into 4-bit alpha masks at build time (drivers/display/icons.c).
* flick (user/progs/flick.ad, lib/flick/) takes the ideas and the look of
  Flick, David Hamner's Linux phone shell (GPL-3.0; Rust, Slint, QML): the
  palette, an app grid, edge gestures, cards for open apps. No Flick code is
  used. ([`flick-micro.md`](flick-micro.md))

## Sound (2026-12-02)

* The MQS route and its register values in soc/imxrt1062/mqs.ad,
  soc/imxrt/sai.ad and soc/imxrt/edma.ad: PJRC's Teensy Audio library
  (PaulStoffregen/Audio, output_mqs.cpp AudioOutputMQS::begin/config_i2s
  and utility/imxrt_hw.cpp set_audioClock; MIT licence): SAI3 feeding MQS,
  two 16-bit words a frame, bit clock MCLK / 8 from MCLK 1, MCLK 256 fs
  from PLL4 through the SAI3 pre-divider 4 and divider n2, the GPR1/GPR2
  settings, the MQS pins' mux (pins 10 and 12, ALT2), eDMA moving 16 bits a
  request from a double buffer with interrupts at the half and the end.
  Values and the order of the steps, cited where used; no code copied (the
  PLL fraction is computed differently: exact, DENOM 24,000,000).  Every
  register constant is checked against NXP's MIMXRT1062.h
  (tests/imxrt/check_regs.py, which now also reads the eDMA TCD members and
  the DMAMUX request numbers from it).
* The microphone's receiver set-up in soc/imxrt/sai.ad (sai_mic_setup) and
  soc/imxrt1062/mic.ad: the same library's I2S values (output_i2s.cpp
  AudioOutputI2S::config_i2s; MIT licence): MCLK 256 fs, bit clock MCLK / 4,
  BCP FSP FSE, two 32-bit words; and that SAI1's second data input is
  Teensy pin 6 (input_i2s_quad.cpp).  Values, no code copied (2026-12-23).
* The IMA ADPCM decoder of user/progs/play.ad and the encoder/decoder of
  tests/imxrt/audio_gen.py: written from the IMA's published algorithm (the
  Interactive Multimedia Association's "Recommended Practices for Enhancing
  Digital Audio Compatibility in Multimedia Systems", 1992, as used by
  Microsoft's WAVE format 0x11); the step-size and index tables are that
  standard's.  No code copied.
* Seven more Lucide icons (music, play, pause, skip-forward, volume-2,
  minus, plus) for the Music app, same version and licence as above.
* The MP3 decoder lib/mp3/minimp3.ad is a port to Adder of minimp3
  (lieff/minimp3, commit 48e3a085f0e1a99446b34614e1e7f17f09dc2e82, CC0 1.0:
  a public-domain dedication; the port is CC0 too), the Layer III path
  without SIMD, function for function; lib/mp3/tables.ad is generated from
  its header (scripts/mp3tables.py).  The header is kept unmodified in
  third_party/minimp3 (UPSTREAM: hashes, checked by `make test-teensy`)
  and compiled only on the host, as the tests' reference decoder.  Helix
  (RealNetworks RPSL/RCSL) was not used ([`audio.md`](audio.md), A.10).
* lib/mp3/probe.ad (ID3v2, Xing/Info/VBRI), lib/mp3/seek.ad (the frame
  index), play's WSOLA (-s) and lib/flick/books.ad: written here from the
  ID3v2.3/2.4 and ID3 chapter-frame specifications (id3.org), the Xing and
  VBRI header layouts as LAME and Fraunhofer publish them, and WSOLA as
  described by Verhelst and Roelands (ICASSP 1993).  No code copied.
* The test MP3s (tests/imxrt/mp3_gen.py, tests/imxrt/mp3vec): synthetic
  tones and noise made by the script, encoded by ffmpeg/libmp3lame; no
  third-party recordings.
* Eight more Lucide icons (book-headphones, chevron-left, gauge, list,
  moon, rotate-ccw, rotate-cw, skip-back) for the Audiobooks app, same
  version and licence.
* Eleven more (folder, file-text, file-music, file-pen-line, copy,
  clipboard-paste, scissors, ellipsis-vertical, folder-plus, file-plus,
  pencil) for flick's Files app and editor, same version and licence.
* Files' dates (lib/flick/files.ad, fx_date): days since 1970 to a date
  written from Howard Hinnant's published civil_from_days algorithm
  ("chrono-Compatible Low-Level Date Algorithms"); no code copied.
* No MP3 decoder is included.  If one is wanted: minimp3 (CC0) fits the
  licence; Helix (RealNetworks RPSL/RCSL) does not ([`audio.md`](audio.md),
  section 3).
* The USB device stack (drivers/usb/, user/progs/usb.ad,
  usbdisk.ad, mtpd.ad, pingd.ad; docs/usb.md): written from the
  specifications, no code copied: USB 2.0 (chapter 9) and the Interface
  Association ECN; CDC 1.2 with PSTN 1.2 (ACM), ECM 1.2 and NCM 1.0 (the
  NTB16 layout, GET_NTB_PARAMETERS, the notifications); USB Mass Storage
  Class Bulk-Only Transport 1.0 and the SCSI commands of SPC/SBC; MTP 1.1 /
  PIMA 15740 (containers, the operations, datasets and property codes);
  RFC 826 (ARP), 792 (ICMP), 4861 and 4443 (neighbour discovery, ICMPv6)
  and 4291 (the EUI-64 interface identifier) for pingd.  How Linux's
  cdc_ncm, usbnet and libmtp use those (the NTB sizes they accept, the
  connection notification, the interface string "MTP") was read in their
  sources as documentation.  (The retired Feather's nRF52840 controller
  driver, soc/nrf52/usbd.ad, is in the tag feather-legacy: Nordic's errata
  writes from its errata document, nrfx_usbd.c read, not copied.)

## Networking and SSH (2026-12-03)

* lib/crypto/c25519.ad (X25519 and Ed25519) is a port to Adder of
  TweetNaCl (tweetnacl.cr.yp.to, release 20140427, public domain):
  crypto_scalarmult, crypto_sign, crypto_sign_open and the field and group
  code under them, function for function; lib/crypto/sha2.ad's SHA-512
  compression is its crypto_hashblocks.  The two files are kept unmodified
  in third_party/tweetnacl (UPSTREAM: hashes; `make test` checks them) and
  are not compiled.  Hamnix has an Ed25519 verifier ported from the same
  source (lib/ed25519.ad) and an SSH server with other algorithms; neither
  was copied: this port follows TweetNaCl directly.
* lib/crypto/sha2.ad (SHA-256), lib/crypto/chacha.ad (ChaCha20, Poly1305,
  chacha20-poly1305@openssh.com) and lib/crypto/rand.ad: written from FIPS
  180-4, RFC 8439 (Poly1305 in the 26-bit-limb form of Andrew Moon's
  public-domain poly1305-donna, read, not copied) and OpenSSH's
  PROTOCOL.chacha20poly1305.  The known-answer vectors (lib/crypto/kat.ad,
  katmini.ad, tests/crypto/kat.json) are those of RFC 6234/FIPS 180, RFC
  7748, RFC 8032 and RFC 8439, each checked against OpenSSL through Python's
  `cryptography` when they were generated (tests/crypto/vectors.py), and a
  few made with it.
* netd (netrx until 2026-12-03), ping, nc, lib/net/dial.ad: written from RFC 791 (IPv4), 792
  (ICMP), 768 (UDP), 9293 and 6298 (TCP and its retransmission timer), 826
  (ARP), 2131 and 2132 (DHCP), 4861/4443/4291 (as pingd before) and Plan 9's
  ip(3) for the shape of /net.  No code copied.
* ssh: written from RFC 4251-4254 (the SSH protocols), 8731 (curve25519-
  sha256), 8709 (ssh-ed25519) and OpenSSH's PROTOCOL documents (the
  chacha20-poly1305 cipher, strict key exchange); OpenSSH's sources were
  read as documentation of what its client sends.  No code copied.

## TLS 1.3 (2026-12-13)

* lib/crypto/aes.ad (AES encryption and GCM) is a port to Adder of BearSSL's
  constant-time code (bearssl.org, Thomas Pornin, MIT licence: "Copyright
  (c) 2016 Thomas Pornin", the licence's text as in BearSSL's LICENSE.txt,
  which allows use, copying, modification and distribution with that notice
  kept): src/symcipher/aes_ct.c (the bitsliced S-box after Boyar and
  Peralta, br_aes_ct_ortho, the key schedule), aes_ct_enc.c, the counter
  loop of aes_ct_ctr.c and src/hash/ghash_ctmul32.c, function for function,
  read from BearSSL's git (gitweb, HEAD of 2026-12-13). The MIT licence is
  compatible with this tree's AGPL-3.0-or-later.
* lib/crypto/bn.ad, rsa.ad, ecdsa.ad, hkdf.ad, lib/tls/tls.ad, x509.ad, and
  ChaCha20-Poly1305's AEAD and SHA-384 added to chacha.ad and sha2.ad:
  written from RFC 8446 (TLS 1.3), 5280 (X.509), 6125 (names), 8017
  (RSA), 5869 (HKDF), 2104 (HMAC), 8439 (the AEAD), 6066 and 8449 (record
  sizes), FIPS 186-4 and SEC 1 (ECDSA; the curve formulas from the
  Explicit-Formulas Database, "dbl-2001-b" and "add-2007-bl"), FIPS 180-4
  (SHA-384) and Koc, Acar and Kaliski's paper on Montgomery
  multiplication. No code copied. H. Hinnant's public-domain
  days_from_civil and civil_from_days algorithms (the dates of
  certificates) are written out from their description.
* The known answers (lib/tls/tlskat.ad, made by tests/crypto/gentlskat.py):
  FIPS 197, McGrew and Viega's GCM test case 4, RFC 8439 2.8.2, RFC 4231,
  RFC 5869 A.1 and the values of RFC 8448's section 3 trace, checked
  against OpenSSL through Python's `cryptography` where it can compute
  them; the signatures made from fixed seeds and checked with it.
* No trust roots are in the tree; net.md 2c says where to get Mozilla's
  (curl's cacert.pem, MPL-2.0) and how to put them on a device.

## The Teensy 4.1's USB device controller (2026-12-04)

* soc/imxrt1062/usbdc.ad (the RT1062's USB1, ChipIdea, in device mode) and
  soc/imxrt1062/dmamap.ad: written from NXP's i.MX RT1060 reference manual
  rev. 3 (chapter 42: the device data structures, 42.5.5, and the device
  operational model, 42.5.6, with the register chapters 42.7; chapter 43
  USBPHY; 14 PLL_USB1; 16.6.2 PMU_REG_3P0), register names and bits checked
  against NXP's MIMXRT1062.h (tests/imxrt/check_regs.py).  Facts, no code,
  from PJRC's Teensy 4 core (PaulStoffregen/cores commit 27adf00,
  teensy4/usb.c usb_init and usb_isr, startup.c usb_pll_start; MIT with
  PJRC's added clause, as above): the PMU_REG_3P0 value (3.0 V, brown-out
  offset 6, linear regulator on), BURSTSIZE 0x0404, the reset of a
  controller a bootloader left running with a 25 ms pause, the PLL3 steps
  (after NXP's engineering bulletin EB790), that the queue heads live in
  DTCM and that the controller's DMA reaches it, the 134-baud reboot
  request PJRC's firmware answers (not taken: section 7 of docs/usb.md).
  That the unused half of an endpoint is set to the bulk type is what
  other ChipIdea drivers do (Linux's chipidea udc, TinyUSB's dcd_ci_hs),
  known and not read for this work.  PJRC's vendor and product ids
  (16C0:0483) are not used: docs/usb.md, section 2.
* tests/imxrt/models/usb_model.ad (the controller and PHY as a register
  model), tests/imxrt/usbsys_renode.py (a USB host in Python that answers
  like the retired Feather's Renode model, tag feather-legacy) and
  tests/imxrt/usb_t41_test.py:
  this tree's own, from the same manual and USB 2.0.


## The hamsh language engine (2026-12-04)

* lib/py/*.ad (the tokenizer, parser, compiler, bytecode VM, object heap
  and collector, built-in types and modules of hamsh's Python): this
  tree's own, written from the Python language reference and library
  documentation (docs.python.org, 3.12) for the semantics, and from
  CPython's observable behaviour (its output for the corpus).  The
  bytecode is our own design in the manner of CPython's before 3.11 (a
  value stack, a block stack for try/with); no CPython or MicroPython code
  was read or copied for it.  Float to text is Steele and White's / Guy
  Steele's "Dragon4" (free-format and fixed-format digit generation with
  big integers), from the 1990 PLDI paper, written fresh.
* tests/pycompat/basics/*.py: 410 files copied unmodified from MicroPython's
  tests/basics (github.com/micropython/micropython, commit
  cb9c46b274a3eb114c114f55e23d859885c8f68b, 2026-12-04; MIT licence,
  Copyright (c) 2013-2026 Damien P. George and contributors; the licence
  is tests/pycompat/basics/LICENSE).  Their .exp files are what CPython 3.13
  printed for them (tests/pycompat/basics/PROVENANCE); the 67 that come
  with an .exp of MicroPython's own were taken from it as it is.
* lib/py/fdlibm.ad (exp, log, pow, sin, cos, tan, atan, atan2 of the `math`
  module and of `**`; 2026-12-24) is a port to Adder of FreeBSD's msun,
  which is Sun's fdlibm: `lib/msun/src` of freebsd-src at the tag
  `release/14.1.0`, the files e_exp.c, e_log.c, e_pow.c, s_sin.c, s_cos.c,
  s_tan.c, k_sin.c, k_cos.c, k_tan.c, s_atan.c, e_atan2.c, e_rem_pio2.c and
  k_rem_pio2.c, each written again statement for statement with its
  constants.  Their licence is Sun's notice ("Copyright (C) 1993 [2004] by
  Sun Microsystems, Inc. All rights reserved. Developed at SunPro [SunSoft],
  a Sun Microsystems, Inc. business. Permission to use, copy, modify, and
  distribute this software is freely granted, provided that this notice is
  preserved."), which is kept in the file's header.  Not taken: msun's
  scalbn (it is musl's, MIT): `_fd_scale` there is this tree's own.  How
  the port was checked: the 13 C files built on the PC with a small header
  in place of math_private.h, and 40,123 arguments (41,600 pairs for pow
  and atan2: the special values, the ends of every range, random bits)
  given to both: every result the same bit for bit.
* tests/pycompat/scripts, tests/pycompat/bench: this tree's own.

## The logo

The logo, `docs/img/logo.svg`, is Hamnix's: David Hamner's own drawing of
a pig, added to Hamnix in its commit `e95e5abd` ("README: add Plan 9-style
logo", 2026-05-25; the copy here is Hamnix's `packages/logo.svg`, whose
colours follow `currentColor`), used in Hamnix Micro by him (2026-12-17).
The file's header says what was changed: the page cropped to the drawing,
the editor's view settings dropped, every shape in `currentColor`, and a
style for dark backgrounds.  `scripts/logo2c.py` makes the panel's boot
splash and flick's small logo from it at build time.
