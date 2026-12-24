# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The card of tests/imxrt/kitphone2.sh (sourced by tests/imxrt/kitsys.sh,
# KITSYS_CARD_FILL, with $B): two sound files in /sd/ringtones for the
# ring tone's setting, both tests/imxrt/audio_gen.py's: "Beep 500.wav"
# (low-8bit.wav: 22050 Hz, 2048 frames of silence and 0.5 s of 500 Hz) and
# "Marker.wav" (sine-marker.wav, 44100 Hz).
mmd -i $B/card.img ::ringtones \
    && mcopy -i $B/card.img $B/music/low-8bit.wav "::ringtones/Beep 500.wav" \
    && mcopy -i $B/card.img $B/music/sine-marker.wav ::ringtones/Marker.wav
