#!/bin/bash
# Installer for IPv6 Fix: stops downloads from GitHub (add-on installs,
# AppImages, the Updater) failing over IPv6, which happens on Wi-Fi when
# the router gives Batocera an IPv6 address. Installed as the Batocera
# service "ipv6fix" (System Settings > Services), which runs at every boot.
#
# It keeps each connection's IPv6 flow label (net.core.txrehash=0) instead
# of Linux changing it, which GitHub's servers answer with a reset. See the
# service file for the details. IPv6 itself stays on.

APPNAME="IPv6 Fix"
service_name="ipv6fix"
service_file="/userdata/system/services/$service_name"
base_url="https://github.com/KevoBato/sbua/raw/main/ipv6fix"
tmp_service="/tmp/sbua-ipv6fix-service.$$"

fail() {
    echo "$1"
    rm -f "$tmp_service"
    exit 1
}

echo "Installing $APPNAME..."

wget -q -O "$tmp_service" "$base_url/extra/ipv6fix-service" || fail "Failed to download the $APPNAME service."
grep -q 'SBUA add-on IPv6 Fix' "$tmp_service" || fail "The downloaded $APPNAME service is not valid."

if [ ! -e /proc/sys/net/core/txrehash ]; then
    rm -f "$tmp_service"
    echo "$APPNAME isn't needed on this system: its Linux kernel doesn't change flow labels this way."
    exit 0
fi

mkdir -p /userdata/system/services
mv -f "$tmp_service" "$service_file"
chmod +x "$service_file"
batocera-services enable "$service_name" >/dev/null 2>&1
bash "$service_file" start || fail "$APPNAME could not start."

echo ""
echo "$APPNAME is installed and on. It starts at every boot."
echo "Downloads over IPv6 no longer get reset by GitHub's servers."
echo "Turn it off in System Settings > Services, or uninstall it from SBUA."
