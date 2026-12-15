#!/bin/bash
# Installer for WinBoat (https://github.com/winboat-org/winboat): Windows apps
# in their own windows on Batocera. WinBoat runs Windows in a Docker container
# (dockur/windows, a KVM virtual machine) and shows each app through FreeRDP.
#
# Installs:
#   - Docker, through BUA's Docker add-on, if it isn't running
#   - the Docker Compose plugin, if Docker has none (WinBoat needs Compose v2)
#   - FreeRDP 3 from Flathub, if there is no FreeRDP 3 (WinBoat runs the
#     com.freerdp.FreeRDP Flatpak itself when it finds no xfreerdp)
#   - the WinBoat AppImage, a launcher and an F1 Applications entry
#
# Windows itself is installed from inside WinBoat on first start (a few GB of
# downloads; the virtual disk goes in the folder chosen there).

APPNAME="WinBoat"
REPO="winboat-org/winboat"
BUA_RAW="https://github.com/KevoBato/sbua/raw/refs/heads/main"
ICON_URL="${BUA_RAW}/winboat/extra/winboat-icon.png"
DOCKER_INSTALLER="${BUA_RAW}/docker/docker.sh"
FREERDP_FLATPAK="com.freerdp.FreeRDP"

ADDONS_DIR="/userdata/system/add-ons"
CONFIGS_DIR="/userdata/system/configs"
DESKTOP_DIR="/usr/share/applications"
CUSTOM_SCRIPT="/userdata/system/custom.sh"
APP_DIR="${ADDONS_DIR}/${APPNAME,,}"
APP_CONFIG_DIR="${CONFIGS_DIR}/${APPNAME,,}"
APPIMAGE="${APP_DIR}/${APPNAME,,}.AppImage"
LAUNCHER="${APP_DIR}/${APPNAME,,}-launcher.sh"
SHIM_DIR="${APP_DIR}/bin"
ICON="${APP_DIR}/extra/${APPNAME,,}-icon.png"
PERSISTENT_DESKTOP="${APP_CONFIG_DIR}/${APPNAME,,}.desktop"
RESTORE_SCRIPT="${APP_CONFIG_DIR}/restore_desktop_entry.sh"
COMPOSE_PLUGIN="/userdata/system/.docker/cli-plugins/docker-compose"
# What this installer added, so the uninstaller removes only that
INSTALLED_LIST="${APP_DIR}/installed-by-bua"

fail() {
    dialog --title "${APPNAME}" --msgbox "$1" 0 0
    clear
    exit 1
}

docker_running() {
    command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1
}

freerdp3_found() {
    local cmd
    for cmd in xfreerdp3 xfreerdp; do
        command -v "${cmd}" >/dev/null 2>&1 \
            && "${cmd}" --version 2>/dev/null | grep -q "version 3\." && return 0
    done
    command -v flatpak >/dev/null 2>&1 \
        && flatpak run --command=xfreerdp "${FREERDP_FLATPAK}" --version 2>/dev/null | grep -q "version 3\."
}

# --- Checks, before anything is downloaded ---------------------------------

[ "$(uname -m)" = "x86_64" ] || fail "${APPNAME} runs on x86_64 PCs only."

if ! grep -qE 'vmx|svm' /proc/cpuinfo || [ ! -e /dev/kvm ]; then
    fail "${APPNAME} needs hardware virtualization (KVM), which this PC doesn't offer.\n\nTurn on Intel VT-x or AMD-V (SVM) in the BIOS/UEFI settings, then install again."
fi


mem_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
free_kb=$(df -Pk /userdata | awk 'NR==2 {print $4}')
warnings=""
[ "${mem_kb:-0}" -lt 4000000 ] && warnings+="- ${APPNAME} needs at least 4 GB of RAM; this PC has $((mem_kb / 1024)) MB.\n"
[ "$(nproc)" -lt 2 ] && warnings+="- ${APPNAME} needs at least 2 CPU threads.\n"
[ "${free_kb:-0}" -lt 33554432 ] && warnings+="- Windows needs at least 32 GB free on /userdata; $((free_kb / 1048576)) GB is free.\n"
if [ -n "${warnings}" ]; then
    dialog --title "${APPNAME}" --yesno "This PC is below what ${APPNAME} needs:\n\n${warnings}\nInstall anyway?" 0 0 || { clear; exit 1; }
fi

