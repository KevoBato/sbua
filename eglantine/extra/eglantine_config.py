#!/usr/bin/env python3
"""Writes the Switch 2 emulators' qt-config.ini (Eglantine, Lichii or Orchid,
the same code for all three) from what Batocera resolved for the game:

- the eglantine_* options chosen in EmulationStation for the game or the
  system (es_features_switch2.cfg)
- the controllers ES gives the players (on unless eglantine_auto_controllers
  is set to 0), mapped like Batocera's own emulators map them
- the folders: saves in /userdata/saves/switch2, as other systems' are

The Switch 2 generators (Batocera 43 and earlier) and batocera-launch
emulators (44 and later) call configure() before the game starts.

A setting left on its default in ES gets back the emulator's own value, the
one set in its window, so ES choices for one game don't leak into the next.
If that value is changed in the emulator's window in the meantime, the new
value is kept. Each emulator has its own config and remembered values.

As a script, for the emulator's window opened from outside ES (F1 >
Applications): eglantine_config.py <eglantine|lichii|orchid>
puts back the emulator's own settings and sets the folders.
"""
import json
import os
import sys

EMULATORS = ("eglantine", "lichii", "orchid")
QT_CONFIG = "/userdata/system/.config/{}/qt-config.ini"
STATE_FILE = "/userdata/system/add-ons/eglantine/settings-state-{}.json"
SAVES = "/userdata/saves/switch2"
PLAYERS = 8
# Games: a dump folder named <Game>.sw2, or a .nup (NX Package: base, updates
# and DLC in one file) or .nx (NX archive) file. Eglantine has no .nx loader
# (Lichii and Orchid do), so an .nx game set to Eglantine starts in Orchid
# (Lichii when Orchid isn't installed).
NO_NX = ("eglantine",)
NX_FALLBACKS = ("orchid", "lichii")
APPIMAGE = "/userdata/system/add-ons/eglantine/{}.AppImage"

# ES option -> qt-config.ini (section, key). ES choice values are the
# emulator's own values (enum numbers or true/false), written unchanged.
OPTIONS = {
    "eglantine_console_mode": ("System", "use_docked_mode"),
    "eglantine_memory_layout": ("Core", "memory_layout_mode"),
    "eglantine_language": ("System", "language_index"),
    "eglantine_region": ("System", "region_index"),
    "eglantine_backend": ("Renderer", "backend"),
    "eglantine_resolution": ("Renderer", "resolution_setup"),
    "eglantine_vsync": ("Renderer", "use_vsync"),
    "eglantine_scaling_filter": ("Renderer", "scaling_filter"),
    "eglantine_fsr_sharpness": ("Renderer", "fsr_sharpening_slider"),
    "eglantine_anti_aliasing": ("Renderer", "anti_aliasing"),
    "eglantine_aspect_ratio": ("Renderer", "aspect_ratio"),
    "eglantine_frame_gen": ("Renderer", "frame_gen"),
    "eglantine_frame_gen_type": ("Renderer", "frame_gen_type"),
    "eglantine_frame_gen_multiplier": ("Renderer", "frame_gen_multiplier"),
    "eglantine_gpu_accuracy": ("Renderer", "gpu_accuracy"),
    "eglantine_dma_accuracy": ("Renderer", "dma_accuracy"),
    "eglantine_async_shaders": ("Renderer", "use_asynchronous_shaders"),
    "eglantine_disk_shader_cache": ("Renderer", "use_disk_shader_cache"),
    "eglantine_anisotropy": ("Renderer", "max_anisotropy"),
    "eglantine_astc_decode": ("Renderer", "accelerate_astc"),
    "eglantine_astc_recompression": ("Renderer", "astc_recompression"),
    "eglantine_vram_usage": ("Renderer", "vram_usage_mode"),
    "eglantine_nvdec": ("Renderer", "nvdec_emulation"),
    "eglantine_frame_pacing": ("Renderer", "frame_pacing_mode"),
    "eglantine_dyna_state": ("Renderer", "dyna_state"),
    "eglantine_cpu_accuracy": ("Cpu", "cpu_accuracy"),
    "eglantine_multicore": ("Core", "use_multi_core"),
    "eglantine_use_speed_limit": ("Core", "use_speed_limit"),
    "eglantine_speed_limit": ("Core", "speed_limit"),
}

# Switch button -> Batocera input, by position (Batocera's a is the right
# face button, as the Switch's A is)
BUTTONS = {
    "button_a": "a",
    "button_b": "b",
    "button_x": "x",
    "button_y": "y",
    "button_dup": "up",
    "button_ddown": "down",
    "button_dleft": "left",
    "button_dright": "right",
    "button_l": "pageup",
    "button_r": "pagedown",
    "button_zl": "l2",
    "button_zr": "r2",
    "button_lstick": "l3",
    "button_rstick": "r3",
    "button_plus": "start",
    "button_minus": "select",
    "button_home": "hotkey",
}
STICKS = {"lstick": "joystick1", "rstick": "joystick2"}
HAT_DIRECTIONS = {"1": "up", "2": "right", "4": "down", "8": "left"}


