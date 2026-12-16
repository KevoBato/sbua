#!/bin/bash
# Legion Go Fixes installer for Batocera (original Lenovo Legion Go).
#  - Legion button (left controller) works, and becomes the hotkey
#  - Settings button (right controller) works, as F1 (opens the F1 desktop)
#  - Right touchpad moves a mouse cursor (tap = click, hold = right click)
#  - Touchscreen mapped to the rotated screen
# Run it again to update.
#   curl -L https://raw.githubusercontent.com/KevoBato/sbua/main/legiongofixes/legiongofixes.sh | bash

REPO_URL="https://raw.githubusercontent.com/KevoBato/sbua/main/legiongofixes"
INSTALL_DIR="/userdata/system/add-ons/legiongofixes"
SERVICE="/userdata/system/services/legiongofixes"
OLD_SERVICE="/userdata/system/services/legion_buttons"   # early hand-installed version

is_legion_go() {
    # The original Legion Go's controllers are USB 17ef:61eb; the Go 2 and
    # Go S use other IDs and report their buttons differently.
    grep -qs "Legion Go 8APU1" /sys/class/dmi/id/product_family && return 0
    grep -qsi "^PRODUCT=17ef/61eb/" /sys/bus/usb/devices/*/uevent
}

# main runs in a subshell, so its set and trap stay inside it. The BUA app
# sources this script and has its own EXIT trap, which would be replaced.
main() (
    set -euo pipefail
    local tmp f
    tmp="$(mktemp -d)"
    trap "rm -rf '${tmp}'" EXIT

    if ! is_legion_go; then
        echo "This isn't an original Lenovo Legion Go (or its controllers are detached)."
        echo "Legion Go Fixes only supports the original Legion Go. Nothing was changed."
        exit 1
    fi

    echo "Downloading Legion Go Fixes..."
    for f in legiongo_daemon.py legiongo_setup.py legiongo-service.sh; do
        wget -q -O "${tmp}/${f}" "${REPO_URL}/${f}" || { echo "Failed to download ${f}"; exit 1; }
    done

    # Stop a running copy (an update) only once the downloads have succeeded.
    if [ -x "${SERVICE}" ]; then
        batocera-services stop legiongofixes || true
    fi
    if [ -e "${OLD_SERVICE}" ]; then
        batocera-services stop legion_buttons 2>/dev/null || true
        batocera-services disable legion_buttons 2>/dev/null || true
        rm -f "${OLD_SERVICE}" /var/run/legion_buttons.pid
    fi

    echo "Installing to ${INSTALL_DIR}"
    mkdir -p "${INSTALL_DIR}" "$(dirname "${SERVICE}")"
    cp "${tmp}/legiongo_daemon.py" "${tmp}/legiongo_setup.py" "${INSTALL_DIR}/"
    sed "s#^LGF_HOME=.*#LGF_HOME=\"\${LGF_HOME:-${INSTALL_DIR}}\"#" "${tmp}/legiongo-service.sh" > "${SERVICE}"
    chmod +x "${SERVICE}"

    echo "Applying settings..."
    local es_input="/userdata/system/configs/emulationstation/es_input.cfg"
    [ -f "${es_input}" ] && [ ! -f "${es_input}.bak-legiongofixes" ] && cp "${es_input}" "${es_input}.bak-legiongofixes"
    python3 -I "${INSTALL_DIR}/legiongo_setup.py" apply

    batocera-services enable legiongofixes
    batocera-services start legiongofixes

    echo
    echo "Legion Go Fixes is installed and running."
    echo "- Settings button (right controller): F1 - opens the F1 desktop or file manager"
    echo "- Right touchpad: moves the cursor in desktop apps. Tap or press = click, touch and hold = right click"
    echo "- Touchscreen: follows the rotated screen"
    echo "- Legion button (left controller): becomes the hotkey after EmulationStation restarts"
    echo "  (reboot, or Main Menu > Quit > Restart EmulationStation). Legion + Start exits a game."
)

# Called on the last line so the whole script is downloaded before it runs.
main "$@"
