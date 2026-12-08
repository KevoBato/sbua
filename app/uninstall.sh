#!/bin/bash
# Uninstaller for SBUA itself (installed by app/install_new.sh).
#
# Always removes SBUA's own files: the SBUA.sh Ports launcher with its images
# and gamelist entry, the sbua command, the SBUA desktop entry and its
# custom.sh line, add-ons/sbua and SBUA's settings (sbua_*).
#
# The pieces SBUA shares with BUA (the symlink_manager service, add-ons/.dep,
# the window rules, the Python hook, custom_service_handler, the updater
# package and the install history) are only removed when BUA isn't installed:
# with BUA here they are BUA's, and BUA keeps working.
#
# It doesn't remove add-ons. "sbua uninstall" (also run by SBUA's Uninstall
# SBUA) removes them first when BUA isn't installed, then runs this script
# with --ignore-warning.
#
#   curl -L <url> | bash -s -- --ignore-warning   (yes to every question)
#   curl -L <url> | bash                           (asks)

ADDONS_DIR="/userdata/system/add-ons"
SERVICES_DIR="/userdata/system/services"
ROM_PORTS_DIR="/userdata/roms/ports"
GAMELIST_XML="${ROM_PORTS_DIR}/gamelist.xml"
CUSTOM_STARTUP="/userdata/system/custom.sh"

# SBUA's own
SBUA_DIR="${ADDONS_DIR}/sbua"
CLI_DEST="${SBUA_DIR}/bin/sbua"
LAUNCHER_PATH="${ROM_PORTS_DIR}/SBUA.sh"
LOGO_DEST="${ROM_PORTS_DIR}/images/SBUA.png"
WHEEL_DEST="${ROM_PORTS_DIR}/images/SBUA_Wheel.png"
DESKTOP_FILE="/usr/share/applications/SBUA.desktop"
CONFIG_DIR="/userdata/system/configs/sbua"
RESTORE_LINE="bash \"${CONFIG_DIR}/restore_desktop_entry.sh\" &"

# Shared with BUA
BUA_LAUNCHER="${ROM_PORTS_DIR}/bua.sh"
SYMLINK_MANAGER="${SERVICES_DIR}/symlink_manager"
CUSTOM_SERVICE_HANDLER="${SERVICES_DIR}/custom_service_handler"
WINDOW_RULES_SERVICE="${SERVICES_DIR}/bua_window_rules"
DEP_DIR="${ADDONS_DIR}/.dep"
XMLSTARLET_DEST="${DEP_DIR}/xmlstarlet"
HISTORY_FILE="${ADDONS_DIR}/bua_history.json"

ignore_warning=false   # set to true by --ignore-warning in main

# Asks a yes/no question in the SBUA app, or in the terminal. Returns 0 for
# Yes, and non-zero for No, a timeout, or no terminal at all. With
# --ignore-warning, every question is answered yes without asking.
ask() {
    local title="$1" text="$2"
    [ "${ignore_warning}" = "true" ] && return 0
    dialog --title "${title}" --clear --timeout 60 --yesno "${text}" 0 0
}