class QtIni:
    """Line-based editing of qt-config.ini that keeps everything else as is.
    Each setting is two lines: key\\default=true|false and key=value."""

    def __init__(self, path):
        self.path = path
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                self.lines = f.read().splitlines()
        except OSError:
            self.lines = []
        self.changed = False

    def _section(self, section):
        """(index of the header, index after the section's last line)"""
        start = None
        for i, line in enumerate(self.lines):
            if line.strip() == f"[{section}]":
                start = i
            elif start is not None and line.startswith("["):
                return start, i
        return (start, len(self.lines)) if start is not None else (None, None)

    def _find(self, section, key):
        start, end = self._section(section)
        if start is None:
            return None
        for i in range(start + 1, end):
            if self.lines[i].startswith(key + "="):
                return i
        return None

    def get(self, section, key):
        """[value, default flag] or None when the key is not there."""
        i = self._find(section, key)
        if i is None:
            return None
        value = self.lines[i].split("=", 1)[1]
        j = self._find(section, key + "\\default")
        default = self.lines[j].split("=", 1)[1] if j is not None else None
        return [value, default]

    def set(self, section, key, value, default="false"):
        if self._section(section)[0] is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.append(f"[{section}]")
        for name, val in ((key + "\\default", default), (key, value)):
            if val is None:
                continue
            line = f"{name}={val}"
            i = self._find(section, name)
            if i is None:
                # At the end of the section, before its blank lines
                start, end = self._section(section)
                while end > start + 1 and not self.lines[end - 1].strip():
                    end -= 1
                self.lines.insert(end, line)
                self.changed = True
            elif self.lines[i] != line:
                self.lines[i] = line
                self.changed = True

    def remove(self, section, key):
        for name in (key, key + "\\default"):
            i = self._find(section, name)
            if i is not None:
                del self.lines[i]
                self.changed = True

    def save(self):
        if not self.changed:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")
        os.replace(tmp, self.path)


def emulator_for(emulator, rom):
    """(emulator, game): a "<Name>.sw2" file in the Switch 2 list opens the
    emulator it is named after, with no game (its window)."""
    rom = str(rom or "")
    if os.path.isfile(rom) and rom.endswith(".sw2"):
        name = os.path.basename(rom)[:-4].lower()
        return (name if name in EMULATORS else emulator), ""
    if emulator in NO_NX and rom.lower().endswith(".nx"):
        installed = [e for e in NX_FALLBACKS if os.path.exists(APPIMAGE.format(e))]
        fallback = installed[0] if installed else NX_FALLBACKS[0]
        print(f"[eglantine] {emulator} can't open .nx archives, starting it with {fallback}")
        return fallback, rom
    return emulator, rom


def _get(config, key):
    """A config value, or None: batocera-launch's config has get_str,
    configgen's system.config is a dict."""
    try:
        if hasattr(config, "get_str"):
            value = config.get_str(key, "")
        else:
            value = config.get(key)
    except Exception:
        return None
    return None if value is None else str(value).strip()


def es_options(config):
    """The eglantine_* options of a Batocera config (configgen's system.config
    or batocera-launch's self.config), left out when on their default."""
    wanted = {}
    for key in OPTIONS:
        value = _get(config, key) or ""
        if value not in ("", "auto", "default"):
            wanted[key] = value
    return wanted


def apply_options(emulator, ini, wanted):
    """Writes the ES options, and puts back the emulator's own value for those
    no longer chosen in ES."""
    state_file = STATE_FILE.format(emulator)
    try:
        with open(state_file, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}

    for option, (section, key) in OPTIONS.items():
        cur = ini.get(section, key)
        cur_value = cur[0] if cur else None
        saved = state.get(option)
        value = wanted.get(option)
        if value is not None:
            # Remember the emulator's own value, unless this is still the value
            # written for an earlier game
            base = cur if saved is None or cur_value != saved["written"] else saved["base"]
            ini.set(section, key, value, "false")
            state[option] = {"base": base, "written": value}
            print(f"[{emulator}] {section}/{key}={value} (from EmulationStation)")
        elif saved is not None:
            # Back to the emulator's own value, unless it was changed in the
            # emulator's window since
            if cur_value == saved["written"]:
                if saved["base"] is None:
                    ini.remove(section, key)
                else:
                    ini.set(section, key, saved["base"][0], saved["base"][1])
            del state[option]

    os.makedirs(os.path.dirname(state_file), exist_ok=True)
    with open(state_file, "w", encoding="utf-8") as f:
        json.dump(state, f)


def apply_paths(ini):
    """Saves in /userdata/saves/switch2, and closing a game without the
    emulator's "Are you sure?" (Hotkey+Start sends Alt+F4; confirmStop 2 is
    never ask)."""
    os.makedirs(SAVES, exist_ok=True)
    ini.set("Data%20Storage", "save_directory", SAVES)
    ini.set("UI", "confirmStop", "2")


