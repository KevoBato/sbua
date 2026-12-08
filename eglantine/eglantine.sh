#!/bin/bash
# Installer for SBUA's Switch 2 emulators: Eglantine (the main Switch 2
# emulator), Lichii and Orchid (forks of it with their own game fixes).
# Installs each one's latest Linux AppImage to /userdata/system/add-ons/eglantine
# and adds a Nintendo Switch 2 system to EmulationStation (Hotkey+Start exits).
# Eglantine runs games by default; pick Lichii or Orchid for a game (or the
# whole system) under Emulator in ES's game or system settings. The main
# emulator settings are in those menus too.
# Each emulator's own window opens from its "(emulator)" entry in the Switch 2
# list and from F1 > Applications.
# Games go in /userdata/roms/switch2: a folder per game named "<Game>.sw2"
# holding the dump (base/exefs/main, base/romfs, ...), or a .nup (NX Package)
# or .nx (NX archive) file. Eglantine can't open .nx, so those start in
# Orchid when Eglantine is picked.
# Keys and firmware are shared by the three emulators, in /userdata/bios/switch2
# (keys/ and nand-system/): set them up once, in any of them. So are saves, in
# /userdata/saves/switch2. Each emulator keeps its own settings
# (/userdata/system/.config/<emulator>).
# Like Batocera's own emulators, the generators write the emulator's settings
# before each game: the options chosen in ES, the players' controllers (off
# with CONTROLS > AUTO CONTROLLER CONFIG in the Switch 2 settings) and the
# saves folder (eglantine_config.py).
# This add-on used to install PokeDinner (a fork of Eglantine). Its keys,
# firmware, saves and settings (in .../eden) are copied over on the first
# install of this version.
# Batocera 44 replaced configgen/emulatorlauncher with batocera-launch, which
# finds emulators through Python entry points, so the installer reads the
# Batocera version and installs the matching launcher.
# Optional: EGLANTINE_URL, LICHII_URL, ORCHID_URL=<direct .AppImage link> to
# install a specific build of one of them.

# Variables
install_dir="/userdata/system/add-ons/eglantine"
es_config_dir="/userdata/system/configs/emulationstation"
rom_dir="/userdata/roms/switch2"
batocera_conf="/userdata/system/batocera.conf"
shared_dir="/userdata/bios/switch2"
saves_dir="/userdata/saves/switch2"
data_home="/userdata/system/.local/share"
config_home="/userdata/system/.config"
# Python's per-user site-packages, as seen by EmulationStation (HOME=/userdata/system)
user_site=$(HOME=/userdata/system python3 -c 'import site; print(site.getusersitepackages())')
base_url="https://github.com/KevoBato/sbua/raw/main/eglantine"
bua_url="https://github.com/KevoBato/sbua/raw/main/app"

# The emulators: id, name, GitHub repo, and the name of its Linux x86_64
# AppImage in a release (a regular expression)
EMULATORS=(eglantine lichii orchid)
declare -A NAME=([eglantine]="Eglantine" [lichii]="Lichii" [orchid]="Orchid")
declare -A REPO=([eglantine]="Eglantine-Community/Eglantine" [lichii]="zortos293/Lichii" [orchid]="MythosOfs/Orchid")
declare -A ASSET=(
    [eglantine]='eglantine-linux-x86_64\.AppImage'
    [lichii]='lichii-linux-x86_64\.AppImage'
    [orchid]='orchid-[^/"]*-linux-x86_64\.AppImage'
)
declare -A URL_OVERRIDE=([eglantine]="${EGLANTINE_URL:-}" [lichii]="${LICHII_URL:-}" [orchid]="${ORCHID_URL:-}")

