# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The Files app and the editor (lib/flick/files.ad, lib/flick/edit.ad) in the
# kit system test: sourced by tests/imxrt/kitsys_session.sh with flick at
# home (sh, frame, touch_, key, pix and the on-screen keyboard's otype, okey
# come from there).  Driven through the touch model and the on-screen
# keyboard only; tests/imxrt/kitsys_files_check.py checks the frames and the
# transcript.
#
# The files are made on the card (/sd, FAT): what is written to /tmp lives in
# the kernel heap, which a third process needs while the terminal is open
# (docs/flick-micro.md, section 8).
#
# Where things are (portrait, docs/flick-micro.md, section 6d): the Files
# tile (54, 276); in Files the back button (22, 42), the menu button
# (298, 42), entry k at y 84 + 40 k, menu item i at y 137 + 36 i, a dialog's
# Cancel (94, 177) and OK (226, 177); the editor's toolbar buttons at
# x 168 + 34 i, y 34, its text rows at y 54 + 13 r, column c at x 4 + 6 c;
# its close prompt's Save, Discard, Cancel at (72 | 160 | 248, 177).
# (the rows of /: bin dev etc fd home mnt proc sd srv tmp; mnt since the
# plumber is bound at /mnt/plumb, 2026-12-08)
frow() { echo $((84 + $1 * 40)); }
fmenu() { echo $((137 + $1 * 36)); }
etb() { echo $((168 + $1 * 34)); }
fpress() { touch_ down "$1" "$2"; touch_ wait 700; touch_ up; }  # a long press at (X, Y)
olayer=0; ocaps=0                       # the keyboard comes up afresh, on the letters

