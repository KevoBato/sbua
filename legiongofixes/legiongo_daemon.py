#!/usr/bin/env python3
"""Legion Go Fixes daemon (original Lenovo Legion Go, controller USB 17ef:61eb).

Settings button: the kernel driver doesn't turn it into an input event; it
only shows up in the controller's vendor HID state report (hidraw, usage
page 0xFFA0, report starting 04 3c 74, byte 18 bit 0x40). It is sent as F1
on the "Legion Controller Keyboard", which opens the F1 desktop or file
manager.

Touchpad: the right controller's touchpad reports itself as a small
touchscreen (absolute X/Y 0-1024), so the desktop maps it onto the whole
screen and shows no cursor. It is grabbed and turned into mouse input on the
"Legion Controller Mouse": slide to move, tap or press the pad for left
click, touch and hold without moving for right click.

Both are injected by writing to the controller's own keyboard and mouse
evdev nodes. The gamepad is left alone.
"""
import fcntl
import glob
import os
import select
import struct
import time

VENDOR_ID, PRODUCT_ID = "17EF", "61EB"
KEYBOARD = "Legion Controller  Keyboard"
MOUSE = "Legion Controller  Mouse"
TOUCHPAD = "Legion Controller  Touchpad"

EV_SYN, EV_KEY, EV_REL, EV_ABS = 0, 1, 2, 3
SYN_REPORT = 0
KEY_F1 = 59
BTN_LEFT, BTN_RIGHT, BTN_0, BTN_TOUCH = 272, 273, 256, 330
REL_X, REL_Y = 0, 1
ABS_X, ABS_Y = 0, 1
EVIOCGRAB = 0x40044590
EVENT = struct.Struct("llHHi")

STATE_REPORT = b"\x04\x3c\x74"  # replies to settings commands also use report id 0x04
SETTINGS_BYTE, SETTINGS_BIT = 18, 0x40

SPEED = 1.5       # screen pixels per touchpad unit; the Mouse device has a flat
                  # acceleration profile in labwc's rc.xml (legiongo_setup.py)
TAP_TIME = 0.25   # a touch shorter than this, without moving, is a left click
HOLD_TIME = 0.6   # a touch held this long, without moving, is a right click
MOVE_SLOP = 40    # touchpad units of movement that still count as "not moving"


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


class SettingsButton:
    def __init__(self, fd):
        self.fd, self.pressed = fd, False

    def read(self):
        data = os.read(self.fd, 64)
        if not data:
            raise OSError("controller gone")
        if len(data) <= SETTINGS_BYTE or data[:3] != STATE_REPORT:
            return
        pressed = bool(data[SETTINGS_BYTE] & SETTINGS_BIT)
        if pressed != self.pressed:
            self.pressed = pressed
            inject(KEYBOARD, [(EV_KEY, KEY_F1, int(pressed))])

    def release(self):
        if self.pressed:
            self.pressed = False
            inject(KEYBOARD, [(EV_KEY, KEY_F1, 0)])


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
                    if self.pad_pressed:
                        # the pad's release is not always reported: lifting the
                        # finger ends the press, so the button can't stay down
                        self.pad_pressed = False
                        inject(MOUSE, [(EV_KEY, BTN_LEFT, 0)])
                    self.touching = False
            elif etype == EV_KEY and code == BTN_0:
                # the pad pressed down
                if bool(value) != self.pad_pressed:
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


def open_settings_button():
    path = find_hidraw()
    if not path:
        return None
    log(f"settings button: reading {path}")
    return SettingsButton(os.open(path, os.O_RDONLY | os.O_NONBLOCK))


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


def main():
    button = touchpad = None
    last_scan = 0.0
    while True:
        now = time.time()
        if (button is None or touchpad is None) and now - last_scan > 2:
            last_scan = now
            if button is None:
                button = open_settings_button()
            if touchpad is None:
                touchpad = open_touchpad()
        sources = {s.fd: s for s in (button, touchpad) if s is not None}
        if not sources:
            time.sleep(0.5)
            continue
        # wake only for input, or a hold that may become a right click
        timeout = 0.1 if touchpad is not None and touchpad.touching else None
        if timeout is None and (button is None or touchpad is None):
            timeout = 2
        for fd in select.select(list(sources), [], [], timeout)[0]:
            src = sources[fd]
            try:
                src.read()
            except BlockingIOError:
                pass
            except OSError as e:
                log(f"{type(src).__name__.lower()}: closed: {e}")
                if src is button:
                    src.release()
                    button = None
                else:
                    touchpad = None
                try:
                    os.close(fd)
                except OSError:
                    pass
        if touchpad is not None:
            touchpad.tick()


if __name__ == "__main__":
    main()
