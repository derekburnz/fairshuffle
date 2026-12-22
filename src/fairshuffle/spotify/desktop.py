"""Starts the Spotify app on this PC out of the user's way, for the picker's Play button (V1-19).

FairShuffle plays no audio, so a playlist can only play once some Spotify app is running. When
none is, start() launches Spotify.exe with --minimized (the switch Spotify's own "open minimized
at sign-in" setting uses) and Windows' "show minimized, don't take focus" hint, and tuck_away()
then hides the minimized window Spotify opens, which takes it off the taskbar. Hiding is not
closing: Spotify keeps running and playing. Measured on Windows 11 with Spotify 1.3.14
(2026-12-22): the window comes up minimized after about 2 s with no flash and no change of focus,
stays hidden once hidden, and comes back when the user starts Spotify again or opens a spotify:
link.

If Spotify then never connects (signed out, say), bring_back() puts the window on the taskbar.
Only a Spotify that start() launched is ever hidden, each window once and only while minimized, so
one the user opens meanwhile stays. A Spotify the user already has open is left exactly as it is.

Everything here is a plain Windows call on the user's own programs: no admin rights, nothing
written to disk or the registry, and only the two fixed places Spotify installs to are ever run,
never a path read from somewhere else. Window titles (Spotify puts the song in them) are never
read.
"""

from __future__ import annotations

import contextlib
import logging
import os
import platform
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

from fairshuffle.spotify.errors import PlayerError
from fairshuffle.spotify.player import Device

EXE = "Spotify.exe"
MINIMIZED = "--minimized"
SW_HIDE = 0
SW_SHOWMINNOACTIVE = 7  # minimized, and the window in use keeps the focus
NOT_FOUND = (
    "Couldn't find the Spotify app on this PC. Install it, or open Spotify on another device, "
    "then press Play again."
)
NOT_STARTED = "Windows couldn't start the Spotify app. Open it yourself, then press Play again."

log = logging.getLogger(__name__)


class SpotifyAppMissing(PlayerError):
    """The Spotify app isn't installed on this PC, or Windows refused to start it."""


def installed_app(environ: Mapping[str, str] = os.environ) -> Path | None:
    """Spotify.exe from spotify.com's installer, else the Microsoft Store version's launcher."""
    places = (("APPDATA", ("Spotify",)), ("LOCALAPPDATA", ("Microsoft", "WindowsApps")))
    for variable, folders in places:
        base = environ.get(variable)
        if not base or not Path(base).is_absolute():
            continue
        exe = Path(base, *folders, EXE)
        # lexists: the Store's launcher is a special link that Path.exists() can't follow.
        if os.path.lexists(exe):
            return exe
    return None


def is_this_pc(device: Device, pc_name: str | None = None) -> bool:
    """Whether a Spotify Connect device is the Spotify app on this PC: Spotify names it after
    the computer. COMPUTERNAME is the same name cut to 15 letters, so either one counts."""
    names = [platform.node(), os.environ.get("COMPUTERNAME", "")] if pc_name is None else [pc_name]
    known = {name.casefold() for name in names if name}
    return device.type.casefold() == "computer" and device.name.casefold() in known


class DesktopApp:
    """The Spotify app on this PC."""

    def __init__(
        self,
        find: Callable[[], Path | None] = installed_app,
        popen: Callable[..., object] = subprocess.Popen,
    ) -> None:
        self._find = find
        self._popen = popen
        self._hidden: set[int] = set()  # the windows tuck_away() hid since start()
        self._back: set[int] = set()  # those of them bring_back() has dealt with

    def running(self) -> bool:
        return bool(_processes(EXE))

    def start(self) -> None:
        """Launch Spotify minimized, without taking the focus. SpotifyAppMissing if it can't."""
        exe = self._find()
        if exe is None:
            raise SpotifyAppMissing(NOT_FOUND)
        options: dict[str, object] = {}
        if sys.platform == "win32":  # pragma: no cover  # these exist only on Windows
            info = subprocess.STARTUPINFO()
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            info.wShowWindow = SW_SHOWMINNOACTIVE
            # Its own process group, so it carries on when FairShuffle quits.
            options = {
                "startupinfo": info,
                "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP,
            }
        try:
            with _own_dll_folder():
                self._popen([str(exe), MINIMIZED], cwd=str(exe.parent), close_fds=True, **options)
        except OSError as error:
            log.warning("Spotify couldn't be started (%s)", type(error).__name__)
            raise SpotifyAppMissing(NOT_STARTED) from None
        self._hidden, self._back = set(), set()
        log.info("Started the Spotify app in the background")

    def tuck_away(self) -> bool:
        """Hide the Spotify app's minimized windows, each only once. True when one was hidden."""
        windows = set(_windows(_processes(EXE), minimized_only=True)) - self._hidden
        for window in windows:
            _show(window, SW_HIDE)
        self._hidden.update(windows)
        return bool(windows)

    def bring_back(self) -> None:
        """Put the windows tuck_away() hid back on the taskbar, minimized: the user wants to see
        Spotify, or has to (it didn't connect, so it may want them to sign in). Does nothing when
        none was hidden."""
        waiting = self._hidden - self._back
        if not waiting:
            return
        # Windows reuses window numbers, so only those that are still Spotify's are touched, and
        # only while hidden: one the user has opened meanwhile isn't minimized under them. Those
        # not brought back now stay on the list, so a later call can still reach them.
        hidden = waiting.intersection(_windows(_processes(EXE), hidden_only=True))
        for window in hidden:
            _show(window, SW_SHOWMINNOACTIVE)
        self._back |= hidden


