# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitcall.sh (sourced by tests/imxrt/kitsys.sh:
# sh, bad come from it): phoned started by the boot shell (the card has
# etc/phone.conf), the emulated EG25-G on /dev/eia2 and on the SAI2 model.
modem() { echo "$*" > $B/modem.ctl; }
mlog() { local i=0; while ! grep -q -- "$1" $B/modem.log 2>/dev/null; do i=$((i+1)); [ $i -gt 300 ] && { bad "the modem never logged /$1/"; return 1; }; sleep 0.1; done; }
kc_q=0
# /phone/status (or /phone/call) has the line $2 (asked until it does, 60 s)
fileis() { local i=0; while :; do kc_q=$((kc_q+1)); sh "echo fq-$kc_q; cat /phone/$1"; sed 's/\r//g' $B/shell.out | awk -v m="fq-$kc_q" '$0 == m { on = 1; next } on && /^mark-/ { exit } on' | grep -q "^$2\$" && return 0; i=$((i+1)); [ $i -gt 120 ] && { bad "/phone/$1 never said $2"; return 1; }; sleep 0.3; done; }

# What sounds is waited for by the sound's own clock, which a busy PC makes
# late against the system's (kitsys/pcmkit.ad, One clock): measured(S), S
# seconds measured to their end; quiet(), until no file plays.
sh 'def measured(s): { f = open("/dev/model/pcm", "w") ; f.write("measure " + str(s)) ; f.close() ; for i in range(3000): { if " left 0\n" in open("/dev/model/pcm").read(): { break } ; sleep 0.02 } }'
sh 'def quiet(): { for i in range(1500): { if "streams 0\n" in open("/dev/audioctl").read(): { break } ; sleep 0.02 } }'
# take(name, path): a recording out to the PC (/dev/model/out), its size on
# the console first, and off the card (which holds one at a time)
sh 'def take(name, path): { sz = len(open(path, "rb").read()) ; echo "kc-file $name $sz" ; cat $path > /dev/model/out ; rm $path }'
sh 'mkdir /phone; mount /srv/phone /phone'
fileis status 'volte yes'
# phoned has written AT+QDAI (in force at the module's next start); restarted, it is
fileis status 'pcm 3,0,0,4,0,0,1,1 next 1,0,0,4,0,0,1,1'
sh 'echo kc-status-1; cat /phone/status'
mlog 'qdai 1,0,0,4,0,0,1,1'
sh 'phone restart'
mlog 'restart'
fileis status 'pcm 1,0,0,4,0,0,1,1'
sh 'echo kc-status-2; cat /phone/status; echo kc-ctl-0; cat /dev/audioctl'
# music alone first: its level, for the ducking below (8 s of 330 Hz)
sh 'play -q "/sd/music/A long tone.wav" &; sleep 1; measured(1); echo kc-music; cat /dev/model/pcm'
sh 'quiet()'
# the modem's clock 150 ppm fast; it sends 500 Hz, the microphone hears 1000 Hz
sh 'echo ppm fast 150 > /dev/model/pcm; echo down tone 500 > /dev/model/pcm; echo mic tone 1000 > /dev/model/pcm'
sh 'phone dial +15551234567'
modem remote answer
fileis call 'state active'
mlog 'pcm clock 1'
sh 'measured(10); echo kc-call0; grep "^call " /dev/audioctl; measured(5); echo kc-call; cat /dev/model/pcm; cat /dev/audioctl'
# `phone mute on`: silence to the modem (the audio driver's, and AT+CMUT)
# ... while a recorder on the same microphone hears it on (rec, 1.5 s)
sh 'phone mute on; sleep 0.3; rec -q -t 1.5 -o /sd/c1.wav &; measured(1); echo kc-mute; cat /dev/model/pcm; cat /dev/audioctl; phone mute off; wait; take("c1", "/sd/c1.wav")'
# a recording in the call, the call measured under it; then no microphone wired
sh 'rec -t 1.5 -o /sd/c2.wav &; measured(1); echo kc-rec; cat /dev/model/pcm; cat /dev/audioctl; wait; echo kc-recend; cat /dev/audioctl; take("c2", "/sd/c2.wav")'
sh 'echo mic none > /dev/model/pcm; sleep 0.5; measured(1); echo kc-nomic; cat /dev/model/pcm; cat /dev/audioctl; echo mic tone 1000 > /dev/model/pcm'
# music under the call: turned down (the call silent meanwhile)
sh 'echo down silence > /dev/model/pcm; play -q "/sd/music/A long tone.wav" &; sleep 1; measured(1); echo kc-duck; cat /dev/model/pcm; cat /dev/audioctl'
sh 'quiet()'
# the latency each way: a marker after silence
sh 'echo down silence > /dev/model/pcm; echo mic silence > /dev/model/pcm; sleep 0.5; echo down mark > /dev/model/pcm; echo mic mark > /dev/model/pcm; sleep 1; echo kc-lat; cat /dev/model/pcm'
# phoned killed in the call: its definition's release turns the sound off;
# started again by the boot shell, it finds the call and turns it on
# (the boot shell gives it back as it reaps phoned, at its prompt: polled)
sh 'echo kc-kill; t = ps ; p = "" ; for l in t.lines { w = l.split() ; if len(w) == 10 and w[9] == "phoned" and w[4] == "proc" { p = w[0] } } ; echo kill > /proc/$p/ctl'
for i in $(seq 40); do sh 'sleep 0.1; echo kc-poll; grep "^call " /dev/audioctl'; tail -n 8 $B/shell.out | tr -d '\r' | grep -q '^call off ' && break; done
sh 'echo kc-released; grep "^call " /dev/audioctl'
for i in $(seq 40); do sh 'sleep 0.25; echo kc-poll; grep "^call " /dev/audioctl'; tail -n 8 $B/shell.out | tr -d '\r' | grep -q '^call on ' && break; done
sh 'echo kc-again; svc status phoned; grep "^call " /dev/audioctl'
sh 'unmount /phone; mount /srv/phone /phone'      # (the new phoned's server)
sh 'phone hangup'
fileis call 'state idle'
mlog 'pcm clock 0'
sh 'sleep 0.5; echo kc-end; cat /dev/model/pcm; grep "^call " /dev/audioctl; echo kc-free; cat /proc/meminfo'
# what a second of a call costs call.ad
sh 'echo bench 2 > /dev/model/pcm; echo kc-bench; cat /dev/model/pcm'
