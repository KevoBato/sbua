#!/usr/bin/env python3
"""Legion Go Fixes daemon (original Lenovo Legion Go, controller USB 17ef:61eb).

Buttons: the kernel driver doesn't turn these into input events; they only
show up in the controller's vendor HID state report (hidraw, usage page
0xFFA0, report starting 04 3c 74, byte 18).
  Legion button   (left,  bit 0x80) -> BTN_MODE on the gamepad (the hotkey)
  Settings button (right, bit 0x40) -> KEY_F1 on the "Legion Controller Keyboard" (F1 desktop)

Gamepad: BTN_MODE can't simply be injected into the real gamepad, because
xpad sends the whole button state with every report and that always has
BTN_MODE released, 2 ms later. So the real gamepad is grabbed and replaced by
a virtual one with the same name and IDs (so ES's mapping still applies),
which gets every real event plus the Legion button; rumble is passed back to
the real gamepad. While Legion is held the controller stops sending the other
buttons to the gamepad, so for hotkey combos they come from the vendor report. A udev rule in /run (gone at reboot, removed on exit) keeps
the real gamepad out of ES and the emulators while the virtual one exists.

Touchpad: the right controller's touchpad reports itself as a small
touchscreen (absolute X/Y 0-1024), so the desktop maps it onto the whole
screen and shows no cursor. This grabs it and turns it into mouse input on
the "Legion Controller Mouse": slide to move, tap or press the pad for left
click, touch and hold without moving for right click.

F1 and the touchpad's mouse input are injected by writing them to the
controller's own keyboard and mouse evdev nodes.
"""
import fcntl
import glob
import os
import select
import struct
import subprocess
import time

import evdev
from evdev import ecodes

VENDOR_ID, PRODUCT_ID = "17EF", "61EB"
GAMEPAD = "Lenovo Legion Go"
KEYBOARD = "Legion Controller  Keyboard"
MOUSE = "Legion Controller  Mouse"
TOUCHPAD = "Legion Controller  Touchpad"

EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
SYN_REPORT = 0
BTN_MODE, KEY_F1 = 316, 59
BTN_LEFT, BTN_RIGHT, BTN_0, BTN_TOUCH = 272, 273, 256, 330
REL_X, REL_Y = 0, 1
ABS_X, ABS_Y = 0, 1
EVIOCGRAB = 0x40044590
EVENT = struct.Struct("llHHi")

# (bit in byte 18 of the vendor report, evdev device name, key code)
BUTTONS = [(0x80, GAMEPAD, BTN_MODE), (0x40, KEYBOARD, KEY_F1)]

# While the Legion button is held, the controller stops sending the other
# buttons to the gamepad (it treats Legion as a chord modifier, in both
# os_mode windows and linux) but still reports them in the vendor report.
# (byte, bit) -> gamepad key code, as xpad reports them.
VENDOR_KEYS = {
    (19, 0x80): 304,  # A      BTN_SOUTH
    (19, 0x40): 305,  # B      BTN_EAST
    (19, 0x20): 307,  # X      BTN_NORTH
    (19, 0x10): 308,  # Y      BTN_WEST
    (19, 0x08): 310,  # LB     BTN_TL
    (19, 0x02): 311,  # RB     BTN_TR
    (20, 0x02): 314,  # View   BTN_SELECT
    (20, 0x01): 315,  # Menu   BTN_START
    (18, 0x20): 317,  # L3     BTN_THUMBL
    (18, 0x10): 318,  # R3     BTN_THUMBR
}
VENDOR_TRIGGERS = {(19, 0x04): 2, (19, 0x01): 5}  # LT ABS_Z, RT ABS_RZ (digital)
VENDOR_DPAD = {"up": (18, 0x08), "down": (18, 0x04), "left": (18, 0x02), "right": (18, 0x01)}
ABS_HAT0X, ABS_HAT0Y = 16, 17
CHORD_KEYS = set(VENDOR_KEYS.values())
CHORD_ABS = set(VENDOR_TRIGGERS.values()) | {ABS_HAT0X, ABS_HAT0Y}

