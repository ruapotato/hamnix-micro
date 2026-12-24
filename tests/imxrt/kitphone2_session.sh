# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitphone2.sh (sourced by tests/imxrt/kitsys.sh:
# sh, frame, touch_, key, typ, bad come from it): flick and phoned on the
# Teensy's image, the emulated modem on its fourth UART, driven as an
# impatient user would.  tests/imxrt/kitphone2_check.py looks at the frames
# and the transcript.  Where things are on the screen: the head of
# tests/imxrt/kitphone_session.sh.
modem() { echo "$*" > $B/modem.ctl; }
mlog() { local i=0; while ! grep -q -- "$1" $B/modem.log 2>/dev/null; do i=$((i+1)); [ $i -gt 300 ] && { bad "the modem never logged /$1/"; return 1; }; sleep 0.1; done; }
kp_q=0
callis() { local i=0; while :; do kp_q=$((kp_q+1)); sh "echo cs-$1-$kp_q; cat /phone/call"; sed 's/\r//g' $B/shell.out | awk -v m="cs-$1-$kp_q" '$0 == m { on = 1; next } on && /^mark-/ { exit } on' | grep -q "^state $1\$" && { settle_ $1; return 0; }; i=$((i+1)); [ $i -gt 60 ] && { bad "/phone/call never said $1"; return 1; }; sleep 0.3; done; }
# (flick reads /phone/call five times a second: when phoned says a call is
# over, the call's screen can be up for 0.2 s more, and a tap sent at once
# is that screen's: it silenced a ring that had ended, and the tap after it
# landed on the home screen: seen under KITSYS_LATENESS, the Clock opened
# where Phone's Recent was meant)
settle_() { [ "$1" = idle ] && sh 'sleep 0.6'; return 0; }
statis() { local i=0; while :; do kp_q=$((kp_q+1)); sh "echo ss-$kp_q; cat /phone/status"; sed 's/\r//g' $B/shell.out | awk -v m="ss-$kp_q" '$0 == m { on = 1; next } on && /^mark-/ { exit } on' | grep -q "^$1\$" && return 0; i=$((i+1)); [ $i -gt 120 ] && { bad "/phone/status never said $1"; return 1; }; sleep 0.3; done; }
njobs() { grep -ao '\[[0-9]*\] [0-9]*' $B/shell.out | wc -l; }
bg() { local c0 i=0; c0=$(njobs); sh "$1"; while [ "$(njobs)" -le "$c0" ] && [ $i -lt 300 ]; do sleep 0.1; i=$((i+1)); done; BGPID=$(grep -ao '\[[0-9]*\] [0-9]*' $B/shell.out | tail -1 | cut -d' ' -f2); }
home() { touch_ swipe 160 478 160 60 8 30; }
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
# the sound captured since `capture on`, as a part: the model's counters
# (its rate, the frames captured so far) for kitphone2_check.py
seg() { sh "echo capture off > /dev/model/audio; echo seg-$1; cat /dev/model/audio; echo seg-$1-end"; }

