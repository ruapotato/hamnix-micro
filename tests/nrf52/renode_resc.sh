#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# renode_resc.sh ELF PORT [REPL]: the Renode script the nRF52 sessions start
# from (stdout): the platform, the flash as the bootloader's drive leaves
# it after hmicro.uf2 was copied (everything erased, then the .bin that
# lies beside the ELF -- stage-0 and the system image -- at the application
# start), a stand-in for the bootloader at address 0 that starts the
# application at every reset (tests/nrf52/fakeboot.S), the console UART on
# a TCP server socket.  Run from the firmware root.
# XONXOFF=1 (the default): the UARTE model plays a terminal that honours
# XON/XOFF, as `picocom --flow x` does; XONXOFF=0 for a 9P session, where
# 0x13 is data.  IRQ_DELAY_US=N: every UARTE interrupt reaches the
# processor N microseconds late.  FW_IMAGE=FILE: that .bin instead;
# FW_IMAGE=none: the application area stays erased.  The overflow part
# (hmicro-overflow.bin beside the ELF, when it is there) is loaded at
# 0xAD000 as hmflash.py would leave it; OVF_IMAGE=FILE: that one instead;
# OVF_IMAGE=none: the area stays erased.  MONITOR_ONLY=1: do not
# start (the caller's script goes on).  NVMC_STRICT=true: every access of
# the processor to flash goes through the NVMC model (a write without WEN
# is refused and counted; slower: the firmware-update tests set it).
# The DWT (0xE0001000: the cycle counter that soc/nrf52/delay.ad reads) is
# not modelled; its range is silenced, or every delay loop writes a warning
# a read (half a gigabyte of log for one start of an image with the QSPI
# driver, and a start too slow for the tests that time it).
REPL="${3:-tests/nrf52/feather_nrf52840.repl}"
X=true; [ "${XONXOFF:-1}" = 0 ] && X=false
APP="${NRF_APP_START:-0x26000}"
BIN="${FW_IMAGE:-${1%.elf}.bin}"
OVF="${OVF_IMAGE:-${1%.elf}-overflow.bin}"
[ "${OVF_IMAGE:-}" = "" ] && [ ! -f "$OVF" ] && OVF=none
D="$(dirname "$1")"
clang --target=thumbv7em-none-eabi -mcpu=cortex-m4 -mthumb -DAPP_START=$APP -c tests/nrf52/fakeboot.S -o "$D/fakeboot.o" \
    && llvm-objcopy -O binary "$D/fakeboot.o" "$D/fakeboot.bin" || exit 1
cat <<RESC
include @$(pwd)/tests/nrf52/renode/HmNrfUarte.cs
include @$(pwd)/tests/nrf52/renode/HmNrfNvmc.cs
mach create "feather"
machine LoadPlatformDescription @$(pwd)/$REPL
sysbus SilenceRange <0xE0001000 0x1000>
sysbus.uart0 XonXoff $X
sysbus.uart0 IrqDelayMicroseconds ${IRQ_DELAY_US:-0}
sysbus.nvmc Strict ${NVMC_STRICT:-false}
sysbus.nvmc Blank
sysbus.nvmc Factory true
sysbus LoadBinary @$(pwd)/$D/fakeboot.bin 0x0
RESC
[ "$BIN" = none ] || echo "sysbus LoadBinary @$(pwd)/$BIN $APP"
[ "$OVF" = none ] || echo "sysbus LoadBinary @$(pwd)/$OVF 0xAD000"
cat <<RESC
sysbus.nvmc Factory false
sysbus LoadSymbolsFrom @$(pwd)/$1
cpu VectorTableOffset 0x0
emulation CreateServerSocketTerminal $2 "term" false
connector Connect sysbus.uart0 term
RESC
[ "${MONITOR_ONLY:-0}" = 1 ] || echo start
