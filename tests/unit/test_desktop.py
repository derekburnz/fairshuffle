"""Starting the Spotify app in the background and hiding its window (spotify/desktop.py)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fairshuffle.spotify import desktop
from fairshuffle.spotify.desktop import (
    MINIMIZED,
    NOT_FOUND,
    NOT_STARTED,
    DesktopApp,
    SpotifyAppMissing,
    installed_app,
    is_this_pc,
)
from fairshuffle.spotify.player import Device


def device(name: str = "FAKE-PC", kind: str = "Computer") -> Device:
    return Device("fake-device-1", name, kind, is_active=False, is_restricted=False)


def install(base: Path, *folders: str) -> Path:
    exe = base.joinpath(*folders, "Spotify.exe")
    exe.parent.mkdir(parents=True)
    exe.touch()
    return exe


def test_it_finds_the_app_from_spotifys_installer_first(tmp_path: Path) -> None:
    places = {"APPDATA": str(tmp_path / "Roaming"), "LOCALAPPDATA": str(tmp_path / "Local")}
    assert installed_app(places) is None

    store = install(tmp_path / "Local", "Microsoft", "WindowsApps")
    assert installed_app(places) == store

    desktop_app = install(tmp_path / "Roaming", "Spotify")
    assert installed_app(places) == desktop_app


def test_it_never_looks_in_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(tmp_path, "Spotify")
    monkeypatch.chdir(tmp_path)

    assert installed_app({"APPDATA": ".", "LOCALAPPDATA": ""}) is None


def test_this_pc_is_the_computer_named_after_it() -> None:
    assert is_this_pc(device(), "fake-pc")
    assert not is_this_pc(device("Web Player (Chrome)"), "fake-pc")
    assert not is_this_pc(device(kind="Smartphone"), "fake-pc")


def test_start_launches_it_minimized(tmp_path: Path) -> None:
    exe = tmp_path / "Spotify.exe"
    launched: list[list[str]] = []

    def popen(command: list[str], **_options: Any) -> None:
        launched.append(command)

    DesktopApp(find=lambda: exe, popen=popen).start()

    assert launched == [[str(exe), MINIMIZED]]


def test_a_missing_or_blocked_app_says_what_to_do(tmp_path: Path) -> None:
    def refuse(*_args: Any, **_options: Any) -> None:
        raise PermissionError("blocked")

    with pytest.raises(SpotifyAppMissing, match=NOT_FOUND):
        DesktopApp(find=lambda: None).start()
    with pytest.raises(SpotifyAppMissing, match=NOT_STARTED):
        DesktopApp(find=lambda: tmp_path / "Spotify.exe", popen=refuse).start()


@pytest.fixture
def shown(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Fake windows 11 and 12 of a running Spotify; records every (window, how) shown."""
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(desktop, "_processes", lambda _name: {1})
    monkeypatch.setattr(desktop, "_windows", lambda _found, **_only: [11, 12])
    monkeypatch.setattr(desktop, "_show", lambda window, how: calls.append((window, how)))
    return calls


def test_hidden_windows_come_back_minimized_once(shown: list[tuple[int, int]]) -> None:
    app = DesktopApp()
    assert app.running()
    assert app.tuck_away()
    assert sorted(shown) == [(11, desktop.SW_HIDE), (12, desktop.SW_HIDE)]
    assert not app.tuck_away()  # each window once: one the user opens meanwhile stays

    shown.clear()
    app.bring_back()
    app.bring_back()
    assert sorted(shown) == [(11, desktop.SW_SHOWMINNOACTIVE), (12, desktop.SW_SHOWMINNOACTIVE)]
    assert not app.tuck_away()  # brought back for the user: not hidden again


def test_a_spotify_started_again_is_hidden_again(
    shown: list[tuple[int, int]], tmp_path: Path
) -> None:
    app = DesktopApp(find=lambda: tmp_path / "Spotify.exe", popen=lambda *_args, **_options: None)
    app.start()
    app.tuck_away()
    app.bring_back()
    app.start()

    assert app.tuck_away()


def test_a_window_number_spotify_no_longer_owns_is_left_alone(
    shown: list[tuple[int, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = DesktopApp()
    app.tuck_away()
    shown.clear()
    monkeypatch.setattr(desktop, "_windows", lambda _found, **_only: [12])

    app.bring_back()

    assert shown == [(12, desktop.SW_SHOWMINNOACTIVE)]


def test_a_window_skipped_while_open_can_still_be_brought_back_later(
    shown: list[tuple[int, int]], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = DesktopApp()
    app.bring_back()  # nothing was hidden yet
    assert shown == []
    app.tuck_away()
    shown.clear()
    monkeypatch.setattr(desktop, "_windows", lambda _found, **_only: [])  # the user opened them
    app.bring_back()
    assert shown == []

    monkeypatch.setattr(desktop, "_windows", lambda _found, **_only: [11, 12])
    app.bring_back()

    assert sorted(shown) == [(11, desktop.SW_SHOWMINNOACTIVE), (12, desktop.SW_SHOWMINNOACTIVE)]


@pytest.mark.skipif(sys.platform == "win32", reason="what happens off Windows")
def test_off_windows_there_is_never_an_app_or_a_window() -> None:
    assert not DesktopApp().running()
    assert desktop._windows({os.getpid()}) == []


WINDOW_SCRIPT = """
import os
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication([])
label = QLabel("FairShuffle test window")
label.show()
QTimer.singleShot(60_000, app.quit)
print(os.getpid(), flush=True)
app.exec()
"""


def wait_until(ready: Callable[[], bool], seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ready():
            return True
        time.sleep(0.1)
    return False


@pytest.mark.skipif(sys.platform != "win32", reason="needs real windows")
def test_the_windows_calls_hide_and_show_a_real_window() -> None:
    child = subprocess.Popen(  # noqa: S603  # our own script above
        [sys.executable, "-c", WINDOW_SCRIPT],
        env={**os.environ, "QT_QPA_PLATFORM": "windows"},
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        # A venv's python.exe starts the real one, so the script says which process it is.
        process = {int(child.stdout.readline())}

        def windows(**only: bool) -> set[int]:
            return set(desktop._windows(process, **only))

        def shown() -> set[int]:
            return windows() - windows(hidden_only=True)

        assert process <= desktop._processes("PYTHON.exe")
        assert wait_until(lambda: bool(shown()))
        found = shown()
        assert not windows(minimized_only=True)  # open on screen: not one to hide

        for window in found:
            desktop._show(window, desktop.SW_SHOWMINNOACTIVE)
        assert wait_until(lambda: windows(minimized_only=True) == found)
        for window in found:
            desktop._show(window, desktop.SW_HIDE)
        assert wait_until(lambda: not shown())
        assert found <= windows(hidden_only=True)  # hidden, not closed

        for window in found:
            desktop._show(window, desktop.SW_SHOWMINNOACTIVE)
        assert wait_until(lambda: windows(minimized_only=True) == found)
    finally:
        child.kill()
        child.communicate()
