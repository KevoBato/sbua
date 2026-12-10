#!/bin/bash
# Uninstaller for WinBoat, installed by winboat.sh.
# Removes the AppImage, launcher and F1 Applications entry, and what the
# installer added for WinBoat alone (listed in installed-by-bua): the Docker
# Compose plugin and the FreeRDP Flatpak. Docker itself is kept.
#
# The Windows virtual machine (its container, image and disk) and WinBoat's
# settings are deleted only if the user says Yes when asked. To delete them
# without asking (in the BUA app: LB+RB on the installed apps screen):
#   curl -L https://github.com/KevoBato/sbua/raw/refs/heads/main/winboat/winboat_uninstall.sh | bash -s -- --ignore-warning

BUA_RAW="https://github.com/KevoBato/sbua/raw/refs/heads/main"
helpers="$(curl -fsSL "${BUA_RAW}/app/bua_uninstall_helpers.sh")" \
    || { echo "Could not download BUA's uninstall helpers; nothing was removed."; exit 1; }
eval "${helpers}"
bua_uninstall_args "$@"

APPNAME="WinBoat"
APP_DIR="/userdata/system/add-ons/${APPNAME,,}"
APP_CONFIG_DIR="/userdata/system/configs/${APPNAME,,}"
RESTORE_SCRIPT="${APP_CONFIG_DIR}/restore_desktop_entry.sh"
INSTALLED_LIST="${APP_DIR}/installed-by-bua"
COMPOSE_PLUGIN="/userdata/system/.docker/cli-plugins/docker-compose"
FREERDP_FLATPAK="com.freerdp.FreeRDP"
CONTAINER="WinBoat"
# WinBoat's own files: compose file, guest token, logs; and Electron's settings
WINBOAT_DATA="/userdata/system/.local/share/winboat-app"
# (electron-builder names it after productName, WinBoat)
WINBOAT_SETTINGS="/userdata/system/.config/WinBoat"
COMPOSE_FILE="${WINBOAT_DATA}/docker-compose.yml"

installed_by_bua() {
    [ -f "${INSTALLED_LIST}" ] && grep -qxF "$1" "${INSTALLED_LIST}"
}

# The folder (or Docker volume) holding the Windows disk: the /storage volume
# in WinBoat's compose file
storage_location() {
    [ -f "${COMPOSE_FILE}" ] || return 0
    grep -E ':/storage["'"'"']?[[:space:]]*$' "${COMPOSE_FILE}" | head -n 1 \
        | sed -E 's/^[[:space:]]*-[[:space:]]*//; s/^["'"'"']//; s/:\/storage["'"'"']?[[:space:]]*$//'
}

main() {
    local storage image="" volume="" delete_vm=false what

    echo "Removing ${APPNAME}..."
    bua_stop "${APP_DIR}/"

    storage="$(storage_location)"
    case "${storage}" in
        /*) what="the Windows disk in ${storage}" ;;
        "") what="" ;;
        *) volume="winboat_${storage}"; what="the Windows disk (Docker volume ${volume})" ;;
    esac

    if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
        image="$(docker container inspect -f '{{.Config.Image}}' "${CONTAINER}" 2>/dev/null)"
        if [ -n "${image}" ] || [ -n "${what}" ]; then
            bua_ask "Uninstall ${APPNAME}" "Also delete the Windows virtual machine, with every app and file inside it, and ${APPNAME}'s settings?\n\nThis deletes ${what:-the WinBoat container}. It can't be undone." \
                && delete_vm=true
        fi
        if [ "${delete_vm}" = true ]; then
            echo "Removing the Windows virtual machine..."
            docker stop -t 120 "${CONTAINER}" >/dev/null 2>&1
            bua_remove_container "${CONTAINER}" ${image:+"${image}"}
            docker network ls -q --filter "label=com.docker.compose.project=winboat" | xargs -r docker network rm >/dev/null 2>&1
            [ -n "${volume}" ] && docker volume rm "${volume}" >/dev/null 2>&1
        else
            # Shut Windows down cleanly; the container and disk stay
            docker stop -t 120 "${CONTAINER}" >/dev/null 2>&1
        fi
    elif [ -n "${what}" ]; then
        echo "Docker isn't running, so the Windows virtual machine was kept."
    fi

    if [ "${delete_vm}" = true ]; then
        case "${storage}" in
            /userdata/*) rm -rf "${storage:?}" ;;
        esac
        rm -rf "${WINBOAT_DATA:?}" "${WINBOAT_SETTINGS:?}"
    fi

    if installed_by_bua freerdp; then
        bua_remove_flatpak "${FREERDP_FLATPAK}" "FreeRDP's settings"
    fi
    if installed_by_bua compose; then
        rm -f "${COMPOSE_PLUGIN}"
        bua_remove_empty_dirs "$(dirname "${COMPOSE_PLUGIN}")" "/userdata/system/.docker"
    fi

    bua_remove_boot_line "${RESTORE_SCRIPT}"
    bua_remove_desktop_entry "${APPNAME,,}.desktop"
    rm -rf "${APP_DIR:?}" "${APP_CONFIG_DIR:?}"

    echo "${APPNAME} has been removed."
    if [ "${delete_vm}" != true ]; then
        case "${storage}" in
            /*) bua_kept "Windows virtual machine and ${APPNAME} settings" "${storage}" "${WINBOAT_DATA}" "${WINBOAT_SETTINGS}" ;;
            *) bua_kept "${APPNAME} settings" "${WINBOAT_DATA}" "${WINBOAT_SETTINGS}"
               [ -n "${volume}" ] && echo "The Windows disk was kept in the Docker volume ${volume}." ;;
        esac
    fi
    echo "Docker was kept."
}

main "$@"
