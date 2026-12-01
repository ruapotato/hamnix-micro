/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the flasher of the nRF52840 firmware self-update: the
 * part of stage-0 that runs from RAM.  docs/update.md describes it.
 *
 * It is entered three ways (fl_main's `mode`):
 *   FW_MODE_BOOT     at every reset, by stage-0's reset stub: start the
 *                    system image if its table and CRC are good and its
 *                    state allows it; otherwise stay here
 *   FW_MODE_UPDATE   by the running system (`halt fwupdate`)
 *   FW_MODE_CONFIRM  by the running system (`halt fwconfirm`)
 * and, when it stays, speaks the protocol of fwimage.h on the console UART
 * for as long as it takes.  It never starts an image that fails the check.
 *
 * Everything this file needs is in this file, hw_*.h and crt.S; it is
 * linked on its own (flasher.ld) at a RAM address, so a reference to
 * anything in the kernel, or to a compiler helper nobody supplied, is a
 * link error.  Interrupts are off for its whole life; it polls.
 *
 * The hardware is reached through hw_nrf52.h on the chip and through
 * tests/nrf52/fwhost/hw_host.h in the host build that the tests drive
 * (the same file, compiled for the PC, against a model of the flash
 * controller): reg_rd/reg_wr (a peripheral register), flash_rd (a word of
 * flash), flash_wr (the processor's write to a flash address), and the
 * UART and odds and ends as hw_* functions.
 *
 * THE ONLY TWO PLACES THAT CHANGE FLASH are fl_erase_page and
 * fl_write_word.  Both refuse, before touching the flash controller, any
 * address outside [FW_APP_START, FW_WRITE_END), and outside [FW_MAIN_START,
 * FW_WRITE_END) unless stage-0 was unlocked for this run: the Arduino data
 * area, the bootloader, its settings, the MBR, the SoftDevice and the UICR
 * cannot be reached from here whatever the host sends.
 *
 * Two parts are written: the base image [FW_MAIN_START, FW_BASE_END), the
 * one this flasher checks and starts, and the overflow part [FW_OVF_START,
 * FW_WRITE_END), which only the kernel reads (it checks the part's own
 * header and ignores a part that does not belong to it).  Each part has a
 * header page that goes first and comes back last (order_ok), with its
 * magic word written last (cmd_page).                                     */
#include "fwimage.h"
#ifdef FL_HOST
#include "hw_host.h"
#else
#include "hw_nrf52.h"
#endif

#define NVMC_READY      0x4001E400u
#define NVMC_CONFIG     0x4001E504u
#define NVMC_ERASEPAGE  0x4001E508u
#define NVMC_ICACHECNF  0x4001E540u
#define NVMC_REN        0u
#define NVMC_WEN        1u
#define NVMC_EEN        2u
#define WDT_TASKS_START 0x40010000u
#define WDT_RUNSTATUS   0x40010400u
#define WDT_CRV         0x40010504u
#define WDT_CONFIG      0x4001050Cu
#define WDT_RR0         0x40010600u
#define WDT_RELOAD      0x6E524635u
#define AIRCR           0xE000ED0Cu
#define AIRCR_RESET     0x05FA0004u

#define E_RANGE (-1)
#define E_NVMC  (-2)

static uint32_t crc_table[256];
static uint8_t  page[FW_PAGE];                  /* a frame's payload */
static uint8_t  txbuf[12 + (FW_MAX_CRCS * 4 > FW_MAX_READ ? FW_MAX_CRCS * 4 : FW_MAX_READ) + 4 + 4];
static uint32_t unlocked;                       /* stage-0 may be written */
static uint32_t why;                            /* FW_WHY_* */
static uint32_t rx_trouble;                     /* frames dropped, UART errors */
static uint32_t ticks;                          /* polls of the UART, for the LED and the beacon */

/* ---- CRC-32 (IEEE 802.3, reflected, as zlib.crc32) ------------------------ */
static void crc_init(void)
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++)
            c = (c & 1) ? (c >> 1) ^ 0xEDB88320u : c >> 1;
        crc_table[i] = c;
    }
}

