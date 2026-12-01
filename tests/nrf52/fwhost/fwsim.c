/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* fwsim -- the nRF52840 flasher (boot/nrf52/flasher.c, the very file the
 * board runs) compiled for the PC against a model of the flash, so that
 * its protocol and its flash handling can be tested without an emulator
 * (tests/nrf52/fwhost/run.sh, tests/nrf52/fwhost/test_hmflash.py).
 *
 *   fwsim unit
 *       unit tests of fl_erase_page and fl_write_word, the only two
 *       functions that change flash: every address outside the allowed
 *       range is refused before the flash controller is touched.
 *   fwsim run FLASHFILE MODE [cut-erase=N] [cut-write=N] [garble=N]
 *       fl_main(MODE) with the UART on stdin/stdout and the 1 MB flash in
 *       FLASHFILE (created erased if it does not exist; written back at
 *       every change).  A reset (AIRCR) ends the process with status 0
 *       after writing "\n[sim] reset\n"; starting the image ends it the
 *       same way with "\n[sim] start image\n".  cut-erase/cut-write: the
 *       power goes at the N-th erase (the page is left as rubbish) or the
 *       N-th word write (that word is not written): exit status 3.
 *       garble=N: the N-th byte received has a bit flipped.
 * The model is the same reading of the product specification as
 * tests/nrf52/renode/HmNrfNvmc.cs.                                        */
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define FL_HOST 1
#include "../../../boot/nrf52/flasher.c"

#define FLASH_SIZE 0x100000u
static uint8_t flash[FLASH_SIZE];
static uint8_t wcount[FLASH_SIZE / 4];
static const char *flash_path;
static uint32_t nvmc_config, wdt_run, wdt_crv, wdt_feeds;
static unsigned long nvmc_reg_writes, out_of_range, refused, overwrites, erases, words;
static long cut_erase, cut_write, garble;
static int unit;

static void save(void)
{
    FILE *f;
    if (!flash_path)
        return;
    f = fopen(flash_path, "wb");
    if (!f || fwrite(flash, 1, FLASH_SIZE, f) != FLASH_SIZE) {
        perror(flash_path);
        exit(2);
    }
    fclose(f);
}

static void stop(const char *why, int status)
{
    save();
    if (!unit) {
        fprintf(stderr, "[sim] %s; flash controller: %lu erases, %lu words, %lu refused, %lu out of range, %lu third writes; watchdog %s, fed %u times\n",
                why, erases, words, refused, out_of_range, overwrites, wdt_run ? "running" : "off", wdt_feeds);
        printf("\n[sim] %s\n", why);
        fflush(stdout);
        exit(status);
    }
}

/* The model's own statement of the rule (David, 2026-12-01): stage-0,
 * the base image and the overflow part, nothing from the Arduino data area
 * at 0xEA000 on.  Written out here, not taken from the flasher's header,
 * and checked against it, so that a wrong bound in fwimage.h fails.     */
#define MODEL_WRITE_END 0x000EA000u
_Static_assert(FW_WRITE_END == MODEL_WRITE_END, "fwimage.h's FW_WRITE_END is not the rule's 0xEA000");
_Static_assert(FW_BASE_END == 0x000AD000u && FW_OVF_START == FW_BASE_END, "the base ends, and the overflow starts, at 0xAD000");

static int allowed(uint32_t a)
{
    return a >= FW_APP_START && a < MODEL_WRITE_END;
}

uint32_t flash_rd(uint32_t a)
{
    uint32_t v;
    if (a > FLASH_SIZE - 4) {
        fprintf(stderr, "[sim] read of 0x%x: not flash\n", a);
        exit(2);
    }
    memcpy(&v, flash + a, 4);
    return v;
}

void flash_wr(uint32_t a, uint32_t v)
{
    uint32_t old;
    if (a > FLASH_SIZE - 4 || (a & 3)) {
        out_of_range++;
        return;
    }
    if (nvmc_config != 1) {
        refused++;
        return;
    }
    if (!allowed(a))
        out_of_range++;
    if (++wcount[a / 4] == 3)
        overwrites++;
    words++;
    if (cut_write > 0 && --cut_write == 0)
        stop("power cut in a word write", 3);
    memcpy(&old, flash + a, 4);
    old &= v;
    memcpy(flash + a, &old, 4);
}

uint32_t reg_rd(uint32_t a)
{
    switch (a) {
    case 0x4001E400u: return 1;
    case 0x4001E504u: return nvmc_config;
    case 0x40010400u: return wdt_run;
    default: return 0;
    }
}

