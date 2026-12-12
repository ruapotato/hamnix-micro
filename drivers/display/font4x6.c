/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the small glyphs of /dev/draw (drivers/display/draw.ad,
 * op `small`): the printable ASCII of the public-domain misc-fixed 4x6 font
 * (third_party/misc-fixed-4x6/4x6.bdf), turned into a table at build time by
 * scripts/bdf2c.py.  One function gives Adder code a glyph's 6 rows; bit 7
 * of each byte is the left-most pixel.  The table is constant: it stays in
 * flash (570 bytes).                                                       */
#include "font4x6.h"

const unsigned char *hmicro_font4x6(unsigned int c)
{
    if (c < 0x20 || c > 0x7E)
        c = '?';
    return font4x6[c - 0x20];
}
