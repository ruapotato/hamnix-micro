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
#   KITSYS_CARD_RUNLEVEL=N   put etc/runlevel with N on the card before the
#                        boot: the boot shell enters level N by itself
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
PROGS="halt echo cat ls cp rm mkdir wc head grep ps hamsh uptime uname free sleep flick play edit plumb"
. tests/imxrt/t41image.sh
t41_image || exit 1

# The card: the sound files (tests/imxrt/audio_gen.py) in /sd/music, a FAT
# image in the QEMU board's RAM disk.
rm -rf $B/music; python3 -I tests/imxrt/audio_gen.py $B/music || exit 1
rm -f $B/card.img && truncate -s 2M $B/card.img && mformat -i $B/card.img -F -c 1 -v KIT :: && mmd -i $B/card.img ::music || exit 1
for f in $B/music/*; do mcopy -i $B/card.img "$f" "::music/$(basename "$f")" || exit 1; done
# MP3s (tests/imxrt/mp3_gen.py): /sd/mp3 for the decoder's tests, /sd/books
# for the Audiobooks app, one in /sd/music; and their reference decodes by
# minimp3 itself on the host (tests/imxrt/mp3ref.c)
rm -rf $B/gen $B/mp3ref; python3 -I tests/imxrt/mp3_gen.py $B/gen || exit 1
mmd -i $B/card.img ::mp3 ::books "::books/Short Stories" || exit 1
for f in $B/gen/mp3/*; do mcopy -i $B/card.img "$f" "::mp3/$(basename "$f")" || exit 1; done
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
QFLAGS="-M mps2-an500 -nographic -monitor none -serial stdio -no-reboot -icount shift=0,sleep=on"
rm -f $B/uart.in $B/frames.bin $B/audio.bin; mkfifo $B/uart.in; : > $B/shell.out
timeout 1800 "$QEMU" $QFLAGS -serial file:$B/frames.bin -serial file:$B/audio.bin -device loader,file=$B/card.img,addr=0x20200000 -kernel $B/hmicro.elf <$B/uart.in >$B/shell.out 2>$B/shell.err &
QPID=$!; exec 9>$B/uart.in
wait_for() { local n="${2:-1}" i=0; while [ "$(grep -cF -- "$1" $B/shell.out 2>/dev/null)" -lt "$n" ]; do i=$((i+1)); [ $i -gt 900 ] && return 1; kill -0 $QPID 2>/dev/null || return 1; sleep 0.1; done; }
say() { printf '%s' "$1" >&9; }
m=0
# a command, then a marker command whose output says the first has finished
sh() { m=$((m+1)); say "$1"; say $'\r'; say "echo mark-$m-done"; say $'\r'; wait_for "mark-$m-done" 2 || { bad "no answer to command #$m ($1)"; return 1; }; }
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
[ "$(grep -cE '^ +[0-9]+ 60[89a][0-9a-f]{5} +[0-9]+ ram +hamsh$' $B/shell.txt)" -ge 2 ] && ok "psram: both shells (the console's and the terminal's) in on-chip RAM (FASTMEM_hamsh)" || bad "psram: the shells are not both in on-chip RAM"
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
grep -A2 '^wide-off$' $B/shell.txt | grep -qE ' errors 0 wide 0 readback ok ' && ok "panel: 'wide off' taken (pixel data as bytes), no SPI error" || bad "panel: 'wide off' not shown in /dev/screen/ctl"
pm="$(grep -aE '^pixels [0-9]+ bytes ' $B/shell.txt)"
[ -n "$pm" ] && ! echo "$pm" | grep -qvE ' errors 0 overrun 0 orphans 0 unselected 0 ' && ok "panel model, every reading ($(echo "$pm" | wc -l)): no pixel outside its window, no data byte outside a command, no byte with the chip select high" || bad "panel model: errors, orphans or unselected bytes: $(echo "$pm" | grep -vE ' errors 0 overrun 0 orphans 0 unselected 0 ' | head -2)"
grep -q 'exit status 0' $B/shell.txt && ok "halt 0" || bad "no clean halt"
echo "[kitsys] $fails failed"
exit $fails