void reg_wr(uint32_t a, uint32_t v)
{
    if ((a & 0xFFFFF000u) == 0x4001E000u)
        nvmc_reg_writes++;
    switch (a) {
    case 0x4001E504u:
        nvmc_config = v & 3;
        break;
    case 0x4001E508u:
        if (nvmc_config != 2) {
            refused++;
            break;
        }
        if (v >= FLASH_SIZE) {
            out_of_range++;
            break;
        }
        if (!allowed(v))
            out_of_range++;
        erases++;
        v &= ~0xFFFu;
        memset(wcount + v / 4, 0, 0x400);
        if (cut_erase > 0 && --cut_erase == 0) {
            for (uint32_t i = 0; i < 0x1000; i++)
                flash[v + i] = (uint8_t)(0xA5 ^ (i * 7));
            stop("power cut in an erase", 3);
        }
        memset(flash + v, 0xFF, 0x1000);
        break;
    case 0x40010000u:
        if (v)
            wdt_run = 1;
        break;
    case 0x40010504u:
        if (!wdt_run)
            wdt_crv = v;
        break;
    case 0x40010600u:
        if (wdt_run && v == 0x6E524635u)
            wdt_feeds++;
        break;
    case 0xE000ED0Cu:
        if (v == 0x05FA0004u)
            stop("reset", 0);
        break;
    default:
        break;
    }
}

int hw_uart_rx(uint8_t *c)
{
    struct pollfd p = { 0, POLLIN, 0 };
    if (poll(&p, 1, 1) <= 0)
        return 0;
    if (read(0, c, 1) != 1)
        stop("the host closed the line", 4);
    if (garble > 0 && --garble == 0)
        *c ^= 0x10;
    return 1;
}

int hw_uart_error(void) { return 0; }

void hw_uart_tx(const uint8_t *p, uint32_t n)
{
    while (n) {
        ssize_t k = write(1, p, n);
        if (k <= 0)
            stop("the host closed the line", 4);
        p += k;
        n -= (uint32_t)k;
    }
}

void hw_uart_drain(void) { }
void hw_uart_init(void) { }
void hw_led_toggle(void) { }

void hw_start_image(uint32_t vectors)
{
    (void)vectors;
    stop("start image", 0);
}

/* ---- unit tests of the two functions that change flash ------------------- */
static int fails, checks;

static void check(int ok, const char *what, uint32_t a)
{
    checks++;
    if (!ok) {
        fails++;
        printf("FAIL: %s (0x%x)\n", what, a);
    }
}

static int untouched(const uint8_t *before)
{
    return memcmp(flash, before, FLASH_SIZE) == 0;
}

