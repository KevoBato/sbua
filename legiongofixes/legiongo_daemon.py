#!/usr/bin/env python3
"""Legion Go Fixes daemon (original Lenovo Legion Go, controller USB 17ef:61eb).

Buttons: the kernel driver doesn't turn these into input events; they only
show up in the controller's vendor HID report (hidraw, usage page 0xFFA0,
report id 0x04, byte 18).
  Legion button   (left,  bit 0x80) -> BTN_MODE on the "Lenovo Legion Go" gamepad (the hotkey)
  Settings button (right, bit 0x40) -> KEY_F1 on the "Legion Controller Keyboard" (F1 desktop)

Touchpad: the right controller's touchpad reports itself as a small
touchscreen (absolute X/Y 0-1024), so the desktop maps it onto the whole
screen and shows no cursor. This grabs it and turns it into mouse input on
the "Legion Controller Mouse": slide to move, tap or press the pad for left
click, touch and hold without moving for right click.

Events are injected by writing them to the controller's own evdev nodes, so
ES, emulators and the desktop see them as coming from the controller.
"""
import fcntl
import glob
import os
import select
import struct
import time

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

SPEED = 1.5       # screen pixels per touchpad unit; the Mouse device has a flat
                  # acceleration profile in labwc's rc.xml (legiongo_setup.py)
TAP_TIME = 0.25   # a touch shorter than this, without moving, is a left click
HOLD_TIME = 0.6   # a touch held this long, without moving, is a right click
MOVE_SLOP = 20    # touchpad units of movement that still count as "not moving"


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


class Buttons:
    def __init__(self, fd):
        self.fd, self.state = fd, 0

    def read(self):
        data = os.read(self.fd, 64)
        if not data:
            raise OSError("controller gone")
        if len(data) < 19 or data[0] != 0x04:
            return
        new = data[18] & 0xC0
        changed = new ^ self.state
        for bit, name, code in BUTTONS:
            if changed & bit:
                inject(name, [(EV_KEY, code, 1 if new & bit else 0)])
        self.state = new

    def release(self):
        for bit, name, code in BUTTONS:
            if self.state & bit:
                inject(name, [(EV_KEY, code, 0)])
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


def main():
    buttons = touchpad = None
    last_scan = 0.0
    while True:
        now = time.time()
        if (buttons is None or touchpad is None) and now - last_scan > 2:
            last_scan = now
            if buttons is None:
                buttons = open_buttons()
            if touchpad is None:
                touchpad = open_touchpad()
        sources = {s.fd: s for s in (buttons, touchpad) if s is not None}
        if not sources:
            time.sleep(0.5)
            continue
        for fd in select.select(list(sources), [], [], 0.1)[0]:
            src = sources[fd]
            try:
                src.read()
            except BlockingIOError:
                pass
            except OSError as e:
                log(f"{type(src).__name__.lower()}: closed: {e}")
                if isinstance(src, Buttons):
                    src.release()
                    buttons = None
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
