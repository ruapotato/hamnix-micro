#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# make test-nrf52: everything that can be checked about BOARD=feather-nrf52840
# without the board.  Each step's log goes to build/nrf52/<step>.log.
#   third_party  the Nordic headers and compiler-rt files match UPSTREAM
#   regs         every register constant against Nordic's nrf52840.h (and a
#                deliberately wrong one is caught)
#   facts        (with ADAFRUIT_BOOTLOADER= and ADAFRUIT_ARDUINO= checkouts)
#                the committed feather_facts.txt re-extracted from them
#   image        vector table, memory map, HEX and UF2 against the
#                bootloader's rules; pins against Adafruit's tables
#   uf2conv      (with UF2CONV=<microsoft/uf2>/utils/uf2conv.py) the UF2
#                file byte for byte against Microsoft's converter
#   code         no double-precision FPU instruction anywhere (the M4F has
#                none), the soft-double helpers linked, every program an
#                RWPI executable with no load-time relocation
#   drvtest*     the RTC and UARTE drivers against register models with a
#                running clock; old drivers that must fail the same test
#   renode       the image in Renode's nRF52840 machine, the shell session
#   renode9p*    9P from the host over the emulated console UART; again with
#                every UARTE interrupt 20 ms late; the one-byte driver's
#                image under the same delay must fail
#   renode_net9p network mounts and cpu over TCP through the USB network function
#                (tests/9p/net9p_usb.py)
#   renodemux    the console line shared: terminal, 9P both ways, a
#                damaged line, the host tool killed (renode_mux.sh)
#   renodemem    the same image out of memory (renode_mem.sh)
#   renodeshellmem  the shell's memory: size at the prompt, growth, give-back,
#                out of memory and deep recursion as errors (renode_shellmem.sh)
#   renode_loops long loops and a script in one line, in a background shell and
#                the foreground at once (tests/shell/loops.sh)
#   renode_usb   the USB serial line against this tree's model of the USB
#                controller and of a host (usb_test.py; docs/usb.md)
#   fwhost       the firmware update without an emulator: the flasher's C
#                compiled for the PC (the range check of the two functions
#                that change flash), hmflash.py's protocol code against it
#   fwupdate     the firmware update in Renode: install, update, resume,
#                damaged frames, power cuts, a bad image, the trial; the
#                overflow part at 0xAD000: both parts, mismatched and
#                damaged parts ignored, erasing, power cuts in its write
#                (fwupdate_test.py; docs/update.md)
# Every Renode step starts the image the way the board does since the
# firmware update: a stand-in for the bootloader, stage-0, its check of the
# image (renode_resc.sh).
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
L=build/nrf52; mkdir -p $L
B=build/feather-nrf52840
failed=0
step() {
    local name="$1"; shift
    if "$@" > $L/$name.log 2>&1; then
        echo "[nrf52] ok: $name ($(grep -c '' $L/$name.log) lines in $L/$name.log)"
    else
        rc=$?
        if [ $rc = 77 ]; then echo "[nrf52] SKIP: $name ($(tail -1 $L/$name.log))"; return; fi
        echo "[nrf52] FAIL: $name"; sed 's/^/    /' $L/$name.log | grep -E 'FAIL|error|Error' | head -20; failed=$((failed+1))
    fi
}

third_party() {
    local bad=0
    for d in third_party/nordic-mdk-nrf52840 third_party/llvm-compiler-rt-builtins; do
        n=0
        while read -r h f; do
            n=$((n+1))
            [ "$(sha256sum "$d/$f" | cut -d' ' -f1)" = "$h" ] || { echo "FAIL: $d/$f differs from UPSTREAM"; bad=1; }
        done < <(grep -E '^[0-9a-f]{64}  ' $d/UPSTREAM)
        [ $n -gt 3 ] && echo "ok: $n files of $d match their hashes" || { echo "FAIL: $d: $n hashes"; bad=1; }
    done
    return $bad
}

