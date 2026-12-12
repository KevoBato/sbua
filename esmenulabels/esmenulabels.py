#!/usr/bin/env python3
"""ES menu text, shared by the add-ons that rename EmulationStation menu entries
(stremiomenu, bootos).

  esmenulabels.py apply                 ES's menu text with every installed add-on's changes
  esmenulabels.py remove                ES's own menu text again (from ES's next start)
  esmenulabels.py restart-es [--since T]
                                        restart ES if it started before the text was in place
                                        (or before T, a Unix time: e.g. when an icon was mounted)

Each add-on puts its changes in LABELS_D/<add-on>.json:

  {"labels":  {"SUSPEND SYSTEM": "BOOT TO WINDOWS", ...},   ES's English string -> new text
   "replace": {"KODI": "STREMIO", "Kodi": "Stremio"},        optional
   "always":  ["KODI MEDIA CENTER"]}                         optional

For a language ES has a translation for, a label listed in "replace"'s add-on keeps ES's translation
with the "replace" pairs applied, unless it is in "always"; otherwise the new text is used as given.

ES (Linux build) takes its menu text from gettext: /usr/share/locale/<lang>/LC_MESSAGES/
emulationstation2.mo. The new catalog (ES's own translation for the language, if it has one, with
the changes) is written to /var/run and bind-mounted over ES's file; for a language ES has no file
for (English), it is put where gettext looks. Nothing is written to the system image, and all of it
is gone at the next boot unless a service applies it again.

A process reads a catalog once, the first time it translates a string, and keeps the result, a
missing file included. So ES only shows the new text if it starts after `apply`; at boot the
services start at about the same moment as ES, hence `restart-es`.
"""
import fcntl
import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

DOMAIN = "emulationstation2"
LOCALE_DIR = Path("/usr/share/locale")
LABELS_D = Path("/userdata/system/add-ons/esmenulabels/labels.d")
RUN = Path("/var/run/esmenulabels")
STATE = RUN / "state.json"
CATALOG = RUN / (DOMAIN + ".mo")
LOCK = Path("/var/run/esmenulabels.lock")
CONF = Path("/userdata/system/batocera.conf")
HEADER = b"Content-Type: text/plain; charset=UTF-8\nPlural-Forms: nplurals=2; plural=(n != 1);\n"


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + "esmenulabels: " + message, flush=True)


def locked():
    """One add-on at a time: at boot their services can run together."""
    stream = open(LOCK, "w")
    fcntl.flock(stream, fcntl.LOCK_EX)
    return stream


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


def read_state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return None


def changes():
    """Every add-on's label files, in name order (a later file wins for the same string)."""
    found = []
    for path in sorted(LABELS_D.glob("*.json")):
        try:
            found.append((path.stem, json.loads(path.read_text())))
        except (OSError, ValueError) as error:
            log("Skipped %s (%s)" % (path, error))
    return found


def catalog(lang):
    """The stock catalog's path (None for a language ES has none for) and the new catalog."""
    state = read_state()
    # A file this script put in place (a language ES has none for) is not ES's.
    own = state["target"] if state and state.get("mode") == "file" else None
    found = [path for path in candidates(lang) if path.is_file() and str(path) != own]
    stock = found[0] if found else None
    # The stock file, never the add-ons' copy: while it is bind-mounted, the path shows the copy.
    if stock and state and state.get("mode") == "bind" and state.get("target") == str(stock):
        source = RUN / "stock.mo"
    else:
        source = stock
    entries = read_mo(source.read_bytes()) if source else {b"": HEADER}
    for _, spec in changes():
        replace = spec.get("replace", {})
        always = set(spec.get("always", []))
        for english, new in spec.get("labels", {}).items():
            key = english.encode()
            current = entries.get(key, b"").decode("utf-8", "replace")
            if replace and current and english not in always:
                value = current
                for old, new_word in replace.items():
                    value = value.replace(old, new_word)
            else:
                value = new
            entries[key] = value.encode()
    return stock, write_mo(entries)