UDEV_RULE = "/run/udev/rules.d/99-legiongofixes.rules"
UDEV_RULE_TEXT = (
    "# Legion Go Fixes: the real gamepad is replaced by a virtual one while\n"
    "# legiongo_daemon.py runs; keep the real one out of ES and the emulators.\n"
    'SUBSYSTEM=="input", DEVPATH!="/devices/virtual/*", ATTRS{name}=="%s", '
    'ENV{ID_INPUT_JOYSTICK}="0"\n' % GAMEPAD
)

SPEED = 1.5       # screen pixels per touchpad unit; the Mouse device has a flat
                  # acceleration profile in labwc's rc.xml (legiongo_setup.py)
TAP_TIME = 0.25   # a touch shorter than this, without moving, is a left click
HOLD_TIME = 0.6   # a touch held this long, without moving, is a right click
MOVE_SLOP = 20    # touchpad units of movement that still count as "not moving"
RELEASE_GRACE = 0.25  # the Legion button counts as released after this long released


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def find_hidraw():
    # The vendor interface's report descriptor starts with usage page 0xFFA0.
    for h in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        dev = os.path.realpath(os.path.join(h, "device"))
        if f":{VENDOR_ID}:{PRODUCT_ID}." not in os.path.basename(dev).upper():
            continue
        try:
            with open(os.path.join(dev, "report_descriptor"), "rb") as f:
                if f.read(3) == b"\x06\xa0\xff":
                    return "/dev/" + os.path.basename(h)
        except OSError:
            pass
    return None


def find_event(name):
    for d in glob.glob("/sys/class/input/event*"):
        try:
            with open(os.path.join(d, "device/name")) as f:
                if f.read().strip() == name.strip():
                    return "/dev/input/" + os.path.basename(d)
        except OSError:
            pass
    return None


_targets = {}  # device name -> fd open for writing


def inject(name, events):
    t = time.time()
    sec, usec = int(t), int((t % 1) * 1e6)
    data = b"".join(EVENT.pack(sec, usec, *e) for e in events)
    data += EVENT.pack(sec, usec, EV_SYN, SYN_REPORT, 0)
    for attempt in (1, 2):
        fd = _targets.get(name)
        if fd is None:
            path = find_event(name)
            if not path:
                log(f"no input device named {name!r}")
                return
            try:
                fd = _targets[name] = os.open(path, os.O_WRONLY)
            except OSError as e:
                log(f"open {path} failed: {e}")
                return
        try:
            os.write(fd, data)
            return
        except OSError as e:
            # the controller was reconnected: reopen once
            _targets.pop(name, None)
            try:
                os.close(fd)
            except OSError:
                pass
            if attempt == 2:
                log(f"inject into {name!r} failed: {e}")


def click(button):
    inject(MOUSE, [(EV_KEY, button, 1)])
    inject(MOUSE, [(EV_KEY, button, 0)])


def _udev_refresh(dev_path):
    # A synthetic remove + add makes ES/SDL drop or pick up the real gamepad
    # according to the current rules.
    sys_path = "/sys/class/input/" + os.path.basename(dev_path)
    subprocess.run(["udevadm", "control", "--reload"], capture_output=True)
    for action in ("remove", "add"):
        subprocess.run(["udevadm", "trigger", f"--action={action}", sys_path], capture_output=True)
    subprocess.run(["udevadm", "settle", "--timeout=3"], capture_output=True)


def hide_real_gamepad(dev_path, hide):
    try:
        if hide:
            os.makedirs(os.path.dirname(UDEV_RULE), exist_ok=True)
            with open(UDEV_RULE, "w") as f:
                f.write(UDEV_RULE_TEXT)
        elif os.path.exists(UDEV_RULE):
            os.remove(UDEV_RULE)
        else:
            return
    except OSError as e:
        log(f"gamepad: udev rule: {e}")
        return
    if dev_path and os.path.exists(dev_path):
        _udev_refresh(dev_path)


