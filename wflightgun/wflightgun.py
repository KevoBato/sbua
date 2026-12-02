#!/usr/bin/env python3
"""WonderFitter M17 / M416 lightgun driver for Batocera.

- Connects the guns over BLE (service FFF0) and answers their auth challenge.
- Tracks the gun's IR dot with the "WF IR" camera of the Vision Tracker.
- Exposes each gun as an absolute mouse that Batocera treats as a lightgun.

State for the calibration tool is written to /tmp/wflightgun.state (JSON).
Send SIGHUP to reload the config after calibrating.
"""
import asyncio
import json
import logging
import os
import signal
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "pylib"))
sys.path.insert(0, HERE)

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from evdev import AbsInfo, UInput, ecodes as e  # noqa: E402
from bleak import BleakClient, BleakScanner  # noqa: E402

import v4l2cap  # noqa: E402

CONF_DIR = "/userdata/system/configs/wflightgun"
CONF_FILE = os.path.join(CONF_DIR, "config.json")
STATE_FILE = "/tmp/wflightgun.state"
PY_PIDFILE = "/var/run/wflightgun-driver.pid"

SERVICE = "0000fff0-0000-1000-8000-00805f9b34fb"
NOTIFY = "0000fff1-0000-1000-8000-00805f9b34fb"
WRITE = "0000fff2-0000-1000-8000-00805f9b34fb"
KEY = b"qingfengluan"
ABS_MAX = 65535

DEFAULT_CONF = {
    "guns": ["Pistol M17", "Rifle M416"],   # BLE names, one virtual gun each
    "ir_camera": "WF IR",
    "camera_fps": 60,
    "detector": {"min_area": 5, "max_area": 10000, "threshold": 180},
    "smoothing": 0.5,                        # 0 = none, 0.9 = heavy
    # IR-camera pixel coords of the four calibration targets, TL, TR, BR, BL
    "calibration": None,
    # where those targets sit on screen, as fractions of width/height
    "targets": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]],
    "buttons": {"trigger": "left", "f1": "right", "f2": "middle", "magazine_out": "right"},
    # N quick magazine flicks (out + back in). The gun sends no trigger
    # pulls while the magazine is out. RetroArch gun mapping on Batocera:
    # middle = Start, mouse button 4 (BTN_SIDE) = Select/Coin.
    "gestures": {"2": "coin", "3": "start", "4": "exit"},
    "gesture_window_ms": 1000,
    "coin_buttons": ["side", "1"],
    "start_buttons": ["middle"],
    "offscreen_after_ms": 150,
}

BTN = {"left": e.BTN_LEFT, "right": e.BTN_RIGHT, "middle": e.BTN_MIDDLE,
       "side": e.BTN_SIDE, "extra": e.BTN_EXTRA,
       "1": e.BTN_1, "2": e.BTN_2, "3": e.BTN_3}

log = logging.getLogger("wflightgun")


# --------------------------------------------------------------------------
def load_conf():
    conf = json.loads(json.dumps(DEFAULT_CONF))
    try:
        with open(CONF_FILE) as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(conf.get(k), dict):
                conf[k].update(v)
            else:
                conf[k] = v
    except FileNotFoundError:
        os.makedirs(CONF_DIR, exist_ok=True)
        with open(CONF_FILE, "w") as f:
            json.dump(conf, f, indent=2)
    except Exception as ex:  # keep running on a broken file
        log.error("config error %s, using defaults", ex)
    return conf


# --------------------------------------------------------------------------
def auth_reply(pkt):
    """Answer the gun's 0x5A challenge (BluetoothDecryptor.GetResponse)."""
    d = []
    for b in pkt[1:5]:
        for k in reversed(KEY):
            b = ((b >> 1) | (b << 7)) & 0xFF
            b ^= k
        d.append(b)
    chk = (pkt[0] + sum(d)) & 0xFF
    return bytes([0x5A, *d, chk, 0x5D])


