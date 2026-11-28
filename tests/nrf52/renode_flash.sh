#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Feather nRF52840 image's flash, in Renode: the unchanged image
# (build/feather-nrf52840/hmicro.elf) with a model of the QSPI peripheral
# and a 2 MB flash chip added to the machine
# (tests/nrf52/renode/HmNrfQspi.cs, which keeps the chip's content in a
# file).  Two runs of the emulator on the same chip file:
#   1  a blank chip: found by its JEDEC id, not mounted, nothing written;
#      mkflashfs; files, a program run from the flash, a start-up script;
#      halt
#   2  the chip after the reset: mounted at boot, /home and /etc from it,
#      the script ran, the files and the program are there
# and tools/norfs.py reads the chip file after each.
# EMULATOR ONLY, and less than that: the QSPI model is this tree's own
# reading of the specification, and in it nothing takes time.  (The driver
# has also run on the real chip: docs/flash.md.)
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E=build/feather-nrf52840/hmicro.elf
B=build/nrf52/renode-flash; mkdir -p $B
fails=0
ok()  { echo "[renode-flash] ok: $1"; }
bad() { echo "[renode-flash] FAIL: $1"; fails=$((fails+1)); }
expect() { if grep -Eq -- "$3" "$2"; then ok "$1"; else bad "$1 (no match for /$3/)"; fi; }
[ -x "$RENODE" ] || { echo "[renode-flash] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
[ -f $E ] || { echo "[renode-flash] FAIL: $E missing (make BOARD=feather-nrf52840)"; exit 1; }
CHIP=$(pwd)/$B/chip.bin
rm -f $CHIP
{ cat tests/nrf52/feather_nrf52840.repl; printf '\nqspi: SPI.HmNrfQspi @ sysbus 0x40029000\n    file: "%s"\n' "$CHIP"; } > $B/feather_flash.repl
run() {  # run <n> <session file>
    PORT=$(( 20000 + RANDOM % 20000 ))
    { echo "include @$(pwd)/tests/nrf52/renode/HmNrfQspi.cs"; bash tests/nrf52/renode_resc.sh $E $PORT $B/feather_flash.repl; } > $B/session$1.resc
    rm -f $B/stdin; mkfifo $B/stdin
    "$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session$1.resc" < $B/stdin > $B/renode$1.log 2>&1 &
    RPID=$!
    exec 8>$B/stdin
    python3 -I tests/nrf52/uart_session.py 127.0.0.1:$PORT $2 $B/console$1.raw 2> $B/driver$1.log
    drc=$?
    kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
    cat $B/driver$1.log
    sed 's/\r*$//; s/.*\r//; s/\x1b\[[0-9;?]*[A-Za-z]//g' < $B/console$1.raw | grep -v '^\[hamsh:stage' > $B/console$1.txt
    sed 's/^/    /' $B/console$1.txt
    [ "$drc" = 0 ] && ok "run $1: every command was answered" || bad "run $1: $drc waits failed"
    grep -q 'HmNrfQspi:' $B/renode$1.log && { bad "run $1: the QSPI model reports a broken rule"; grep 'HmNrfQspi:' $B/renode$1.log | head -5; } || ok "run $1: the QSPI model saw no rule broken (write enable before every program and erase, no page crossed, IO2 and IO3 high)"
    grep -q 'ended:' $B/console$1.txt && bad "run $1: a fault was reported" || ok "run $1: no fault"
}
echo "[renode-flash] --- run 1: a blank chip"
run 1 tests/nrf52/flash_session1.txt
S=$B/console1.txt
expect "boot: the chip is found by its id; quad-enable reported and left" $S '^flash: QSPI: JEDEC id 0xc84015, status 0x00 0x02 \(quad-enable set; left as it is\)$'
expect "boot: 2048 KB, not mounted, nothing written" $S '^flash: GD25Q16C on QSPI \(single line\), 2048 KB: not mounted \(no Hamnix Micro flash file system on the device\); nothing was written to it\.'
expect "/dev/flashctl: the geometry" $S '^device GD25Q16C on QSPI \(single line\), 2097152 bytes, sectors of 4096, pages of 256, jedec c84015$'
expect "/dev/flashctl before mkflashfs: programs 0, erases 0" $S 'programs 0, erases 0, errors 0$'
expect "mkflashfs: done" $S '^mkflashfs: done$'
expect "... 512 sectors, 511 free" $S '^  sectors 512: free 511, log 1, data 0$'
expect "echo > and >>, cat" $S '^and a second line$'
expect "a program copied to the flash runs from it" $S '^  arg: from-the-qspi-flash$'
expect "df" $S '^flash0 +/n/flash +norfs +rw +[0-9]+K, free [0-9]+K$'
expect "a second mkflashfs is refused" $S '^mkflashfs: not done: the device is not blank'
expect "halt" $S '^\[hmicro\] exit status 0$'
if python3 -I tools/norfs.py check $CHIP > $B/pc1.txt 2>&1; then ok "tools/norfs.py: the chip file's checksums are good ($(sed -n 2p $B/pc1.txt))"; else bad "tools/norfs.py check"; cat $B/pc1.txt; fi
python3 -I tools/norfs.py cat $CHIP hello | cmp -s - build/feather-nrf52840/user/hello && python3 -I tools/norfs.py cat $CHIP home/vi.copy | cmp -s - build/feather-nrf52840/user/vi \
    && ok "... hello and home/vi.copy on the chip are byte for byte the image's programs" || bad "the programs on the chip differ from the build's"
[ "$(python3 -I tools/norfs.py cat $CHIP note)" = "kept across a reset
and a second line" ] && ok "... the note is what was written" || bad "the note on the chip"
echo "[renode-flash] --- run 2: the same chip after the reset"
run 2 tests/nrf52/flash_session2.txt
S=$B/console2.txt
expect "boot: mounted at /n/flash" $S '^flash: GD25Q16C on QSPI \(single line\), 2048 KB: file system mounted at /n/flash, [0-9]+ of 512 sectors free$'
expect "the shell ran /n/flash/etc/hamsh.rc" $S '^rc-from-the-qspi-flash$'
expect "the note survived" $S '^and a second line$'
expect "the program on the flash runs" $S '^  arg: after-the-reset$'
expect "/home is the flash's: vi.copy with the size of /bin/vi" $S "^[0-9]+ [0-9]+ $(stat -c %s build/feather-nrf52840/user/vi)\$"
expect "/proc/self/ns: the binds" $S "^bind '#n/home' /home\$"
expect "halt" $S '^\[hmicro\] exit status 0$'
if python3 -I tools/norfs.py check $CHIP > $B/pc2.txt 2>&1; then ok "tools/norfs.py: checksums good after run 2"; else bad "tools/norfs.py check after run 2"; cat $B/pc2.txt; fi
[ "$(python3 -I tools/norfs.py cat $CHIP note | tail -1)" = "a third line" ] && ! python3 -I tools/norfs.py cat $CHIP hello > /dev/null 2>&1 && ok "... the append and the rm of run 2 are on the chip" || bad "run 2's changes are not on the chip"
grep '^erases\|^sectors' $B/pc2.txt | sed 's/^/[renode-flash]   /'
echo "[renode-flash] $fails failures"
exit $fails
