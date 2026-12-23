/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- hmi: an immediate-mode operator panel on /dev/draw
 * (drivers/display/draw.ad), in flick's look (user/progs/flick.ad,
 * lib/flick/apps.ad): the screen portrait, 320 x 480, a status bar of 20
 * pixels with the title, flick's palette, rounded surfaces.
 *
 * A frame: hmi_begin() reads the input that came since the last frame and
 * starts the display list (the background and the bar); the widgets add
 * their ops and say what the finger does to them; hmi_end() writes the list
 * to /dev/draw/scene in one write and commits it, only when it differs from
 * the one sent before (the driver then draws only the ops that changed).
 *
 * Input without blocking the cycle: /dev/draw/event blocks until an event
 * comes or `timeout MS` (/dev/draw/ctl) passes, and the runner has no
 * non-blocking read (fd_fdstat_set_flags is accepted and ignored; the
 * kernel's read of a device file in the drivers' tree ignores the
 * non-blocking flag anyway).  hmi_open sets `timeout 1`: a read with
 * nothing waiting returns 0 bytes after at most a tick (1 ms).  The timeout
 * is the driver's, not the reader's: nothing else should read `event`
 * meanwhile (flick: stop it first, `init 3`).
 *
 * Touch: a button is held while the finger that went down on it is still
 * on it; a press and release between two frames still holds it for one
 * frame, so one scan sees it.  A toggle flips when a finger goes down and
 * up on it.  Keys: hmi_key(), the last one of the frame (Ctrl-C is 3: the
 * keyboard types into `event` while the scene is shown, not the shell).
 *
 * The widgets write no PLC memory: they return the value, which the frame
 * stages for the next cycle's INPUT phase (plcrt_stage, plcrt.h).
 *
 * Limits of /dev/draw: 256 ops and 8192 bytes a list.  What does not fit
 * is left out and said once on stderr.                                    */
#ifndef PLCRT_HMI_H
#define PLCRT_HMI_H

#include <stdint.h>

#define HMI_W   320
#define HMI_H   480
#define HMI_BAR 20

/* flick's palette */
#define HMI_BG   0x0a0a0fu
#define HMI_BARC 0x12121au
#define HMI_SURF 0x1a1a24u     /* panels, buttons */
#define HMI_CARD 0x24243au     /* cards, wells */
#define HMI_PRI  0x4a9effu     /* blue: values, the gauge */
#define HMI_ACC  0xe94560u     /* red: stop, alarms */
#define HMI_TXT  0xffffffu
#define HMI_DIM  0x888899u
#define HMI_OK   0x4ade80u     /* green: running, on */
#define HMI_WARN 0xfacc15u
#define HMI_OFF  0x2a2a3cu     /* a lamp that is off, a toggle's track */

/* 0: the screen is ours; -1: no /dev/draw (said on stderr; the widgets then
 * do nothing visible and hmi_end returns -1). */
int  hmi_open(const char *title);
void hmi_close(void);               /* the screen back to the console */

void hmi_begin(const char *right);  /* right: dim text at the bar's right end, or NULL */
int  hmi_end(void);                 /* 1 sent, 0 unchanged, -1 refused or no screen */
int  hmi_key(void);                 /* the last key of this frame, -1: none */

/* ops (screen pixels; text is the 6 x 13 font, y the top of its cells) */
void hmi_fill(int x, int y, int w, int h, uint32_t rgb);
void hmi_rfill(int x, int y, int w, int h, int r, uint32_t rgb);
void hmi_line(int x1, int y1, int x2, int y2, int t, uint32_t rgb);
void hmi_text(int x, int y, const char *s, uint32_t rgb);
void hmi_big(int x, int y, int scale, const char *s, uint32_t rgb);   /* scale 1..8 */
void hmi_textc(int x, int w, int y, const char *s, uint32_t rgb);     /* centred in x..x+w */

/* widgets */
void hmi_label(int x, int y, const char *s);
/* a card w x 64: the label small, the value large, the unit after it */
void hmi_value(int x, int y, int w, const char *label, double v, int decimals, const char *unit);
/* a lamp (24 px) and its label right of it */
void hmi_lamp(int x, int y, const char *label, int on, uint32_t rgb_on);
/* a push button: 1 while held */
int  hmi_button(int x, int y, int w, int h, const char *label, uint32_t rgb);
/* a toggle switch, 52 x 30 at the right of a row w x 44 that has its label
 * at the left, showing v; a tap anywhere on the row flips it: the new value
 * (a PLC variable: plcrt_stage it) */
int  hmi_toggle(int x, int y, int w, const char *label, int v);
/* a horizontal gauge w x h: v between lo and hi; the label and the value above it */
void hmi_gauge(int x, int y, int w, int h, const char *label, double v, double lo, double hi, uint32_t rgb);

/* a trend: the last HMI_TREND_N values, pushed by the caller at its own pace */
#define HMI_TREND_N 40
struct hmi_trend {
    float v[HMI_TREND_N];
    unsigned n, head;
};
void hmi_trend_push(struct hmi_trend *t, float v);
void hmi_trend(const struct hmi_trend *t, int x, int y, int w, int h, double lo, double hi, uint32_t rgb);

#endif
