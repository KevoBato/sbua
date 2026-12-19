"""The Updater's check: an add-on is offered an update when its script
fingerprint or a source id differs from what its install saved, unless it
was installed after that appeared. Loaded through BUA's own loader from
this checkout; bua_packages.json and the install times are stand-ins."""
import json
import os
import tempfile
import time

work = tempfile.mkdtemp(prefix="sbua-check-")
os.environ["BUA_PACKAGE_STATE_FILE"] = os.path.join(work, "bua_packages.json")

from bua_test_env import g, APPS, check, finish, load_updater  # noqa: E402

load_updater()
updates = g["_UPDATES"]
check("updates.json has every add-on in the app list", set(APPS) <= set(updates),
      str(sorted(set(APPS) - set(updates)))[:200])

# A made-up add-on, so the checks don't depend on today's releases
APP = "Test Add-on"
SRC = "github someone/thing"
NOW = time.time()


def iso(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def local(seconds):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))


installed_at = {"value": None}
g["get_last_install_date"] = lambda name: installed_at["value"]
g["APPS"][APP] = "curl -L https://example.invalid/test.sh | bash"


def setup(saved=None, installed=None, script_since=NOW - 86400, source_since=NOW - 86400,
          flatpaks=None, keeps=True):
    updates[APP] = {"script": "new-script", "script_since": iso(script_since), "keeps_settings": keeps,
                    "sources": {SRC: {"id": "new-id", "label": "v2", "since": iso(source_since)}}}
    if flatpaks:
        updates[APP]["flatpaks"] = flatpaks
    installed_at["value"] = local(installed) if installed else None
    state = {"_schema": 2, "packages": {APP: saved} if saved is not None else {}}
    json.dump(state, open(os.environ["BUA_PACKAGE_STATE_FILE"], "w"))


def run(flatpak_updates=()):
    found = g["check_app"](APP, set(flatpak_updates))
    return found, g["describe"](found)


old = {"script": "old-script", "sources": {SRC: "old-id"}}
current = {"script": "new-script", "sources": {SRC: "new-id"}}

setup(current, installed=NOW - 3 * 86400)
found, (status, needs, _d) = run()
check("saved = current: up to date", not needs and not found["script"] and not found["releases"], status)

setup({"script": "old-script", "sources": {SRC: "new-id"}}, installed=NOW - 3 * 86400)
found, (status, needs, _d) = run()
check("script changed after the install: offered", needs and found["script"] and not found["releases"], status)

setup({"script": "new-script", "sources": {SRC: "old-id"}}, installed=NOW - 3 * 86400)
found, (status, needs, _d) = run()
check("new release after the install: offered with its label",
      needs and found["releases"] == ["v2"] and "v2" in status, status)

setup(old, installed=NOW - 3600, script_since=NOW - 86400, source_since=NOW - 86400)
found, (status, needs, _d) = run()
check("installed after both appeared: not offered", not needs, status)
check("... and what it has is saved", g["get_package_state"](APP).get("sources") == {SRC: "new-id"}
      and g["get_package_state"](APP).get("script") == "new-script")

setup(old, installed=NOW - 86400 + 60, source_since=NOW - 86400)
found, _ = run()
check("installed within minutes of a release: still offered (cached download)", found["releases"] == ["v2"])

setup(None, installed=None)
found, (status, needs, _d) = run()
check("nothing saved, no install time: not offered", not needs, status)
check("... and current values are saved", g["get_package_state"](APP).get("script") == "new-script")

setup(None, installed=NOW - 3 * 86400)
found, (status, needs, _d) = run()
check("installed before this Updater, release since: offered", needs and found["releases"] and found["script"])
check("... and nothing saved yet", g["get_package_state"](APP) == {})

setup(dict(current, installed_at="2020-01-01 00:00:00"), installed=NOW - 3 * 86400,
      flatpaks=["org.example.App"])
found, (status, needs, _d) = run({"org.example.App"})
cmd = g["update_command"](APP, found)
check("only the Flatpak changed: offered, updated with flatpak update",
      needs and cmd == "flatpak update -y --noninteractive org.example.App", cmd)

setup(dict(old), installed=NOW - 3 * 86400, flatpaks=["org.example.App"])
found, _ = run({"org.example.App"})
check("script and Flatpak changed: the installer runs", g["update_command"](APP, found) == g["APPS"][APP])

setup(old, installed=NOW - 3 * 86400, keeps=False)
found, (status, needs, detail) = run()
check("may reset settings: offered with a warning", needs and detail, detail)

updates.pop(APP)
found, (status, needs, _d) = run()
check("not in updates.json: not tracked, not offered", not found["tracked"] and not needs)

# Install hooks
setup({"installed_at": "2020-01-01 00:00:00", "app_version": "1.0"}, installed=NOW - 3 * 86400)
g["_hook_job_finished"](APP, True)
saved = g["get_package_state"](APP)
check("a successful install saves the fingerprint and source ids",
      saved.get("script") == "new-script" and saved.get("sources") == {SRC: "new-id"}, str(saved))
check("... keeps installed_at, drops the old Updater's fields",
      saved.get("installed_at") == "2020-01-01 00:00:00" and "app_version" not in saved and saved.get("updated_at"))
g["_hook_job_finished"](APP + " (Uninstall)", False)
check("a failed uninstall keeps it", g["get_package_state"](APP) != {})
g["_hook_job_finished"](APP + " (Uninstall)", True)
check("an uninstall forgets it", g["get_package_state"](APP) == {})

# Old bua_packages.json (schema 1) loads
json.dump({"_schema": 1, "packages": {"Firefox": {"package_revision": "x"}}},
          open(os.environ["BUA_PACKAGE_STATE_FILE"], "w"))
check("an old bua_packages.json loads", g["get_package_state"]("Firefox") == {"package_revision": "x"})

# The screen: scans on open, lists updates first, ticks
setup(dict(old), installed=NOW - 3 * 86400)
g["is_installed"] = lambda name: name in ("Firefox", APP)
g["scan_installed_addons_directory"] = lambda: {}
screen = g["UpdaterScreen"]()
for _ in range(100):
    if not screen.loading:
        break
    time.sleep(0.1)
# The scan downloads updates.json again, so the made-up add-on isn't in
# it: it's listed as not tracked, after Firefox, whose nightly is newer
# than the stand-in install time.
check("the screen scans the installed add-ons, updates first", not screen.loading and not screen.error
      and [i[0] for i in screen.items] == ["Firefox", APP] and screen.items[0][2] and not screen.items[1][2],
      f"{screen.error} {screen.items}")
check("updates start ticked", screen.selected == {"Firefox": True}, str(screen.selected))
try:
    screen._toggle_all()
    screen._toggle_all()
    screen.handle([])
    check("the screen handles input", screen.selected == {"Firefox": True})
except Exception as exc:
    check("the screen handles input", False, repr(exc))

import shutil  # noqa: E402
shutil.rmtree(work, ignore_errors=True)
finish()
