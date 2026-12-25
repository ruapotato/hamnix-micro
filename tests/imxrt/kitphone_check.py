#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitphone_check.py FRAMES_DIR FONT_H SHELL_TXT MODEM_LOG AUDIO_BIN

The checks of tests/imxrt/kitphone.sh: flick's Phone and Messages on the
Teensy's image, phoned behind them, the emulated modem at phoned's other
end (docs/phone.md).  Positions are the apps' layouts (lib/flick/phone.ad,
lib/flick/msgs.ad; docs/flick-micro.md, section 6e)."""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitsys_check as K  # noqa: E402
import audio_check as A  # noqa: E402

OK = K.c565(0x22c55e)
OURS = K.c565(0x1d4ed8)
GREEN_TILE, PINK_TILE = K.c565(0x16a34a), K.c565(0xdb2777)
TXT, DIM, PRI, ACC, SURF, BG = K.TXT, K.DIM, K.PRI, K.ACC, K.SURF, K.BG
fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(('ok: ' if cond else 'FAIL: ') + msg)
    if not cond:
        fails += 1


def main(fdir, font, shell, mlog, audio):
    K.FONT = K.load_font(font)
    txt = open(shell, errors='replace').read()
    lines = txt.split('\n')
    modem = open(mlog, errors='replace').read().split('\n')

    def part(a, n=40):
        """The lines after the line `a`."""
        if a not in lines:
            return []
        i = lines.index(a) + 1
        return lines[i:i + n]

    def frame(name):
        try:
            f = K.Frame(f'{fdir}/{name}.rgb565')
        except OSError:
            f = None
        check(f is not None and (f.w, f.h) == (320, 480), f'frame {name}: taken')
        return f

    def big(f, y, s, fg, sc=2):
        return K.text_at(f, K.textc_x(0, 320, s, sc), y, s, fg, sc)

    def cen(f, x, w, y, s, fg):
        return K.text_at(f, K.textc_x(x, w, s), y, s, fg)

    def timer(f, y=94):
        for s in range(0, 30):
            t = '0:%02d' % s
            if big(f, y, t, OK, 3):
                return s
        return -1

    st = part('kp-status', 12)
    check('modem ready' in st and 'reg home' in st and 'operator T-Mobile' in st, 'phoned runs on the Teensy\'s image with the modem on /dev/eia2: modem ready, reg home, T-Mobile')

    f = frame('kp-home')
    if f:
        check(cen(f, 213, 106, 308, 'Phone', TXT) and f.at(238, 250) == GREEN_TILE and cen(f, 1, 106, 410, 'Messages', TXT) and f.at(26, 354) == PINK_TILE,
              'home: the Phone and Messages tiles, the ninth and tenth')
        check(cen(f, 0, 320, 436, 'swipe from an edge: notifications, open apps', DIM) and cen(f, 213, 106, 104, 'Clock', TXT), 'home: the other tiles where they were; the hint below the fourth row')
    f = frame('kp-phone')
    if f:
        check(K.text_at(f, 16, 28, 'T-Mobile', DIM) and all(f.at(277 + 7 * b, 39) == OK for b in range(4)), 'Phone: the operator and four bars of signal (from /phone/status)')
        check(cen(f, 12, 124, 59, 'Keypad', TXT) and f.at(20, 56) == PRI and cen(f, 144, 124, 59, 'Recent', TXT) and f.at(172, 56) == SURF and f.at(280, 56) == SURF and cen(f, 0, 320, 102, 'Enter a number', DIM),
              'Phone: the keypad view: Keypad lit, Recent, the settings\' key, "Enter a number"')
        keys = '123456789*0#'
        check(all(K.text_at(f, K.textc_x(20 + (k % 3) * 96, 88, keys[k], 2), 160 + (k // 3) * 58, keys[k], TXT, 2) for k in range(12)) and f.at(160, 400) == OK,
              'Phone: twelve keys, the green button')
    f = frame('kp-number')
    if f:
        check(big(f, 94, '5550123', TXT), 'Phone: seven taps on the keypad: 5550123')
    f = frame('kp-number2')
    if f:
        check(big(f, 94, '5550129', TXT), 'Phone: backspace and 9: 5550129')
    check('dial 5550129' in modem, 'Phone: the green button -> "dial 5550129" to /phone/ctl -> ATD5550129; at the modem')
    f = frame('kp-dialing')
    if f:
        check(big(f, 54, '5550129', TXT) and cen(f, 0, 320, 104, 'Dialing...', DIM) and f.at(160, 400) == ACC, 'Phone: the call\'s screen: the number, "Dialing...", the red button')
        check(cen(f, 18, 92, 258, 'Mute', DIM) and cen(f, 114, 92, 258, 'Keys', DIM) and cen(f, 210, 92, 258, 'Speaker', DIM) and f.at(64, 186) == SURF, 'Phone: Mute, Keys, Speaker')
    f = frame('kp-alerting')
    if f:
        check(cen(f, 0, 320, 104, 'Ringing...', DIM), 'Phone: the other side rings: "Ringing..."')
    f = frame('kp-active')
    t1 = -1
    if f:
        t1 = timer(f)
        check(0 <= t1 <= 6, f'Phone: answered: the call\'s time counts, green (0:{t1:02d})')
    f = frame('kp-muted')
    c = part('kp-call', 8)
    if f:
        t2 = timer(f)
        check(f.at(64, 186) == PRI and f.at(256, 186) == PRI and 'mute on' in c and 'speaker on' in c and 'mute 1' in modem,
              'Phone: Mute and Speaker tapped: both lit, /phone/call says mute on, speaker on, the modem got AT+CMUT=1')
        check(t2 > t1 >= 0, f'Phone: ... and the time went on (0:{t2:02d})')
    f = frame('kp-keys')
    if f:
        check(K.text_at(f, K.textc_x(116, 88, '5', 2), 218, '5', TXT, 2) and cen(f, 20, 88, 414, 'Hide keys', TXT), 'Phone: Keys: the keypad in the call')
    check('dtmf 5' in modem and 'dtmf #' in modem, 'Phone: 5 and # tapped there -> AT+VTS=5, AT+VTS=#')
    check('hangup' in modem, 'Phone: the red button -> hangup -> AT+CHUP')
    f = frame('kp-ended')
    if f:
        check(cen(f, 0, 320, 102, 'Enter a number', DIM) and f.at(160, 400) == OK, 'Phone: the call over: the keypad again')
    f = frame('kp-tone-empty')
    if f:
        check(K.text_at(f, 56, 28, 'Ring tone', TXT, 2) and K.text_at(f, 48, 85, 'The built-in notes', TXT) and f.at(30, 91) == PRI and cen(f, 0, 320, 142, 'sound files put in /sd/ringtones', DIM),
              'Phone: the settings on a card without /sd/ringtones: the built-in notes, chosen, and where sound files go')
    f = frame('kp-recent')
    if f:
        check(f.at(172, 56) == PRI and K.text_at(f, 52, 100, '5550129', TXT) and K.text_at(f, 52, 118, 'Outgoing  0:', PRI), 'Phone: Recent: the call, Outgoing, with its time (from /phone/log)')
    f = frame('kp-redial')
    if f:
        check(big(f, 94, '5550129', TXT) and f.at(20, 56) == PRI, 'Phone: a tap on it: its number on the keypad')

    f = frame('kp-ring')
    if f:
        check(cen(f, 0, 320, 160, 'Incoming call', DIM) and big(f, 190, '+15557654321', TXT), 'a call comes in while the Clock is on the screen: "Incoming call", the caller\'s number, over the whole screen')
        check(f.at(232, 356) == OK and cen(f, 180, 104, 422, 'Answer', DIM) and f.at(88, 356) == ACC and cen(f, 36, 104, 422, 'Decline', DIM), '... Answer, green, and Decline, red')
    f2 = frame('kp-ring2')
    if f2:
        check(cen(f2, 0, 320, 160, 'Incoming call', DIM) and big(f2, 190, '+15557654321', TXT), '... a swipe up and a tap beside the buttons leave it where it is')
    rc = part('kp-ringctl', 14)
    check('rate 16000' in rc, 'the ring: /dev/audio runs at the ring\'s 16000 Hz (%r)' % [l for l in rc if l.startswith('rate')][:1])
    try:
        raw = open(audio, 'rb').read()
    except OSError:
        raw = b''
    xs = [struct.unpack_from('<h', raw, i)[0] for i in range(0, len(raw) - 3, 4)]
    W = 560                                 # half a note at 16 kHz
    win = [xs[i:i + W] for i in range(0, max(0, len(xs) - W), W)]
    hi = [A.tone(w, 16000, 1175) for w in win]
    lo = [A.tone(w, 16000, 880) for w in win]
    nhi = len([a for a in hi if a > 3000])
    nlo = len([a for a in lo if a > 3000])
    check(nhi >= 2 and nlo >= 2, 'the ring: its two notes are in what the sound output sent (1175 Hz in %d half-notes, 880 Hz in %d, of %d frames captured; amplitude up to %.0f)'
          % (nhi, nlo, len(xs), max(hi + [0])))
    check('answer' in modem, 'Answer tapped -> answer -> ATA')
    f = frame('kp-answered')
    if f:
        check(big(f, 54, '+15557654321', TXT) and timer(f) >= 0 and K.text_at(f, K.textc_x(0, 320, 'Phone'), 4, 'Phone', TXT), '... and the Phone app is in front with the call: the number, its time')
    f = frame('kp-hungup')
    if f:
        check(cen(f, 0, 320, 102, 'Enter a number', DIM) or big(f, 94, '5550129', TXT), 'the caller hangs up: the keypad again')
    f = frame('kp-declined')
    lg = part('kp-log', 6)
    if f:
        check(not cen(f, 0, 320, 160, 'Incoming call', DIM) and modem.count('hangup') >= 2, 'a second call, Decline tapped: the screen is gone, hangup -> AT+CHUP')
    check(len(lg) >= 3 and re.match(r'^\d{10} out 5550129 \d+$', lg[0] or '') and re.match(r'^\d{10} in \+15557654321 \d+$', lg[1] or '') and re.match(r'^\d{10} declined \+15550003333 0$', lg[2] or ''),
          '/phone/log: out, in, declined (%r)' % lg[:3])

    sl = part('kp-smslog', 4)
    check(any(re.match(r'^000001 u \d{10} \+15551112222 Hello from the network$', l) for l in sl), 'a message arrives: its line in /phone/sms/log, unread')
    f = frame('kp-notif')
    if f:
        check(K.text_at(f, 62, 44, '+15551112222: Hello from the network', TXT), '... and a notification: "+15551112222: Hello from the network" (phoned -> the plumber\'s notify port -> flick)')
    f = frame('kp-msgs')
    if f:
        check(K.text_at(f, 16, 28, 'Messages', TXT, 2) and cen(f, 236, 72, 37, 'New', TXT), 'Messages: the title, New')
        check(K.text_at(f, 24, 77, '+15551112222', TXT) and K.text_at(f, 24, 95, 'Hello from the network', TXT) and f.at(283, 77) == ACC and cen(f, 270, 26, 78, '1', TXT),
              'Messages: the conversation: the number, the message\'s beginning, 1 unread')
    f = frame('kp-thread')
    seen = part('kp-seen', 4)
    if f:
        check(K.text_at(f, 56, 28, '+15551112222', TXT, 2) and K.text_at(f, 16, 223, 'Hello from the network', TXT) and f.at(12, 230) == SURF,
              'Messages: the conversation opened: the message in a bubble on the left')
        check(K.text_at(f, 22, 256, 'Message', DIM) and cen(f, 258, 54, 256, 'Send', TXT) and f.at(160, 300) != BG, '... the line to write on and Send above the on-screen keyboard, which came up')
    check(any(re.match(r'^000001 r ', l) for l in seen), '... and the message is read now (flag r: "seen NUMBER" to /phone/sms/ctl)')
    f = frame('kp-typed')
    if f:
        check(K.text_at(f, 16, 256, 'on my way', TXT) and f.at(262, 252) == PRI, 'Messages: "on my way" typed on the on-screen keyboard; Send lit')
    check('sent +15551112222 on my way' in modem, 'Send tapped -> "to +15551112222\\non my way" to /phone/sms/send -> the modem received it (PDU mode)')
    snt = part('kp-sent', 4)
    f = frame('kp-sent')
    if f:
        check(K.text_at(f, 250, 223, 'on my way', TXT) and f.at(246, 230) == OURS and K.text_at(f, 16, 201, 'Hello from the network', TXT) and K.text_at(f, 22, 256, 'Message', DIM),
              'Messages: ours in a bubble on the right, blue once it was sent; theirs above it; the line empty again')
    check(any(re.match(r'^000002 s \d{10} \+15551112222 on my way$', l) for l in snt), '... /phone/sms/log: message 2, sent')
    f = frame('kp-msgs2')
    if f:
        check(K.text_at(f, 24, 77, '+15551112222', TXT) and K.text_at(f, 24, 95, 'on my way', DIM) and f.at(283, 77) == SURF, 'Messages: back: the conversation shows the last message, nothing unread')
    f = frame('kp-new')
    if f:
        check(K.text_at(f, 56, 26, 'To:', DIM), 'Messages: New: a number is asked for')

    # ---- the apps' polish: names, counts, UTF-8, lists that move, the call bar, a call that waits
    BAR_OK = K.c565(0x4ade80)
    f = frame('kp-naming')
    if f:
        check(K.text_at(f, 56, 26, 'Name:', DIM) and K.text_at(f, 98, 29, 'ada', TXT) and K.text_at(f, 56, 48, 'for +15551112222, then Enter', DIM),
              'Messages: the pencil in a conversation asks for a name for its number; "ada" typed')
    ct = part('kp-contacts', 3)
    check(ct[:1] == ['+15551112222 ada'], 'the name is a line of /home/phone/contacts: "NUMBER NAME" (%r)' % ct[:1])
    f = frame('kp-named')
    if f:
        check(K.text_at(f, 56, 22, 'ada', TXT, 2) and K.text_at(f, 56, 48, '+15551112222', DIM), 'Messages: the conversation is headed by the name, the number under it')
    f = frame('kp-long')
    long = 'the quick brown fox jumps over the lazy dog and runs on and on'
    if f:
        cnt = '%d/160  1 SMS' % len(long)
        check(K.text_at(f, 16, 242, long[:38], TXT) and K.text_at(f, 16, 256, long[38:], TXT), 'Messages: a text longer than a row is written on two (38 characters a row)')
        check(K.text_at(f, 312 - 6 * len(cnt), 219, cnt, DIM), 'Messages: ... and what it takes is beside it: "%s" (the device\'s own SMS plan)' % cnt)
    check(('sent +15551112222 ' + long) in modem, '... sent whole')
    f = frame('kp-utf8')
    if f:
        u = 'caf\u00e9 d\u00e9j\u00e0 vu \ufffd ok'
        check(K.text_at(f, 16, 223, u, TXT), 'Messages: "caf\u00e9 d\u00e9j\u00e0 vu" with its accents (the font\'s Latin-1), and a hollow box where the emoji is, one cell wide')
    nlog = part('kp-count', 2)
    f = frame('kp-many')
    if f:
        check(K.text_at(f, 16, 223, 'number 12', TXT) and K.text_at(f, 16, 201, 'number 11', TXT), 'Messages: twelve more messages: the newest at the bottom (%s lines in the log)' % (nlog[:1] or ['?'])[0])
    f = frame('kp-drag')
    if f:
        check(K.text_at(f, 16, 209, 'number 10', TXT) and K.text_at(f, 16, 187, 'number 9', TXT) and not K.text_at(f, 16, 223, 'number 12', TXT),
              'Messages: the conversation follows the finger: 30 pixels down with the finger still on it, every bubble 30 pixels lower ("number 10" from row 179 to 209), the lowest cut at the box\'s edge')
    f = frame('kp-older')
    if f:
        check(K.text_at(f, 16, 223, 'number 9', TXT) and K.text_at(f, 16, 201, 'number 8', TXT) and any(f.at(315, y) != BG for y in range(62, 242)),
              'Messages: let go at rest 66 pixels down: it stays there, three messages older at the bottom (read from the log by their places); a mark at the right edge says where they are in the conversation')
    f = frame('kp-older-back')
    if f:
        check(K.title(f, 'Messages') and K.text_at(f, 16, 223, 'number 9', TXT) and K.text_at(f, 16, 201, 'number 8', TXT),
              'Messages: the open apps and back to the card: the conversation is where it was left, three messages older (drawn in its card, whose box is taller, it went back to its newest message until this was fixed the same day)')
    f = frame('kp-flung')
    if f:
        check(K.text_at(f, 16, 65, 'Hello from the network', TXT) and not K.text_at(f, 16, 223, 'number 9', TXT),
              'Messages: flung down: it runs on and stops with the oldest message at the top of the box')
    f = frame('kp-list')
    if f:
        check(K.text_at(f, 24, 77, '+15550000109', TXT) and K.text_at(f, 24, 95, 'hello 9', TXT) and K.text_at(f, 24, 77 + 7 * 50, '+15550000102', TXT) and f.at(315, 80) != BG,
              'Messages: ten conversations: the newest eight on the screen, a bar at the right says where they are in the list')
    f = frame('kp-list2')
    if f:
        check(K.text_at(f, 24, 77, '+15550000107', TXT) and K.text_at(f, 24, 77 + 7 * 50, 'ada', TXT) and K.text_at(f, 24, 95 + 7 * 50, 'number 12', DIM) and not any(f.at(x, 84 + 7 * 50) == ACC for x in range(270, 296)),
              'Messages: the list dragged up, further than it is long: it stops at its end; the conversation with a name shows the name, and no count: its twelve messages came while it was on the screen, and are read (2026-12-24)')
    un = part('kp-unread', 2)
    nun = int(un[0].split()[1]) if un and un[0].startswith('unread ') else -1
    f = frame('kp-badge')
    if f:
        check(nun == 9 and f.at(68, 339) == ACC and cen(f, 66, 26, 333, str(nun), TXT), 'home: the Messages tile has the count of messages not read: %d (the nine of the conversations never opened; those that came into the open conversation are read)' % nun)
        check(f.at(280, 237) != ACC, 'home: the Phone tile has no count')
    f = frame('kp-ring-name')
    if f:
        check(cen(f, 0, 320, 160, 'Incoming call', DIM) and big(f, 190, 'ada', TXT) and cen(f, 0, 320, 220, '+15551112222', DIM), 'a call from a contact: the name large, the number under it')
    f = frame('kp-badge2')
    if f:
        check(f.at(280, 237) == ACC and cen(f, 278, 26, 231, '1', TXT), 'home: the caller gave up: the Phone tile says 1 missed')
    sn = part('kp-seen2', 40)
    sn = sn[:sn.index('kp-seen2-end')] if 'kp-seen2-end' in sn else sn
    check(sn[:1] == ['missed 0'] and len(sn) > 2 and re.match(r'^\d{10} seen - 0$', sn[-1]) and re.match(r'^\d{10} missed \+15551112222 0$', sn[-2]),
          'Recent opened: the missed calls are seen: missed 0, and a line of the log after the missed call says when (%r)' % sn[-2:])
    f = frame('kp-recent2')
    if f:
        check(K.text_at(f, 52, 100, 'ada', TXT) and K.text_at(f, 52, 118, '+15551112222  Missed', ACC), 'Recent: the newest first: the contact\'s name, the number and "Missed" under it')
    f = frame('kp-bar')
    if f:
        bars = ['Call  5550177  0:%02d  - tap to return' % s_ for s_ in range(0, 30)]
        check(f.at(318, 18) == BAR_OK and any(K.text_at(f, K.textc_x(12, 308, b), 4, b, BG) for b in bars),
              'a call is up and the home screen is in front: the whole status bar is green: "Call  5550177  0:0N  - tap to return"')
    f = frame('kp-bar2')
    if f:
        check(big(f, 54, '5550177', TXT) and timer(f) >= 0 and cen(f, 0, 320, 456, 'The call goes on when this app is closed', DIM), 'a tap on the bar: the Phone app with the call, which says that closing it does not end the call')
    f = frame('kp-waiting')
    if f:
        check(cen(f, 0, 320, 160, 'Call waiting', DIM) and big(f, 190, '+15558887777', TXT) and cen(f, 0, 320, 250, 'in a call with 5550177', DIM) and cen(f, 170, 124, 422, 'End + answer', DIM),
              'a second call during the call: "Call waiting", its number, Decline and End + answer')
    wl = part('kp-waitlog', 40)
    wl = wl[:wl.index('kp-waitlog-end')][-1:] if 'kp-waitlog-end' in wl else []
    f = frame('kp-waiting2')
    if f:
        check(big(f, 54, '5550177', TXT) and timer(f) >= 0 and 'chld 0' in modem and wl[:1] and re.match(r'^\d{10} declined \+15558887777 0$', wl[0]),
              'Decline -> AT+CHLD=0: the call goes on, the one that waited is in the log as declined')
    ar = part('kp-air', 3)
    f = frame('kp-air')
    if f:
        check(K.text_at(f, 16, 28, 'Airplane mode', ACC) and f.at(180, 34) == ACC and 'cmd AT+CFUN=4' in modem and 'airplane on' in ar and 'reg none' in ar,
              'Phone: the Airplane button -> AT+CFUN=4: "Airplane mode", not registered')
    check(modem.count('cmd AT+CFUN=1') >= 1, '... and tapped again: AT+CFUN=1')
    # the line: the Teensy's LPUART driver, the LPUART model, the emulated modem behind it
    ln = part('kp-line', 5)
    m = re.match(r'^rx (\d+) tx (\d+) overruns (\d+) dropped (\d+) errors (\d+) peak (\d+) throttled (\d+) stalled (\d+) irqs (\d+) rings (\d+)$', ln[2] if len(ln) > 2 else '')
    check(len(ln) > 3 and ln[0] == 'baud 115200 flow off up 1' and re.match(r'^rts on cts on dtr (on|off) ri off reset off power on$', ln[1]), '/dev/eia2ctl: 115200 baud, up, the lines (%r)' % ln[:2])
    check(bool(m) and int(m.group(1)) > 1000 and int(m.group(2)) > 300 and m.group(3, 4, 5) == ('0', '0', '0') and int(m.group(9)) > 500,
          'the whole session went over the interrupt-driven line: %s' % (ln[2] if len(ln) > 2 else '?'))
    if m:
        print('info: /dev/eia2: the fullest the 2048-byte receive ring has been: %s bytes' % m.group(6))
    check(len(ln) > 3 and re.match(r'^rts on dtr (on|off) reset off power on cts on ri off resets 0 ', ln[3]), 'the model\'s lines before the reset (%r)' % (ln[3] if len(ln) > 3 else '?'))
    # the ring line's interrupt: nothing while nobody rang (the whole session so far), then one for each
    # time the line comes on
    rg = part('kp-ring', 8)
    r1 = re.search(r' rings (\d+)$', rg[2] if len(rg) > 2 else '')
    r2 = re.search(r' rings (\d+)$', rg[5] if len(rg) > 5 else '')
    check(bool(m) and m.group(10) == '0' and bool(r1) and r1.group(1) == '1' and ' ri on ' in rg[1] and bool(r2) and r2.group(1) == '2' and ' ri off ' in rg[4],
          'the ring line: `rings 0` after the session so far (its interrupt asks for nothing while nobody rings); the line on: `ri on`, `rings 1`; off and on and off again: `ri off`, `rings 2` (%r)' % [x for x in (rg[2:3] + rg[5:6])])
    rs = part('kp-reset', 19)
    check('line reset' in modem and modem.count('restart') >= 1 and 'modem ready' in rs and any(re.match(r'^rts on dtr (on|off) reset off power on cts on ri off resets 1 ', l) for l in rs),
          '"reset" written to /dev/eia2ctl: the reset line pulsed once, the modem restarted, phoned set it up again (modem ready)')
    fl = part('kp-flow', 14)
    check(len(fl) > 2 and fl[0] == 'baud 115200 flow on up 1' and '+CSQ: 20,99' in fl and 'OK' in fl,
          'flow on: shown in /dev/eia2ctl, and the modem answers with RTS/CTS in use (phone at AT+CSQ)')
    # phoned as a service, and the modem's lines in its hands
    sv = part('kp-svc', 3)
    check(len(sv) > 0 and re.match(r'^phoned  state=running  ns=init  pid=\d+  restart=on-failure  restarts=0 .* exec=/bin/phoned', sv[0]),
          'phoned was started by the boot shell, as a service: the card has etc/phone.conf (%r)' % sv[:1])
    st0 = part('kp-status', 14)
    check(st0[:8] == ['modem ready', 'model Quectel, EG25', 'sim ready', 'reg home', 'operator T-Mobile', 'signal 4 -73 dBm', 'volte yes', 'battery 87 3950 mV'] and 'profile Commercial-TMO_VoLTE' in st0 and 'pcm 3,0,0,4,0,0,1,1 next 1,0,0,4,0,0,1,1' in st0,
          '/phone/status of the emulated EG25-G: ready, home, volte yes, its carrier profile and digital audio interface')
    check('qsclk 1' in modem and 'line dtr 0' in modem and 'line dtr 1' in modem and not any(l.startswith('asleep') for l in modem),
          'sleep on (phone.conf): AT+QSCLK=1 in the set-up; DTR was taken away %d times and given back before every word to the modem: it never lost a byte asleep' % modem.count('line dtr 0'))
    hg = part('kp-hang', 17)       # (/phone/status: 16 lines since its `data` line, docs/phone.md 10a; then the model's)
    check(modem.count('line reset') >= 2 and 'modem ready' in hg and any(' resets 2 ' in l for l in hg), 'the modem stops answering (hang): phoned pulses its reset line, it restarts and is set up again')
    of = part('kp-off', 17)
    on = part('kp-on', 17)
    check('poweroff' in modem and 'line power 0' in modem and modem.index('poweroff') < modem.index('line power 0') and 'modem off' in of and any('power off' in l for l in of),
          'phone power off: AT+QPOWD=1, POWERED DOWN, then the supply is switched off; modem off')
    check('line power 1' in modem and 'modem ready' in on and 'reg home' in on and any('power on' in l for l in on), 'phone power on: the supply on, a reset pulse: found, set up, home')
    ag = part('kp-again', 3)
    print('info: 6 s after the kill: %r' % part('kp-again0', 2)[:1])
    check(len(ag) > 0 and re.match(r'^phoned  state=running .* restarts=1 ', ag[0]), 'phoned killed: the boot shell started it again (%r)' % ag[:1])
    f = frame('kp-again')
    if f:
        check(K.text_at(f, 16, 28, 'T-Mobile', DIM) and not K.text_at(f, 16, 28, 'phoned is not running', ACC), '... and flick\'s Phone app found it again: the operator, not "phoned is not running"')
    f = frame('kp-ring3')
    if f:
        check(cen(f, 0, 320, 160, 'Incoming call', DIM) and big(f, 190, '+15550009999', TXT), '... a call that comes in afterwards takes the screen as before')
    # ---- the status bar's signal mark and battery (flick.ad draw_bar; /phone/status)
    UNLIT, GREEN = K.c565(0x555566), K.c565(0x4ade80)
    for name, bars, what in (('kp-bar-sig4', 4, 'four bars'), ('kp-bar-sig1', 1, 'the modem says +CSQ 8: one bar'), ('kp-bar-nosvc', -1, 'searching: no bar lit and a red x')):
        f = frame(name)
        if f:
            sg, m = K.bar_signal(f), K.bar_mem(f)
            want = [TXT] * max(bars, 0) + [UNLIT] * (4 - max(bars, 0))
            check(K.title(f, 'Home') and sg is not None and sg[0] == want and (sg[1] > 6) == (bars < 0),
                  f'the bar\'s signal mark on the home screen, left of the free memory ("{m[0]}"): {what} ({sg})')
            if bars == 4:
                check(K.bar_batt(f) == (GREEN, 11) and m[0] is not None and m[1] + 6 * len(m[0]) == 294,
                      f'the bar\'s battery: no gauge on the board, so the modem\'s supply as phoned reads it (87 %): green, 11 of 12 pixels ({K.bar_batt(f)})')
    # what it costs, for docs/phone.md
    blk = [l for l in part('kp-blocks', 14) if re.search(r' (phoned|flick)( |$)', l)]
    for l in blk:
        print('info: /proc/blocks: ' + ' '.join(l.split()))
    ph = [l for l in blk if l.split()[-1] == 'phoned']
    check(len(ph) >= 1 and all(int(l.split()[2]) <= 40 * 1024 for l in ph), 'phoned\'s memory on the Teensy\'s image (its code runs in place): %s bytes' % ', '.join(l.split()[2] for l in ph))
    check('kp-end' in lines and 'draw refused' not in txt, 'the session ran to its end; /dev/draw refused no screen')
    print(f'[kitphone] {checks} checks, {fails} failed')
    return fails


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:6]))