class Gamepad:
    """The real gamepad, grabbed, mirrored into a virtual one that also has
    the Legion button (BTN_MODE) and passes rumble back."""

    def __init__(self, path):
        self.real = evdev.InputDevice(path)
        self.mode = 0
        self.ff_ids = {}  # virtual effect id -> real effect id
        self.state = {}   # (type, code) -> value last sent on the virtual gamepad
        caps = self.real.capabilities(absinfo=True)
        self.trigger_max = {code: info.max for code, info in caps.get(ecodes.EV_ABS, [])
                            if code in VENDOR_TRIGGERS.values()}
        caps.pop(ecodes.EV_SYN, None)
        info = self.real.info
        self.ui = evdev.UInput(caps, name=GAMEPAD, vendor=info.vendor, product=info.product,
                               version=info.version, bustype=info.bustype,
                               phys=(self.real.phys or "") + "/legiongofixes",
                               max_effects=max(16, getattr(self.real, "ff_effects_count", 16)))
        self.real.grab()
        self.fd, self.ui_fd = self.real.fd, self.ui.fd
        log(f"gamepad: {path} mirrored to {self.ui.device.path}")
        hide_real_gamepad(path, True)

    def emit(self, etype, code, value):
        if self.state.get((etype, code)) != value:
            self.state[(etype, code)] = value
            self.ui.write(etype, code, value)
            return True
        return False

    def set_mode(self, value, report=None):
        self.mode = value
        self.emit(ecodes.EV_KEY, ecodes.BTN_MODE, value)
        if value and report is not None:
            self.chord(report)
        if not value:
            self.resync()
        self.ui.syn()

    def chord(self, data):
        """While Legion is held, take the other buttons from the vendor report."""
        if not self.mode:
            return
        changed = False
        for (byte, bit), code in VENDOR_KEYS.items():
            changed |= self.emit(ecodes.EV_KEY, code, 1 if data[byte] & bit else 0)
        for (byte, bit), code in VENDOR_TRIGGERS.items():
            changed |= self.emit(ecodes.EV_ABS, code, self.trigger_max.get(code, 255) if data[byte] & bit else 0)
        pressed = {name for name, (byte, bit) in VENDOR_DPAD.items() if data[byte] & bit}
        changed |= self.emit(ecodes.EV_ABS, ABS_HAT0X, ("right" in pressed) - ("left" in pressed))
        changed |= self.emit(ecodes.EV_ABS, ABS_HAT0Y, ("down" in pressed) - ("up" in pressed))
        if changed:
            self.ui.syn()

    def resync(self):
        """Legion released: back to what the real gamepad says."""
        try:
            active = set(self.real.active_keys())
            for code in CHORD_KEYS:
                self.emit(ecodes.EV_KEY, code, 1 if code in active else 0)
            for code in CHORD_ABS:
                self.emit(ecodes.EV_ABS, code, self.real.absinfo(code).value)
        except OSError:
            pass

    def read(self):
        for ev in self.real.read():
            if ev.type == ecodes.EV_KEY and ev.code == ecodes.BTN_MODE:
                continue  # always "released" from xpad; the Legion button drives it
            if self.mode and ((ev.type == ecodes.EV_KEY and ev.code in CHORD_KEYS)
                              or (ev.type == ecodes.EV_ABS and ev.code in CHORD_ABS)):
                continue  # taken from the vendor report while Legion is held
            if ev.type == ecodes.EV_SYN:
                self.ui.write(ev.type, ev.code, ev.value)
            else:
                self.state[(ev.type, ev.code)] = ev.value
                self.ui.write(ev.type, ev.code, ev.value)

    def read_ui(self):
        # rumble from games: upload/erase/play on the real gamepad
        for ev in self.ui.read():
            if ev.type == ecodes.EV_UINPUT and ev.code == ecodes.UI_FF_UPLOAD:
                up = self.ui.begin_upload(ev.value)
                try:
                    vid = up.effect.id
                    up.effect.id = self.ff_ids.get(vid, -1)
                    self.ff_ids[vid] = self.real.upload_effect(up.effect)
                    up.effect.id = vid
                    up.retval = 0
                except OSError as e:
                    up.retval = -e.errno
                self.ui.end_upload(up)
            elif ev.type == ecodes.EV_UINPUT and ev.code == ecodes.UI_FF_ERASE:
                er = self.ui.begin_erase(ev.value)
                try:
                    rid = self.ff_ids.pop(er.effect_id, None)
                    if rid is not None:
                        self.real.erase_effect(rid)
                    er.retval = 0
                except OSError as e:
                    er.retval = -e.errno
                self.ui.end_erase(er)
            elif ev.type == ecodes.EV_FF:
                code = self.ff_ids.get(ev.code, ev.code) if ev.code < ecodes.FF_GAIN else ev.code
                try:
                    self.real.write(ecodes.EV_FF, code, ev.value)
                except OSError:
                    pass

    def close(self):
        path = self.real.path
        for obj, method in ((self.real, "ungrab"), (self.ui, "close"), (self.real, "close")):
            try:
                getattr(obj, method)()
            except Exception:
                pass
        hide_real_gamepad(path, False)