static uint32_t crc_ram(uint32_t c, const uint8_t *p, uint32_t n)
{
    while (n--)
        c = crc_table[(c ^ *p++) & 0xFF] ^ (c >> 8);
    return c;
}

/* over flash [addr, addr + n), n a multiple of 4 */
static uint32_t crc_flash(uint32_t c, uint32_t addr, uint32_t n)
{
    for (uint32_t a = addr; a < addr + n; a += 4) {
        uint32_t w = flash_rd(a);
        for (int k = 0; k < 4; k++) {
            c = crc_table[(c ^ w) & 0xFF] ^ (c >> 8);
            w >>= 8;
        }
    }
    return c;
}

/* ---- the watchdog --------------------------------------------------------
 * Started by fl_boot for a trial boot and by nothing else.  It cannot be
 * stopped and it runs on through a soft reset, so the flasher may find it
 * running: then it is fed for as long as the flasher runs.               */
static uint32_t wdt_running(void)
{
    return reg_rd(WDT_RUNSTATUS) & 1;
}

static void wdt_feed(void)
{
    if (wdt_running())
        reg_wr(WDT_RR0, WDT_RELOAD);
}

/* ---- flash: the only code that changes it --------------------------------- */
static uint32_t fl_writable(uint32_t addr)
{
    uint32_t lo = unlocked == FW_UNLOCK_KEY ? FW_APP_START : FW_MAIN_START;
    if (addr < FW_APP_START || addr >= FW_WRITE_END)
        return 0;
    return addr >= lo;
}

static int nvmc_wait(void)
{
    for (uint32_t n = 0; n < HW_NVMC_SPINS; n++)
        if (reg_rd(NVMC_READY) & 1)
            return 0;
    return E_NVMC;
}

/* One 4 KB page to 0xFF.  The processor stands still for about 85 ms. */
static int fl_erase_page(uint32_t addr)
{
    int r;
    if (!fl_writable(addr) || (addr & (FW_PAGE - 1)) != 0)
        return E_RANGE;
    if (nvmc_wait() != 0)
        return E_NVMC;
    reg_wr(NVMC_CONFIG, NVMC_EEN);
    r = nvmc_wait();
    if (r == 0) {
        reg_wr(NVMC_ERASEPAGE, addr);
        r = nvmc_wait();
    }
    reg_wr(NVMC_CONFIG, NVMC_REN);
    nvmc_wait();
    return r;
}

/* One word: bits can only go from 1 to 0.  About 41 us. */
static int fl_write_word(uint32_t addr, uint32_t value)
{
    int r;
    if (!fl_writable(addr) || (addr & 3) != 0)
        return E_RANGE;
    if (nvmc_wait() != 0)
        return E_NVMC;
    reg_wr(NVMC_CONFIG, NVMC_WEN);
    r = nvmc_wait();
    if (r == 0) {
        flash_wr(addr, value);
        r = nvmc_wait();
    }
    reg_wr(NVMC_CONFIG, NVMC_REN);
    nvmc_wait();
    return r;
}

/* ---- the image in flash ------------------------------------------------------ */
static uint32_t hdr(uint32_t w)
{
    return flash_rd(FW_MAIN_START + FW_HDR_OFF + 4 * w);
}

/* FW_STATE_*: see fwimage.h. */
static uint32_t image_state(void)
{
    if (hdr(FW_HDR_W_CONFIRMED) == 0)
        return FW_STATE_CONFIRMED;
    if (hdr(FW_HDR_W_TRIED) == 0xFFFFFFFFu && hdr(FW_HDR_W_CONFIRMED) == 0xFFFFFFFFu)
        return FW_STATE_FRESH;
    return FW_STATE_TRYING;
}

