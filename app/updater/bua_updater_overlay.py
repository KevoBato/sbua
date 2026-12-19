"""SBUA's Updater: the Updater screen and what it checks.

Runs from SBUA's main branch, like bua_installerx86.py itself: at start
the installer (load_updater_package) downloads the files app/updater/
files.json lists into a temporary folder, UPDATER_DIR, and runs this file
in the installer's namespace. It replaces UpdaterScreen and registers two
install hooks.

How updates are found:

- CI writes app/updates.json (.github/updater/build_updates.py). For every
  add-on: "script", a fingerprint of its SBUA installer and the repo files
  it uses, and "sources", an id for each place it downloads from
  (app/updater/sources.json), each with "since": when that id appeared.
- When an install (or update) succeeds, the add-on's fingerprint and
  source ids are saved in sbua_updater.json (not BUA's bua_packages.json,
  which BUA's own Updater keeps in its own format on boxes with both).
- A scan downloads updates.json and compares. Anything different is an
  update, unless the add-on was installed after it appeared (then the
  install already had it, and what it installed is saved instead). Add-ons
  installed before this Updater have nothing saved; the same rule decides
  for them.
- Flatpak add-ons are checked on the box (flatpak remote-ls --updates).
- Updating runs the add-on's installer again, or flatpak update when only
  the Flatpak changed.
"""

import shlex
import subprocess
import threading
import time
from datetime import datetime, timezone


# ------------------------------
# Saved installs (sbua_updater.json)
# ------------------------------
#
# {"_schema": 2, "packages": {"Firefox": {
#     "script": "...", "sources": {"github ...": "<id>"},
#     "installed_at": "YYYY-MM-DD HH:MM:SS", "updated_at": "..."}}}
#
# Times are the box's local time, like bua_history.json, which SBUA shares
# with BUA.

PACKAGE_STATE_FILE = os.environ.get(
    "BUA_PACKAGE_STATE_FILE", "/userdata/system/add-ons/sbua_updater.json")
PACKAGE_STATE_SCHEMA = 2
_STATE_LOCK = threading.Lock()


def load_package_state() -> Dict:
    try:
        with open(PACKAGE_STATE_FILE, encoding="utf-8") as fh:
            state = json.load(fh)
        if isinstance(state, dict) and isinstance(state.get("packages"), dict):
            return state
    except (OSError, ValueError):
        pass
    return {"_schema": PACKAGE_STATE_SCHEMA, "packages": {}}


def save_package_state(state: Dict):
    state["_schema"] = PACKAGE_STATE_SCHEMA
    try:
        os.makedirs(os.path.dirname(PACKAGE_STATE_FILE), exist_ok=True)
        tmp = PACKAGE_STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, sort_keys=True)
        os.replace(tmp, PACKAGE_STATE_FILE)
    except OSError as exc:
        print(f"[BUA] Could not save {PACKAGE_STATE_FILE}: {exc}")


def get_package_state(app_name: str) -> Dict:
    return dict(load_package_state()["packages"].get(app_name) or {})


def set_package_state(app_name: str, record: Dict):
    with _STATE_LOCK:
        state = load_package_state()
        state["packages"][app_name] = record
        save_package_state(state)


def remove_package_state(app_name: str):
    with _STATE_LOCK:
        state = load_package_state()
        if state["packages"].pop(app_name, None) is not None:
            save_package_state(state)


# ------------------------------
# updates.json
# ------------------------------

UPDATES_URL = f"{BUA_BASE_URL}/app/updates.json"
_UPDATES: Dict | None = None   # app -> entry, from the last download


def refresh_update_data(timeout: float = 15) -> str | None:
    """Download app/updates.json into memory. None when it arrived, else
    why not. Nothing older is used when it can't be downloaded."""
    global _UPDATES
    try:
        data = json.loads(updater_read_url(UPDATES_URL, 8 * 1024 * 1024, timeout).decode("utf-8"))
        if not (isinstance(data, dict) and data.get("schema") == 2 and isinstance(data.get("apps"), dict)):
            raise ValueError("updates.json is not an updates list")
    except Exception as exc:
        print(f"[BUA] updates.json not downloaded: {exc}")
        _UPDATES = None
        return str(exc) or exc.__class__.__name__
    _UPDATES = data["apps"]
    return None