regs() {
    python3 -I tests/nrf52/check_regs.py third_party/nordic-mdk-nrf52840 soc/nrf52840/soc.ad soc/nrf52/*.ad boards/feather_nrf52840/board.ad || return 1
    sed 's/^UARTE_BAUD_115200: uint32 = 0x01D60000/UARTE_BAUD_115200: uint32 = 0x01D7E000/' soc/nrf52/uarte.ad > $L/uarte_wrong.ad
    if python3 -I tests/nrf52/check_regs.py third_party/nordic-mdk-nrf52840 $L/uarte_wrong.ad > $L/regs_neg.log; then
        echo "FAIL: a wrong value (UART's 115200 divisor in UARTE's register) was not caught"; return 1
    fi
    grep FAIL $L/regs_neg.log; echo "ok: ... and a wrong one is caught (the legacy UART's 115200 value, the mistake the checker found)"
}

facts() {
    if [ -z "${ADAFRUIT_BOOTLOADER:-}" ] || [ -z "${ADAFRUIT_ARDUINO:-}" ]; then
        echo "no ADAFRUIT_BOOTLOADER/ADAFRUIT_ARDUINO checkouts given: using the committed tests/nrf52/feather_facts.txt"; return 77
    fi
    python3 -I tests/nrf52/extract_facts.py "$ADAFRUIT_BOOTLOADER" "$ADAFRUIT_ARDUINO" > $L/facts.txt || return 1
    diff tests/nrf52/feather_facts.txt $L/facts.txt && echo "ok: the facts table is what those checkouts say"
}

uf2conv() {
    if [ -z "${UF2CONV:-}" ]; then echo "no UF2CONV= (Microsoft's utils/uf2conv.py) given"; return 77; fi
    python3 -I "$UF2CONV" -c -f 0xADA52840 -o $L/uf2conv.uf2 $B/hmicro.hex || return 1
    cmp $L/uf2conv.uf2 $B/hmicro.uf2 && echo "ok: scripts/mkuf2.py's file is byte-identical to Microsoft's uf2conv.py output"
}

code() {
    local bad=0
    for f in $B/hmicro.elf $B/user/*.elf; do
        n=$(llvm-objdump -d --mcpu=cortex-m4 --no-show-raw-insn $f | grep -cE '\bv(add|sub|mul|div|sqrt|cmp|cmpe|cvt|fma|fms|nmul|neg|abs|mla|mls)[a-z]*\.f64\b|\.f64\.' )
        [ "$n" = 0 ] || { echo "FAIL: $f has $n double-precision FPU instructions (undefined on the M4F)"; bad=1; }
    done
    echo "ok: no double-precision FPU arithmetic in the kernel or any program"
    # the shell computes in float64 (its numbers), so it must carry the
    # helpers; the kernel image keeps none after --gc-sections (nothing it
    # runs uses float64), which the successful link already proves is fine
    n=$(llvm-nm $B/user/hamsh.elf | grep -cE ' T (__aeabi_dadd|__aeabi_dmul|__aeabi_ddiv|__aeabi_dcmplt)$')
    [ "$n" = 4 ] && echo "ok: hamsh links compiler-rt's __aeabi_dadd/dmul/ddiv/dcmplt" || { echo "FAIL: hamsh: $n of the soft-double helpers"; bad=1; }
    for f in $B/user/*.elf; do
        h=$(llvm-readelf -h -l $f)
        echo "$h" | grep -q 'Type: *EXEC' && { [ "$(echo "$h" | grep -c ' LOAD ')" = 2 ] || [ "$(basename $f)" = regprobe.elf ]; } && echo "$h" | grep -qE 'GNU_STACK +0x0+ 0x0+ 0x0+ 0x0+ 0x0*[1-9a-f]' \
            || { echo "FAIL: $f is not a two-segment RWPI executable with a stack size"; bad=1; }
        off=$(echo "$h" | awk '$1=="LOAD"{print $2; exit}')
        [ $((off % 8)) = 0 ] || { echo "FAIL: $f: code at file offset $off, not 8-aligned (the loader would copy it)"; bad=1; }
        o=$B/user/$(basename $f .elf).o
        n=$(llvm-readelf -r $o | grep -v '\.debug\|\.ARM\.ex' | grep -c 'R_ARM_ABS32')
        [ "$n" = 0 ] || { echo "FAIL: $o has $n absolute relocations (an RWPI program cannot have them)"; bad=1; }
    done
    echo "ok: $(ls $B/user/*.elf | wc -l) programs: ET_EXEC, code + data segments (regprobe: code only), PT_GNU_STACK set, code 8-aligned in the file, no absolute relocations"
    return $bad
}

[ -f $B/hmicro.uf2 ] || { echo "[nrf52] FAIL: $B/hmicro.uf2 missing (make BOARD=feather-nrf52840)"; exit 1; }
step third_party third_party
step regs regs
step facts facts
step image python3 -I tests/nrf52/check_image.py tests/nrf52/feather_facts.txt $B
step uf2conv uf2conv
step code code
# The RTC and UARTE drivers against register models whose clock runs while
# the driver computes and in which an interrupt can be late (what Renode
# cannot show), and the same test against two earlier versions of the RTC
# driver, which it must fail on: the one
# that hung `sleep` on the first real board, and the one that assumed the
# counter was 0 after a boot loader had used it.
step drvtest bash tests/nrf52/drvtest.sh
step drvtest_old_compare bash tests/nrf52/drvtest.sh tests/nrf52/old/rtc_compare_race.ad rtc-compare 'never more than 5 ms'
step drvtest_old_start bash tests/nrf52/drvtest.sh tests/nrf52/old/rtc_start_assumes_zero.ad rtc-start 'count of 5000 left'
# ... and against the UARTE driver of milestones 3 to 6 (one byte per DMA
# transfer; still buildable: NRF_UARTE_RX=onebyte), which must fail where
# the interrupt is tens of milliseconds late.
step drvtest_old_uarte bash tests/nrf52/drvtest.sh soc/nrf52/uarte_onebyte.ad uarte-onebyte 'held off for the whole 26 ms'
# The QSPI flash driver against a register model of the peripheral and the
# flash chip in which time passes and NOR rules hold (Renode has no QSPI).
step qspitest bash tests/nrf52/qspitest.sh
step renode bash tests/nrf52/renode_session.sh
step renode9p bash tests/nrf52/renode_9p.sh
# The same 9P session with every UARTE interrupt 20 ms late (the Renode
# UARTE model's IrqDelayMicroseconds; requests of up to 280 bytes arrive in
# one burst): nothing may be lost.  And the image with the one-byte driver
# in the same conditions, which must NOT get through.
step renode9p_late env IRQ_DELAY_US=20000 bash tests/nrf52/renode_9p.sh
late_onebyte() {
    HMICRO_ELF=build/feather-onebyte/hmicro.elf IRQ_DELAY_US=20000 bash tests/nrf52/renode_9p.sh > $L/renode9p_late_onebyte.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/renode9p_late_onebyte.out; return 77; }
    grep -a 'the session broke' $L/renode9p_late_onebyte.out | cut -c1-160
    if [ $rc -ne 0 ] && grep -aq 'the session broke' $L/renode9p_late_onebyte.out; then
        echo "ok: with the one-byte driver the same session breaks (interrupts 20 ms late): the test would have caught it"; return 0
    fi
    echo "FAIL: the one-byte driver got through a session with interrupts 20 ms late (status $rc): the test does not test that"; return 1
}
step renode9p_late_onebyte late_onebyte
# Out of memory: / filled until refusal, a burst of background jobs, two
# users of one 9P mount (tests/nrf52/renode_mem.sh).
# Milestone 8: the console line shared between the shell, 9P served by the
# device and 9P served by the host (tests/9p/mux_test.py, tools/hmterm.py).
mux() {
    bash tests/nrf52/renode_mux.sh > $L/renodemux.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/renodemux.out; return 77; }
    cat $L/renodemux.out
    [ $rc = 0 ] && [ "$(grep -c '^\[mux\] ok: ' $L/renodemux.out)" = 33 ]
}
step renodemux mux
step renodemem bash tests/nrf52/renode_mem.sh
# The shell's memory: its size at the prompt, arenas that grow and give the
# memory back, a long script, deep recursion and out of memory as errors
# (tests/nrf52/renode_shellmem.sh; docs/shell-memory.md).
step renodeshellmem bash tests/nrf52/renode_shellmem.sh
# Long loops and a script in one line, a background shell looping 300 times
# with programs while the foreground one loops: collected as they run
# (tests/shell/loops.sh; docs/shell-memory.md, 11).
step renode_loops bash tests/shell/loops.sh feather
# The flash in the Feather image: Renode with this tree's QSPI and flash
# chip model added, two runs on one chip file (tests/nrf52/renode_flash.sh).
step renode_flash bash tests/nrf52/renode_flash.sh
# The USB serial line (soc/nrf52/usbd.ad) against this tree's model of the
# USB controller with a host on its bus (tests/nrf52/renode/HmNrfUsbd.cs):
# enumeration, the console on that line, flow control, suspend, the port
# closed, the cable pulled, and the host tool's shared line and 9P over it
# (tests/nrf52/usb_test.py; docs/usb.md says what that is worth).
usbtest() {
    python3 -I tests/nrf52/usb_test.py $B $L/usb > $L/usb.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/usb.out; return 77; }
    grep -v '^\[usb\] ok: ' $L/usb.out
    [ $rc = 0 ] && [ "$(grep -c '^\[usb\] ok: ' $L/usb.out)" = 59 ]
}
step renode_usb usbtest
# The USB functions (drivers/usb/, docs/usb.md) against the same model: a
# composite device of serial, drive, mtp and net (usbdisk's RAM disk over
# mass storage, mtpd on /tmp, NTBs to netd), 9P on the second ACM line,
# refused lists, and back to serial (tests/nrf52/usb_fn_test.py).
usbfntest() {
    python3 -I tests/nrf52/usb_fn_test.py $B $L/usbfn > $L/usbfn.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/usbfn.out; return 77; }
    grep -v '^\[usbfn\] ok: ' $L/usbfn.out
    [ $rc = 0 ] && [ "$(grep -c '^\[usbfn\] ok: ' $L/usbfn.out)" = 57 ]
}
step renode_usbfn usbfntest
# netd, the TCP/IP stack, frames in and out through the same model's NCM
# function (tests/nrf52/net_test.py, docs/net.md): ARP, ping, DHCP, resets,
# two calls at once with a lost segment and two out of order, a call out of
# the device with retransmission, UDP both ways, /net's files.
nettest() {
    python3 -I tests/nrf52/net_test.py $B $L/net > $L/net.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/net.out; return 77; }
    grep -v '^\[net\] ok: ' $L/net.out
    [ $rc = 0 ] && [ "$(grep -c '^\[net\] ok: ' $L/net.out)" = 51 ]
}
step renode_net nettest
# 9P across machines over TCP through the same NCM function, its frames
# relayed to passt (the PC's user-mode network, no root): network mounts and cpu
# (tests/9p/net9p_usb.py with tests/9p/net9p_test.py's checks; docs/9p.md).
net9ptest() {
    python3 -I tests/9p/net9p_usb.py $B $L/net9p > $L/net9p.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/net9p.out; return 77; }
    grep -v '^\[net9p\] ok: ' $L/net9p.out
    [ $rc = 0 ] && [ "$(grep -c '^\[net9p\] ok: ' $L/net9p.out)" = 29 ]
}
step renode_net9p net9ptest
# The image built with the one-byte UARTE driver boots too (the way back).
step renode_onebyte bash tests/nrf52/renode_onebyte.sh
# The firmware self-update (docs/update.md).
step fwhost bash tests/nrf52/fwhost/run.sh
fwupdate() {
    python3 -I tests/nrf52/fwupdate_test.py $B $L/fwupdate > $L/fwupdate.out 2>&1; rc=$?
    [ $rc = 77 ] && { tail -1 $L/fwupdate.out; return 77; }
    cat $L/fwupdate.out
    [ $rc = 0 ] && [ "$(grep -c '^\[fwupdate\] ok: ' $L/fwupdate.out)" = 129 ]
}
step fwupdate fwupdate
# The device files for a robot: pin changes, PWM, servos, the ADC, SPI, a
# second UART, against Renode's GPIOTE model and this tree's own models of
# the other four (tests/nrf52/renode_robot.sh; docs/devices.md).
step renode_robot bash tests/nrf52/renode_robot.sh
echo "[nrf52] $failed failed steps"
exit $failed
