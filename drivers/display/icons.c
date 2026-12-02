/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the icons of /dev/draw's `icon` op (drivers/display/
 * draw.ad): Lucide icons (third_party/lucide, ISC licence), turned into
 * 4-bit alpha masks at build time by scripts/lucide2mask.py (the list of
 * icons and sizes is ICONS in the Makefile).  The table is constant: it stays
 * in flash.  Two pixels a byte, the left one in the high nibble; 15 is fully
 * covered.                                                                 */
struct hmicro_icon {
    const char *name;
    unsigned short w, h;
    unsigned int off;
};
#include "icons.h"

/* The icon called s[0..n), or -1. */
int hmicro_icon_find(const unsigned char *s, unsigned int n)
{
    for (int i = 0; i < HMICRO_ICONS; i++) {
        const char *p = hmicro_icons[i].name;
        unsigned int k = 0;
        while (k < n && p[k] && (unsigned char)p[k] == s[k])
            k++;
        if (k == n && p[k] == 0)
            return i;
    }
    return -1;
}

unsigned int hmicro_icon_w(unsigned int i) { return i < HMICRO_ICONS ? hmicro_icons[i].w : 0; }
unsigned int hmicro_icon_h(unsigned int i) { return i < HMICRO_ICONS ? hmicro_icons[i].h : 0; }

const unsigned char *hmicro_icon_bits_of(unsigned int i)
{
    return hmicro_icon_bits + (i < HMICRO_ICONS ? hmicro_icons[i].off : 0);
}