def _utc_seconds(stamp) -> float | None:
    """"2026-12-19T12:14:02Z" -> epoch seconds."""
    try:
        return datetime.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _local_seconds(stamp) -> float | None:
    """A bua_history.json / bua_packages.json time (local) -> epoch seconds."""
    try:
        return time.mktime(datetime.strptime(str(stamp), "%Y-%m-%d %H:%M:%S").timetuple())
    except (TypeError, ValueError, OverflowError):
        return None


def _install_time(app_name: str, record: Dict) -> float | None:
    """When the add-on was last installed or updated, as far as SBUA knows."""
    times = [_local_seconds(s) for s in
             (get_last_install_date(app_name), record.get("updated_at"), record.get("installed_at"))]
    times = [t for t in times if t]
    return max(times) if times else None


# raw.githubusercontent.com caches scripts for about 5 minutes, and
# updates.json can trail a new release by an hour: an install this long
# after something appeared certainly had it.
_SETTLE = 10 * 60


def _flatpak_updates() -> set:
    """Flatpak app ids with an update waiting, system and user."""
    found = set()
    for scope in ("--system", "--user"):
        try:
            out = subprocess.run(["flatpak", "remote-ls", "--updates", scope, "--columns=application"],
                                 capture_output=True, text=True, timeout=90).stdout
        except Exception:
            continue
        found.update(line.strip() for line in out.splitlines() if line.strip())
    return found


def check_app(app_name: str, flatpak_updates: set) -> Dict:
    """What's new for one installed add-on:
    {"tracked": bool, "script": bool, "releases": [labels], "flatpaks": [ids],
     "keeps_settings": bool}. Saves the current fingerprint and ids when the
    install already has them."""
    entry = (_UPDATES or {}).get(app_name)
    if not entry:
        return {"tracked": False}
    record = get_package_state(app_name)
    installed = _install_time(app_name, record)

    def is_new(saved, current, since) -> bool:
        if saved == current:
            return False
        since = _utc_seconds(since)
        if installed is not None and since is not None and installed > since + _SETTLE:
            return False   # installed after it appeared
        # Different from what was saved: new. Nothing saved (installed
        # before this Updater) and no install time to go by: take what's
        # there now as what's installed.
        return saved is not None or (installed is not None and since is not None)

    result = {"tracked": True, "script": False, "releases": [], "flatpaks": [],
              "keeps_settings": entry.get("keeps_settings", True)}
    if entry.get("script"):
        result["script"] = is_new(record.get("script"), entry["script"], entry.get("script_since"))
    saved_sources = record.get("sources") or {}
    for spec, source in (entry.get("sources") or {}).items():
        if is_new(saved_sources.get(spec), source.get("id"), source.get("since")):
            result["releases"].append(source.get("label") or "")
    result["flatpaks"] = [i for i in entry.get("flatpaks") or [] if i in flatpak_updates]

    if not (result["script"] or result["releases"]):
        # Up to date: save what's current, so the next check is exact.
        current = _current_record(app_name, record)
        if current != record:
            set_package_state(app_name, current)
    return result


def _current_record(app_name: str, record: Dict) -> Dict:
    """record with this add-on's fingerprint and source ids from updates.json."""
    entry = (_UPDATES or {}).get(app_name) or {}
    record = dict(record)
    if entry.get("script"):
        record["script"] = entry["script"]
    record["sources"] = {spec: s.get("id") for spec, s in (entry.get("sources") or {}).items()}
    return record


def record_install(app_name: str):
    """After a successful install or update: save what it installed."""
    if _UPDATES is None:
        refresh_update_data(timeout=10)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    record = get_package_state(app_name)
    record.setdefault("installed_at", now)
    record["updated_at"] = now
    if _UPDATES is not None:
        record = _current_record(app_name, record)
    set_package_state(app_name, record)


