#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# check_rwpi.sh BUILD [MIN [BOARD]]: every program of the Teensy's /bin is an RWPI
# executable that runs in place from flash with nothing to relocate
# (boards/teensy41/board.mk PROG_ABI=rwpi; kernel/proc.ad _load_rwpi
# applies no relocation): ET_EXEC with a code and a data segment (code at
# 0, data at the r9 marker 0x40000000), a stack size in PT_GNU_STACK, the
# code 8-aligned in the file, no relocation section in the program and no
# absolute (R_ARM_ABS32) relocation in its object, which would be a pointer
# the loader cannot fix.  The retired Feather's suite checked this until
# 2026-12-05.  Except the programs board.mk builds as PIEs all the same
# (PROGS_PIE: wasm, whose tables of function pointers RWPI cannot
# initialise), which proc_load copies into RAM and relocates: those are
# ET_DYN, one load segment at 0, a stack size in PT_GNU_STACK, a dynamic
# section (the loader finds the relocations through PT_DYNAMIC only) and no
# relocation but R_ARM_RELATIVE (the only kind the loader applies).  Every
# program, either kind, carries the note that names BOARD (default
# teensy41; user/rt/note.S), without which the kernel does not run it.
set -uo pipefail
B="${1:-build/teensy41}"
BOARD="${3:-teensy41}"
PIE=" $(sed 's/#.*//' "boards/$BOARD/board.mk" | sed -n 's/^ *PROGS_PIE *[:+?]*= *//p' | tr '\n' ' ') "
# the note: HMicro, type 2, 20 bytes: 4 of flags, then BOARD NUL-padded
tag=$(printf '%s' "$BOARD" | od -An -tx1 | tr -s ' \n' ' ' | sed 's/^ //; s/ $//')
# (llvm-readelf prints the owner's NUL padding: taken out before grep)
note_ok() {
    local t; t=$(llvm-readelf -n "$1" | tr -d '\0' | grep -A1 -E '^ *HMicro +0x00000014')
    grep -qE "description data: ([0-9a-f]{2} ){4}$tag 00" <<< "$t"
}
bad=0; n=0; np=0
for f in "$B"/user/*.elf; do
    n=$((n+1)); p=$(basename "$f" .elf)
    h=$(llvm-readelf -h -l "$f")
    note_ok "$f" || { echo "FAIL: $p: no note naming $BOARD"; bad=1; }
    if [[ "$PIE" == *" $p "* ]]; then
        np=$((np+1))
        grep -q 'Type: *DYN' <<< "$h" || { echo "FAIL: $p is not ET_DYN (PROGS_PIE)"; bad=1; }
        nl=$(grep -c ' LOAD ' <<< "$h")
        [ "$nl" = 1 ] || { echo "FAIL: $p has $nl LOAD segments (one expected of a PIE)"; bad=1; }
        grep -qE '^ *LOAD +0x[0-9a-f]+ 0x0+ ' <<< "$h" || { echo "FAIL: $p: not linked at 0"; bad=1; }
        grep -qE 'GNU_STACK +0x0+ 0x0+ 0x0+ 0x0+ 0x0*[1-9a-f]' <<< "$h" || { echo "FAIL: $p: no stack size in PT_GNU_STACK"; bad=1; }
        grep -qE '^ *DYNAMIC ' <<< "$h" || { echo "FAIL: $p: no PT_DYNAMIC (the loader would apply no relocation)"; bad=1; }
        r=$(llvm-readelf -r "$f")
        grep -q '\.rela\.' <<< "$r" && { echo "FAIL: $p has RELA relocations"; bad=1; }
        o=$(grep -E '^[0-9a-f]{8} ' <<< "$r" | grep -cv 'R_ARM_RELATIVE')
        [ "$o" = 0 ] || { echo "FAIL: $p has $o relocations other than R_ARM_RELATIVE"; bad=1; }
        continue
    fi
    # (the text is read from a here-string, not from `echo "$h" |`: under
    # pipefail a `grep -q` that has its match and leaves ends the echo with
    # SIGPIPE when the echo has not written all of it yet, and the line
    # failed though the program was right: seen on a busy PC, "idlestat is
    # not ET_EXEC")
    grep -q 'Type: *EXEC' <<< "$h" || { echo "FAIL: $p is not ET_EXEC"; bad=1; }
    nl=$(grep -c ' LOAD ' <<< "$h")
    [ "$nl" = 2 ] || [ "$p" = regprobe ] || { echo "FAIL: $p has $nl LOAD segments (code and data expected)"; bad=1; }
    la=$(awk '$1=="LOAD" {print $3}' <<< "$h")
    grep -qE '^0x0+$' <<< "$(sed -n 1p <<< "$la")" || { echo "FAIL: $p: code not linked at 0"; bad=1; }
    [ "$nl" = 2 ] && { grep -qE '^0x0*40000000$' <<< "$(sed -n 2p <<< "$la")" || { echo "FAIL: $p: data not at 0x40000000"; bad=1; }; }
    grep -qE 'GNU_STACK +0x0+ 0x0+ 0x0+ 0x0+ 0x0*[1-9a-f]' <<< "$h" || { echo "FAIL: $p: no stack size in PT_GNU_STACK"; bad=1; }
    off=$(awk '$1=="LOAD"{print $2}' <<< "$h" | sed -n 1p)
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
[ $bad = 0 ] && echo "ok: $((n-np)) programs: ET_EXEC, code at 0 and data at 0x40000000 (regprobe: code only), PT_GNU_STACK set, code 8-aligned in the file, no relocation section, no absolute relocation in any object; $np PIE ($(echo $PIE)): ET_DYN, one segment at 0, PT_GNU_STACK and PT_DYNAMIC set, R_ARM_RELATIVE only; every one's note names $BOARD"
exit $bad
