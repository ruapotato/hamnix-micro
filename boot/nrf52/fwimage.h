/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- firmware self-update on the nRF52840: the layout of the
 * application area, the two tables and the wire protocol.  docs/update.md
 * is the description; scripts/mkfwimage.py and tools/hmflash.py carry the
 * same numbers and tests/nrf52/check_image.py compares them.
 *
 *   FW_APP_START                stage-0: vector table, FW_S0_* table at
 *                               +0x40, a reset stub, and the flasher (a
 *                               blob that runs from RAM).  FW_STAGE0_SIZE
 *                               bytes.  A normal update never writes it.
 *   FW_MAIN_START               the system image (the "base"): its vector
 *                               table, the FW_HDR_* table at +FW_HDR_OFF,
 *                               kernel, /bin; it ends below FW_BASE_END
 *   FW_BASE_END = FW_OVF_START  the overflow part: the FW_OVF_* header and a
 *                               second program table for /bin.  Only the
 *                               flasher writes it (bootloader 0.2.6 drops
 *                               UF2 blocks from FW_BASE_END on)
 *   FW_WRITE_END                THE BOUND: nothing at or above this is ever
 *                               written (0xEA000 the Arduino/CircuitPython
 *                               data area, 0xF4000 the bootloader, then its
 *                               settings).  This is the one definition;
 *                               scripts/mkfwimage.py, scripts/mkoverflow.py,
 *                               tools/hmflash.py, soc/nrf52/overflow.ad and
 *                               the tests carry copies that
 *                               tests/nrf52/check_image.py compares with it.
 */
#ifndef HMICRO_FWIMAGE_H
#define HMICRO_FWIMAGE_H

#ifndef FW_APP_START
#define FW_APP_START    0x00026000u     /* Adafruit's bootloader with S140 6.1.1 */
#endif
#define FW_STAGE0_SIZE  0x00002000u
#define FW_MAIN_START   (FW_APP_START + FW_STAGE0_SIZE)
#define FW_BASE_END     0x000AD000u     /* bootloader 0.2.6's USER_FLASH_END: the base image ends below it */
#define FW_OVF_START    FW_BASE_END     /* the overflow part */
#define FW_WRITE_END    0x000EA000u     /* nothing at or above is ever written (David's rule of 2026-12-01; was FW_BASE_END) */
#define FW_PAGE         4096u

/* stage-0's table, at FW_APP_START + FW_S0_OFF (words) */
#define FW_S0_OFF       0x40u
#define FW_S0_MAGIC     0x30534D48u     /* "HMS0" */
#define FW_S0_VERSION   2u              /* 2: writes up to FW_WRITE_END (the overflow part) */
#define FW_S0_W_MAGIC   0
#define FW_S0_W_VERSION 1               /* of stage-0 */
#define FW_S0_W_PROTO   2               /* of the wire protocol */
#define FW_S0_W_BLOB    3               /* where the flasher lies in flash */
#define FW_S0_W_SIZE    4               /* its size in bytes, a multiple of 4 */
#define FW_S0_W_LOAD    5               /* where it runs (RAM) */
#define FW_S0_W_ENTRY   6               /* its entry (Thumb): entry(mode) */
#define FW_S0_W_S0SIZE  7               /* FW_STAGE0_SIZE */
#define FW_S0_W_LIMIT   8               /* FW_BASE_END */
#define FW_S0_W_WDT     9               /* seconds a trial boot has */
#define FW_S0_W_WRITE_END 10            /* FW_WRITE_END (0 in a version-1 stage-0, which wrote below FW_BASE_END only) */

/* how the flasher is entered: entry(mode) */
#define FW_MODE_BOOT    0u              /* reset: start the image if it is good */
#define FW_MODE_UPDATE  1u              /* the running system asks for an update */
#define FW_MODE_CONFIRM 2u              /* the running system confirms itself */

