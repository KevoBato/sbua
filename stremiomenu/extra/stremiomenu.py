#!/usr/bin/env python3
"""Menu text, menu icon and ES restart for the Stremio menu add-on (stremiomenu).

  stremiomenu.py labels       ES's Kodi entries read STREMIO in the current language, and the
                              theme's Kodi menu icon shows Stremio's
  stremiomenu.py restart-es   restart ES if it started before the labels were in place
  stremiomenu.py remove       ES's own menu text and the theme's icon again (from ES's next start)

The menu icon comes from the theme (<iconKodi> in its menuIcons, e.g. es-theme-carbon's
art/icons/Kodi.png). The add-on's icon (menuicon.png or .svg, the same type) is bind-mounted over
that file; the theme itself is not changed.

ES (Linux build) takes its menu text from gettext: /usr/share/locale/<lang>/LC_MESSAGES/
emulationstation2.mo. The new catalog (ES's own translation for the language, if it has one, with
the Kodi strings changed) is written to /var/run and bind-mounted over ES's file; for a language ES
has no file for (English), it is put where gettext looks. Nothing is written to the system image,
and all of it is gone at the next boot unless the service runs again.

A process reads a catalog once, the first time it translates a string, and keeps the result, a
missing file included. So ES only shows the new text if it starts after `labels`; at boot the
service starts at about the same moment as ES, hence `restart-es`.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

DOMAIN = "emulationstation2"
LOCALE_DIR = Path("/usr/share/locale")
RUN = Path("/var/run/stremiomenu")
STATE = RUN / "labels.json"
CATALOG = RUN / (DOMAIN + ".mo")
CONF = Path("/userdata/system/batocera.conf")

MAIN_ENTRY = "KODI MEDIA CENTER"
# ES's strings for the Kodi entries (es-app/src/guis/GuiMenu.cpp): the main menu entry, and
# System settings > Kodi settings.
LABELS = {
    MAIN_ENTRY: "STREMIO",
    "KODI SETTINGS": "STREMIO SETTINGS",
    "ENABLE KODI": "ENABLE STREMIO",
    "LAUNCH KODI AT BOOT": "LAUNCH STREMIO AT BOOT",
}
HEADER = b"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=2; plural=(n != 1);\n"

HERE = Path(__file__).resolve().parent
ES_SETTINGS = Path("/userdata/system/configs/emulationstation/es_settings.cfg")
THEME_DIRS = (Path("/userdata/themes"), Path("/usr/share/emulationstation/themes"))
ICON = re.compile(r"<iconKodi>\s*([^<]+?)\s*</iconKodi>")


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + message, flush=True)


def language():
    """ES's language, as emulationstation-standalone sets it (en_US when unset)."""
    try:
        for line in CONF.read_text(errors="replace").splitlines():
            if line.startswith("system.language="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    except OSError:
        pass
    return "en_US"


def candidates(lang):
    """The folders gettext tries, in order, for LC_ALL=<lang>.UTF-8."""
    base = lang.split("_")[0]
    names = [lang + ".UTF-8", lang + ".utf8", lang]
    if base != lang:
        names += [base + ".UTF-8", base + ".utf8", base]
    return [LOCALE_DIR / name / "LC_MESSAGES" / (DOMAIN + ".mo") for name in names]


def mount_points():
    points = set()
    with open("/proc/self/mountinfo") as stream:
        for line in stream:
            # Field 5 is the mount point, with spaces and such escaped as octal.
            points.add(line.split()[4].encode().decode("unicode_escape"))
    return points


def read_mo(data):
    magic = struct.unpack_from("<I", data)[0]
    order = "<" if magic == 0x950412DE else ">" if magic == 0xDE120495 else None
    if order is None:
        raise ValueError("not a gettext catalog")
    count, originals, translations = struct.unpack_from(order + "3I", data, 8)
    entries = {}
    for i in range(count):
        length, offset = struct.unpack_from(order + "2I", data, originals + i * 8)
        key = data[offset:offset + length]
        length, offset = struct.unpack_from(order + "2I", data, translations + i * 8)
        entries[key] = data[offset:offset + length]
    return entries


def write_mo(entries):
    """A catalog with no hash table: gettext then looks strings up by binary search."""
    keys = sorted(entries)
    originals = 28
    translations = originals + len(keys) * 8
    text = translations + len(keys) * 8
    tables, strings = [b"", b""], b""
    for column, values in ((0, keys), (1, [entries[k] for k in keys])):
        for value in values:
            tables[column] += struct.pack("<2I", len(value), text + len(strings))
            strings += value + b"\0"
    header = struct.pack("<7I", 0x950412DE, 0, len(keys), originals, translations, 0, text)
    return header + tables[0] + tables[1] + strings


def labels():
    remove(quiet=True)
    lang = language()
    found = [path for path in candidates(lang) if path.is_file()]
    stock = found[0] if found else None
    entries = read_mo(stock.read_bytes()) if stock else {b"": HEADER}
    for english, new in LABELS.items():
        key = english.encode()
        current = entries.get(key, b"").decode("utf-8", "replace")
        if new == LABELS[MAIN_ENTRY] or not current:
            value = new
        else:
            # Keep ES's translation, with Stremio in place of Kodi ("ACTIVER KODI" -> "ACTIVER STREMIO").
            value = current.replace("KODI", "STREMIO").replace("Kodi", "Stremio")
        entries[key] = value.encode()

    RUN.mkdir(parents=True, exist_ok=True)
    temporary = CATALOG.with_suffix(".new")
    temporary.write_bytes(write_mo(entries))
    os.replace(temporary, CATALOG)
    written_at = time.time()

    if stock:
        subprocess.run(["mount", "--bind", str(CATALOG), str(stock)], check=True)
        state = {"mode": "bind", "target": str(stock)}
    else:
        target = candidates(lang)[2]  # <lang>/LC_MESSAGES/emulationstation2.mo
        created = [str(p) for p in (target.parent.parent, target.parent) if not p.exists()]
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name("." + target.name + ".new")
        temporary.write_bytes(CATALOG.read_bytes())
        os.replace(temporary, target)
        state = {"mode": "file", "target": str(target), "created_dirs": created}
    state.update(language=lang, written_at=written_at, icons=[])
    STATE.write_text(json.dumps(state, indent=1) + "\n")
    log("Menu text set for %s (%s %s)" % (lang, state["mode"], state["target"]))
    # Recorded as each one is mounted, so remove() finds them even if a later one fails.
    for icon in theme_icons():
        source = HERE / ("menuicon" + icon.suffix.lower())
        if subprocess.run(["mount", "--bind", str(source), str(icon)]).returncode == 0:
            state["icons"].append(str(icon))
            STATE.write_text(json.dumps(state, indent=1) + "\n")
            log("Menu icon set (%s)" % icon)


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
    icons = set()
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
                icons.add(icon)
    if not icons:
        log("No Kodi menu icon of a known type in %s; menu icon left as it is" % theme.name)
    return sorted(icons)


def remove(quiet=False):
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        state = None
    if state:
        for icon in state.get("icons", []):
            while icon in mount_points():
                if subprocess.run(["umount", icon]).returncode != 0:
                    break
        target = Path(state["target"])
        if state["mode"] == "bind":
            while str(target) in mount_points():
                if subprocess.run(["umount", str(target)]).returncode != 0:
                    break
        else:
            target.unlink(missing_ok=True)
            for folder in reversed(state.get("created_dirs", [])):
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
        STATE.unlink(missing_ok=True)
        if not quiet:
            log("Menu text removed (%s)" % target)
    CATALOG.unlink(missing_ok=True)


def processes():
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                args = [a.decode("utf-8", "replace") for a in (entry / "cmdline").read_bytes().split(b"\0") if a]
            except OSError:
                continue
            if args:
                yield int(entry.name), args


def started_at(pid):
    stat = Path("/proc/%d/stat" % pid).read_text()
    ticks = int(stat.rsplit(")", 1)[1].split()[19])
    boot = next(int(line.split()[1]) for line in Path("/proc/stat").read_text().splitlines()
                if line.startswith("btime "))
    return boot + ticks / os.sysconf("SC_CLK_TCK")


def restart_es():
    try:
        written_at = json.loads(STATE.read_text())["written_at"]
    except (OSError, ValueError, KeyError):
        log("No menu text in place; ES not restarted")
        return
    running = list(processes())
    # The standard frontend only (the binary itself, not its emulationstation-standalone loop).
    es = [pid for pid, args in running if Path(args[0]).name == "emulationstation"]
    if not es:
        log("ES not started yet; it will show the new menu text")
        return
    if all(started_at(pid) >= written_at for pid in es):
        log("ES started after the menu text was in place; no restart needed")
        return
    # A game or app ES launched (Stremio at boot included): restarting ES would end it.
    if any(Path(a).name in ("batocera-launch", "emulatorlauncher") for _, args in running for a in args[:2]):
        log("A game or app is running; ES not restarted (the new text shows from ES's next start)")
        return
    for flag in ("/tmp/shutdown.please", "/tmp/reboot.please", "/tmp/restart.please", "/tmp/suspend.please"):
        if os.path.exists(flag):
            log("System action pending (%s); ES not restarted" % flag)
            return
    log("ES started before the menu text was in place; restarting ES")
    # Ends ES; emulationstation-standalone starts it again.
    subprocess.run(["batocera-es-swissknife", "--restart"])
    reapply_window_rules(es)


def reapply_window_rules(old_pids):
    """Before starting ES again, emulationstation-standalone rewrites labwc's config
    (batocera-labwc-config --reconfigure), which drops the window rules BUA adds at boot
    (bua_window_rules). Add them again once the new ES is up."""
    service = Path("/userdata/system/services/bua_window_rules")
    if not service.is_file():
        return
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        new = [pid for pid, args in processes()
               if Path(args[0]).name == "emulationstation" and pid not in old_pids]
        if new:
            time.sleep(2)
            subprocess.run(["bash", str(service), "start"])
            log("BUA window rules applied again after the ES restart")
            return
        time.sleep(0.5)
    log("ES did not come back within 120 s; BUA window rules not applied again")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    actions = {"labels": labels, "remove": remove, "restart-es": restart_es}
    if action not in actions:
        sys.exit(__doc__)
    actions[action]()
