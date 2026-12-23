/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- hmi: an immediate-mode operator panel on /dev/draw
 * (hmi.h).  The list is built into one of two buffers; the other holds the
 * list last sent, so an unchanged frame costs a memcmp and no system call.
 *
 * /dev/draw, as this file uses it (drivers/display/draw.ad):
 *   /dev/draw/ctl    `portrait` (320 x 480), `timeout 1` (a read of event
 *                    waits 1 ms at most), `commit`, `console` at the end
 *   /dev/draw/scene  a write at offset 0 starts a new list: lseek to 0,
 *                    then the whole list in one write; one op a line:
 *                      fill x y w h #RRGGBB, rfill x y w h r #RRGGBB,
 *                      line x1 y1 x2 y2 t #RRGGBB, glyphs x y "s" #RRGGBB
 *                      (6 x 13, y the top), big x y s "s" #RRGGBB
 *                    numbers -30000..30000; a string has no escapes, so a
 *                    '"' in it is written as '\''
 *   /dev/draw/event  "k BYTE" and "t X Y 1|0 MS" lines, as many as wait and
 *                    fit 256 bytes (whole lines of at most 26 bytes)     */
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "hmi.h"

#define LIST 8192
#define OPS  256

static struct {
    int ctl, scene, ev;
    char title[48];
    char buf[2][LIST];
    int cur;                    /* the buffer being built; the other was sent */
    int n, ops, over;
    int sent_n;                 /* -1: nothing sent yet */
    int said_over, said_err;
    /* input: the finger went down at (sx, sy), is at (cx, cy); down: it is
     * still down; went: it went down during the last frame; up: it was
     * lifted during the last frame, at (rx, ry) */
    int down, went, up, sx, sy, cx, cy, rx, ry, key;
} h = { .ctl = -1, .scene = -1, .ev = -1, .sent_n = -1, .key = -1 };

static int ctl(const char *s)
{
    if (h.ctl < 0) return -1;
    return write(h.ctl, s, strlen(s)) == (ssize_t)strlen(s) ? 0 : -1;
}

int hmi_open(const char *title)
{
    snprintf(h.title, sizeof h.title, "%s", title ? title : "");
    const char *bad = NULL;
    int err = 0;
    if ((h.ctl = open("/dev/draw/ctl", O_WRONLY)) < 0) { bad = "ctl"; err = errno; }
    if ((h.scene = open("/dev/draw/scene", O_WRONLY)) < 0 && !bad) { bad = "scene"; err = errno; }
    if ((h.ev = open("/dev/draw/event", O_RDONLY)) < 0 && !bad) { bad = "event"; err = errno; }
    if (bad) {
        fprintf(stderr, "hmi: /dev/draw/%s: %s (no screen)\n", bad, strerror(err));
        hmi_close();
        return -1;
    }
    if (ctl("portrait") < 0 || ctl("timeout 1") < 0)
        fprintf(stderr, "hmi: /dev/draw/ctl: %s\n", strerror(errno));
    h.sent_n = -1;
    return 0;
}

void hmi_close(void)
{
    if (h.ctl >= 0) {
        ctl("timeout 0");
        ctl("console");
        close(h.ctl);
    }
    if (h.scene >= 0) close(h.scene);
    if (h.ev >= 0) close(h.ev);
    h.ctl = h.scene = h.ev = -1;
}

/* ---- input ---------------------------------------------------------------- */
static void event(const char *l)
{
    int x, y, b;
    unsigned k;
    if (sscanf(l, "k %u", &k) == 1) {
        h.key = (int)k;
    } else if (sscanf(l, "t %d %d %d", &x, &y, &b) == 3) {
        if (b && !h.down) {
            h.down = h.went = 1;
            h.sx = x; h.sy = y;
        } else if (!b && h.down) {
            h.down = 0;
            h.up = 1;
            h.rx = x; h.ry = y;
        }
        h.cx = x; h.cy = y;
    }
}

/* What came since the last frame: one read, another while they come full. */
static void poll_input(void)
{
    h.went = h.up = 0;
    h.key = -1;
    if (h.ev < 0) return;
    char b[257];
    for (int i = 0; i < 4; i++) {
        ssize_t r = read(h.ev, b, 256);
        if (r <= 0) break;
        b[r] = 0;
        for (char *l = b, *e; *l; l = e) {
            e = strchr(l, '\n');
            if (e) *e++ = 0; else e = l + strlen(l);
            event(l);
        }
        if (r <= 230) break;            /* the driver fills a read past 230 only when more wait */
    }
}

int hmi_key(void) { return h.key; }

static int in(int px, int py, int x, int y, int w, int hh)
{
    return px >= x && px < x + w && py >= y && py < y + hh;
}

/* the finger went down in the box and is still on it (or was, until it was
 * lifted during this frame) */
