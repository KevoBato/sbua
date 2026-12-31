#!/usr/bin/env python3
"""Menu icon for the Stremio menu add-on (stremiomenu). Its menu text (STREMIO in place of KODI)
is in menulabels.json, applied by the shared esmenulabels.py.

  stremiomenu.py icons    the theme's Kodi menu icon shows Stremio's; prints the Unix time the
                          icon went in place (ES started before then shows the old icon)
  stremiomenu.py remove   the theme's own icon again (from ES's next start)

The menu icon comes from the theme (<iconKodi> in its menuIcons, e.g. es-theme-carbon's
art/icons/Kodi.png). The add-on's icon (menuicon.png or .svg, the same type) is bind-mounted over
that file; the theme itself is not changed, and the mount is gone at the next boot unless the
service runs again.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RUN = Path("/var/run/stremiomenu")
STATE = RUN / "icons.json"
HERE = Path(__file__).resolve().parent
ES_SETTINGS = Path("/userdata/system/configs/emulationstation/es_settings.cfg")
THEME_DIRS = (Path("/userdata/themes"), Path("/usr/share/emulationstation/themes"))
ICON = re.compile(r"<iconKodi>\s*([^<]+?)\s*</iconKodi>")


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + message, file=sys.stderr, flush=True)


def mount_points():
    points = set()
    with open("/proc/self/mountinfo") as stream:
        for line in stream:
            # Field 5 is the mount point, with spaces and such escaped as octal.
            points.add(line.split()[4].encode().decode("unicode_escape"))
    return points


def read_state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return None


def icons():
    wanted = theme_icons()
    state = read_state()
    if state and sorted(state["icons"]) == [str(i) for i in wanted] \
            and all(i in mount_points() for i in state["icons"]):
        log("Menu icon already in place")
        print(state["mounted_at"])
        return
    remove()
    RUN.mkdir(parents=True, exist_ok=True)
    state = {"icons": [], "mounted_at": time.time()}
    # Recorded as each one is mounted, so remove() finds them even if a later one fails.
    for icon in wanted:
        source = HERE / ("menuicon" + icon.suffix.lower())
        if subprocess.run(["mount", "--bind", str(source), str(icon)]).returncode == 0:
            state["icons"].append(str(icon))
            STATE.write_text(json.dumps(state, indent=1) + "\n")
            log("Menu icon set (%s)" % icon)
    print(state["mounted_at"] if state["icons"] else 0)


def theme_folder():
    """The theme ES uses (es_settings.cfg's ThemeSet; Batocera's default when unset)."""
    name = "es-theme-carbon"
    try:
        found = re.search(r'<string name="ThemeSet" value="([^"]+)"', ES_SETTINGS.read_text(errors="replace"))
        if found:
            name = found.group(1)
    except OSError:
        pass
    for root in THEME_DIRS:
        if (root / name).is_dir():
            return root / name
    return None


def theme_icons():
    """The theme's Kodi menu icons that the add-on has an icon of the same type for."""
    theme = theme_folder()
    if theme is None:
        log("Theme folder not found; menu icon left as it is")
        return []
    found = set()
    for xml in theme.rglob("*.xml"):
        try:
            text = xml.read_text(errors="replace")
        except OSError:
            continue
        for value in ICON.findall(text):
            # Theme variables (${...}) and ES's built-in resources (:/) are not files to cover.
            if "$" in value or value.startswith(":"):
                continue
            icon = Path(value) if value.startswith("/") else (xml.parent / value)
            icon = Path(os.path.realpath(icon))
            if icon.is_file() and (HERE / ("menuicon" + icon.suffix.lower())).is_file():
                found.add(icon)
    if not found:
        log("No Kodi menu icon of a known type in %s; menu icon left as it is" % theme.name)
    return sorted(found)


def remove():
    state = read_state()
    if state:
        for icon in state.get("icons", []):
            while icon in mount_points():
                if subprocess.run(["umount", icon]).returncode != 0:
                    break
        log("Menu icon removed")
    STATE.unlink(missing_ok=True)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    actions = {"icons": icons, "remove": remove}
    if action not in actions:
        sys.exit(__doc__)
    actions[action]()
