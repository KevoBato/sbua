#!/bin/bash
# Uninstaller for Fluxer (fluxer.sh). Your Fluxer sign-in and settings in
# /userdata/system/.config/fluxer are kept, so a reinstall finds them.

APP_NAME="Fluxer"
install_dir="/userdata/system/add-ons/fluxer"

echo "Removing ${APP_NAME}..."
pkill -f "$install_dir/fluxer-x11raise" 2>/dev/null
pkill -f "$install_dir/fluxer-ctl overlay-watch" 2>/dev/null
[ -x "$install_dir/fluxer-portal" ] && "$install_dir/fluxer-portal" stop 2>/dev/null
pkill -f "$install_dir/app/fluxer( |_desktop|$)" 2>/dev/null
sleep 1
rm -rf "${install_dir:?}"
rm -f /userdata/system/.local/share/applications/fluxer.desktop
rm -f /userdata/system/.config/autostart/app.fluxer.FluxerDesktop.desktop
rm -f /userdata/system/.local/share/applications/app.fluxer.FluxerDesktop.desktop

echo "${APP_NAME} has been removed. Your sign-in is kept in /userdata/system/.config/fluxer;"
echo "delete that folder too to remove it."
