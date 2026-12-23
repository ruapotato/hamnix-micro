/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 Yevhenii Ponomar */
/* Hamnix Micro -- the program run-time's functions (user/rt/rt.ad,
 * kernel/rt.ad) as C sees them.  They are Adder functions: every argument is
 * a 64-bit slot, so every parameter here is int64_t or uint64_t; what they
 * return is the Adder type's C twin.                                       */
#ifndef WASMRT_H
#define WASMRT_H
#include <stdint.h>

uint64_t hmicro_alloc(uint64_t bytes);
void     hmicro_free(uint64_t p);
uint64_t hmicro_ticks_us(void);
uint64_t hmicro_getenv(uint64_t name);
uint64_t rt_memcpy(uint64_t dst, uint64_t src, uint64_t n);
uint64_t rt_memmove(uint64_t dst, uint64_t src, uint64_t n);
uint64_t rt_memset(uint64_t dst, uint64_t c, uint64_t n);

void     sys_exit(uint64_t code);
int32_t  sys_open(uint64_t path);
int32_t  sys_open_mode(uint64_t path, int64_t mode);
int32_t  sys_create(uint64_t path, uint64_t flags, uint64_t mode);
int32_t  sys_close(int64_t fd);
int64_t  sys_read(int64_t fd, uint64_t buf, uint64_t count);
int64_t  sys_write(int64_t fd, uint64_t buf, uint64_t count);
int64_t  sys_lseek(int64_t fd, int64_t off, int64_t whence);
int32_t  sys_remove(uint64_t path);
int32_t  sys_rename(uint64_t from, uint64_t to);
int32_t  sys_mkdir(uint64_t path);
int64_t  sys_stat_p9(uint64_t path, uint64_t buf, uint64_t nbuf);
int64_t  sys_fstat_p9(int64_t fd, uint64_t buf, uint64_t nbuf);
int32_t  sys_sleep_ms(uint64_t ms);
int32_t  sys_yield(void);
#endif
