#!/bin/bash
#
# WonderFitter lightgun service for Batocera.
# Install as /userdata/system/services/wflightgun (no extension), make it
# executable, then enable it from EmulationStation (System settings >
# Services) or with `batocera-services enable wflightgun`.
#
# Each start re-applies the runtime bits that do not survive a reboot:
#  - the udev rule that tags the virtual guns as lightguns
#  - lifting Batocera's uvcvideo bandwidth_cap, which truncates the
#    Vision Tracker's frames (the default cap of 1000 B is far too small)

WFLG_HOME="${WFLG_HOME:-/userdata/system/add-ons/wflightgun}"
PIDFILE="/var/run/wflightgun.pid"
LOG="$WFLG_HOME/wflightgun.log"
LOG_MAX_BYTES=1048576
RULE_SRC="$WFLG_HOME/99-wflightgun.rules"
RULE_DST="/etc/udev/rules.d/99-wflightgun.rules"

running() {
    [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

setup_system() {
    if [ -f "$RULE_SRC" ] && ! cmp -s "$RULE_SRC" "$RULE_DST"; then
        cp -f "$RULE_SRC" "$RULE_DST"
        udevadm control --reload-rules 2>/dev/null
    fi
    if [ -w /sys/module/uvcvideo/parameters/bandwidth_cap ]; then
        echo 0 > /sys/module/uvcvideo/parameters/bandwidth_cap
    fi
    modprobe uinput 2>/dev/null
}

start() {
    if running; then
        echo "WonderFitter lightgun is already running (pid $(cat "$PIDFILE"))"
        return 0
    fi
    if [ ! -f "$WFLG_HOME/wflightgun.py" ]; then
        echo "wflightgun.py not found in $WFLG_HOME"
        return 1
    fi
    setup_system
    # Own process group so stop ends the loop and python together; close
    # inherited fds above stderr (the BUA app reads installs through fd 9).
    WFLG_HOME="$WFLG_HOME" LOG="$LOG" MAXB="$LOG_MAX_BYTES" \
    setsid bash -c '
        for fd in "/proc/$$/fd"/*; do
            fd="${fd##*/}"
            [ "$fd" -gt 2 ] && eval "exec ${fd}>&-"
        done
        while true; do
            if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt "$MAXB" ]; then
                mv -f "$LOG" "$LOG.1"
            fi
            python3 -I "$WFLG_HOME/wflightgun.py" >>"$LOG" 2>&1
            echo "$(date "+%F %T") wflightgun exited with status $?; restarting in 5s" >>"$LOG"
            sleep 5
        done' >/dev/null 2>&1 < /dev/null &
    echo $! > "$PIDFILE"
    echo "WonderFitter lightgun started (pid $!), log: $LOG"
}

stop() {
    if running; then
        pg="$(cat "$PIDFILE")"
        # stop the respawn loop first, then let python disconnect the guns
        kill -TERM "$pg" 2>/dev/null
        if [ -f /var/run/wflightgun-driver.pid ]; then
            kill -TERM "$(cat /var/run/wflightgun-driver.pid)" 2>/dev/null
        fi
        for i in $(seq 1 30); do
            pgrep -g "$pg" >/dev/null 2>&1 || break
            sleep 0.2
        done
        kill -KILL -- "-$pg" 2>/dev/null
        rm -f "$PIDFILE" /var/run/wflightgun-driver.pid
        echo "WonderFitter lightgun stopped"
    else
        rm -f "$PIDFILE"
        echo "WonderFitter lightgun is not running"
    fi
}

case "$1" in
    start)   start ;;
    stop)    stop ;;
    restart) stop; sleep 1; start ;;
    status)
        if running; then echo "WonderFitter lightgun is running (pid $(cat "$PIDFILE")), log: $LOG"
        else echo "WonderFitter lightgun is stopped"; exit 1; fi ;;
    *) echo "Usage: $0 {start|stop|restart|status}"; exit 1 ;;
esac