def apply():
    with locked():
        if not changes():
            log("No add-on changes the menu text")
            _remove()
            return
        lang = language()
        stock, data = catalog(lang)
        state = read_state()
        target = str(stock) if stock else str(candidates(lang)[2])
        if (state and state.get("language") == lang and state.get("target") == target
                and CATALOG.is_file() and CATALOG.read_bytes() == data
                and (state["mode"] == "file" or target in mount_points())):
            log("Menu text already in place for %s" % lang)
            return
        if stock and not (state and state.get("mode") == "bind" and state.get("target") == target):
            # Kept for later applies: the stock path shows the copy while it is mounted.
            RUN.mkdir(parents=True, exist_ok=True)
            (RUN / "stock.mo").write_bytes(stock.read_bytes())
        _remove(keep_stock=bool(stock))

        RUN.mkdir(parents=True, exist_ok=True)
        temporary = CATALOG.with_suffix(".new")
        temporary.write_bytes(data)
        os.replace(temporary, CATALOG)
        written_at = time.time()
        if stock:
            subprocess.run(["mount", "--bind", str(CATALOG), str(stock)], check=True)
            state = {"mode": "bind", "target": target}
        else:
            path = Path(target)
            created = [str(p) for p in (path.parent.parent, path.parent) if not p.exists()]
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name("." + path.name + ".new")
            temporary.write_bytes(data)
            os.replace(temporary, path)
            state = {"mode": "file", "target": target, "created_dirs": created}
        state.update(language=lang, written_at=written_at,
                     addons=[name for name, _ in changes()])
        STATE.write_text(json.dumps(state, indent=1) + "\n")
        log("Menu text set for %s (%s %s) by %s" % (lang, state["mode"], target, ", ".join(state["addons"])))


def _remove(keep_stock=False):
    state = read_state()
    if state:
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
        log("Menu text removed (%s)" % target)
    CATALOG.unlink(missing_ok=True)
    if not keep_stock:
        (RUN / "stock.mo").unlink(missing_ok=True)


def remove():
    with locked():
        _remove()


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


def es_pids():
    # The standard frontend only (the binary itself, not its emulationstation-standalone loop).
    return [pid for pid, args in processes() if Path(args[0]).name == "emulationstation"]


def restart_es(since=0.0):
    # Locked, so two add-ons starting at boot restart ES once: the second finds the new ES.
    with locked():
        state = read_state()
        needed = max(since, state["written_at"] if state else 0.0)
        if not needed:
            log("No menu text in place; ES not restarted")
            return
        es = es_pids()
        if not es:
            log("ES not started yet; it will show the new menu")
            return
        if all(started_at(pid) >= needed for pid in es):
            log("ES started after the changes were in place; no restart needed")
            return
        # A game or app ES launched: restarting ES would end it.
        if any(Path(a).name in ("batocera-launch", "emulatorlauncher") for _, args in processes() for a in args[:2]):
            log("A game or app is running; ES not restarted (the changes show from ES's next start)")
            return
        for flag in ("/tmp/shutdown.please", "/tmp/reboot.please", "/tmp/restart.please", "/tmp/suspend.please"):
            if os.path.exists(flag):
                log("System action pending (%s); ES not restarted" % flag)
                return
        log("ES started before the changes were in place; restarting ES")
        # Ends ES; emulationstation-standalone starts it again.
        subprocess.run(["batocera-es-swissknife", "--restart"])
        if wait_for_new_es(es):
            reapply_window_rules()


def wait_for_new_es(old_pids):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if [pid for pid in es_pids() if pid not in old_pids]:
            return True
        time.sleep(0.5)
    log("ES did not come back within 120 s")
    return False


def reapply_window_rules():
    """Before starting ES again, emulationstation-standalone rewrites labwc's config
    (batocera-labwc-config --reconfigure), which drops the window rules BUA adds at boot
    (bua_window_rules). Add them again once the new ES is up."""
    service = Path("/userdata/system/services/bua_window_rules")
    if service.is_file():
        time.sleep(2)
        subprocess.run(["bash", str(service), "start"])
        log("BUA window rules applied again after the ES restart")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    if action == "apply":
        apply()
    elif action == "remove":
        remove()
    elif action == "restart-es":
        since = float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[2] == "--since" else 0.0
        restart_es(since)
    else:
        sys.exit(__doc__)