static int unit_tests(void)
{
    static uint8_t before[FLASH_SIZE];
    /* addresses a host might send: the MBR, the SoftDevice, just below and
     * inside stage-0, the bound (the Arduino data area at 0xEA000), the
     * bootloader, its settings, the end of flash, the UICR, RAM,
     * peripherals, wrap-around */
    static const uint32_t bad[] = { 0, 0x1000, 0x25000, FW_APP_START - 0x1000, FW_APP_START - 4, FW_WRITE_END, FW_WRITE_END - 4 + 0x1000, 0xEA000, 0xEB000, 0xF3000, 0xF4000,
                                    0xFD800, 0xFE000, 0xFF000, 0xFFFFC, 0x100000, 0x10001000, 0x10001208, 0x20000000, 0x4001E504, 0xFFFFF000, 0xFFFFFFFC };
    static const uint32_t stage0[] = { FW_APP_START, FW_APP_START + 0x40, FW_APP_START + 0x1000, FW_MAIN_START - 0x1000, FW_MAIN_START - 4 };
    static const uint32_t good[] = { FW_MAIN_START, FW_MAIN_START + 0x1000, 0x60000, FW_BASE_END - 0x1000, FW_OVF_START, FW_OVF_START + 0x1000, 0xC0000, FW_WRITE_END - 0x1000 };
    unit = 1;
    for (uint32_t i = 0; i < FLASH_SIZE; i++)
        flash[i] = (uint8_t)(i * 13 + (i >> 8));
    memset(flash + FW_APP_START, 0xFF, FW_WRITE_END - FW_APP_START);
    memcpy(before, flash, FLASH_SIZE);
    for (int pass = 0; pass < 2; pass++) {
        unlocked = pass ? FW_UNLOCK_KEY : 0;
        for (unsigned i = 0; i < sizeof bad / sizeof *bad; i++) {
            nvmc_reg_writes = 0;
            check(fl_erase_page(bad[i]) == E_RANGE && fl_erase_page(bad[i] & ~0xFFFu) == E_RANGE, "erase outside the range is not refused", bad[i]);
            check(fl_write_word(bad[i], 0) == E_RANGE, "write outside the range is not refused", bad[i]);
            check(nvmc_reg_writes == 0, "the flash controller was touched for an address outside the range", bad[i]);
            check(untouched(before), "flash changed", bad[i]);
        }
    }
    unlocked = 0;
    for (unsigned i = 0; i < sizeof stage0 / sizeof *stage0; i++) {
        nvmc_reg_writes = 0;
        check(fl_erase_page(stage0[i] & ~0xFFFu) == E_RANGE && fl_write_word(stage0[i], 0) == E_RANGE, "stage-0 written while locked", stage0[i]);
        check(nvmc_reg_writes == 0 && untouched(before), "stage-0 touched while locked", stage0[i]);
    }
    unlocked = 1;                       /* not the key */
    check(fl_write_word(FW_APP_START, 0) == E_RANGE && untouched(before), "stage-0 written with a wrong unlock value", FW_APP_START);
    unlocked = 0;
    for (unsigned i = 0; i < sizeof good / sizeof *good; i++) {
        check(fl_erase_page(good[i] + 4) == E_RANGE, "erase of an address that is not a page", good[i] + 4);
        check(fl_write_word(good[i] + 2, 0) == E_RANGE, "write to an address that is not a word", good[i] + 2);
        check(untouched(before), "flash changed", good[i]);
        check(fl_write_word(good[i] + 8, 0x12345678) == 0 && flash_rd(good[i] + 8) == 0x12345678, "write inside the range", good[i]);
        check(fl_write_word(good[i] + 8, 0xFFFF0000) == 0 && flash_rd(good[i] + 8) == 0x12340000, "a write only clears bits", good[i]);
        check(nvmc_config == 0, "CONFIG left in write mode", good[i]);
        check(fl_erase_page(good[i]) == 0 && flash_rd(good[i] + 8) == 0xFFFFFFFF, "erase inside the range", good[i]);
        check(nvmc_config == 0, "CONFIG left in erase mode", good[i]);
        check(untouched(before), "erase did not restore the blank page", good[i]);
    }
    unlocked = FW_UNLOCK_KEY;
    check(fl_write_word(FW_APP_START + 8, 0) == 0 && flash_rd(FW_APP_START + 8) == 0, "stage-0 not writable when unlocked", FW_APP_START);
    check(fl_erase_page(FW_APP_START) == 0 && untouched(before), "stage-0 not erasable when unlocked", FW_APP_START);
    unlocked = 0;
    check(out_of_range == 0 && refused == 0, "the model saw an operation it should never see", (uint32_t)out_of_range);
    /* the CRC is zlib's */
    crc_init();
    check(~crc_ram(0xFFFFFFFFu, (const uint8_t *)"123456789", 9) == 0xCBF43926u, "CRC-32 of \"123456789\"", 0);
    printf("fwsim unit: %d checks, %d failures\n", checks, fails);
    return fails != 0;
}

int main(int argc, char **argv)
{
    FILE *f;
    if (argc == 2 && strcmp(argv[1], "unit") == 0)
        return unit_tests();
    if (argc < 4 || strcmp(argv[1], "run") != 0) {
        fprintf(stderr, "usage: fwsim unit | fwsim run FLASHFILE MODE [cut-erase=N] [cut-write=N] [garble=N] [wdt]\n");
        return 2;
    }
    flash_path = argv[2];
    memset(flash, 0xFF, FLASH_SIZE);
    f = fopen(flash_path, "rb");
    if (f) {
        if (fread(flash, 1, FLASH_SIZE, f) != FLASH_SIZE) {
            fprintf(stderr, "%s: not a 1 MB flash file\n", flash_path);
            return 2;
        }
        fclose(f);
    }
    for (int i = 4; i < argc; i++) {
        if (strncmp(argv[i], "cut-erase=", 10) == 0)
            cut_erase = atol(argv[i] + 10);
        else if (strncmp(argv[i], "cut-write=", 10) == 0)
            cut_write = atol(argv[i] + 10);
        else if (strncmp(argv[i], "garble=", 7) == 0)
            garble = atol(argv[i] + 7);
        else if (strcmp(argv[i], "wdt") == 0)
            wdt_run = 1;
    }
    setvbuf(stdout, NULL, _IONBF, 0);
    fl_main((uint32_t)atoi(argv[3]));
    return 0;
}
