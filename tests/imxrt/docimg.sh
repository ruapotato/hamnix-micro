#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# docimg.sh [BUILD]: docs/img/flick-*.png made again from the frames that
# make test-teensy's kit system tests saved (tests/imxrt/kitsys.sh,
# kitphone.sh, kitphone2.sh, kitboot5.sh: BUILD/imxrt/<test>/frames/<tag>.png, what the emulated
# ST7796 showed at that step).  The pictures of docs/flick-micro.md are
# those frames as they are; until 2026-12-16 they were copied by hand, and
# this is the list of which frame each one is.  Run it after `make
# test-teensy` (or tests/imxrt/kitsys.sh, kitphone.sh, kitphone2.sh and kitboot5.sh);
# BUILD is build.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
B="${1:-build}/imxrt"
# docs/img/flick-NAME.png <- TEST/frames/TAG.png
map="
apps kitsys/apps-3
apps-scroll kitsys/apps-scroll
books kitsys/books
books-chapters kitsys/books-chapters
books-notification kitsys/books-notification
books-player kitsys/books-player
books-playing kitsys/books-playing
books-relaunch kitsys/books-relaunch
books-resume kitsys/books-resume
books-sleep kitsys/books-sleep
boot-splash kitboot5/boot-splash
contacts kitphone2/p2-contacts
contacts-delete kitphone2/p2-contact-del
contacts-new kitphone2/p2-contact-new
contacts-page kitphone2/p2-contact2
editor kitsys/editor-typed
editor-ask kitsys/editor-ask
editor-ctl kitsys/editor-ctl
editor-find kitsys/editor-find
editor-scroll kitsys/editor-scroll
editor-select kitsys/editor-select
editor-term kitsys/editor-from-term
files kitsys/files
files-bin kitsys/files-bin
files-confirm kitsys/files-confirm
files-menu kitsys/files-menu
files-music kitsys/files-music-dir
files-name kitsys/files-name
home kitsys/home
home-contacts kitphone2/p2-home
keyboard kitsys/keyboard
keyboard-123 kitsys/keyboard-123
keyboard-hidden kitsys/keyboard-hidden
keyboard-press kitsys/keyboard-press
keyboard-shift kitsys/keyboard-shift
keyboard-sym kitsys/keyboard-sym
keyboard-sym2 kitsys/keyboard-sym2
msgs kitphone/kp-msgs
msgs-list kitphone/kp-list
msgs-long kitphone/kp-long
msgs-name kitphone/kp-naming
msgs-sent kitphone/kp-sent
msgs-thread kitphone/kp-thread
msgs-utf8 kitphone/kp-utf8
music kitsys/music
music-home kitsys/music-home
music-next kitsys/music-next
music-notification kitsys/music-notification
music-paused kitsys/music-paused
music-playing kitsys/music-playing
notifications kitsys/notifications
phone kitphone/kp-phone
phone-bar kitphone/kp-bar
phone-call kitphone/kp-muted
phone-number kitphone/kp-number
phone-recent kitphone/kp-recent
phone-recent-names kitphone/kp-recent2
phone-ring kitphone/kp-ring
phone-ring-hint kitphone2/p2-ring
phone-ring-name kitphone/kp-ring-name
phone-silenced kitphone2/p2-silenced
phone-tone kitphone2/p2-tone2
phone-waiting kitphone/kp-waiting
settings kitphone2/p2-settings
settings-drag kitphone2/p2-settings-drag
system kitsys/system
terminal-echo kitsys/terminal-echo
"
n=0
while read -r name src; do
    [ -n "$name" ] || continue
    f="$B/${src%%/*}/frames/${src#*/}.png"
    [ -f "$f" ] || { echo "docimg: $f missing (make test-teensy first)"; exit 1; }
    cp "$f" "docs/img/flick-$name.png"
    n=$((n + 1))
done <<< "$map"
echo "docimg: $n pictures in docs/img"
