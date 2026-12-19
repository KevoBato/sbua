#!/bin/bash
# Legion Go Fixes service for Batocera (installed as
# /userdata/system/services/legiongofixes). Makes the settings button F1
# and the right touchpad a mouse, and at every boot sets what doesn't last
# a reboot (flat touchpad acceleration, the GitHub download fix).
# See legiongo_daemon.py.

LGF_HOME="${LGF_HOME:-/userdata/system/add-ons/legiongofixes}"
PIDFILE=/var/run/legiongofixes.pid
LOG=/userdata/system/logs/legiongofixes.log

case "$1" in
    start)
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "legiongofixes already running"; exit 0
        fi
        mkdir -p "$(dirname "$LOG")"
        # flat touchpad acceleration in labwc's settings, GitHub download fix
        python3 -I "$LGF_HOME/legiongo_setup.py" boot >> "$LOG" 2>&1
        nohup python3 -I -u "$LGF_HOME/legiongo_daemon.py" >> "$LOG" 2>&1 < /dev/null &
        echo $! > "$PIDFILE"
        ;;
    stop)
        if [ -f "$PIDFILE" ]; then
            kill "$(cat "$PIDFILE")" 2>/dev/null
            rm -f "$PIDFILE"
        fi
        ;;
    status)
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "running"
        else
            echo "stopped"; exit 1
        fi
        ;;
    restart)
        "$0" stop; sleep 1; "$0" start
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        ;;
esac
