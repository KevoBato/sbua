#!/bin/bash
# WonderFitter Lightgun installer for Batocera (M17 / M416 + Vision Tracker).
# Run it again to update; your calibration and settings are kept.
#   curl -L https://raw.githubusercontent.com/KevoBato/sbua/main/wflightgun/wflightgun.sh | bash

REPO_URL="https://raw.githubusercontent.com/KevoBato/sbua/main/wflightgun"
INSTALL_DIR="/userdata/system/add-ons/wflightgun"
SERVICE="/userdata/system/services/wflightgun"
PORT_SCRIPT="/userdata/roms/ports/WonderFitter Calibration.sh"

# Pure-Python Bluetooth LE library. Batocera has no pip, so the wheels are
# fetched from PyPI and unpacked into the add-on folder. dbus-fast's compiled
# speedups are removed so the code runs on any Batocera Python version.
BLEAK_VERSION="3.1.0"
DBUS_FAST_VERSION="5.2.0"

# Download the py3 wheel of a PyPI package, or any wheel if there is none
# (dbus-fast ships .py files beside its compiled modules), into $3.
fetch_wheel() {
    local pkg="$1" ver="$2" out="$3" url
    url="$(wget -q -O - "https://pypi.org/pypi/${pkg}/${ver}/json" | python3 -I -c '
import json, sys
files = [u for u in json.load(sys.stdin)["urls"] if u["packagetype"] == "bdist_wheel"]
pure = [u for u in files if u["filename"].endswith("-none-any.whl")]
x86 = [u for u in files if "manylinux" in u["filename"] and "x86_64" in u["filename"]]
pick = (pure or x86 or files)
print(pick[0]["url"] if pick else "")
')"
    [ -n "${url}" ] || return 1
    wget -q -O "${out}" "${url}"
}

# main runs in a subshell, so its set and trap stay inside it. The BUA app
# sources this script and has its own EXIT trap, which would be replaced.
main() (
    set -euo pipefail
    local tmp f
    tmp="$(mktemp -d)"
    trap "rm -rf '${tmp}'" EXIT

    echo "Downloading WonderFitter Lightgun..."
    for f in wflightgun.py v4l2cap.py wflightgun_calibrate.py wflightgun-service.sh \
             99-wflightgun.rules wflightgun-calibration-port.sh WONDERFITTER_INFO.txt; do
        wget -q -O "${tmp}/${f}" "${REPO_URL}/${f}" || { echo "Failed to download ${f}"; exit 1; }
    done

    echo "Downloading the Bluetooth library (bleak ${BLEAK_VERSION})..."
    mkdir -p "${tmp}/pylib"
    fetch_wheel bleak "${BLEAK_VERSION}" "${tmp}/bleak.whl" || { echo "Failed to download bleak"; exit 1; }
    fetch_wheel dbus-fast "${DBUS_FAST_VERSION}" "${tmp}/dbus_fast.whl" || { echo "Failed to download dbus-fast"; exit 1; }
    python3 -I - "${tmp}" <<'EOF'
import sys, zipfile, pathlib
tmp = pathlib.Path(sys.argv[1])
for whl in ("bleak.whl", "dbus_fast.whl"):
    zipfile.ZipFile(tmp / whl).extractall(tmp / "pylib")
# keep dbus-fast pure Python: drop compiled modules built for one Python version
for so in (tmp / "pylib").rglob("*.so"):
    so.unlink()
EOF

    # Stop a running copy (an update) only once the downloads have succeeded.
    if [ -x "${SERVICE}" ]; then
        batocera-services stop wflightgun || true
    fi

    echo "Installing to ${INSTALL_DIR}"
    mkdir -p "${INSTALL_DIR}" "$(dirname "${SERVICE}")" "$(dirname "${PORT_SCRIPT}")"
    rm -rf "${INSTALL_DIR}/pylib" "${INSTALL_DIR}/__pycache__"
    cp -r "${tmp}/pylib" "${INSTALL_DIR}/pylib"
    for f in wflightgun.py v4l2cap.py wflightgun_calibrate.py 99-wflightgun.rules WONDERFITTER_INFO.txt; do
        cp "${tmp}/${f}" "${INSTALL_DIR}/"
    done
    chmod +x "${INSTALL_DIR}/wflightgun.py" "${INSTALL_DIR}/wflightgun_calibrate.py"

    sed "s#^WFLG_HOME=.*#WFLG_HOME=\"\${WFLG_HOME:-${INSTALL_DIR}}\"#" "${tmp}/wflightgun-service.sh" > "${SERVICE}"
    chmod +x "${SERVICE}"

    cp "${tmp}/wflightgun-calibration-port.sh" "${PORT_SCRIPT}"
    chmod +x "${PORT_SCRIPT}"

    batocera-services enable wflightgun
    batocera-services start wflightgun

    echo "WonderFitter Lightgun is installed and running."
    echo "1. Plug in the Vision Tracker and point it so it sees the whole screen."
    echo "2. Switch a gun on - it connects by itself (no pairing needed)."
    echo "3. Run Ports > WonderFitter Calibration and shoot the 4 targets."
    echo "Magazine flicks: 1 = reload, 2 = coin, 3 = start, 4 = exit game."
    echo "Info: ${INSTALL_DIR}/WONDERFITTER_INFO.txt"
)

# Called on the last line so the whole script is downloaded before it runs.
main "$@"
