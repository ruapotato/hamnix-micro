#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Yevhenii Ponomar
# Hamnix Micro -- what building a WebAssembly program for `wasm` needs
# (docs/wasm.md), made once in build/wasm-sdk:
#
#   libclang_rt.builtins-wasm32.a   compiler-rt's builtins for wasm32, which
#                                   wasi-libc calls (__muloti4, the long
#                                   double helpers of printf) and which
#                                   distributions seldom ship.  Compiled
#                                   from LLVM's source of the clang in use
#                                   (a sparse clone of its tag), unless
#                                   clang has them already (Debian:
#                                   libclang-rt-NN-dev-wasm32).
#   wasm-cc                         clang for wasm32-wasi with that library
#                                   and the sizes of a small machine.
#
# Needs clang, wasm-ld (lld), llvm-ar, git, and a WASI sysroot (Fedora:
# wasi-libc-devel wasi-libc-static, at /usr/wasm32-wasi; Debian: wasi-libc,
# in /usr; else WASI_SYSROOT).
#
# usage: tools/wasm-sdk.sh            make it (again only if missing)
#        build/wasm-sdk/wasm-cc -O2 -o prog.wasm prog.c
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$HERE/build/wasm-sdk"
SYSROOT="${WASI_SYSROOT:-/usr/wasm32-wasi}"
[ -n "${WASI_SYSROOT:-}" ] || [ -d "$SYSROOT" ] || [ ! -f /usr/lib/wasm32-wasi/libc.a ] || SYSROOT=/usr
CLANG="${CLANG:-clang}"
AR="${AR:-llvm-ar}"
LIB="$OUT/libclang_rt.builtins-wasm32.a"

[ -d "$SYSROOT" ] || { echo "wasm-sdk: no WASI sysroot at $SYSROOT (set WASI_SYSROOT)" >&2; exit 1; }
mkdir -p "$OUT"

if [ ! -f "$LIB" ]; then
    # clang's own, where the distribution ships them
    own="$("$CLANG" --target=wasm32-wasi -print-libgcc-file-name 2>/dev/null || true)"
    [ ! -f "$own" ] || cp "$own" "$LIB"
fi
if [ ! -f "$LIB" ]; then
    ver="$("$CLANG" -dumpversion)"
    src="$OUT/llvm-$ver"
    if [ ! -d "$src/compiler-rt/lib/builtins" ]; then
        rm -rf "$src"
        git clone -q --depth 1 --filter=blob:none --sparse -b "llvmorg-$ver" \
            https://github.com/llvm/llvm-project "$src"
        git -C "$src" sparse-checkout set compiler-rt/lib/builtins
    fi
    obj="$OUT/obj"
    rm -rf "$obj" && mkdir -p "$obj"
    # The generic builtins: every C file at the top of builtins/ that
    # compiles for wasm32 (those that need an OS or a CPU of their own do
    # not, and are not wanted).
    n=0
    for f in "$src"/compiler-rt/lib/builtins/*.c; do
        b="$(basename "$f" .c)"
        if "$CLANG" --target=wasm32-wasi -Wno-deprecated --sysroot="$SYSROOT" -O2 -w \
               -fno-builtin -c "$f" -o "$obj/$b.o" 2>/dev/null; then
            n=$((n + 1))
        fi
    done
    "$AR" rcs "$LIB" "$obj"/*.o
    rm -rf "$obj"
    echo "wasm-sdk: $n builtins in $LIB"
fi

# The compiler: 16 KB of wasm stack and 128 KB of memory to start with
# (wasm-ld's 64 KB stack and 128 KB are a PC's); a program asks for more
# with its own -Wl,-z,stack-size=... and -Wl,--initial-memory=...
cat > "$OUT/wasm-cc" <<EOF
#!/bin/sh
# made by tools/wasm-sdk.sh
exec "$CLANG" --target=wasm32-wasi -Wno-deprecated --sysroot="$SYSROOT" \\
    -nodefaultlibs -Wl,-z,stack-size=16384 -Wl,--initial-memory=131072 \\
    "\$@" -lc "$LIB"
EOF
chmod +x "$OUT/wasm-cc"
