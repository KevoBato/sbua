#!/usr/bin/env python3
"""Full-screen calibration for the WonderFitter lightgun driver.

Shoot the four targets, then a live crosshair test runs. Any key, gamepad
button or 20 s of no shots exits. The result is saved to the driver config.
"""
import json
import os
import signal
import sys
import time

os.environ.setdefault("DISPLAY", ":0")
os.environ.setdefault("SDL_VIDEO_X11_NET_WM_BYPASS_COMPOSITOR", "0")
import pygame  # noqa: E402

CONF_FILE = "/userdata/system/configs/wflightgun/config.json"
STATE_FILE = "/tmp/wflightgun.state"
FLAG = "/tmp/wflightgun.calibrating"


def state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def reload_driver():
    # HUP only the python driver, never the service's respawn loop
    try:
        with open("/var/run/wflightgun-driver.pid") as f:
            os.kill(int(f.read().strip()), signal.SIGHUP)
    except (OSError, ValueError):
        pass


def main():
    with open(CONF_FILE) as f:
        conf = json.load(f)
    targets = conf.get("targets") or [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]

    pygame.init()
    pygame.joystick.init()
    joys = [pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())]
    scr = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
    pygame.mouse.set_visible(False)
    W, H = scr.get_size()
    font = pygame.font.Font(None, max(32, H // 22))
    small = pygame.font.Font(None, max(24, H // 34))
    clock = pygame.time.Clock()

    def quit_requested():
        for ev in pygame.event.get():
            if ev.type in (pygame.QUIT, pygame.KEYDOWN, pygame.JOYBUTTONDOWN):
                return True
        return False

    def text(s, y, f=font, col=(255, 255, 255)):
        img = f.render(s, True, col)
        scr.blit(img, img.get_rect(center=(W // 2, y)))

    def target(px, py, col):
        r = max(20, H // 25)
        pygame.draw.circle(scr, col, (px, py), r, 4)
        pygame.draw.circle(scr, col, (px, py), r // 3, 0)
        pygame.draw.line(scr, col, (px - 2 * r, py), (px + 2 * r, py), 2)
        pygame.draw.line(scr, col, (px, py - 2 * r), (px, py + 2 * r), 2)

    open(FLAG, "w").close()
    points = []
    try:
        st = state()
        last_n = (st.get("last_shot") or {}).get("n")
        last_t = (st.get("last_shot") or {}).get("t", 0)
        i = 0
        while i < 4:
            if quit_requested():
                return 1
            st = state()
            scr.fill((0, 0, 0))
            guns = ", ".join(f"{g['name']}{' (connected)' if g['connected'] else ''}" for g in st.get("guns", []))
            text("WonderFitter lightgun calibration", H * 0.35)
            text(f"Aim at target {i + 1} of 4 and pull the trigger", H * 0.45)
            ok = "camera OK" if st.get("camera_ok") else "camera NOT found"
            dot = "IR dot seen" if st.get("raw") else "no IR dot"
            text(f"{ok}  |  {dot}  |  {guns or 'no guns'}", H * 0.55, small, (180, 180, 180))
            text("press any key / pad button to cancel", H * 0.62, small, (120, 120, 120))
            tx, ty = int(targets[i][0] * W), int(targets[i][1] * H)
            target(tx, ty, (255, 60, 60))
            pygame.display.flip()
            shot = st.get("last_shot") or {}
            if shot.get("t", 0) > last_t and (shot.get("n") != last_n or shot.get("t") != last_t):
                last_n, last_t = shot.get("n"), shot.get("t")
                if st.get("raw"):
                    points.append(st["raw"])
                    i += 1
                    scr.fill((0, 80, 0))
                    pygame.display.flip()
                    time.sleep(0.4)
                else:
                    scr.fill((90, 0, 0))
                    text("No IR dot seen - move the tracker so it sees the whole screen", H / 2)
                    pygame.display.flip()
                    time.sleep(1.2)
            clock.tick(60)

        conf["calibration"] = points
        conf["targets"] = targets
        with open(CONF_FILE, "w") as f:
            json.dump(conf, f, indent=2)
    finally:
        try:
            os.remove(FLAG)
        except OSError:
            pass
        reload_driver()

    # ---- live test with the calibrated mapping --------------------------
    import numpy as np
    import cv2
    Hm = cv2.getPerspectiveTransform(np.float32(points), np.float32(targets))
    end = time.time() + 20
    last_t = (state().get("last_shot") or {}).get("t", 0)
    hits = []
    while time.time() < end:
        if quit_requested():
            break
        st = state()
        scr.fill((10, 10, 30))
        text("Calibrated! Shoot anywhere to test. Any key / pad button exits.", H * 0.08, small)
        for (hx, hy) in hits[-10:]:
            pygame.draw.circle(scr, (255, 200, 0), (hx, hy), 8)
        if st.get("raw"):
            v = Hm @ np.array([st["raw"][0], st["raw"][1], 1.0])
            x, y = int(v[0] / v[2] * W), int(v[1] / v[2] * H)
            pygame.draw.circle(scr, (0, 255, 0), (x, y), 14, 3)
            pygame.draw.line(scr, (0, 255, 0), (x - 24, y), (x + 24, y), 2)
            pygame.draw.line(scr, (0, 255, 0), (x, y - 24), (x, y + 24), 2)
            shot = st.get("last_shot") or {}
            if shot.get("t", 0) > last_t:
                last_t = shot["t"]
                hits.append((x, y))
                end = time.time() + 20
        pygame.display.flip()
        clock.tick(60)
    pygame.quit()
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    sys.exit(main())
