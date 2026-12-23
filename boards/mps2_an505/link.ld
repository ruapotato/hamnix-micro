/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Copyright (C) 2026 David Hamner */
/* Hamnix Micro -- linker script for QEMU `-M mps2-an505` (ARM MPS2, AN505,
 * Cortex-M33), held to a Raspberry Pi RP2350's memory: 512 KB of RAM for the
 * kernel and every program, code in a flash.  Emulator only.
 *
 * The machine (QEMU 10.0 hw/arm/mps2-tz.c an505_raminfo, and `info mtree`):
 *   0x00000000 / 0x10000000  code SSRAM, 4 MB    (Non-secure / Secure alias)
 *   0x28000000 / 0x38000000  SSRAM2, 2 MB
 *   0x28200000 / 0x38200000  SSRAM3, 2 MB
 *   0x80000000               16 MB "PSRAM"       (not used here)
 *   0x40200000 / 0x50200000  CMSDK UART0..4, one every 4 KB
 * Everything runs in the Secure state (the SAU is left off, so all memory is
 * Secure, and the memory and peripheral protection controllers come out of
 * reset letting Secure accesses through); the Secure aliases are used.
 *
 * Layout:
 *   FLASH 0x10000000  the vector table (the core starts from it:
 *                     INITSVTOR), kernel code and constants; then /bin, the
 *                     ROM file table, whose programs' code runs in place
 *                     (RWPI, docs/porting.md section 5); then .data's
 *                     initial values.  An RP2350's XIP flash is at
 *                     0x10000000 too.  The image is never written: it is
 *                     the flash's stand-in.
 *   RAM   0x38000000  512 KB: kernel .data/.bss, handler (MSP) and fault
 *                     stacks, the kernel heap; the program arena: one MPU
 *                     block per process, its stack and data; at the end the
 *                     shared arena of the in-image unprivileged threads.
 * Outside the 512 KB, stand-ins for chips an RP2350 board has besides the
 * microcontroller: the RAM disk the test harness loads the card image into
 * (SSRAM3, 2 MB) and the flash chip model (drivers/flash/flash_ram.ad,
 * 1 MB at 0x38100000).
 *
 * MPU (kernel/mpu_v8.ad, PMSAv8): regions are base/limit pairs that must not
 * overlap where they grant access, so the kernel's RAM region ends where
 * the program arena begins, and the code region ends where /bin begins
 * (board.ad board_mpu_*).                                                */
ENTRY(Reset_Handler)

/* The kernel test image (ktest) is linked with __hmicro_big_ram defined
 * (board.mk LDFLAGS_ktest): its tests are written for the 16 MB of the other
 * QEMU boards, so its RAM is the machine's 16 MB at 0x80000000 instead, laid
 * out as on mps2-an386 (a 1 MB shared arena, an 11 MB program arena).  The
 * system image (hmicro) is the one held to the 512 KB.                     */
MEMORY
{
    FLASH (rx) : ORIGIN = 0x10000000, LENGTH = 4M
    RAM  (rwx) : ORIGIN = DEFINED(__hmicro_big_ram) ? 0x80000000 : 0x38000000,
                 LENGTH = DEFINED(__hmicro_big_ram) ? 16M : 512K
}

__stack_size = 0x1000;          /* handler-mode (MSP) stack: 4 KB (1,256 bytes used at the shell prompt: /proc/stacks) */
__user_size  = DEFINED(__hmicro_big_ram) ? 0x100000 : 0x1000;   /* shared user arena: 4 KB (in-image threads: none in hmicro) */
__prog_size  = DEFINED(__hmicro_big_ram) ? 0xB00000 : 0x48000;  /* program arena: 288 KB */

SECTIONS
{
    .text :
    {
        __vectors_start = .;
        KEEP(*(.vectors))
        *(.text .text.*)
        *(EXCLUDE_FILE(*romfs.o) .rodata EXCLUDE_FILE(*romfs.o) .rodata.*)
        . = ALIGN(32);
        __text_end = .;
    } > FLASH

    /* /bin: programs run in place from here (MPU region 4 while a process
     * runs: read-only and executable to it). */
    .romfs : ALIGN(256)
    {
        __romfs_start = .;
        KEEP(*romfs.o(.rodata .rodata.*))
        . = ALIGN(32);
        __romfs_end = .;
    } > FLASH

    /* No unwinder: these must stay empty (functions are `nounwind`). */
    /DISCARD/ : { *(.ARM.exidx* .ARM.extab* .ARM.attributes .comment .note*) }

    __data_load = LOADADDR(.data);
    .data : ALIGN(8)
    {
        __data_start = .;
        *(.data .data.*)
        . = ALIGN(8);
        __data_end = .;
    } > RAM AT > FLASH

    .xbss (NOLOAD) : ALIGN(8)
    {
        __xbss_start = .;
        *(.bss.tmpfs_table)
        . = ALIGN(8);
        __xbss_end = .;
    } > RAM

    .bss (NOLOAD) : ALIGN(8)
    {
        __bss_start = .;
        *(.bss .bss.*)
        *(COMMON)
        . = ALIGN(8);
        __bss_end = .;
    } > RAM

    .stack (NOLOAD) : ALIGN(8)
    {
        __stack_bottom = .;
        . = . + __stack_size;
        __stack_top = .;
    } > RAM

    .fault_stack (NOLOAD) : ALIGN(8)
    {
        . = . + 0x800;
        __fault_stack_top = .;
    } > RAM

    __flash_end = LOADADDR(.data) + SIZEOF(.data);
    __ram_end = ORIGIN(RAM) + LENGTH(RAM);

    __user_end = __ram_end;
    __user_start = __user_end - __user_size;
    __prog_end = __user_start;
    __prog_start = __prog_end - __prog_size;
    __heap_start = ALIGN(__fault_stack_top, 16);
    __heap_end = __prog_start;

    __ramdisk_start = 0x38200000;
    __ramdisk_size = 0x200000;
    __flash_model_start = 0x38100000;

    ASSERT(__vectors_start == 0x10000000, "the vector table must be at INITSVTOR (0x10000000)")
    ASSERT(__flash_end <= ORIGIN(FLASH) + LENGTH(FLASH), "the image is larger than the 4 MB flash")
    ASSERT(__heap_end >= __heap_start + 0x10000, "less than 64 KB of RAM left for the kernel heap")
    ASSERT(__user_start % 32 == 0 && __prog_start % 256 == 0, "MPU alignment of the arenas")
}
