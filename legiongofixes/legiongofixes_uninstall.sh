#!/bin/bash
# Legion Go Fixes uninstaller for Batocera. Removes the service and the
# add-on and the touchpad cursor's acceleration setting, puts the Ports
# screen mode back to Batocera's default and IPv6 settings back to
# Linux's (IPv6 on; flow labels left alone if IPv6 Fix is installed). The
# touchscreen stays mapped to the screen.
#   curl -L https://raw.githubusercontent.com/KevoBato/sbua/main/legiongofixes/legiongofixes_uninstall.sh | bash

INSTALL_DIR="/userdata/system/add-ons/legiongofixes"
SERVICE="/userdata/system/services/legiongofixes"

main() {
    echo "Stopping Legion Go Fixes..."
    batocera-services stop legiongofixes 2>/dev/null
    batocera-services disable legiongofixes 2>/dev/null
    [ -x "${SERVICE}" ] && "${SERVICE}" stop >/dev/null 2>&1   # in case batocera-services didn't

    if [ -f "${INSTALL_DIR}/legiongo_setup.py" ]; then
        python3 -I "${INSTALL_DIR}/legiongo_setup.py" revert
    fi

    echo "Removing Legion Go Fixes..."
    rm -f "${SERVICE}" /var/run/legiongofixes.pid /userdata/system/logs/legiongofixes.log
    rm -rf "${INSTALL_DIR}"

    echo "Legion Go Fixes has been removed."
}

main "$@"
