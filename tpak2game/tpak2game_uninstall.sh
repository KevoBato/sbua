#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Uninstaller for TPak2Game, installed by tpak2game.sh.
# Takes every cartridge out of the N64 games (removing the two links beside each
# ROM and putting their settings in batocera.conf back), then removes the app,
# its service, its F1 and Ports entries and its two EmulationStation files.
# Game saves are never touched. The app's backups and settings are asked about.

BUA_RAW="https://github.com/KevoBato/sbua/raw/refs/heads/main"
helpers="$(curl -fsSL "${BUA_RAW}/app/bua_uninstall_helpers.sh")" \
    || { echo "Could not download BUA's uninstall helpers; nothing was removed."; exit 1; }
eval "${helpers}"

APP_DIR="/userdata/system/add-ons/tpak2game"
ES_DIR="/userdata/system/configs/emulationstation"

main() {
    bua_uninstall_args "$@"
    echo "Uninstalling TPak2Game..."
    local menu=false f
    [ -f "${ES_DIR}/es_systems_tpak2game.cfg" ] && menu=true

    # The app finishes writing a save to a real cartridge before it closes, so
    # wait for it: bua_stop would kill it after 3 seconds.
    pkill -f -- "${APP_DIR}/app.py" 2>/dev/null
    for _ in $(seq 180); do
        pgrep -f -- "${APP_DIR}/(app|tpak).py" >/dev/null || break
        sleep 1
    done
    bua_stop "${APP_DIR}/"

    if [ -f "${APP_DIR}/tpak.py" ] && ! python3 "${APP_DIR}/tpak.py" eject-all; then
        echo "Some N64 games couldn't be put back, so nothing was removed."
        echo "Is the drive with your games connected?"
        exit 1
    fi
    bua_remove_service tpak2game
    bua_remove_desktop_entry tpak2game.desktop
    rm -f /userdata/system/scripts/tpak2game "${ES_DIR}/es_systems_tpak2game.cfg" "${ES_DIR}/es_features_tpak2game.cfg"
    bua_remove_game "${BUA_PORTS_DIR}/TPak2Game.sh" "tpak2game-logo.png"

    # Program files only; the user's data is asked about below
    for f in "${APP_DIR}"/* "${APP_DIR}/.lock"; do
        case "${f##*/}" in
            state.json|backups|cartridges|real-cartridges|memory-paks|camera) ;;
            *) rm -rf "${f}" ;;
        esac
    done
    rm -f /userdata/system/logs/tpak2game.log /userdata/system/logs/tpak2game.old
    bua_remove_empty_dirs "${APP_DIR}"
    if [ -d "${APP_DIR}" ] && bua_ask "TPak2Game" "Also delete TPak2Game's save backups, cartridge pictures and settings?\n\n${APP_DIR}\n\nYour games' own saves are kept either way."; then
        rm -rf "${APP_DIR:?}"
    fi

    echo "TPak2Game uninstalled."
    bua_kept "TPak2Game backups and settings" "${APP_DIR}"

    # EmulationStation reads its emulator options only at start
    if [ "${menu}" = true ]; then
        killall -9 emulationstation 2>/dev/null
    else
        bua_reload_games
    fi
    return 0
}

main "$@"
