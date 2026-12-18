"""Start FairShuffle when the user signs in to Windows (#173, a D14 pick). Off by default.

Windows starts every program named under the user's Run key at sign-in:
HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run. Writing there needs no admin
rights, touches only this user, and Windows' own Settings > Apps > Startup page lists the entry,
so the user can see and switch it off there too. The value is the quoted path of FairShuffle.exe.

Only the built FairShuffle.exe can start with Windows: from source the program is a Python
launcher, which Smart App Control may block and which would open a console window. The registry
is the record of whether it is on, so this never disagrees with Windows' own Startup page.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Protocol

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "FairShuffle"

log = logging.getLogger(__name__)


class Registry(Protocol):
    """The three calls this module makes on the Run key, so tests can pass a fake."""

    def read(self) -> str | None: ...
    def write(self, command: str) -> None: ...
    def delete(self) -> None: ...


class WindowsRegistry:
    """The real Run key under HKEY_CURRENT_USER."""

    def read(self) -> str | None:
        import winreg  # noqa: PLC0415  # Windows only

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, kind = winreg.QueryValueEx(key, VALUE_NAME)
        except OSError:
            return None
        return value if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) else None

    def write(self, command: str) -> None:
        import winreg  # noqa: PLC0415

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, command)

    def delete(self) -> None:
        import winreg  # noqa: PLC0415

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass  # already gone


def built_exe() -> Path | None:
    """FairShuffle.exe when this is the PyInstaller build on Windows, otherwise None."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable)


def command_for(exe: Path) -> str:
    return f'"{exe}"'


class StartWithWindows:
    """Reads and changes the Run key entry for one FairShuffle.exe."""

    def __init__(self, exe: Path | None = None, registry: Registry | None = None) -> None:
        self.exe = exe if exe is not None else built_exe()
        self._registry = registry if registry is not None else WindowsRegistry()

    @property
    def available(self) -> bool:
        return self.exe is not None

    def is_on(self) -> bool:
        """True when the Run key starts this FairShuffle.exe. An entry for a copy somewhere else
        (an older unzipped folder, say) counts as off, so turning it on points it here."""
        if self.exe is None:
            return False
        try:
            return self._registry.read() == command_for(self.exe)
        except OSError:
            return False

    def set_on(self, on: bool) -> bool:
        """Add or remove the entry. Returns False (and logs, without the path) when Windows
        refused, so the caller can show the box as it really is."""
        if self.exe is None:
            return False
        try:
            if on:
                self._registry.write(command_for(self.exe))
            else:
                self._registry.delete()
        except OSError as error:
            log.warning("Changing the start with Windows entry failed (%s)", type(error).__name__)
            return False
        log.info("Start with Windows turned %s", "on" if on else "off")
        return True
