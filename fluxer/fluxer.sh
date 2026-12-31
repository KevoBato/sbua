#!/bin/bash
# Installer for Fluxer: the free, open source chat app (text, voice, video
# and screen sharing; fluxer.app, AGPLv3) on Batocera.
#
# - The full Fluxer app, in F1 > Applications (desktop mode): sign in there.
# - With Modern Control Center, a Fluxer tab in the Control Center: join a
#   voice or video channel, mute, deafen, camera, volumes, and a small video
#   overlay over the game that never takes the controller. BCC Settings >
#   Fluxer picks which servers that tab lists.
#
# Fluxer comes from its own download server (pkgs.fluxer.com), the official
# Linux tar.gz. Batocera 43 (X11) and 44 (Wayland), x86_64.

APP_NAME="Fluxer"
install_dir="/userdata/system/add-ons/fluxer"
base_url="https://github.com/KevoBato/sbua/raw/main/fluxer"
desktop_file="/userdata/system/.local/share/applications/fluxer.desktop"
pkg_url="https://pkgs.fluxer.com/desktop/stable/linux/x64/latest/tar_gz"
# Screen-sharing portal for Batocera 44 (made by extra/build-portal.sh)
portal_url="https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/releases/download/AppImages/fluxer-portal.tar.gz"

fail() {
    echo "$1"
    exit 1
}

[ "$(uname -m)" = "x86_64" ] || fail "$APP_NAME needs an x86_64 Batocera."

echo "Installing $APP_NAME..."
# A running Fluxer keeps its files open: close it first
pkill -f "$install_dir/app/fluxer( |_desktop|$)" 2>/dev/null
pkill -f "$install_dir/fluxer-x11raise" 2>/dev/null
pkill -f "$install_dir/fluxer-ctl overlay-watch" 2>/dev/null
[ -x "$install_dir/fluxer-portal" ] && "$install_dir/fluxer-portal" stop 2>/dev/null
mkdir -p "$install_dir"

tmp="$install_dir/download"
rm -rf "$tmp"; mkdir -p "$tmp"
echo "Downloading $APP_NAME..."
wget -q --show-progress -O "$tmp/fluxer.tar.gz" "$pkg_url" || fail "Failed to download $APP_NAME."
tar xzf "$tmp/fluxer.tar.gz" -C "$tmp" || fail "Failed to unpack $APP_NAME."
new_app=$(find "$tmp" -maxdepth 1 -type d -name 'Fluxer-*' | head -n1)
[ -x "$new_app/fluxer_desktop" ] || fail "The $APP_NAME download looks wrong."
rm -rf "$install_dir/app"
mv "$new_app" "$install_dir/app"
rm -rf "$tmp"

# The launcher, the Control Center helper, the X11 overlay helper, the
# wrapper that keeps Fluxer off the Steam Controller's hidraw and the
# screen-sharing portal starter
for f in fluxer-launch fluxer-ctl fluxer-x11raise fluxer-nohid fluxer-portal; do
    wget -q -O "$install_dir/$f" "$base_url/extra/$f" || fail "Failed to download $f."
    chmod +x "$install_dir/$f"
done
# Batocera 44 (Wayland) has no screen-sharing portal: without this one Fluxer
# can share only its own windows, not the game
if [ -x /usr/bin/labwc ]; then
    echo "Downloading the screen-sharing portal..."
    rm -rf "$install_dir/portal"
    if wget -q --show-progress -O "$install_dir/portal.tar.gz" "$portal_url" &&
       tar xzf "$install_dir/portal.tar.gz" -C "$install_dir"; then
        :
    else
        rm -rf "$install_dir/portal"
        echo "The screen-sharing portal didn't download: Fluxer can't share the screen."
    fi
    rm -f "$install_dir/portal.tar.gz"
fi

cp "$install_dir/app/resources/icons/256x256.png" "$install_dir/fluxer.png" 2>/dev/null

# Fluxer in the F1 file manager's Applications menu
mkdir -p "$(dirname "$desktop_file")"
cat > "$desktop_file" << EOF
[Desktop Entry]
Type=Application
Name=Fluxer
Comment=Chat, voice and video calls
Exec=$install_dir/fluxer-ctl open
Icon=$install_dir/fluxer.png
Terminal=false
Categories=Network;Chat;batocera.linux;
StartupWMClass=fluxer
EOF

echo ""
echo "$APP_NAME is installed. Open it from F1 > Applications > Fluxer and sign in once."
if [ -x /userdata/system/add-ons/bcc-custom/controlcenter/controlcenter.py ] || [ -d /userdata/system/add-ons/bcc-custom ]; then
    echo "The Control Center (Hotkey + east face button) now has a Fluxer tab; pick its servers in BCC Settings > Fluxer."
else
    echo "Install Modern Control Center too for a Fluxer tab in the Control Center (calls while you play)."
fi
