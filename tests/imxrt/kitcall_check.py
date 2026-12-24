#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitcall_check.py SHELL_TXT MODEM_LOG OUT_BIN DIR

The checks of tests/imxrt/kitcall.sh: a call's sound on the kit (docs/audio.md
A.13), emulator only."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kitrec_check import Wav  # noqa: E402

fails = 0
checks = 0


def check(cond, msg):
    global fails, checks
    checks += 1
    print(('ok: ' if cond else 'FAIL: ') + msg)
    if not cond:
        fails += 1


def info(msg):
    print('info: ' + msg)


def main(shell, mlog, outbin, where):
    lines = [l.rstrip() for l in open(shell, errors='replace').read().split('\n')]
    log = open(mlog, errors='replace').read()

    def part(a, n=40):
        if a not in lines:
            return []
        i = lines.index(a) + 1
        out = []
        for l in lines[i:i + n]:
            if l.startswith('mark-') or l.startswith('hamsh$'):
                break
            out.append(l)
        return out

    def model(a):
        for l in part(a):
            if l.startswith('clock '):
                w = l.split()
                return {w[i]: w[i + 1] for i in range(0, len(w) - 1, 2)}
        return {}

    def callline(a):
        """/dev/audioctl's call line: "call on rate 8000 vol 100 duck 30 mute off
        mic 44100 down N played N up N fill D U ms D U ppm D U dry D U over D U
        errors N" -> {'state': 'on', 'mic': ['44100'], 'fill': [D, U], ...}"""
        n = {'rate': 1, 'vol': 1, 'duck': 1, 'mute': 1, 'mic': 1, 'down': 1, 'played': 1, 'up': 1,
             'fill': 2, 'ms': 2, 'ppm': 2, 'dry': 2, 'over': 2, 'errors': 1, 'peak': 2, 'sync': 1, 'edge': 1}
        for l in part(a):
            if l.startswith('call '):
                w = l.split()
                d = {'state': w[1]}
                i = 2
                while i < len(w):
                    k = w[i]
                    c = n.get(k, 0)
                    d[k] = w[i + 1:i + 1 + c]
                    i += 1 + c
                return d
        return {}

    s1 = part('kc-status-1')
    check('pcm 3,0,0,4,0,0,1,1 next 1,0,0,4,0,0,1,1' in s1 and 'qdai 1,0,0,4,0,0,1,1' in log,
          'phoned found the module\'s digital audio interface at its default (3: its own codec) and set PCM on the pins, the module the clock\'s master, short sync, 2048 kHz, 16-bit linear, 8 kHz (AT+QDAI=1,0,0,4,0,0,1,1); /phone/status says it is in force at the next start')
    s2 = part('kc-status-2')
    check('pcm 1,0,0,4,0,0,1,1' in s2 and log.count('qdai ') == 1,
          '... after `phone restart` it is (and phoned does not write it again)')
    c0 = callline('kc-ctl-0')
    check(c0.get('state') == 'off' and c0.get('mic') == ['off'], f'/dev/audioctl before a call: call off, the microphone there but off ({c0})')

    mu = model('kc-music')
    p0 = int(mu.get('dn_peak', 0))
    check(p0 > 3000 and mu.get('clock') == '0', f'music alone: "A long tone" at peak {p0} on the output; the modem\'s clock not running')

    check(bool(re.search(r'^pcm clock 1$', log, re.M)), 'the modem\'s PCM clock ran once the call was answered (modem.py: 0xFF A on its wire)')
    m = model('kc-call')
    check(m.get('mic') == '44100' and m.get('mfull') == '0' and m.get('munserved') == '0' and m.get('mbadcfg') == '0', 'the microphone is SAI1\'s, run by the capture driver for the call: set up as an I2S microphone needs, its FIFO never full, every request served')
    cl = callline('kc-call')
    info(f'call: {m}')
    info(f'call line: {cl}')
    dn_n, dn_x, up_n, up_x = (int(m.get(k, 0)) for k in ('dn_n', 'dn_x', 'up_n', 'up_x'))
    fdn = dn_x / 2 / (dn_n / 44100) if dn_n else 0
    fup = up_x / 2 / (up_n / (8000 * 1.00015)) if up_n else 0
    info(f'down: {fdn:.2f} Hz peak {m.get("dn_peak")}; up: {fup:.2f} Hz peak {m.get("up_peak")}')
    check(cl.get('state') == 'on' and cl.get('mic') == ['44100'] and 'rate 44100' in part('kc-call'),
          f'phoned turned the call\'s sound on (`call on`); the output runs at 44.1 kHz (it ran at 22.05 kHz for the music just before) and the microphone at its rate ({cl.get("state")}, mic {cl.get("mic")})')
    check(abs(fdn - 500) < 2.5 and 9700 <= int(m.get('dn_peak', 0)) <= 10300 and dn_n == 5 * 44100,
          f'down: the 500 Hz the modem sends comes out of the output at 500 Hz ({fdn:.2f}) and its level (peak {m.get("dn_peak")} of 10000), 5 s of it')
    check(abs(fup - 1000) < 5 and 9000 <= int(m.get('up_peak', 0)) <= 10800 and 40004 <= up_n <= 40008,
          f'up: the microphone\'s 1000 Hz at 44.1 kHz reaches the modem at 1000 Hz ({fup:.2f}) and its level (peak {m.get("up_peak")}), {up_n} frames in 5 s of a clock 150 ppm fast')
    check(m.get('empty') == '0' and m.get('full') == '0' and m.get('badcfg') == '0' and m.get('unserved') == '0' and int(m.get('tx', 0)) > 0 and m.get('tx') == m.get('rx'),
          'the SAI2 model: set up as the modem\'s primary mode wants at every frame, the transmit FIFO never empty, the receive FIFO never full, every DMA request served, as many frames each way')
    dry = cl.get('dry', ['?', '?'])
    over = cl.get('over', ['?', '?'])
    ppm = [int(v) for v in cl.get('ppm', ['0', '0'])]
    pk = [int(v) for v in cl.get('peak', ['0', '0'])]
    check(9700 <= pk[0] <= 10300 and 9000 <= pk[1] <= 10800 and cl.get('sync') == ['early'] and cl.get('edge') == ['rise'],
          f'/dev/audioctl\'s meter: the loudest sample each way since the last read, {pk[0]} down and {pk[1]} up; the bit timing sync early, edge rise')
    c0 = callline('kc-call0')
    info(f'call line before the measure: {c0}')
    check(dry == c0.get('dry') == ['0', '0'] and over == c0.get('over') and over[1] == '0' and cl.get("errors") == ["0"] and 50 <= ppm[0] <= 250 and -250 <= ppm[1] <= -50,
          f'with the modem\'s clock 150 ppm fast: neither ring ran dry, nor over while measured '
          f'({over[0]} frames dropped at the start, while the output restarted at 44.1 kHz), no error; '
          f'each side\'s steering found the drift, within 100 ppm (down {ppm[0]:+d} ppm, up {ppm[1]:+d} ppm: the same clocks, seen from both ends)')

    mm = model('kc-mute')
    cm = callline('kc-mute')
    check(mm.get('up_peak') == '0' and int(mm.get('up_n', 0)) >= 8000 and int(mm.get('dn_peak', 0)) >= 9700 and cm.get('mute') == ['on'] and 'cmd AT+CMUT=1' in log,
          f'`phone mute on`: silence goes to the modem (up peak {mm.get("up_peak")} over {mm.get("up_n")} frames; `call mute on`, and AT+CMUT=1 asked of the modem), the other side still heard')

    data = open(outbin, 'rb').read()
    at, wavs = 0, {}
    for l in lines:
        f = re.fullmatch(r'kc-file (\w+) (\d+)', l)
        if f:
            path = os.path.join(where, f.group(1) + '.wav')
            open(path, 'wb').write(data[at:at + int(f.group(2))])
            at += int(f.group(2))
            wavs[f.group(1)] = Wav(path)
    mr, cr = model('kc-rec'), callline('kc-rec')
    fr = int(mr.get('up_x', 0)) / 2 / (int(mr.get('up_n', 1)) / (8000 * 1.00015))
    inl = next((l for l in part('kc-rec') if l.startswith('in ')), '')
    ine = next((l for l in part('kc-recend') if l.startswith('in ')), '')
    if check(sorted(wavs) == ['c1', 'c2'], f'two recordings made in the call read back ({sorted(wavs)})') is None and len(wavs) == 2:
        o1, h1 = wavs['c1'].tone(1000, 10000)
        o2, h2 = wavs['c2'].tone(1000, 10000)
        check(o2 and wavs['c2'].n == 66150 and abs(fr - 1000) < 5 and 9000 <= int(mr.get('up_peak', 0)) <= 10800 and int(mr.get('dn_peak', 0)) >= 9700 and cr.get('dry') == ['0', '0'] and ' readers 1 ' in inl and inl.split()[-1] == ine.split()[-1] == '1' and ine.startswith('in recording'),
              f'rec in the call: its own 1.5 s of the microphone ({h2}), while the call goes on both ways (up {fr:.1f} Hz at {mr.get("up_peak")}, down at {mr.get("dn_peak")}, never dry); one microphone started once for both, still running for the call after it')
        check(o1 and wavs['c1'].n == 66150, f'... and with the call muted the recording still hears the microphone ({h1})')
    nm, cn = model('kc-nomic'), callline('kc-nomic')
    check(nm.get('up_peak') == '0' and int(nm.get('up_n', 0)) >= 8000 and cn.get('dry') == ['0', '0'] and cn.get('state') == 'on' and any(' signal none ' in l for l in part('kc-nomic')),
          'nothing wired as the microphone: the call goes on, silence goes up in time, /dev/audioctl says `signal none`')

    d = model('kc-duck')
    p1 = int(d.get('dn_peak', 0))
    r = p1 / p0 if p0 else 0
    check(0.07 <= r <= 0.11, f'music under the call is turned down to duck 30 (a square law: 0.09): peak {p1} of {p0} alone ({r:.3f})')

    lt = model('kc-lat')
    dl, ul = int(lt.get('dlat_us', -1)), int(lt.get('ulat_us', -1))
    info(f'latency: down {dl} us, up {ul} us')
    check(10000 <= dl <= 45000 and 10000 <= ul <= 45000,
          f'latency: the modem\'s marker on the output\'s pin {dl / 1000:.1f} ms later, the microphone\'s at the modem {ul / 1000:.1f} ms later (10..45 ms each; the kit\'s clocks tick every 0.5 ms)')

    rel = part('kc-released')
    check(any(l.startswith('call off') for l in rel) or any(l.startswith('call off') for l in lines[lines.index('kc-kill'):lines.index('kc-released')] if 'kc-kill' in lines and 'kc-released' in lines), 'phoned killed in the call: its definition\'s release (`release: /dev/audioctl call off`) turned the call\'s sound off')
    ag = part('kc-again')
    check(any(re.match(r'phoned  state=running .* restarts=1 ', l) for l in ag) and any(l.startswith('call on') for l in ag),
          'phoned started again by the boot shell found the call and turned the sound on again')

    b = model('kc-bench')
    ins = int(b.get('bench', 0))
    info(f'cost: {ins} instructions a second of a call (call.ad: 8000 frames each way, 44.1 kHz out, the microphone at 44.1 kHz)')
    check(0 < ins < 12000000, f'a second of a call costs call.ad {ins} instructions: {ins / 6e6:.2f} % of 600 MHz (under 2 %)')

    e = model('kc-end')
    ce = callline('kc-end')
    check(bool(re.search(r'^pcm clock 0$', log, re.M)) and ce.get('state') == 'off' and e.get('clock') == '0',
          'hung up: the modem\'s clock stopped, phoned turned the call\'s sound off')
    print(f'{checks - fails} of {checks} checks passed')
    return fails


if __name__ == '__main__':
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
