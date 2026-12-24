# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitrec.sh (sourced by tests/imxrt/kitsys.sh:
# sh, say, wait_for, bad come from it).
# take(name, path): the file out to the PC, its size on the console first
sh 'def take(name, path): { sz = len(open(path, "rb").read()) ; echo "kr-file $name $sz" ; cat $path > /dev/model/out }'
# until(text, on): /dev/audioctl says text (on 1) or does not (0), at most 30 s
sh 'def until(text, on): { for i in range(1500): { if (text in open("/dev/audioctl").read()) == (on == 1): { return 1 } ; sleep 0.02 } ; return 0 }'
sh 'def mic(what): { f = open("/dev/model/pcm", "w") ; f.write("mic " + what) ; f.close() }'
sh 'echo kr-idle; cat /dev/audioctl; cat /dev/model/pcm; grep Ext /proc/meminfo'
# a tone: 2 s, mono at 44100
sh 'mic("tone 1000"); rec -t 2 -o /sd/r1.wav; echo kr-r1 $status; cat /dev/audioctl; cat /dev/model/pcm; take("r1", "/sd/r1.wav")'
# play takes it: a second of it measured at the output's pin, at full volume
sh 'echo vol 100 > /dev/audioctl; play /sd/r1.wav &; until("state playing", 1); sleep 0.3; f = open("/dev/model/pcm", "w") ; f.write("measure 1") ; f.close() ; for i in range(1500): { if " left 0\n" in open("/dev/model/pcm").read(): { break } ; sleep 0.02 }; echo kr-play; cat /dev/model/pcm; until("streams 0\n", 1); rm /sd/r1.wav'
# another rate, both channels; a quarter of the level (the gain is a square law)
sh 'echo gain 20 > /dev/audioctl; rec -2 -r 16000 -t 1.5 -o /sd/r2.wav; echo kr-r2 $status; echo gain 40 > /dev/audioctl; take("r2", "/sd/r2.wav"); rm /sd/r2.wav'
sh 'echo gain 101 > /dev/audioctl; echo kr-gain; rec -t 0 -o /sd/x.wav; rec -r 7000 -o /sd/x.wav; ls /sd; echo kr-args'
# Ctrl-C (typed once the microphone runs; then the file is as it says).
# "Once it runs" is the guest's to say, not three seconds of the PC's: with the emulator stopped 120 ms
# in every 180 (KITSYS_LATENESS=60:120) rec had recorded 0.14 s by then, 0.02 s with 30:200, and the
# check wants a tone to look at.  A second shell waits for the recorder, lets it record 1.5 s of the
# guest's time and says so (kr-r3-go: the typed line has $x in its place); then the key.
m=$((m+1)); say $'hamsh -c \'x = "go" ; for i in range(1500): { if "readers 1" in open("/dev/audioctl").read(): { break } ; sleep 0.02 } ; sleep 1.5 ; echo kr-r3-$x\' &\r'; say $'rec -o /sd/r3.wav\r'; wait_for "kr-r3-go" || bad "the recorder was never seen running"; say $'\x03'; sleep 0.5; say "echo mark-$m-done"$'\r'; wait_for "mark-$m-done" 2 || bad "no prompt after Ctrl-C in rec"
sh 'echo kr-r3; until("readers 0", 1); cat /dev/audioctl; take("r3", "/sd/r3.wav"); rm /sd/r3.wav'
# a recorder killed: the microphone off at once, its ring given back; what it wrote plays
sh 'rec -q -o /sd/r4.wav &; until("readers 1", 1); sleep 1; echo kr-kill0; grep Ext /proc/meminfo; cat /dev/audioctl; for l in ps.lines { w = l.split() ; if len(w) == 10 and w[9] == "rec" { p = w[0] ; echo kill > /proc/$p/ctl } }'
sh 'until("readers 0", 1); echo kr-kill1; cat /dev/audioctl; cat /dev/model/pcm; grep Ext /proc/meminfo; take("r4", "/sd/r4.wav"); play /sd/r4.wav; echo kr-r4play $status; until("streams 0\n", 1); rm /sd/r4.wav'
# the card fills up: said, and the file is as long as its header says
sh 'rec -o /sd/r13.wav; echo kr-full $status; ls -l /sd/r13.wav; take("r13", "/sd/r13.wav"); rm /sd/r13.wav; until("readers 0", 1); echo kr-fullend; cat /dev/audioctl'
# two readers at two rates at once, and a third refused
sh 'rec -q -r 44100 -t 1.2 -o /sd/r5.wav &; rec -q -r 16000 -t 1.2 -o /sd/r6.wav &; until("readers 2", 1); echo kr-two; cat /dev/audioctl; rec -t 1 -o /sd/r7.wav; echo kr-third $status; wait; until("readers 0", 1); echo kr-twoend; cat /dev/audioctl; ls /sd; take("r5", "/sd/r5.wav"); take("r6", "/sd/r6.wav"); rm /sd/r5.wav /sd/r6.wav'
# a reader that does not read: lost frames counted, nothing hangs, then it reads on.
# While its ring is full every block of the microphone's (128 frames, 2.9 ms) is lost and counted, so
# "it loses no more once it reads on" cannot be had from two looks at a running microphone: a block
# that falls between the look and the first read is lost by right (until 2026-12-24 the check wanted
# the same count before and after, and failed when one fell there: 1 run in 5 for r2, every run with
# 20 ms put between the two).  So the microphone's clock is stopped (the model's `mic stall`) for the
# look, the reader takes 30 of its 40 reads from the full ring (30720 frames of room, 0.7 s), and
# only then the clock goes on: from there on nothing may be lost, however long anything takes.
sh 'echo kr-over0; cat /dev/model/pcm; f = open("/dev/audio", "rb") ; n = len(f.read(400)) ; until("overruns 1", 1) ; sleep 0.2; mic("stall"); echo kr-over $n; cat /dev/audioctl; cat /dev/model/pcm; n = 0 ; for i in range(30): { n = n + len(f.read(4096)) } ; mic("go"); for i in range(10): { n = n + len(f.read(4096)) } ; echo kr-over2 $n; cat /dev/audioctl; f.close() ; until("readers 0", 1); echo kr-over3; cat /dev/audioctl; cat /dev/model/pcm'
# music at 22050 Hz, and a recording begun under it: both at 44100 or more, the music goes on
sh 'play -q "/sd/music/A long tone.wav" &; until("state playing", 1); sleep 1; echo kr-mus0; cat /dev/audioctl; rec -t 1 -o /sd/r8.wav; echo kr-mus1; cat /dev/audioctl; cat /dev/model/audio; take("r8", "/sd/r8.wav"); rm /sd/r8.wav; until("streams 0\n", 1); echo kr-mus2; cat /dev/audioctl'
# a call's sound turned on and off under a recording (no modem here: tests/imxrt/kitcall.sh has one)
sh 'rec -q -r 48000 -t 2 -o /sd/r14.wav &; until("readers 1", 1); echo kr-call0; cat /dev/audioctl; echo call on > /dev/audioctl; sleep 0.5; echo kr-call1; cat /dev/audioctl; echo call off > /dev/audioctl; wait; until("readers 0", 1); echo kr-call2; cat /dev/audioctl; take("r14", "/sd/r14.wav"); rm /sd/r14.wav; until("state off", 1)'
# redirections and pipes: a reader without an open file, one whose pipe goes
sh 'head -c 4002 < /dev/audio | wc -c; until("readers 0", 1); echo kr-redir; cat /dev/audioctl; cat /dev/audio | head -c 30000 | wc -c; until("readers 0", 1); echo kr-pipe; cat /dev/audioctl'
# nothing wired; and an interface whose clock stands still
sh 'mic("none"); rec -t 1 -o /sd/r9.wav; echo kr-none $status; take("r9", "/sd/r9.wav"); rm /sd/r9.wav; mic("silence"); rec -t 1 -o /sd/r10.wav; echo kr-quiet $status; rm /sd/r10.wav'
sh 'mic("stall"); rec -t 1 -o /sd/r11.wav; echo kr-stall $status; mic("go"); ls /sd; cat /dev/audioctl; mic("tone 1000"); rec -t 0.5 -o /sd/r12.wav; echo kr-after $status; rm /sd/r12.wav'
# the card slow while the file is made (four write commands: the old
# recording of that name freed, the entry, the FAT).  1.6 s: more than the
# driver's own ring holds, less than the one rec asks for: nothing is
# lost.  Then 8 s, more than rec's ring: the ring overruns, and the
# recording must be whole all the same, from after the hole
sh 'def card(what): { f = open("/dev/model/card", "w") ; f.write(what) ; f.close() }'
sh 'mic("tone 1000"); rec -q -t 0.5 -o /sd/r15.wav; echo kr-slow0; cat /dev/audioctl; card("slow 4 400"); rec -t 1 -o /sd/r15.wav; echo kr-slow $status; cat /dev/audioctl; cat /dev/model/card; take("r15", "/sd/r15.wav")'
sh 'card("slow 4 2000"); rec -t 1 -o /sd/r15.wav; echo kr-slower $status; cat /dev/audioctl; cat /dev/model/card; take("r16", "/sd/r15.wav"); rm /sd/r15.wav'
# the cost of the interrupt's work: one reader at 44100, then at 16000
for r in 44100 16000; do sh "echo rate $r > /dev/audioctl; cat /dev/audio > /dev/null &; until(\"readers 1\", 1); echo benchin 2 > /dev/model/pcm; echo kr-bench-$r; cat /dev/model/pcm; for l in ps.lines { w = l.split() ; if len(w) == 10 and w[9] == \"cat\" { p = w[0] ; echo kill > /proc/\$p/ctl } } ; until(\"readers 0\", 1)"; done
sh 'echo kr-end; cat /dev/audioctl; cat /dev/model/pcm; grep Ext /proc/meminfo'
