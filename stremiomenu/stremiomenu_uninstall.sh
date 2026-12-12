#!/bin/bash
# Uninstall the Stremio menu entry: ES's KODI MEDIA CENTER entry opens Kodi again at once, and reads
# KODI MEDIA CENTER again from ES's next start. Stremio itself is kept (it has its own uninstaller).

DIR=/userdata/system/add-ons/stremiomenu
SERVICE=/userdata/system/services/stremiomenu

if [ -f "$SERVICE" ]; then
    bash "$SERVICE" stop
    batocera-services disable stremiomenu >/dev/null 2>&1
    rm -f "$SERVICE"
fi

# Kodi's on/off setting from before the install. Empty: it was not set, and the entry stays on.
if [ -f "$DIR/kodi-enabled-before" ]; then
    before=$(cat "$DIR/kodi-enabled-before")
    [ -n "$before" ] && batocera-settings-set kodi.enabled "$before"
fi

rm -rf "$DIR"
# The shared menu text helper goes too once no add-on uses it.
LABELS=/userdata/system/add-ons/esmenulabels
if [ -d "$LABELS" ] && [ -z "$(ls -A "$LABELS/labels.d" 2>/dev/null)" ]; then
    python3 -B "$LABELS/esmenulabels.py" remove >/dev/null 2>&1
    rm -rf "$LABELS"
fi
rm -f /userdata/system/logs/stremiomenu.log

echo "Stremio menu entry removed. Restart EmulationStation or reboot to see KODI MEDIA CENTER again."
echo "Stremio itself is still installed."
