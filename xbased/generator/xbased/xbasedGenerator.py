from __future__ import annotations

import os
from pathlib import Path

from ... import Command
from ...controller import generate_sdl_game_controller_config
from ..Generator import Generator

_LAUNCHER = '/userdata/system/add-ons/xbased/launcher'
_IMAGES = ('.iso', '.xiso', '.chd')

# Started by EmulationStation on Wayland (Batocera's x86-64-v3 image), where
# xbased's X11 frame window runs through XWayland and its game window didn't
# get the focus, so xbased muted the game as one in the background (only its
# menu sound was heard):
# - frame=0: the game in its own window, as xemu's is
# - mutebg=0: the game's sound on even when its window isn't in front
# The Xorg images weren't affected, so there nothing changes.
def es_options() -> list[str]:
    if 'WAYLAND_DISPLAY' in os.environ:
        return ['fullscreen=1', 'frame=0', 'mutebg=0']
    return ['fullscreen=1']


def game_path(rom) -> Path:
    """A disc image, or a folder with default.xbe (a .squashfs game is a folder)."""
    rom = Path(rom)
    if rom.is_dir() and not (rom / 'default.xbe').exists():
        for ext in _IMAGES:
            found = sorted(rom.rglob(f'*{ext}'))
            if found:
                return found[0]
    return rom


def options(config) -> list[str]:
    """es_options(), then each batocera.conf key xbased_<option> (the ES options
    in es_features_xbased.cfg, or set by hand) as xbased's <option>=<value>."""
    opts = es_options()
    for key in sorted(config):
        if isinstance(key, str) and key.startswith('xbased_') and len(key) > 7 and key not in _ES_ONLY:
            value = str(config.get(key, '') or '').strip()
            if value:
                opts.append(f'{key[7:]}={value}')
    return opts


def game_ratio(get) -> float:
    """The picture's shape, for Batocera's bezels: 16:9 when it's set to 16:9 or
    stretched, or left to the game with the console set to widescreen."""
    aspect = get('xbased_aspect') or 'auto'
    if aspect in ('16:9', 'stretch') or (aspect == 'auto' and get('xbased_widescreen') == '1'):
        return 16 / 9
    return 4 / 3


# The players' controllers, from EmulationStation (Batocera's xemu sets its
# ports the same way): xbased.ini's pad.p1 to pad.p4, as xbased reads them
# only from there. padK is the K-th controller plugged in, in SDL's order,
# which is the controller index Batocera gives each player's pad. A port no
# player has gets "auto" (a controller plugged in later), or "none" when
# "auto" would give it a pad a player already has.
# CONTROLLERS > PORTS FROM EMULATIONSTATION > Off leaves them to xbased's
# own Controls screen.
_INI = '/userdata/system/configs/xbased/xbased.ini'
_ES_ONLY = ('xbased_es_controllers',)


def player_ports(controllers) -> dict[str, str]:
    if isinstance(controllers, dict):
        controllers = list(controllers.values())
    pads = [c for c in controllers or [] if getattr(c, 'type', 'joystick') != 'keyboard']
    pads.sort(key=lambda c: int(getattr(c, 'player_number', None) or getattr(c, 'player', 0) or 0))
    ports: dict[str, str] = {}
    used: set[int] = set()
    for n, pad in enumerate(pads[:4], start=1):
        try:
            index = int(pad.index)
        except (AttributeError, TypeError, ValueError):
            continue
        if 0 <= index < 4:
            ports[f'pad.p{n}'] = f'pad{index + 1}'
            used.add(index)
    for n in range(1, 5):
        ports.setdefault(f'pad.p{n}', 'none' if n - 1 in used else 'auto')
    return ports


def set_ini(values: dict[str, str], path: str = _INI) -> None:
    """Sets key=value lines in xbased.ini, keeping the rest as it is."""
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    todo = dict(values)
    new = []
    for line in lines:
        key = line.split('=', 1)[0].strip()
        if key in todo:
            new.append(f'{key}={todo.pop(key)}')
        else:
            new.append(line)
    new += [f'{k}={v}' for k, v in todo.items()]
    if new != lines:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            f.write('\n'.join(new) + '\n')
        os.replace(path + '.tmp', path)


def configure_ports(get, controllers) -> None:
    if (get('xbased_es_controllers') or '1') not in ('0', 'false'):
        set_ini(player_ports(controllers))


# configgen generator for xbased (Batocera 43 and earlier; 44 and later use
# the batocera-launch emulator in launch/). BUA's usercustomize.py hook adds
# add-ons/*/generator to configgen.generators, and configgen finds this as
# xbased.xbasedGenerator.XbasedGenerator. It starts xbased through the add-on's
# launcher, which keeps xbased's settings, saves and states in
# /userdata/system/configs/xbased.
class XbasedGenerator(Generator):

    def generate(self, system, rom, playersControllers, metadata, guns, wheels, gameResolution):
        configure_ports(system.config.get, playersControllers)
        return Command.Command(
            array=[_LAUNCHER, str(game_path(rom)), *options(system.config)],
            env={
                'SDL_JOYSTICK_HIDAPI': '0',
                'SDL_GAMECONTROLLERCONFIG': generate_sdl_game_controller_config(playersControllers),
            },
        )

    def getInGameRatio(self, config, gameResolution, rom):
        return game_ratio(config.get)

    def getHotkeysContext(self):
        return {
            'name': 'xbased',
            'keys': {
                'exit': ['KEY_LEFTALT', 'KEY_F4'],
                'menu': 'KEY_F1',
                'pause': 'KEY_F2',
                'save_state': 'KEY_F5',
                'restore_state': 'KEY_F8',
                'fastforward': 'KEY_TAB',
            },
        }