/* the image's table, at FW_MAIN_START + FW_HDR_OFF (words) */
#define FW_HDR_OFF      0x100u
#define FW_HDR_MAGIC    0x57464D48u     /* "HMFW" */
#define FW_HDR_VERSION  1u
#define FW_HDR_W_MAGIC  0
#define FW_HDR_W_VERSION 1
#define FW_HDR_W_LEN    2               /* bytes from FW_MAIN_START, a multiple of 4 */
#define FW_HDR_W_CRC    3               /* CRC-32 of those bytes without this word and the next two */
#define FW_HDR_W_TRIED  4               /* 0xFFFFFFFF until stage-0 starts the image for the first time, then 0 */
#define FW_HDR_W_CONFIRMED 5            /* 0 once the image is confirmed (as built: 0), else 0xFFFFFFFF */
#define FW_HDR_WORDS    8
/* The image's state, from those two words (each is written at most once
 * between erases of its page, twice if a power cut interrupted the write;
 * the chip allows two):
 *   confirmed word 0                     FW_STATE_CONFIRMED  start it
 *   both words 0xFFFFFFFF                FW_STATE_FRESH      start it on trial
 *   anything else                        FW_STATE_TRYING     do not start it
 * The values below are what HELLO reports.                                */
#define FW_STATE_FRESH      0xFFFFFFFFu
#define FW_STATE_TRYING     0xFFFF0000u
#define FW_STATE_CONFIRMED  0x00000000u

#define FW_WDT_SECONDS  15u

/* The overflow part's header, at FW_OVF_START (words).  The kernel
 * (soc/nrf52/overflow.ad) uses the part only when all of it holds;
 * otherwise the base system runs without it and says why in
 * /proc/overflow.  Stage-0 never looks at it.
 *   magic, version   FW_OVF_MAGIC, FW_OVF_VERSION
 *   length           bytes from FW_OVF_START, this header included; a
 *                    multiple of 4, at most FW_WRITE_END - FW_OVF_START
 *   CRC-32           of those bytes without this word
 *   base CRC, length the CRC and length words of the base image's table it
 *                    was built with: the part belongs to that base only
 *   table, count     where its program table lies (offset from
 *                    FW_OVF_START) and how many entries it has; an entry is
 *                    four words, {name address, data address, size, 0}, as
 *                    in the base's table (scripts/mkromfs.sh)
 * Its magic word is written last when the flasher writes the header's
 * page, and that page goes first (erased) and comes back last.           */
#define FW_OVF_MAGIC        0x564F4D48u /* "HMOV" */
#define FW_OVF_VERSION      1u
#define FW_OVF_W_MAGIC      0
#define FW_OVF_W_VERSION    1
#define FW_OVF_W_LEN        2
#define FW_OVF_W_CRC        3
#define FW_OVF_W_BASE_CRC   4
#define FW_OVF_W_BASE_LEN   5
#define FW_OVF_W_TABLE      6
#define FW_OVF_W_COUNT      7
#define FW_OVF_WORDS        8
#define FW_OVF_MAX_PROGS    64u

/* ---- the wire protocol (version FW_PROTO) --------------------------------
 * A frame, both ways, little-endian:
 *     4 bytes   FW_SYNC_HOST or FW_SYNC_DEV
 *     1 byte    command (the reply: command | 0x80)
 *     1 byte    sequence number (the reply repeats it)
 *     2 bytes   n = payload length, at most FW_MAX_PAYLOAD
 *     4 bytes   argument (the reply: status, FW_E_*, low byte; detail above)
 *     n bytes   payload
 *     4 bytes   CRC-32 (IEEE, as zlib) of everything after the sync bytes
 * The device answers every frame whose CRC is right with exactly one
 * frame, and a frame whose CRC is wrong with FW_E_CRC (command 0x80 |
 * what it read) and does nothing else with it.  It never sends a frame
 * unasked.                                                               */