# --------------------------------------------------------------------------
class Tracker(threading.Thread):
    """Reads the IR camera and keeps the latest dot position."""

    def __init__(self, conf):
        super().__init__(daemon=True)
        self.conf = conf
        self.lock = threading.Lock()
        self.raw = None          # (x, y) in camera pixels
        self.raw_t = 0.0
        self.fps = 0.0
        self.ok = False
        self.stop = False

    def detect(self, gray):
        d = self.conf["detector"]
        k = max(3, int(d["min_area"] ** 0.5) // 2) | 1
        k = min(k, 5)
        blur = cv2.GaussianBlur(gray, (k, k), 0)
        _, th = cv2.threshold(blur, d["threshold"], 255, cv2.THRESH_BINARY)
        ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        th = cv2.morphologyEx(th, cv2.MORPH_OPEN, ker)
        th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, ker)
        if th.mean() / 255.0 > 0.85:
            return None
        cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best, best_b = None, -1
        for c in cnts:
            a = cv2.contourArea(c)
            if not (d["min_area"] < a < d["max_area"]):
                continue
            x, y, w, h = cv2.boundingRect(c)
            b = float(gray[y:y + h, x:x + w].mean())
            m = cv2.moments(c)
            if m["m00"]:
                cx, cy = m["m10"] / m["m00"], m["m01"] / m["m00"]
            else:
                cx, cy = x + w / 2, y + h / 2
            if b > best_b:
                best, best_b = (cx, cy), b
        return best

    def run(self):
        while not self.stop:
            dev = v4l2cap.find_device(self.conf["ir_camera"])
            if not dev:
                self.ok = False
                time.sleep(2)
                continue
            try:
                cam = v4l2cap.Camera(dev, 640, 480, self.conf["camera_fps"])
            except OSError as ex:
                log.warning("camera open failed: %s", ex)
                time.sleep(2)
                continue
            log.info("IR camera on %s", dev)
            self.ok = True
            n, t0, misses = 0, time.time(), 0
            while not self.stop:
                g = cam.read_gray(1.0)
                if g is None:
                    misses += 1
                    if misses > 5:
                        break
                    continue
                misses = 0
                p = self.detect(g)
                now = time.time()
                if p is not None:
                    with self.lock:
                        self.raw, self.raw_t = p, now
                n += 1
                if now - t0 >= 1:
                    self.fps, n, t0 = n / (now - t0), 0, now
            cam.close()
            self.ok = False
            log.warning("IR camera lost, retrying")
            time.sleep(1)

    def latest(self):
        with self.lock:
            return self.raw, self.raw_t


# --------------------------------------------------------------------------
class VirtualGun:
    def __init__(self, index):
        self.name = f"WonderFitter Lightgun {index}"
        cap = {
            e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE, e.BTN_SIDE, e.BTN_EXTRA,
                       e.BTN_1, e.BTN_2, e.BTN_3],
            e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, ABS_MAX, 0, 0, 0)),
                       (e.ABS_Y, AbsInfo(0, 0, ABS_MAX, 0, 0, 0))],
        }
        self.ui = UInput(cap, name=self.name, vendor=0x1871, product=0x2a49 + index, version=1)
        self.pos = None

    def move(self, x, y):
        x, y = int(min(max(x, 0), 1) * ABS_MAX), int(min(max(y, 0), 1) * ABS_MAX)
        if (x, y) != self.pos:
            self.pos = (x, y)
            self.ui.write(e.EV_ABS, e.ABS_X, x)
            self.ui.write(e.EV_ABS, e.ABS_Y, y)
            self.ui.syn()

    def offscreen(self):
        # many games treat an edge position as "aiming off screen" (reload)
        self.move(0.0, 0.0)

    async def click(self, code, hold=0.04):
        self.ui.write(e.EV_KEY, code, 1)
        self.ui.syn()
        await asyncio.sleep(hold)
        self.ui.write(e.EV_KEY, code, 0)
        self.ui.syn()

    async def chord(self, codes, hold=0.1):
        for c in codes:
            self.ui.write(e.EV_KEY, c, 1)
        self.ui.syn()
        await asyncio.sleep(hold)
        for c in codes:
            self.ui.write(e.EV_KEY, c, 0)
        self.ui.syn()

    def close(self):
        self.ui.close()


