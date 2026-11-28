/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- the flasher's hardware on the nRF52840 (flasher.c says
 * what each of these is for).  NEVER RUN ON THE CHIP as of this commit;
 * docs/update.md lists what it assumes.
 *
 * The UART is UARTE0 on the Feather's TX/RX pins, 115200 8N1, polled, with
 * the register sequence of soc/nrf52/uarte_onebyte.ad, the receive path
 * that has run on the board: one byte per DMA transfer, the ENDRX event
 * cleared before STARTRX; bytes that arrive between transfers wait in the
 * UARTE's own FIFO.  Register addresses are Nordic's (nrf52840.h), the
 * same numbers as soc/nrf52840/soc.ad, soc/nrf52/uarte_onebyte.ad and
 * soc/nrf52/gpio.ad, which tests/nrf52/check_regs.py checks against the
 * header; tests/nrf52/check_image.py compares this file's with those.    */
#ifndef HMICRO_HW_NRF52_H
#define HMICRO_HW_NRF52_H
typedef unsigned int uint32_t;
typedef unsigned char uint8_t;

#define HW_RAM_LO       0x20000000u
#define HW_RAM_HI       0x20040000u
/* Times, in polls of a loop (no timer is used).  About 0.4 us a poll at
 * 64 MHz by counting instructions, not measured: nothing depends on the
 * exact value.                                                            */
#define HW_NVMC_SPINS     20000000u     /* READY: an erase is 85 ms with the processor stalled */
#define HW_RX_GAP_POLLS   (1u << 20)    /* a frame is given up when no byte came for this long (~0.4 s) */
#define HW_LED_POLLS      (1u << 18)    /* the LED changes this often (~0.1 s) */
#define HW_BEACON_POLLS   (1u << 23)    /* a line of text after this much silence (~3 s) */
#define HW_TX_SPINS       4000000u      /* a transmission that does not end is given up */
#define HW_STOP_SPINS     200000u
#define HW_CLOCK_SPINS    2000000u      /* = WAIT_SPINS in soc/nrf52840/soc.ad */
#define HW_WDT_WAIT_POLLS 0x7FFFFFFFu   /* waiting for the watchdog's reset: far more than 15 s */

#define UARTE0          0x40002000u
#define U_STARTRX       (UARTE0 + 0x000)
#define U_STOPRX        (UARTE0 + 0x004)
#define U_STARTTX       (UARTE0 + 0x008)
#define U_STOPTX        (UARTE0 + 0x00C)
#define U_EV_ENDRX      (UARTE0 + 0x110)
#define U_EV_ENDTX      (UARTE0 + 0x120)
#define U_EV_ERROR      (UARTE0 + 0x124)
#define U_EV_RXTO       (UARTE0 + 0x144)
#define U_EV_TXSTOPPED  (UARTE0 + 0x158)
#define U_SHORTS        (UARTE0 + 0x200)
#define U_INTENCLR      (UARTE0 + 0x308)
#define U_ERRORSRC      (UARTE0 + 0x480)
#define U_ENABLE        (UARTE0 + 0x500)
#define U_PSEL_RTS      (UARTE0 + 0x508)
#define U_PSEL_TXD      (UARTE0 + 0x50C)
#define U_PSEL_CTS      (UARTE0 + 0x510)
#define U_PSEL_RXD      (UARTE0 + 0x514)
#define U_BAUDRATE      (UARTE0 + 0x524)
#define U_RXD_PTR       (UARTE0 + 0x534)
#define U_RXD_MAXCNT    (UARTE0 + 0x538)
#define U_TXD_PTR       (UARTE0 + 0x544)
#define U_TXD_MAXCNT    (UARTE0 + 0x548)
#define U_CONFIG        (UARTE0 + 0x56C)
#define U_BAUD_115200   0x01D60000u
#define CLOCK_HFCLKSTART    0x40000000u
#define CLOCK_EV_HFCLKSTARTED 0x40000100u
#define CLOCK_HFCLKSTAT     0x4000040Cu
#define P0_OUTSET       0x50000508u
#define P0_PIN_CNF0     0x50000700u
#define P1_OUT          0x50000804u
#define P1_OUTSET       0x50000808u
#define P1_OUTCLR       0x5000080Cu
#define P1_PIN_CNF0     0x50000A00u
#define PIN_TX          25u             /* P0.25 = PIN_TX of boards/feather_nrf52840/board.ad */
#define PIN_RX          24u             /* P0.24 = PIN_RX */
#define LED_EXPRESS     15u             /* P1.15 = PIN_LED_EXPRESS - 32 */
#define LED_SENSE       9u              /* P1.09 = PIN_LED_SENSE - 32 */
#define BOOTCFG         0x000FD800u     /* the bootloader's configuration block: read only */
#define MPU_CTRL        0xE000ED94u
#define SCB_VTOR        0xE000ED08u

static inline uint32_t reg_rd(uint32_t a) { return *(volatile uint32_t *)a; }
static inline void reg_wr(uint32_t a, uint32_t v) { *(volatile uint32_t *)a = v; }
static inline uint32_t flash_rd(uint32_t a) { return *(volatile const uint32_t *)a; }
/* the processor's write to a flash address (NVMC.CONFIG = WEN makes it a program operation) */
static inline void flash_wr(uint32_t a, uint32_t v) { *(volatile uint32_t *)a = v; }

void fl_start_image(uint32_t vectors);  /* crt.S */
static inline void hw_start_image(uint32_t vectors) { fl_start_image(vectors); }

static uint8_t hw_rxb[4];
static uint32_t hw_led_bit;

