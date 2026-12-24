#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Teensy 4.1 kit as a whole system in QEMU: the Teensy's memory (as
# tests/imxrt/t41mem.sh), the kit's panel, touch panel and keyboard as models
# under their unchanged drivers (tests/imxrt/kitsys/devices.ad), and the
# Teensy's programs in /bin, the shell `flick` among them.  Then the gesture
# shell is driven through the models' files (/dev/model/touch, cardkb) and
# photographed (/dev/model/panel `frame NAME`, the second UART, written to a
# file): tests/display/kitframes.py turns the frames into PNGs in
# build/imxrt/kitsys/frames/ and tests/imxrt/kitsys_check.py checks pixels,
# regions and text of each (docs/flick-micro.md, section 7).
#
#   KITSYS_SCRIPT=FILE   type FILE's lines at the shell instead of the test's
#                        own session (to look at something by hand); frames
#                        are converted, nothing is checked
#   KITSYS_SESSION=FILE  source FILE instead of tests/imxrt/kitsys_session.sh
#                        (a part of the session, with its helpers); frames are
#                        converted, nothing is checked
#   KITSYS_TAG=NAME      work in build/imxrt/NAME (default kitsys): a second
#                        run beside the session's (tests/imxrt/kitboot5.sh)
#   KITSYS_CARD_FILL=FILE  a shell file sourced once the card is made, to
#                        put more on it (tests/imxrt/kitlists.sh's large
#                        folders)
#   KITSYS_CARD_RUNLEVEL=N   put etc/runlevel with N on the card before the
#                        boot: the boot shell enters level N by itself
#   KITSYS_SPLASH_FRAME=1  the frame `boot-splash` is taken when flick first
#                        turns the panel to portrait (what the boot showed)
#   KITSYS_FLASH=1       the image also has the Teensy's flash region driver
#                        over its model (tests/imxrt/etc_test.py)
#   KITSYS_NOMIC=1       the kit has no microphone (tests/imxrt/kitnomic.sh)
#   KITSYS_PHONE=1       the emulated modem (tests/phone/modem.py) is at the
#                        other end of /dev/eia2 (the Teensy's LPUART driver
#                        on the LPUART model, whose wire is QEMU's fourth
#                        UART: tests/imxrt/kitsys/devices.ad), and phoned,
#                        phone and sms are in /bin (tests/imxrt/kitphone.sh);
#                        the session's `modem` writes the modem's script,
#                        $B/modem.log is its log
#                        and the card has etc/phone.conf (poll 20, sleep on):
#                        the boot shell starts phoned as a service
#   KITSYS_LATENESS=GAP:STALL  the emulator stopped for 1..STALL ms every
#                        0..GAP ms (tests/imxrt/lateness.py): a busy host on
#                        purpose, for the checks that must not depend on it
#   KITSYS_LAG=MS        after each command's answer the driver waits 0..MS
#                        ms more (at random) before the next: a busy PC's
#                        slow test driver, the other half of a busy host
#                        (the emulator is not slowed; with sleep=on an idle
#                        guest's clock runs on meanwhile, the sound too);
#                        tests/imxrt/etc_test.py takes both knobs too
#   KITSYS_MODEM=NAME    ... the modem's personality (generic, simcom,
#                        quectel; default quectel)
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
T=build/teensy41
B=build/imxrt/${KITSYS_TAG:-kitsys}; mkdir -p $B
QEMU="${QEMU:-qemu-system-arm}"
fails=0
ok()  { echo "[kitsys] ok: $1"; }
bad() { echo "[kitsys] FAIL: $1"; fails=$((fails+1)); }
for f in $T/hmicro.elf $T/user/hamsh $T/user/flick $T/user/play $T/user/edit $T/c/font6x13.o $T/c/font4x6.o $T/c/icons.o build/startup.o; do [ -f $f ] || { echo "FAIL: $f missing (make; make BOARD=teensy41)"; exit 1; }; done
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
T41_TAG=${KITSYS_TAG:-kitsys}
# with PSRAM (7 MB of tests/imxrt/t41image.sh's stand-in: the program arena
# 8 MB give): flick, play and edit run there (boards/teensy41/board.mk), the
# shell on-chip
T41_PSRAM_MB=7
T41_SWAPS="boards/mps2_an500/devices.ad=tests/imxrt/kitsys/devices.ad soc/imxrt/reg.ad=tests/imxrt/models/reg.ad soc/imxrt/delay.ad=tests/imxrt/models/delay.ad"
T41_OBJS="$T/c/font6x13.o $T/c/font4x6.o $T/c/icons.o"
PROGS="halt echo cat ls cp rm mkdir wc head grep ps hamsh uptime uname free sleep flick play rec edit plumb"
# KITSYS_FLASH=1 (tests/imxrt/etc_test.py's image): the Teensy's flash region
# driver (soc/imxrt1062/progflash.ad, flexnor.c compiled for the tests) over
# the model of FlexSPI1 and the chip, whose memory is the emulator's flash
# model area
if [ -n "${KITSYS_FLASH:-}" ]; then
    mkdir -p $B
    python3 -I tests/imxrt/etcsys_patch.py tests/imxrt/kitsys/devices.ad $B/devices_flash.ad || exit 1
    clang $CPU -O2 -std=c11 -ffreestanding -nostdlibinc -fno-pic -ffunction-sections -fdata-sections -Wall -Wextra -Werror -isystem lib/cshim/include -fno-builtin -fno-jump-tables -c soc/imxrt1062/flexnor.c -o $B/flexnor_c.o || exit 1
    T41_SWAPS="boards/mps2_an500/devices.ad=$B/devices_flash.ad soc/imxrt/reg.ad=tests/imxrt/models/reg.ad soc/imxrt/delay.ad=tests/imxrt/models/delay.ad"
    T41_OBJS="$T41_OBJS $B/flexnor_c.o"
