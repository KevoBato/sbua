#!/bin/bash
# Installs SBUA (SUPER Unofficial Batocera Add-Ons) next to BUA, never in
# its place. SBUA has its own Ports entry (SBUA.sh), command (sbua), desktop
# entry and settings. The pieces both use (the symlink_manager service,
# xmlstarlet, the window rules, the Python hook and the updater package) are
# the same as BUA's, so they are only installed when they're missing: a BUA
# that is already here keeps its own copies.

REPO_RAW="https://raw.githubusercontent.com/KevoBato/sbua/main/app"

# Reject unsupported operating systems before any installation changes.
if [ ! -f /usr/share/batocera/batocera.version ] ||
   [ ! -s /usr/share/batocera/batocera.version ] ||
   [ ! -f /usr/share/batocera/batocera.arch ] ||
   [ ! -s /usr/share/batocera/batocera.arch ] ||
   [ ! -f /usr/bin/batocera-settings-get ] ||
   [ ! -x /usr/bin/batocera-settings-get ] ||
   [ ! -f /usr/bin/batocera-save-overlay ] ||
   [ ! -x /usr/bin/batocera-save-overlay ]; then
    echo "ERROR: BUA is only supported on Batocera Linux." >&2
    exit 1
fi


# URLs
SYMLINK_MANAGER_URL="$REPO_RAW/symlinks.sh"
LAUNCHER_URL="$REPO_RAW/SBUA.sh"
LOGO_URL="$REPO_RAW/extra/batocera-unofficial-addons.png"
WHEEL_URL="$REPO_RAW/extra/batocera-unofficial-addons-wheel.png"
XMLSTARLET_URL="$REPO_RAW/xmlstarlet"
ICON_URL="$REPO_RAW/extra/icon.png"
CLI_URL="$REPO_RAW/bua_cli.py"

# Shared with BUA
SERVICES_DIR="/userdata/system/services"
SYMLINK_MANAGER="$SERVICES_DIR/symlink_manager"
XMLSTARLET_DEST="/userdata/system/add-ons/.dep/xmlstarlet"

# SBUA's own
APPNAME="SBUA"
APPNAME_LC="sbua"
ROM_PORTS_DIR="/userdata/roms/ports"
LAUNCHER_PATH="$ROM_PORTS_DIR/SBUA.sh"
PORTS_IMAGES_DIR="$ROM_PORTS_DIR/images"
LOGO_DEST="$PORTS_IMAGES_DIR/SBUA.png"
WHEEL_DEST="$PORTS_IMAGES_DIR/SBUA_Wheel.png"
GAMELIST_XML="$ROM_PORTS_DIR/gamelist.xml"
SBUA_DIR="/userdata/system/add-ons/$APPNAME_LC"
CLI_DEST="$SBUA_DIR/bin/sbua"
DESKTOP_FILE="/usr/share/applications/${APPNAME}.desktop"
CONFIG_DIR="/userdata/system/configs/$APPNAME_LC"
PERSISTENT_DESKTOP="$CONFIG_DIR/${APPNAME}.desktop"
RESTORE_SCRIPT="$CONFIG_DIR/restore_desktop_entry.sh"
CUSTOM_STARTUP="/userdata/system/custom.sh"

if [ -f "$ROM_PORTS_DIR/bua.sh" ]; then
    echo "BUA is installed: SBUA goes next to it and leaves BUA's files alone."
fi

mkdir -p "$SERVICES_DIR" "$SBUA_DIR/extra" "$SBUA_DIR/bin" "$CONFIG_DIR" "$PORTS_IMAGES_DIR" "$ROM_PORTS_DIR"
touch "$CUSTOM_STARTUP"

# Base dependencies (the same files BUA uses, in add-ons/.dep)
curl -fLs "$REPO_RAW/dep.sh" | bash

# The symlink manager service: links the add-ons' files into the system at
# every boot. BUA installs the same service; keep BUA's if it's there.
if [ -f "$SYMLINK_MANAGER" ]; then
    echo "The symlink manager service is already installed."
else
    echo "Installing the symlink manager service..."
    if ! curl -fLs -o "$SYMLINK_MANAGER" "$SYMLINK_MANAGER_URL" || [ ! -s "$SYMLINK_MANAGER" ]; then
        rm -f "$SYMLINK_MANAGER"
        echo "Failed to download the symlink manager service. Exiting."
        exit 1
    fi
    chmod +x "$SYMLINK_MANAGER"
    batocera-services enable symlink_manager
fi
batocera-services start symlink_manager &>/dev/null &

# Batocera's Wayland desktop (labwc, Batocera 44+): window rules so add-ons
# open full screen or with a title bar. Shared with BUA; only if missing.
if [ -f /usr/share/labwc/rc.xml ] && [ ! -f "$SERVICES_DIR/bua_window_rules" ]; then
    echo "Setting up window rules for Batocera's Wayland desktop..."
    mkdir -p /userdata/system/add-ons/bua
    if curl -fsL -o "$SERVICES_DIR/bua_window_rules" "$REPO_RAW/bua_window_rules" \
        && curl -fsL -o /userdata/system/add-ons/bua/window_rules.txt "$REPO_RAW/window_rules.txt"; then
        chmod +x "$SERVICES_DIR/bua_window_rules"
        batocera-services enable bua_window_rules
        batocera-services start bua_window_rules &>/dev/null &
    else
        rm -f "$SERVICES_DIR/bua_window_rules"
        echo "Could not download the window rules; SBUA will add them later."
    fi