static void hw_wait(uint32_t event, uint32_t spins)
{
    for (uint32_t n = 0; n < spins; n++)
        if (reg_rd(event) != 0)
            return;
}

static void hw_rx_arm(void)
{
    reg_wr(U_EV_ENDRX, 0);              /* before STARTRX: a byte in the FIFO ends the new transfer at once */
    reg_wr(U_RXD_PTR, (uint32_t)hw_rxb);
    reg_wr(U_RXD_MAXCNT, 1);
    reg_wr(U_STARTRX, 1);
}

static int hw_uart_rx(uint8_t *c)
{
    if (reg_rd(U_EV_ENDRX) == 0)
        return 0;
    *c = hw_rxb[0];
    hw_rx_arm();
    return 1;
}

/* overrun, framing, break: cleared, counted by the caller; the bytes they
 * cost show up as a frame whose CRC is wrong */
static int hw_uart_error(void)
{
    if (reg_rd(U_EV_ERROR) == 0)
        return 0;
    reg_wr(U_EV_ERROR, 0);
    reg_wr(U_ERRORSRC, reg_rd(U_ERRORSRC));
    return 1;
}

/* `p` must be in RAM (EasyDMA cannot read flash; everything of the flasher is in RAM) */
static void hw_uart_tx(const uint8_t *p, uint32_t n)
{
    if (n == 0)
        return;
    reg_wr(U_EV_ENDTX, 0);
    reg_wr(U_TXD_PTR, (uint32_t)p);
    reg_wr(U_TXD_MAXCNT, n);
    reg_wr(U_STARTTX, 1);
    for (uint32_t s = 0; s < HW_TX_SPINS; s++)
        if (reg_rd(U_EV_ENDTX) != 0)
            return;
    reg_wr(U_STOPTX, 1);
}

/* hw_uart_tx returns when the last byte is out (ENDTX); a little longer for
 * its stop bit and the adapter before a reset takes the pin away */
static void hw_uart_drain(void)
{
    for (volatile uint32_t n = 0; n < 200000u; n++)
        ;
}

static void hw_led_toggle(void)
{
    if (reg_rd(P1_OUT) & hw_led_bit)
        reg_wr(P1_OUTCLR, hw_led_bit);
    else
        reg_wr(P1_OUTSET, hw_led_bit);
}

/* The red LED's pin, as boards/feather_nrf52840/board.ad finds it: the
 * Sense's is P1.09, told by the board id in the bootloader's configuration. */
static uint32_t hw_led_pin(void)
{
    const volatile uint32_t *p = (const volatile uint32_t *)BOOTCFG;
    if (p[0] == 0x1E9E10F1u && p[1] == 0x20227A79u && p[2] <= 100)
        for (uint32_t i = 0; i < p[2]; i++)
            if (p[4 + 2 * i] == 208 && p[5 + 2 * i] == 0x239A0087u)
                return LED_SENSE;
    return LED_EXPRESS;
}

/* Takes the console UART over from whoever had it (the kernel, with its
 * interrupt-driven DMA receiver running; or nobody, after a reset): the
 * 32 MHz crystal for an exact baud rate, the pins, 8N1 without flow
 * control, receiver running.  Every wait is bounded.                      */
static void hw_uart_init(void)
{
    uint32_t pin = hw_led_pin();
    reg_wr(MPU_CTRL, 0);
    hw_led_bit = 1u << pin;
    reg_wr(P1_OUTSET, hw_led_bit);
    reg_wr(P1_PIN_CNF0 + 4 * pin, 3);                   /* output, input buffer disconnected */
    if ((reg_rd(CLOCK_HFCLKSTAT) & 0x10001u) != 0x10001u) {
        reg_wr(CLOCK_EV_HFCLKSTARTED, 0);
        reg_wr(CLOCK_HFCLKSTART, 1);
        hw_wait(CLOCK_EV_HFCLKSTARTED, HW_CLOCK_SPINS);
    }
    reg_wr(U_INTENCLR, 0xFFFFFFFFu);
    reg_wr(U_SHORTS, 0);
    if (reg_rd(U_ENABLE) == 8) {
        reg_wr(U_EV_RXTO, 0);
        reg_wr(U_STOPRX, 1);
        hw_wait(U_EV_RXTO, HW_STOP_SPINS);
        reg_wr(U_EV_TXSTOPPED, 0);
        reg_wr(U_STOPTX, 1);
        hw_wait(U_EV_TXSTOPPED, HW_STOP_SPINS);
    }
    reg_wr(U_ENABLE, 0);
    reg_wr(P0_OUTSET, 1u << PIN_TX);                    /* idle high before it is an output */
    reg_wr(P0_PIN_CNF0 + 4 * PIN_TX, 3);
    reg_wr(P0_PIN_CNF0 + 4 * PIN_RX, 3u << 2);          /* input, pull-up */
    reg_wr(U_PSEL_RTS, 0xFFFFFFFFu);
    reg_wr(U_PSEL_CTS, 0xFFFFFFFFu);
    reg_wr(U_PSEL_TXD, PIN_TX);
    reg_wr(U_PSEL_RXD, PIN_RX);
    reg_wr(U_BAUDRATE, U_BAUD_115200);
    reg_wr(U_CONFIG, 0);
    reg_wr(U_ERRORSRC, 0xFFFFFFFFu);
    reg_wr(U_EV_ENDTX, 0);
    reg_wr(U_EV_ENDRX, 0);
    reg_wr(U_EV_ERROR, 0);
    reg_wr(U_EV_RXTO, 0);
    reg_wr(U_ENABLE, 8);
    hw_rx_arm();
}
#endif
