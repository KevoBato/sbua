#!/bin/bash
# Uninstaller for LocalSend, installed by localsend.sh.
# Removes the AppImage, the Ports launcher, keys file, logo and gamelist
# entry, the log the launcher creates, the F1 Applications and desktop
# entries, and the custom.sh line that restores the F1 entry at boot. The launcher sets HOME to the
# add-on folder, so LocalSend's settings are removed with it.
# Received files in /userdata/LocalSend are kept.

APP_NAME="LocalSend"

ADDONS_DIR="/userdata/system/add-ons"
PORTS_DIR="/userdata/roms/ports"
LOGS_DIR="/userdata/system/logs"
GAME_LIST="/userdata/roms/ports/gamelist.xml"
PORT_SCRIPT="${PORTS_DIR}/${APP_NAME}.sh"
LOGO_PATH="${PORTS_DIR}/images/${APP_NAME,,}-logo.png"
CUSTOM_STARTUP="/userdata/system/custom.sh"

main() {
    echo "Removing ${APP_NAME}..."

    # ES keeps a played game's stats in memory and writes them back on the
    # next reload; removing the game through ES first drops it from memory.
    curl -s -X POST "http://127.0.0.1:1234/removegames/ports" \
        -d "<gameList><game><path>${PORT_SCRIPT}</path></game></gameList>" >/dev/null 2>&1

    pkill -x localsend_app 2>/dev/null
    rm -rf "${ADDONS_DIR:?}/${APP_NAME,,}"
    rm -f "${PORT_SCRIPT}" "${PORT_SCRIPT}.keys" "${LOGO_PATH}"
    rm -f "${LOGS_DIR}/${APP_NAME,,}.log"

    # F1 Applications and desktop entries, and the custom.sh restore line
    rm -f "/usr/share/applications/${APP_NAME}.desktop" "/userdata/system/Desktop/${APP_NAME}.desktop"
    rm -rf "/userdata/system/configs/${APP_NAME,,}"
    if [ -f "${CUSTOM_STARTUP}" ]; then
        grep -vF "configs/${APP_NAME,,}/restore_desktop_entry.sh" "${CUSTOM_STARTUP}" > "${CUSTOM_STARTUP}.tmp" \
            && cat "${CUSTOM_STARTUP}.tmp" > "${CUSTOM_STARTUP}"
        rm -f "${CUSTOM_STARTUP}.tmp"
    fi

    if [ -f "${GAME_LIST}" ]; then
        xmlstarlet ed -d "/gameList/game[path='./${APP_NAME}.sh']" "${GAME_LIST}" > "${GAME_LIST}.tmp" \
            && mv "${GAME_LIST}.tmp" "${GAME_LIST}"
    fi
    curl -s http://127.0.0.1:1234/reloadgames >/dev/null 2>&1

    echo "${APP_NAME} has been removed. Received files in /userdata/LocalSend were kept."
}

main "$@"