mkdir -p "${APP_DIR}/extra" "${SHIM_DIR}" "${APP_CONFIG_DIR}"
touch "${INSTALLED_LIST}"
note_installed() {
    grep -qxF "$1" "${INSTALLED_LIST}" || echo "$1" >> "${INSTALLED_LIST}"
}

# --- Docker -----------------------------------------------------------------

# On kernels without NAT (Batocera 43) Docker starts only through the docker
# service that gives containers their internet through slirp4netns. An older
# copy of the service, from before that, is replaced and Docker restarted.
DOCKER_SERVICE="/userdata/system/services/docker"
if ! iptables -t nat -S >/dev/null 2>&1 && [ -f "${DOCKER_SERVICE}" ] \
    && ! grep -q slirp4netns "${DOCKER_SERVICE}"; then
    echo "Updating the Docker service for this version of Batocera..."
    curl -fsSL "${BUA_RAW}/docker/docker" -o "${DOCKER_SERVICE}.tmp" \
        && mv "${DOCKER_SERVICE}.tmp" "${DOCKER_SERVICE}" && chmod +x "${DOCKER_SERVICE}" \
        || fail "Updating the Docker service failed. Check the internet connection and try again."
    "${DOCKER_SERVICE}" restart
fi

if ! docker_running; then
    if [ -x /userdata/system/batocera-containers/batocera-containers ]; then
        echo "Starting Docker..."
        batocera-services start docker >/dev/null 2>&1
    else
        echo "Installing Docker (BUA's Docker add-on)..."
        curl -fsSL "${DOCKER_INSTALLER}" | bash
        note_installed docker
    fi
    for _ in $(seq 1 90); do
        docker_running && break
        sleep 1
    done
    docker_running || fail "Docker could not be started, so ${APPNAME} was not installed.\n\nInstall Docker from the Docker Menu, check that it runs, then install ${APPNAME} again."
fi

# --- Docker Compose v2 --------------------------------------------------------

# WinBoat's own test: the first x.y.z in "docker compose version" has major 2+
compose_major() {
    docker compose version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 | cut -d. -f1
}
if [ "$(compose_major)" -lt 2 ] 2>/dev/null || [ -z "$(compose_major)" ]; then
    echo "Installing the Docker Compose plugin..."
    compose_url=$(curl -fsSL https://api.github.com/repos/docker/compose/releases/latest \
        | jq -r '.assets[] | select(.name == "docker-compose-linux-x86_64") | .browser_download_url')
    [ -n "${compose_url}" ] || fail "Could not find the Docker Compose download. Check the internet connection and try again."
    mkdir -p "$(dirname "${COMPOSE_PLUGIN}")"
    wget -q --show-progress -O "${COMPOSE_PLUGIN}.tmp" "${compose_url}" \
        && mv "${COMPOSE_PLUGIN}.tmp" "${COMPOSE_PLUGIN}" \
        || fail "Downloading Docker Compose failed."
    chmod +x "${COMPOSE_PLUGIN}"
    note_installed compose
    docker compose version || fail "Docker Compose was downloaded but doesn't run."
fi

# --- FreeRDP 3 ------------------------------------------------------------------

if ! freerdp3_found; then
    echo "Installing FreeRDP 3 from Flathub (about 140 MB with its runtime)..."
    command -v flatpak >/dev/null 2>&1 || fail "FreeRDP 3 is needed, and Flatpak, which would install it, isn't available."
    flatpak remotes --system 2>/dev/null | grep -q '^flathub' \
        || flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
    runtimes_before="$(flatpak list --system --runtime --columns=ref 2>/dev/null)"
    flatpak install --system -y --noninteractive flathub "${FREERDP_FLATPAK}" \
        || fail "Installing FreeRDP from Flathub failed."
    note_installed freerdp
    # The runtimes it brought, so the uninstaller removes those and no others
    flatpak list --system --runtime --columns=ref 2>/dev/null \
        | grep -vxF -f <(printf '%s\n' "${runtimes_before}") >> "${APP_DIR}/flatpak-runtimes-by-bua"
    freerdp3_found || fail "FreeRDP was installed but doesn't report version 3."
fi

# --- WinBoat ---------------------------------------------------------------------

echo "Finding the latest ${APPNAME} release..."
appimage_url=$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" \
    | jq -r '.assets[] | select(.name | endswith("x86_64.AppImage")) | .browser_download_url' | head -n 1)
[ -n "${appimage_url}" ] || fail "Could not find the ${APPNAME} AppImage. Check the internet connection and try again."

