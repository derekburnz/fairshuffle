"""Start FairShuffle when the user signs in to Windows (#173, a D14 pick). Off by default.

Windows starts every program named under the user's Run key at sign-in:
HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run. Writing there needs no admin
rights, touches only this user, and Windows' own Settings > Apps > Startup page lists the entry,
so the user can see and switch it off there too. The value is the quoted path of FairShuffle.exe
followed by --background, so a start at sign-in stays in the tray while a start by the user opens
the picker (V1-9). An entry saved by 1.1 or older, without the flag, still counts as on and gains
the flag the next time FairShuffle starts.

Only the built FairShuffle.exe can start with Windows: from source the program is a Python
launcher, which Smart App Control may block and which would open a console window. The registry
is the record of whether it is on, so this never disagrees with Windows' own Startup page.

Switching FairShuffle off on that page (or in Task Manager) doesn't delete the Run value: Windows
keeps a flag for it under ...\\Explorer\\StartupApproved\\Run, a binary value whose first byte is
even while the entry may start and odd once the user has switched it off. So the box reads that
flag too, and turning it on clears it (v1.0 review).
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Protocol

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = "FairShuffle"
BACKGROUND = "--background"  # the Run entry's flag: start in the tray without opening a window

log = logging.getLogger(__name__)


class Registry(Protocol):
    """The calls this module makes on the Run key and its Startup flag, so tests can pass a fake."""

    def read(self) -> str | None: ...
    def write(self, command: str) -> None: ...
    def delete(self) -> None: ...
    def switched_off(self) -> bool: ...
    def clear_switch(self) -> None: ...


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

    def switched_off(self) -> bool:
        """True when the user switched the entry off on Windows' Startup page."""
        import winreg  # noqa: PLC0415

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as key:
                value, kind = winreg.QueryValueEx(key, VALUE_NAME)
        except OSError:
            return False  # no flag: Windows starts it
        return is_switched_off(value if kind == winreg.REG_BINARY else None)

    def clear_switch(self) -> None:
        import winreg  # noqa: PLC0415

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, VALUE_NAME)
        except FileNotFoundError:
            pass  # no flag to clear


def is_switched_off(flag: bytes | None) -> bool:
    """Read a StartupApproved value: an odd first byte means switched off (0x03 or 0x07)."""
    return flag is not None and len(flag) > 0 and flag[0] % 2 == 1


def built_exe() -> Path | None:
    """FairShuffle.exe when this is the PyInstaller build on Windows, otherwise None."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable)


def command_for(exe: Path) -> str:
    return f'"{exe}" {BACKGROUND}'


def legacy_command_for(exe: Path) -> str:
    """The entry 1.1 and older saved: the path alone, which now would open the picker."""
    return f'"{exe}"'


def _same_command(saved: str | None, expected: str) -> bool:
    """Windows paths ignore letter case, so C:\\Users and c:\\users are the same entry."""
    return saved is not None and os.path.normcase(saved) == os.path.normcase(expected)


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
            saved = self._registry.read()
            if not (
                _same_command(saved, command_for(self.exe))
                or _same_command(saved, legacy_command_for(self.exe))
            ):
                return False
            return not self._registry.switched_off()
        except OSError:
            return False

    def refresh_entry(self) -> None:
        """Give an entry saved by 1.1 or older the --background flag. Leaves Windows' own on/off
        switch for it as it is, and never adds an entry the user didn't turn on."""
        if self.exe is None:
            return
        try:
            if _same_command(self._registry.read(), legacy_command_for(self.exe)):
                self._registry.write(command_for(self.exe))
                log.info("Start with Windows entry updated to start in the tray")
        except OSError as error:
            log.warning("Updating the start with Windows entry failed (%s)", type(error).__name__)

    def set_on(self, on: bool) -> bool:
        """Add or remove the entry. Returns False (and logs, without the path) when Windows
        refused, so the caller can show the box as it really is."""
        if self.exe is None:
            return False
        try:
            if on:
                self._registry.write(command_for(self.exe))
                self._registry.clear_switch()  # or Windows keeps skipping it
            else:
                self._registry.delete()
        except OSError as error:
            log.warning("Changing the start with Windows entry failed (%s)", type(error).__name__)
            return False
        log.info("Start with Windows turned %s", "on" if on else "off")
        return True