#define FW_PROTO        1u
#define FW_SYNC_HOST    0x5A4648A5u     /* bytes A5 'H' 'F' 5A */
#define FW_SYNC_DEV     0x5A6668A5u     /* bytes A5 'h' 'f' 5A */
#define FW_MAX_PAYLOAD  4096u

#define FW_CMD_HELLO    1   /* -> the FW_HI_* words, then a line of text */
#define FW_CMD_CRCS     2   /* arg = address of a page, payload = u32 count (<= FW_MAX_CRCS); below FW_WRITE_END
                               -> count CRC-32s of whole pages */
#define FW_CMD_PAGE     3   /* arg = address of a page, payload = its 4096 bytes */
#define FW_CMD_ERASE    4   /* arg = address of a page */
#define FW_CMD_BOOT     5   /* arg = the image's CRC: check the image, then reset */
#define FW_CMD_UNLOCK   6   /* arg = FW_UNLOCK_KEY: stage-0 may be written until the reset */
#define FW_CMD_READ     7   /* arg = a word address below FW_WRITE_END, payload = u32 count (a multiple of 4,
                               <= FW_MAX_READ) -> those bytes of flash (stage-0 version 2) */
#define FW_MAX_CRCS     256u
#define FW_MAX_READ     1024u
#define FW_UNLOCK_KEY   0x53304B59u

/* status, low byte */
#define FW_OK           0
#define FW_E_CRC        1   /* the frame's CRC was wrong: nothing was done */
#define FW_E_CMD        2   /* unknown command, or a wrong payload length */
#define FW_E_RANGE      3   /* the address is not a page the flasher may touch */
#define FW_E_ORDER      4   /* a valid image table is in flash: erase its page first */
#define FW_E_ERASE      5   /* the page did not read blank after the erase */
#define FW_E_VERIFY     6   /* the page did not read back as sent */
#define FW_E_NVMC       7   /* the flash controller did not become ready */
#define FW_E_IMAGE      8   /* BOOT: the image in flash is not valid (detail: FW_BAD_*) */
#define FW_E_KEY        9   /* UNLOCK: wrong key */
/* detail of FW_OK for PAGE and ERASE (bits 8..15) */
#define FW_DONE_SAME    1   /* flash already held it: nothing written */
#define FW_DONE_WRITE   2   /* written without an erase (the words were blank) */
#define FW_DONE_ERASE   3   /* erased (and written) */

/* why an image is not started (hello word FW_HI_IMAGE; 0 = it is valid) */
#define FW_BAD_MAGIC    1
#define FW_BAD_LENGTH   2
#define FW_BAD_CRC      3
#define FW_BAD_VECTORS  4

/* why the flasher is running (hello word FW_HI_REASON) */
#define FW_WHY_ASKED    1   /* the running system asked for an update */
#define FW_WHY_NO_IMAGE 2   /* no valid image in flash */
#define FW_WHY_TRIAL    3   /* the image was started on trial and did not confirm */
#define FW_WHY_STATE    4   /* a fresh image could not be marked as tried */

/* HELLO's reply: these words, then text */
#define FW_HI_PROTO     0
#define FW_HI_S0VER     1
#define FW_HI_PAGE      2
#define FW_HI_APP       3   /* FW_APP_START */
#define FW_HI_MAIN      4   /* FW_MAIN_START */
#define FW_HI_LIMIT     5   /* FW_BASE_END */
#define FW_HI_MAXP      6
#define FW_HI_REASON    7
#define FW_HI_IMAGE     8   /* 0, or FW_BAD_* */
#define FW_HI_STATE     9   /* the image's state, FW_STATE_* */
#define FW_HI_LEN       10  /* its length word */
#define FW_HI_CRC       11  /* its CRC word */
#define FW_HI_WDT       12  /* 1: the watchdog is running */
#define FW_HI_UNLOCKED  13
#define FW_HI_RXERR     14  /* UART errors and frames dropped so far */
#define FW_HI_WRITE_END 15  /* FW_WRITE_END (0 from a version-1 stage-0) */
#define FW_HI_WORDS     16

#endif
