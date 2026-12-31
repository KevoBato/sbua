#!/bin/bash
# Uninstaller for Firewall, installed by firewall.sh. Stops it, removes its
# rules (only its own: the iptables chain BUA_FIREWALL and its tc filters)
# and the service. Your list of extra ports in
# /userdata/system/configs/firewall is kept.

APPNAME="Firewall"
service_name="firewall"
service_file="/userdata/system/services/$service_name"

echo "Removing $APPNAME..."

if [ -f "$service_file" ]; then
    bash "$service_file" stop
    batocera-services disable "$service_name" >/dev/null 2>&1
    rm -f "$service_file"
fi

# In case the service file was already gone: stop its watcher and remove
# the rules directly
[ -f /run/bua-firewall.watch.pid ] && kill "$(cat /run/bua-firewall.watch.pid)" 2>/dev/null
rm -f /run/bua-firewall.watch.pid /run/bua-firewall.subnets
for ipt in iptables-legacy ip6tables-legacy iptables ip6tables; do
    command -v "$ipt" >/dev/null || continue
    while "$ipt" -w -D INPUT -j BUA_FIREWALL 2>/dev/null; do :; done
    "$ipt" -w -F BUA_FIREWALL 2>/dev/null
    "$ipt" -w -X BUA_FIREWALL 2>/dev/null
done
if command -v tc >/dev/null; then
    for dev in $(ls /sys/class/net); do
        for pref in $(tc filter show dev "$dev" ingress 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "pref") print $(i + 1)}' | sort -u); do
            [ "$pref" -ge 49100 ] && [ "$pref" -le 49199 ] && tc filter del dev "$dev" ingress pref "$pref" 2>/dev/null
        done
        if [ -e "/run/bua-firewall.clsact.$dev" ]; then
            [ -z "$(tc filter show dev "$dev" ingress 2>/dev/null)" ] && [ -z "$(tc filter show dev "$dev" egress 2>/dev/null)" ] \
                && tc qdisc del dev "$dev" clsact 2>/dev/null
            rm -f "/run/bua-firewall.clsact.$dev"
        fi
    done
fi
rm -f /run/bua-firewall.mode

echo "$APPNAME has been removed. Batocera accepts all incoming connections again."
