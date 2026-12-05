#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# check_rwpi.sh BUILD [MIN]: every program of the Teensy's /bin is an RWPI
# executable that runs in place from flash with nothing to relocate
# (boards/teensy41/board.mk PROG_ABI=rwpi; kernel/proc.ad _load_rwpi
# applies no relocation): ET_EXEC with a code and a data segment (code at
# 0, data at the r9 marker 0x40000000), a stack size in PT_GNU_STACK, the
# code 8-aligned in the file, no relocation section in the program and no
# absolute (R_ARM_ABS32) relocation in its object, which would be a pointer
# the loader cannot fix.  The retired Feather's suite checked this until
# 2026-12-05.
set -uo pipefail
B="${1:-build/teensy41}"
bad=0; n=0
for f in "$B"/user/*.elf; do
    n=$((n+1)); p=$(basename "$f" .elf)
    h=$(llvm-readelf -h -l "$f")
    echo "$h" | grep -q 'Type: *EXEC' || { echo "FAIL: $p is not ET_EXEC"; bad=1; }
    nl=$(echo "$h" | grep -c ' LOAD ')
    [ "$nl" = 2 ] || [ "$p" = regprobe ] || { echo "FAIL: $p has $nl LOAD segments (code and data expected)"; bad=1; }
    echo "$h" | awk '$1=="LOAD" && NR>0 {print $3}' | head -1 | grep -qE '^0x0+$' || { echo "FAIL: $p: code not linked at 0"; bad=1; }
    [ "$nl" = 2 ] && { echo "$h" | awk '$1=="LOAD" {print $3}' | sed -n 2p | grep -qE '^0x0*40000000$' || { echo "FAIL: $p: data not at 0x40000000"; bad=1; }; }
    echo "$h" | grep -qE 'GNU_STACK +0x0+ 0x0+ 0x0+ 0x0+ 0x0*[1-9a-f]' || { echo "FAIL: $p: no stack size in PT_GNU_STACK"; bad=1; }
    off=$(echo "$h" | awk '$1=="LOAD"{print $2; exit}')
    [ $((off % 8)) = 0 ] || { echo "FAIL: $p: code at file offset $off, not 8-aligned (the loader would copy it)"; bad=1; }
    r=$(llvm-readelf -S "$f" | grep -cE ' \.rela?\.')
    [ "$r" = 0 ] || { echo "FAIL: $p has $r relocation sections"; bad=1; }
    o="$B/user/$p.o"
    if [ -f "$o" ]; then
        a=$(llvm-readelf -r "$o" | grep -v '\.debug\|\.ARM\.ex' | grep -c 'R_ARM_ABS32')
        [ "$a" = 0 ] || { echo "FAIL: $o has $a absolute relocations (an RWPI program cannot have them)"; bad=1; }
    else
        echo "FAIL: $o missing"; bad=1
    fi
done
[ $n -ge "${2:-30}" ] || { echo "FAIL: only $n programs in $B/user"; bad=1; }
[ $bad = 0 ] && echo "ok: $n programs: ET_EXEC, code at 0 and data at 0x40000000 (regprobe: code only), PT_GNU_STACK set, code 8-aligned in the file, no relocation section, no absolute relocation in any object"
exit $bad
