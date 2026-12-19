#!/bin/bash
# Uninstaller for Wi-Fi Watchdog, installed by wifiwatchdog.sh: stops it and
# removes the service. Your list of network shares in
# /userdata/system/configs/wifi_watchdog and its logs in
# /userdata/system/logs are kept. Wi-Fi power saving comes back with the
# next reboot.

APPNAME="Wi-Fi Watchdog"
service_name="wifi_watchdog"
service_file="/userdata/system/services/$service_name"

echo "Removing $APPNAME..."

if [ -f "$service_file" ]; then
    bash "$service_file" stop
    batocera-services disable "$service_name" >/dev/null 2>&1
    rm -f "$service_file"
fi
# In case the service file was already gone
for pidfile in /var/run/wifi_watchdog.pid /var/run/wifi_watchdog-kernel.pid; do
    [ -f "$pidfile" ] && kill "$(cat "$pidfile")" 2>/dev/null
    rm -f "$pidfile"
done
rm -f /run/wifi_watchdog.gateway

echo "$APPNAME has been removed."
