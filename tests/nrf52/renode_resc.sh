#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# renode_resc.sh ELF PORT [REPL]: the Renode script the nRF52 sessions start
# from (stdout): the platform, the image started the way Adafruit's
# bootloader starts it (MSP and PC from the vector table at 0x26000), the
# console UART on a TCP server socket.  Run from the firmware root.
# XONXOFF=1 (the default): the UARTE model plays a terminal that honours
# XON/XOFF, as `picocom --flow x` does; XONXOFF=0 for a 9P session, where
# 0x13 is data.  IRQ_DELAY_US=N: every UARTE interrupt reaches the
# processor N microseconds late.
REPL="${3:-tests/nrf52/feather_nrf52840.repl}"
X=true; [ "${XONXOFF:-1}" = 0 ] && X=false
cat <<RESC
include @$(pwd)/tests/nrf52/renode/HmNrfUarte.cs
mach create "feather"
machine LoadPlatformDescription @$(pwd)/$REPL
sysbus.uart0 XonXoff $X
sysbus.uart0 IrqDelayMicroseconds ${IRQ_DELAY_US:-0}
sysbus LoadELF @$(pwd)/$1
cpu VectorTableOffset 0x26000
emulation CreateServerSocketTerminal $2 "term" false
connector Connect sysbus.uart0 term
start
RESC
