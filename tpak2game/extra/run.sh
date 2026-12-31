#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Opens the TPak2Game window.
if [ -z "$DISPLAY" ] && [ -z "$WAYLAND_DISPLAY" ] && command -v getLocalXDisplay >/dev/null; then
    DISPLAY=$(getLocalXDisplay)
    export DISPLAY
fi
APP=/userdata/system/add-ons/tpak2game
LOG=/userdata/system/logs/tpak2game.log
mkdir -p "${LOG%/*}"
cd "$APP" && exec python3 "$APP/app.py" 2>>"$LOG"
