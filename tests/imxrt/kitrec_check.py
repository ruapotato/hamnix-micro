#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""kitrec_check.py SHELL_TXT OUT_BIN DIR

The checks of tests/imxrt/kitrec.sh: recording on the kit (docs/audio.md
A.12), emulator only.  OUT_BIN is what /dev/model/out was given: the files
one after the other, their names and sizes on the console (kr-file); they
are written to DIR/NAME.wav and opened with Python's wave module."""
import array
import os
import re
import sys
import wave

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


class Wav:
    def __init__(self, path):
        w = wave.open(path)
        self.ch, self.rate, self.width, self.n = w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes()
        d = array.array('h', w.readframes(self.n))
        if sys.byteorder == 'big':
            d.byteswap()
        self.l = d[0::self.ch]
        self.r = d[1::2] if self.ch == 2 else self.l
        self.size = os.path.getsize(path)

    def tone(self, hz, level, tol=0.03):
        """The channel is a sine of hz at `level` from its first sample to
        its last: by its zero crossings, its peak after the first 0.1 s, and no step
        bigger than such a sine has (nothing lost, doubled or late)."""
        x = self.l
        k0 = self.rate // 10
        if len(x) < 2 * k0:
            return False, 'short'
        up = [i + x[i] / (x[i] - x[i + 1]) for i in range(len(x) - 1) if x[i] < 0 <= x[i + 1]]
        f = (len(up) - 1) * self.rate / (up[-1] - up[0]) if len(up) > 2 else 0
        pk = max(abs(v) for v in x[k0:])
        jump = max(abs(x[i + 1] - x[i]) for i in range(len(x) - 1))
        lim = level * (2 * 3.1416 * hz / self.rate * 1.05 + 0.0245)      # (0.0245: the model's sine table's step)
        ok = abs(f - hz) < hz * 0.0005 and abs(pk - level) <= level * tol and jump <= lim
        return ok, f'{f:.3f} Hz, peak {pk}, largest step {jump} of {lim:.0f}'