def _sdl_guid(guid):
    """The emulators know a pad by its SDL GUID with the name CRC (bytes 2-3)
    zeroed."""
    guid = str(guid or "").lower()
    return guid[:4] + "0000" + guid[8:] if len(guid) == 32 else guid


def _inputs(controller):
    """{name: input} with .type, .id and .value, whatever the Batocera version."""
    inputs = getattr(controller, "inputs", {}) or {}
    return inputs if isinstance(inputs, dict) else {i.name: i for i in inputs}


def _button(inp, ident):
    if inp is None:
        return ""
    kind, value = str(inp.type), str(inp.value)
    if kind == "button":
        return f"engine:sdl,{ident},button:{inp.id}"
    if kind == "hat":
        return f"engine:sdl,{ident},hat:{inp.id},direction:{HAT_DIRECTIONS.get(value, 'up')}"
    if kind == "axis":
        invert = "-" if value.startswith("-") else "+"
        return f"engine:sdl,{ident},axis:{inp.id},threshold:0.5,invert:{invert}"
    return ""


def _stick(inputs, stick, ident):
    x, y = inputs.get(stick + "left"), inputs.get(stick + "up")
    if x is None or y is None or str(x.type) != "axis" or str(y.type) != "axis":
        return ""
    return f"engine:sdl,{ident},axis_x:{x.id},axis_y:{y.id},invert_x:+,invert_y:+"


def _players(controllers):
    """The pads, in player order."""
    if isinstance(controllers, dict):
        controllers = list(controllers.values())
    # Batocera 44 can list a keyboard too: not a pad
    pads = [c for c in controllers or [] if getattr(c, "type", "joystick") != "keyboard"]
    return sorted(pads, key=lambda c: int(getattr(c, "player_number", None) or getattr(c, "player", 0) or 0))


def apply_controllers(ini, controllers):
    """Player 1 to 8 from the pads ES gives the players, as Pro Controllers.
    The emulators tell two of the same pad apart by port, their order among
    the pads with that GUID."""
    seen = {}
    pads = _players(controllers)[:PLAYERS]
    for n, pad in enumerate(pads):
        guid = _sdl_guid(getattr(pad, "guid", ""))
        port = seen.get(guid, 0)
        seen[guid] = port + 1
        ident = f"port:{port},guid:{guid}"
        inputs = _inputs(pad)
        prefix = f"player_{n}_"
        for switch, name in BUTTONS.items():
            inp = inputs.get(name)
            if switch == "button_home":
                # A hotkey that is Select too would open HOME with every Select
                sel = inputs.get("select")
                if inp is not None and sel is not None and (inp.type, inp.id, inp.value) == (sel.type, sel.id, sel.value):
                    inp = None
            ini.set("Controls", prefix + switch, f'"{_button(inp, ident)}"')
        for switch, name in STICKS.items():
            ini.set("Controls", prefix + switch, f'"{_stick(inputs, name, ident)}"')
        motion = f'"engine:sdl,motion:0,{ident}"'
        ini.set("Controls", prefix + "motionleft", motion)
        ini.set("Controls", prefix + "motionright", motion)
        ini.set("Controls", prefix + "type", "0")
        ini.set("Controls", prefix + "connected", "true")
    for n in range(len(pads), PLAYERS):
        # Player 1 stays on with no pad, for the keyboard
        ini.set("Controls", f"player_{n}_connected", "true" if n == 0 else "false")
    print(f"[eglantine] {len(pads)} controller(s) from EmulationStation")


def auto_controllers(config):
    return (_get(config, "eglantine_auto_controllers") or "1") not in ("0", "false")


def configure(emulator, config, controllers, rom):
    """Writes the emulator's qt-config.ini for a game started from ES (or its
    window, from a "<Name>.sw2" entry). Returns (emulator, env): the emulator to
    start and the environment to start it with."""
    emulator, game = emulator_for(emulator, rom)
    ini = QtIni(QT_CONFIG.format(emulator))
    apply_options(emulator, ini, es_options(config) if game else {})
    apply_paths(ini)
    env = {}
    if auto_controllers(config):
        apply_controllers(ini, controllers)
        # The pads as ES sees them: SDL's HIDAPI drivers give some pads
        # (PlayStation, Switch) other GUIDs and button numbers, as Batocera's
        # own SDL emulators turn them off too
        env["SDL_JOYSTICK_HIDAPI"] = "0"
    ini.save()
    return emulator, env


def main():
    args = sys.argv[1:]
    emulator = args[0] if args and args[0] in EMULATORS else "eglantine"
    ini = QtIni(QT_CONFIG.format(emulator))
    apply_options(emulator, ini, {})
    apply_paths(ini)
    ini.save()


if __name__ == "__main__":
    main()