fail() {
    echo "$1"
    rm -f "$install_dir"/*.AppImage.tmp
    exit 1
}

# set_conf key value: add or update a line in batocera.conf
set_conf() {
    if grep -q "^$1=" "$batocera_conf" 2>/dev/null; then
        sed -i "s|^$1=.*|$1=$2|" "$batocera_conf"
    else
        [ -f "$batocera_conf" ] && [ -n "$(tail -c1 "$batocera_conf")" ] && echo >> "$batocera_conf"
        echo "$1=$2" >> "$batocera_conf"
    fi
}

# latest_appimage <id>: the download link of the emulator's Linux AppImage in
# its latest release. Read from GitHub's web pages, not its API (60 requests
# an hour without a token, shared by everyone behind the same address).
latest_appimage() {
    local id="$1" repo latest tag path
    latest=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/${REPO[$1]}/releases/latest")
    tag=$(echo "$latest" | sed -n 's|.*/releases/tag/||p')
    # The repo the redirect ends at (GitHub follows a repo that has moved)
    repo=$(echo "$latest" | sed -n 's|^https://github.com/\([^/]*/[^/]*\)/releases/tag/.*|\1|p')
    [ -n "$tag" ] && [ -n "$repo" ] || return 1
    path=$(curl -fsSL "https://github.com/$repo/releases/expanded_assets/$tag" \
        | grep -oE "/$repo/releases/download/[^\"]*/${ASSET[$id]}\"" | head -n1 | tr -d '"')
    [ -n "$path" ] || return 1
    echo "https://github.com$path"
}

# install_appimage <id>: download the latest AppImage, keeping the one already
# installed until the new one is complete
install_appimage() {
    local id="$1" url file="$install_dir/$1.AppImage"
    url="${URL_OVERRIDE[$id]}"
    [ -n "$url" ] || url=$(latest_appimage "$id")
    if [ -z "$url" ]; then
        echo "Could not find ${NAME[$id]}'s latest Linux AppImage on github.com/${REPO[$id]}."
        return 1
    fi
    echo "Downloading ${NAME[$id]}: $(basename "$url")..."
    if ! wget -q --show-progress -O "$file.tmp" "$url"; then
        rm -f "$file.tmp"
        echo "Failed to download ${NAME[$id]}."
        return 1
    fi
    if [ "$(head -c4 "$file.tmp" | od -An -c | tr -d ' ')" != '177ELF' ]; then
        rm -f "$file.tmp"
        echo "${NAME[$id]}'s download is not an AppImage. Not installed."
        return 1
    fi
    mv -f "$file.tmp" "$file"
    chmod +x "$file"
    basename "$url" > "$install_dir/$id.version"
}

# app_icon <id>: the emulator's icon (the AppImage's .DirIcon), for
# F1 > Applications and the Switch 2 list
app_icon() {
    local id="$1" tmp icon
    tmp=$(mktemp -d)
    (cd "$tmp" && "$install_dir/$id.AppImage" --appimage-extract .DirIcon >/dev/null 2>&1)
    icon="$tmp/squashfs-root/.DirIcon"
    if [ -L "$icon" ]; then
        (cd "$tmp" && "$install_dir/$id.AppImage" --appimage-extract "$(readlink "$icon")" >/dev/null 2>&1)
        icon="$tmp/squashfs-root/$(readlink "$icon")"
    fi
    [ -f "$icon" ] && cp -f "$icon" "$install_dir/$id.png"
    rm -rf "$tmp"
}

# share_dir <emulator's folder> <shared folder>: make the emulator's folder a
# link to the shared one. Files already in the emulator's folder are moved
# into the shared one (files already there win).
share_dir() {
    local own="$1" shared="$2"
    mkdir -p "$shared" "$(dirname "$own")"
    if [ -L "$own" ]; then
        rm -f "$own"
    elif [ -d "$own" ]; then
        cp -an "$own"/. "$shared"/ && rm -rf "$own"
    fi
    # Still a folder if its files couldn't be copied: left as it is
    [ -e "$own" ] || ln -s "$shared" "$own"
}

if [ "$(uname -m)" != "x86_64" ]; then
    fail "The Switch 2 emulators only have x86_64 Linux builds. This machine is $(uname -m)."
fi

# Pick the launcher by Batocera version: 44 and later use batocera-launch,
# 43 and earlier use configgen's emulatorlauncher.
batocera_version=$(batocera-version 2>/dev/null)
major=$(echo "$batocera_version" | grep -o '^[0-9]*')
echo "Batocera version: ${batocera_version:-unknown}"
[ -n "$major" ] || fail "Could not read the Batocera version."
if [ "$major" -ge 44 ]; then
    launcher="batocera-launch"
    package="batocera_launch.emulator"
else
    launcher="emulatorlauncher"
    package="configgen.generators"
fi
# Make sure that launcher is really there (early Batocera 44 test builds still
# had configgen). -I keeps the per-user folders and the current directory out,
# so only the system's own packages count.
python3 -I -c "import $package" 2>/dev/null \
    || fail "Batocera $major should have $launcher, but $package is missing. Nothing was installed."
