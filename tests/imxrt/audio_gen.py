#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""The sound files of the kit system test (tests/imxrt/kitsys.sh), and what
playing each must put out (tests/imxrt/audio_check.py imports this).

    python3 -I tests/imxrt/audio_gen.py OUTDIR

writes into OUTDIR:
  sine-marker.wav  44100 Hz 16-bit stereo: 2048 frames of silence (the
                   output's fade-in at a start lies in them), a marker of
                   4096 frames whose every sample is different (left
                   1 + 7k, right -(1 + 5k): any frame lost, doubled or
                   swapped shows), a second of sine (left 1000 Hz, right
                   441 Hz: the channels cannot be confused), 256 frames of
                   silence
  adpcm.wav        44100 Hz IMA ADPCM stereo, blocks of 1024 bytes (1017
                   samples a channel), 1 s: left 700 Hz, right 1300 Hz
  low-8bit.wav     22050 Hz 8-bit mono, 2048 frames of silence, 0.5 s of 500 Hz
  high-96k.wav     96000 Hz 16-bit mono, 4096 frames of silence, 0.5 s of
                   1000 Hz (resampled to 48000)
  bad-24bit.wav    a 24-bit file (refused)
  A long tone.wav  22050 Hz 8-bit mono, 8 s of 330 Hz, and
  Ab tone.wav      16000 Hz 8-bit mono, 12 s of 440 Hz (the Music app's test:
                   long file names, the first two of the list)
  part1.raw, part2.raw  0.25 s each of raw s16le stereo 44100 Hz (left
                   613 Hz, right 907 Hz), for an underrun between them
The IMA ADPCM encoder and decoder below are written from the IMA's
published algorithm (the step and index tables are the standard ones).
"""
import math, os, struct, sys

STEP = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
        50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
        253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
        1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327,
        3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487,
        12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767]
INDEX = [-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8]


def clamp16(v):
    return max(-32768, min(32767, v))


def ima_step(pred, idx, nib):
    step = STEP[idx]
    d = step >> 3
    if nib & 1: d += step >> 2
    if nib & 2: d += step >> 1
    if nib & 4: d += step
    pred = clamp16(pred - d if nib & 8 else pred + d)
    idx = max(0, min(88, idx + INDEX[nib]))
    return pred, idx


def ima_encode_sample(pred, idx, s):
    step = STEP[idx]
    diff = s - pred
    nib = 0
    if diff < 0:
        nib = 8
        diff = -diff
    if diff >= step: nib |= 4; diff -= step
    if diff >= step >> 1: nib |= 2; diff -= step >> 1
    if diff >= step >> 2: nib |= 1
    pred, idx = ima_step(pred, idx, nib)
    return nib, pred, idx


def ima_encode(ch_samples, block_align):
    """-> (bytes, samples_per_block, decoded frames as [(l, r)...])"""
    nch = len(ch_samples)
    spb = (block_align - 4 * nch) * 8 // (4 * nch) + 1
    n = len(ch_samples[0])
    out = bytearray()
    dec = []
    idx = [0] * nch
    pos = 0
    while pos < n:
        cnt = min(spb, n - pos)
        hdr = bytearray()
        pred = [0] * nch
        for c in range(nch):
            pred[c] = ch_samples[c][pos]
            hdr += struct.pack('<hBB', pred[c], idx[c], 0)
        frames = [[pred[c] for c in range(nch)]]
        nibs = [[] for _ in range(nch)]
        for k in range(1, cnt):
            fr = []
            for c in range(nch):
                nib, pred[c], idx[c] = ima_encode_sample(pred[c], idx[c], ch_samples[c][pos + k])
                nibs[c].append(nib)
                fr.append(pred[c])
            frames.append(fr)
        body = bytearray()
        if nch == 1:
            ns = nibs[0] + [0] * ((-len(nibs[0])) % 2)
            for i in range(0, len(ns), 2):
                body.append(ns[i] | (ns[i + 1] << 4))
        else:
            for c in range(nch):
                nibs[c] += [0] * ((-len(nibs[c])) % 8)
            for g in range(0, len(nibs[0]), 8):
                for c in range(nch):
                    s8 = nibs[c][g:g + 8]
                    for i in range(0, 8, 2):
                        body.append(s8[i] | (s8[i + 1] << 4))
        blk = hdr + body
        out += blk
        for fr in frames:
            dec.append((fr[0], fr[-1]))
        pos += cnt
    return bytes(out), spb, dec


def wav(fmt, ch, rate, bits, data, align=None, extra=b''):
    if align is None:
        align = ch * bits // 8
    brate = rate * align if fmt == 1 else rate * align // max(1, ((align - 4 * ch) * 8 // (4 * ch) + 1))
    fmtc = struct.pack('<HHIIHH', fmt, ch, rate, brate, align, bits) + extra
    body = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmtc)) + fmtc
    body += b'LIST' + struct.pack('<I', 4) + b'INFO'       # a chunk to be skipped
    body += b'data' + struct.pack('<I', len(data)) + data
    if len(data) & 1:
        body += b'\0'
    return b'RIFF' + struct.pack('<I', len(body)) + body


def sine(n, rate, f, a, phase=0.0):
    return [int(round(a * math.sin(2 * math.pi * f * i / rate + phase))) for i in range(n)]


def s16(v):
    return v - 65536 if v >= 32768 else v


def files():
    """name -> (file bytes, what playing it puts out: [(l, r)...] or None, rate out)"""
    out = {}
    # sine-marker
    fr = [(0, 0)] * 2048
    fr += [(s16((1 + 7 * k) & 0xFFFF), s16((-(1 + 5 * k)) & 0xFFFF)) for k in range(4096)]
    L = sine(44100, 44100, 1000, 12000)
    R = sine(44100, 44100, 441, 9000)
    fr += list(zip(L, R))
    fr += [(0, 0)] * 256
    data = b''.join(struct.pack('<hh', l, r) for l, r in fr)
    out['sine-marker.wav'] = (wav(1, 2, 44100, 16, data), fr, 44100)
    # adpcm
    L = sine(44100, 44100, 700, 10000)
    R = sine(44100, 44100, 1300, 8000, 0.5)
    blob, spb, dec = ima_encode([L, R], 1024)
    out['adpcm.wav'] = (wav(0x11, 2, 44100, 4, blob, align=1024, extra=struct.pack('<HH', 2, spb)), dec, 44100)
    # 8-bit mono at 22050
    m = [128] * 2048 + [max(0, min(255, 128 + int(round(100 * math.sin(2 * math.pi * 500 * i / 22050))))) for i in range(11025)]
    out['low-8bit.wav'] = (wav(1, 1, 22050, 8, bytes(m)), [((b - 128) * 256, (b - 128) * 256) for b in m], 22050)
    # 96 kHz mono 16-bit: resampled; no exact expectation
    h = [0] * 4096 + sine(48000, 96000, 1000, 12000)
    out['high-96k.wav'] = (wav(1, 1, 96000, 16, b''.join(struct.pack('<h', v) for v in h)), None, 48000)
    # 24-bit: refused
    out['bad-24bit.wav'] = (wav(1, 2, 44100, 24, bytes(6 * 100)), None, 0)
    # for the Music app: a long name, 8 s of a soft tone
    t = [max(0, min(255, 128 + int(round(60 * math.sin(2 * math.pi * 330 * i / 22050))))) for i in range(22050 * 8)]
    out['A long tone.wav'] = (wav(1, 1, 22050, 8, bytes(t)), None, 22050)
    t = [max(0, min(255, 128 + int(round(60 * math.sin(2 * math.pi * 440 * i / 16000))))) for i in range(16000 * 12)]
    out['Ab tone.wav'] = (wav(1, 1, 16000, 8, bytes(t)), None, 16000)
    # raw parts
    L = sine(22050, 44100, 613, 9000)
    R = sine(22050, 44100, 907, 9000)
    raw = b''.join(struct.pack('<hh', l, r) for l, r in zip(L, R))
    out['part1.raw'] = (raw[:len(raw) // 2], None, 44100)
    out['part2.raw'] = (raw[len(raw) // 2:], None, 44100)
    return out


def main(argv):
    d = argv[1]
    os.makedirs(d, exist_ok=True)
    for name, (blob, _, _) in files().items():
        with open(os.path.join(d, name), 'wb') as f:
            f.write(blob)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