static int held(int x, int y, int w, int hh)
{
    return (h.down || h.went) && in(h.sx, h.sy, x, y, w, hh) && in(h.cx, h.cy, x, y, w, hh);
}

/* a tap: down and up in the box */
static int tapped(int x, int y, int w, int hh)
{
    return h.up && in(h.sx, h.sy, x, y, w, hh) && in(h.rx, h.ry, x, y, w, hh);
}

/* ---- the list ----------------------------------------------------------- */
static void op(const char *fmt, ...)
{
    if (h.ops >= OPS) { h.over = 1; return; }
    char *b = h.buf[h.cur];
    va_list a;
    va_start(a, fmt);
    int k = vsnprintf(b + h.n, LIST - h.n, fmt, a);
    va_end(a);
    if (k < 0 || h.n + k >= LIST) { h.over = 1; b[h.n] = 0; return; }
    h.n += k;
    h.ops++;
}

static int cl(int v) { return v < -30000 ? -30000 : v > 30000 ? 30000 : v; }

/* s as a /dev/draw string: no '"', no line ends */
static const char *str(const char *s)
{
    static char t[64];
    size_t i = 0;
    for (; s[i] && i < sizeof t - 1; i++)
        t[i] = s[i] == '"' ? '\'' : (unsigned char)s[i] < 32 ? ' ' : s[i];
    t[i] = 0;
    return t;
}

static uint32_t lit(uint32_t c)         /* pressed: a fifth of the way to white (flick's sb_lit) */
{
    uint32_t r = c >> 16 & 255, g = c >> 8 & 255, b = c & 255;
    return (r + (255 - r) / 5) << 16 | (g + (255 - g) / 5) << 8 | (b + (255 - b) / 5);
}

static uint32_t ink(uint32_t bg)        /* dark text on a light ground (flick's call bar) */
{
    uint32_t y = (bg >> 16 & 255) * 3 + (bg >> 8 & 255) * 6 + (bg & 255);
    return y > 1500 ? HMI_BG : HMI_TXT;
}

void hmi_fill(int x, int y, int w, int hh, uint32_t rgb)
{
    op("fill %d %d %d %d #%06x\n", cl(x), cl(y), cl(w < 0 ? 0 : w), cl(hh < 0 ? 0 : hh), rgb & 0xffffff);
}

void hmi_rfill(int x, int y, int w, int hh, int r, uint32_t rgb)
{
    op("rfill %d %d %d %d %d #%06x\n", cl(x), cl(y), cl(w < 0 ? 0 : w), cl(hh < 0 ? 0 : hh),
       r < 0 ? 0 : r > 64 ? 64 : r, rgb & 0xffffff);
}

void hmi_line(int x1, int y1, int x2, int y2, int t, uint32_t rgb)
{
    op("line %d %d %d %d %d #%06x\n", cl(x1), cl(y1), cl(x2), cl(y2), t < 1 ? 1 : t > 64 ? 64 : t, rgb & 0xffffff);
}

void hmi_text(int x, int y, const char *s, uint32_t rgb)
{
    if (*s) op("glyphs %d %d \"%s\" #%06x\n", cl(x), cl(y), str(s), rgb & 0xffffff);
}

void hmi_big(int x, int y, int scale, const char *s, uint32_t rgb)
{
    scale = scale < 1 ? 1 : scale > 8 ? 8 : scale;
    if (*s) op("big %d %d %d \"%s\" #%06x\n", cl(x), cl(y), scale, str(s), rgb & 0xffffff);
}

void hmi_textc(int x, int w, int y, const char *s, uint32_t rgb)
{
    hmi_text(x + (w - (int)strlen(s) * 6) / 2, y, s, rgb);
}

/* ---- frames ---------------------------------------------------------------- */
void hmi_begin(const char *right)
{
    poll_input();
    h.n = h.ops = h.over = 0;
    h.buf[h.cur][0] = 0;
    hmi_fill(0, 0, HMI_W, HMI_H, HMI_BG);
    hmi_fill(0, 0, HMI_W, HMI_BAR, HMI_BARC);
    hmi_textc(0, HMI_W, 4, h.title, HMI_TXT);
    if (right) hmi_text(HMI_W - 6 - (int)strlen(right) * 6, 4, right, HMI_DIM);
}

