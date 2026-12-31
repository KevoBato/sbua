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
# WinBoat's own files (compose file, guest token, logs): ~/.winboat up to
# 0.9, ~/.local/share/winboat-app after. And Electron's settings, named
# after productName by electron-builder.
WINBOAT_DATA_DIRS=("/userdata/system/.winboat" "/userdata/system/.local/share/winboat-app")
WINBOAT_SETTINGS="/userdata/system/.config/WinBoat"
# Flatpak runtimes the installer added for FreeRDP
RUNTIMES_LIST="${APP_DIR}/flatpak-runtimes-by-bua"

installed_by_bua() {
    [ -f "${INSTALLED_LIST}" ] && grep -qxF "$1" "${INSTALLED_LIST}"
}

# Where the Windows disk is: a folder, or "volume:<name>" for a Docker
# volume. Read from the container's /storage mount, or else from the
# /storage line of WinBoat's compose file.
storage_location() {
    local found dir file
    found="$(docker container inspect -f '{{range .Mounts}}{{if eq .Destination "/storage"}}{{if eq .Type "volume"}}volume:{{.Name}}{{else}}{{.Source}}{{end}}{{end}}{{end}}' "${CONTAINER}" 2>/dev/null)"
    if [ -n "${found}" ]; then
        echo "${found}"
        return 0
    fi
    for dir in "${WINBOAT_DATA_DIRS[@]}"; do
        for file in "${dir}"/docker-compose.yml "${dir}"/podman-compose.yml; do
            [ -f "${file}" ] || continue
            found="$(grep -E ':/storage["'"'"']?[[:space:]]*$' "${file}" | head -n 1 \
                | sed -E 's/^[[:space:]]*-[[:space:]]*//; s/^["'"'"']//; s/:\/storage["'"'"']?[[:space:]]*$//')"
            case "${found}" in
                "") continue ;;
                /*) echo "${found}" ;;
                *) echo "volume:winboat_${found}" ;;
            esac
            return 0
        done
    done
}

main() {
    local storage image="" volume="" delete_vm=false what ref

    echo "Removing ${APPNAME}..."
    # The AppImage runs WinBoat from where it mounts itself, /tmp/.mount_winboa*
    bua_stop "${APP_DIR}/" "/tmp/.mount_winboa"

    storage="$(storage_location)"
    case "${storage}" in
        "") what="" ;;
        volume:*) volume="${storage#volume:}"; storage=""; what="the Windows disk (Docker volume ${volume})" ;;
        *) what="the Windows disk in ${storage}" ;;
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
        rm -rf "${WINBOAT_DATA_DIRS[@]}" "${WINBOAT_SETTINGS:?}"
    fi

    if installed_by_bua freerdp; then
        bua_remove_flatpak "${FREERDP_FLATPAK}" "FreeRDP's settings"
        # The runtimes that came with it, one by one and without their
        # related refs (those can be extensions other apps use). Flatpak
        # refuses to remove a runtime an installed app still uses.
        if [ -f "${RUNTIMES_LIST}" ]; then
            while read -r ref; do
                [ -n "${ref}" ] || continue
                flatpak uninstall --system -y --noninteractive --no-related "${ref}" >/dev/null 2>&1 \
                    && echo "Removed the Flatpak runtime ${ref}."
            done < "${RUNTIMES_LIST}"
        fi
    fi
    if installed_by_bua compose; then
        rm -f "${COMPOSE_PLUGIN}"
        bua_remove_empty_dirs "$(dirname "${COMPOSE_PLUGIN}")" "/userdata/system/.docker"
    fi

    bua_remove_boot_line "${RESTORE_SCRIPT}"
    # .exe and .msi files go back to opening as they did before
    [ -x "${APP_DIR}/winboat-filetypes" ] && "${APP_DIR}/winboat-filetypes" unset
    # WinBoat, WinBoat Shortcuts, Open with WinBoat, and the shortcuts to
    # Windows apps made with WinBoat Shortcuts
    for entry in "${APPNAME,,}.desktop" "${APPNAME,,}-shortcuts.desktop" "${APPNAME,,}-open.desktop" \
        $(cd /usr/share/applications 2>/dev/null && ls winboat-app-*.desktop 2>/dev/null); do
        bua_remove_desktop_entry "${entry}"
    done
    rm -rf "${APP_DIR:?}" "${APP_CONFIG_DIR:?}"

    echo "${APPNAME} has been removed."
    if [ "${delete_vm}" != true ]; then
        case "${storage}" in
            /*) bua_kept "Windows virtual machine and ${APPNAME} settings" "${storage}" "${WINBOAT_DATA_DIRS[@]}" "${WINBOAT_SETTINGS}" ;;
            *) bua_kept "${APPNAME} settings" "${WINBOAT_DATA_DIRS[@]}" "${WINBOAT_SETTINGS}"
               [ -n "${volume}" ] && echo "The Windows disk was kept in the Docker volume ${volume}." ;;
        esac
    fi
    echo "Docker was kept."
}

main "$@"
