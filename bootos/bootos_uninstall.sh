#!/bin/bash
# Uninstall Boot to Other OS: ES's SUSPEND SYSTEM entry suspends again at once, and reads
# SUSPEND SYSTEM again from ES's next start.

DIR=/userdata/system/add-ons/bootos
SERVICE=/userdata/system/services/bootos

if [ -f "$SERVICE" ]; then
    bash "$SERVICE" stop
    batocera-services disable bootos >/dev/null 2>&1
    rm -f "$SERVICE"
fi

rm -rf "$DIR"
rm -f /userdata/system/logs/bootos.log
# The shared menu text helper goes too once no add-on uses it.
LABELS=/userdata/system/add-ons/esmenulabels
if [ -d "$LABELS" ] && [ -z "$(ls -A "$LABELS/labels.d" 2>/dev/null)" ]; then
    python3 -B "$LABELS/esmenulabels.py" remove >/dev/null 2>&1
    rm -rf "$LABELS"
fi

echo "Boot to Other OS removed. Restart EmulationStation or reboot to see SUSPEND SYSTEM again."
