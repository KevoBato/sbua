#!/usr/bin/env python3
"""Legion Go Fixes settings (original Lenovo Legion Go).

  legiongo_setup.py apply    flat mouse acceleration for the touchpad cursor,
                             touchscreen mapped to the screen, Ports kept in
                             the screen's own mode, GitHub downloads fixed
                             (IPv6 flow labels kept, IPv6 back on), LED
                             settings working
  legiongo_setup.py boot     the flat mouse acceleration, the GitHub
                             download fix and the LED fix, which don't last
                             a reboot (run by the service)
  legiongo_setup.py revert   mouse acceleration entry removed, Ports mode,
                             IPv6 settings and the LED script back as
                             Batocera has them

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
# The panel's native mode. Batocera's launcher otherwise drops a screen over
# 1920x1080 to a smaller mode, and every smaller mode of this portrait panel
# is landscape shaped, which stretches BUA and SBUA (both Ports).
PORTS_MODE = "1600x2560.143999"
PORTS_MODE_KEY = "ports.videomode"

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


def ports_mode(enable=True):
    current = subprocess.run(["batocera-settings-get", PORTS_MODE_KEY], capture_output=True, text=True).stdout.strip()
    if enable:
        if current:
            print(f"ports mode: already set ({current}), left alone")
            return
        subprocess.run(["batocera-settings-set", PORTS_MODE_KEY, PORTS_MODE])
        print(f"ports mode: {PORTS_MODE}, so BUA and SBUA aren't stretched")
    elif current == PORTS_MODE:
        subprocess.run(["batocera-settings-set", PORTS_MODE_KEY, ""])
        print("ports mode: back to Batocera's default")


TXREHASH = "/proc/sys/net/core/txrehash"
IPV6FIX_SERVICE = "/userdata/system/services/ipv6fix"


def _ipv6_off(off):
    # "default" also covers the Wi-Fi interface made again after a sleep
    names = ["all", "default"] + sorted(os.listdir("/proc/sys/net/ipv6/conf"))
    for name in dict.fromkeys(names):
        try:
            with open(f"/proc/sys/net/ipv6/conf/{name}/disable_ipv6", "w") as f:
                f.write("1" if off else "0")
        except OSError:
            pass


def github_downloads(fix=True, ipv6_back_on=False):
    # Over Wi-Fi with IPv6, about 4 in 10 downloads from GitHub got reset:
    # when Linux sees duplicate data it gives the connection a new IPv6 flow
    # label (net.core.txrehash), and GitHub's servers (Fastly) pick a server
    # by that label, so the new one doesn't know the connection. Keeping the
    # label fixes it and leaves IPv6 on (the same fix as SBUA's IPv6 Fix
    # add-on). Earlier versions turned IPv6 off instead; ipv6_back_on undoes
    # that. A kernel without the setting still gets IPv6 off. Lasts until a
    # reboot, hence the service sets it at every boot.
    if not os.path.exists(TXREHASH):
        _ipv6_off(fix)
        print("github downloads: IPv6 off (this kernel can't keep flow labels)" if fix else "ipv6: back on")
        return
    if fix:
        with open(TXREHASH, "w") as f:
            f.write("0")
        if ipv6_back_on:
            _ipv6_off(False)
        print("github downloads: IPv6 flow labels kept (net.core.txrehash=0)")
        return
    _ipv6_off(False)
    if os.path.exists(IPV6FIX_SERVICE):
        print("ipv6: on; flow labels left to the IPv6 Fix add-on")
        return
    with open(TXREHASH, "w") as f:
        f.write("1")
    print("ipv6: on, flow labels back to the Linux default")


LED_SCRIPT = "/usr/bin/batocera-led-handheld"
LED_FIXED = "/run/legiongofixes/batocera-led-handheld"
LED_SERVICE = "/etc/init.d/S21led-handheld"
BATTERY = "/sys/class/power_supply/BATT"


def _led_bound():
    with open("/proc/self/mountinfo") as f:
        return any(line.split()[4] == LED_SCRIPT for line in f)


def _led_daemon_running():
    return subprocess.run(["pgrep", "-f", LED_SCRIPT + " start"],
                          stdout=subprocess.DEVNULL).returncode == 0


def leds(enable=True):
    # Batocera's LED script (the stick lights' settings in EmulationStation)
    # looks for the battery only as BAT0, BAT1, qcom-battery or battery, and
    # this Legion Go's is BATT, so it says "Device unsupported" and does
    # nothing. A copy with BATT added is bound over it, in memory only
    # (Batocera's files are not changed; gone after a reboot, so the service
    # does it at every boot), then Batocera's LED service is started.
    if not enable:
        if _led_bound():
            subprocess.run(["umount", "-l", LED_SCRIPT])
            print("leds: Batocera's LED script back")
        return
    if not os.path.isdir(BATTERY) or not os.path.isfile(LED_SCRIPT):
        return
    if not _led_bound():
        text = _read(LED_SCRIPT)
        old = '"/sys/class/power_supply/BAT0", '
        if BATTERY in text or old not in text:
            # Batocera knows BATT now, or the script changed: leave it
            return
        os.makedirs(os.path.dirname(LED_FIXED), exist_ok=True)
        with open(LED_FIXED, "w") as f:
            f.write(text.replace(old, old + f'"{BATTERY}", ', 1))
        os.chmod(LED_FIXED, 0o755)
        subprocess.run(["mount", "--bind", LED_FIXED, LED_SCRIPT], check=True)
        print("leds: Batocera's LED script finds the battery (BATT)")
    if os.path.isfile(LED_SERVICE) and not _led_daemon_running():
        subprocess.run([LED_SERVICE, "start"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "apply":
        hotkey_select()
        mouse_flat(True)
        touchscreen()
        ports_mode(True)
        github_downloads(True, ipv6_back_on=True)
        leds(True)
    elif cmd in ("boot", "mouse"):
        # "mouse": what the service of an earlier version runs
        mouse_flat(True)
        github_downloads(True)
        leds(True)
    elif cmd == "revert":
        hotkey_select()
        mouse_flat(False)
        ports_mode(False)
        github_downloads(False)
        leds(False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
