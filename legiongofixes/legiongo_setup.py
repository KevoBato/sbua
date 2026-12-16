#!/usr/bin/env python3
"""Legion Go Fixes settings (original Lenovo Legion Go).

  legiongo_setup.py apply    hotkey on the Legion button, flat mouse acceleration
                             for the touchpad cursor, touchscreen mapped to the screen
  legiongo_setup.py mouse    only the flat mouse acceleration (run by the service)
  legiongo_setup.py revert   hotkey back on Select, mouse acceleration entry removed

Each step prints what it changed. Edit es_input.cfg only while EmulationStation
is not about to save it (ES writes it when a controller is configured); the new
hotkey is picked up the next time ES starts.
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

HOTKEY_LEGION = '<input name="hotkey" type="button" id="8" value="1" code="316" />'

# Batocera's own mapping of the Legion Go in xinput mode, with the hotkey on
# the Legion button (BTN_MODE). Used when ES has no mapping for it yet.
DEFAULT_BLOCK = """\t<inputConfig type="joystick" deviceName="Lenovo Legion Go" deviceGUID="03000000ef170000eb61000000010000">
\t\t<input name="a" type="button" id="1" value="1" code="305" />
\t\t<input name="b" type="button" id="0" value="1" code="304" />
\t\t<input name="down" type="hat" id="0" value="4" />
\t\t""" + HOTKEY_LEGION + """
\t\t<input name="joystick1left" type="axis" id="0" value="-1" code="0" />
\t\t<input name="joystick1up" type="axis" id="1" value="-1" code="1" />
\t\t<input name="joystick2left" type="axis" id="3" value="-1" code="3" />
\t\t<input name="joystick2up" type="axis" id="4" value="-1" code="4" />
\t\t<input name="l2" type="axis" id="2" value="1" code="2" />
\t\t<input name="l3" type="button" id="9" value="1" code="317" />
\t\t<input name="left" type="hat" id="0" value="8" />
\t\t<input name="pagedown" type="button" id="5" value="1" code="311" />
\t\t<input name="pageup" type="button" id="4" value="1" code="310" />
\t\t<input name="r2" type="axis" id="5" value="1" code="5" />
\t\t<input name="r3" type="button" id="10" value="1" code="318" />
\t\t<input name="right" type="hat" id="0" value="2" />
\t\t<input name="select" type="button" id="6" value="1" code="314" />
\t\t<input name="start" type="button" id="7" value="1" code="315" />
\t\t<input name="up" type="hat" id="0" value="1" />
\t\t<input name="x" type="button" id="3" value="1" code="308" />
\t\t<input name="y" type="button" id="2" value="1" code="307" />
\t</inputConfig>
"""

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


def hotkey_legion():
    text = _read(ES_INPUT)
    if text is None:
        os.makedirs(os.path.dirname(ES_INPUT), exist_ok=True)
        _write(ES_INPUT, '<?xml version="1.0"?>\n<inputList>\n' + DEFAULT_BLOCK + '</inputList>\n')
        print("hotkey: created es_input.cfg with the Legion button as hotkey")
        return
    m = BLOCK_RE.search(text)
    if m is None:
        if "</inputList>" not in text:
            print("hotkey: es_input.cfg has no <inputList>, left alone")
            return
        text = text.replace("</inputList>", DEFAULT_BLOCK + "</inputList>", 1)
        _write(ES_INPUT, text)
        print("hotkey: added a Legion Go mapping with the Legion button as hotkey")
        return
    body = m.group(2)
    if HOTKEY_LEGION in body:
        print("hotkey: already on the Legion button")
        return
    if HOTKEY_RE.search(body):
        body = HOTKEY_RE.sub(HOTKEY_LEGION, body, count=1)
    else:
        body = "\n\t\t" + HOTKEY_LEGION + body
    _write(ES_INPUT, text[:m.start(2)] + body + text[m.end(2):])
    print("hotkey: moved to the Legion button")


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
        hotkey_legion()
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
