#!/bin/bash
# WonderFitter Lightgun uninstaller for Batocera. Removes the add-on, its
# service, its udev rule and its Ports entry. Your calibration in
# /userdata/system/configs/wflightgun is kept for a reinstall.
#   curl -L https://raw.githubusercontent.com/KevoBato/sbua/main/wflightgun/wflightgun_uninstall.sh | bash

INSTALL_DIR="/userdata/system/add-ons/wflightgun"
SERVICE="/userdata/system/services/wflightgun"
PORT_SCRIPT="/userdata/roms/ports/WonderFitter Calibration.sh"
RULE="/etc/udev/rules.d/99-wflightgun.rules"

main() {
    echo "Stopping WonderFitter Lightgun..."
    batocera-services stop wflightgun 2>/dev/null
    batocera-services disable wflightgun 2>/dev/null
    [ -x "${SERVICE}" ] && "${SERVICE}" stop >/dev/null 2>&1   # in case batocera-services didn't

    echo "Removing WonderFitter Lightgun..."
    rm -f "${SERVICE}" /var/run/wflightgun.pid /var/run/wflightgun-driver.pid
    rm -f /tmp/wflightgun.state /tmp/wflightgun.calibrating
    rm -f "${PORT_SCRIPT}"
    if [ -f "${RULE}" ]; then
        rm -f "${RULE}"
        udevadm control --reload-rules 2>/dev/null
    fi
    rm -rf "${INSTALL_DIR}"

    echo "WonderFitter Lightgun has been removed."
    echo "Your calibration is kept in /userdata/system/configs/wflightgun (delete it to reset)."
}

main "$@"
