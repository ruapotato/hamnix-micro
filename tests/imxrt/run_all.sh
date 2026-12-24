#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# `make test-teensy`: everything about the Teensy 4.1 port that can be checked
# without the board.  Nothing here proves the hardware works; see
# docs/boards/teensy41.md for what is and is not covered.
#   1. third_party/nxp-mcux-rt1062 is byte-identical to the recorded upstream
#   2. register constants against MIMXRT1062.h / fsl_clock.h   (check_regs.py)
#   3. pin mux and pad settings against fsl_iomuxc.h and PJRC's pin table
#   4. the boot header of build/teensy41/hmicro.{elf,bin,hex}    (check_boot.py)
#   4a. every program of /bin an RWPI executable with nothing to relocate,
#      but PROGS_PIE (wasm): a PIE with only R_ARM_RELATIVE   (check_rwpi.sh)
#   5. the uSDHC + SD card driver against QEMU's models          (usdhc_qemu.sh)
#   6. LPUART, LPI2C, LPSPI, GPIO, clock arithmetic against register models
#      in a QEMU mps2-an500 image                                (drvtest.sh)
#   6a. the power code: core clock levels, the GPT tick, WAIT mode, the
#      backlight's PWM, against register models that check the order of
#      every write                                               (pwrtest.sh)
#   7. the Teensy's programs and kernel table sizes, in QEMU, in a memory map
#      the size of the Teensy's, programs run in place, programs from the
#      card; again with a PSRAM stand-in                         (t41mem.sh)
#      and the Python benchmarks run in that image: each prints what it
#      should, none runs out of memory          (tests/pycompat/bench.py --check)
#      and the modules written in Python (json, re, asyncio, binascii,
#      collections, io, errno, random) imported and used there
#                       (tests/pycompat/bench.py --dir tests/pycompat/ondev --check)
#   t41subshell  a shell inside the shell on that image: tests/shell/subshell_test.py
#   t41adderc  adderc, the compiler on the device, in /bin of an image with the
#      Teensy's memory and PSRAM: programs compiled at the shell run and match
#      the normal toolchain's                                  (tests/adderc/run.sh)
#   8. the kit's drivers against register models: PSRAM on FlexSPI2, the
#      ST7796 panel and its colour console, the CardKB's codes   (kittest.sh)
#   9. the kit as a whole system: the Teensy's memory, the panel, touch and
#      keyboard as models, the gesture shell flick driven and photographed;
#      sound through the real driver into SAI3/eDMA models, captured and
#      checked bit for bit; the Music app                        (kitsys.sh)
#  9b. the kit booted straight into runlevel 5 from the card: flick started
#      while the panel is still being set up; the boot splash until flick's
#      first frame                                            (kitboot5.sh)
#  9f. the phone: that system with phoned and an emulated modem on a fourth
#      UART; flick's Phone and Messages driven by touch: a call dialled, a
#      call that comes in over another app, a message read and one written
#                                                             (kitphone.sh)
#  9f2. flick as a phone driven as an impatient user drives it: Ctrl-C in
#      its terminal, a terminal closed over a running program, a call that
#      comes in under a finger, a message that arrives in the conversation
#      on the screen, every app open at once, a touch after flick has died;
#      lists under the finger, Contacts, a draft, the ring silenced, a ring
#      tone from a file, a waiting call's notes                (kitphone2.sh)
#  9j. a call's sound: that system with phoned and the emulated EG25-G
#      on /dev/eia2 and on the SAI2 model of its PCM pins: AT+QDAI set,
#      the sound each way at its rate and level with the clocks apart,
#      music turned down under the call, the latency, the cost (kitcall.sh)
#  9k. recording: that system with `rec`, the Teensy's capture driver on a
#      model of SAI1 and a microphone, the files opened as a PC does
#                                                             (kitrec.sh)
#      a call's sound on a kit without a microphone: `rate N` written in
#      the call does not stop the output                     (kitnomic.sh)
#      an MP3's index file with offsets that are not in the file: play -t
#      does not follow them                                    (kitidx.sh)
#  9g. flick's polish: that system driven by touch through lists that
#      scroll and are flung, pressed buttons, long names, the calculator's
#      display, the Clock's zone, a terminal full of colours  (kitpolish.sh)
#  9h. flick's lists with more in them than their tables held: Music with
#      20 and 40 files, Audiobooks with 300 books, 500 files, 100 chapter
#      marks and long names, Files with 504 entries          (kitlists.sh)
#  9i. names outside ASCII: Music, Audiobooks, Files, the editor and the
#      terminal show a card's UTF-8 names, glyphs where the panel font has
#      them, a box where not, cut at a character                (kitutf8.sh)
#  9c. the on-chip clock keeps the time across a restart: the kit's image
#      with the SNVS model, whose battery the test carries from one
#      emulator to the next                                    (rtc_test.py)
#  9d. a flash /etc: the flash file system in the last 252 KB of the chip
#      the image runs from.  The driver and the C code that programs and
#      erases the chip, against a model of FlexSPI1 and the chip (flexnor.sh);
#      the linked image's code in RAM calls and reads nothing outside
#      itself (check_ramfunc.py, after step 4); the kit's image with the
#      driver over the model, the chip kept from one emulator to the next
#                                                              (etc_test.py)
#  9e. the card that keeps its power through a reset of the processor: the
#      uSDHC and SD drivers against a model of the controller and of a card
#      left in a write, a read, busy or stuck (sdtest.sh); the Teensy's
#      image with the Teensy's card code over that model, booted with each
#      of those cards, and `halt` while a program writes the card
#                                                              (sdsys.sh)
#  10. what playback costs, in instructions under -icount     (audioload.sh)
#  11. the USB device controller driver against the register model of the
#      RT1062's controller: register level, the test playing core and
#      host                                                      (usbdctest.sh)
#  12. the USB device as a whole system: the Teensy's image in QEMU, the
#      controller's model with a host in Python on its bus, the Feather's
#      class tests unchanged (usb, functions, TCP/IP) and the Teensy's own
#                                                                (usbsys.sh)
# PJRC_CORES=<checkout of PaulStoffregen/cores> adds the comparisons with
# PJRC's files (FCB, pin table); without it they are skipped, with a note.
# Exit status: number of failed steps.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"; export ADDER
B=build/teensy41
NXP=third_party/nxp-mcux-rt1062
LOG=build/imxrt; mkdir -p $LOG
failed=0
step() {  # step <name> <command...>: run, keep the log, count a failure
    local name="$1"; shift
    if "$@" > $LOG/$name.log 2>&1; then echo "[imxrt] ok: $name ($(grep -c 'ok:' $LOG/$name.log) checks)"
    else echo "[imxrt] FAIL: $name (see $LOG/$name.log)"; grep -E 'FAIL' $LOG/$name.log | head -20; failed=$((failed+1)); fi
}
hashes() {
    local n=0 bad=0
    local sum fname
    while read -r sum fname; do
        [ ${#sum} = 64 ] || continue
        n=$((n+1))
        if [ "$(sha256sum < $NXP/$fname | cut -d' ' -f1)" = "$sum" ]; then echo "ok: $fname"; else echo "FAIL: $fname differs from upstream"; bad=1; fi
    done < <(sed -n '/^Files taken/,/^$/p' $NXP/UPSTREAM)
    [ $n = 8 ] || { echo "FAIL: $n files listed, expected 8"; bad=1; }
    # the panel console's font (third_party/misc-fixed-6x13), unmodified
    while read -r sum fname; do
        [ ${#sum} = 64 ] || continue
        if [ "$(sha256sum < third_party/misc-fixed-6x13/$fname | cut -d' ' -f1)" = "$sum" ]; then echo "ok: misc-fixed-6x13/$fname"; else echo "FAIL: misc-fixed-6x13/$fname differs from upstream"; bad=1; fi
    done < third_party/misc-fixed-6x13/UPSTREAM
    # the small font of /dev/draw (third_party/misc-fixed-4x6), unmodified
    while read -r sum fname; do
        [ ${#sum} = 64 ] || continue
        if [ "$(sha256sum < third_party/misc-fixed-4x6/$fname | cut -d' ' -f1)" = "$sum" ]; then echo "ok: misc-fixed-4x6/$fname"; else echo "FAIL: misc-fixed-4x6/$fname differs from upstream"; bad=1; fi
    done < third_party/misc-fixed-4x6/UPSTREAM
    # the icons of /dev/draw (third_party/lucide), unmodified
    while read -r sum fname; do
        [ ${#sum} = 64 ] || continue
        if [ "$(sha256sum < third_party/lucide/$fname | cut -d' ' -f1)" = "$sum" ]; then echo "ok: lucide/$fname"; else echo "FAIL: lucide/$fname differs from upstream"; bad=1; fi
    done < <(sed -n '/^Files (sha256):/,/^$/p' third_party/lucide/UPSTREAM)
    # minimp3 (third_party/minimp3), unmodified, and the decoder's tables
    # (lib/mp3/tables.ad) as scripts/mp3tables.py makes them from it
    while read -r sum fname; do
        [ ${#sum} = 64 ] || continue
        if [ "$(sha256sum < third_party/minimp3/$fname | cut -d' ' -f1)" = "$sum" ]; then echo "ok: minimp3/$fname"; else echo "FAIL: minimp3/$fname differs from upstream"; bad=1; fi
    done < <(sed -n '/^Files taken/,/^$/p' third_party/minimp3/UPSTREAM)
    python3 -I scripts/mp3tables.py third_party/minimp3/minimp3.h $B/mp3tables.ad || bad=1
    if cmp -s $B/mp3tables.ad lib/mp3/tables.ad; then echo "ok: lib/mp3/tables.ad is what scripts/mp3tables.py makes"; else echo "FAIL: lib/mp3/tables.ad differs from scripts/mp3tables.py's output"; bad=1; fi
    return $bad
}
PJ_BOOT=""; PJ_PINS=""
if [ -n "${PJRC_CORES:-}" ]; then PJ_BOOT="$PJRC_CORES/teensy4/bootdata.c"; PJ_PINS="$PJRC_CORES/teensy4/core_pins.h"
else echo "[imxrt] note: PJRC_CORES not set: the FCB and pin table are not compared with PJRC's files this run"; fi
step third_party hashes
step regs python3 -I tests/imxrt/check_regs.py $NXP
step pins python3 -I tests/imxrt/check_pins.py $NXP $PJ_PINS
rwpi() {
    bash tests/imxrt/check_rwpi.sh $B || return 1
    # ... and it catches a program with a pointer to fix: an object built
    # without -frwpi, whose static pointer is an R_ARM_ABS32
    local d=$LOG/rwpi-neg; rm -rf $d; mkdir -p $d/user
    cp $B/user/cat.elf $d/user/cat.elf
    printf 'int x; int *p = &x; int f(void) { return *p; }\n' > $d/abs.c
    ${CLANG:-clang} --target=thumbv7em-none-eabihf -mcpu=cortex-m7 -ffreestanding -c $d/abs.c -o $d/user/cat.o || return 1
    if bash tests/imxrt/check_rwpi.sh $d 1 > $d/out.log; then echo "FAIL: an object with an absolute relocation was not caught"; return 1; fi
    grep -q 'absolute relocations' $d/out.log && echo "ok: an object with an absolute relocation is caught" || return 1
    # ... and a PROGS_PIE program that is not a PIE, and a PIE where an RWPI
    # program belongs, each caught
    rm -rf $d/user; mkdir -p $d/user
    cp $B/user/cat.elf $d/user/wasm.elf; cp $B/user/cat.o $d/user/wasm.o
    cp $B/user/wasm.elf $d/user/cat.elf; cp $B/user/wasm.o $d/user/cat.o
    if bash tests/imxrt/check_rwpi.sh $d 1 > $d/out.log; then echo "FAIL: programs of the wrong kind were not caught"; return 1; fi
    grep -q 'wasm is not ET_DYN' $d/out.log && grep -q 'cat is not ET_EXEC' $d/out.log && echo "ok: a PROGS_PIE program that is not a PIE, and a PIE in an RWPI program's place, are caught"
}
step boot python3 -I tests/imxrt/check_boot.py $B/hmicro.elf $B/hmicro.bin $B/hmicro.hex $NXP $PJ_BOOT
step rwpi rwpi
step t41flash python3 -I tests/imxrt/t41flash_test.py $B/hmicro.elf $B/hmicro.hex
step ramfunc python3 -I tests/imxrt/check_ramfunc.py $B/hmicro.elf
step mpufs python3 -I tests/imxrt/check_mpu_flashfs.py $B/hmicro.elf
step usdhc_qemu bash tests/imxrt/usdhc_qemu.sh
[ -f tests/imxrt/drvtest.sh ] && step drvtest bash tests/imxrt/drvtest.sh
step pwrtest bash tests/imxrt/pwrtest.sh
step flexnor bash tests/imxrt/flexnor.sh
step kittest bash tests/imxrt/kittest.sh
[ -f tests/imxrt/t41mem.sh ] && step t41mem bash tests/imxrt/t41mem.sh
step t41mem_psram env T41_PSRAM_MB=7 bash tests/imxrt/t41mem.sh
step t41bench python3 -I tests/pycompat/bench.py --elf build/imxrt/t41mem-psram/hmicro.elf --out build/imxrt/t41bench --check
step t41mods python3 -I tests/pycompat/bench.py --dir tests/pycompat/ondev --elf build/imxrt/t41mem-psram/hmicro.elf --out build/imxrt/t41mods --check
step t41subshell python3 -I tests/shell/subshell_test.py --elf build/imxrt/t41mem-psram/hmicro.elf --img build/imxrt/t41bench/card.img --out build/imxrt/t41subshell
step t41adderc bash tests/adderc/run.sh t41
step kitsys bash tests/imxrt/kitsys.sh
step kitboot5 bash tests/imxrt/kitboot5.sh
step kitphone bash tests/imxrt/kitphone.sh
step kitphone2 bash tests/imxrt/kitphone2.sh
step kitcall bash tests/imxrt/kitcall.sh
step kitrec bash tests/imxrt/kitrec.sh
step kitnomic bash tests/imxrt/kitnomic.sh
step kitidx bash tests/imxrt/kitidx.sh
step kitpolish bash tests/imxrt/kitpolish.sh
step kitlists bash tests/imxrt/kitlists.sh
step kitutf8 bash tests/imxrt/kitutf8.sh
step rtc python3 -I tests/imxrt/rtc_test.py build/imxrt/kitsys $B
etcsys() {
    KITSYS_TAG=etcsys KITSYS_FLASH=1 KITSYS_SESSION=tests/imxrt/etcsys_session.sh bash tests/imxrt/kitsys.sh > $LOG/etcsys-build.log 2>&1 || { echo "FAIL: the image with the flash region driver was not built or did not boot ($LOG/etcsys-build.log)"; return 1; }
    python3 -I tests/imxrt/etc_test.py build/imxrt/etcsys $B
}
step etc etcsys
step sdtest bash tests/imxrt/sdtest.sh
step sdsys bash tests/imxrt/sdsys.sh
step audioload bash tests/imxrt/audioload.sh
step usbdc bash tests/imxrt/usbdctest.sh
step usbsys bash tests/imxrt/usbsys.sh
echo "[imxrt] $failed failed steps"
exit $failed
