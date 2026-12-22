"""Light mode, dark mode or the same as Windows (V1-18): the picker's sun or moon button, the
Theme list in Settings and what a switch does to a window that is already open.

Qt's headless platform can't change its colour scheme, so these tests stand in for Qt with a
light and a dark palette. One test at the end runs on the real Windows platform, in a process of
its own, because the platform is fixed for as long as a process lives.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes.fake_registry import FakeRegistry
from fakes.ui_fakes import FakeAccount, HeldJobs
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from fairshuffle.storage import settings
from fairshuffle.storage.paths import settings_file
from fairshuffle.storage.settings import Settings, Theme
from fairshuffle.storage.startup import StartWithWindows
from fairshuffle.ui import theme as theme_module
from fairshuffle.ui.now_playing import NowPlayingController
from fairshuffle.ui.picker import TO_DARK, TO_LIGHT, PlaylistPicker
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.settings_window import SettingsWindow
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.theme import ThemeController, showing_dark, theme_icon
from fairshuffle.ui.true_shuffle import TrueShuffleController

LIGHT = QPalette(QColor("#fbfbfb"), QColor("#f3f3f3"))  # button, window; Qt works out the rest
DARK = QPalette(QColor("#2d2d2d"), QColor("#202020"))


@pytest.fixture
def applied(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Theme]]:
    """Every theme Qt was asked for, newest last. Windows itself is dark in these tests."""
    before = QPalette(qapp.palette())
    asked: list[Theme] = []

    def stand_in(theme: Theme) -> None:
        asked.append(theme)
        qapp.setPalette(LIGHT if theme is Theme.LIGHT else DARK)

    monkeypatch.setattr(theme_module, "apply", stand_in)
    qapp.setPalette(DARK)
    yield asked
    qapp.setPalette(before)


def make_picker(qtbot: QtBot, theme: ThemeController | None) -> PlaylistPicker:
    account = FakeAccount(signed_in=True)
    picker = PlaylistPicker(
        account,  # type: ignore[arg-type]
        PlaylistController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        ShuffleController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        true_shuffle=TrueShuffleController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        now_playing=NowPlayingController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        theme=theme,
    )
    qtbot.addWidget(picker)
    picker.show()
    return picker


def picture(widget: QWidget) -> QImage:
    QApplication.processEvents()
    return widget.grab().toImage()


# The choice ---------------------------------------------------------------------------------------


def test_fairshuffle_follows_windows_until_told_otherwise(applied: list[Theme]) -> None:
    assert ThemeController().theme is Theme.SYSTEM
    assert applied == []  # Qt follows Windows by itself


def test_flip_goes_to_the_other_of_what_is_on_screen(applied: list[Theme]) -> None:
    theme = ThemeController()

    theme.flip()  # Windows is dark here, so the first click gives light
    assert applied == [Theme.LIGHT]
    assert not showing_dark()

    theme.flip()
    assert applied == [Theme.LIGHT, Theme.DARK]
    assert showing_dark()


def test_the_choice_comes_back_at_the_next_start(applied: list[Theme]) -> None:
    settings.save(Settings(keep_date_added=True))
    ThemeController().choose(Theme.LIGHT)
    assert settings.load() == Settings(keep_date_added=True, theme=Theme.LIGHT)

    applied.clear()
    assert ThemeController().theme is Theme.LIGHT
    assert applied == [Theme.LIGHT]


def test_picking_the_same_theme_again_does_nothing(applied: list[Theme]) -> None:
    ThemeController().choose(Theme.SYSTEM)
    assert applied == []
    assert not settings_file().exists()


@pytest.mark.parametrize("value", ['"purple"', "1", "null", "[]", "{}", '"DARK"'])
def test_an_unknown_saved_theme_counts_as_the_same_as_windows(value: str) -> None:
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(f'{{"theme": {value}}}', encoding="utf-8")
    assert settings.load().theme is Theme.SYSTEM


# The picker's button ------------------------------------------------------------------------------


def test_the_button_offers_the_other_mode_and_switches_to_it(
    qtbot: QtBot, applied: list[Theme]
) -> None:
    picker = make_picker(qtbot, ThemeController())  # named, so it lives as long as the test
    button = picker.theme_button
    assert button is not None
    assert button.accessibleName() == TO_LIGHT
    assert button.toolTip().startswith(TO_LIGHT)

    button.click()
    QApplication.processEvents()  # Qt posts the palette change to the windows
    assert applied == [Theme.LIGHT]
    assert button.accessibleName() == TO_DARK

    button.click()
    QApplication.processEvents()
    assert applied == [Theme.LIGHT, Theme.DARK]
    assert button.accessibleName() == TO_LIGHT


def test_no_button_without_a_theme_controller(qtbot: QtBot) -> None:
    assert make_picker(qtbot, None).theme_button is None


def test_the_sun_and_the_moon_are_different_pictures(qapp: QApplication) -> None:
    size = QSize(16, 16)
    sun, moon = (theme_icon(dark, QColor("black"), size) for dark in (True, False))
    assert sun.pixmap(size).toImage() != moon.pixmap(size).toImage()


@pytest.mark.parametrize("target", [Theme.LIGHT, Theme.DARK])
def test_a_switch_leaves_nothing_in_the_old_colours(
    qtbot: QtBot, applied: list[Theme], target: Theme
) -> None:
    """An open picker looks exactly like one opened in the new theme. Without
    refresh_style_sheets the True Shuffle card and the up next list kept the old colours."""
    theme = ThemeController()
    theme.choose(Theme.DARK if target is Theme.LIGHT else Theme.LIGHT)
    switched = make_picker(qtbot, theme)
    before = picture(switched)

    theme.choose(target)

    after = picture(switched)
    switched.hide()
    assert after != before
    assert after == picture(make_picker(qtbot, theme))


# The Theme list in Settings -----------------------------------------------------------------------


def make_settings(qtbot: QtBot, theme: ThemeController | None) -> SettingsWindow:
    shuffles = ShuffleController(FakeAccount(), runner=HeldJobs())  # type: ignore[arg-type]
    startup = StartWithWindows(Path("C:/FairShuffle.exe"), FakeRegistry())
    window = SettingsWindow(shuffles, startup, theme=theme)
    qtbot.addWidget(window)
    window.show()
    return window


def test_settings_lists_all_three_and_can_go_back_to_windows(
    qtbot: QtBot, applied: list[Theme]
) -> None:
    theme = ThemeController()
    theme.choose(Theme.LIGHT)
    window = make_settings(qtbot, theme)
    themes = window.theme_list
    assert [themes.itemText(row) for row in range(themes.count())] == [
        "Same as Windows",
        "Light",
        "Dark",
    ]
    assert themes.currentText() == "Light"

    themes.setCurrentIndex(0)
    themes.activated.emit(0)  # what a click on "Same as Windows" sends

    assert theme.theme is Theme.SYSTEM
    assert applied == [Theme.LIGHT, Theme.SYSTEM]
    assert settings.load().theme is Theme.SYSTEM


def test_settings_follows_the_pickers_button(qtbot: QtBot, applied: list[Theme]) -> None:
    theme = ThemeController()
    window = make_settings(qtbot, theme)
    themes = window.theme_list

    theme.flip()

    assert themes.currentText() == "Light"
    assert applied == [Theme.LIGHT]  # showing the change didn't make another


def test_settings_has_no_theme_list_without_a_controller(qtbot: QtBot) -> None:
    assert not make_settings(qtbot, None).theme_list.isVisible()


# On Windows itself --------------------------------------------------------------------------------

ON_WINDOWS = """
from PySide6.QtWidgets import QApplication, QWidget
from fairshuffle.storage.settings import Theme
from fairshuffle.ui.theme import apply, showing_dark
app = QApplication([])
window = QWidget()
window.show()
for theme in (Theme.DARK, Theme.LIGHT, Theme.DARK, Theme.SYSTEM):
    apply(theme)
    for _ in range(20):
        app.processEvents()
    drawn = window.grab().toImage().pixelColor(5, 5).lightness() < 128
    print(theme.value, showing_dark(), drawn)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows can switch its colour scheme")
def test_windows_really_draws_the_theme_asked_for() -> None:
    done = subprocess.run(  # noqa: S603  # our own Python and the script above
        [sys.executable, "-c", ON_WINDOWS],
        env={**os.environ, "QT_QPA_PLATFORM": "windows"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines[:3] == ["dark True True", "light False False", "dark True True"]
    assert lines[3].startswith("system ")  # whatever this PC's own setting is