@contextlib.contextmanager
def _own_dll_folder() -> Iterator[None]:
    """The built FairShuffle.exe adds its own folder to where Windows looks for DLLs, and a program
    it starts inherits that. Taken off while Spotify starts, so Spotify only loads its own."""
    folder = getattr(sys, "_MEIPASS", None)
    if sys.platform != "win32" or folder is None:
        yield
        return
    import ctypes  # pragma: no cover  # only in the built .exe

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # pragma: no cover
    kernel32.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]  # pragma: no cover
    kernel32.SetDllDirectoryW(None)  # pragma: no cover
    try:  # pragma: no cover
        yield
    finally:
        kernel32.SetDllDirectoryW(folder)


# The Windows calls ------------------------------------------------------------------------------


def _processes(name: str) -> set[int]:
    """The process IDs of the running programs called name in this user's Windows session (another
    user signed in on the same PC has their own). Empty off Windows."""
    if sys.platform != "win32":
        return set()
    import ctypes  # pragma: no cover  # Windows only
    from ctypes import wintypes  # pragma: no cover

    class ProcessEntry(ctypes.Structure):  # pragma: no cover  # PROCESSENTRY32W
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # pragma: no cover
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE  # pragma: no cover
    kernel32.CreateToolhelp32Snapshot.argtypes = [  # pragma: no cover
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    for walk in (kernel32.Process32FirstW, kernel32.Process32NextW):  # pragma: no cover
        walk.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
        walk.restype = wintypes.BOOL
    kernel32.ProcessIdToSessionId.argtypes = [  # pragma: no cover
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]

    def session_of(process: int) -> int | None:  # pragma: no cover
        session = wintypes.DWORD()
        found = kernel32.ProcessIdToSessionId(process, ctypes.byref(session))
        return session.value if found else None

    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]  # pragma: no cover
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # pragma: no cover  # processes
    if snapshot is None or snapshot == ctypes.c_void_p(-1).value:  # pragma: no cover
        return set()
    found: set[int] = set()  # pragma: no cover
    try:  # pragma: no cover
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            named = entry.szExeFile.casefold() == name.casefold()
            if named and session_of(entry.th32ProcessID) == session_of(os.getpid()):
                found.add(entry.th32ProcessID)
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return found  # pragma: no cover


def _windows(
    processes: set[int], *, minimized_only: bool = False, hidden_only: bool = False
) -> list[int]:
    """The top level windows of processes: all of them, only those minimized to the taskbar, or
    only those that are hidden."""
    if sys.platform != "win32" or not processes:
        return []
    import ctypes  # pragma: no cover  # Windows only
    from ctypes import wintypes  # pragma: no cover

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # pragma: no cover
    callback_type = ctypes.WINFUNCTYPE(  # pragma: no cover
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]  # pragma: no cover
    user32.IsWindowVisible.argtypes = [wintypes.HWND]  # pragma: no cover
    user32.IsIconic.argtypes = [wintypes.HWND]  # pragma: no cover
    user32.GetWindowThreadProcessId.argtypes = [  # pragma: no cover
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    found: list[int] = []  # pragma: no cover

    def check(window: int, _extra: int) -> bool:  # pragma: no cover
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value not in processes:
            return True
        shown, minimized = user32.IsWindowVisible(window), user32.IsIconic(window)
        if (not minimized_only or (shown and minimized)) and not (hidden_only and shown):
            found.append(window)
        return True

    user32.EnumWindows(callback_type(check), 0)  # pragma: no cover
    return found  # pragma: no cover


def _show(window: int, how: int) -> None:
    if sys.platform == "win32":  # pragma: no cover  # Windows only
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindowAsync(window, how)  # async: a busy Spotify can't hold us up
