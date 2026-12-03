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
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
T=build/teensy41
B=build/imxrt/kitsys; mkdir -p $B
QEMU="${QEMU:-qemu-system-arm}"
fails=0
ok()  { echo "[kitsys] ok: $1"; }
bad() { echo "[kitsys] FAIL: $1"; fails=$((fails+1)); }
for f in $T/hmicro.elf $T/user/hamsh $T/user/flick $T/user/play $T/user/edit $T/c/font6x13.o $T/c/icons.o build/startup.o; do [ -f $f ] || { echo "FAIL: $f missing (make; make BOARD=teensy41)"; exit 1; }; done
CPU="--target=thumbv7em-none-eabihf -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard -mthumb"
T41_TAG=kitsys
T41_SWAPS="boards/mps2_an500/devices.ad=tests/imxrt/kitsys/devices.ad soc/imxrt/reg.ad=tests/imxrt/models/reg.ad soc/imxrt/delay.ad=tests/imxrt/models/delay.ad"
T41_OBJS="$T/c/font6x13.o $T/c/icons.o"
PROGS="halt echo cat ls cp rm mkdir wc head grep ps hamsh uptime uname free sleep flick play edit"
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
mkdir -p $B/mp3ref && ${HOSTCC:-cc} -O2 -Ithird_party/minimp3 -o $B/mp3ref/mp3ref tests/imxrt/mp3ref.c || exit 1
for f in $B/gen/mp3/*.mp3; do $B/mp3ref/mp3ref "$f" $B/mp3ref/$(basename "$f" .mp3).raw > /dev/null || exit 1; done

QFLAGS="-M mps2-an500 -nographic -monitor none -serial stdio -no-reboot"
rm -f $B/uart.in $B/frames.bin $B/audio.bin; mkfifo $B/uart.in; : > $B/shell.out
timeout 900 "$QEMU" $QFLAGS -serial file:$B/frames.bin -serial file:$B/audio.bin -device loader,file=$B/card.img,addr=0x20200000 -kernel $B/hmicro.elf <$B/uart.in >$B/shell.out 2>$B/shell.err &
QPID=$!; exec 9>$B/uart.in
wait_for() { local n="${2:-1}" i=0; while [ "$(grep -cF -- "$1" $B/shell.out 2>/dev/null)" -lt "$n" ]; do i=$((i+1)); [ $i -gt 900 ] && return 1; kill -0 $QPID 2>/dev/null || return 1; sleep 0.1; done; }
say() { printf '%s' "$1" >&9; }
m=0
# a command, then a marker command whose output says the first has finished
sh() { m=$((m+1)); say "$1"; say $'\r'; say "echo mark-$m-done"; say $'\r'; wait_for "mark-$m-done" 2 || { bad "no answer to command #$m ($1)"; return 1; }; }
frame() { sh "echo frame $1 > /dev/model/panel"; }
touch_() { sh "echo $* > /dev/model/touch"; }
key() { sh "echo key $* > /dev/model/cardkb"; }
typ() { sh "echo 'type $*' > /dev/model/cardkb"; }
if wait_for "hamsh\$ " && wait_for "ed-readline-first"; then
    sleep 0.5       # the shell flushes its input once at the start (tests/run_all.sh, section 8)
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
grep -q 'exit status 0' $B/shell.txt && ok "halt 0" || bad "no clean halt"
echo "[kitsys] $fails failed"
exit $fails