def update_command(app_name: str, found: Dict) -> str | None:
    """flatpak update when only the Flatpak changed, else the installer."""
    if found.get("flatpaks") and not (found.get("script") or found.get("releases")):
        return "flatpak update -y --noninteractive " + " ".join(shlex.quote(i) for i in found["flatpaks"])
    return APPS.get(app_name)


def describe(found: Dict) -> Tuple[str, bool, str]:
    """(status, needs update, detail) for the results list."""
    if not found.get("tracked"):
        return tr("updater_not_tracked", "Not tracked by the Updater"), False, ""
    reasons = []
    if found["script"]:
        reasons.append(tr("updater_script_updated", "Add-on script updated"))
    labels = [l for l in found["releases"] if l]
    if found["releases"]:
        reasons.append(tr("updater_new_release", "New release {version}", version=", ".join(labels))
                       if labels else tr("updater_new_download", "New download"))
    if found["flatpaks"]:
        reasons.append(tr("updater_flatpak_update", "Flatpak update"))
    if not reasons:
        return tr("updater_up_to_date", "Up to date"), False, ""
    detail = ""
    if (found["script"] or found["releases"]) and not found.get("keeps_settings", True):
        detail = tr("updater_may_reset", "reinstalling may reset its settings")
    return " | ".join(reasons), True, detail


# ------------------------------
# The Updater screen
# ------------------------------

ADDONS_ROOT = "/userdata/system/add-ons"


def _has_files(path: str) -> bool:
    for _root, _dirs, files in os.walk(path):
        if files:
            return True
    return False


GITHUB_CACHE: Dict[str, tuple] = {}


