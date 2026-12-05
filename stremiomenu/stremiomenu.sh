#!/bin/bash
# Stremio in the EmulationStation main menu (x86_64).
#
# ES's KODI MEDIA CENTER entry reads STREMIO, shows a Stremio icon and opens Stremio instead of
# Kodi; so do "Launch Kodi at boot" and the Kodi settings (shown as Stremio settings). Batocera's
# and the theme's files are not changed: a boot service bind-mounts the add-on's launcher over
# batocera-kodi, its menu text over ES's translation and its icon over the theme's Kodi icon, all
# in memory. At boot the service restarts ES once if ES started before
# the new text was in place. Installs Stremio first if it isn't installed.

APPNAME="Stremio Menu Entry"
REPO_RAW="https://github.com/KevoBato/sbua/raw/refs/heads/main"
DIR=/userdata/system/add-ons/stremiomenu
SERVICE=/userdata/system/services/stremiomenu
FILES="launch stremiomenu.py stremiomenu menuicon.png menuicon.svg"

fail() {
    dialog --title "$APPNAME" --msgbox "$1" 8 64
    exit 1
}

[ "$(uname -m)" = "x86_64" ] || fail "$APPNAME is only available for x86_64 Batocera."

if ! flatpak info --system com.stremio.Stremio >/dev/null 2>&1; then
    echo "Stremio is not installed: installing it first..."
    curl -Ls "$REPO_RAW/stremio/stremio.sh" | bash
    flatpak info --system com.stremio.Stremio >/dev/null 2>&1 \
        || fail "Stremio could not be installed, so the menu entry was not set up."
fi

echo "Installing the menu entry..."
mkdir -p "$DIR" /userdata/system/services
# From this script's folder when run from a checkout, otherwise from the repo.
src="$(dirname "${BASH_SOURCE[0]:-/nonexistent}")/extra"
for f in $FILES; do
    if [ -f "$src/$f" ]; then
        cp "$src/$f" "$DIR/.$f.new" || fail "Could not copy $f."
    else
        curl -fsSL "$REPO_RAW/stremiomenu/extra/$f" -o "$DIR/.$f.new" || fail "Download failed ($f)."
    fi
done
# Stop an earlier copy before its files are replaced.
[ -x "$SERVICE" ] && bash "$SERVICE" stop
for f in $FILES; do
    mv -f "$DIR/.$f.new" "$DIR/$f"
done
chmod +x "$DIR/launch" "$DIR/stremiomenu"
mv -f "$DIR/stremiomenu" "$SERVICE"

# ES only shows the entry while Kodi is enabled. Keep the earlier setting so uninstalling restores it.
[ -f "$DIR/kodi-enabled-before" ] || batocera-settings-get kodi.enabled >"$DIR/kodi-enabled-before" 2>/dev/null
batocera-settings-set kodi.enabled 1

batocera-services enable stremiomenu
bash "$SERVICE" start --no-restart

echo
echo "$APPNAME installed."
dialog --title "$APPNAME" --msgbox "Done. Restart EmulationStation (Main menu > Quit > Restart EmulationStation) or reboot to see STREMIO in the main menu.\n\nIt opens Stremio straight away." 10 64
