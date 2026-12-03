#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""The MP3 files of the kit system test (tests/imxrt/kitsys.sh).

    python3 -I tests/imxrt/mp3_gen.py OUTDIR

The sounds are made here (tones, clicks for short blocks, noise) and
encoded by the host's ffmpeg with libmp3lame when it has one; otherwise
the checked-in vectors in tests/imxrt/mp3vec/ are used (made the same way
on 2026-12-02; synthetic sounds, no third-party material).  The ID3v2 tags
are written here, not by the encoder.  Writes into OUTDIR:

  mp3/s44.mp3     44.1 kHz joint stereo 128 kbps CBR, 1.5 s: left 1000 Hz,
                  right 441 Hz, clicks; ID3 title "Stereo Tone", artist
                  "Hamnix Tests"
  mp3/m22v.mp3    22.05 kHz mono VBR (a Xing header), 1.5 s: 300 Hz, noise
                  bursts (MPEG-2)
  mp3/m8.mp3      8 kHz mono 16 kbps, 1 s: 500 Hz (MPEG-2.5)
  mp3/st48.mp3    48 kHz plain stereo 160 kbps, 1 s: 660 / 990 Hz
  books/Short Stories/1 Opening.mp3, 2 Middle.mp3, 10 End.mp3
                  8 kHz mono 8 kbps, 40 s each: 400, 600, 800 Hz with a
                  1 s beep pattern (a book of three chapters, in natural
                  order 1, 2, 10)
  books/One File.mp3
                  8 kHz mono 8 kbps, 120 s; ID3 title "One File Book",
                  artist "Test Reader", three CHAP frames (0, 40, 80 s:
                  "Part One", "Part Two", "Part Three")
  music/Tone mp3.mp3  a copy of m8.mp3 (the Music app lists MP3s)
