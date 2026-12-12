# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitboot5.sh (sourced by tests/imxrt/kitsys.sh:
# sh, frame, say, wait_for come from it): the kit booted with
# /sd/etc/runlevel = 5 on the card.  The boot shell has entered level 5 and
# started flick before its first prompt, while the display thread was still
# in the panel's reset and wake-up (386 ms of waits, thread_sleep).
sh "sleep 2; echo b5-state; runlevel; svc status flick; cat /dev/draw/ctl; grep boot /dev/kmesg; grep -c 'panel: read back' /dev/kmesg"
frame b5-flick
sh 'echo b5-ps; ps'
sh 'echo b5-model; cat /dev/model/panel'
# the console lives: level 3 gives the panel back to it, and what the shell
# prints is in the panel's text cells
sh 'init 3'
sh 'sleep 1'
sh "echo b5-console; svc status flick; cat /dev/draw/ctl; echo b5-on-the-panel; grep -c 'b5-on-the-panel' /dev/screen/text"
frame b5-console
# ... and the long command above is on the panel once, in the rows the
# shell's line editor wrapped it into (79 characters: the panel's console is
# 80 wide; it was painted again on a new row for every key after the 80th)
sh 'echo b5-text; cat /dev/screen/text; echo b5-text-end'
# a boot shell that ends at once: init waits a second before the next one
# (the threads below the processes get the processor: init/main.ad).  The
# first exit is of a shell that has lived for seconds; the second is typed
# as soon as the new shell reads.
sh 'echo b5-exit'
say 'exit'; say $'\r'
wait_for "starting another" || bad "init did not start another shell after exit"
wait_for "ed-readline-first" 2 || bad "no second boot shell"
say 'exit'; say $'\r'
wait_for "starting another" 2 || bad "init did not start another shell after the second exit"
wait_for "ed-readline-first" 3 || bad "no third boot shell"
sh 'sleep 2; echo b5-third; runlevel; svc status flick; ps'
frame b5-again
sh 'init 3'
sh 'sleep 1'
