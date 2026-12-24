# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# Sourced by tests/imxrt/kitsys.sh (KITSYS_CARD_FILL) for tests/imxrt/kitidx.sh:
# beside /sd/mp3/s44.mp3 an index file that somebody else wrote
# (lib/mp3/seek.ad: DIR/XXXXXXXX.idx, the FNV-1a hash of the file's name),
# right in everything play checks (the file's length, its first audio
# frame, K) and with offsets that are nowhere in the file.
python3 -I - $B/gen/mp3/s44.mp3 $B/evil.idx <<'PYEOF' || exit 1
import struct, sys
d = open(sys.argv[1], 'rb').read()
BR = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]
def flen(o):
    """The length of the MPEG-1 Layer III frame at o, or 0."""
    if o + 4 > len(d) or d[o] != 0xFF or (d[o + 1] & 0xFE) != 0xFA:
        return 0
    br, sr = d[o + 2] >> 4, (d[o + 2] >> 2) & 3
    if br in (0, 15) or sr == 3:
        return 0
    return 144000 * BR[br] // (44100, 48000, 32000)[sr] + ((d[o + 2] >> 1) & 1)
o = 0
if d[:3] == b'ID3':
    o = 10 + ((d[6] & 127) << 21 | (d[7] & 127) << 14 | (d[8] & 127) << 7 | (d[9] & 127))
while not (flen(o) and flen(o + flen(o))):
    o += 1
if b'Xing' in d[o:o + flen(o)] or b'Info' in d[o:o + flen(o)]:
    o += flen(o)                    # not sound: the first audio frame is the next
n = 0
p = o
while flen(p) and p + flen(p) <= len(d):
    p += flen(p)
    n += 1
ents = (n + 63) // 64
open(sys.argv[2], 'wb').write(b'HMI1' + struct.pack('<7I', len(d), o, 1152, 44100, 64, n, ents) + struct.pack('<%dI' % ents, *([0xFFFFFFF0] * ents)))
h = 2166136261
for c in b's44.mp3':
    h = ((h ^ c) * 16777619) & 0xFFFFFFFF
open(sys.argv[2] + '.name', 'w').write('%08x.idx' % h)
print('kitidx: first audio frame at %d, %d frames, %d entries, %s' % (o, n, ents, '%08x.idx' % h))
PYEOF
mcopy -i $B/card.img $B/evil.idx "::mp3/$(cat $B/evil.idx.name)" || exit 1