echo "Downloading ${APPNAME}..."
wget -q --show-progress -O "${APPIMAGE}.tmp" "${appimage_url}" \
    && mv "${APPIMAGE}.tmp" "${APPIMAGE}" \
    || { rm -f "${APPIMAGE}.tmp"; fail "Downloading ${APPNAME} failed."; }
chmod a+x "${APPIMAGE}"

# Tell BUA's Updater which release was installed (only when BUA runs this
# installer with its updater package; otherwise bua_register isn't defined).
release_tag=$(echo "${appimage_url}" | sed -n 's#.*/releases/download/\([^/]*\)/.*#\1#p')
if [ -n "${release_tag}" ] && declare -F bua_register >/dev/null 2>&1; then
    bua_register "${release_tag}" "github_release" "${REPO%%/*}" "${REPO#*/}" "custom" "" "" "" "${release_tag}"
fi

if wget -q -O "${ICON}.tmp" "${ICON_URL}"; then
    mv "${ICON}.tmp" "${ICON}"
else
    rm -f "${ICON}.tmp"
    echo "Could not download the ${APPNAME} icon."
fi

# Opens Windows apps and files from Batocera (shortcuts, Open with WinBoat),
# lists the Windows apps for shortcuts, and sets .exe/.msi to open with it
for helper in winboat-run winboat-shortcuts winboat-filetypes winboat-idle-stop; do
    curl -fsSL "${BUA_RAW}/winboat/extra/${helper}" -o "${APP_DIR}/${helper}.tmp" \
        && mv "${APP_DIR}/${helper}.tmp" "${APP_DIR}/${helper}" \
        || { rm -f "${APP_DIR}/${helper}.tmp"; fail "Downloading ${APPNAME}'s ${helper} failed."; }
    chmod +x "${APP_DIR}/${helper}"
done

# WinBoat checks that the user is in the docker group (id -Gn). Batocera runs
# everything as root, which can use Docker but isn't in that group, so the
# launcher puts this id first on WinBoat's PATH. Every other use of id goes
# to the real one.
cat > "${SHIM_DIR}/id" <<'EOF'
#!/bin/bash
# Made by BUA's WinBoat installer: root can use Docker, so report the docker
# group to WinBoat's check
if [ "$#" -eq 1 ] && [ "$1" = "-Gn" ] && [ "$(/usr/bin/id -u)" = "0" ]; then
    echo "$(/usr/bin/id -Gn) docker"
else
    exec /usr/bin/id "$@"
fi
EOF
chmod +x "${SHIM_DIR}/id"

cat > "${LAUNCHER}" <<EOF
#!/bin/bash
# Launcher for ${APPNAME}, made by BUA's WinBoat installer
APP_DIR="${APP_DIR}"

# Windows runs in a Docker container, so Docker must be running
if ! docker info >/dev/null 2>&1; then
    batocera-services start docker >/dev/null 2>&1
    for _ in \$(seq 1 60); do
        docker info >/dev/null 2>&1 && break
        sleep 1
    done
fi
# Windows runs only while WinBoat or one of its apps is open: it never starts
# at boot, and winboat-idle-stop shuts it down once nothing is open
docker update --restart no WinBoat >/dev/null 2>&1
setsid -f "\${APP_DIR}/winboat-idle-stop" </dev/null >/dev/null 2>&1

export PATH="\${APP_DIR}/bin:\${PATH}"
cd /userdata/system || exit 1

# WinBoat's window is at least 1288 pixels wide. On a narrower screen (a TV
# turned to portrait, a small panel) it is scaled down to fit.
scale=()
width=\$(xrandr --current 2>/dev/null | sed -n 's/.* current \([0-9]*\) x .*/\1/p' | head -n 1)
if [ -n "\${width}" ] && [ "\${width}" -lt 1320 ]; then
    scale=(--force-device-scale-factor="\$(awk -v w="\${width}" 'BEGIN { printf "%.2f", w / 1340 }')")
fi

# Electron's sandbox can't run as root
exec "\${APP_DIR}/${APPNAME,,}.AppImage" --no-sandbox "\${scale[@]}" "\$@" > "\${APP_DIR}/${APPNAME,,}.log" 2>&1
EOF
chmod +x "${LAUNCHER}"

# --- F1 Applications entries -------------------------------------------------------

