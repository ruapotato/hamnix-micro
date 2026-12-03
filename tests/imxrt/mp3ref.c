/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* tests/imxrt/mp3ref.c -- the reference decode of the MP3 tests: minimp3
 * itself (third_party/minimp3, CC0), built on the host with the macros the
 * Adder port follows (MINIMP3_ONLY_MP3, MINIMP3_NO_SIMD), started where
 * `play` starts: after an ID3v2 tag and after a Xing/Info/VBRI frame.
 * Writes what play writes to /dev/audio: s16le stereo, a mono sample twice.
 *
 *     cc -O2 -I third_party/minimp3 -o mp3ref tests/imxrt/mp3ref.c
 *     mp3ref FILE.mp3 OUT.raw        prints "rate N frames N"
 */
#define MINIMP3_IMPLEMENTATION
#define MINIMP3_ONLY_MP3
#define MINIMP3_NO_SIMD
#include "minimp3.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned char *buf;
static long len;

static unsigned be32(const unsigned char *p) { return (unsigned)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

int main(int argc, char **argv)
{
    if (argc != 3) { fprintf(stderr, "usage: mp3ref FILE.mp3 OUT.raw\n"); return 2; }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 1; }
    fseek(f, 0, SEEK_END); len = ftell(f); fseek(f, 0, SEEK_SET);
    buf = malloc(len + 16);
    if (fread(buf, 1, len, f) != (size_t)len) return 1;
    fclose(f);
    long pos = 0;
    if (len > 10 && !memcmp(buf, "ID3", 3)) {
        pos = 10 + ((buf[6] & 127) << 21 | (buf[7] & 127) << 14 | (buf[8] & 127) << 7 | (buf[9] & 127));
        if (buf[5] & 0x10) pos += 10;
    }
    static mp3dec_t dec;
    mp3dec_frame_info_t info;
    static short pcm[MINIMP3_MAX_SAMPLES_PER_FRAME];
    mp3dec_init(&dec);
    /* the first frame, and whether it is a Xing/Info/VBRI frame */
    mp3dec_decode_frame(&dec, buf + pos, len - pos, NULL, &info);
    if (!info.frame_bytes) { fprintf(stderr, "mp3ref: no frame\n"); return 1; }
    const unsigned char *h = buf + pos + info.frame_offset;
    int mpeg1 = h[1] & 8, mono = (h[3] & 0xC0) == 0xC0;
    int side = mpeg1 ? (mono ? 17 : 32) : (mono ? 9 : 17);
    int o = 4 + side + ((h[1] & 1) ? 0 : 2);
    pos += info.frame_offset;
    if (!memcmp(h + o, "Xing", 4) || !memcmp(h + o, "Info", 4) || !memcmp(h + 36, "VBRI", 4))
        pos += info.frame_bytes - info.frame_offset;
    (void)be32;
    FILE *out = fopen(argv[2], "wb");
    if (!out) { perror(argv[2]); return 1; }
    mp3dec_init(&dec);
    long frames = 0;
    int rate = 0;
    while (pos < len) {
        int n = mp3dec_decode_frame(&dec, buf + pos, (int)(len - pos), pcm, &info);
        if (!info.frame_bytes) break;
        pos += info.frame_bytes;
        if (n <= 0) continue;
        rate = info.hz;
        for (int i = 0; i < n; i++) {
            short s[2];
            s[0] = pcm[i * info.channels];
            s[1] = info.channels == 2 ? pcm[i * 2 + 1] : s[0];
            fwrite(s, 2, 2, out);
        }
        frames += n;
    }
    fclose(out);
    printf("rate %d frames %ld\n", rate, frames);
    return 0;
}
