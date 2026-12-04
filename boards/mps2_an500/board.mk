# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# BOARD=qemu-mps2 (the default): QEMU `-M mps2-an500`, the machine every test
# of `make test` runs on.  Its sizes (config.ad, progs.ad, shell.ad) are the
# roomy ones.
IMAGES := hmicro monitor ktest selftest faulttest
# This board has a display (a fake e-paper panel, drivers/display/): its
# images link the glyph table.
BOARD_COBJS := $(B)/c/font8x8.o
# The emulated SHT4x is read by Sensirion's C driver (devices.ad).
BOARD_SHT4X := 1
# The LAN9118 Ethernet controller of the machine is /net/ether0
# (drivers/net/lan9118.ad): netd and its tools run here as on the USB link.
PROGS_BOARD := netd ping nc