def main(shell, outbin, where):
    lines = [l.rstrip() for l in open(shell, errors='replace').read().split('\n')]
    data = open(outbin, 'rb').read()
    wavs, raw = {}, {}
    at = 0
    for l in lines:
        m = re.fullmatch(r'kr-file (\w+) (\d+)', l)
        if m:
            raw[m.group(1)] = data[at:at + int(m.group(2))]
            at += int(m.group(2))
    check(at == len(data) and len(raw) == 12, f'{len(raw)} recordings read back from the card, {at} bytes, all of them out of the emulator ({len(data)})')
    for name, d in raw.items():
        path = os.path.join(where, name + '.wav')
        open(path, 'wb').write(d)
        if name != 'r4':                # (killed: looked at below)
            try:
                wavs[name] = Wav(path)
            except Exception as e:      # noqa: BLE001 (a broken file is a failed check)
                check(False, f'{name}.wav: Python\'s wave module cannot read it: {e}')
                return fails

    def part(a, n=60):
        """the lines after the one that is `a`, to the next prompt or kr- line"""
        if a not in lines:
            check(False, f'the session never said {a}')
            return []
        i = lines.index(a) + 1
        out = []
        for l in lines[i:i + n]:
            if l.startswith('mark-') or l.startswith('kr-') or l.startswith('hamsh$'):
                break
            out.append(l)
        return out

    def words(a, start):
        for l in part(a):
            if l.startswith(start + ' '):
                w = l.split()
                return dict(zip(w[len(start.split()):][0::2], w[len(start.split()):][1::2]))
        return {}

    def dev(a):
        """audioctl's microphone line: {'state': 'recording', 'rate': ...}"""
        for l in part(a):
            m = re.match(r'in (\w+) (.*)$', l)
            if m:
                w = m.group(2).split()
                return dict(zip(w[0::2], w[1::2]), state=m.group(1))
        return {}

    def model(a):
        return words(a, 'clock') and {**words(a, ''), **{k: v for l in part(a) if l.startswith('clock ') for k, v in zip(l.split()[0::2], l.split()[1::2])}}

    def ext(a):
        for l in part(a):
            if l.startswith('ExtArenaFree:'):
                return int(l.split()[1])
        return -1

    d0 = dev('kr-idle')
    check(d0.get('state') == 'off' and d0.get('starts') == '0' and model('kr-idle').get('mframes') == '0',
          f'before anybody records the microphone is off and has never run ({d0})')

    w = wavs['r1']
    ok, how = w.tone(1000, 10000)
    d = dev('kr-r1 0')
    m = model('kr-r1 0')
    check(w.ch == 1 and w.rate == 44100 and w.width == 2 and w.n == 88200 and w.size == 44 + 176400,
          f'rec -t 2: a WAV a PC reads: {w.ch} channel, {w.rate} Hz, {8 * w.width} bits, {w.n} frames (2 s to the frame), {w.size} bytes')
    check(ok, f'... the microphone model\'s 1000 Hz tone at its level, whole: {how}')
    check(any(re.fullmatch(r'rec: /sd/r1.wav: 2\.000 s, 44100 Hz mono, peak (99|100)\d\d of 32767', l) for l in lines), '... rec says so')
    mf = int(m.get('mframes', 0))
    check(d.get('state') == 'off' and d.get('starts') == '1' and m.get('mic') == '0' and 88200 + 2205 <= mf <= 88200 + 2205 + 3 * 1024 and d.get('overruns') == '0',
          f'... the microphone ran for it alone ({mf} frames: the 2 s, 50 ms of waking up, a little) and is off again')

    p = model('kr-play')
    f = int(p.get('dn_x', 0)) / 2 / (int(p.get('dn_n', 1)) / 44100)
    check(p.get('dn_n') == '44100' and abs(f - 1000) < 2 and 9700 <= int(p.get('dn_peak', 0)) <= 10300 and 'play: 88200 frames, 2.0 s' in lines,
          f'play plays it: 88200 frames, {f:.1f} Hz at peak {p.get("dn_peak")} at the output (volume 100)')

    w = wavs['r2']
    ok, how = w.tone(1000, 2500, 0.05)
    check('kr-r2 0' in lines and w.ch == 2 and w.rate == 16000 and w.n == 24000 and w.l == w.r and ok,
          f'rec -2 -r 16000 -t 1.5 at gain 20 (a quarter of gain 40): stereo, both channels the same, {w.n} frames: {how}')
    g = lines.index('kr-gain') if 'kr-gain' in lines else 0
    check(lines[g - 1] == 'echo: audio: gain 0..100' and any(l.startswith('usage: rec ') for l in part('kr-gain')) and 'rec: -r 8000..48000' in part('kr-gain') and 'x.wav' not in part('kr-gain'),
          'gain 101, rec -t 0 and rec -r 7000 are refused, no file made')

    w = wavs['r3']
    ok, how = w.tone(1000, 10000)
    d = dev('kr-r3')
    say3 = next((l for l in lines if l.startswith('rec: /sd/r3.wav: ')), '')
    m3 = re.match(r'rec: /sd/r3.wav: (\d+)\.(\d{3}) s, 44100 Hz mono', say3)
    check(bool(m3) and w.size == 44 + 2 * w.n and w.n > 0 and w.n * 1000 // 44100 == int(m3.group(1) + m3.group(2)) and ok and d.get('state') == 'off',
          f'Ctrl-C: rec ends with a whole file ({w.n} frames, as its header and rec say: {say3[17:]}), {how}; the microphone off')

    k0, k1 = dev('kr-kill0'), dev('kr-kill1')
    e0, ek, e1 = ext('kr-idle'), ext('kr-kill0'), ext('kr-kill1')
    check(k0.get('state') == 'recording' and k0.get('readers') == '1' and k1.get('state') == 'off' and k1.get('readers') == '0' and model('kr-kill1').get('mic') == '0' and e1 == e0 and ek <= e0 - 64,
          f'a recorder killed: the microphone off, its 64 KB ring given back (program memory {e0} KB free before, {ek} while it recorded, {e1} after)')
    h = raw['r4'][:44]
    n4 = (len(raw['r4']) - 44) // 2
    pl = [l for l in lines if re.match(r'play: \d+ frames', l)]
    check(h[:4] == b'RIFF' and h[40:44] == (0x7FFFFFFF - 36).to_bytes(4, 'little') and n4 > 4000 and f'play: {n4} frames' in ' '.join(pl) and 'kr-r4play 0' in lines,
          f'... its file, whose header still says "to the end", plays as far as it was written ({n4} frames)')

    w = wavs['r13']
    ok, how = w.tone(1000, 10000)
    check('kr-full 1' in lines and any('cannot write it all' in l for l in lines) and w.size == 44 + 2 * w.n and w.n > 44100 and ok and dev('kr-fullend').get('state') == 'off',
          f'the card full: said, status 1, and the file is whole as far as it goes ({w.n} frames: {how}); the microphone off')

    two = dev('kr-two')
    a, b = wavs['r5'], wavs['r6']
    oa, ha = a.tone(1000, 10000)
    ob, hb = b.tone(1000, 9940)
    check(two.get('readers') == '2' and a.n == 52920 and a.rate == 44100 and oa and b.n == 19200 and b.rate == 16000 and ob and int(dev('kr-twoend').get('starts', 0)) == int(two.get('starts', -1)),
          f'two recorders at once, 44100 and 16000 Hz, one microphone running: each has the whole tone at its rate ({ha}; {hb})')
    check('kr-third 1' in lines and 'rec: audio: two programs record already' in lines and 'r7.wav' not in part('kr-twoend'),
          'a third is refused, with the reason, and leaves no file')

    ov = next((l for l in lines if re.fullmatch(r'kr-over \d+', l)), 'kr-over ?')
    r1, r2, d1, d3 = words(ov, 'reader'), words('kr-over2 163840', 'reader'), dev(ov), dev('kr-over3')
    r1 = r1 or {}
    rd = next((dict(zip(l.split()[2:][0::2], l.split()[2:][1::2])) for l in part(ov) if l.startswith('reader ')), {})
    rd2 = next((dict(zip(l.split()[2:][0::2], l.split()[2:][1::2])) for l in part('kr-over2 163840') if l.startswith('reader ')), {})
    made = int(model(ov).get('mframes', 0)) - int(model('kr-over0').get('mframes', 0))
    acc = int(rd.get('read', 0)) + int(rd.get('queued', 0)) + int(rd.get('lost', 0))
    check(ov == 'kr-over 400' and rd.get('read') == '100' and rd.get('queued') == '32768' and int(rd.get('lost', 0)) > 1000 and 2205 <= made - acc <= 2205 + 4 * 128 and d1.get('overruns') == '1',
          f'a reader that stops reading: its ring keeps its 32768 frames, what comes after is lost and counted ({rd.get("lost")}, one overrun); of the {made} frames the microphone made, all but its waking up are accounted for ({made - acc})')
    check(rd2.get('overruns') == '1' and rd2.get('lost') == rd.get('lost') and rd2.get('read') == str(100 + 40960) and d3.get('state') == 'off' and model('kr-over3').get('mic') == '0',
          f'... it reads on where it was (40960 frames more), loses no more, and closed the microphone is off ({rd2})')

    def rate_streams(a):
        ls_ = part(a)
        return next((l.split()[1] for l in ls_ if l.startswith('rate ')), ''), next((l for l in ls_ if l.startswith('stream ')), '')

    m0, m1 = rate_streams('kr-mus0'), rate_streams('kr-mus1')
    w = wavs['r8']
    ok, how = w.tone(1000, 10000)
    mus = next((l for l in part('kr-mus2') if l.startswith('played ')), '')
    au = next((l for l in part('kr-mus1') if l.startswith('fs ')), '')
    check(m0[0] == '22050' and m1[0] == '44100' and ' rate 22050 ' in m1[1] and ' state playing ' in m1[1] and ' underruns 0 ' in m1[1] and ok and w.n == 44100 and ' empty 0 unserved 0 overflow 0 ' in au,
          f'a recording begun under music at 22050 Hz: the output started again at 44100, the music goes on resampled, without an underrun, and the recording is whole ({how})')
    check('underruns 0 silence 0' in part('kr-mus2'), f'... and the music played to its end ({mus})')

    w = wavs['r14']
    ok, how = w.tone(1000, 10000)
    c0, c1, c2 = dev('kr-call0'), dev('kr-call1'), dev('kr-call2')
    cl = next((l for l in part('kr-call1') if l.startswith('call on ')), '')
    check(w.rate == 48000 and w.n == 96000 and ok and ' mic 48000 ' in cl and 'rate 48000' in part('kr-call1') and c0.get('starts') == c1.get('starts') == c2.get('starts') and c2.get('state') == 'off',
          f'a call\'s sound on and off under a recording: the call takes the same microphone and the output joins its clock at 48000 Hz, the recording is whole ({how}), the microphone never restarted')

    check('4002' in lines and dev('kr-redir').get('state') == 'off', 'head -c 4002 < /dev/audio (no open file of its own, and not whole frames): 4002 bytes, and the microphone is found free after it')
    check('30000' in lines and dev('kr-pipe').get('state') == 'off', 'cat /dev/audio | head -c 30000: 30000 bytes, cat ended by its pipe, the microphone off')

    w = wavs['r9']
    nosig = [i for i, l in enumerate(lines) if l.startswith('rec: the microphone gives no signal')]
    q = lines.index('kr-quiet 0') if 'kr-quiet 0' in lines else -1
    n0 = lines.index('kr-none 0') if 'kr-none 0' in lines else -1
    check(n0 >= 0 and w.n == 44100 and max(w.l) == 0 and min(w.l) == 0 and len(nosig) == 1 and nosig[0] < n0 < q,
          'no microphone wired: rec records its second of silence, ends, and says the microphone gives no signal; in a quiet room (the last bit\'s noise) it does not')
    st = lines.index('kr-stall 1') if 'kr-stall 1' in lines else 0
    check(st > 0 and any("rec: audio: the microphone's interface gives no samples" == l for l in lines[:st]) and 'r11.wav' not in part('kr-stall 1') and dev('kr-stall 1').get('state') == 'off' and 'kr-after 0' in lines,
          'the interface\'s clock standing still: rec gives up after a second with the reason, no file; the next recording works')

    w = wavs['r15']
    ok, how = w.tone(1000, 10000)
    s0, s1, cm = dev('kr-slow0'), dev('kr-slow 0'), words('kr-slow 0', 'slow')
    i0 = lines.index('kr-slow0') if 'kr-slow0' in lines else 0
    i1 = lines.index('kr-slow 0') if 'kr-slow 0' in lines else 0
    said = [l for l in lines[i0:i1] if 'frames lost' in l]
    check(i1 > i0 and cm.get('left') == '0' and int(cm.get('waited', 0)) == 1600 and int(s1.get('overruns', 0)) == int(s0.get('overruns', -9)) and w.n == 44100 and ok and not said and s1.get('state') == 'off',
          f'the card busy for {cm.get("waited")} ms while rec makes its file, twice what the driver\'s own ring holds: the ring rec asked for holds it, no overrun, the recording whole ({w.n} frames: {how})')
    w = wavs['r16']
    ok, how = w.tone(1000, 10000)
    s2, cm = dev('kr-slower 0'), words('kr-slower 0', 'slow')
    i2 = lines.index('kr-slower 0') if 'kr-slower 0' in lines else 0
    said = [l for l in lines[i1:i2] if 'frames lost' in l]
    check(i2 > i1 and cm.get('left') == '0' and int(cm.get('waited', 0)) == 1600 + 8000 and int(s2.get('overruns', 0)) == int(s1.get('overruns', -9)) + 1 and w.n == 44100 and ok and not said and s2.get('state') == 'off',
          f'the card busy for 8 s while rec makes its file (the ring overran once meanwhile): the recording begins after it, whole ({w.n} frames: {how}), and rec says nothing of frames lost ({said})')

    for r, top in (('44100', 7), ('16000', 7)):
        ins = int(model('kr-bench-' + r).get('bench', 0))
        info(f'cost: {ins} instructions a second of recording, a reader at {r} Hz (the microphone at 44100)')
        check(0 < ins < top * 1000000, f'the interrupt\'s work with a reader at {r}: {ins / 6e6:.2f} % of 600 MHz (under {top / 6:.1f} %)')
    e = dev('kr-end')
    m = model('kr-end')
    check(e.get('state') == 'off' and e.get('readers') == '0' and e.get('errors') == '0' and ext('kr-end') == e0 and m.get('mfull') == '0' and m.get('munserved') == '0' and m.get('mbadcfg') == '0',
          f'at the end: the microphone off, every ring given back, SAI1\'s FIFO never full, every request served ({e})')
    print(f'{checks - fails} of {checks} checks passed')
    return fails


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