echo "Launcher: $launcher"

# Ensure BUA Python hook is present (it lets emulatorlauncher find the generators)
if [ "$launcher" = "emulatorlauncher" ] && [ ! -f "$user_site/usercustomize.py" ]; then
    echo "Installing BUA Python hook..."
    mkdir -p "$user_site"
    wget -q --show-progress -O "$user_site/usercustomize.py" "$bua_url/usercustomize.py"
fi

mkdir -p "$install_dir"

# The PokeDinner build this add-on used to install (eglantine.AppImage with
# no eglantine.version next to it): stop it, and remember to bring its keys,
# firmware, saves and settings over
from_pokedinner=""
if [ -f "$install_dir/eglantine.AppImage" ] && [ ! -f "$install_dir/eglantine.version" ]; then
    from_pokedinner=1
    echo "Replacing PokeDinner with Eglantine, Lichii and Orchid..."
    pkill -f "$install_dir/eglantine.AppImage" >/dev/null 2>&1
    rm -f "$install_dir/settings-state.json"
fi

installed=()
for id in "${EMULATORS[@]}"; do
    if install_appimage "$id"; then
        installed+=("$id")
    elif [ -x "$install_dir/$id.AppImage" ] && [ -f "$install_dir/$id.version" ]; then
        echo "Keeping the ${NAME[$id]} already installed ($(cat "$install_dir/$id.version"))."
        installed+=("$id")
    fi