int hmi_end(void)
{
    if (h.over && !h.said_over) {
        fprintf(stderr, "hmi: the screen has more than %d ops or %d bytes: the rest is left out\n", OPS, LIST);
        h.said_over = 1;
    }
    if (h.scene < 0) return -1;
    if (h.n == h.sent_n && memcmp(h.buf[h.cur], h.buf[!h.cur], (size_t)h.n) == 0)
        return 0;
    if (lseek(h.scene, 0, SEEK_SET) < 0 || write(h.scene, h.buf[h.cur], (size_t)h.n) != h.n ||
        ctl("commit") < 0) {
        if (!h.said_err)
            /* the driver's reason ("draw: line N is not an op") is in
             * /dev/kmesg: the runner gives every refusal one errno */
            fprintf(stderr, "hmi: /dev/draw refused the screen: %s (see /dev/kmesg)\n", strerror(errno));
        h.said_err = 1;
        h.sent_n = -1;                  /* try again next frame */
        return -1;
    }
    h.sent_n = h.n;
    h.cur = !h.cur;
    return 1;
}

/* ---- widgets ------------------------------------------------------------- */
void hmi_label(int x, int y, const char *s)
{
    hmi_text(x, y, s, HMI_DIM);
}

void hmi_value(int x, int y, int w, const char *label, double v, int decimals, const char *unit)
{
    char t[32];
    snprintf(t, sizeof t, "%.*f", decimals, v);
    hmi_rfill(x, y, w, 64, 10, HMI_SURF);
    hmi_text(x + 12, y + 8, label, HMI_DIM);
    hmi_big(x + 12, y + 28, 2, t, HMI_TXT);
    if (unit) hmi_text(x + 12 + (int)strlen(t) * 12 + 6, y + 41, unit, HMI_DIM);
}

void hmi_lamp(int x, int y, const char *label, int on, uint32_t rgb_on)
{
    hmi_rfill(x, y, 24, 24, 12, HMI_CARD);
    hmi_rfill(x + 3, y + 3, 18, 18, 9, on ? rgb_on : HMI_OFF);
    hmi_text(x + 32, y + 6, label, on ? HMI_TXT : HMI_DIM);
}

int hmi_button(int x, int y, int w, int hh, const char *label, uint32_t rgb)
{
    int p = held(x, y, w, hh);
    uint32_t c = p ? lit(rgb) : rgb;
    int n = (int)strlen(label);
    hmi_rfill(x, y, w, hh, 10, c);
    if (hh >= 40 && n * 12 <= w - 16)
        hmi_big(x + (w - n * 12) / 2, y + (hh - 26) / 2, 2, label, ink(c));
    else
        hmi_textc(x, w, y + (hh - 13) / 2, label, ink(c));
    return p;
}

int hmi_toggle(int x, int y, int w, const char *label, int v)
{
    v = !!v;
    if (tapped(x, y, w, 44)) v = !v;
    int tx = x + w - 52, ty = y + 7;
    hmi_text(x, y + 15, label, HMI_TXT);
    hmi_rfill(tx, ty, 52, 30, 15, v ? HMI_OK : HMI_OFF);
    hmi_rfill(v ? tx + 25 : tx + 3, ty + 3, 24, 24, 12, v ? HMI_TXT : HMI_DIM);
    return v;
}

static double frac(double v, double lo, double hi)
{
    if (!(hi > lo)) return 0;
    double f = (v - lo) / (hi - lo);
    return f < 0 ? 0 : f > 1 ? 1 : f;
}

void hmi_gauge(int x, int y, int w, int hh, const char *label, double v, double lo, double hi, uint32_t rgb)
{
    char t[32];
    snprintf(t, sizeof t, "%.1f", v);
    hmi_text(x, y, label, HMI_DIM);
    hmi_text(x + w - (int)strlen(t) * 6, y, t, HMI_TXT);
    hmi_rfill(x, y + 18, w, hh, hh / 2, HMI_CARD);
    hmi_rfill(x, y + 18, (int)(frac(v, lo, hi) * w + 0.5), hh, hh / 2, rgb);
}

void hmi_trend_push(struct hmi_trend *t, float v)
{
    t->v[t->head] = v;
    t->head = (t->head + 1) % HMI_TREND_N;
    if (t->n < HMI_TREND_N) t->n++;
}

void hmi_trend(const struct hmi_trend *t, int x, int y, int w, int hh, double lo, double hi, uint32_t rgb)
{
    hmi_rfill(x, y, w, hh, 8, HMI_CARD);
    int ix = x + 6, iw = w - 12, iy = y + 6, ih = hh - 12;
    if (iw <= 0 || ih <= 0) return;
    int px = 0, py = 0;
    for (unsigned i = 0; i < t->n; i++) {
        /* oldest first, the newest at the right edge */
        float v = t->v[(t->head + HMI_TREND_N - t->n + i) % HMI_TREND_N];
        int qx = ix + (int)((HMI_TREND_N - t->n + i) * (unsigned)iw / (HMI_TREND_N - 1));
        int qy = iy + ih - (int)(frac(v, lo, hi) * ih + 0.5);
        if (i) hmi_line(px, py, qx, qy, 2, rgb);
        px = qx; py = qy;
    }
}
