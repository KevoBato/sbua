#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Batocera calls this before and after every game: event system emulator core rom
case "$2" in
    n64|gb|gbc|gb2players) python3 /userdata/system/add-ons/tpak2game/tpak.py hook "$@" ;;
esac
exit 0
