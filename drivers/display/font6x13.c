/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the glyphs of the colour panel's text console
 * (drivers/display/ccon.ad): the printable ASCII of the public-domain
 * misc-fixed 6x13 font (third_party/misc-fixed-6x13/6x13.bdf), turned into
 * a table at build time by scripts/bdf2c.py.  One function gives Adder code
 * a glyph's 13 rows; bit 7 of each byte is the left-most pixel.  The table is
 * constant: it stays in flash (1,235 bytes).                               */
#include "font6x13.h"

const unsigned char *hmicro_font6x13(unsigned int c)
{
    if (c < 0x20 || c > 0x7E)
        c = '?';
    return font6x13[c - 0x20];
}