/* 0 when the image may be started as far as its contents go, or FW_BAD_*. */
static uint32_t image_check(void)
{
    uint32_t len = hdr(FW_HDR_W_LEN);
    uint32_t skip = FW_MAIN_START + FW_HDR_OFF + 4 * FW_HDR_W_CRC;      /* the CRC word and the two state words are not part of the CRC */
    uint32_t sp = flash_rd(FW_MAIN_START), pc = flash_rd(FW_MAIN_START + 4);
    uint32_t c;
    if (hdr(FW_HDR_W_MAGIC) != FW_HDR_MAGIC || hdr(FW_HDR_W_VERSION) != FW_HDR_VERSION)
        return FW_BAD_MAGIC;
    if (len < FW_HDR_OFF + 4 * FW_HDR_WORDS || (len & 3) != 0 || len > FW_BASE_END - FW_MAIN_START)
        return FW_BAD_LENGTH;
    c = crc_flash(0xFFFFFFFFu, FW_MAIN_START, skip - FW_MAIN_START);
    wdt_feed();
    c = crc_flash(c, skip + 12, FW_MAIN_START + len - (skip + 12));
    wdt_feed();
    if (~c != hdr(FW_HDR_W_CRC))
        return FW_BAD_CRC;
    if (sp < HW_RAM_LO || sp > HW_RAM_HI || (sp & 3) != 0 || (pc & 1) == 0 || pc < FW_MAIN_START || pc >= FW_MAIN_START + len)
        return FW_BAD_VECTORS;
    return 0;
}

/* ---- sending ----------------------------------------------------------------- */
static void tx(const uint8_t *p, uint32_t n)
{
    hw_uart_tx(p, n);
}

