# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session tests/imxrt/kitsys.sh types at the kit system's shell (sourced
# there: sh, frame, touch_, key, typ come from it).  Every `frame NAME` is a
# picture tests/imxrt/kitsys_check.py looks at; every `pix NAME` records
# /dev/draw's counters (the pixels sent so far) for the numbers in
# docs/flick-micro.md, section 7.  Touch coordinates are the panel's
# (portrait 320 x 480).
pix() { sh "echo measure $1"; sh 'cat /dev/draw/ctl'; }

sh 'flick &'
flickpid=$(grep -ao '\[1\] [0-9]*' $B/shell.out | tail -1 | cut -d' ' -f2)
sh 'sleep 1'
frame home
pix home
sh 'sleep 1'
pix idle-1s                             # one second: the clock in the bar
# an edge swipe, photographed half way: the pill follows the finger
touch_ down 4 240
touch_ move 30 240
sh 'echo measure pill-a; cat /dev/draw/ctl; echo move 64 244 > /dev/model/touch; echo measure pill-b; cat /dev/draw/ctl'
frame pill
touch_ up
frame notifications
pix notifications
touch_ swipe 316 240 100 240            # leftwards: back home
frame home2
touch_ swipe 316 240 100 240            # from the right edge: open apps (none yet)
frame apps-empty
key f1                                  # F1: home
pix f1-home
touch_ tap 54 68                        # Terminal
sh 'sleep 2'
frame terminal
pix terminal
typ 'echo flick-ok\r'
sh 'sleep 1'
frame terminal-echo
pix terminal-echo
sh 'cat /proc/meminfo'
sh 'ps'
touch_ swipe 160 476 160 300            # up from the bottom: home, the terminal runs on
frame home-running
touch_ tap 160 68                       # System
sh 'sleep 1'
frame system
touch_ swipe 160 476 160 300            # home
touch_ tap 266 68                       # Clock: three apps open
sh 'sleep 1'
pix before-switcher
touch_ swipe 316 240 100 240            # open apps: the cards, Clock in the middle
pix switcher
frame apps-3
# scrolling: the cards follow the finger, photographed half way
touch_ down 220 240
touch_ move 180 240
# one step measured inside one command line: the counters just before and
# just after (the move is 30 ms; a commit of the once-a-second refresh may
# fall into it: the gens say how many commits there were)
sh 'echo measure step-a; cat /dev/draw/ctl; echo move 140 240 > /dev/model/touch; echo measure step-b; cat /dev/draw/ctl'
frame apps-scroll
touch_ up                               # they come to rest: System in the middle
pix scroll-snap
frame apps-snap
touch_ swipe 160 240 160 60             # System flicked up: closed
frame apps-2
touch_ tap 160 240                      # the card in the middle (Terminal): to the front
frame terminal-again
touch_ swipe 160 2 160 200              # down from the top: the terminal is closed
frame closed
pix closed
key f3                                  # F3: open apps: only Clock
frame apps-1
key esc right enter                     # Esc: home; right: System selected; Enter: open
sh 'sleep 1'
frame keys-system
key f4                                  # F4: close it
touch_ tap 54 172                       # Calculator
typ '12*34='
frame calc
touch_ tap 46 166                       # C
touch_ tap 46 234                       # 7
touch_ tap 274 370                      # +
touch_ tap 122 302                      # 5
touch_ tap 236 438                      # =
frame calc-tap
key f4
touch_ tap 266 68                       # Clock (open since before: to the front)
sh 'sleep 1'
frame clock
key f2                                  # F2: notifications
frame notifications-2
key f1
sh 'cat /dev/draw/scene | wc'
sh 'cat /proc/meminfo'
sh 'ps'
# flick ended from outside (as a crash would end it): the next key gives the
# screen back to the console, landscape, redrawn
sh "kill $flickpid"
sh 'sleep 1'
key enter
sh 'cat /dev/draw/ctl'
frame console-back
