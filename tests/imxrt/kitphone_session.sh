# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitphone.sh (sourced by tests/imxrt/kitsys.sh:
# sh, frame, touch_, bad come from it): the Teensy's image with flick and
# phoned, the emulated modem (tests/phone/modem.py) on its fourth UART,
# driven through the touch model.  tests/imxrt/kitphone_check.py looks at
# the frames, the transcript and the modem's log.
#
# Where things are (portrait; docs/flick-micro.md, section 6e): the Phone
# tile (266, 276), Messages (54, 380); in Phone the tabs Keypad (84, 65) and
# Recent (236, 65), key k of the keypad at x 64 + 96 (k % 3), y 173 + 58
# (k / 3), below it + (64, 420), the green button (160, 420), backspace
# (256, 420); in a call Mute (64, 216), Keys (160, 216), Speaker (256, 216)
# and the red button (160, 420); a call that comes in: Decline (88, 402),
# Answer (232, 402); in Messages New (272, 43), row i at y 92 + 50 i, in a
# conversation back (26, 41), Send (285, 262 with the keyboard up).
# The full swipe up that goes home is 418 pixels in 240 ms here (it was 278 in 160 ms).  flick wants 200
# pixels travelled at the lift, and the lift is where the touch panel's 20 ms poll last saw the finger: of
# the short, fast swipe only the last 45 ms were far enough, and when the emulator served a poll or two
# late (a busy PC: the guest idles on the host's clock while the shell sleeps) the swipe was seen as a
# short one, flick stayed in the Phone app, and what followed tapped into it: seen twice on 2026-12-15, in
# a run beside five other jobs and in a gate (the tap meant for the Clock's tile chose "Recent").  Now
# the finger is past 200 pixels for the swipe's last 125 ms.
modem() { echo "$*" > $B/modem.ctl; }
# the modem's log has a line that matches $1 (waited for, 30 s)
mlog() { local i=0; while ! grep -q -- "$1" $B/modem.log 2>/dev/null; do i=$((i+1)); [ $i -gt 300 ] && { bad "the modem never logged /$1/"; return 1; }; sleep 0.1; done; }
# /phone/call says $1 (asked of the shell until it does, 30 s)
# (the marks are numbered across the session, kp_q: until 2026-12-16 they
# began at 0 in every call, and the answer read back was the first call's,
# so a later call passed on an old answer: the modem "ready" before it had
# restarted, seen under load)
kp_q=0
callis() { local i=0; while :; do kp_q=$((kp_q+1)); sh "echo cs-$1-$kp_q; cat /phone/call"; sed 's/\r//g' $B/shell.out | awk -v m="cs-$1-$kp_q" '$0 == m { on = 1; next } on && /^mark-/ { exit } on' | grep -q "^state $1\$" && return 0; i=$((i+1)); [ $i -gt 60 ] && { bad "/phone/call never said $1"; return 1; }; sleep 0.3; done; }
pkey() { local k; case $1 in '*') k=9 ;; 0) k=10 ;; '#') k=11 ;; *) k=$(($1 - 1)) ;; esac; touch_ tap $((64 + (k % 3) * 96)) $((173 + (k / 3) * 58)); }
# the on-screen keyboard's letters and blanks (its rows at y 341 379 417, the space bar at 455)
L0='qwertyuiopasdfghjklzxcvbnm'
ktype() {
    local t="$1" i c pre s
    for ((i = 0; i < ${#t}; i++)); do
        c="${t:i:1}"
        if [ "$c" = ' ' ]; then touch_ tap 134 455; continue; fi
        pre="${L0%%"$c"*}"; s=${#pre}
        if [ $s -lt 10 ]; then touch_ tap $((s * 32 + 16)) 341
        elif [ $s -lt 19 ]; then touch_ tap $((32 + (s - 10) * 32)) 379
        else touch_ tap $((64 + (s - 19) * 32)) 417; fi
    done
}

# the n-th line of the modem's log that matches $1 (waited for, 60 s)
mlogn() { local i=0; while [ "$(grep -c -- "$1" $B/modem.log 2>/dev/null)" -lt "$2" ]; do i=$((i+1)); [ $i -gt 600 ] && { bad "the modem never logged /$1/ $2 times"; return 1; }; sleep 0.1; done; }
# /phone/status has the line $1 (asked of the shell until it does, 60 s)
statis() { local i=0; while :; do kp_q=$((kp_q+1)); sh "echo ss-$kp_q; cat /phone/status"; sed 's/\r//g' $B/shell.out | awk -v m="ss-$kp_q" '$0 == m { on = 1; next } on && /^mark-/ { exit } on' | grep -q "^$1\$" && return 0; i=$((i+1)); [ $i -gt 120 ] && { bad "/phone/status never said $1"; return 1; }; sleep 0.3; done; }

# the modem is set up and registered, and stays so for 3 s (a module that
# restarted is set up twice: once more after its SMS DONE)
settled() { statis 'reg home'; sleep 3; statis 'reg home'; statis 'modem ready'; }

# phoned was started by the boot shell: the card has etc/phone.conf (kitsys.sh)
sh 'mkdir /phone; mount /srv/phone /phone; echo kp-svc; svc status phoned'
statis 'volte yes'
sh 'echo kp-status; cat /phone/status'
sh 'flick -d 0 -o 0 &'
sh 'sleep 2'
frame kp-home
# ---- the Phone app: a number dialled on the keypad
touch_ tap 266 276
sh 'sleep 1.5'
frame kp-phone
for d in 5 5 5 0 1 2 3; do pkey $d; done
frame kp-number
touch_ tap 256 420                      # backspace
pkey 9
frame kp-number2
touch_ tap 160 420                      # the green button
mlog '^dial 5550129$'
callis dialing
frame kp-dialing
modem remote alerting
callis alerting
sh 'sleep 1'
frame kp-alerting
modem remote answer
callis active
sh 'sleep 1'
frame kp-active
touch_ tap 64 216                       # Mute
mlog '^mute 1$'
touch_ tap 256 216                      # Speaker
sh 'sleep 1; echo kp-call; cat /phone/call'
frame kp-muted
touch_ tap 160 216                      # Keys
frame kp-keys
pkey 5
pkey '#'
mlog '^dtmf #$'
touch_ tap 64 420                       # Hide keys
sh 'sleep 2'
touch_ tap 160 420                      # the red button
mlog '^hangup$'
callis idle
sh 'sleep 1'
frame kp-ended
touch_ tap 292 65                       # the settings: no /sd/ringtones on this card
sh 'sleep 1'
frame kp-tone-empty
touch_ tap 26 41                        # back
touch_ tap 236 65                       # Recent
sh 'sleep 1'
frame kp-recent
touch_ tap 160 115                      # the call: its number on the keypad
frame kp-redial
# ---- a call comes in while another app is on the screen
touch_ swipe 160 478 160 60 8 30        # home
touch_ tap 266 68                       # Clock
sh 'sleep 1'
sh 'echo capture on > /dev/model/audio'
modem ring +15557654321
callis ringing
sh 'sleep 2.5; echo kp-ringctl; cat /dev/audioctl'
frame kp-ring
touch_ swipe 160 478 160 60 8 30        # no gesture leaves it
touch_ tap 160 240                      # nor a tap beside the buttons
frame kp-ring2
touch_ tap 232 402                      # Answer
mlog '^answer$'
callis active
sh 'sleep 1.5; echo capture off > /dev/model/audio'
frame kp-answered
modem remote hangup
callis idle
sh 'sleep 1'
frame kp-hungup
modem ring +15550003333
callis ringing
sh 'sleep 1'
touch_ tap 88 402                       # Decline
callis idle
sh 'sleep 1; echo kp-log; cat /phone/log'
frame kp-declined
# ---- a message arrives: a notification with the chime, and Messages
touch_ swipe 160 478 160 60 8 30        # home
modem 'sms +15551112222 Hello from the network'
sh 'sleep 4; echo kp-smslog; cat /phone/sms/log'
frame kp-bell
touch_ swipe 2 240 200 240 8 20         # the notifications
frame kp-notif
touch_ swipe 318 240 120 240 8 20       # back
touch_ tap 54 380                       # Messages
sh 'sleep 1.5'
frame kp-msgs
touch_ tap 160 92                       # the conversation
sh 'sleep 1.5; echo kp-seen; cat /phone/sms/log'
frame kp-thread
ktype 'on my way'
frame kp-typed
touch_ tap 285 262                      # Send
mlog '^sent +15551112222 on my way$'
sh 'sleep 2.5; echo kp-sent; cat /phone/sms/log'
frame kp-sent
touch_ tap 26 41                        # back to the conversations
sh 'sleep 1'
frame kp-msgs2
touch_ tap 272 43                       # New
sh 'sleep 1'
frame kp-new
# ---- contacts: a name for the conversation's number (Messages has the keyboard)
touch_ tap 26 41                        # back to the conversations
touch_ tap 160 92                       # the conversation
sh 'sleep 1'
touch_ tap 250 41                       # the pencil: its name
ktype 'ada'
frame kp-naming
touch_ tap 285 262                      # done (Send's place)
sh 'sleep 1; echo kp-contacts; cat /home/phone/contacts'
frame kp-named
# ---- a longer text: what it takes
ktype 'the quick brown fox jumps over the lazy dog and runs on and on'
frame kp-long
touch_ tap 285 262                      # Send
mlog '^sent +15551112222 the quick brown fox'
# ---- UTF-8: accents drawn, a box for what the font has not
modem 'sms +15551112222 caf\u00e9 d\u00e9j\u00e0 vu \U0001F600 ok'
sh 'sleep 5'
frame kp-utf8
# ---- a conversation longer than the screen follows the finger (2026-12-24;
# until then a flick moved it three messages when the finger lifted): 30
# pixels down with the finger still on it, let go at rest 66 pixels down
# (three messages older), then flung: it runs on to the oldest message
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do modem "sms +15551112222 number $i"; sleep 0.4; done
sh 'sleep 8; echo kp-count; grep -c . /phone/sms/log'
frame kp-many
sh 'echo down 160 100 > /dev/model/touch; sleep 0.2; echo move 160 118 > /dev/model/touch; sleep 0.2; echo move 160 130 > /dev/model/touch; sleep 0.4'
frame kp-drag
sh 'echo move 160 166 > /dev/model/touch; sleep 0.4; echo up > /dev/model/touch; sleep 0.5'
frame kp-older
touch_ swipe 318 240 120 240 8 20       # the open apps and back: the conversation stays where it was
sh 'sleep 1'
touch_ tap 160 240                      # its card
sh 'sleep 1'
frame kp-older-back
touch_ swipe 160 100 160 220 6 20
sh 'sleep 1.5'
frame kp-flung
# ---- more conversations than the screen has rows: the list follows the finger to its end
touch_ tap 26 41
for i in 1 2 3 4 5 6 7 8 9; do modem "sms +1555000010$i hello $i"; sleep 0.4; done
sh 'sleep 8'
frame kp-list
touch_ swipe 160 400 160 150 6 20
sh 'sleep 1'
frame kp-list2
# ---- the tiles' counts: messages not read, calls missed; the caller's name
touch_ swipe 160 478 160 60 8 30        # home
sh 'sleep 1.5; echo kp-unread; grep unread /phone/status'
frame kp-badge
modem ring +15551112222
callis ringing
sh 'sleep 1.5'
frame kp-ring-name
modem remote hangup
callis idle
sh 'sleep 2'
frame kp-badge2
touch_ tap 266 276                      # Phone
touch_ tap 236 65                       # Recent: the missed calls are seen
sh 'sleep 1.5; echo kp-seen2; grep missed /phone/status; cat /phone/log; echo kp-seen2-end'
frame kp-recent2
# ---- a call behind another screen: the bar says so, and a tap on it returns
touch_ tap 84 65                        # Keypad
for d in 1 2 3 4 5 6 7 8; do touch_ tap 256 420; done   # (what was typed before: off)
for d in 5 5 5 0 1 7 7; do pkey $d; done
touch_ tap 160 420
callis dialing
modem remote answer
callis active
touch_ swipe 160 478 160 60 8 30        # home
sh 'sleep 1.5'
frame kp-bar
touch_ tap 160 8                        # the bar
sh 'sleep 1'
frame kp-bar2
# ---- a second call while one is up: it waits; Decline sends it away
modem ring +15558887777
sh 'sleep 3'
frame kp-waiting
touch_ tap 88 402                       # Decline
mlog '^chld 0$'
sh 'sleep 2; echo kp-waitlog; cat /phone/log; echo kp-waitlog-end'
frame kp-waiting2
touch_ tap 160 420                      # the red button
callis idle
# ---- airplane mode, from the Phone app
sh 'sleep 1'
touch_ tap 218 34
mlog '^cmd AT+CFUN=4$'
sh 'sleep 2; echo kp-air; grep -e airplane -e reg /phone/status'
frame kp-air
touch_ tap 218 34
settled
# ---- the line: the Teensy's LPUART driver on the model (drivers/tty/lpuart_eia.ad)
sh 'echo kp-line; cat /dev/eia2ctl; cat /dev/model/eia'
# the ring line (the model's `ri on` is the pin's falling edge: the board's interrupt)
sh 'echo ri on > /dev/model/eia; echo kp-ring; cat /dev/eia2ctl; echo ri off > /dev/model/eia; echo ri on > /dev/model/eia; echo ri off > /dev/model/eia; cat /dev/eia2ctl'
sh 'echo reset > /dev/eia2ctl'          # the modem's reset line, pulsed: it restarts, phoned sets it up again
mlog '^line reset$'
settled
sh 'echo kp-reset; cat /phone/status; cat /dev/model/eia; cat /dev/eia2ctl'
sh 'echo flow on > /dev/eia2ctl; echo kp-flow; cat /dev/eia2ctl; phone at AT+CSQ; echo flow off > /dev/eia2ctl'
# ---- the modem stops answering: phoned pulses its reset line
modem hang
sh 'phone at AT'
mlogn '^line reset$' 2
settled
sh 'echo kp-hang; cat /phone/status; cat /dev/model/eia'
# ---- power off: the module powers down, then its supply goes; and on again
sh 'phone power off'
mlog '^poweroff$'
mlog '^line power 0$'
sh 'echo kp-off; cat /phone/status; cat /dev/model/eia'
sh 'phone power on'
mlog '^line power 1$'
settled
sh 'echo kp-on; cat /phone/status; cat /dev/model/eia'
# ---- phoned dies: the boot shell starts it again, and flick finds it again
kpid="$(sed 's/\r//g' $B/shell.out | sed -n 's/^phoned  state=running .* pid=\([0-9]*\) .*/\1/p' | tail -1)"
sh "kill ${kpid:-0}"
sleep 6                                 # (the PC's time: the boot shell looks after its services while it waits at its prompt)
sh 'echo kp-again0; svc status phoned'
sleep 6
sh 'echo kp-again; svc status phoned'
sh 'mount /srv/phone /phone; cat /phone/status'
settled
touch_ swipe 160 478 160 60 8 30        # home
touch_ tap 266 276                      # Phone
sh 'sleep 3'
frame kp-again
modem ring +15550009999
callis ringing
sh 'sleep 1'
frame kp-ring3
touch_ tap 88 402                       # Decline
callis idle
# ---- the status bar's signal mark and battery, on every screen (flick reads
# /phone/status every 5 s): four bars and the modem's 87 %; a weaker signal
# (the modem reports it by itself); no service
touch_ swipe 160 478 160 60 8 30        # home
sh 'sleep 6'
frame kp-bar-sig4
modem signal 8
statis 'signal 1 .*'
sh 'sleep 6'
frame kp-bar-sig1
modem reg 2
statis 'reg searching'
sh 'sleep 6'
frame kp-bar-nosvc
modem reg 1
modem signal 20
settled
# ---- what it costs
sh 'echo kp-blocks; cat /proc/blocks; echo kp-ps; ps; echo kp-mem; cat /proc/meminfo'
sh 'echo kp-end'
