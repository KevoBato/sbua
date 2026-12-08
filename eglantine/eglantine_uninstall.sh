#!/bin/bash
# Uninstaller for the Switch 2 emulators (Eglantine, Lichii, Orchid),
# installed by eglantine.sh.
# Removes the emulators and their generators (or batocera-launch emulators on
# Batocera 44+), the Switch 2 system and its settings from EmulationStation,
# the "(emulator)" list entries, the F1 > Applications entries, the switch2
# settings the installer added to batocera.conf, and the log.
# Kept: games in /userdata/roms/switch2, the shared keys and firmware
# (/userdata/bios/switch2), saves (/userdata/saves/switch2), and each
# emulator's own settings (/userdata/system/.config/<emulator>); settings
# changed from ES get back the emulator's own values.
# The BUA Python hook is shared with other add-ons, so it stays.

APP_NAME="the Switch 2 emulators"

install_dir="/userdata/system/add-ons/eglantine"
es_config_dir="/userdata/system/configs/emulationstation"
rom_dir="/userdata/roms/switch2"
batocera_conf="/userdata/system/batocera.conf"
log_file="/userdata/system/logs/eglantine.log"
restore_script="/userdata/system/configs/eglantine/restore_desktop_entry.sh"
NAMES=(Eglantine Lichii Orchid)

echo "Removing ${APP_NAME}..."

# Each AppImage runs its emulator as a separate process (eglantine, lichii,
# orchid), which can hang after a crash and ignore a normal stop
pkill -f "${install_dir}/[a-z]*\.AppImage" >/dev/null 2>&1
for name in "${NAMES[@]}"; do pkill -x "${name,,}" >/dev/null 2>&1; done
sleep 2
for name in "${NAMES[@]}"; do pkill -9 -x "${name,,}" >/dev/null 2>&1; done

# Give each emulator back its own values for settings chosen in ES
# (eglantine-settings.py before eglantine_config.py)
for helper in eglantine_config.py eglantine-settings.py; do
    [ -f "${install_dir}/${helper}" ] || continue
    for name in "${NAMES[@]}"; do
        python3 "${install_dir}/${helper}" "${name,,}" >/dev/null 2>&1
    done
    break
done

rm -rf "${install_dir:?}"
rm -f "${es_config_dir}/es_systems_switch2.cfg" "${es_config_dir}/es_features_switch2.cfg" "${log_file}"

# Batocera 44+: the batocera-launch emulators, under any Python version's folder
rm -rf /userdata/system/.local/lib/python3*/site-packages/batocera_launch_eglantine \
       /userdata/system/.local/lib/python3*/site-packages/batocera_launch_eglantine-*.dist-info

for name in "${NAMES[@]}"; do
    # The "(emulator)" entries in the Switch 2 list
    rm -f "${rom_dir}/${name}.sw2" "${rom_dir}/images/${name,,}.png"
    if [ -f "${rom_dir}/gamelist.xml" ]; then
        xmlstarlet ed -d "/gameList/game[path='./${name}.sw2']" "${rom_dir}/gamelist.xml" > "${rom_dir}/gamelist.xml.tmp" \
            && mv "${rom_dir}/gamelist.xml.tmp" "${rom_dir}/gamelist.xml"
    fi
    # F1 > Applications entries
    rm -f "/usr/share/applications/${name}.desktop"
done

# The F1 > Applications entries' restore at boot
if [ -f /userdata/system/custom.sh ]; then
    # Written back in place: on Batocera 43+ custom.sh is a link to
    # custom_service, and sed -i would replace the link with a copy
    sed "\|${restore_script}|d" /userdata/system/custom.sh > /userdata/system/custom.sh.tmp \
        && cat /userdata/system/custom.sh.tmp > /userdata/system/custom.sh
    rm -f /userdata/system/custom.sh.tmp
fi
rm -rf /userdata/system/configs/eglantine

if [ -f "${batocera_conf}" ]; then
    sed -i '/^switch2\.emulator=eglantine$/d; /^switch2\.core=eglantine$/d; /^switch2\.bezel=none$/d' "${batocera_conf}"
fi

echo "Removed ${APP_NAME}. Kept: games in ${rom_dir}, keys and firmware in /userdata/bios/switch2,"
echo "saves in /userdata/saves/switch2, and each emulator's own settings."

killall -9 emulationstation