touch_ tap 54 276                       # Files: /
sh 'sleep 1'
frame files
sh 'echo fx-ps; ps'                     # flick's block with Files' tables
touch_ swipe 316 240 100 240            # open apps: Files' card in the middle
frame apps-files
touch_ tap 160 240                      # the card: Files again, as it was
frame files-back
touch_ tap 160 "$(frow 9)"              # /tmp
touch_ tap 298 42                       # the menu button: the folder's menu
frame files-menu-dir
touch_ tap 160 "$(fmenu 0)"             # New folder: the name dialog and the keyboard
sh 'sleep 1'
frame files-name
otype 'docs'
okey enter
frame files-newdir
touch_ tap 22 42                        # /
touch_ tap 160 "$(frow 7)"              # /sd (the card, FAT; its rows: books home mp3 music: home is the home directory, made at boot, 2026-12-11)
touch_ tap 298 42
touch_ tap 160 "$(fmenu 0)"             # New folder, with the name of one that is there: refused (a new one would move the rows tapped below; long names: tests/sd/home_card.py)
olayer=0
otype 'music'
okey enter
frame files-sd-nodir
touch_ tap 298 42
touch_ tap 160 "$(fmenu 1)"             # New file
olayer=0
otype 'note.txt'
okey enter                              # made, and opened in the editor
sh 'sleep 1'
frame editor-new
sh 'echo ed-ps; ps'                     # ... and the editor's text
otype 'hello flick'
okey enter
otype 'second lin'
# one key typed into the editor, measured: pressed, then lifted (typed)
sh 'sleep 1'
pix ed-key-0
touch_ down 80 341                      # 'e'
sh 'sleep 1'
pix ed-key-down
touch_ up
sh 'sleep 1'
pix ed-key-up
frame editor-typed
touch_ tap "$(etb 4)" 34                # Save
frame editor-saved
sh 'cat /sd/note.txt; echo; echo note-end'
touch_ swipe 160 2 160 200              # closed (nothing unsaved): home
touch_ tap 54 276                       # Files again: /sd, read again
sh 'sleep 1'
frame files-saved
touch_ tap 160 "$(frow 4)"              # note.txt: the editor, the text as saved
sh 'sleep 1'
frame editor-reopen
touch_ swipe 160 2 160 200
touch_ tap 54 276
fpress 160 "$(frow 4)"                  # a long press on note.txt: its menu
frame files-menu
touch_ tap 160 "$(fmenu 1)"             # Rename: the name in the dialog
for i in 1 2 3; do okey bksp; done
olayer=0
otype 'md'
okey enter                              # (FAT has no rename: copied, the old one removed)
frame files-renamed
fpress 160 "$(frow 4)"
touch_ tap 160 "$(fmenu 3)"             # Copy
touch_ tap 160 "$(frow 3)"              # music
touch_ tap 298 42
touch_ tap 160 "$(fmenu 2)"             # Paste here
frame files-pasted
sh 'cat /sd/music/note.md; echo; echo copy-end'
touch_ tap 22 42                        # back: /sd, music chosen
fpress 160 "$(frow 4)"
touch_ tap 160 "$(fmenu 2)"             # Delete: asked first
frame files-confirm
touch_ tap 226 177                      # Delete
frame files-deleted
sh 'ls /sd; echo ls-end'
touch_ tap 22 42                        # /
touch_ tap 160 "$(frow 0)"              # /bin
frame files-bin
touch_ tap 298 42
touch_ tap 160 "$(fmenu 0)"             # New folder in /bin: refused at once
frame files-ro
touch_ swipe 160 420 160 120 4 40       # a fling upwards
sh 'sleep 1'
frame files-fling
touch_ tap 22 42                        # /
touch_ tap 160 "$(frow 1)"              # /dev
touch_ tap 160 "$(frow 5)"              # /dev/power (the sixth folder since /dev/plumb, 2026-12-08)
touch_ tap 160 "$(frow 0)"              # ctl: in the editor
sh 'sleep 1'
frame editor-ctl
touch_ swipe 160 2 160 200
touch_ tap 54 276
touch_ tap 22 42                        # /dev
touch_ tap 22 42                        # /
touch_ tap 160 "$(frow 7)"              # /sd
touch_ tap 160 "$(frow 3)"              # /sd/music
frame files-music-dir
touch_ tap 160 "$(frow 0)"              # A long tone.wav: Music plays it
sh 'sleep 1'
frame files-music
sh 'echo files-music; cat /dev/audioctl'
touch_ swipe 160 2 160 200              # Music closed: the sound stops
touch_ tap 54 276
touch_ tap 22 42                        # /sd
touch_ tap 22 42                        # /
touch_ tap 160 "$(frow 0)"              # /bin, from the top
touch_ tap 160 "$(frow 5)"              # free: run in the terminal
sh 'sleep 2'
frame files-run
touch_ swipe 160 476 160 200            # home; Files with the terminal open
touch_ tap 54 276
sh 'sleep 1'
frame files-with-term
touch_ swipe 160 476 160 200            # home
touch_ tap 54 68                        # the terminal
olayer=0
otype 'edit /sd/music/note.md'          # the editor from the terminal
okey enter
sh 'sleep 2'
frame editor-from-term
fpress 16 54                            # a long press on "hello": selected
frame editor-select
touch_ tap "$(etb 0)" 34                # Copy
touch_ tap 300 67                       # the end of the second row
touch_ tap "$(etb 0)" 34                # Paste
frame editor-paste
touch_ tap "$(etb 3)" 34                # line numbers
touch_ tap "$(etb 2)" 34                # Find
olayer=0
otype 'second'
okey enter                              # Enter in the find field: the match selected
sh 'sleep 1'
frame editor-find
touch_ tap 290 62                       # Repl: the replacement's field
olayer=0
otype '2nd'
touch_ tap 238 90                       # its Repl: the match replaced (and the next looked for)
sh 'sleep 1'
frame editor-replace
okey esc                                # the find bar closed
touch_ swipe 160 2 160 200              # unsaved changes: Save / Discard / Cancel
frame editor-ask
touch_ tap 160 177                      # Discard: closed
frame editor-discarded
sh 'cat /sd/music/note.md; echo; echo disc-end'
touch_ tap 54 68                        # the terminal
olayer=0
otype 'edit /sd/music/part1.raw'        # 43 KB: more than the editor holds
okey enter
sh 'sleep 2'
frame editor-big
touch_ swipe 160 2 160 200
touch_ tap 54 68                        # the terminal
fpress 160 150                          # a long press types the clipboard ("hello")
sh 'sleep 1'
frame terminal-paste
okey ctrl                               # Ctrl + c: the line dropped
olayer=0
otype 'c'
touch_ swipe 160 2 160 200              # the terminal closed
# a longer text: dragged, then the cursor brought back by an arrow key
sh 'cat /proc/meminfo /proc/tasks /proc/meminfo > /tmp/long.txt'
touch_ tap 54 276                       # Files (at /bin still)
touch_ tap 22 42                        # /
touch_ tap 160 "$(frow 9)"              # /tmp
touch_ tap 160 "$(frow 1)"              # long.txt
sh 'sleep 1'
frame editor-long
touch_ swipe 160 250 160 120 10 30      # dragged up (0.3 s) and let go: it scrolls on, slowing
sh 'sleep 1'
frame editor-scroll
okey down                               # the cursor (on the first row) moves down: back in view
sh 'sleep 1'
frame editor-arrow
touch_ swipe 160 2 160 200              # closed (unchanged): home
touch_ tap 54 276                       # Files
touch_ swipe 160 2 160 200              # closed
sh 'rm /tmp/long.txt'
key f1
sh 'echo files-end; ps; cat /proc/meminfo'  # flick's heap given back (but the clipboard's)