static void say(const char *s)
{
    uint32_t n = 0;
    while (s[n])
        n++;
    tx((const uint8_t *)s, n);
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

static uint32_t get32(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* txbuf[12..12+n) holds the payload */
static void reply(uint32_t cmd, uint32_t seq, uint32_t status, uint32_t n)
{
    put32(txbuf, FW_SYNC_DEV);
    txbuf[4] = (uint8_t)(cmd | 0x80);
    txbuf[5] = (uint8_t)seq;
    txbuf[6] = (uint8_t)n;
    txbuf[7] = (uint8_t)(n >> 8);
    put32(txbuf + 8, status);
    put32(txbuf + 12 + n, ~crc_ram(0xFFFFFFFFu, txbuf + 4, 8 + n));
    tx(txbuf, 16 + n);
}

/* ---- receiving ------------------------------------------------------------------
 * One byte, or -1 when none came for about HW_RX_GAP_POLLS polls (`wait`
 * 0: wait for ever).  Between bytes: the watchdog, the LED, and, while
 * nothing is being received, a line of text every few seconds so that a
 * person with a terminal can see where the board is.                      */
static const char beacon[] = "[fw] flasher waiting (tools/hmflash.py)\r\n";

static int rx_byte(uint32_t wait)
{
    static uint32_t idle;
    uint8_t c;
    uint32_t n = 0;
    for (;;) {
        if (hw_uart_rx(&c)) {
            idle = 0;
            return c;
        }
        if (hw_uart_error())
            rx_trouble++;
        ticks++;
        if ((ticks & (HW_LED_POLLS - 1)) == 0) {
            hw_led_toggle();
            wdt_feed();
        }
        if (!wait && ++idle >= HW_BEACON_POLLS) {
            idle = 0;                   /* nothing at all for seconds: nobody is in mid-sentence */
            say(beacon);
        }
        if (wait && ++n >= HW_RX_GAP_POLLS)
            return -1;
    }
}

/* ---- the commands ----------------------------------------------------------- */
static uint32_t page_ok(uint32_t addr)
{
    return (addr & (FW_PAGE - 1)) == 0 && addr >= FW_APP_START && addr < FW_WRITE_END;
}

/* A page of the system image other than the one that holds its table may
 * only change while that table is not valid: so the flasher itself, not
 * only the host tool, keeps the rule "the table goes first and comes back
 * last", and a half-written image never has a valid table.  The same for
 * the overflow part and its header: a page behind the header's page may
 * only change while the header's magic is not in flash.                  */
static uint32_t order_ok(uint32_t addr)
{
    if (addr < FW_MAIN_START + FW_PAGE)
        return 1;
    if (addr < FW_BASE_END)
        return hdr(FW_HDR_W_MAGIC) != FW_HDR_MAGIC;
    if (addr < FW_OVF_START + FW_PAGE)
        return 1;
    return flash_rd(FW_OVF_START + 4 * FW_OVF_W_MAGIC) != FW_OVF_MAGIC;
}

static uint32_t status_of(int r)
{
    return r == E_RANGE ? FW_E_RANGE : FW_E_NVMC;
}

static uint32_t page_blank(uint32_t addr)
{
    for (uint32_t a = addr; a < addr + FW_PAGE; a += 4)
        if (flash_rd(a) != 0xFFFFFFFFu)
            return 0;
    return 1;
}

static uint32_t cmd_erase(uint32_t addr)
{
    int r;
    if (!page_ok(addr) || !fl_writable(addr))
        return FW_E_RANGE;
    if (page_blank(addr))
        return FW_OK | (FW_DONE_SAME << 8);
    if (!order_ok(addr))
        return FW_E_ORDER;
    r = fl_erase_page(addr);
    if (r != 0)
        return status_of(r);
    if (!page_blank(addr))
        return FW_E_ERASE;
    return FW_OK | (FW_DONE_ERASE << 8);
}

static uint32_t cmd_page(uint32_t addr)
{
    uint32_t same = 1, fits = 1, done = FW_DONE_WRITE;
    int r;
    if (!page_ok(addr) || !fl_writable(addr))
        return FW_E_RANGE;
    for (uint32_t i = 0; i < FW_PAGE; i += 4) {
        uint32_t have = flash_rd(addr + i), want = get32(page + i);
        if (have != want) {
            same = 0;
            if (have != 0xFFFFFFFFu)
                fits = 0;               /* a word that was written before: erase */
        }
    }
    if (same)
        return FW_OK | (FW_DONE_SAME << 8);
    if (!order_ok(addr))
        return FW_E_ORDER;
    if (!fits) {
        r = fl_erase_page(addr);
        if (r != 0)
            return status_of(r);
        if (!page_blank(addr))
            return FW_E_ERASE;
        done = FW_DONE_ERASE;
    }
    wdt_feed();
    /* The image's table lies in the first page of the image, and its
     * magic word is written LAST of that page: until the whole page is
     * there the table is not valid, whatever stops the writing.  The same
     * for the overflow part's header.                                    */
    for (uint32_t pass = 0; pass < 2; pass++) {
        for (uint32_t i = 0; i < FW_PAGE; i += 4) {
            uint32_t want = get32(page + i);
            uint32_t magic = addr + i == FW_MAIN_START + FW_HDR_OFF || addr + i == FW_OVF_START + 4 * FW_OVF_W_MAGIC;
            if (magic != pass || want == 0xFFFFFFFFu || flash_rd(addr + i) == want)
                continue;
            r = fl_write_word(addr + i, want);
            if (r != 0)
                return status_of(r);
        }
    }
    for (uint32_t i = 0; i < FW_PAGE; i += 4)
        if (flash_rd(addr + i) != get32(page + i))
            return FW_E_VERIFY;
    return FW_OK | (done << 8);
}

static void reset(void)
{
    hw_uart_drain();
    for (;;)
        reg_wr(AIRCR, AIRCR_RESET);
}

static void serve(void)
{
    uint8_t h[8];
    for (;;) {
        uint32_t sync = 0, cmd, seq, n, arg, st = FW_E_CMD, out = 0;
        int c;
        /* hunt for the sync bytes */
        while (sync != FW_SYNC_HOST) {
            c = rx_byte(0);
            sync = (sync >> 8) | ((uint32_t)c << 24);
        }
        for (n = 0; n < 8; n++) {
            if ((c = rx_byte(1)) < 0)
                break;
            h[n] = (uint8_t)c;
        }
        if (n < 8) {
            rx_trouble++;
            continue;
        }
        cmd = h[0]; seq = h[1]; n = h[2] | ((uint32_t)h[3] << 8); arg = get32(h + 4);
        if (n > FW_MAX_PAYLOAD) {
            rx_trouble++;
            continue;                   /* not a frame: hunt again */
        }
        {
            uint32_t i, crc = 0;
            uint8_t t[4];
            for (i = 0; i < n + 4; i++) {
                if ((c = rx_byte(1)) < 0)
                    break;
                if (i < n)
                    page[i] = (uint8_t)c;
                else
                    t[i - n] = (uint8_t)c;
            }
            if (i < n + 4) {
                rx_trouble++;
                continue;               /* the sender stopped in mid-frame */
            }
            crc = crc_ram(crc_ram(0xFFFFFFFFu, h, 8), page, n);
            if (~crc != get32(t)) {
                rx_trouble++;
                reply(cmd, seq, FW_E_CRC, 0);
                continue;
            }
        }
        if (cmd == FW_CMD_HELLO && n == 0) {
            static const char note[] = "Hamnix Micro stage-0: waits for a host for ever; starts only an image whose CRC is right";
            uint8_t *p = txbuf + 12;
            uint32_t bad = image_check();
            put32(p + 4 * FW_HI_PROTO, FW_PROTO);
            put32(p + 4 * FW_HI_S0VER, FW_S0_VERSION);
            put32(p + 4 * FW_HI_PAGE, FW_PAGE);
            put32(p + 4 * FW_HI_APP, FW_APP_START);
            put32(p + 4 * FW_HI_MAIN, FW_MAIN_START);
            put32(p + 4 * FW_HI_LIMIT, FW_BASE_END);
            put32(p + 4 * FW_HI_MAXP, FW_MAX_PAYLOAD);
            put32(p + 4 * FW_HI_REASON, why);
            put32(p + 4 * FW_HI_IMAGE, bad);
            put32(p + 4 * FW_HI_STATE, image_state());
            put32(p + 4 * FW_HI_LEN, hdr(FW_HDR_W_LEN));
            put32(p + 4 * FW_HI_CRC, hdr(FW_HDR_W_CRC));
            put32(p + 4 * FW_HI_WDT, wdt_running());
            put32(p + 4 * FW_HI_UNLOCKED, unlocked == FW_UNLOCK_KEY);
            put32(p + 4 * FW_HI_RXERR, rx_trouble);
            put32(p + 4 * FW_HI_WRITE_END, FW_WRITE_END);
            for (out = 0; note[out]; out++)
                p[4 * FW_HI_WORDS + out] = (uint8_t)note[out];
            out += 4 * FW_HI_WORDS;
            st = FW_OK;
        } else if (cmd == FW_CMD_CRCS && n == 4) {
            uint32_t count = get32(page);
            if (count < 1 || count > FW_MAX_CRCS || !page_ok(arg) || count > (FW_WRITE_END - arg) / FW_PAGE) {
                st = FW_E_RANGE;
            } else {
                for (uint32_t i = 0; i < count; i++) {
                    put32(txbuf + 12 + 4 * i, ~crc_flash(0xFFFFFFFFu, arg + i * FW_PAGE, FW_PAGE));
                    wdt_feed();
                }
                out = 4 * count;
                st = FW_OK;
            }
        } else if (cmd == FW_CMD_READ && n == 4) {
            /* reading changes nothing; it lets the host rewrite the base's
             * table page with the state of a new trial (an update of the
             * overflow part alone) without having the base's file */
            uint32_t count = get32(page);
            if (count < 4 || count > FW_MAX_READ || (count & 3) != 0 || (arg & 3) != 0 || arg < FW_APP_START || arg >= FW_WRITE_END
                    || count > FW_WRITE_END - arg) {
                st = FW_E_RANGE;
            } else {
                for (uint32_t i = 0; i < count; i += 4)
                    put32(txbuf + 12 + i, flash_rd(arg + i));
                out = count;
                st = FW_OK;
            }
        } else if (cmd == FW_CMD_PAGE && n == FW_PAGE) {
            st = cmd_page(arg);
        } else if (cmd == FW_CMD_ERASE && n == 0) {
            st = cmd_erase(arg);
        } else if (cmd == FW_CMD_UNLOCK && n == 0) {
            if (arg == FW_UNLOCK_KEY) {
                unlocked = FW_UNLOCK_KEY;
                st = FW_OK;
            } else {
                st = FW_E_KEY;
            }
        } else if (cmd == FW_CMD_BOOT && n == 0) {
            uint32_t bad = image_check();
            if (bad != 0 || hdr(FW_HDR_W_CRC) != arg) {
                st = FW_E_IMAGE | (bad << 8);
            } else {
                reply(cmd, seq, FW_OK, 0);
                reset();
            }
        }
        reply(cmd, seq, st, out);
    }
}

/* ---- starting the image ------------------------------------------------------ */
static void start_wdt(void)
{
    if (wdt_running()) {
        wdt_feed();                     /* it cannot be configured again: a full period at least */
        return;
    }
    reg_wr(WDT_CRV, FW_WDT_SECONDS * 32768u - 1);
    reg_wr(WDT_CONFIG, 1);              /* runs while the processor sleeps; pauses under a debugger */
    reg_wr(WDT_TASKS_START, 1);
}

/* Does not return when the image is started. */
static void fl_boot(void)
{
    uint32_t state;
    if (image_check() != 0) {
        why = FW_WHY_NO_IMAGE;
        return;
    }
    state = image_state();
    if (state == FW_STATE_FRESH) {
        /* A new image: one start, with the watchdog running.  If it does
         * not confirm itself (`halt fwconfirm`, which tools/hmflash.py
         * types) the next reset finds it tried and stays here.           */
        start_wdt();
        if (fl_write_word(FW_MAIN_START + FW_HDR_OFF + 4 * FW_HDR_W_TRIED, 0) != 0
                || hdr(FW_HDR_W_TRIED) != 0) {
            why = FW_WHY_STATE;
            return;
        }
    } else if (state != FW_STATE_CONFIRMED) {
        why = FW_WHY_TRIAL;
        return;
    }
    hw_start_image(FW_MAIN_START);
}

static void fl_confirm(void)
{
    uint32_t state = image_state();
    if (image_check() != 0) {
        say("[fw] confirm: the image in flash does not pass its check; nothing written\r\n");
    } else if (state == FW_STATE_CONFIRMED) {
        say("[fw] confirm: this image is confirmed already\r\n");
    } else if (fl_write_word(FW_MAIN_START + FW_HDR_OFF + 4 * FW_HDR_W_CONFIRMED, 0) == 0
               && hdr(FW_HDR_W_CONFIRMED) == 0) {
        say("[fw] confirm: image confirmed\r\n");
    } else {
        say("[fw] confirm: THE STATE WORD COULD NOT BE WRITTEN\r\n");
    }
    if (wdt_running()) {
        /* The watchdog of the trial boot cannot be stopped; only its own
         * reset clears it.  Wait for that here rather than let it strike
         * a running system.                                              */
        say("[fw] restarting when the trial watchdog expires (15 s at most)\r\n");
        hw_uart_drain();
        for (uint32_t n = 0; n < HW_WDT_WAIT_POLLS; n++)
            if ((n & (HW_LED_POLLS - 1)) == 0)
                hw_led_toggle();
    }
    reset();
}

void fl_main(uint32_t mode)
{
    unlocked = 0;
    rx_trouble = 0;
    ticks = 0;
    why = FW_WHY_ASKED;
    crc_init();
    if (mode == FW_MODE_BOOT)
        fl_boot();                      /* returns only when the image is not started */
    reg_wr(NVMC_ICACHECNF, 0);          /* nothing is run from flash from here on */
    hw_uart_init();
    if (mode == FW_MODE_CONFIRM)
        fl_confirm();
    say("\r\n[fw] Hamnix Micro stage-0 flasher: ");
    say(why == FW_WHY_ASKED ? "update requested" : why == FW_WHY_NO_IMAGE ? "no valid system image in flash" :
        why == FW_WHY_TRIAL ? "the new image was started once and did not confirm" : "the image could not be marked as tried");
    say("\r\n[fw] nothing is started until an image passes its check; send one with tools/hmflash.py\r\n");
    serve();
}
