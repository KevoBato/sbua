#!/bin/bash
# Installer for Firewall: a basic inbound firewall for Batocera, like a
# desktop operating system's, started at every boot as the Batocera service
# "firewall" (System Settings > Services).
#
# Devices on your local network can still reach everything (SSH, network
# share, web API...), and Batocera can still connect anywhere. New
# connections from outside the local network, i.e. the internet (often
# reachable over IPv6), are blocked. Extra ports open to everyone (e.g.
# netplay hosting): /userdata/system/configs/firewall/allow-ports.
# Works on Batocera's X11 and Wayland images, x86_64 and ARM; uses iptables
# where the kernel has it (Batocera 44) and tc filters otherwise.

APPNAME="Firewall"
service_name="firewall"
service_file="/userdata/system/services/$service_name"
config_dir="/userdata/system/configs/firewall"
base_url="https://github.com/KevoBato/sbua/raw/main/firewall"
tmp_service="/tmp/bua-firewall-service.$$"

fail() {
    echo "$1"
    rm -f "$tmp_service"
    exit 1
}

echo "Installing $APPNAME..."

# The service holds the firewall itself
echo "Downloading $APPNAME..."
wget -q --show-progress -O "$tmp_service" "$base_url/extra/firewall-service" || fail "Failed to download the firewall service."
grep -q 'BUA add-on Firewall' "$tmp_service" || fail "The downloaded firewall service is not valid."

# Can this system's kernel filter traffic at all?
bash "$tmp_service" check || fail "$APPNAME was not installed: this system's kernel has no iptables or tc filtering."

# Extra open ports: the documented file, unless one exists already
mkdir -p "$config_dir"
if [ ! -f "$config_dir/allow-ports" ]; then
    wget -q -O "$config_dir/allow-ports" "$base_url/extra/allow-ports" || fail "Failed to download allow-ports."
fi

# Install, enable at boot, and start now. Connections that are already
# open (including this one, if you install over SSH) keep working.
mkdir -p /userdata/system/services
mv -f "$tmp_service" "$service_file"
chmod +x "$service_file"
batocera-services enable "$service_name" >/dev/null 2>&1
bash "$service_file" start || fail "$APPNAME could not start. Nothing is blocked."

echo ""
echo "$APPNAME is installed and on. It starts at every boot."
echo "Your local network can still reach everything; new connections from the internet are blocked."
echo "To open ports to everyone (e.g. netplay hosting), edit $config_dir/allow-ports"
echo "and run: batocera-services restart $service_name"
echo "Turn it off in System Settings > Services, or uninstall it from SBUA."
