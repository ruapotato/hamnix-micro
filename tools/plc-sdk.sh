#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Yevhenii Ponomar
# Hamnix Micro -- what building a PLC program (IEC 61131-3 Structured Text)
# for `wasm` needs (docs/plc.md), made once in build/plc-sdk:
#
#   rusty/target/release/plc        RuSTy, the ST compiler on LLVM
#                                   (github.com/PLC-lang/rusty), built from
#                                   a pinned commit
#   libiec61131std.a                RuSTy's standard library (TON, TOF, CTU,
#                                   the conversions ...) for wasm32-wasip1
#   plc-cc                          ST files + C files -> one .wasm: the ST
#                                   compiled by plc for wasm32, linked with
#                                   lib/plcrt (the scan cycle, the HMI) and
#                                   the C main by build/wasm-sdk/wasm-cc
#
# Needs what tools/wasm-sdk.sh needs, and cargo, rustc, the Rust standard
# library for wasm32-wasip1 and LLVM 21's development files (Fedora: rust
# cargo rust-std-static-wasm32-wasip1 llvm21-devel; LLVM_SYS_211_PREFIX
# elsewhere).
#
# usage: tools/plc-sdk.sh             make it (again only what is missing)
#        build/plc-sdk/plc-cc -o app.wasm prog.st main.c
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$HERE/build/plc-sdk"
RUSTY_COMMIT=0e7b12d4fd55c0b81382704d9190fbc7128b7568    # main, 2026-12-17
export LLVM_SYS_211_PREFIX="${LLVM_SYS_211_PREFIX:-/usr/lib64/llvm21}"

bash "$HERE/tools/wasm-sdk.sh"
mkdir -p "$OUT"
src="$OUT/rusty"
if [ ! -d "$src/.git" ]; then
    git clone -q https://github.com/PLC-lang/rusty "$src"
fi
if [ "$(git -C "$src" rev-parse HEAD)" != "$RUSTY_COMMIT" ]; then
    git -C "$src" fetch -q origin "$RUSTY_COMMIT" 2>/dev/null || true
    git -C "$src" checkout -q "$RUSTY_COMMIT"
fi
PLC="$src/target/release/plc"
STD="$src/target/wasm32-wasip1/release/libiec61131std.a"
[ -x "$PLC" ] || (cd "$src" && cargo build -q --release --bin plc)
# The library's build.rs compiles its ST half with plc_driver for $TARGET.
[ -f "$STD" ] || (cd "$src" && cargo build -q --release -p iec61131std --target wasm32-wasip1 2>/dev/null)
[ -f "$STD" ] || { echo "plc-sdk: the standard library did not build (cargo build -p iec61131std --target wasm32-wasip1)" >&2; exit 1; }

# plc-cc [-o OUT] FILE.st... FILE.c... [cc options]: the .st files are one
# compilation unit for plc (with the standard library's declarations), the
# rest goes to wasm-cc with lib/plcrt.  The library's string conversions
# warn of a signature mismatch between their ST and Rust halves at the link
# (RuSTy's, for wasm32): the warning is dropped, those functions are not
# for use until it is fixed there.
cat > "$OUT/plc-cc" <<EOF
#!/bin/sh
# made by tools/plc-sdk.sh
set -e
st=""; rest=""; out=a.wasm
while [ \$# -gt 0 ]; do
    case "\$1" in
        -o) out="\$2"; shift 2; continue ;;
        *.st) st="\$st \$1" ;;
        *) rest="\$rest \$1" ;;
    esac
    shift
done
rm -f "\$out"
tmp="\$(mktemp -d)"; trap 'rm -rf "\$tmp"' EXIT
"$PLC" -c --target wasm32-unknown-wasi -i "$src/libs/stdlib/iec61131-st/*.st" \$st -o "\$tmp/st.o"
"$HERE/build/wasm-sdk/wasm-cc" -O2 -I"$HERE/lib/plcrt" -Wl,--strip-all -o "\$out" \\
    "$HERE"/lib/plcrt/*.c \$rest "\$tmp/st.o" "$STD" 2>&1 | grep -v -e 'signature mismatch' -e '^>>> ' -e '^\$' >&2 || true
test -f "\$out"
EOF
chmod +x "$OUT/plc-cc"
echo "plc-sdk: $OUT/plc-cc"