fi
# KITSYS_SPLASH_FRAME=1 (tests/imxrt/kitboot5.sh): the devices take the frame
# `boot-splash` at the first portrait MADCTL (KIT_SPLASH_FRAME in
# tests/imxrt/kitsys/devices.ad)
if [ -n "${KITSYS_SPLASH_FRAME:-}" ]; then
    dev=$(printf '%s\n' $T41_SWAPS | sed -n 's#^boards/mps2_an500/devices.ad=##p')
    sed 's/^KIT_SPLASH_FRAME: uint32 = 0$/KIT_SPLASH_FRAME: uint32 = 1/' "$dev" > $B/devices_splash.ad || exit 1
    grep -q '^KIT_SPLASH_FRAME: uint32 = 1$' $B/devices_splash.ad || { echo "FAIL: KIT_SPLASH_FRAME not found in $dev"; exit 1; }
    T41_SWAPS="${T41_SWAPS/boards\/mps2_an500\/devices.ad=$dev/boards/mps2_an500/devices.ad=$B/devices_splash.ad}"
fi
# KITSYS_NOMIC=1 (tests/imxrt/kitnomic.sh): the kit without a microphone
# (KIT_MIC in tests/imxrt/kitsys/devices.ad)
if [ -n "${KITSYS_NOMIC:-}" ]; then
    dev=$(printf '%s\n' $T41_SWAPS | sed -n 's#^boards/mps2_an500/devices.ad=##p')
    sed 's/^KIT_MIC: uint32 = 1$/KIT_MIC: uint32 = 0/' "$dev" > $B/devices_nomic.ad || exit 1
    grep -q '^KIT_MIC: uint32 = 0$' $B/devices_nomic.ad || { echo "FAIL: KIT_MIC not found in $dev"; exit 1; }
    T41_SWAPS="${T41_SWAPS/boards\/mps2_an500\/devices.ad=$dev/boards/mps2_an500/devices.ad=$B/devices_nomic.ad}"
fi
# KITSYS_PHONE=1 (tests/imxrt/kitphone.sh): the emulated modem on the wire
# of /dev/eia2 (the fourth -serial is QEMU's UART3, which the kit's devices
# give the LPUART model as its wire), the phone's programs in /bin
QPHONE=""; MODEMPID=""
if [ -n "${KITSYS_PHONE:-}" ]; then
    PROGS="$PROGS phoned phone sms"
    QPHONE="-serial unix:$B/modem.sock"
