# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitboot5.sh (sourced by tests/imxrt/kitsys.sh:
# sh, frame, say, wait_for come from it): the kit booted with
# /sd/etc/runlevel = 5 on the card.  The boot shell has entered level 5 and
# started flick before its first prompt, while the display thread was still
# in the panel's reset and wake-up (386 ms of waits, thread_sleep).
sh "sleep 2; echo b5-state; runlevel; svc status flick; cat /dev/draw/ctl; grep boot /dev/kmesg; grep -c 'panel: read back' /dev/kmesg; cat /dev/screen/ctl"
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
# the boot splash again (/dev/screen/ctl `splash`), the same picture as at
# the boot; a key on the panel's keyboard ends it (Backspace, which the
# shell does nothing with on an empty line; after a second, so the line
# that follows each command has come in first) and the console is drawn;
# shown again, the boot shell entering a level other than 5 ends it
sh 'echo splash > /dev/screen/ctl; echo b5-splash; cat /dev/screen/ctl'
frame b5-splash
sh 'sleep 1; echo key del > /dev/model/cardkb; sleep 0.5; echo b5-key; cat /dev/screen/ctl'
frame b5-key
sh 'echo splash > /dev/screen/ctl; init 3; sleep 0.5; echo b5-level; cat /dev/screen/ctl'
frame b5-level
# a boot shell that ends at once: init waits a second before the next one
# (the threads below the processes get the processor: init/main.ad).  The
# first exit is of a shell that has lived for seconds; the second shell is
# ended as soon as it is there, by a job the first one leaves behind: it
# looks (ps, every 20 ms of the guest's time) for init's shell that is not
# this one and kills it.  Until 2026-12-22 the second `exit` was typed by
# this driver when it saw the new shell's prompt: how soon was the host's
# business, and a host 3 s late at that point turned the check of the pause
# into an info line (not seen under load, but it depended on the host).
# Flick at level 5 when the boot shell ends (2026-12-23): System opened,
# then the exits below.  The next boot shell takes flick over (the same
# process, System still open); each new shell used to start a flick of its
# own beside the old one (w46: two flicks in every run, sharing the panel
# and the touch).
sh 'init 5; sleep 2'
sh 'echo tap 160 68 > /dev/model/touch; sleep 1; echo b5-first; svc status flick'
frame b5-system
sh 'echo b5-exit'
say 't = ps ; i = "" ; o = "" ; for l in t.lines { w = l.split() ; if len(w) == 10 and w[9] == "init" { i = w[0] } } ; for l in t.lines { w = l.split() ; if len(w) == 10 and w[1] == i and w[9] == "hamsh" { o = w[0] } }'; say $'\r'
say 'B5_I=$i B5_O=$o hamsh -c '"'"'import os ; i = os.getenv("B5_I") ; o = os.getenv("B5_O") ; p = "" ; n = 0 ; while p == "" and n < 500 { sleep 0.02 ; n += 1 ; t = ps ; for l in t.lines { w = l.split() ; if len(w) == 10 and w[1] == i and w[9] == "hamsh" and w[0] != o { p = w[0] } } } ; echo kill > /proc/$p/ctl'"'"' &; exit'; say $'\r'
wait_for "starting another" || bad "init did not start another shell after exit"
wait_for "starting another" 2 || bad "init did not start another shell after the second one was ended"
# (the second shell may have printed its first read before it was ended:
# since 2026-12-23 it takes flick over instead of starting one, and comes
# to its prompt sooner; the third's is the next one after init's line)
n5=$(grep -cF -- "ed-readline-first" $B/shell.out)
wait_for "ed-readline-first" $((n5 + 1)) || bad "no third boot shell"
sh 'sleep 2; echo b5-third; runlevel; svc status flick; ps; echo b5-third-end'
frame b5-again
# still taking touch: a swipe down from the top closes System
sh 'echo swipe 160 2 160 200 > /dev/model/touch; sleep 1'
frame b5-touch
# killed, flick is started again by the new shell (1 s later): one flick
# (the supervisor looks at its prompt, between command lines: polled from
# here until flick runs again, 10 s of tries at most)
sh 't = ps ; p = "" ; for l in t.lines { w = l.split() ; if len(w) == 10 and w[9] == "flick" { p = w[0] } } ; echo kill > /proc/$p/ctl'
for i in $(seq 40); do
    sh 'sleep 0.25; echo b5-poll; svc status flick'
    tail -n 8 $B/shell.out | tr -d '\r' | grep -q '^flick  state=running .* restarts=1 ' && break
done
sh 'echo b5-killed ; svc status flick ; ps ; echo b5-killed-end'
frame b5-restarted
sh 'init 3'
sh 'sleep 1'
