#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# tests/crypto/host.sh -- the known-answer tests of lib/crypto on the PC:
# lib/crypto/kat.ad compiled by the Adder compiler's LLVM lane for x86-64
# (host_ac --backend=llvm, clang), then run.  The same file runs on the
# device as `ssh -T`.  Exit status 0 when every check passed.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ADDER="${ADDER:-../adder}"
B="${B:-build/crypto-host}"
CLANG="${CLANG:-clang}"
HOST_AC="$(cd "$ADDER" && pwd)/build/cutover/host_ac.elf"
mkdir -p "$B"
bash scripts/mkroot.sh "$B/root" mps2_an500 >/dev/null
( cd "$B/root" && "$HOST_AC" --backend=llvm tests/crypto/kat_host.ad "$(pwd)/../kat.ll" ) > "$B/compile.log" 2>&1 \
    || { echo "[crypto] FAIL: compile ($B/compile.log)"; tail -5 "$B/compile.log"; exit 1; }
"$CLANG" -O2 -w "$B/kat.ll" "$ADDER/scripts/adder_llvm_runtime.c" -o "$B/kat" > "$B/link.log" 2>&1 \
    || { echo "[crypto] FAIL: link ($B/link.log)"; tail -5 "$B/link.log"; exit 1; }
"$B/kat" | tee "$B/kat.out"
rc=${PIPESTATUS[0]}
n=$(grep -c '^kat: ok' "$B/kat.out")
if [ "$rc" = 0 ] && ! grep -q FAIL "$B/kat.out"; then
    echo "[crypto] ok: $n known-answer checks on the PC (x86-64)"
    exit 0
fi
echo "[crypto] FAIL: $rc failures"
exit 1
