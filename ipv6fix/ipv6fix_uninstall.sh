#!/bin/bash
# Uninstaller for IPv6 Fix, installed by ipv6fix.sh: puts net.core.txrehash
# back to the Linux default and removes the service.

APPNAME="IPv6 Fix"
service_name="ipv6fix"
service_file="/userdata/system/services/$service_name"

echo "Removing $APPNAME..."

if [ -f "$service_file" ]; then
    bash "$service_file" stop
    batocera-services disable "$service_name" >/dev/null 2>&1
    rm -f "$service_file"
fi
# In case the service file was already gone
[ -w /proc/sys/net/core/txrehash ] && echo 1 > /proc/sys/net/core/txrehash
rm -f /run/sbua-ipv6fix.previous

echo "$APPNAME has been removed. Linux changes IPv6 flow labels again (its default)."
