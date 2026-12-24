# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitnomic.sh (sourced by tests/imxrt/kitsys.sh).
# ctl(): /dev/audioctl after a mark
sh 'def ctl(mark): { echo $mark ; cat /dev/audioctl }'
sh 'echo call on > /dev/audioctl; sleep 0.5; ctl("kn-call")'
# what `play` writes before a file at another rate: the output is the call's, and stays
sh 'echo rate 22050 > /dev/audioctl; sleep 0.5; ctl("kn-rate22")'
sh 'echo rate 48000 > /dev/audioctl; sleep 0.5; ctl("kn-rate48")'
sh 'play -q "/sd/music/A long tone.wav"; ctl("kn-played")'
sh 'echo call off > /dev/audioctl; ctl("kn-off"); echo kn-end'
