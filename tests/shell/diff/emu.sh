#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# emu.sh qemu|qemu-m4|feather ELF SESSION OUT
# Types SESSION (drive.py) at the shell of the image ELF in an emulator and
# writes the transcript to OUT.  Run from the top of the tree the image was
# built from (for the Feather, its tests/nrf52/renode_resc.sh starts it the
# way that tree's image starts: 0.8 directly, later ones through stage-0).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KIND="$1"; ELF="$2"; SES="$3"; OUT="$4"
case "$OUT" in /*) ;; *) OUT="$(pwd)/$OUT";; esac
case "$KIND" in
qemu)    exec python3 -I "$HERE/drive.py" --qemu "$ELF" "$SES" "$OUT";;
qemu-m4) exec python3 -I "$HERE/drive.py" --qemu "$ELF" --machine mps2-an386 "$SES" "$OUT";;
feather)
    RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
    [ -x "$RENODE" ] || { echo "emu.sh: no Renode at $RENODE"; exit 77; }
    PORT=$(( 20000 + RANDOM % 20000 ))
    bash tests/nrf52/renode_resc.sh "$ELF" $PORT > "$OUT.resc"
    rm -f "$OUT.stdin"; mkfifo "$OUT.stdin"
    # Renode's own log is cut at 2 MB: a halted kernel makes it write without end
    ( "$RENODE" --disable-gui --console -e "include @$OUT.resc" < "$OUT.stdin" 2>&1 | { head -c 2000000; cat > /dev/null; } > "$OUT.emu.log" ) &
    exec 8>"$OUT.stdin"
    python3 -I "$HERE/drive.py" --tcp 127.0.0.1:$PORT "$SES" "$OUT"; rc=$?
    echo quit >&8 2>/dev/null; exec 8>&-
    sleep 1
    for p in $(pgrep -f "include @$OUT.resc"); do kill $p 2>/dev/null; done
    wait 2>/dev/null; rm -f "$OUT.stdin"
    exit $rc;;
*) echo "emu.sh: qemu, qemu-m4 or feather"; exit 2;;
esac
