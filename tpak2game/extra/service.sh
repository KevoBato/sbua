#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Batocera user service "tpak2game".
# start: puts TPak2Game in the F1 menu and connects the save sync.
# Batocera rebuilds /usr on every boot, so the menu entry is a symlink made here.
# On HippOS the app is on the desktop and under Desktop Shortcuts, and the save sync is in the game menu's start command.

APP=/userdata/system/add-ons/tpak2game
MENU=/usr/share/applications/tpak2game.desktop
HOOK=/userdata/system/scripts/tpak2game
PIDFILE=/var/run/tpak2game-watch.pid
DESKTOP=/userdata/Desktop/tpak2game.desktop
RULE=/run/udev/rules.d/71-tpak2game.rules

on_hippos() {
    # HippOS starts this as root, but its menu and its games run as the user "hippos"
    user() { if [ "$(id -u)" = 0 ]; then runuser -u hippos -- "$@"; else "$@"; fi; }
    root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo -n "$@"; fi; }
    case "$1" in
        start)
            user cp "$APP/tpak2game.desktop" "$DESKTOP" && user chmod +x "$DESKTOP"
            # lets that user reach raphnet's adapters, for real cartridges and controllers
            root mkdir -p "${RULE%/*}"
            echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="289b", GROUP="input", MODE="0660"' | root tee "$RULE" >/dev/null
            root udevadm control --reload
            root udevadm trigger --subsystem-match=hidraw --action=change
            user python3 "$APP/tpak.py" menu-on
            user python3 "$APP/tpak.py" sync
            ;;
        stop)
            user rm -f "$DESKTOP"
            root rm -f "$RULE"
            ;;
        status) [ -f "$DESKTOP" ] && echo "started" || echo "stopped" ;;
        *) echo "Usage: $0 {start|stop|status}" ;;
    esac
}

if [ -d /usr/lib/hippos ]; then
    on_hippos "$1"
    exit
fi

stop_watch() {
    [ -f "$PIDFILE" ] && start-stop-daemon -K -q -p "$PIDFILE" 2>/dev/null
    rm -f "$PIDFILE"
}

case "$1" in
    start)
        # the first release used other names
        rm -f /userdata/system/scripts/transfer-pak /usr/share/applications/transfer-pak.desktop
        if [ -f /userdata/system/services/transfer_pak ]; then
            batocera-services disable transfer_pak
            rm -f /userdata/system/services/transfer_pak
        fi
        ln -sfn "$APP/tpak2game.desktop" "$MENU"
        mkdir -p "$(dirname "$HOOK")"
        ln -sfn "$APP/hook.sh" "$HOOK" 2>/dev/null
        python3 "$APP/tpak.py" menu-on
        python3 "$APP/tpak.py" sync
        # Drives without symlinks or executable files can't run hook scripts: watch instead.
        stop_watch
        if [ ! -x "$HOOK" ]; then
            start-stop-daemon -S -b -q -m -p "$PIDFILE" --exec "$(command -v python3)" -- "$APP/tpak.py" watch
        fi
        ;;
    stop)
        stop_watch
        rm -f "$MENU" "$HOOK"
        ;;
    status)
        [ -L "$MENU" ] && echo "started" || echo "stopped"
        ;;
    *)
        echo "Usage: $0 {start|stop|status}"
        ;;
esac
