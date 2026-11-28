/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* The flasher's hardware, on the PC (see boot/nrf52/flasher.c): the flash
 * and its controller as tests/nrf52/renode/HmNrfNvmc.cs models them (no
 * write without WEN, bits only 1 -> 0, erase by page with EEN), the
 * watchdog's registers, and the UART as this process's stdin and stdout.
 * fwsim.c defines everything declared here.  Counters that the tests read
 * record every register write to the flash controller and every operation
 * outside the allowed range.                                              */
#ifndef HMICRO_HW_HOST_H
#define HMICRO_HW_HOST_H
#include <stdint.h>

#define HW_RAM_LO       0x20000000u
#define HW_RAM_HI       0x20040000u
#define HW_NVMC_SPINS     1000u
#define HW_RX_GAP_POLLS   300u          /* a poll with nothing to read takes 1 ms here */
#define HW_LED_POLLS      64u
#define HW_BEACON_POLLS   3000u
#define HW_WDT_WAIT_POLLS 1000u

uint32_t reg_rd(uint32_t a);
void reg_wr(uint32_t a, uint32_t v);
uint32_t flash_rd(uint32_t a);
void flash_wr(uint32_t a, uint32_t v);
int hw_uart_rx(uint8_t *c);
int hw_uart_error(void);
void hw_uart_tx(const uint8_t *p, uint32_t n);
void hw_uart_drain(void);
void hw_uart_init(void);
void hw_led_toggle(void);
void hw_start_image(uint32_t vectors);
#endif