class Buttons:
    def __init__(self, fd):
        self.fd, self.state = fd, 0
        self.other_reports = set()
        self.gamepad = None
        self.mode_release_at = None
        self.report = None

    def read(self):
        data = os.read(self.fd, 64)
        if not data:
            raise OSError("controller gone")
        # Only the controller state report (04 3c 74 ...). Replies to settings
        # commands share report id 0x04 and would read as "all released".
        if len(data) < 19 or data[:3] != b"\x04\x3c\x74":
            header = data[:3].hex(" ")
            if header not in self.other_reports:
                self.other_reports.add(header)
                log(f"buttons: ignoring report {header}")
            return
        self.report = data
        new = data[18] & 0xC0
        changed = new ^ self.state
        for bit, name, code in BUTTONS:
            if changed & bit:
                self.press(name, code, 1 if new & bit else 0)
        self.state = new
        if self.gamepad is not None:
            self.gamepad.chord(data)

    def press(self, name, code, value):
        if code == BTN_MODE:
            # Release only once it has stayed released for RELEASE_GRACE (see
            # tick()), so a combo still works if the other button comes a
            # moment after Legion is let go.
            if value:
                self.mode_release_at = None
                if self.gamepad is not None and not self.gamepad.mode:
                    self.gamepad.set_mode(1, self.report)
            else:
                self.mode_release_at = time.time() + RELEASE_GRACE
            return
        inject(name, [(EV_KEY, code, value)])

    def tick(self):
        if self.mode_release_at is not None and time.time() >= self.mode_release_at:
            self.mode_release_at = None
            if self.gamepad is not None and self.gamepad.mode:
                self.gamepad.set_mode(0)

    def release(self):
        for bit, name, code in BUTTONS:
            if self.state & bit:
                self.press(name, code, 0)
        self.state = 0


class Touchpad:
    def __init__(self, fd):
        self.fd = fd
        self.touching = False
        self.x = self.y = None          # last position while touching
        self.pend_x = self.pend_y = None
        self.frac_x = self.frac_y = 0.0
        self.down_at = 0.0
        self.travel = 0
        self.held = False               # right click already sent for this touch
        self.pad_pressed = False

    def read(self):
        data = os.read(self.fd, EVENT.size * 64)
        if not data:
            raise OSError("touchpad gone")
        for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
            _, _, etype, code, value = EVENT.unpack_from(data, i)
            if etype == EV_ABS and code == ABS_X:
                self.pend_x = value
            elif etype == EV_ABS and code == ABS_Y:
                self.pend_y = value
            elif etype == EV_KEY and code == BTN_TOUCH:
                if value:
                    self.touching, self.down_at = True, time.time()
                    self.x = self.y = None
                    self.travel, self.held = 0, False
                else:
                    if (not self.held and not self.pad_pressed and self.travel < MOVE_SLOP
                            and time.time() - self.down_at < TAP_TIME):
                        click(BTN_LEFT)
                    self.touching = False
            elif etype == EV_KEY and code == BTN_0:
                # the pad pressed down
                self.pad_pressed = bool(value)
                inject(MOUSE, [(EV_KEY, BTN_LEFT, value)])
            elif etype == EV_SYN and code == SYN_REPORT:
                self.frame()

    def frame(self):
        if not self.touching:
            return
        nx = self.pend_x if self.pend_x is not None else self.x
        ny = self.pend_y if self.pend_y is not None else self.y
        if nx is None or ny is None:
            return
        if self.x is not None and self.y is not None:
            dx, dy = nx - self.x, ny - self.y
            self.travel += abs(dx) + abs(dy)
            self.frac_x += dx * SPEED
            self.frac_y += dy * SPEED
            mx, my = int(self.frac_x), int(self.frac_y)
            self.frac_x -= mx
            self.frac_y -= my
            if mx or my:
                inject(MOUSE, [(EV_REL, REL_X, mx), (EV_REL, REL_Y, my)])
        self.x, self.y = nx, ny

    def tick(self):
        if (self.touching and not self.held and self.travel < MOVE_SLOP
                and time.time() - self.down_at >= HOLD_TIME):
            self.held = True
            click(BTN_RIGHT)


