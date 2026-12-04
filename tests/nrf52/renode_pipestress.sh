#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Pipelines at the Feather image's shell in Renode (tests/shell/pipestress.py
# over Renode's socket terminal on UARTE0), as tests/nrf52/renode_session.sh
# starts it.  Not part of make test-nrf52 (it is long); run by hand:
#
#   bash tests/nrf52/renode_pipestress.sh [pipestress.py options]
#
# e.g. --line --count 2000.  Output in build/nrf52/pipestress/.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
RENODE="${RENODE:-/var/tmp/hackerslide-agent/tools/dl-renode-1.17.1/renode_1.17.1-portable/renode}"
E="${E:-build/feather-nrf52840/hmicro.elf}"
B="${OUT:-build/nrf52/pipestress}"; mkdir -p $B
[ -x "$RENODE" ] || { echo "[renode] SKIP: no Renode at $RENODE (set RENODE=)"; exit 77; }
PORT=$(( 20000 + RANDOM % 20000 ))
bash tests/nrf52/renode_resc.sh $E $PORT > $B/session.resc
rm -f $B/stdin; mkfifo $B/stdin
"$RENODE" --disable-gui --console -e "include @$(pwd)/$B/session.resc" < $B/stdin > $B/renode.log 2>&1 &
RPID=$!
exec 8>$B/stdin
python3 -I tests/shell/pipestress.py --tcp 127.0.0.1:$PORT "$@" $B/pipestress.out
rc=$?
kill $RPID 2>/dev/null; wait $RPID 2>/dev/null; exec 8>&-; rm -f $B/stdin
grep '^HANG\|^RESULT' $B/pipestress.out
exit $rc
