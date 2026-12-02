#!/bin/bash
# Ports launcher: calibrate the WonderFitter lightguns.
WFLG_HOME=/userdata/system/add-ons/wflightgun
if ! /userdata/system/services/wflightgun status >/dev/null 2>&1; then
    /userdata/system/services/wflightgun start
    sleep 3
fi
DISPLAY=:0 python3 -I "$WFLG_HOME/wflightgun_calibrate.py" >"$WFLG_HOME/calibrate.log" 2>&1