def open_buttons():
    path = find_hidraw()
    if not path:
        return None
    log(f"buttons: reading {path}")
    return Buttons(os.open(path, os.O_RDONLY | os.O_NONBLOCK))


def open_touchpad():
    path = find_event(TOUCHPAD)
    if not path:
        return None
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        fcntl.ioctl(fd, EVIOCGRAB, 1)  # keep it away from the desktop's touch handling
    except OSError as e:
        log(f"touchpad: grab failed: {e}")
    log(f"touchpad: reading {path}")
    return Touchpad(fd)


def find_real_gamepad():
    for d in glob.glob("/sys/class/input/event*"):
        if "/virtual/" in os.path.realpath(d):
            continue  # our own virtual gamepad has the same name
        try:
            with open(os.path.join(d, "device/name")) as f:
                if f.read().strip() == GAMEPAD:
                    return "/dev/input/" + os.path.basename(d)
        except OSError:
            pass
    return None


def open_gamepad():
    path = find_real_gamepad()
    if not path:
        return None
    try:
        return Gamepad(path)
    except Exception as e:
        log(f"gamepad: could not mirror {path}: {e}")
        hide_real_gamepad(path, False)
        return None


def main():
    buttons = touchpad = gamepad = None
    last_scan = 0.0
    try:
        while True:
            now = time.time()
            if None in (buttons, touchpad, gamepad) and now - last_scan > 2:
                last_scan = now
                if gamepad is None:
                    gamepad = open_gamepad()
                if buttons is None:
                    buttons = open_buttons()
                if touchpad is None:
                    touchpad = open_touchpad()
            if buttons is not None:
                buttons.gamepad = gamepad
            sources = {s.fd: (s, s.read) for s in (buttons, touchpad, gamepad) if s is not None}
            if gamepad is not None:
                sources[gamepad.ui_fd] = (gamepad, gamepad.read_ui)
            if not sources:
                time.sleep(0.5)
                continue
            for fd in select.select(list(sources), [], [], 0.1)[0]:
                src, read = sources[fd]
                try:
                    read()
                except BlockingIOError:
                    pass
                except OSError as e:
                    log(f"{type(src).__name__.lower()}: closed: {e}")
                    if src is buttons:
                        src.release()
                        buttons = None
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                    elif src is touchpad:
                        touchpad = None
                        try:
                            os.close(fd)
                        except OSError:
                            pass
                    elif src is gamepad:
                        gamepad.close()
                        gamepad = None
                    break  # the fd map is stale now
            if touchpad is not None:
                touchpad.tick()
            if buttons is not None:
                buttons.tick()
    finally:
        if gamepad is not None:
            gamepad.close()


if __name__ == "__main__":
    import signal

    def _stop(*_):
        raise SystemExit(0)  # runs main()'s cleanup: the real gamepad comes back

    signal.signal(signal.SIGTERM, _stop)
    main()