fi

# xmlstarlet (shared; only if missing)
if [ ! -s "$XMLSTARLET_DEST" ]; then
    echo "Downloading xmlstarlet..."
    mkdir -p "$(dirname "$XMLSTARLET_DEST")"
    wget -q --show-progress -O "$XMLSTARLET_DEST" "$XMLSTARLET_URL"
    if [ ! -s "$XMLSTARLET_DEST" ]; then
        echo "Failed to download xmlstarlet. Exiting."
        exit 1
    fi
    chmod +x "$XMLSTARLET_DEST"
fi
[ -e /usr/bin/xmlstarlet ] || ln -sf "$XMLSTARLET_DEST" /usr/bin/xmlstarlet

echo "Downloading the SBUA launcher..."
wget -q --show-progress -O "$LAUNCHER_PATH" "$LAUNCHER_URL"
if [ ! -s "$LAUNCHER_PATH" ]; then
    echo "Failed to download the SBUA launcher. Exiting."
    exit 1
fi
chmod +x "$LAUNCHER_PATH"

# The sbua command-line tool (BUA's is "bua"; both can be installed)
echo "Downloading the sbua command-line tool..."
wget -q --show-progress -O "$CLI_DEST" "$CLI_URL"
if [ ! -s "$CLI_DEST" ]; then
    echo "Failed to download the sbua command-line tool. Exiting."
    exit 1
fi
chmod +x "$CLI_DEST"
ln -sf "$CLI_DEST" /usr/bin/sbua

echo "Downloading icon..."
wget -q --show-progress -O "$SBUA_DIR/extra/icon.png" "$ICON_URL"

echo "Creating the SBUA desktop entry..."
cat <<EOF > "$PERSISTENT_DESKTOP"
[Desktop Entry]
Version=1.0
Type=Application
Name=SUPER Unofficial Batocera Add-Ons
Exec=$LAUNCHER_PATH
Icon=$SBUA_DIR/extra/icon.png
Terminal=false
Categories=Game;batocera.linux;
EOF
chmod +x "$PERSISTENT_DESKTOP"
cp "$PERSISTENT_DESKTOP" "$DESKTOP_FILE"
chmod +x "$DESKTOP_FILE"

# /usr is rebuilt at every boot: put the desktop entry and the sbua link back
cat <<EOF > "$RESTORE_SCRIPT"
#!/bin/bash
if [ ! -f "$DESKTOP_FILE" ]; then
    cp "$PERSISTENT_DESKTOP" "$DESKTOP_FILE"
    chmod +x "$DESKTOP_FILE"
fi
[ -e /usr/bin/sbua ] || ln -sf "$CLI_DEST" /usr/bin/sbua
EOF
chmod +x "$RESTORE_SCRIPT"
if ! grep -qF "$RESTORE_SCRIPT" "$CUSTOM_STARTUP"; then
    echo "bash \"$RESTORE_SCRIPT\" &" >> "$CUSTOM_STARTUP"
fi
chmod +x "$CUSTOM_STARTUP"

# Ports entry
[ -f "$GAMELIST_XML" ] || echo '<?xml version="1.0" encoding="UTF-8"?><gameList></gameList>' > "$GAMELIST_XML"

echo "Downloading the SBUA logo and wheel..."
curl -fLs -o "$LOGO_DEST" "$LOGO_URL" || echo "Could not download the logo."
curl -fLs -o "$WHEEL_DEST" "$WHEEL_URL" || echo "Could not download the wheel image."

echo "Adding SBUA to the Ports gamelist..."
xmlstarlet ed -P -L -d "/gameList/game[path='./SBUA.sh']" "$GAMELIST_XML"
xmlstarlet ed -P \
  -s "/gameList" -t elem -n "game" -v "" \
  -s "/gameList/game[last()]" -t elem -n "path" -v "./SBUA.sh" \
  -s "/gameList/game[last()]" -t elem -n "name" -v "SUPER Unofficial Batocera Add-Ons" \
  -s "/gameList/game[last()]" -t elem -n "image" -v "./images/SBUA.png" \
  -s "/gameList/game[last()]" -t elem -n "marquee" -v "./images/SBUA_Wheel.png" \
  "$GAMELIST_XML" > "${GAMELIST_XML}.tmp" && mv "${GAMELIST_XML}.tmp" "$GAMELIST_XML"
rm -f "${GAMELIST_XML}.tmp"

curl -fs http://127.0.0.1:1234/reloadgames || true

# Python hook that lets add-ons add EmulationStation generators (shared with
# BUA, the same file; only if missing)
USERCUSTOMIZE_DIR=$(HOME=/userdata/system python3 -c 'import site; print(site.getusersitepackages())' 2>/dev/null)
[ -n "$USERCUSTOMIZE_DIR" ] || USERCUSTOMIZE_DIR="/userdata/system/.local/lib/python3.12/site-packages"
if [ ! -f "$USERCUSTOMIZE_DIR/usercustomize.py" ]; then
    echo "Installing the add-on Python hook..."
    mkdir -p "$USERCUSTOMIZE_DIR"
    curl -fLs -o "$USERCUSTOMIZE_DIR/usercustomize.py" "$REPO_RAW/usercustomize.py"
fi

echo
echo "Installation complete! Open SUPER Unofficial Batocera Add-Ons from the Ports menu."