done
[ ${#installed[@]} -gt 0 ] || fail "None of the Switch 2 emulators could be downloaded. Check the internet connection and try again."
if [ -n "$from_pokedinner" ] && [ ! -f "$install_dir/eglantine.version" ]; then
    # Eglantine failed: don't leave PokeDinner there under Eglantine's name
    rm -f "$install_dir/eglantine.AppImage"
fi

# Keys and firmware, shared by the three. PokeDinner's (and any older Eden
# fork's, in .../eden) are copied in first; nothing in .../eden is removed.
mkdir -p "$shared_dir/keys" "$shared_dir/nand-system"
legacy="$data_home/eden"
[ -d "$legacy/keys" ] && cp -an "$legacy/keys"/. "$shared_dir/keys"/ 2>/dev/null
[ -d "$legacy/nand/system" ] && cp -an "$legacy/nand/system"/. "$shared_dir/nand-system"/ 2>/dev/null
for id in "${EMULATORS[@]}"; do
    # The emulator's own folders. Orchid uses .../eden when it finds that and
    # no .../orchid, so .../orchid must be there first.
    mkdir -p "$data_home/$id/nand" "$config_home/$id"
    share_dir "$data_home/$id/keys" "$shared_dir/keys"
    share_dir "$data_home/$id/nand/system" "$shared_dir/nand-system"
done
# Saves, shared by the three in /userdata/saves/switch2 (the generators set
# that as their save folder). Each emulator's saves so far are copied there,
# Eglantine's first (a save already there wins); the old ones are left as they
# are. Its system/ is the shared firmware's, as it was in the emulator's
# own folder.
mkdir -p "$saves_dir/user/save"
for dir in "$data_home/eglantine" "$data_home/lichii" "$data_home/orchid" "$legacy"; do
    [ -d "$dir/nand/user/save" ] && cp -an "$dir/nand/user/save"/. "$saves_dir/user/save"/ 2>/dev/null
done
[ -e "$saves_dir/system" ] || ln -s "$shared_dir/nand-system" "$saves_dir/system"
# PokeDinner's games' updates and DLC and its settings (controllers among
# them) go to Eglantine, unless Eglantine already has its own
if [ -n "$from_pokedinner" ]; then
    if [ -d "$legacy/nand/user" ] && [ ! -e "$data_home/eglantine/nand/user" ]; then
        cp -a "$legacy/nand/user" "$data_home/eglantine/nand/user" && echo "Copied PokeDinner's updates and DLC to Eglantine."
    fi
    if [ -f "$config_home/eden/qt-config.ini" ] && [ ! -e "$config_home/eglantine/qt-config.ini" ]; then
        cp -a "$config_home/eden/qt-config.ini" "$config_home/eglantine/qt-config.ini" && echo "Copied PokeDinner's settings to Eglantine."
    fi
fi

# Download the launchers for this Batocera and the launch wrapper
if [ "$launcher" = "batocera-launch" ]; then
    # A package plus the dist-info that registers it as the "eglantine",
    # "lichii" and "orchid" emulators
    echo "Downloading batocera-launch emulators..."
    plugin_dir="$user_site/batocera_launch_eglantine"
    dist_info="$user_site/batocera_launch_eglantine-1.0.dist-info"
    mkdir -p "$plugin_dir" "$dist_info"
    wget -q --show-progress -O "$plugin_dir/__init__.py" "$base_url/launch/batocera_launch_eglantine/__init__.py" \
        || fail "Failed to download the batocera-launch emulators."
    printf 'Metadata-Version: 2.1\nName: batocera-launch-eglantine\nVersion: 1.0\n' > "$dist_info/METADATA"
    printf '[batocera_launch.emulators]\neglantine = batocera_launch_eglantine:Eglantine\nlichii = batocera_launch_eglantine:Lichii\norchid = batocera_launch_eglantine:Orchid\n' \
        > "$dist_info/entry_points.txt"
else
    echo "Downloading generators..."
    for id in "${EMULATORS[@]}"; do
        mkdir -p "$install_dir/generator/$id"
        wget -q --show-progress -O "$install_dir/generator/$id/__init__.py" "$base_url/generator/$id/__init__.py" \
            && wget -q --show-progress -O "$install_dir/generator/$id/${id}Generator.py" "$base_url/generator/$id/${id}Generator.py" \
            || fail "Failed to download the ${NAME[$id]} generator."
    done
fi
wget -q --show-progress -O "$install_dir/eglantine-launch.sh" "$base_url/extra/eglantine-launch.sh" \
    || fail "Failed to download the launch wrapper."
wget -q --show-progress -O "$install_dir/eglantine_config.py" "$base_url/extra/eglantine_config.py" \
    || fail "Failed to download the settings writer."
chmod +x "$install_dir/eglantine-launch.sh" "$install_dir/eglantine_config.py"
# Replaced by eglantine_config.py
rm -f "$install_dir/eglantine-settings.py"

# Download and deploy ES system, and the per-game settings shown in ES
echo "Downloading ES config..."
mkdir -p "$es_config_dir"
# The ROM folder may be a link to another drive, which can be unplugged
[ -L "$rom_dir" ] || mkdir -p "$rom_dir"
wget -q --show-progress -O "$es_config_dir/es_systems_switch2.cfg" "$base_url/extra/es_systems_switch2.cfg"
wget -q --show-progress -O "$es_config_dir/es_features_switch2.cfg" "$base_url/extra/es_features_switch2.cfg"
if [ "$launcher" = "batocera-launch" ]; then
    sed -i 's|<command>emulatorlauncher |<command>batocera-launch |' "$es_config_dir/es_systems_switch2.cfg"
fi

# Each emulator's own window: an icon, an entry in the Switch 2 list (a file,
# not a folder like the games, so eglantine-launch.sh knows it apart) and an
# entry in F1 > Applications. /usr/share/applications is reset at boot, so a
# copy is kept in /userdata and put back by custom.sh.
desktop_dir="/usr/share/applications"
persistent_dir="/userdata/system/configs/eglantine"
restore_script="$persistent_dir/restore_desktop_entry.sh"
mkdir -p "$persistent_dir" "$rom_dir/images" 2>/dev/null
gamelist="$rom_dir/gamelist.xml"
if [ -d "$rom_dir" ] && [ ! -f "$gamelist" ]; then
    printf '<?xml version="1.0" encoding="UTF-8"?>\n<gameList>\n</gameList>\n' > "$gamelist"
fi
for id in "${EMULATORS[@]}"; do
    name="${NAME[$id]}"
    entry="$rom_dir/$name.sw2"
    if [ ! -x "$install_dir/$id.AppImage" ]; then
        # Not installed: no entries for it
        rm -f "$persistent_dir/$name.desktop" "$desktop_dir/$name.desktop" "$entry"
        [ -f "$gamelist" ] && xmlstarlet ed -d "/gameList/game[path='./$name.sw2']" "$gamelist" > "$gamelist.tmp" \
            && mv "$gamelist.tmp" "$gamelist"
        continue
    fi
    app_icon "$id"
    if [ -d "$rom_dir" ]; then
        echo "Opens the $name emulator itself, for keys, firmware, controllers and settings." > "$entry"
        [ -f "$install_dir/$id.png" ] && cp -f "$install_dir/$id.png" "$rom_dir/images/$id.png"
        xmlstarlet ed -d "/gameList/game[path='./$name.sw2']" \
          -s "/gameList" -t elem -n "game" -v "" \
          -s "/gameList/game[last()]" -t elem -n "path" -v "./$name.sw2" \
          -s "/gameList/game[last()]" -t elem -n "name" -v "$name (emulator)" \
          -s "/gameList/game[last()]" -t elem -n "desc" -v "Opens the $name emulator itself, to set up keys, firmware, controllers and its own settings. Keys and firmware are shared with the other Switch 2 emulators." \
          -s "/gameList/game[last()]" -t elem -n "image" -v "./images/$id.png" \
          "$gamelist" > "$gamelist.tmp" && mv "$gamelist.tmp" "$gamelist"
    fi
    cat > "$persistent_dir/$name.desktop" <<DESKTOP
[Desktop Entry]
Version=1.0
Type=Application
Name=$name (Switch 2)
Exec=$install_dir/eglantine-launch.sh $id
Icon=$install_dir/$id.png
Terminal=false
Categories=Game;batocera.linux;
DESKTOP
    chmod +x "$persistent_dir/$name.desktop"
    cp -f "$persistent_dir/$name.desktop" "$desktop_dir/$name.desktop"
    chmod +x "$desktop_dir/$name.desktop"
done
cat > "$restore_script" <<RESTORE
#!/bin/bash
for f in "$persistent_dir"/*.desktop; do
    [ -f "\$f" ] || continue
    if [ ! -f "$desktop_dir/\$(basename "\$f")" ]; then
        cp "\$f" "$desktop_dir/"
        chmod +x "$desktop_dir/\$(basename "\$f")"
    fi
done
RESTORE
chmod +x "$restore_script"
touch /userdata/system/custom.sh
if ! grep -q "$restore_script" /userdata/system/custom.sh; then
    echo "bash \"$restore_script\" &" >> /userdata/system/custom.sh
fi
chmod +x /userdata/system/custom.sh
if [ -d "$rom_dir" ]; then
    cat > "$rom_dir/_info.txt" <<'EOF'
Nintendo Switch 2 games for Eglantine, Lichii and Orchid.

Put each game's dump in its own folder ending in .sw2, for example:
  Mario Kart World.sw2/base/exefs/main
  Mario Kart World.sw2/base/romfs/...

.nup (NX Package: the game with its updates and DLC) and .nx (NX archive)
files go here as they are, for example:
  Mario Kart World.nup
  Mario Kart World.nx
Eglantine can't open .nx files: set to Eglantine, they start in Orchid.

Eglantine runs games by default. To use Lichii or Orchid for a game, pick it
under Emulator in the game's settings (or in the Switch 2 system settings for
every game).

Keys and firmware are set up in any of the emulators (open its "(emulator)"
entry in this list) and are shared by all three: /userdata/bios/switch2.
So are saves: /userdata/saves/switch2.

Controllers are set up from EmulationStation's for each game, as Pro
Controllers. To set them up in the emulator instead, turn off CONTROLS >
AUTO CONTROLLER CONFIG in the Switch 2 settings (or the game's).
EOF
fi

# Batocera has no default emulator for switch2, so set it (without this:
# "emulator missing"). Bezels have no per-system menu for Switch 2, so turn them off.
set_conf switch2.emulator eglantine
set_conf switch2.core eglantine
set_conf switch2.bezel none

# Finish
echo
for id in "${EMULATORS[@]}"; do
    if [ -f "$install_dir/$id.version" ]; then
        echo "${NAME[$id]}: $(cat "$install_dir/$id.version")"
    else
        echo "${NAME[$id]}: not installed (the download failed; run the installer again to retry)"
    fi
done
echo "Installation complete. Put your Switch 2 games in $rom_dir: a folder"
echo "per game named <Game>.sw2, or .nup / .nx files. Keys and firmware: $shared_dir"
echo "Saves: $saves_dir"
echo "If a game exits right away, check /userdata/system/logs/eglantine.log"
killall -9 emulationstation
