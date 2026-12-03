#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""What the SAI model sent while the kit system test played its files
(tests/imxrt/kitsys.sh, the sound part of kitsys_session.sh).

    python3 -I tests/imxrt/audio_check.py CAPTURE SHELL_TXT [MP3REF_DIR]

CAPTURE is every frame the SAI3 model sent while `capture on`, 4 bytes
each (left, right, s16le).  The session ends each part with a line
"seg-NAME" and the model's counters ("... captured N"), so part NAME is
the frames between the previous count and N.  Checked per part:
  * the rate the clock registers make (the model's own arithmetic) is the
    file's, exactly;
  * the samples are the file's, bit for bit, from the first that is not
    silence (vol 100: gain 1), so nothing was lost, doubled, swapped or
    reordered at the DMA's half-buffer boundaries, the ring's wrap or the
    player's writes; for the resampled file, the tone's frequency;
  * each channel's tone has its own frequency (zero crossings);
  * a start begins with the MQS driver's DC ramp (0 V up to the middle);
  * the underrun part: both halves arrive whole, with silence between, and
    /dev/audioctl counts exactly one underrun;
  * the model saw no FIFO underflow, no request unserved, no frame sent
    with the SAI set up wrongly;
  * MP3 parts (seg-FILE.mp3, seg-FILE.mp3_tMS for play -t MS, seg-FILE.mp3_sPCT
    for play -s PCT: the number of frames and the tones' pitch): the samples
    against minimp3's own decode on the host (MP3REF_DIR/FILE.raw, made by
    tests/imxrt/mp3ref.c), bit for bit (or at least 90 dB SNR), from the end
    of the output's fade-in to the end of the file, and play's count of
    the frames it wrote.
Exit status: the number of failures.
"""
import math, os, re, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audio_gen  # noqa: E402

fails = 0
def ok(m): print('[audio] ok: ' + m)
def bad(m):
    global fails
    fails += 1
    print('[audio] FAIL: ' + m)


def freq(xs, rate):
    """Hz from the rising zero crossings of xs."""
    up = [i for i in range(1, len(xs)) if xs[i - 1] < 0 <= xs[i]]
    if len(up) < 3:
        return 0.0
    return (len(up) - 1) * rate / (up[-1] - up[0])


def sound(seg):
    """seg without the silence before and after it (and without the DC
    ramp of a start, which ends in the file's leading silence)."""
    a, b = 0, len(seg)
    while b > a and seg[b - 1] == (0, 0):
        b -= 1
    # the sound starts after the last stretch of 64 or more silent frames
    # (a tone has no such stretch inside; ramps and silences lie before it)
    run = 0
    for i in range(b):
        run = run + 1 if seg[i] == (0, 0) else 0
        if run >= 64:
            a = i
    while a < b and seg[a] == (0, 0):
        a += 1
    return seg[a:b]


def find(seg, want, n=16):
    """Where the frames want[0:n] start in seg, or -1."""
    head = want[:n]
    for i in range(0, len(seg) - n + 1):
        if seg[i] == head[0] and seg[i:i + n] == head:
            return i
    return -1


MP3REF = None
MP3_RATES = {'s44': 44100, 'm22v': 22050, 'm8': 8000, 'st48': 48000}
FADE = 1280             # the output's fade-in at a start: 4 blocks of 256 (and a block spare)


def snr(a, b):
    """dB of b over the difference a - b (both lists of frames)."""
    sig = sum(x * x + y * y for x, y in b) or 1
    err = sum((x - u) ** 2 + (y - v) ** 2 for (x, y), (u, v) in zip(a, b))
    return float('inf') if err == 0 else 10 * math.log10(sig / err)


def mp3_part(name, seg, fs, rem, txt):
    """An MP3 part (seg-FILE.mp3, or seg-FILE.mp3_tMS for play -t MS): the
    captured frames against minimp3's own decode on the host (mp3ref.c),
    from the end of the output's fade-in to the end of the file; and play's
    count of the frames it wrote, which with that shows the start is to
    the frame (a frame more or less would shift where the file ends)."""
    base, _, at = name.partition('_t')
    base, _, sp = base.partition('_s')
    stem = base[:-4]
    ms = int(at or 0)
    raw = open(os.path.join(MP3REF, stem + '.raw'), 'rb').read()
    ref = [struct.unpack_from('<hh', raw, i) for i in range(0, len(raw) - 3, 4)]
    rate = MP3_RATES[stem]
    if fs != rate or rem != 0:
        bad('%s: the clock registers make %d Hz + %d millionths, the file is %d Hz' % (name, fs, rem, rate))
    else:
        ok('%s: the clock registers make exactly %d Hz' % (name, fs))
    k = txt.find('\nseg-' + name + '\n')
    m = None
    for m in re.finditer(r'play: (\d+) frames', txt[:max(k, 0)]):
        pass
    if sp:
        # play -s PCT: WSOLA; as many frames as the speed says, the tones' pitch kept
        pct = int(sp)
        want_n = len(ref) * 100 / pct
        n = int(m.group(1)) if m else 0
        if abs(n - want_n) <= want_n * 0.02:
            ok('%s: play -s %d wrote %d frames for the file\'s %d (%.3f of them)' % (name, pct, n, len(ref), n / len(ref)))
        else:
            bad('%s: play -s %d wrote %d frames, want about %d' % (name, pct, n, want_n))
        nz = sound(seg)
        mid = nz[len(nz) // 5:len(nz) * 4 // 5]     # (not the encoder's delay: near-silence)
        fl = freq([f[0] for f in mid], rate)
        fr = freq([f[1] for f in mid], rate)
        wl, wr = {'st48': (660, 990)}.get(stem, (0, 0))
        if abs(fl - wl) < wl * 0.01 and abs(fr - wr) < wr * 0.01 and len(nz) > want_n * 0.9:
            ok('%s: the tones still %.1f Hz and %.1f Hz (the file\'s %d and %d): the pitch kept, %d frames of sound' % (name, fl, fr, wl, wr, len(nz)))
        else:
            bad('%s: tones %.1f Hz and %.1f Hz (want %d and %d), %d frames of sound' % (name, fl, fr, wl, wr, len(nz)))
        return
    off = ms * rate // 1000
    want = ref[off + FADE:]
    i = find(seg, want)
    got = seg[i:i + len(want)] if i >= 0 else []
    if i >= 0 and got == want and all(f == (0, 0) for f in seg[i + len(want):]):
        ok('%s: %d frames bit for bit against minimp3 (host), to the end of the file (SNR inf)' % (name, len(want)))
    elif i >= 0 and len(got) == len(want) and snr(got, want) >= 90:
        ok('%s: %d frames, SNR %.1f dB against minimp3 (host), %d differ' % (name, len(want), snr(got, want), sum(1 for a, b in zip(got, want) if a != b)))
    else:
        n = 0
        while i >= 0 and n < len(want) and i + n < len(seg) and seg[i + n] == want[n]:
            n += 1
        bad('%s: the reference decode was not found whole (start %d, %d of %d frames match%s)' % (name, i, n, len(want), (', SNR %.1f dB' % snr(got, want)) if got else ''))
    if m and int(m.group(1)) == len(ref) - off:
        ok('%s: play wrote %d frames, the reference\'s %d%s' % (name, int(m.group(1)), len(ref), (' less the %d before %d ms' % (off, ms)) if ms else ''))
    else:
        bad('%s: play wrote %s frames, want %d' % (name, m.group(1) if m else '?', len(ref) - off))


def main(argv):
    global MP3REF
    MP3REF = argv[3] if len(argv) > 3 else None
    cap = open(argv[1], 'rb').read()
    txt = open(argv[2], errors='replace').read()
    frames = [struct.unpack_from('<hh', cap, i) for i in range(0, len(cap) - 3, 4)]
    segs = re.findall(r'seg-(\S+)\s*\n\s*fs (\d+) rem (\d+) te (\d) mqs (\d) frames (\d+) empty (\d+) unserved (\d+) overflow (\d+) badcfg (\d+) dmairqs (\d+) irqs (\d+) fifoerr (\d+) dmaerr (\d+) captured (\d+)', txt)
    if not segs:
        bad('no parts found in the shell output')
        return fails
    ok('%d frames captured, %d parts: %s' % (len(frames), len(segs), ' '.join(s[0] for s in segs)))
    want = audio_gen.files()
    prev = 0
    for s in segs:
        name, fs, rem, te, mqs, nfr, empty, unserved, overflow, badcfg, dmairqs, irqs, fifoerr, dmaerr, captured = s
        fs, rem, captured = int(fs), int(rem), int(captured)
        seg = frames[prev:captured]
        prev = captured
        info = '%s: %d frames, fs %d' % (name, len(seg), fs)
        if int(mqs) != 1:
            bad(info + ': the SAI / GPR2 / clock gates are not set up for MQS')
        if int(empty) or int(unserved) or int(overflow) or int(badcfg) or int(fifoerr) or int(dmaerr):
            bad(info + ': model errors: FIFO empty %s, unserved %s, overflow %s, bad set-up %s, FIFO errors %s, DMA errors %s' % (empty, unserved, overflow, badcfg, fifoerr, dmaerr))
        else:
            ok(info + ': the FIFO never ran empty, every DMA request served (%s DMA interrupts so far)' % dmairqs)
        if name == 'underrun':
            raw = want['part1.raw'][0] + want['part2.raw'][0]
            exp = [struct.unpack_from('<hh', raw, i) for i in range(0, len(raw), 4)]
            half = len(exp) // 2
            # the first half after the fade-in of the output's start (4 blocks)
            i1 = find(seg, exp[1024:half]) - 1024
            i2 = find(seg, exp[half:]) if i1 >= 0 else -1
            if i1 >= 0 and seg[i1 + 1024:i1 + half] == exp[1024:half] and i2 > i1 + half and seg[i2:i2 + half] == exp[half:] and all(f == (0, 0) for f in seg[i1 + half:i2]):
                ok('underrun: both halves whole (the first after its fade-in), %d frames of silence between them (%.0f ms)' % (i2 - i1 - half, (i2 - i1 - half) * 1000.0 / 44100))
            else:
                bad('underrun: the halves were not found whole (at %d, %d)' % (i1, i2))
            m = re.search(r'seg-underrun\s*\n.*\n(?:.*\n)*?underruns (\d+) silence (\d+)', txt)
            if m and int(m.group(1)) == 1 and int(m.group(2)) > 0:
                ok('underrun: /dev/audioctl counts 1 underrun, %s frames of silence' % m.group(2))
            else:
                bad('underrun: /dev/audioctl says %s' % (str(m.groups()) if m else 'nothing'))
            continue
        if name == 'sine-marker.wav':
            # the output started in this part: the DC ramp first
            r = seg[:4608]
            if r and r[0] == (-32768, -32768) and all(f[0] == f[1] for f in r) and all(r[i][0] <= r[i + 1][0] for i in range(len(r) - 1)) and -100 < r[-1][0] < 0 and seg[4608] == (0, 0):
                ok('sine-marker: the output began with the DC ramp: 4608 frames from -32768 (0 V) up to %d, then silence' % r[-1][0])
            else:
                bad('sine-marker: no DC ramp at the start (%s ... %s)' % (r[:2], r[-2:]))
        if '.mp3' in name:
            mp3_part(name, seg, fs, rem, txt)
            continue
        blob, exp, rate = want[name]
        if fs != rate or rem != 0:
            bad('%s: the clock registers make %d Hz + %d millionths, the file wants %d' % (name, fs, rem, rate))
        else:
            ok('%s: the clock registers make exactly %d Hz' % (name, fs))
        if exp is not None:
            body = exp
            k = 0
            while k < len(body) and body[k] == (0, 0):
                k += 1
            body = body[k:]
            while body and body[-1] == (0, 0):
                body = body[:-1]
            i = find(seg, body)
            if i >= 0 and seg[i:i + len(body)] == body:
                ok('%s: all %d frames of the file, bit for bit, in order, from frame %d of the part' % (name, len(body), i))
            else:
                n = 0
                if i >= 0:
                    while n < len(body) and i + n < len(seg) and seg[i + n] == body[n]:
                        n += 1
                bad('%s: the file\'s frames were not found whole (start %d, %d frames match of %d)' % (name, i, n, len(body)))
            nz = sound(seg)
            fl = freq([f[0] for f in nz], rate)
            fr = freq([f[1] for f in nz], rate)
            print('[audio]   %s: tones measured left %.1f Hz, right %.1f Hz' % (name, fl, fr))
        else:
            nz = sound(seg)
            fl = freq([f[0] for f in nz], rate)
            same = all(f[0] == f[1] for f in nz)
            if abs(fl - 1000) < 5 and same and len(nz) > rate // 3:
                ok('%s: resampled to %d Hz: a %.1f Hz tone (the file\'s 1000 Hz), both channels the same, %d frames' % (name, rate, fl, len(nz)))
            else:
                bad('%s: resampled: %.1f Hz, channels equal %s, %d frames' % (name, fl, same, len(nz)))
        if name == 'sine-marker.wav':
            seg_nz = sound(seg)
            # the sine part: after the marker
            sl = [f[0] for f in seg_nz[4096:4096 + 44100]]
            sr = [f[1] for f in seg_nz[4096:4096 + 44100]]
            fl, fr = freq(sl, fs), freq(sr, fs)
            if abs(fl - 1000) < 1 and abs(fr - 441) < 1:
                ok('sine-marker: left %.2f Hz, right %.2f Hz: the channels where they belong' % (fl, fr))
            else:
                bad('sine-marker: left %.2f Hz, right %.2f Hz (want 1000, 441)' % (fl, fr))
        if name == 'adpcm.wav':
            if abs(fl - 700) < 2 and abs(fr - 1300) < 2:
                ok('adpcm: left %.1f Hz, right %.1f Hz' % (fl, fr))
            else:
                bad('adpcm: left %.1f Hz, right %.1f Hz (want 700, 1300)' % (fl, fr))
    st = re.findall(r'play: (/sd/music/\S+): (.*)\n\s*play-status (\d+)', txt)
    if [(a, c) for a, b, c in st] == [('/sd/music/bad-24bit.wav', '1'), ('/sd/music/none.wav', '1')] and 'only 8- and 16-bit' in st[0][1]:
        ok('play refuses a 24-bit file and a missing one, status 1: ' + '; '.join(b for a, b, c in st))
    else:
        bad('play\'s refusals: %s' % str(st))
    if 'echo: audio: rate 8000..48000' in txt:
        ok('/dev/audioctl refuses rate 96000 with its range')
    else:
        bad('/dev/audioctl took rate 96000')
    m = re.search(r'idle-check\s*\nstate (\w+)', txt)
    if m and m.group(1) == 'off':
        ok('the output is off again after the idle time (state off)')
    else:
        bad('the output did not go off after the idle time: %s' % (m.group(1) if m else '?'))
    print('[audio] %d failures' % fails)
    return fails


if __name__ == '__main__':
    sys.exit(main(sys.argv))
