#!/bin/bash
# Installer for Wi-Fi Watchdog: keeps Batocera on Wi-Fi. Turns Wi-Fi power
# saving off, and when the router stops answering, reconnects in steps
# (Wi-Fi off and on, driver reload, network manager restart). Can also
# remount network shares (ROMs on a NAS) once Wi-Fi is back:
# /userdata/system/configs/wifi_watchdog/mounts. Installed as the Batocera
# service "wifi_watchdog" (System Settings > Services), which runs at every
# boot.

APPNAME="Wi-Fi Watchdog"
service_name="wifi_watchdog"
service_file="/userdata/system/services/$service_name"
config_dir="/userdata/system/configs/wifi_watchdog"
base_url="https://github.com/KevoBato/sbua/raw/main/wifiwatchdog"
tmp_service="/tmp/sbua-wifi-watchdog.$$"

fail() {
    echo "$1"
    rm -f "$tmp_service"
    exit 1
}

echo "Installing $APPNAME..."

has_wifi=0
for d in /sys/class/net/*; do [ -e "$d/phy80211" ] && has_wifi=1; done
[ "$has_wifi" = 1 ] || fail "$APPNAME was not installed: this system has no Wi-Fi adapter."

wget -q -O "$tmp_service" "$base_url/extra/wifi_watchdog" || fail "Failed to download the $APPNAME service."
grep -q 'SBUA add-on Wi-Fi Watchdog' "$tmp_service" || fail "The downloaded $APPNAME service is not valid."

# The list of network shares: the documented empty file, unless one exists
mkdir -p "$config_dir"
if [ ! -f "$config_dir/mounts" ]; then
    wget -q -O "$config_dir/mounts" "$base_url/extra/mounts" || fail "Failed to download the shares list."
fi

# Install (an update replaces the running one), enable at boot, start
mkdir -p /userdata/system/services
[ -f "$service_file" ] && bash "$service_file" stop >/dev/null 2>&1
mv -f "$tmp_service" "$service_file"
chmod +x "$service_file"
batocera-services enable "$service_name" >/dev/null 2>&1
bash "$service_file" start || fail "$APPNAME could not start."

echo ""
echo "$APPNAME is installed and running. It starts at every boot."
echo "To remount network shares when Wi-Fi comes back, list them in"
echo "$config_dir/mounts and run: batocera-services restart $service_name"
echo "Log: /userdata/system/logs/wifi_watchdog.log"
echo "Turn it off in System Settings > Services, or uninstall it from SBUA."