class UpdaterScreen(BaseScreen):
    """Checks every installed add-on as soon as it opens, then lists them,
    updates first. A = tick, X = tick all, Start = update the ticked ones,
    Y = uninstall."""

    def __init__(self):
        self.items: List[Tuple[str, str, bool, str]] = []   # app, status, needs, detail
        self.found: Dict[str, Dict] = {}
        self.selected: Dict[str, bool] = {}
        self.idx = 0
        self.loading = True
        self.error: str | None = None
        self.progress = tr("updater_checking", "Checking for updates...")
        self.pending_uninstall = None
        self.pending_queue = None
        self.needs_rescan = False
        self._start_scan()

    def _installed_apps(self) -> List[str]:
        """Installed by SBUA's history, a folder named after the add-on, or
        its folder from updates.json (spelunkr for SPELUNKR) holding files."""
        names = {k for k in APPS if is_installed(k)} | set(scan_installed_addons_directory())
        for app, entry in (_UPDATES or {}).items():
            folder = entry.get("folder")
            if app in APPS and folder and _has_files(os.path.join(ADDONS_ROOT, folder)):
                names.add(app)
        return sorted((n for n in names if n in APPS), key=str.lower)

    def _start_scan(self):
        self.loading, self.error, self.items, self.selected, self.idx = True, None, [], {}, 0
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        try:
            error = refresh_update_data()
            if error:
                raise RuntimeError(tr(
                    "updater_cannot_check",
                    "Can't check for updates right now ({error}). Check the internet connection and try again.",
                    error=error[:160]))
            apps = self._installed_apps()
            flatpaks = set()
            if any((_UPDATES.get(a) or {}).get("flatpaks") for a in apps):
                self.progress = tr("updater_checking_flatpak", "Checking Flatpak apps...")
                flatpaks = _flatpak_updates()
            items, found = [], {}
            for app in apps:
                try:
                    found[app] = check_app(app, flatpaks)
                except Exception as exc:
                    print(f"[BUA] {app}: check failed: {exc}")
                    found[app] = {"tracked": False}
                items.append((app, *describe(found[app])))
            items.sort(key=lambda i: (not i[2], i[0].lower()))
            self.found = found
            # Ticked: every update, except reinstalls that may reset settings
            self.selected = {app: True for app, _s, needs, detail in items if needs and not detail}
            self.items = items
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.loading = False

    # ---------------- actions

    def _toggle_current(self):
        if not self.loading and self.items and self.items[self.idx][2]:
            app = self.items[self.idx][0]
            self.selected[app] = not self.selected.get(app, False)

    def _toggle_all(self):
        updates = [i[0] for i in self.items if i[2]]
        if self.loading or not updates:
            return
        value = not all(self.selected.get(a) for a in updates)
        self.selected = {a: value for a in updates}

    def queue_updates(self):
        if self.loading:
            return
        chosen = [i[0] for i in self.items if i[2] and self.selected.get(i[0])]
        if not chosen:
            push_screen(InfoDialog(t("updater"), [t("nothing_selected_update")]))
            return
        queued = [(app, cmd) for app in chosen for cmd in [update_command(app, self.found[app])] if cmd]
        resets = [app for app in chosen
                  if not self.found[app].get("keeps_settings", True)
                  and (self.found[app]["script"] or self.found[app]["releases"])]
        if resets:
            names = ", ".join(resets[:6]) + (f" (+{len(resets) - 6})" if len(resets) > 6 else "")

            def on_confirm():
                self.pending_queue = queued

            push_screen(ConfirmDialog(t("updater"), [
                tr("updater_reinstall_resets",
                   "Reinstalling these may delete their add-on folder, so their settings may be reset:"),
                names], on_confirm, lambda: None))
            return
        self._enqueue(queued)

    def _enqueue(self, queued):
        for item in queued:
            if item not in INSTALL_QUEUE:
                INSTALL_QUEUE.append(item)
        pop_screen()
        push_screen(QueueScreen())

    def uninstall_app(self, ignore_warnings: bool = False):
        """Ask, then uninstall the highlighted add-on. With ignore_warnings
        the uninstaller gets --ignore-warning and doesn't ask."""
        if self.loading or not self.items:
            return
        app = self.items[self.idx][0]
        uninstall_cmd = UNINSTALL.get(app)
        if not uninstall_cmd:
            push_screen(InfoDialog(t("uninstall"), [t("uninstall_error")]))
            return
        if ignore_warnings and uninstall_cmd.rstrip().endswith("| bash"):
            uninstall_cmd = f"{uninstall_cmd} -s -- --ignore-warning"
        message = [tr("uninstall_confirm", "Uninstall {app}?", app=app)]
        if ignore_warnings:
            message.append(tr("uninstall_confirm_skip_warnings", "Its warnings will be skipped."))

        def on_confirm():
            # ConfirmDialog closes itself after this; update() opens the
            # uninstall on the next frame.
            self.pending_uninstall = (app, uninstall_cmd)

        push_screen(ConfirmDialog(f"{t('uninstall')}: {app}", message, on_confirm, lambda: None))

    # ---------------- input

    def _move(self, step):
        if not self.loading and self.items:
            self.idx = max(0, min(self.idx + step, len(self.items) - 1))

    def handle(self, events):
        analog_v, _analog_h = process_analog_navigation(events)
        if analog_v:
            self._move(analog_v)
        for e in events:
            if e.type == pygame.QUIT:
                clean_exit(0)
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    pop_screen(); return
                if e.key == pygame.K_DOWN:
                    self._move(1)
                if e.key == pygame.K_UP:
                    self._move(-1)
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    self._toggle_current()
                if e.key == pygame.K_x:
                    self._toggle_all()
                if e.key == pygame.K_SPACE:
                    self.queue_updates()
            if e.type == pygame.JOYHATMOTION:
                _x, y = e.value
                if y == -1:
                    self._move(1)
                elif y == 1:
                    self._move(-1)
            if e.type == pygame.JOYBUTTONDOWN:
                if e.button in (BTN_B, BTN_BACK):
                    pop_screen(); return
                if e.button == BTN_A:
                    self._toggle_current()
                if e.button == BTN_X:
                    self._toggle_all()
                if e.button == BTN_START:
                    self.queue_updates()
                if e.button == BTN_Y:
                    self.uninstall_app()
                if e.button in (BTN_LB, BTN_RB):  # LB+RB: uninstall without its warnings
                    other = BTN_RB if e.button == BTN_LB else BTN_LB
                    try:
                        held = pygame.joystick.Joystick(e.joy).get_button(other)
                    except Exception:
                        held = False
                    if held:
                        self.uninstall_app(ignore_warnings=True)

    def update(self):
        if self.pending_queue:
            queued, self.pending_queue = self.pending_queue, None
            self._enqueue(queued)
            return
        if self.pending_uninstall:
            app, cmd = self.pending_uninstall
            self.pending_uninstall = None
            self.needs_rescan = True
            push_screen(RunListScreen([(f"{app} (Uninstall)", cmd)], title=f"{t('uninstall')}: {app}"))
            return
        if self.needs_rescan and not self.loading:   # back from an uninstall
            self.needs_rescan = False
            self._start_scan()

    # ---------------- drawing

    def draw(self):
        draw_background(screen)
        f = UI_FONTS
        margin = S(48)
        updates = sum(1 for i in self.items if i[2])
        selected = sum(1 for i in self.items if i[2] and self.selected.get(i[0]))
        subtitle = "" if self.loading or self.error else tr(
            "updater_results_summary", "{updates} update(s) available, {selected} selected",
            updates=updates, selected=selected)
        top = draw_screen_header(t("updater_title"), subtitle)

        hints = []
        if not self.loading and self.items:
            if updates:
                hints.append(f"A={t('hint_toggle')}")
                all_on = selected == updates
                hints.append("X=" + (tr("hint_deselect_all", "Deselect All") if all_on
                                     else tr("hint_select_all", "Select All")))
                hints.append("Start=" + tr("hint_update_selected", "Update Selected"))
            hints.append(f"Y={t('hint_uninstall')}")
            hints.append(f"LB+RB={t('hint_uninstall_ignore')}")
        hints.append(f"B={t('hint_return')}")
        draw_footer(screen, " | ".join(hints))

        if self.loading:
            draw_spinner(screen, (margin + S(14), top + S(14)), S(14), ACCENT)
            draw_text(screen, self.progress, f["body"], MUTED,
                      (margin + S(40), top + S(14) - f["body"].get_height() // 2))
            return
        if self.error:
            draw_text(screen, f"{t('error')}: {self.error}", f["body"], (232, 92, 92), (margin, top))
            return
        if not self.items:
            draw_text(screen, t("no_installed"), f["body"], MUTED, (margin, top))
            return
        pitch, row_h = S(70), S(60)
        first, rows = list_window(len(self.items), self.idx, top, pitch)
        for i in range(first, min(len(self.items), first + rows)):
            app, status, needs, detail = self.items[i]
            rect = pygame.Rect(margin, top + (i - first) * pitch, W - 2 * margin, row_h)
            draw_app_row(rect, app, i == self.idx, checked=needs and self.selected.get(app, False),
                         subtitle=status + (f" - {detail}" if detail else ""),
                         subtitle_color=ACCENT if needs else MUTED)


# ------------------------------
# Translations
# ------------------------------

_UPDATER_TRANSLATIONS = {}


def _updater_translation(key: str):
    for lang in (CURRENT_LANGUAGE, "en"):
        if lang not in _UPDATER_TRANSLATIONS:
            try:
                with open(f"{UPDATER_DIR}/translation/{lang}.json", encoding="utf-8") as fh:
                    _UPDATER_TRANSLATIONS[lang] = json.load(fh)
            except Exception:
                _UPDATER_TRANSLATIONS[lang] = {}
        value = _UPDATER_TRANSLATIONS[lang].get(key)
        if value:
            return value
    return None


def tr(key: str, default: str, **fields) -> str:
    """Updater text: its own translation, then the installer's, then the
    English default, with {placeholders} filled from fields."""
    value = _updater_translation(key)
    if not value:
        value = t(key)
        if not value or value == key:
            value = default
    try:
        return value.format(**fields) if fields else value
    except Exception:
        return default.format(**fields)


# ------------------------------
# Install hooks
# ------------------------------

def _hook_job_finished(job_name: str, success: bool):
    """Forget uninstalled add-ons; save what a successful install installed."""
    if not success:
        return
    if job_name.endswith(" (Uninstall)"):
        remove_package_state(job_name[:-len(" (Uninstall)")])
    elif job_name in APPS:
        record_install(job_name)


BUA_HOOKS["job_finished"].append(_hook_job_finished)