# --------------------------------------------------------------------------
class GunLink:
    """One BLE gun: connect, auth, keepalive, parse events."""

    def __init__(self, app, name, index):
        self.app, self.name, self.index = app, name, index
        self.vgun = None
        self.connected = False
        self.battery = None
        self.shots = 0
        self.mac = None
        self.version = None
        self.last_shot_id = None
        self.client = None
        self.mag_out = False
        self.flicks = 0
        self.flick_task = None
        self.found = asyncio.Queue()

    async def write(self, data):
        if isinstance(data, str):
            data = data.encode()
        try:
            await self.client.write_gatt_char(WRITE, data, response=False)
        except Exception as ex:
            log.debug("%s write failed: %s", self.name, ex)

    def on_notify(self, _char, data: bytearray):
        b = bytes(data)
        loop = asyncio.get_event_loop()
        if len(b) in (27, 39):
            return
        if len(b) == 2:
            if b in (b"f1", b"f2"):
                log.info("%s function key %s", self.name, b.decode())
            if b == b"f1":
                loop.create_task(self.button("f1"))
            elif b == b"f2":
                loop.create_task(self.button("f2"))
            elif b[1] == 0x0A:
                self.battery = b[0]
            return
        if b[:1] == b"{" and b.rstrip().endswith(b"}"):
            s = b.decode(errors="ignore").strip()
            if s.startswith("{V"):
                self.version = s
            elif ":" in s:
                self.mac = s
            return
        h = b[0]
        if h == 0x5A and len(b) >= 5:
            loop.create_task(self.write(auth_reply(b)))
            log.info("%s auth challenge answered", self.name)
        elif h == 0x5B and len(b) >= 5:
            if b[1] != self.last_shot_id:
                self.last_shot_id = b[1]
                loop.create_task(self.shot(((b[0] + b[1] + b[2] + b[3]) & 0xFF) == b[4]))
        elif h == 0x5C and len(b) >= 2:
            log.info("%s magazine %s", self.name, "out" if b[1] == 0 else "in")
            if b[1] == 0 and not self.mag_out:
                self.mag_out = True
                if self.flick_task:
                    self.flick_task.cancel()
                    self.flick_task = None
                loop.create_task(self.button("magazine_out"))
            elif b[1] == 1 and self.mag_out:
                self.mag_out = False
                self.flicks += 1
                self.flick_task = loop.create_task(self.flick_wait())
        elif h == 0x60 and len(b) >= 2:
            log.info("%s chamber %s", self.name, "loaded" if b[1] == 1 else "empty")
            loop.create_task(self.button("chambered" if b[1] == 1 else "chamber_empty"))
        elif h != 0x5E:
            log.debug("%s pkt %s", self.name, b.hex())

    async def shot(self, valid):
        self.shots += 1
        self.app.last_shot = {"gun": self.name, "n": self.shots, "t": time.time()}
        if valid:
            await self.write("I")
        code = BTN.get(self.app.conf["buttons"].get("trigger", "left"))
        if code and self.vgun and not self.app.calibrating:
            self.app.update_position(self.vgun, force=True)
            await self.vgun.click(code)

    async def flick_wait(self):
        """After the magazine goes back in, wait to see if another flick follows."""
        try:
            await asyncio.sleep(self.app.conf.get("gesture_window_ms", 1000) / 1000.0)
        except asyncio.CancelledError:
            return
        n, self.flicks, self.flick_task = self.flicks, 0, None
        await self.gesture(n)

    async def gesture(self, shots):
        if shots < 2 or not self.vgun or self.app.calibrating:
            return
        g = self.app.conf.get("gestures", {})
        action = g.get(str(min(shots, max(int(k) for k in g) if g else shots)))
        log.info("%s gesture %d flicks -> %s", self.name, shots, action)
        if action == "coin":
            await self.vgun.chord([BTN[b] for b in self.app.conf.get("coin_buttons", ["side"]) if b in BTN])
        elif action == "start":
            await self.vgun.chord([BTN[b] for b in self.app.conf.get("start_buttons", ["middle"]) if b in BTN])
        elif action == "exit":
            proc = await asyncio.create_subprocess_exec(
                "batocera-es-swissknife", "--emukill",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await proc.wait()

    async def button(self, which):
        code = BTN.get(self.app.conf["buttons"].get(which, ""))
        if code and self.vgun and not self.app.calibrating:
            await self.vgun.click(code, 0.08)

    async def run(self):
        """Wait for the shared scanner to find this gun, then hold the link."""
        while True:
            dev = await self.found.get()
            try:
                log.info("%s found at %s, connecting", self.name, dev.address)
                disc = asyncio.Event()
                async with self.app.ble_lock:   # BlueZ: one scan/connect at a time
                    c = BleakClient(dev, disconnected_callback=lambda _c: disc.set(), timeout=30)
                    await c.connect()
                try:
                    self.client = c
                    await c.start_notify(NOTIFY, self.on_notify)
                    self.vgun = VirtualGun(self.index)
                    self.connected = True
                    log.info("%s connected", self.name)
                    await asyncio.sleep(0.3)
                    for cmd in ("I", "M", "V", "b", "b", "1"):
                        await self.write(cmd)
                        await asyncio.sleep(0.3)
                    while not disc.is_set():
                        await self.write("b")  # battery request = keepalive
                        try:
                            await asyncio.wait_for(disc.wait(), 1.0)
                        except asyncio.TimeoutError:
                            pass
                finally:
                    try:
                        await c.disconnect()
                    except Exception:
                        pass
            except Exception as ex:
                log.warning("%s: %s", self.name, ex)
            finally:
                if self.connected:
                    log.info("%s disconnected", self.name)
                self.connected = False
                self.client = None
                if self.vgun:
                    self.vgun.close()
                    self.vgun = None
            await asyncio.sleep(1)


# --------------------------------------------------------------------------
class App:
    def __init__(self):
        self.conf = load_conf()
        self.H = None
        self.calibrating = False
        self.last_shot = None
        self.smooth = None
        self.tracker = Tracker(self.conf)
        self.ble_lock = asyncio.Lock()
        self.links = []
        self.reload()

    def reload(self):
        new = load_conf()
        self.conf.clear()
        self.conf.update(new)
        cal = self.conf.get("calibration")
        if cal and len(cal) == 4:
            self.H = cv2.getPerspectiveTransform(np.float32(cal), np.float32(self.conf["targets"]))
            log.info("calibration loaded")
        else:
            self.H = None
            log.warning("not calibrated yet - run the calibration tool")
        self.calibrating = os.path.exists("/tmp/wflightgun.calibrating")

    def to_screen(self, p):
        if self.H is None:  # uncalibrated: rough direct mapping
            return p[0] / 640.0, p[1] / 480.0
        v = self.H @ np.array([p[0], p[1], 1.0])
        return v[0] / v[2], v[1] / v[2]

    def update_position(self, vgun, force=False):
        p, t = self.tracker.latest()
        if p is None:
            return
        if time.time() - t > self.conf["offscreen_after_ms"] / 1000.0:
            if force:
                vgun.offscreen()
            return
        x, y = self.to_screen(p)
        a = float(self.conf.get("smoothing", 0))
        if self.smooth is None or force or a <= 0:
            self.smooth = (x, y)
        else:
            self.smooth = (a * self.smooth[0] + (1 - a) * x, a * self.smooth[1] + (1 - a) * y)
        vgun.move(*self.smooth)

    def write_state(self):
        p, t = self.tracker.latest()
        st = {
            "t": time.time(),
            "camera_ok": self.tracker.ok,
            "camera_fps": round(self.tracker.fps, 1),
            "raw": p if p is not None and time.time() - t < 0.15 else None,
            "calibrated": self.H is not None,
            "last_shot": self.last_shot,
            "guns": [{"name": l.name, "connected": l.connected, "battery": l.battery,
                      "shots": l.shots, "version": l.version} for l in self.links],
        }
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f)
        os.replace(tmp, STATE_FILE)

    async def pointer_loop(self):
        n = 0
        while True:
            self.calibrating = os.path.exists("/tmp/wflightgun.calibrating")
            # all connected guns share the one tracked dot
            for l in self.links:
                if l.vgun and not self.calibrating:
                    self.update_position(l.vgun)
            n += 1
            if n % 3 == 0:
                try:
                    self.write_state()
                except OSError:
                    pass
            await asyncio.sleep(1 / 120)

    async def scan_loop(self):
        """One scanner for all guns; hands each found gun to its link."""
        while True:
            waiting = {l.name.lower(): l for l in self.links
                       if not l.connected and l.client is None and l.found.empty()}
            if not waiting:
                await asyncio.sleep(1)
                continue
            hit = asyncio.Event()
            matches = {}

            def cb(d, ad):
                n = (ad.local_name or d.name or "").strip().lower()
                if n in waiting and n not in matches:
                    matches[n] = d
                    hit.set()
            try:
                async with self.ble_lock:
                    async with BleakScanner(detection_callback=cb):
                        try:
                            await asyncio.wait_for(hit.wait(), 8)
                            await asyncio.sleep(0.5)  # catch a second gun nearby
                        except asyncio.TimeoutError:
                            pass
            except Exception as ex:
                log.warning("scan: %s", ex)
                await asyncio.sleep(3)
                continue
            for n, d in matches.items():
                waiting[n].found.put_nowait(d)
            await asyncio.sleep(0.5 if matches else 2)

    async def main(self):
        with open(PY_PIDFILE, "w") as f:
            f.write(str(os.getpid()))
        self.tracker.start()
        for i, name in enumerate(self.conf["guns"], 1):
            self.links.append(GunLink(self, name, i))
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGHUP, self.reload)
        stop = asyncio.Event()
        loop.add_signal_handler(signal.SIGTERM, stop.set)
        loop.add_signal_handler(signal.SIGINT, stop.set)
        tasks = [asyncio.create_task(l.run()) for l in self.links]
        tasks.append(asyncio.create_task(self.pointer_loop()))
        tasks.append(asyncio.create_task(self.scan_loop()))
        await stop.wait()
        log.info("stopping, disconnecting guns")
        # disconnect cleanly first: a gun dropped mid-link can refuse new
        # connections until it is power-cycled (seen with the M416)
        clients = [l.client for l in self.links if l.client is not None]
        if clients:
            await asyncio.wait([asyncio.create_task(c.disconnect()) for c in clients], timeout=4)
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tracker.stop = True
        for l in self.links:
            if l.vgun:
                l.vgun.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG if ("-v" in sys.argv or os.path.exists(CONF_DIR + "/debug")) else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("bleak", "PIL", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    asyncio.run(App().main())