# Add-ons still on the device: successful installs in the history, then
# folders in add-ons, one name per line.
remaining_addons() {
    if [ -f "${HISTORY_FILE}" ]; then
        jq -r 'to_entries[] | select(any(.value[]; .success)) | .key' "${HISTORY_FILE}" 2>/dev/null
    fi
    local dir
    for dir in "${ADDONS_DIR}"/*/; do
        [ -d "${dir}" ] || continue
        dir="$(basename "${dir}")"
        case "${dir}" in sbua|bua) continue ;; esac
        echo "${dir}"
    done
}

# custom.sh without SBUA's own line, blank lines and comments
other_custom_lines() {
    [ -f "${CUSTOM_STARTUP}" ] || return 0
    local line
    while IFS= read -r line; do
        [[ -z "${line//[[:space:]]/}" || "${line}" =~ ^[[:space:]]*# ]] && continue
        [ "${line}" = "${RESTORE_LINE}" ] && continue
        [ "${line}" = "modprobe fuse &" ] && continue
        echo "${line}"
    done < "${CUSTOM_STARTUP}"
}

# Removes a link only when it points at the given file
remove_link() {
    local link="$1" target="$2"
    if [ -L "${link}" ] && [ "$(readlink "${link}")" = "${target}" ]; then
        rm -f "${link}"
    fi
}

remove_own() {
    echo "Removing SBUA..."
    if [ -f "${GAMELIST_XML}" ] && command -v xmlstarlet >/dev/null 2>&1; then
        xmlstarlet ed -d "/gameList/game[path='./SBUA.sh']" "${GAMELIST_XML}" > "${GAMELIST_XML}.tmp" \
            && mv "${GAMELIST_XML}.tmp" "${GAMELIST_XML}"
        rm -f "${GAMELIST_XML}.tmp"
    fi
    rm -f "${LAUNCHER_PATH}" "${LAUNCHER_PATH}.keys" "${LOGO_DEST}" "${WHEEL_DEST}"
    remove_link /usr/bin/sbua "${CLI_DEST}"
    rm -f "${DESKTOP_FILE}"
    rm -rf "${CONFIG_DIR}" "${SBUA_DIR:?}"
    # SBUA's settings and caches (sbua_theme.txt, sbua_logos, ...)
    rm -rf "${ADDONS_DIR:?}"/sbua_*
    if [ -f "${CUSTOM_STARTUP}" ]; then
        grep -vxF -- "${RESTORE_LINE}" "${CUSTOM_STARTUP}" > "${CUSTOM_STARTUP}.tmp"
        cat "${CUSTOM_STARTUP}.tmp" > "${CUSTOM_STARTUP}"
        rm -f "${CUSTOM_STARTUP}.tmp"
    fi
}

remove_shared() {
    # On Batocera 43 and later, Batocera runs services/custom_service at boot
    # and custom_service_handler links custom.sh to it. Link it now, so
    # custom.sh's lines keep running without the handler. Ask before removing
    # an older handler that can't, while custom.sh has other lines.
    local remove_handler=true version others
    version="$(batocera-version 2>/dev/null | grep -oP '^\d+')"
    if [ -f "${CUSTOM_SERVICE_HANDLER}" ] && [ "${version:-0}" -ge 43 ]; then
        bash "${CUSTOM_SERVICE_HANDLER}" migrate >/dev/null 2>&1
    fi
    others="$(other_custom_lines)"
    if [ -f "${CUSTOM_SERVICE_HANDLER}" ] && [ -n "${others}" ] && [ "${version:-0}" -ge 43 ] && [ ! -L "${CUSTOM_STARTUP}" ]; then
        local text="custom.sh runs at boot through custom_service_handler. It still has these lines:\n\n${others//$'\n'/\\n}\n\nWithout the handler they no longer run at boot. Remove the handler?"
        echo -e "${text}"
        if ask "custom_service_handler" "${text}"; then
            echo "Removing custom_service_handler anyway."
        else
            remove_handler=false
            echo "Keeping custom_service_handler for custom.sh."
        fi
    fi

    echo "Removing the shared services and files (BUA isn't installed)..."
    # Stop the watch loop first so it can't recreate links, then let the
    # service's stop action remove the links it made into /usr/bin and /usr/lib.
    if [ -f "${SYMLINK_MANAGER}" ]; then
        pkill -f "${SYMLINK_MANAGER} start"
        batocera-services stop symlink_manager >/dev/null 2>&1
        bash "${SYMLINK_MANAGER}" stop >/dev/null 2>&1
        batocera-services disable symlink_manager >/dev/null 2>&1
        rm -f "${SYMLINK_MANAGER}"
    fi
    if [ -f "${WINDOW_RULES_SERVICE}" ]; then
        batocera-services disable bua_window_rules >/dev/null 2>&1
        rm -f "${WINDOW_RULES_SERVICE}"
    fi
    remove_link /usr/bin/xmlstarlet "${XMLSTARLET_DEST}"
    if [ "${remove_handler}" = "true" ] && [ -f "${CUSTOM_SERVICE_HANDLER}" ]; then
        batocera-services disable custom_service_handler >/dev/null 2>&1
        rm -f "${CUSTOM_SERVICE_HANDLER}"
    fi
    if [ -f "${CUSTOM_STARTUP}" ]; then
        grep -vxF -- "modprobe fuse &" "${CUSTOM_STARTUP}" > "${CUSTOM_STARTUP}.tmp"
        cat "${CUSTOM_STARTUP}.tmp" > "${CUSTOM_STARTUP}"
        rm -f "${CUSTOM_STARTUP}.tmp"
    fi
    # .dep, the updater package and window rules (add-ons/bua), the history
    rm -rf "${DEP_DIR:?}" "${ADDONS_DIR:?}/bua" "${HISTORY_FILE}" "${ADDONS_DIR:?}/.dialogrc"
    # The Python hook (only the add-ons' one)
    local hook
    for hook in /userdata/system/.local/lib/python3*/site-packages/usercustomize.py; do
        [ -f "${hook}" ] || continue
        if grep -q "configgen.generators" "${hook}" && grep -q "${ADDONS_DIR}" "${hook}"; then
            rm -f "${hook}" "$(dirname "${hook}")"/__pycache__/usercustomize.*.pyc
            rmdir -p "$(dirname "${hook}")/__pycache__" "$(dirname "${hook}")" 2>/dev/null
        fi
    done
    rmdir "${ADDONS_DIR}" 2>/dev/null
}

main() {
    local arg
    for arg in "$@"; do
        case "${arg}" in
            --ignore-warning) ignore_warning=true ;;
            *)
                echo "Usage: uninstall.sh [--ignore-warning]"
                exit 2
                ;;
        esac
    done

    if [ -f "${BUA_LAUNCHER}" ]; then
        echo "BUA is installed: removing only SBUA. BUA, its services and the add-ons stay."
        remove_own
    else
        # Add-ons rely on the shared symlink manager and .dep files.
        local addons
        addons="$(remaining_addons | sort -fsu)"
        if [ -n "${addons}" ]; then
            local text="These add-ons are still installed:\n\n${addons//$'\n'/\\n}\n\nThey rely on SBUA's shared files and services and may stop working. Remove SBUA anyway?"
            echo -e "${text}"
            if ! ask "Remove SBUA" "${text}"; then
                echo "SBUA was not uninstalled."
                exit 1
            fi
            echo "Removing SBUA anyway."
        fi
        remove_own
        remove_shared
    fi

    curl -s http://127.0.0.1:1234/reloadgames >/dev/null 2>&1
    echo "SBUA has been removed."
}

main "$@"
