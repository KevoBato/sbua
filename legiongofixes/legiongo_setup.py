#!/usr/bin/env python3
"""Legion Go Fixes settings (original Lenovo Legion Go).

  legiongo_setup.py apply    flat mouse acceleration for the touchpad cursor,
                             touchscreen mapped to the screen
  legiongo_setup.py mouse    only the flat mouse acceleration (run by the service)
  legiongo_setup.py revert   mouse acceleration entry removed

Both also put the hotkey back on Select if an earlier version of Legion Go
Fixes moved it to the Legion button (picked up the next time ES starts).
Each step prints what it changed.
"""
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ES_INPUT = "/userdata/system/configs/emulationstation/es_input.cfg"
RC_XML = "/userdata/system/.config/labwc/rc.xml"
GAMEPAD = "Lenovo Legion Go"
MOUSE = "  Legion Controller  Mouse"
TOUCHSCREEN = "NVTK0603:00 0603:F001"
SCREEN = "eDP-1"

# Where an earlier Legion Go Fixes put the hotkey; it is moved back to Select.
HOTKEY_LEGION = '<input name="hotkey" type="button" id="8" value="1" code="316" />'

BLOCK_RE = re.compile(r'(<inputConfig\b[^>]*deviceName="' + re.escape(GAMEPAD) + r'"[^>]*>)(.*?)(</inputConfig>)', re.S)
HOTKEY_RE = re.compile(r'<input name="hotkey"[^>]*/>')
SELECT_RE = re.compile(r'<input name="select"([^>]*)/>')


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def hotkey_select():
    text = _read(ES_INPUT)
    m = BLOCK_RE.search(text or "")
    if m is None or HOTKEY_LEGION not in m.group(2):
        print("hotkey: not on the Legion button, left alone")
        return
    sel = SELECT_RE.search(m.group(2))
    attrs = sel.group(1) if sel else ' type="button" id="6" value="1" code="314" '
    body = m.group(2).replace(HOTKEY_LEGION, '<input name="hotkey"' + attrs + '/>', 1)
    _write(ES_INPUT, text[:m.start(2)] + body + text[m.end(2):])
    print("hotkey: back on Select")


def _labwc_reload():
    pid = subprocess.run(["pgrep", "-o", "-x", "labwc"], capture_output=True, text=True).stdout.strip()
    if pid:
        subprocess.run(["kill", "-HUP", pid])


def mouse_flat(enable=True):
    if not os.path.exists(RC_XML):
        print("mouse: no labwc rc.xml (not on Wayland?), left alone")
        return
    tree = ET.parse(RC_XML)
    root = tree.getroot()
    libinput = root.find("./libinput")
    device = None
    if libinput is not None:
        device = next((d for d in libinput.findall("./device") if d.get("category") == MOUSE), None)
    if not enable:
        if device is None:
            print("mouse: nothing to remove")
            return
        libinput.remove(device)
        if len(libinput) == 0:
            root.remove(libinput)
        changed = True
    else:
        if libinput is None:
            libinput = ET.SubElement(root, "libinput")
        if device is None:
            device = ET.SubElement(libinput, "device", {"category": MOUSE})
        changed = False
        for tag, value in (("accelProfile", "flat"), ("pointerSpeed", "0")):
            el = device.find(tag)
            if el is None:
                el = ET.SubElement(device, tag)
            if el.text != value:
                el.text, changed = value, True
        if not changed:
            print("mouse: flat acceleration already set")
            return
    ET.indent(tree)
    tree.write(RC_XML, encoding="utf-8", xml_declaration=True)
    _labwc_reload()
    print("mouse: flat acceleration " + ("set" if enable else "removed"))


def touchscreen():
    # Batocera maps a touchscreen to the screen only when there is exactly one;
    # the controller's touchpad counts as a second one, so name the real one.
    names = set()
    for d in os.listdir("/sys/class/input"):
        try:
            with open(f"/sys/class/input/{d}/device/name") as f:
                names.add(f.read().strip())
        except OSError:
            pass
    if TOUCHSCREEN not in names:
        print("touchscreen: not found, left alone")
        return
    key = f"display.touchscreen.{SCREEN}"
    current = subprocess.run(["batocera-settings-get", key], capture_output=True, text=True).stdout.strip()
    if current:
        print(f"touchscreen: already mapped ({current})")
        return
    subprocess.run(["batocera-settings-set", key, TOUCHSCREEN])
    env = dict(os.environ, XDG_RUNTIME_DIR="/var/run", WAYLAND_DISPLAY="wayland-0")
    pid = subprocess.run(["pgrep", "-o", "-x", "labwc"], capture_output=True, text=True).stdout.strip()
    if pid:
        env["LABWC_PID"] = pid
        subprocess.run(["batocera-labwc-config", "--reconfigure", f"--primary={SCREEN}",
                        "--touchscreen-outputs", SCREEN], env=env, capture_output=True)
    print(f"touchscreen: mapped {TOUCHSCREEN} to {SCREEN}")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "apply":
        hotkey_select()
        mouse_flat(True)
        touchscreen()
    elif cmd == "mouse":
        mouse_flat(True)
    elif cmd == "revert":
        hotkey_select()
        mouse_flat(False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
