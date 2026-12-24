#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitphone2_check.py FRAMES_DIR FONT_H SHELL_TXT MODEM_LOG AUDIO_BIN

The checks of tests/imxrt/kitphone2.sh: flick as a phone, driven as an
impatient user drives it (docs/flick-micro.md 6e and 9).  Positions are
the apps' layouts (lib/flick/phone.ad, lib/flick/msgs.ad)."""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitsys_check as K  # noqa: E402
import audio_check as A  # noqa: E402

OK = K.c565(0x22c55e)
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

    def part(a):
        """The lines between the line `a` and the line `a`-end."""
        if a not in lines or a + '-end' not in lines:
            return []
        return lines[lines.index(a) + 1:lines.index(a + '-end')]

    def frame(name, size=(320, 480)):
        try:
            f = K.Frame(f'{fdir}/{name}.rgb565')
        except OSError:
            f = None
        check(f is not None and (f.w, f.h) == size, f'frame {name}: taken')
        return f if f is not None and (f.w, f.h) == size else None

    def cen(f, x, w, y, s, fg):
        return K.text_at(f, K.textc_x(x, w, s), y, s, fg)

    def procs(p, name):
        return [ln for ln in p if ln.split()[-1:] == [name] and ' proc ' in ln]

    # ---- the terminal: Ctrl-C, and a terminal closed over a program
    p = part('p2-intr')
    check(p[:1] == ['t-130'], f'terminal: Ctrl-C (Fn+C) interrupts `sleep 300`, the program the terminal\'s shell runs: the shell goes on with status 130 ({p[:1]}; until 2026-12-24 the sleep ran on and the next line was not run)')
    p = part('p2-running')
    q = part('p2-closed')
    check(len(procs(p, 'sleep')) == 1 and len(procs(q, 'sleep')) == 0 and len(procs(q, 'hamsh')) == 1,
          f'terminal: closed (a swipe down) while its shell ran `sleep 301`: the program ends with the shell ({len(procs(p, "sleep"))} sleep before, {len(procs(q, "sleep"))} after; it ran on without a parent until 2026-12-24)')

    # ---- a call under a finger
    p = part('p2-held')
    f = frame('p2-held')
    check('state ringing' in p and f is not None and cen(f, 0, 320, 160, 'Incoming call', DIM),
          f'a call comes in while a finger is down where Answer appears: the lift does not answer it ({[x for x in p if x.startswith("state")]}; it did until 2026-12-24)')
    f = frame('p2-gone')
    if f:
        check(K.title(f, 'Home'), 'the caller gives up while a finger is down on the call\'s screen; the finger moves and lifts: nothing under that screen is pressed (the home screen stays; the Calculator opened until 2026-12-24)')
    f = frame('p2-next')
    if f:
        check(K.title(f, 'System'), 'the next touch counts: System opens')

    # ---- a message in the conversation that is shown
    p = part('p2-shown')
    f = frame('p2-shown')
    log = [x for x in p if re.match(r'^\d{6} ', x)]
    check('unread 0' in p and len(log) == 2 and all(x[7] == 'r' for x in log),
          f'a message arrives while its conversation is on the screen: it is read (unread 0, both flagged r: {[x[:8] for x in log]}, {[x for x in p if x.startswith("unread")]}; it stayed unread until 2026-12-24)')
    if f:
        check(K.text_at(f, 16, 209 + 0, 'Hello two', TXT) or any(K.text_at(f, 16, y, 'Hello two', TXT) for y in range(60, 300)), 'the conversation shows the new message')
    f = frame('p2-shown-list')
    if f:
        check(not any(f.at(x, 84) == ACC for x in range(270, 296)), 'back in the conversations: no unread count on its row')

    # ---- the recent calls follow the finger
    def big(f, y, t, fg, sc=2):
        return K.text_at(f, K.textc_x(0, 320, t, sc), y, t, fg, sc)

    f = frame('p2-recent')
    if f:
        check(K.text_at(f, 52, 100, '+15550000209', TXT) and K.text_at(f, 52, 100 + 6 * 52, '+15550000203', TXT) and f.at(315, 100) != BG,
              'Recent: ten calls, the newest seven on the screen, the mark at the right edge at the top')
    f = frame('p2-recent-press')
    if f:
        check(f.at(20, 310) == K.c565(0x47474f) and f.at(20, 258) == SURF, 'Recent: the row under the finger is lit while it is pressed (the pressed look, as in Music\'s list)')
    f = frame('p2-recent-drag')
    if f:
        check(K.text_at(f, 52, 122, '+15550000208', TXT) and not K.text_at(f, 52, 100, '+15550000209', TXT) and f.at(20, 280) == SURF,
              'Recent: the list follows the finger: 30 pixels up with the finger still on it, the rows 30 pixels higher, the first cut at the box\'s edge, the pressed look gone')
    f = frame('p2-recent-moved')
    if f:
        check(K.text_at(f, 52, 100, '+15550000208', TXT), 'Recent: let go at rest a row (52 pixels) up: it stays there')
    f = frame('p2-recent-end')
    if f:
        check(K.text_at(f, 52, 412, '+15557654321', TXT) and K.text_at(f, 52, 100, '+15550000206', TXT), 'Recent: flung up: it runs on to the list\'s end, the oldest call in the last row')
    f = frame('p2-recent-tap')
    if f:
        check(big(f, 94, '+15557654321', TXT), 'Recent: a tap on the last row after the list has moved: that call\'s number on the keypad')

    # ---- Contacts
    f = frame('p2-home')
    if f:
        check(f.at(132, 342) == K.c565(0x6366f1) and cen(f, 107, 106, 410, 'Contacts', TXT), 'home: the Contacts tile, the eleventh, beside Messages')
    f = frame('p2-contacts')
    if f:
        check(K.title(f, 'Contacts') and K.text_at(f, 62, 77, 'ada', TXT) and K.text_at(f, 62, 95, '+15551112222', DIM) and K.text_at(f, 62, 127, 'The office', TXT) and K.text_at(f, 62, 177, 'Zed Zulu', TXT),
              'Contacts: the three contacts of /home/phone/contacts by name (letters of either case together), the number under each')
        check(cen(f, 236, 72, 37, 'New', TXT) and cen(f, 20, 32, 86, 'A', PRI), 'Contacts: New, and each name\'s first letter in a disc')
    f = frame('p2-contact-new')
    if f:
        check(K.text_at(f, 56, 28, 'New contact', TXT, 2) and K.text_at(f, 12, 84, 'Name', DIM) and K.text_at(f, 12, 124, 'Number', DIM) and K.kb_shown(f), 'Contacts: New: the form, a name and a number, the on-screen keyboard up')
    p = part('p2-cfile1')
    f = frame('p2-contact')
    check('5550142 Bob' in p and len(p) == 4, f'Contacts: "Bob", Enter, "5550142", Enter: a line more in the file ({p[-1:]})')
    if f:
        check(big(f, 84, 'Bob', TXT) and cen(f, 0, 320, 118, '5550142', DIM) and cen(f, 50, 92, 248, 'Call', DIM) and cen(f, 178, 92, 248, 'Message', DIM) and cen(f, 40, 110, 324, 'Edit', TXT) and cen(f, 170, 110, 324, 'Delete', ACC),
              'Contacts: saved: the contact\'s page: the name, the number, Call, Message, Edit, Delete')
    p = part('p2-cfile2')
    f = frame('p2-contact2')
    check('5550143 Bobby' in p and len(p) == 4 and not any('5550142' in x for x in p), f'Contacts: Edit: the name longer, then the number changed: one line, the new number ({[x for x in p if "Bob" in x]})')
    if f:
        check(big(f, 84, 'Bobby', TXT) and cen(f, 0, 320, 118, '5550143', DIM), 'Contacts: the page shows them')
    f = frame('p2-contact-msg')
    if f:
        check(K.title(f, 'Messages') and K.text_at(f, 56, 22, 'Bobby', TXT, 2) and K.text_at(f, 56, 48, '5550143', DIM), 'Contacts: Message: the conversation with that number in Messages, the name in its head')
    f = frame('p2-contact-call')
    if f:
        check('dial 5550143' in modem and K.title(f, 'Phone') and big(f, 54, 'Bobby', TXT), 'Contacts: Call: the modem dials the number, the Phone app in front with the call and the name')
    f = frame('p2-contact-del')
    if f:
        check(cen(f, 170, 110, 324, 'Really delete', TXT) and f.at(180, 315) == ACC, 'Contacts: Delete asks once more ("Really delete", red)')
    p = part('p2-cfile3')
    f = frame('p2-contacts2')
    check(len(p) == 3 and not any('Bob' in x for x in p), f'Contacts: tapped again: the line is out of the file ({len(p)} lines)')
    if f:
        check(K.text_at(f, 62, 77, 'ada', TXT) and K.text_at(f, 62, 177, 'Zed Zulu', TXT) and not K.text_at(f, 62, 127, 'Bobby', TXT), 'Contacts: the list again, without it')
    f = frame('p2-contact-name')
    if f:
        check(K.title(f, 'Contacts') and K.text_at(f, 56, 28, 'New contact', TXT, 2) and K.text_at(f, 76, 125, '+15557654321', TXT), 'Phone: "Name" beside a number typed on the keypad: the Contacts app\'s form with the number in it')
    p = part('p2-cfile4')
    f = frame('p2-contact-named')
    check('+15557654321 Eve' in p, 'Contacts: a name typed there, Enter, Enter: the contact is in the file')
    if f:
        check(big(f, 84, 'Eve', TXT), 'Contacts: and on its page')

    # ---- a draft
    f = frame('p2-draft')
    if f:
        check(K.text_at(f, 16, 256, 'see you', TXT), 'Messages: "see you" typed in a conversation')
    p = part('p2-dfile1')
    check(p == ['+15551112222 see you'], f'Messages left (home) with the text unsent: /home/phone/drafts has it ({p})')
    f = frame('p2-draft-list')
    if f:
        check(K.text_at(f, 24, 95, 'Draft:', PRI) and K.text_at(f, 66, 95, 'see you', DIM), 'Messages: the conversation\'s row says "Draft: see you"')
    f = frame('p2-draft-back')
    if f:
        check(K.text_at(f, 16, 256, 'see you', TXT) and f.at(262, 252) == PRI, 'Messages: the conversation opened again: the text is in its line, Send lit')
    p = part('p2-dfile2')
    check('sent +15551112222 see you' in modem and not any('see you' in x for x in p), f'Messages: sent: the modem has it, and it is out of the drafts ({p[:1]})')
    p = part('p2-dfile3')
    check(p == ['+15551112222 later'], f'Messages left with "later" in the line: kept ({p})')
    f = frame('p2-draft-restart')
    if f:
        check(K.title(f, 'Messages') and K.text_at(f, 16, 256, 'later', TXT), 'flick killed and started again: the conversation has the draft "later" (from the file)')

    # ---- the ring silenced
    try:
        raw = open(audio, 'rb').read()
    except OSError:
        raw = b''
    xs = [struct.unpack_from('<h', raw, i)[0] for i in range(0, len(raw) - 3, 4)]
    segs = {}
    prev = 0
    for m in re.finditer(r'seg-(\S+)\s*\n\s*fs (\d+) .* captured (\d+)', txt):
        segs[m.group(1)] = (int(m.group(2)), xs[prev:int(m.group(3))])
        prev = int(m.group(3))

    def amps(name, hz, ms=35):
        """The amplitude of the hz component in each window of ms of part `name`."""
        fs, x = segs.get(name, (16000, []))
        fs = fs or 16000                # (0: the output was off, nothing was captured)
        w = fs * ms // 1000
        return [A.tone(x[i:i + w], fs, hz) for i in range(0, max(0, len(x) - w), w)]

    hi, lo = amps('ring-notes', 1175), amps('ring-notes', 880)
    ring_amp = max(hi + [0])
    check(len([a for a in hi if a > 3000]) >= 2 and len([a for a in lo if a > 3000]) >= 2,
          'the ring: its two notes in what the sound output sent (1175 Hz in %d windows, 880 Hz in %d, amplitude up to %.0f)' % (len([a for a in hi if a > 3000]), len([a for a in lo if a > 3000]), ring_amp))
    f = frame('p2-ring')
    if f:
        check(cen(f, 0, 320, 160, 'Incoming call', DIM) and cen(f, 0, 320, 296, 'tap here, or a key, to silence it', DIM), 'the call\'s screen says how its ring is silenced')
    qh, ql = amps('ring-hushed', 1175), amps('ring-hushed', 880)
    f = frame('p2-silenced')
    check('ring-hushed' in segs and ring_amp > 0 and max(qh + ql + [0]) < ring_amp / 4, 'a touch beside the buttons: no note of the ring in the next 4.5 s (%d frames went out, the output ramping down to off: the most at the notes\' pitches in a window %.0f, a note is %.0f; two bursts would have come)' % (len(segs.get('ring-hushed', (0, []))[1]), max(qh + ql + [0]), ring_amp))
    if f:
        check(cen(f, 0, 320, 160, 'Incoming call', DIM) and cen(f, 118, 84, 296, 'Silenced', TXT) and f.at(232, 356) == OK, '... the call rings on: its screen stays, with "Silenced" (/phone/call still said ringing: the session waited for it)')
    f = frame('p2-silenced-key')
    if f:
        check(cen(f, 118, 84, 296, 'Silenced', TXT), 'a key that is neither Enter nor Esc (Tab) silences the next call\'s ring; Esc then declines it')
    # ---- a ring tone from a file
    f = frame('p2-tone')
    off = K.c565(0x333344)
    if f:
        check(K.text_at(f, 56, 28, 'Ring tone', TXT, 2) and K.text_at(f, 48, 85, 'The built-in notes', TXT) and f.at(30, 91) == PRI and K.text_at(f, 48, 129, 'Beep 500.wav', TXT) and f.at(30, 135) == off and K.text_at(f, 48, 173, 'Marker.wav', TXT),
              'Phone: the settings (the key beside the tabs): the ring tone, the built-in notes chosen, and the two sound files of /sd/ringtones')
    p = part('p2-tonefile')
    f = frame('p2-tone2')
    check(p == ['/sd/ringtones/Beep 500.wav'], f'a tap on "Beep 500.wav": /home/phone/ringtone names it ({p})')
    if f:
        check(f.at(30, 135) == PRI and f.at(30, 91) == off, '... and it has the mark')
    fs, x = segs.get('ring-file', (0, []))
    b5 = amps('ring-file', 500)
    runs = len(re.findall('1+', ''.join('1' if a > 2000 else '0' for a in b5)))
    check(fs == 22050 and runs >= 2 and max(amps('ring-file', 1175) + [0]) < ring_amp / 8,
          'a call rings with the file: the output at the file\'s %d Hz, its 500 Hz tone %d times in 4 s (played again after a second of silence; amplitude up to %.0f), none of the built-in notes' % (fs, runs, max(b5 + [0])))
    # ---- a call that waits
    w4 = amps('wait-soft', 440, 50)
    wait_amp = max(w4 + [0])
    f = frame('p2-waiting')
    n4 = len([a for a in w4 if a > 100])
    check(n4 >= 2 and ring_amp > 0 and wait_amp < 0.45 * ring_amp and max(amps('wait-soft', 1175, 50) + [0]) < wait_amp / 4,
          'a call that waits beside a call: soft 440 Hz notes in what the sound output sent (in %d windows of 50 ms, amplitude up to %.0f, the ring\'s was %.0f: the call\'s sound is on and the mixer turns down what else plays), and no note of the ring' % (n4, wait_amp, ring_amp))
    if f:
        check(cen(f, 0, 320, 160, 'Call waiting', DIM), '... on the "Call waiting" screen')

    # ---- Settings
    f = frame('p2-settings')
    off = K.c565(0x333344)
    if f:
        check(K.title(f, 'Settings') and K.text_at(f, 16, 28, 'Settings', TXT, 2) and K.text_at(f, 16, 70, 'Brightness', DIM) and K.text_at(f, 274, 70, '100 %', TXT) and f.at(280, 104) == TXT and f.at(160, 104) == PRI,
              'Settings (the twelfth tile): the brightness, 100 %, the slider\'s knob at the right end of its track')
        check(cen(f, 12, 92, 178, 'Files to PC', K.c565(0x555566)) and cen(f, 114, 92, 178, 'USB network', K.c565(0x555566)) and cen(f, 216, 92, 178, 'USB disk', K.c565(0x555566)) and cen(f, 0, 320, 234, 'this board has no USB device port', DIM),
              'Settings: the USB port\'s three tiles, dim: the kit emulator\'s board has no USB device port, and the page says so')
        check(K.text_at(f, 16, 262, 'Ring tone', DIM) and K.text_at(f, 48, 295, 'The built-in notes', TXT) and f.at(30, 301) == off and K.text_at(f, 48, 339, 'Beep 500.wav', TXT) and f.at(30, 345) == PRI,
              'Settings: the ring tone: the choices of the Phone app\'s settings, the file chosen there marked')
    p = part('p2-bl')
    f = frame('p2-settings-drag')
    check(any(x.endswith(' backlight 55') for x in p), f'Settings: the slider dragged from the right end to the middle, the finger still on it: /dev/draw/ctl says backlight 55 ({[x.split()[-2:] for x in p if "backlight" in x]})')
    if f:
        check(K.text_at(f, 280, 70, '55 %', TXT) and f.at(160, 104) == PRI and f.at(270, 104) == SURF and f.at(100, 104) == PRI, 'Settings: the knob is under the finger (blue while it is held), the track filled up to it, "55 %"')
    p = part('p2-set-tone')
    f = frame('p2-settings2')
    check(not any('ringtones' in x for x in p), f'Settings: "The built-in notes" tapped: /home/phone/ringtone is gone ({p[:1]})')
    if f:
        check(f.at(30, 301) == PRI and f.at(30, 345) == off and f.at(160, 104) == TXT and cen(f, 0, 320, 234, 'this board has no USB device port', DIM), 'Settings: the mark is on the notes; the knob let go is white; a tap on a USB tile changes nothing here')
    p = part('p2-bl2')
    check(any(x.endswith(' backlight 100') for x in p), 'Settings: the slider swiped back to the right end: backlight 100')

    # ---- seventeen cards
    f = frame('p2-cards')
    g = frame('p2-card-app')
    if f and g:
        check(K.title(f, 'Open apps') and not K.title(g, 'Open apps') and any(K.title(g, t) for t in ['Terminal'] + [f'Terminal {i}' for i in range(2, 7)]),
              'every app open and six terminals (seventeen cards since Contacts and Settings), the row flung on and the middle card tapped at its left, where it covers its neighbour: its terminal is in front (the cards\' order was kept in room for thirteen until 2026-12-24: the tap went to another card, or closed one)')

    # ---- flick has died
    p = part('p2-dead')
    q = part('p2-orphan')
    f = frame('p2-orphan', (480, 320))
    check(any(' console 0 ' in x for x in p) and any(' console 1 ' in x for x in q) and f is not None,
          'flick killed: its last picture stays; a touch gives the screen back to the console (landscape), as a key does (a touch did nothing until 2026-12-24)')

    check('p2-end' in lines, 'the session ran to its end')
    print(f'{checks} checks, {fails} failed')
    return fails


if __name__ == '__main__':
    sys.exit(1 if main(*sys.argv[1:6]) else 0)
