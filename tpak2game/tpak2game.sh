#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-or-later
# TPak2Game: Game Boy games in N64 Transfer Pak games, with one shared save.
# By rmach89: https://github.com/rmach89/TPak2Game (GPL-2.0-or-later)
#
# The program is TPak2Game's official release on GitHub, so BUA's Updater sees
# every new version. It's Python source, plus three emulator files for Pokemon
# Stadium's GB Tower on x86_64: a newer Mupen64Plus core and the cxd4 plugin,
# built from public source by engine/build.sh in that repository. What Batocera itself runs
# at boot and around games, and the launcher, are in this folder's extra/.
# It uses Batocera's own Python, pygame and Mupen64Plus-Next, so it runs on
# x86_64 and ARM64.
#
# Why it has a service: Batocera rebuilds /usr at every boot, so the service puts
# the F1 entry back and connects the script that keeps saves in step before and
# after a game. It then exits. Only on drives that can't run scripts (exFAT,
# NTFS) does it stay, because nothing else can sync the saves there.

APP_NAME="TPak2Game"
BUA_RAW="https://github.com/KevoBato/sbua/raw/refs/heads/main"
RELEASE_URL="https://github.com/rmach89/TPak2Game/releases/latest/download/tpak2game.tar.gz"
OURS="hook.sh run.sh service.sh tpak2game.desktop"      # from BUA, not from the release

APP_DIR="/userdata/system/add-ons/tpak2game"
SERVICE="/userdata/system/services/tpak2game"
PORTS_DIR="/userdata/roms/ports"
PORT_SCRIPT="${PORTS_DIR}/${APP_NAME}.sh"
GAME_LIST="${PORTS_DIR}/gamelist.xml"

fail() {
    echo "$1"
    echo "$APP_NAME was not installed."
    exit 1
}

main() {
    arch=$(uname -m)
    case "$arch" in
        x86_64|aarch64) echo "Architecture: $arch detected." ;;
        *) fail "$APP_NAME isn't available for $arch." ;;
    esac
    for tool in curl tar python3 xmlstarlet batocera-services; do
        command -v "$tool" >/dev/null || fail "$tool is missing on this Batocera version."
    done
    python3 -c "import pygame" >/dev/null 2>&1 || fail "pygame is missing on this Batocera version."

    TMP_DIR=$(mktemp -d) || fail "No room for temporary files."
    trap 'rm -rf "$TMP_DIR"' EXIT
    echo "Downloading $APP_NAME..."
    curl -fsSL --retry 2 -o "$TMP_DIR/release.tar.gz" "$RELEASE_URL" || fail "Failed to download $APP_NAME."
    tar -xzf "$TMP_DIR/release.tar.gz" -C "$TMP_DIR" || fail "The $APP_NAME download is damaged."
    NEW="$TMP_DIR/tpak2game/app"
    for f in $OURS TPak2Game.sh.keys tpak2game-logo.png; do
        curl -fsSL --retry 2 -o "$TMP_DIR/$f" "$BUA_RAW/tpak2game/extra/$f" && [ -s "$TMP_DIR/$f" ] || fail "Failed to download $f."
    done
    for f in $OURS; do
        cp "$TMP_DIR/$f" "$NEW/$f" || fail "The $APP_NAME download doesn't look right."
    done
    for f in tpak.py app.py version.txt; do
        [ -s "$NEW/$f" ] || fail "The $APP_NAME download doesn't look right."
    done
    VERSION="v$(cat "$NEW/version.txt")"

    # Program files only: links, settings and backups in the same folder are kept
    mkdir -p "$APP_DIR" "$(dirname "$SERVICE")" "$PORTS_DIR/images" /userdata/system/logs || fail "The folders couldn't be made."
    for f in "$NEW"/*; do
        n="${f##*/}"
        cp "$f" "$APP_DIR/$n.new" && mv "$APP_DIR/$n.new" "$APP_DIR/$n" || fail "$n couldn't be written. Is the drive full?"
    done
    echo bua > "$APP_DIR/installed-from"      # turns the app's own update check off
    cp "$APP_DIR/service.sh" "$SERVICE" || fail "The service couldn't be written."
    chmod a+x "$APP_DIR/hook.sh" "$APP_DIR/run.sh" "$SERVICE"

    batocera-services enable tpak2game
    batocera-services start tpak2game

    # Ports entry, so it can be opened with a controller
    printf '#!/bin/bash\n# %s, installed by BUA'"'"'s tpak2game.sh\nexec bash "%s/run.sh"\n' "$APP_NAME" "$APP_DIR" > "$TMP_DIR/launcher" \
        && cp "$TMP_DIR/launcher" "$PORT_SCRIPT" || fail "The Ports entry couldn't be written."
    chmod a+x "$PORT_SCRIPT"
    cp "$TMP_DIR/TPak2Game.sh.keys" "$PORT_SCRIPT.keys"
    cp "$TMP_DIR/tpak2game-logo.png" "$PORTS_DIR/images/tpak2game-logo.png"
    [ -f "$GAME_LIST" ] || printf '<?xml version="1.0"?>\n<gameList/>\n' > "$GAME_LIST"
    if ! xmlstarlet sel -t -v "/gameList/game[path='./${APP_NAME}.sh']/path" "$GAME_LIST" 2>/dev/null | grep -q .; then
        xmlstarlet ed -s "/gameList" -t elem -n "game" -v "" \
          -s "/gameList/game[last()]" -t elem -n "path" -v "./${APP_NAME}.sh" \
          -s "/gameList/game[last()]" -t elem -n "name" -v "$APP_NAME" \
          -s "/gameList/game[last()]" -t elem -n "desc" -v "Plug Game Boy games into N64 Transfer Pak games and keep one save between them." \
          -s "/gameList/game[last()]" -t elem -n "image" -v "./images/tpak2game-logo.png" \
          "$GAME_LIST" > "$GAME_LIST.tmp" && mv "$GAME_LIST.tmp" "$GAME_LIST"
        rm -f "$GAME_LIST.tmp"
    fi
    curl -s http://127.0.0.1:1234/reloadgames >/dev/null

    # Tell BUA's Updater which version was installed (only defined when BUA runs this)
    if declare -F bua_register >/dev/null 2>&1; then
        bua_register "$VERSION" "github_release" "rmach89" "TPak2Game" "custom" "" "" "" "$VERSION"
    fi
    echo "Installation complete! $APP_NAME ${VERSION#v}: open it from Ports or F1 > Applications."
}

main "$@"