sh 'mkdir /phone; mount /srv/phone /phone'
statis 'volte yes'
bg 'flick -d 0 -o 0 &'; flickpid=$BGPID
sh 'sleep 2'
# ---- Ctrl-C (Fn+C) in the terminal interrupts what its shell runs; a
# terminal closed over a running program ends the program too
touch_ tap 54 62                        # Terminal
sh 'sleep 1'
typ 'sleep 300\r'
sh 'sleep 1'
key fn-c
sh 'sleep 1'
typ 'echo t-$status > /tmp/ti\r'
sh 'sleep 1; echo p2-intr; cat /tmp/ti; echo p2-intr-end'
# ... and a loop of the shell's own language, with no program running
typ 'while True: { x = 1 }\r'
sh 'sleep 1; echo p2-looping; ps; echo p2-looping-end'
key fn-c
sh 'sleep 1'
typ 'echo l-ok > /tmp/tl\r'
sh 'sleep 1; echo p2-loop; cat /tmp/tl; echo p2-loop-end'
# ---- Ctrl-C at the serial console does not reach what flick's terminal runs
typ 'sleep 303\r'
sh 'sleep 1'
say $'\x03'; sleep 0.5
sh 'sleep 0.5; echo p2-fg; ps; echo p2-fg-end'
key fn-c
sh 'sleep 1'
# ---- a terminal closed over a running program ends the program too
typ 'sleep 301\r'
sh 'sleep 1; echo p2-running; ps; echo p2-running-end'
touch_ swipe 160 2 160 200 8 30         # the terminal closed
sh 'sleep 1; echo p2-closed; ps; echo p2-closed-end'
# ---- a call comes in under a finger that is already down, where Answer
# will be: its lift is not the call's screen's
sh 'echo down 232 402 > /dev/model/touch; sleep 0.3'
modem ring +15557654321
callis ringing
sh 'sleep 0.5; echo up > /dev/model/touch; sleep 1; echo p2-held; cat /phone/call; echo p2-held-end'
frame p2-held
# ... and the caller gives up while a finger is down on the call's screen
# (over the Calculator's tile): the finger moves and lifts, and presses nothing
sh 'echo down 54 164 > /dev/model/touch; sleep 0.3'
modem remote hangup
callis idle
sh 'sleep 1; echo move 56 168 > /dev/model/touch; sleep 0.2; echo up > /dev/model/touch; sleep 0.5'
frame p2-gone
touch_ tap 160 62                       # the next touch counts: System
sh 'sleep 1'
frame p2-next
home
# ---- fast double taps: a tile twice within a tenth of a second opens its
# app once (the second tap lands in the app)
sh 'echo tap 266 62 > /dev/model/touch; sleep 0.05; echo tap 266 62 > /dev/model/touch; sleep 1; echo p2-dbl-tile; ps; echo p2-dbl-tile-end'
frame p2-dbl-tile
home
sh 'echo tap 54 62 > /dev/model/touch; sleep 0.05; echo tap 54 62 > /dev/model/touch; sleep 1.5; echo p2-dbl-term; ps; echo p2-dbl-term-end'
frame p2-dbl-term
touch_ swipe 160 2 160 200 8 30         # that terminal closed
home
# ---- a message arrives while its conversation is on the screen: it is read
modem 'sms +15551112222 Hello one'
sh 'sleep 4'
touch_ tap 54 368                       # Messages
sh 'sleep 1'
touch_ tap 160 92                       # the conversation
sh 'sleep 1.5'
modem 'sms +15551112222 Hello two'
sh 'sleep 5; echo p2-shown; grep unread /phone/status; cat /phone/sms/log; echo p2-shown-end'
frame p2-shown
touch_ tap 26 41                        # back to the conversations
sh 'sleep 1'
frame p2-shown-list
home
# ---- the recent calls follow the finger (docs/flick-micro.md 1a): nine
# more calls missed; the list 30 pixels up with the finger on it, let go at
# rest a row up, flung to its end, the last row tapped
for i in 1 2 3 4 5 6 7 8 9; do modem ring +1555000020$i; callis ringing; modem remote hangup; callis idle; done
touch_ tap 266 266                      # Phone
touch_ tap 236 65                       # Recent
sh 'sleep 1'
frame p2-recent
sh 'echo down 160 300 > /dev/model/touch; sleep 0.3'
frame p2-recent-press
sh 'echo move 160 280 > /dev/model/touch; sleep 0.2; echo move 160 270 > /dev/model/touch; sleep 0.4'
frame p2-recent-drag
sh 'echo move 160 248 > /dev/model/touch; sleep 0.4; echo up > /dev/model/touch; sleep 0.5'
frame p2-recent-moved
touch_ swipe 160 380 160 200 6 20
sh 'sleep 1.5'
frame p2-recent-end
touch_ tap 160 420                      # the last row, the oldest call: its number on the keypad
sh 'sleep 0.5'
frame p2-recent-tap
# ---- the green button tapped twice fast: the call is dialled, and the second
# tap, which lands where the call's red button has appeared, does not end it
sh 'echo tap 160 420 > /dev/model/touch; sleep 0.1; echo tap 160 420 > /dev/model/touch; sleep 1.5; echo p2-dbl-call; cat /phone/call; echo p2-dbl-call-end'
frame p2-dbl-call
sh 'sleep 1'
touch_ tap 160 420                      # the red button, in its own time: it ends
callis idle
touch_ tap 236 65                       # Recent: that call first; its number on the keypad again
touch_ tap 160 115
home
# ---- Contacts, a list of its own (docs/phone.md 6a): three contacts in the
# file, shown by name; one added (the form, typed on the CardKB), its name
# and then its number changed, written to from it, called from it, deleted;
# and the Phone app's "Name" beside a typed number leads to the form
frame p2-home
touch_ tap 160 368                      # Contacts, before there is a contacts file
sh 'sleep 1'
frame p2-contacts-empty
home
sh 'mkdir /home/phone; f = open("/home/phone/contacts", "w") ; f.write("+15550000209 Zed Zulu\n5550100 The office\n+15551112222 ada\n") ; f.close()'
touch_ tap 160 368                      # Contacts
sh 'sleep 1'
frame p2-contacts
touch_ tap 272 43                       # New
sh 'sleep 1'
frame p2-contact-new
typ 'Bob\r'
typ '5550142\r'
sh 'sleep 1; echo p2-cfile1; cat /home/phone/contacts; echo p2-cfile1-end'
frame p2-contact
touch_ tap 95 330                       # Edit: the name longer
typ 'by\r\r'
touch_ tap 95 330                       # Edit: the number's last digit another
key enter
key del
typ '3\r'
sh 'sleep 1; echo p2-cfile2; cat /home/phone/contacts; echo p2-cfile2-end'
frame p2-contact2
touch_ tap 224 206                      # Message: its conversation in Messages
sh 'sleep 1'
frame p2-contact-msg
home
touch_ tap 160 368                      # Contacts again: the contact's page
touch_ tap 96 206                       # Call
mlog '^dial 5550143$'
callis dialing
sh 'sleep 1'
frame p2-contact-call
touch_ tap 160 420                      # the red button
callis idle
home
touch_ tap 160 368                      # Contacts
sh 'echo tap 225 330 > /dev/model/touch; sleep 0.1; echo tap 225 330 > /dev/model/touch; sleep 1; echo p2-cfile-dbl; cat /home/phone/contacts; echo p2-cfile-dbl-end'
frame p2-contact-del                    # Delete tapped twice fast: it asks, and has not deleted
touch_ tap 225 330                      # ... really
sh 'sleep 1; echo p2-cfile3; cat /home/phone/contacts; echo p2-cfile3-end'
frame p2-contacts2
home
touch_ tap 266 266                      # Phone: the number a tap on Recent left on the keypad
touch_ tap 285 130                      # Name
sh 'sleep 1'
frame p2-contact-name
typ 'Eve\r\r'
sh 'sleep 1; echo p2-cfile4; cat /home/phone/contacts; echo p2-cfile4-end'
frame p2-contact-named
home
# ---- a draft is kept when Messages is left (docs/phone.md 6): "see you"
# typed in a conversation, the app left: the file has it, the list says
# "Draft:", the conversation has it again; sent, it is out of the file.
# Then "later" is left there: flick is killed below and started again
touch_ tap 54 368                       # Messages: the conversation Contacts opened
touch_ tap 26 41                        # back: the conversations
touch_ tap 160 92                       # the one with messages (ada)
sh 'sleep 1'
ktype 'see you'
frame p2-draft
home
sh 'sleep 0.5; echo p2-dfile1; cat /home/phone/drafts; echo p2-dfile1-end'
touch_ tap 54 368                       # Messages again
touch_ tap 26 41                        # back
sh 'sleep 1'
frame p2-draft-list
touch_ tap 160 92
sh 'sleep 1'
frame p2-draft-back
touch_ tap 285 262                      # Send
mlog '^sent +15551112222 see you$'
sh 'sleep 2; echo p2-dfile2; cat /home/phone/drafts; echo p2-dfile2-end'
ktype 'later'
home
sh 'sleep 0.5; echo p2-dfile3; cat /home/phone/drafts; echo p2-dfile3-end'
# ---- the ring is silenced by a touch beside the buttons, or by a key,
# without declining: its notes in what the sound output sent, then none
# while the call rings on
sh 'echo capture on > /dev/model/audio'
modem ring +15550007001
callis ringing
sh 'sleep 2.5'
seg ring-notes
frame p2-ring
touch_ tap 160 240                      # beside the buttons
sh 'sleep 1; echo capture on > /dev/model/audio; sleep 4.5'
seg ring-hushed
callis ringing
frame p2-silenced
touch_ tap 88 402                       # Decline
callis idle
modem ring +15550007002
callis ringing
sh 'sleep 1'                            # (flick reads /phone/call five times a second: its screen is up)
key tab                                 # a key that is neither Enter nor Esc
frame p2-silenced-key
callis ringing
key esc                                 # Esc declines, as before
callis idle
# ---- a ring tone from a file: the Phone app's settings list the sound
# files of /sd/ringtones; one chosen (and played once), a call rings with it
touch_ tap 266 266                      # Phone
touch_ tap 292 65                       # its settings
sh 'sleep 1'
frame p2-tone
touch_ tap 160 135                      # "Beep 500.wav"
sh 'sleep 1.5; echo p2-tonefile; cat /home/phone/ringtone; echo p2-tonefile-end'
frame p2-tone2
# eight taps on "Marker.wav" within a second: each ends the play of the one
# before; none of them is left behind unreaped
sh 'for i in range(8): { f = open("/dev/model/touch", "w") ; f.write("tap 160 179") ; f.close() ; sleep 0.03 }'
sh 'sleep 3.5; echo p2-zomb; ps; echo p2-zomb-end'
touch_ tap 160 135                      # "Beep 500.wav" again
sh 'sleep 1.5'
touch_ tap 26 41                        # back: the keypad
home
sh 'echo capture on > /dev/model/audio'
modem ring +15550007003
callis ringing
sh 'sleep 4'
seg ring-file
touch_ tap 88 402                       # Decline
callis idle
# ---- a call that waits beside a call: a softer sound than the ring
sh 'echo dial 5550199 > /phone/ctl'
callis dialing
modem remote answer
callis active
sh 'sleep 1; echo capture on > /dev/model/audio'
modem ring +15550007004
sh 'sleep 5.5'
seg wait-soft
frame p2-waiting
touch_ tap 88 402                       # Decline: the one that waits
mlog '^chld 0$'
sh 'echo hangup > /phone/ctl'
callis idle
sh 'sleep 1'
home
# ---- a call that comes in over the editor with unsaved text: the text is
# there after the call is declined, after the caller gives up, and after it
# was answered and ended
touch_ tap 160 266                      # Editor
sh 'sleep 1'
typ 'unsaved words'
frame p2-ed
modem ring +15550008001
callis ringing
sh 'sleep 1'
frame p2-ed-ring
touch_ tap 88 402                       # Decline
callis idle
sh 'sleep 1'
frame p2-ed-declined
modem ring +15550008002
callis ringing
sh 'sleep 1'
modem remote hangup
callis idle
sh 'sleep 1'
frame p2-ed-gone
modem ring +15550008003
callis ringing
sh 'sleep 1'
touch_ tap 232 402                      # Answer
callis active
sh 'sleep 1'
frame p2-ed-answered
modem remote hangup
callis idle
home
touch_ tap 160 266                      # the Editor again
sh 'sleep 1'
frame p2-ed-back
home
# ---- ... with the on-screen keyboard up (Messages, a text in its line)
touch_ tap 54 368                       # Messages
touch_ tap 26 41                        # the conversations
touch_ tap 160 92                       # the conversation: the keyboard comes up
sh 'sleep 1'
frame p2-kb
modem ring +15550008004
callis ringing
sh 'sleep 1'
frame p2-kb-ring
touch_ tap 88 402                       # Decline
callis idle
sh 'sleep 1'
frame p2-kb-after
home
# ---- ... while Music plays: the ring is mixed over it, the music is turned
# down while the call is up and comes back when it ends
sh 'plumb -p music "/sd/music/Ab tone.wav"; sleep 1.5; echo capture on > /dev/model/audio; sleep 1'
modem ring +15550008005
callis ringing
sh 'sleep 1.5'
touch_ tap 232 402                      # Answer
callis active
sh 'sleep 2'
modem remote hangup
callis idle
sh 'sleep 2; echo p2-music; cat /dev/audioctl; echo p2-music-end'
seg music-call
home
touch_ tap 160 164                      # Music
sh 'sleep 0.5'
frame p2-music
touch_ swipe 160 2 160 200 8 30         # closed: it stops
sh 'sleep 1'
# ---- Settings (docs/flick-micro.md 6g): the brightness slider follows the
# finger (the backlight with it), the USB port's tiles on a board without
# the port, the ring tone chosen there too
touch_ tap 266 368                      # Settings
sh 'sleep 1'
frame p2-settings
sh 'echo down 280 104 > /dev/model/touch; sleep 0.3; echo move 220 104 > /dev/model/touch; sleep 0.3; echo move 160 104 > /dev/model/touch; sleep 0.4; echo p2-bl; cat /dev/draw/ctl; echo p2-bl-end'
frame p2-settings-drag
sh 'echo up > /dev/model/touch; sleep 0.3'
touch_ tap 160 301                      # the ring tone: the built-in notes again
sh 'sleep 1; echo p2-set-tone; cat /home/phone/ringtone; echo p2-set-tone-end'
touch_ tap 58 194                       # "Files to PC": this board has no USB device port
frame p2-settings2
touch_ swipe 160 104 280 104 4 20       # the slider flicked back to the right
sh 'sleep 0.5; echo p2-bl2; cat /dev/draw/ctl; echo p2-bl2-end'
home
# ---- every app open and six terminals: seventeen cards; the middle one tapped
# at its left, over the neighbour it covers (a tap in its middle found it
# on the base too: which card is on top is what the overrun spoilt)
for p in "266 62" "54 164" "160 164" "266 164" "54 266" "160 266" "54 62" "54 62" "54 62" "54 62" "54 62" "54 62"; do touch_ tap $p; sh 'sleep 0.5'; home; done
touch_ swipe 316 240 100 240            # the open apps
sh 'sleep 1'
touch_ swipe 200 240 100 240 3 15       # flung on
sh 'sleep 1'
frame p2-cards
touch_ tap 54 62                        # the middle card, where its left neighbour lies under it: the middle card's app
sh 'sleep 1'
frame p2-card-app
# ---- flick dies: a touch gives the screen back to the console, as a key does
sh "kill $flickpid"
sh 'sleep 1; echo p2-dead; cat /dev/draw/ctl; echo p2-dead-end'
touch_ tap 160 240
sh 'sleep 1; echo p2-orphan; cat /dev/draw/ctl; ps; echo p2-orphan-end'
frame p2-orphan
# ---- flick started again: the draft left in the conversation is there
bg 'flick -d 0 -o 0 &'
sh 'sleep 2'
touch_ tap 54 368                       # Messages
sh 'sleep 1'
touch_ tap 160 92                       # the conversation
sh 'sleep 1'
frame p2-draft-restart
# ---- a call that comes in while the screen is dimmed, and while it is off:
# flick with 2 s to dim and 5 s to off; the call lights the screen, and the
# first touch on its screen counts
sh "kill $BGPID"
sh 'sleep 1'
touch_ tap 160 240
sh 'flick -d 2 -o 5 &; sleep 3.5; echo p2-dim; cat /dev/draw/ctl; echo p2-dim-end'
modem ring +15550008006
callis ringing
sh 'sleep 0.5; echo p2-dim-ring; cat /dev/draw/ctl; echo p2-dim-ring-end'
frame p2-dim-ring
touch_ tap 88 402                       # Decline
callis idle
sh 'sleep 6.5; echo p2-off; cat /dev/draw/ctl; echo p2-off-end'
modem ring +15550008007
callis ringing
sh 'sleep 1.5; echo p2-off-ring; cat /dev/draw/ctl; echo p2-off-ring-end'
frame p2-off-ring
touch_ tap 88 402                       # Decline: not swallowed, the call had lit the screen
callis idle
sh 'echo p2-end'