fi
. tests/imxrt/t41image.sh
t41_image || exit 1

# The card: the sound files (tests/imxrt/audio_gen.py) in /sd/music (the
# mixer's in /sd/mp3/mix: not in the Music app's list, nor a new folder in
# /sd, which the Files test lists), a FAT image in the QEMU board's RAM
# disk.
rm -rf $B/music; python3 -I tests/imxrt/audio_gen.py $B/music || exit 1
rm -f $B/card.img && truncate -s 2M $B/card.img && mformat -i $B/card.img -F -c 1 -v KIT :: && mmd -i $B/card.img ::music || exit 1
for f in $B/music/*; do [ -d "$f" ] || mcopy -i $B/card.img "$f" "::music/$(basename "$f")" || exit 1; done
# MP3s (tests/imxrt/mp3_gen.py): /sd/mp3 for the decoder's tests, /sd/books
# for the Audiobooks app, one in /sd/music; and their reference decodes by
# minimp3 itself on the host (tests/imxrt/mp3ref.c)
rm -rf $B/gen $B/mp3ref; python3 -I tests/imxrt/mp3_gen.py $B/gen || exit 1
mmd -i $B/card.img ::mp3 ::books "::books/Short Stories" || exit 1
for f in $B/gen/mp3/*; do mcopy -i $B/card.img "$f" "::mp3/$(basename "$f")" || exit 1; done
mmd -i $B/card.img ::mp3/mix && for f in $B/music/mix/*; do mcopy -i $B/card.img "$f" "::mp3/mix/$(basename "$f")" || exit 1; done
for f in "$B/gen/books/Short Stories"/*; do mcopy -i $B/card.img "$f" "::books/Short Stories/$(basename "$f")" || exit 1; done
mcopy -i $B/card.img "$B/gen/books/One File.mp3" "::books/One File.mp3" || exit 1
mcopy -i $B/card.img "$B/gen/music/Tone mp3.mp3" "::music/Tone mp3.mp3" || exit 1
# the test programs on the card, bound after /bin at the end of the session;
# in /sd/mp3, which the Files app is not shown (in the image's /bin, or in
# the card's top folder, they would move the rows the session taps)
mmd -i $B/card.img ::mp3/tbin || exit 1
for p in thrtest p9test exportfs hello ptest; do mcopy -i $B/card.img $T/user/$p ::mp3/tbin/$p || exit 1; done
if [ -n "${KITSYS_CARD_RUNLEVEL:-}" ]; then
    mmd -i $B/card.img ::etc && printf '%s\n' "$KITSYS_CARD_RUNLEVEL" > $B/runlevel.txt && mcopy -i $B/card.img $B/runlevel.txt ::etc/runlevel || exit 1
fi
if [ -n "${KITSYS_PHONE:-}" ]; then
    # a modem's line is configured, on the card (the Teensy's /etc is memory):
    # the boot shell starts phoned by itself (docs/phone.md 3b)
    [ -n "${KITSYS_CARD_RUNLEVEL:-}" ] || mmd -i $B/card.img ::etc || exit 1
    printf '# the kit test\x27s modem (tests/imxrt/kitphone.sh)\npoll 20\nsleep on\nwake 20\n' > $B/phone.conf && mcopy -i $B/card.img $B/phone.conf ::etc/phone.conf || exit 1
fi
# KITSYS_CARD_FILL=FILE: more on the card (sourced; $B/card.img, $B/gen)
if [ -n "${KITSYS_CARD_FILL:-}" ]; then . "$KITSYS_CARD_FILL" || exit 1; fi
mkdir -p $B/mp3ref && ${HOSTCC:-cc} -O2 -Ithird_party/minimp3 -o $B/mp3ref/mp3ref tests/imxrt/mp3ref.c || exit 1
for f in $B/gen/mp3/*.mp3; do $B/mp3ref/mp3ref "$f" $B/mp3ref/$(basename "$f" .mp3).raw > /dev/null || exit 1; done

# Guest time, not the host's: under -icount the guest's clock advances one
# nanosecond per instruction while it runs (shift=0: a 1000 MIPS machine,
# more than an unloaded host gave before and more than the Teensy's 600 MHz
# core does), and with the host's clock only while it sleeps (sleep=on, the
# default).  Without it a loaded host ran fewer instructions per guest
# second: the players starved, the ring ran empty and the sound checks
# failed (an extra underrun, the file's frames not found whole) on untouched
# trees.  Now how much work fits in a guest second does not depend on the
# host.  What still runs on the host's clock is the time between two typed
# commands, while the guest waits for them: the checks that depend on how
# long something played type the action and the observation on one line
# (kitsys_session.sh, `tapsh`).
#
# And one thing more follows the host (2026-12-14).  An idle guest's clock
# is the host's, and QEMU wakes it for a timer when the host lets QEMU run:
# on a busy host late, by milliseconds, at times by tens.  The guest's
# clock has then moved on by the whole of that.  The kernel's tick does not
# lose it (idle, it is one long count of SysTick, read back afterwards:
# kernel/tickless.ad), but a periodic timer whose periods ran out meanwhile
# interrupts once for all of them, and the sound model's bit clock (TIMER0,
# 2 kHz, so many frames a tick: kitsys/devices.ad) is one: while the guest
# idles with the sound running, the sound's clock falls behind the
# system's by the host's lateness.  Measured with six of these runs side by
# side: the second of silence in the underrun part is 39919 frames on an
# idle host, every time, and down to 37103 on the busy one (64 ms lost in
# that second).  So where the sink's blocks fall against the system's
# clock is not the same from run to run, and no check may depend on it.
# One did: the underrun part, until the driver stopped starting a dry
# stream on less than a block (drivers/audio/audio.ad).  The amounts of
# sound, their order and their content do not depend on it.  Two more did
# until 2026-12-16 (kitsys_session.sh): the parts' "sleep 1" before the
# capture is stopped (m8.mp3's last frames still to come) and the sounds
# timed by the system's clock to hit the output's ramp down after its idle
# time (all missed it).  Both now wait by the sound's clock: drain() for
# the frames to have gone out, wout() for the sink's place (the model's
# "out").  Shown with the host's lateness made on purpose: the emulator
# stopped (SIGSTOP) for 1 to 30 ms at random every 0 to 40 ms, the way a
# busy host leaves it (KITSYS_LATENESS=40:30), 18 of 18 runs failed the
# ramp check and 4 of 18 m8.mp3 before; after, 0 of 30 (and 0 of 18 at
# 150:15).
#
# And the time between two commands is the host's (2026-12-17): on a busy
# PC this driver itself answers late, and meanwhile an idle guest's clock
# runs on, the sound too.  A check that wants something not yet ended (a
# file of 1 s still playing when photographed; Audiobooks' last 0.58 s,
# paused; the 2 s before a woken screen dims) must have the action, the
# wait and the observation on one line, timed by the guest (or wait in the
# guest for the state it needs, as kitlists_session.sh's playing()).
# KITSYS_LAG=400 (the driver up to 0.4 s late) made kitlists fail 3 of 6
# runs (w42 saw it with five kit emulators beside it), kitpolish 2 of 3 and
# kitsys 4 of 4; after, 0.  The touch model's gestures start their clock
# at the driver's first read (kitsys/devices.ad): with the stalls of
# KITSYS_LATENESS a swipe from the edge was first seen past it.
QFLAGS="-M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -icount shift=0,sleep=on"
rm -f $B/uart.in $B/frames.bin $B/audio.bin; mkfifo $B/uart.in; : > $B/shell.out
if [ -n "$QPHONE" ]; then
    rm -f $B/modem.sock $B/modem.ctl $B/modem.log
    python3 -I tests/phone/modem.py --unix $B/modem.sock --listen --lines --profile ${KITSYS_MODEM:-quectel} --ctl $B/modem.ctl --log $B/modem.log --ring-every 2 2> $B/modem.err &
    MODEMPID=$!
    for i in $(seq 100); do [ -S $B/modem.sock ] && [ -p $B/modem.ctl ] && break; sleep 0.1; done
    [ -S $B/modem.sock ] || { echo "FAIL: the emulated modem did not start ($B/modem.err)"; exit 1; }
fi
setpriv --pdeathsig TERM timeout 1800 "$QEMU" $QFLAGS -serial file:$B/frames.bin -serial file:$B/audio.bin $QPHONE -device loader,file=$B/card.img,addr=0x20200000 -kernel $B/hmicro.elf <$B/uart.in >$B/shell.out 2>$B/shell.err &
QPID=$!; exec 9>$B/uart.in
# KITSYS_LATENESS=GAP:STALL: a busy host on purpose (tests/imxrt/lateness.py)
LPID=""
if [ -n "${KITSYS_LATENESS:-}" ]; then
    QEMUPID=""     # QEMU itself, the child of the timeout that $QPID is
    for i in $(seq 50); do QEMUPID=$(ps -o pid= --ppid $QPID | head -1); QEMUPID=${QEMUPID// /}; [ -n "$QEMUPID" ] && break; sleep 0.1; done
    [ -n "$QEMUPID" ] && { python3 -I tests/imxrt/lateness.py $QEMUPID ${KITSYS_LATENESS/:/ } > $B/lateness.log 2>&1 & LPID=$!; }
fi
wait_for() { local n="${2:-1}" i=0; while [ "$(grep -cF -- "$1" $B/shell.out 2>/dev/null)" -lt "$n" ]; do i=$((i+1)); [ $i -gt 900 ] && return 1; kill -0 $QPID 2>/dev/null || return 1; sleep 0.1; done; }
say() { printf '%s' "$1" >&9; }
m=0
# a command, then a marker command whose output says the first has finished
sh() { m=$((m+1)); say "$1"; say $'\r'; say "echo mark-$m-done"; say $'\r'; wait_for "mark-$m-done" 2 || { bad "no answer to command #$m ($1)"; return 1; }; [ -n "${KITSYS_LAG:-}" ] && sleep $(printf '0.%03d' $((RANDOM % KITSYS_LAG))); return 0; }
frame() { sh "echo frame $1 > /dev/model/panel"; }
# An input, and then SETTLE seconds of the guest's own time on the same line
# before the shell answers: flick takes the input and draws after the model's
# file has returned (the switcher's opening goes on for 100 ms of guest time,
# three more commits), and the next command, a photograph or a pixel count,
# must not race it.  It did: how soon the next command arrives is the host's
# business (its polling of the output, its load), how far flick has got by
# then is how many instructions QEMU has run, and on a busy host the count
# was taken mid-way (the switcher's 153248 pixels counted as 31152, a scroll
# step with the rest in it as 103868).  A sleep in the guest is guest time:
# flick has the processor for all of it, however slow the host is.
SETTLE=0.3
touch_() { sh "echo $* > /dev/model/touch; sleep $SETTLE"; }
key() { sh "echo key $* > /dev/model/cardkb; sleep $SETTLE"; }
typ() { sh "echo 'type $*' > /dev/model/cardkb; sleep $SETTLE"; }
if wait_for "hamsh\$ " && wait_for "ed-readline-first"; then
    if [ -n "${KITSYS_SCRIPT:-}" ]; then
        while IFS= read -r line; do sh "$line"; done < "$KITSYS_SCRIPT"
    else
        . "${KITSYS_SESSION:-tests/imxrt/kitsys_session.sh}"
    fi
    say $'halt 0\r'
else
    bad "the shell never printed its prompt"
fi
wait $QPID; exec 9>&-; rm -f $B/uart.in
[ -n "$LPID" ] && { kill $LPID 2>/dev/null; wait $LPID 2>/dev/null; echo "[kitsys] info: $(cat $B/lateness.log)"; }
if [ -n "$MODEMPID" ]; then
    ( echo quit > $B/modem.ctl ) & qw=$!
    for i in $(seq 30); do kill -0 $MODEMPID 2>/dev/null || break; sleep 0.1; done
    kill $MODEMPID $qw 2>/dev/null; wait $MODEMPID $qw 2>/dev/null
fi
sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/shell.out > $B/shell.txt
sed 's/^/    /' $B/shell.txt | grep -v '^    *$' | tail -60
rm -rf $B/frames; mkdir -p $B/frames
python3 -I tests/display/kitframes.py $B/frames.bin $B/frames || bad "the frames could not be read"
[ -n "${KITSYS_SCRIPT:-}${KITSYS_SESSION:-}" ] && exit 0
python3 -I tests/imxrt/kitsys_check.py $B/frames $T/c/font6x13.h $B/shell.txt && ok "frames checked (tests/imxrt/kitsys_check.py)" || bad "frame checks (above)"
python3 -I tests/imxrt/kitsys_files_check.py $B/frames $T/c/font6x13.h $B/shell.txt && ok "Files and the editor checked (tests/imxrt/kitsys_files_check.py)" || bad "Files and editor checks (above)"
python3 -I tests/imxrt/audio_check.py $B/audio.bin $B/shell.txt $B/mp3ref && ok "sound checked (tests/imxrt/audio_check.py)" || bad "sound checks (above)"
# PSRAM (the stand-in): where the programs' memory went (/proc/blocks)
grep -qE '^ +[0-9]+ 60[2-7][0-9a-f]{5} +[0-9]+ psram flick$' $B/shell.txt && ok "psram: flick's block is in PSRAM (EXTMEM_flick)" || bad "psram: flick's block is not in PSRAM"
grep -qE '^ +[0-9]+ 60[2-7][0-9a-f]{5} +[0-9]+ psram play$' $B/shell.txt && ok "psram: play's block is in PSRAM (EXTMEM_play), and it played from there (the sound checks)" || bad "psram: play's block is not in PSRAM"
# (the terminal's shell was on-chip too until 2026-12-12, in the slot at
# the arena's top where it could not grow past 192 KB: a shell goes where it
# can grow to its 448 KB first, kernel/proc.ad _block_alloc)
grep -qE '^ +[0-9]+ 60800000 +[0-9]+ ram +hamsh$' $B/shell.txt && grep -qE '^ +[0-9]+ 60[2-7][0-9a-f]{5} +[0-9]+ psram hamsh$' $B/shell.txt && ok "psram: the console's shell in on-chip RAM (FASTMEM_hamsh, at the arena's start, room to grow), the terminal's in PSRAM, where it can grow too" || bad "psram: the console's shell not at the arena's start, or the terminal's not in PSRAM"
grep -qE '^ +[0-9]+ +0 +[a-z]+ +5 +kern .* display$' $B/shell.txt && ok "the panel console's display thread runs below the processes (priority 5): a full redraw (about 0.2 s of the processor on the board) does not take a running program's time" || bad "display thread priority: $(grep ' display$' $B/shell.txt | head -1)"
grep -q '^ticks: ok$' $B/shell.txt && ok "system call 531 (the clock in microseconds) on the Teensy's image: no error, 50 ms slept reads 45-90 ms, readings within the millisecond (ptest ticks)" || bad "ptest ticks: $(grep '^ticks:' $B/shell.txt | head -2)"
grep -q '^plumb-kit 0$' $B/shell.txt && grep -q '^plumb-taken xx$' $B/shell.txt && ok "plumb: a line sent to the port run from the PC's shell is taken by flick (Files' taps go through the same ports)" || bad "plumb: flick did not take the message: $(grep '^plumb-' $B/shell.txt | tr '\n' ' ')"
grep -Eq '^plumb-term-size 53 [0-9]+$' $B/shell.txt && ok "plumb, wctl: flick typed it at its terminal's shell, whose window /dev/wctl gives: $(sed -n 's/^plumb-term-size //p' $B/shell.txt | head -1) (53 columns, the rows above the on-screen keyboard)" || bad "wctl: the shell in flick's terminal: $(grep '^plumb-term-size' $B/shell.txt)"
grep -q '^term-sub x2x term-back x6 1x$' $B/shell.txt && ok "a shell inside the shell of flick's terminal: SHLVL 2 there, exit 6 gives the terminal's shell the status" || bad "the nested shell in flick's terminal: $(grep '^term-sub' $B/shell.txt)"
grep -q '^kit-sub-2-$' $B/shell.txt && grep -q '^kit-back-5-1-$' $B/shell.txt && [ "$(grep -A3 '^hamsh\$ hamsh$' $B/shell.txt | grep -c 'hamsh:\|shell ready\|Hamnix shell')" = 0 ] && ok "a shell inside the console's shell on the Teensy's image: only a prompt (no marks, no banner after the command), SHLVL 2, exit 5 gives the status" || bad "the nested shell at the console: $(grep '^kit-' $B/shell.txt | tr '\n' ' '): $(grep -A3 '^hamsh\$ hamsh$' $B/shell.txt | tr '\n' '|')"
grep -Eq '^plumb-wctl [0-9]+ [0-9]+$' $B/shell.txt && ok "wctl: the PC's shell meanwhile reads the console's size: $(sed -n 's/^plumb-wctl //p' $B/shell.txt | head -1)" || bad "wctl: on the kit: $(grep '^plumb-wctl' $B/shell.txt)"
grep -q '^slept True$' $B/shell.txt && ok "time.ticks_us() around time.sleep_ms(50) on the Teensy's image: 45-90 ms apart" || bad "time.ticks_us() around a 50 ms sleep: $(grep '^slept' $B/shell.txt | head -1)"
grep -q '^thr: all checks passed' $B/shell.txt && ok "threads in a process: thrtest's checks on the Teensy's image ($(grep -c '^thr ok:' $B/shell.txt))" || bad "thrtest: $(grep '^thr FAIL' $B/shell.txt | head -3)"
grep -q '^p9: all checks passed' $B/shell.txt && ok "9P: p9test 1 2 (two reads waiting beside a third request, Tflush, two servers) on the Teensy's image ($(grep -c '^p9 ok:' $B/shell.txt))" || bad "p9test: $(grep '^p9 FAIL' $B/shell.txt | head -3)"
# The kernel heap's headroom (2026-12-11).  It is what is left of DTCM, 166
# KB, and until /dev/draw's 44 KB went to the PSRAM the session came within
# 10 KB of its end at p9test's mounts, where a 4 KB request was granted or
# refused by the order of the blocks: twice a change elsewhere in the
# kernel made p9test hang there.  Now as numbers: at that point (p9test
# prints them) at least 40 KB free with a block of 16 KB among them; over
# the whole session the peak leaves 40 KB, and no request was refused.
hp="$(sed -n 's/^p9 info: kernel heap with the mounts made: kB free, largest block \([0-9]*\) \([0-9]*\)$/\1 \2/p' $B/shell.txt | tail -1)"
hfree="${hp% *}"; hblk="${hp#* }"
[ -n "$hp" ] && [ "$hfree" -ge 40 ] && [ "$hblk" -ge 16 ] && ok "kernel heap at p9test's mounts, the session's fullest point: $hfree KB free, the largest block $hblk KB (at least 40 and 16)" || bad "kernel heap at p9test's mounts: ${hfree:-?} KB free, largest block ${hblk:-?} KB: less than 40 KB, or no block of 16"
hend="$(sed -n '/^heap-at-the-end$/,$p' $B/shell.txt)"
htot="$(echo "$hend" | sed -n 's/^KernelHeap: *\([0-9]*\) kB$/\1/p' | head -1)"; hpeak="$(echo "$hend" | sed -n 's/^KernelHeapPeak: *\([0-9]*\) kB$/\1/p' | head -1)"; hfail="$(echo "$hend" | sed -n 's/^KernelHeapFailed: *\([0-9]*\)$/\1/p' | head -1)"
[ -n "$htot" ] && [ -n "$hpeak" ] && [ $((htot - hpeak)) -ge 40 ] && [ "$hfail" = 0 ] && ok "kernel heap over the whole session: peak $hpeak of $htot KB ($((htot - hpeak)) KB never used, at least 40), no request refused" || bad "kernel heap over the session: peak ${hpeak:-?} of ${htot:-?} KB, ${hfail:-?} requests refused: less than 40 KB of headroom, or a refusal"
# The kernel stacks (boards/teensy41/config.ad): the deepest any ended
# process or thread used in all of the session, against what it has
kmax="$(sed -n 's/.*the most an ended process used: \([0-9]*\)$/\1/p' $B/shell.txt | tail -1)"
kof="$(sed -n 's/^kernel stack of a process: \([0-9]*\) bytes above.*/\1/p' $B/shell.txt | tail -1)"
echo "[kitsys] info: kernel stack: the deepest an ended process or thread used: ${kmax:-?} of ${kof:-?} bytes"
[ -n "$kmax" ] && [ -n "$kof" ] && [ $((kmax * 3 / 2)) -le "$kof" ] && ok "kernel stacks: the deepest use in the session (${kmax} bytes) leaves half again as much to spare (${kof})" || bad "kernel stacks: ${kmax:-?} of ${kof:-?} bytes used: less than half again to spare"
# the panel's set-up ran after the boot went on: its mark comes after the
# scheduler started (kernel/boottime.ad's lines, in the order written)
bl="$(grep -a '^boot: [0-9]* us ' $B/shell.txt)"
[ -n "$(echo "$bl" | sed -n '/kernel: starting the scheduler/,$p' | grep 'panel: set up')" ] && ok "panel: set up in the display thread after the scheduler started ($(echo "$bl" | grep 'panel: set up' | awk '{print $2}') us; the shell's first read at $(echo "$bl" | grep 'console: first read' | awk '{print $2}') us)" || bad "panel: its set-up is not after the scheduler's start in the boot time line: $(echo "$bl" | tr '\n' '|')"
grep -qE '^panel-shell-lines [1-9]' $B/shell.txt && ok "panel: the shell's first lines, printed while the panel was still being set up (in the display thread), are in its text cells" || bad "panel: the shell's first lines are not on the panel ($(grep -a '^panel-shell-lines' $B/shell.txt))"
grep -A3 '^panel-rb$' $B/shell.txt | grep -q '^panel: read back colmod 0x55 madctl 0x28 (ok)$' && ok "panel: the read-back self-test's line in the kernel log: colmod 0x55 madctl 0x28 (ok)" || bad "panel: no 'read back ... (ok)' line in the kernel log"
grep -A3 '^panel-rb$' $B/shell.txt | grep -qE '^size 480 320 .* errors 0 wide 1 readback ok colmod 0x55 madctl 0x28$' && ok "panel: /dev/screen/ctl: errors 0, wide 1, readback ok" || bad "panel: /dev/screen/ctl does not show errors 0 wide 1 readback ok"
grep -A3 '^panel-rb$' $B/shell.txt | grep -qE '^size 480 320 depth 16 text 80 24 splash 0 ' && grep -A3 '^panel-rb$' $B/shell.txt | tail -1 | grep -qx 0 && ok "panel: no boot splash at level 3 (the boot shell had entered it before the panel was up): splash 0, none drawn" || bad "panel: a boot splash at level 3, or /dev/screen/ctl does not say splash 0"
grep -A2 '^wide-off$' $B/shell.txt | grep -qE ' errors 0 wide 0 readback ok ' && ok "panel: 'wide off' taken (pixel data as bytes), no SPI error" || bad "panel: 'wide off' not shown in /dev/screen/ctl"
pm="$(grep -aE '^pixels [0-9]+ bytes ' $B/shell.txt)"
[ -n "$pm" ] && ! echo "$pm" | grep -qvE ' errors 0 overrun 0 orphans 0 unselected 0 ' && ok "panel model, every reading ($(echo "$pm" | wc -l)): no pixel outside its window, no data byte outside a command, no byte with the chip select high" || bad "panel model: errors, orphans or unselected bytes: $(echo "$pm" | grep -vE ' errors 0 overrun 0 orphans 0 unselected 0 ' | head -2)"
grep -q 'exit status 0' $B/shell.txt && ok "halt 0" || bad "no clean halt"
echo "[kitsys] $fails failed"
exit $fails