# WinBoat itself, WinBoat Shortcuts (makes shortcuts to Windows apps, kept in
# ${APP_CONFIG_DIR}/applications) and a hidden entry that opens .exe and .msi
# files with WinBoat. X-WinBoat puts them in the WinBoat section of the
# desktop's app menu.
mkdir -p "${APP_CONFIG_DIR}/applications"

cat > "${PERSISTENT_DESKTOP}" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=${APPNAME}
Comment=Windows apps on Batocera
Exec=${LAUNCHER}
Icon=${ICON}
Terminal=false
Categories=Game;batocera.linux;X-WinBoat;
EOF

cat > "${APP_CONFIG_DIR}/${APPNAME,,}-shortcuts.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=${APPNAME} Shortcuts
Comment=Shortcuts to your Windows apps, in F1 Applications and the desktop
Exec=${APP_DIR}/winboat-shortcuts
Icon=${ICON}
Terminal=false
Categories=Game;batocera.linux;X-WinBoat;
EOF

cat > "${APP_CONFIG_DIR}/${APPNAME,,}-open.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=${APPNAME} (Windows)
Comment=Open Windows programs in ${APPNAME}
Exec=${APP_DIR}/winboat-run --file %f
Icon=${ICON}
Terminal=false
NoDisplay=true
MimeType=application/x-ms-dos-executable;application/x-msdownload;application/vnd.microsoft.portable-executable;application/x-msi;
EOF

for entry in "${APP_CONFIG_DIR}"/*.desktop "${APP_CONFIG_DIR}"/applications/*.desktop; do
    [ -f "${entry}" ] || continue
    chmod +x "${entry}"
    cp "${entry}" "${DESKTOP_DIR}/"
done

# Double-clicking an .exe or .msi opens it with WinBoat, unless another app
# already opens those files
"${APP_DIR}/winboat-filetypes" set

# /usr/share/applications isn't persistent, so the entries (and the
# shortcuts made with WinBoat Shortcuts) are copied back at each boot by a
# line in custom.sh (on Batocera 43 and later, run by BUA's
# custom_service_handler service)
cat > "${RESTORE_SCRIPT}" <<EOF
#!/bin/bash
for entry in "${APP_CONFIG_DIR}"/*.desktop "${APP_CONFIG_DIR}"/applications/*.desktop; do
    [ -f "\${entry}" ] || continue
    target="${DESKTOP_DIR}/\$(basename "\${entry}")"
    if [ ! -f "\${target}" ]; then
        cp "\${entry}" "\${target}"
        chmod +x "\${target}"
    fi
done

# Windows runs only when it's needed. WinBoat sets its container to restart
# after a failure, and Docker counts a shutdown as one, so the VM would start
# at every boot. Once Docker is up, the container is set not to restart, and
# stopped if Docker started it while nothing of WinBoat is open.
(
    for _ in \$(seq 1 120); do docker info >/dev/null 2>&1 && break; sleep 2; done
    docker container inspect WinBoat >/dev/null 2>&1 || exit 0
    docker update --restart no WinBoat >/dev/null 2>&1
    sleep 5
    if [ "\$(docker inspect -f '{{.State.Running}}' WinBoat 2>/dev/null)" = "true" ] &&
       ! pgrep -f "${APP_DIR}/(winboat-run|${APPNAME,,}.AppImage)" >/dev/null; then
        docker stop WinBoat >/dev/null 2>&1
    fi
) &
EOF
chmod +x "${RESTORE_SCRIPT}"

RESTORE_LINE="bash \"${RESTORE_SCRIPT}\" &"
[ -f "${CUSTOM_SCRIPT}" ] || echo "#!/bin/bash" > "${CUSTOM_SCRIPT}"
grep -qxF "${RESTORE_LINE}" "${CUSTOM_SCRIPT}" || echo "${RESTORE_LINE}" >> "${CUSTOM_SCRIPT}"
chmod +x "${CUSTOM_SCRIPT}"

dialog --title "${APPNAME}" --msgbox "${APPNAME} is installed.\n\nOpen it from F1 > Applications > ${APPNAME}. On first start it sets up Windows: this downloads several GB and takes a while.\n\nOnce Windows is set up, ${APPNAME} Shortcuts (also in F1 > Applications) puts your Windows apps in F1 > Applications and the desktop's app menu. Double-clicking an .exe or .msi file in /userdata/system opens it in Windows.\n\nYou need a mouse and keyboard to use ${APPNAME}." 0 0
clear
