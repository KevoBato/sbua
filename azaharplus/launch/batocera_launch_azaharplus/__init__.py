from __future__ import annotations

import os
from typing import TYPE_CHECKING

from batocera_common.configparser import CaseSensitiveRawConfigParser
from batocera_common.dataclasses import cached_dataclass, cached_property
from batocera_common.paths import CONFIGS, SCREENSHOTS
from batocera_launch.emulators.azahar import Azahar

if TYPE_CHECKING:
    from pathlib import Path

    from batocera_launch import Command, HotkeysContext

_INSTALL_DIR = '/userdata/system/add-ons/azaharplus'


def azaharplus_program() -> str:
    """AzaharPlus unpacked from its AppImage by the installer (it ends as soon
    as it closes; from the AppImage it took longer than Batocera waits when a
    game is stopped, so it was killed), or the AppImage an older install has."""
    if os.access(f'{_INSTALL_DIR}/app/AppRun', os.X_OK):
        return f'{_INSTALL_DIR}/app/AppRun'
    return f'{_INSTALL_DIR}/azahar.AppImage'


# batocera-launch emulator for AzaharPlus (Batocera 44 and later, which have no
# configgen). azaharplus.sh registers it as the "azaharplus" entry point.
#
# AzaharPlus is a fork of Azahar with the same qt-config.ini, so this reuses
# Batocera's own Azahar emulator (qt-config.ini, controllers, region, Vulkan
# GPU, es_features options) and only swaps the program and its folder:
# AzaharPlus reads /userdata/system/configs/azaharplus-emu (XDG_CONFIG_HOME/
# azaharplus-emu), not Azahar's azahar-emu, as the Batocera 43 generator has
# it, and keeps its data in /userdata/saves/3ds/azaharplus-emu.
@cached_dataclass
class AzaharPlus(Azahar):

    @cached_property
    def hotkeygen_context(self) -> HotkeysContext:
        return {
            'name': 'azaharplus',
            'keys': {
                'exit': ['KEY_LEFTALT', 'KEY_F4'],
                'menu': 'KEY_F4',
                'pause': 'KEY_F4',
                'reset': 'KEY_F6',
                'screen_layout': 'KEY_F10',
                'swap_screen': 'KEY_F9',
            },
        }

    @cached_property
    def config_dir(self) -> Path:
        return CONFIGS / 'azaharplus-emu'

    async def configure(self) -> Command:
        command = await super().configure()  # writes azaharplus-emu/qt-config.ini
        self._fix_ui_keys()
        command.args[0] = azaharplus_program()
        command.env['XDG_RUNTIME_DIR'] = self.saves_dir / 'azaharplus-emu'
        return command

    def _fix_ui_keys(self) -> None:
        # Batocera 44's Azahar writes these [UI] options under snake_case names
        # that neither Azahar nor AzaharPlus read. Write the names the program
        # uses (as the Batocera 43 generator did), so it starts without the
        # first-run pop-up, title bar or update check, and saves screenshots to
        # /userdata/screenshots.
        config_file = self.config_dir / 'qt-config.ini'
        config = CaseSensitiveRawConfigParser(strict=False)
        config.read(config_file)
        if not config.has_section('UI'):
            config.add_section('UI')
        for key, value in (
            ('displayTitleBars', 'false'),
            ('firstStart', 'false'),
            ('hideInactiveMouse', 'true'),
            ('calloutFlags', '1'),
            ('confirmClose', 'false'),
            (r'Paths\screenshotPath', str(SCREENSHOTS)),
            (r'Updater\check_for_update_on_start', 'false'),
        ):
            config.set('UI', key, value)
            config.set('UI', key + r'\default', 'false')
        with config_file.open('w') as fp:
            config.write(fp)
