# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
# The session of tests/imxrt/kitidx.sh (sourced by tests/imxrt/kitsys.sh).
sh 'echo ki-ls; ls /sd/mp3'
sh 'echo ki-info; play -i /sd/mp3/s44.mp3'
# half a second in: the frame is looked up in the index
sh 'echo ki-play; play -o /dev/null -t 500 /sd/mp3/s44.mp3; echo ki-st $status'
sh 'echo ki-whole; play -o /dev/null /sd/mp3/s44.mp3; echo ki-st2 $status; echo ki-end'
