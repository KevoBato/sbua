#!/bin/bash
# Installer for LocalSend: share files with nearby devices over the local
# network, no internet or account needed. https://localsend.org
#
# x86_64 only: LocalSend publishes an AppImage (with its tray libraries
# bundled) for x86_64 Linux only. Its arm64 Linux build is a bare tarball
# that needs libayatana-appindicator, which Batocera does not ship.

# Variables to update for different apps
APP_NAME="LocalSend"
REPO="localsend/localsend"
AMD_SUFFIX="linux-x86-64.AppImage"
LOGO_URL="https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/main/localsend/extra/localsend-logo.png"
# Where received files land. Under /userdata so they show on the network share.
RECEIVE_DIR="/userdata/LocalSend"

# -----------------------------------------------------------------------------------------------------------------

ADDONS_DIR="/userdata/system/add-ons"
PORTS_DIR="/userdata/roms/ports"
LOGS_DIR="/userdata/system/logs"
GAME_LIST="/userdata/roms/ports/gamelist.xml"
APP_DIR="${ADDONS_DIR}/${APP_NAME,,}"
PORT_SCRIPT="${PORTS_DIR}/${APP_NAME}.sh"
LOGO_PATH="${PORTS_DIR}/images/${APP_NAME,,}-logo.png"

# Step 1: Check architecture
echo "Detecting system architecture..."
arch=$(uname -m)
if [ "$arch" != "x86_64" ]; then
    dialog --title "$APP_NAME" --msgbox "$APP_NAME is only available for x86_64 Batocera (detected: $arch). Exiting." 8 60
    exit 1
fi

appimage_url=$(curl -s "https://api.github.com/repos/$REPO/releases/latest" \
    | jq -r ".assets[] | select(.name | endswith(\"$AMD_SUFFIX\")) | .browser_download_url" | head -n1)

if [ -z "$appimage_url" ] || [ "$appimage_url" = "null" ]; then
    dialog --title "$APP_NAME" --msgbox "No suitable AppImage found for $APP_NAME. Exiting." 8 60
    exit 1
fi

# Step 2: Download the AppImage
echo "Downloading $APP_NAME AppImage from $appimage_url..."
mkdir -p "$APP_DIR"
if ! wget -q --show-progress -O "$APP_DIR/${APP_NAME,,}.AppImage" "$appimage_url"; then
    dialog --title "$APP_NAME" --msgbox "Failed to download $APP_NAME AppImage." 8 60
    exit 1
fi
chmod a+x "$APP_DIR/${APP_NAME,,}.AppImage"
echo "$APP_NAME AppImage downloaded and marked as executable."

# Received files go to RECEIVE_DIR. The launcher sets HOME to the add-on
# folder; LocalSend saves to ~/Downloads when no XDG download dir is set,
# so point that at RECEIVE_DIR.
mkdir -p "$RECEIVE_DIR" "$APP_DIR/.config" "$LOGS_DIR"
rm -rf "$APP_DIR/Downloads"
ln -s "$RECEIVE_DIR" "$APP_DIR/Downloads"
echo "XDG_DOWNLOAD_DIR=\"$RECEIVE_DIR\"" > "$APP_DIR/.config/user-dirs.dirs"

# Step 3: Create the app launch script
echo "Creating $APP_NAME script in Ports..."
mkdir -p "$PORTS_DIR"
cat << EOF > "$PORT_SCRIPT"
#!/bin/bash

# Environment setup
export \$(cat /proc/1/environ | tr '\0' '\n')
export DISPLAY=:0.0
export HOME="$APP_DIR"
export XDG_DOWNLOAD_DIR="$RECEIVE_DIR"
app_dir="$APP_DIR"
app_image="\${app_dir}/${APP_NAME,,}.AppImage"
log_file="$LOGS_DIR/${APP_NAME,,}.log"

mkdir -p "$LOGS_DIR" "$RECEIVE_DIR"
echo "\$(date): Launching $APP_NAME" > "\${log_file}"

if [ -x "\${app_image}" ]; then
    cd "\${app_dir}"
    ./${APP_NAME,,}.AppImage "\$@" >> "\${log_file}" 2>&1
    echo "$APP_NAME exited." >> "\${log_file}"
else
    echo "${APP_NAME,,}.AppImage not found or not executable." >> "\${log_file}"
    exit 1
fi
EOF
chmod +x "$PORT_SCRIPT"

# Controller mapping (shared desktop-app keys: mouse, click, back, quit)
echo "Downloading keys file..."
keys_url="https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/refs/heads/main/youtubetv/extra/YoutubeTV.sh.keys"
if ! curl -fsL -o "${PORT_SCRIPT}.keys" "$keys_url"; then
    echo "Warning: failed to download keys file; controller mapping skipped."
fi

# Step 4: Logo and gamelist entry
echo "Downloading $APP_NAME logo..."
mkdir -p "${PORTS_DIR}/images"
if ! curl -fsL -o "$LOGO_PATH" "$LOGO_URL"; then
    # Fall back to the icon inside the AppImage
    (cd /tmp && "$APP_DIR/${APP_NAME,,}.AppImage" --appimage-extract localsend.png >/dev/null 2>&1 \
        && mv -f /tmp/squashfs-root/localsend.png "$LOGO_PATH"; rm -rf /tmp/squashfs-root)
fi

if [ ! -f "$GAME_LIST" ]; then
    echo '<?xml version="1.0"?><gameList></gameList>' > "$GAME_LIST"
fi
# Drop any old entry so reinstalling does not duplicate it
xmlstarlet ed -d "/gameList/game[path='./${APP_NAME}.sh']" "$GAME_LIST" > "$GAME_LIST.tmp" && mv "$GAME_LIST.tmp" "$GAME_LIST"
xmlstarlet ed -s "/gameList" -t elem -n "game" -v "" \
  -s "/gameList/game[last()]" -t elem -n "path" -v "./${APP_NAME}.sh" \
  -s "/gameList/game[last()]" -t elem -n "name" -v "$APP_NAME" \
  -s "/gameList/game[last()]" -t elem -n "desc" -v "Share files with nearby devices over your local network." \
  -s "/gameList/game[last()]" -t elem -n "image" -v "./images/${APP_NAME,,}-logo.png" \
  "$GAME_LIST" > "$GAME_LIST.tmp" && mv "$GAME_LIST.tmp" "$GAME_LIST"
curl -s http://127.0.0.1:1234/reloadgames >/dev/null

echo
echo "Installation complete! Launch $APP_NAME from the Ports menu."
echo "Received files are saved to $RECEIVE_DIR."