"""
import math, os, shutil, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
VEC = os.path.join(HERE, 'mp3vec')


def wav(path, rate, chans, frames):
    with open(path, 'wb') as f:
        data = b''.join(struct.pack('<' + 'h' * chans, *fr) for fr in frames)
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVEfmt ' +
                struct.pack('<IHHIIHH', 16, 1, chans, rate, rate * chans * 2, chans * 2, 16) +
                b'data' + struct.pack('<I', len(data)) + data)


def tone(rate, secs, hz, amp=8000, click_every=0, noise_every=0):
    out = []
    seed = 12345
    for i in range(int(rate * secs)):
        v = amp * math.sin(2 * math.pi * hz * i / rate)
        if click_every and i % click_every < 40:
            v += 12000 if (i // 4) % 2 else -12000
        if noise_every and i % noise_every < rate // 20:
            seed = (seed * 1103515245 + 12345) & 0x7fffffff
            v += ((seed >> 8) % 16000) - 8000
        out.append(max(-32768, min(32767, int(v))))
    return out


def chapter(rate, secs, hz):
    """A tone, beeping: 0.8 s on, 0.2 s off (so seconds can be counted)."""
    out = []
    for i in range(int(rate * secs)):
        on = (i % rate) < rate * 8 // 10
        out.append(int(6000 * math.sin(2 * math.pi * hz * i / rate)) if on else 0)
    return out


def have_lame():
    try:
        r = subprocess.run(['ffmpeg', '-hide_banner', '-encoders'], capture_output=True, text=True)
        return 'libmp3lame' in r.stdout
    except OSError:
        return False


def enc(src, dst, args):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-c:a', 'libmp3lame', '-id3v2_version', '0',
                    '-write_xing', '1'] + args + [dst], check=True)


def syncsafe(n):
    return bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127])


def frame(fid, body):
    return fid.encode() + struct.pack('>I', len(body)) + b'\0\0' + body


def text(fid, s):
    return frame(fid, b'\3' + s.encode() + b'\0')


def id3(frames):
    body = b''.join(frames)
    return b'ID3\3\0\0' + syncsafe(len(body)) + body


def chap(eid, start, end, title):
    return frame('CHAP', eid.encode() + b'\0' + struct.pack('>IIII', start, end, 0xffffffff, 0xffffffff) +
                 text('TIT2', title))


def tagged(src, dst, frames):
    with open(dst, 'wb') as f:
        f.write(id3(frames) + open(src, 'rb').read())


def main(out):
    lame = have_lame()
    for d in ('mp3', 'books/Short Stories', 'music'):
        os.makedirs(os.path.join(out, d), exist_ok=True)
    t = tempfile.mkdtemp()
    p = lambda *a: os.path.join(out, *a)
    if lame:
        l = tone(44100, 1.5, 1000, click_every=11025)
        r = tone(44100, 1.5, 441, click_every=11025)
        wav(t + '/s44.wav', 44100, 2, zip(l, r))
        enc(t + '/s44.wav', t + '/s44.mp3', ['-b:a', '128k'])
        wav(t + '/m22.wav', 22050, 1, [(v,) for v in tone(22050, 1.5, 300, noise_every=5000)])
        enc(t + '/m22.wav', t + '/m22v.mp3', ['-q:a', '5'])
        wav(t + '/m8.wav', 8000, 1, [(v,) for v in tone(8000, 1, 500)])
        enc(t + '/m8.wav', t + '/m8.mp3', ['-b:a', '16k'])
        wav(t + '/st48.wav', 48000, 2, zip(tone(48000, 1, 660), tone(48000, 1, 990)))
        enc(t + '/st48.wav', t + '/st48.mp3', ['-b:a', '160k', '-joint_stereo', '0'])
        for hz, secs, name in ((400, 40, 'c1'), (600, 40, 'c2'), (800, 40, 'c3'), (500, 120, 'one')):
            if name == 'one':
                s = chapter(8000, 40, 400) + chapter(8000, 40, 600) + chapter(8000, 40, 800)
            else:
                s = chapter(8000, secs, hz)
            wav(t + '/' + name + '.wav', 8000, 1, [(v,) for v in s])
            enc(t + '/' + name + '.wav', t + '/' + name + '.mp3', ['-b:a', '8k'])
        src = t
    else:
        print('mp3_gen: no ffmpeg with libmp3lame: the checked-in vectors (%s)' % VEC)
        src = VEC
        # the books from the one-second chapter tones, repeated (frames of
        # an MP3 can follow each other; the bit reservoir is wrong for a
        # frame or two at each join, which the tests do not look at)
        for name, n in (('c1', 40), ('c2', 40), ('c3', 40)):
            open(t + '/' + name + '.mp3', 'wb').write(open(os.path.join(VEC, 'tone-' + name + '.mp3'), 'rb').read() * n)
        open(t + '/one.mp3', 'wb').write(open(t + '/c1.mp3', 'rb').read() + open(t + '/c2.mp3', 'rb').read() +
                                         open(t + '/c3.mp3', 'rb').read())
    tagged(os.path.join(src, 's44.mp3'), p('mp3', 's44.mp3'), [text('TIT2', 'Stereo Tone'), text('TPE1', 'Hamnix Tests')])
    for n in ('m22v', 'm8', 'st48'):
        shutil.copy(os.path.join(src, n + '.mp3'), p('mp3', n + '.mp3'))
    shutil.copy(os.path.join(src, 'm8.mp3'), p('music', 'Tone mp3.mp3'))
    bsrc = t                            # the books are made in t either way
    for n, name in (('c1', '1 Opening'), ('c2', '2 Middle'), ('c3', '10 End')):
        shutil.copy(os.path.join(bsrc, n + '.mp3'), p('books', 'Short Stories', name + '.mp3'))
    tagged(os.path.join(bsrc, 'one.mp3'), p('books', 'One File.mp3'),
           [text('TIT2', 'One File Book'), text('TPE1', 'Test Reader'),
            chap('ch1', 0, 40000, 'Part One'), chap('ch2', 40000, 80000, 'Part Two'),
            chap('ch3', 80000, 120000, 'Part Three')])
    if lame and os.environ.get('MP3_GEN_VECTORS'):
        # (re)make the checked-in vectors: MP3_GEN_VECTORS=1
        os.makedirs(VEC, exist_ok=True)
        for n in ('s44', 'm22v', 'm8', 'st48'):
            shutil.copy(os.path.join(t, n + '.mp3'), os.path.join(VEC, n + '.mp3'))
        for name, hz in (('c1', 400), ('c2', 600), ('c3', 800)):
            wav(t + '/v' + name + '.wav', 8000, 1, [(v,) for v in chapter(8000, 1, hz)])
            enc(t + '/v' + name + '.wav', os.path.join(VEC, 'tone-' + name + '.mp3'), ['-b:a', '8k', '-write_xing', '0'])
    shutil.rmtree(t)
    print('mp3_gen: %s (%s)' % (out, 'encoded by ffmpeg/libmp3lame' if lame else 'checked-in vectors'))


if __name__ == '__main__':
    main(sys.argv[1])
