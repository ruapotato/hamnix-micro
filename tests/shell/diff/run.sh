#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The shell and the programs of this tree answer as Hamnix Micro 0.8 did
# (commit 8833fee: the shell with fixed tables, before its memory was cut).
#
#   run.sh check [ELF] [OUTDIR]   type the sessions *.ses at the QEMU image
#                                 and compare with expected/NAME.ref, command
#                                 by command (compare.py); the differences
#                                 that are meant are listed, with the reason,
#                                 in intended/NAME.txt
#   run.sh limits [ELF] [OUTDIR]  the limit sessions (gen_limits.py): every
#                                 limit is at least what expected/limits.min
#                                 records for 0.8 on this board
#   run.sh record REF_TREE        (re)write expected/ from a built tree of
#                                 0.8: `git worktree add ../ref 8833fee`,
#                                 `make ADDER=...` there, then this
#
# The sessions run side by side, each in its own QEMU.  README.md has more.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE/../../.."
MODE="${1:-check}"
SESSIONS="lang shell tools sys"
par() {  # par ELF OUTDIR SUFFIX FILE...: run the session files side by side
    local elf="$1" out="$2" suf="$3" n; shift 3
    for f in "$@"; do
        n="$(basename "$f" .ses)"
        python3 -I "$HERE/drive.py" --qemu "$elf" "$f" "$out/$n.$suf" &
        while [ "$(jobs -r | wc -l)" -ge "${DIFF_JOBS:-6}" ]; do wait -n; done
    done
    wait
}
case "$MODE" in
check)
    ELF="${2:-build/hmicro.elf}"; OUT="${3:-build/shelldiff}"; mkdir -p "$OUT"
    files=(); for n in $SESSIONS redirect hamsh; do files+=("$HERE/$n.ses"); done
    par "$ELF" "$OUT" out "${files[@]}"
    rc=0
    # redirect.ses: expected/redirect.ref is this tree's own answer (0.8 hangs there);
    # hamsh.ses: the one language (2026-12-04), this tree's own answer too
    for n in $SESSIONS redirect hamsh; do
        r="$(python3 -I "$HERE/compare.py" "$HERE/expected/$n.ref" "$OUT/$n.out" "$HERE/intended/$n.txt" > "$OUT/$n.cmp"; echo $?)"
        echo "[shelldiff] $n: $(tail -1 "$OUT/$n.cmp" | sed 's/^compare: //')"
        [ "$r" = 0 ] || { rc=1; grep -v '^compare: [0-9]* commands' "$OUT/$n.cmp" | head -40; }
    done
    exit $rc;;
limits)
    ELF="${2:-build/hmicro.elf}"; OUT="${3:-build/shelllimits}"; rm -rf "$OUT"; mkdir -p "$OUT"
    python3 -I "$HERE/gen_limits.py" "$OUT" > /dev/null
    par "$ELF" "$OUT" out "$OUT"/limit-*.ses
    python3 -I "$HERE/limits_table.py" "$OUT/limits.spec" - "$OUT" --min "$HERE/expected/limits.min"
    exit $?;;
record)
    REF="$2"; mkdir -p "$HERE/expected" build/shelldiff-ref
    files=(); for n in $SESSIONS; do files+=("$HERE/$n.ses"); done
    par "$REF/build/hmicro.elf" "$HERE/expected" ref "${files[@]}"
    rm -f "$HERE"/expected/*.raw
    python3 -I "$HERE/gen_limits.py" build/shelldiff-ref > /dev/null
    par "$REF/build/hmicro.elf" build/shelldiff-ref out build/shelldiff-ref/limit-*.ses
    python3 -I "$HERE/limits_table.py" build/shelldiff-ref/limits.spec build/shelldiff-ref build/shelldiff-ref \
        | awk 'NR>1 && $2 ~ /^[0-9]+$/ {print $1, $2}' > "$HERE/expected/limits.min"
    echo "[shelldiff] recorded: $(ls "$HERE/expected" | tr '\n' ' ')";;
*) echo "run.sh check|limits|record"; exit 2;;
esac
