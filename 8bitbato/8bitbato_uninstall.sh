#!/bin/bash
# Removes 8BitBato, its service, and its F1 and Ports entries. Settings stay in /userdata/system/configs/8bitbato.
curl -fsSL "https://raw.githubusercontent.com/rmach89/8BitBato/main/uninstall.sh" | bash
exit "${PIPESTATUS[1]}"
