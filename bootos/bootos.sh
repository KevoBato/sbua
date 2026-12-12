#!/bin/bash
# Boot to Other OS in the EmulationStation Quit menu (x86_64), for machines that dual boot.
#
# Finds the other OS on the machine (SteamOS, Windows, Bazzite, Ubuntu...) from the firmware's
# boot entries, and ES's SUSPEND SYSTEM entry reads BOOT TO <that OS> and restarts the machine into
# it once (the firmware's BootNext; the boot order itself is not changed). Batocera's files are not
# changed: a boot service bind-mounts the add-on's script over batocera-shutdown, which ES runs for
# that entry ("batocera-shutdown gui"; the power button's calls still go to Batocera's script), and
# its menu text over ES's translation, all in memory. Suspend is not in the menu while the add-on
# is installed. ES shows the entry only where the machine supports suspend.
#
# To pick another entry than the one found, put its number (from "bootos.py list") or a pattern for
# its name in /userdata/system/add-ons/bootos/target; to show another name, put it in .../name.
# Then run "python3 /userdata/system/add-ons/bootos/bootos.py detect" and restart ES.

APPNAME="Boot to Other OS"
REPO_RAW="https://github.com/KevoBato/sbua/raw/refs/heads/main"
DIR=/userdata/system/add-ons/bootos
LABELS=/userdata/system/add-ons/esmenulabels
SERVICE=/userdata/system/services/bootos
FILES="bootos.py batocera-shutdown bootos"

fail() {
    dialog --title "$APPNAME" --msgbox "$1" 8 64
    exit 1
}

[ "$(uname -m)" = "x86_64" ] || fail "$APPNAME is only available for x86_64 Batocera."
[ -d /sys/firmware/efi ] || fail "$APPNAME needs Batocera started in UEFI mode."
command -v efibootmgr >/dev/null || fail "$APPNAME needs efibootmgr, which this Batocera does not have."

echo "Installing $APPNAME..."
mkdir -p "$DIR" "$LABELS/labels.d" /userdata/system/services
# From this script's folder when run from a checkout, otherwise from the repo.
src="$(dirname "${BASH_SOURCE[0]:-/nonexistent}")/extra"
for f in $FILES; do
    if [ -f "$src/$f" ]; then
        cp "$src/$f" "$DIR/.$f.new" || fail "Could not copy $f."
    else
        curl -fsSL "$REPO_RAW/bootos/extra/$f" -o "$DIR/.$f.new" || fail "Download failed ($f)."
    fi
done
# The menu text helper, shared with other add-ons that rename ES menu entries.
if [ -f "$src/../../esmenulabels/esmenulabels.py" ]; then
    cp "$src/../../esmenulabels/esmenulabels.py" "$LABELS/.esmenulabels.py.new" || fail "Could not copy esmenulabels.py."
else
    curl -fsSL "$REPO_RAW/esmenulabels/esmenulabels.py" -o "$LABELS/.esmenulabels.py.new" \
        || fail "Download failed (esmenulabels.py)."
fi
# Stop an earlier copy before its files are replaced.
[ -x "$SERVICE" ] && bash "$SERVICE" stop
mv -f "$LABELS/.esmenulabels.py.new" "$LABELS/esmenulabels.py"
for f in $FILES; do
    mv -f "$DIR/.$f.new" "$DIR/$f"
done
chmod +x "$DIR/batocera-shutdown" "$DIR/bootos"
mv -f "$DIR/bootos" "$SERVICE"

echo "Looking for the other OS..."
if ! python3 -B "$DIR/bootos.py" detect; then
    fail "No other OS was found among this machine's boot entries, so the menu entry was not set up.\n\nInstall the other OS first, then install $APPNAME again."
fi
name=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["name"])' "$DIR/detected.json")

batocera-services enable bootos
bash "$SERVICE" start --no-restart

echo
echo "$APPNAME installed: the Quit menu will show BOOT TO ${name^^}."
dialog --title "$APPNAME" --msgbox "Done. Restart EmulationStation (Main menu > Quit > Restart EmulationStation) or reboot to see BOOT TO ${name^^} in the Quit menu.\n\nIt restarts the machine into $name once; the next start is Batocera again." 11 70
