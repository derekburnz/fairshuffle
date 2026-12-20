"""The Settings window (#45): start with Windows and keep date added, applied at once."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes.fake_registry import FakeRegistry
from fakes.ui_fakes import FakeAccount, HeldJobs
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from fairshuffle.storage import settings
from fairshuffle.storage.startup import StartWithWindows
from fairshuffle.ui.settings_window import (
    START_FAILED,
    START_NOT_AVAILABLE,
    START_NOTE,
    SettingsWindow,
)
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.updates import UpdateController

EXE = Path("C:/Program Files/FairShuffle/FairShuffle.exe")


@pytest.fixture
def shuffles(qapp: QApplication) -> ShuffleController:
    return ShuffleController(FakeAccount(), runner=HeldJobs())  # type: ignore[arg-type]


def window_with(
    qtbot: QtBot, shuffles: ShuffleController, start: StartWithWindows
) -> SettingsWindow:
    window = SettingsWindow(shuffles, start)
    qtbot.addWidget(window)
    window.open()
    return window


@pytest.fixture
def registry() -> FakeRegistry:
    return FakeRegistry()


@pytest.fixture
def window(
    qtbot: QtBot, shuffles: ShuffleController, registry: FakeRegistry
) -> Iterator[SettingsWindow]:
    window = window_with(qtbot, shuffles, StartWithWindows(EXE, registry))
    yield window
    window.hide()


def test_both_boxes_start_unticked_with_their_notes(window: SettingsWindow) -> None:
    assert not window.start_box.isChecked()
    assert window.start_box.isEnabled()
    assert window.start_note.text() == START_NOTE
    assert not window.keep_box.isChecked()
    assert window.start_box.hasFocus() or not window.isActiveWindow()


def test_ticking_start_with_windows_adds_the_entry_at_once(
    window: SettingsWindow, registry: FakeRegistry
) -> None:
    window.start_box.setChecked(True)
    assert registry.value == f'"{EXE}" --background'

    window.start_box.setChecked(False)
    assert registry.value is None


def test_reopening_shows_a_change_made_in_windows(
    window: SettingsWindow, registry: FakeRegistry
) -> None:
    window.hide()
    registry.value = f'"{EXE}"'  # turned on from Windows' Startup apps page

    window.open()

    assert window.start_box.isChecked()


def test_a_refused_change_shows_the_box_as_it_really_is(
    qtbot: QtBot, shuffles: ShuffleController
) -> None:
    window = window_with(qtbot, shuffles, StartWithWindows(EXE, FakeRegistry(refuse=True)))

    window.start_box.setChecked(True)

    assert not window.start_box.isChecked()
    assert window.start_note.text() == START_FAILED
    window.hide()


def test_from_source_the_box_is_greyed_out_and_says_why(
    qtbot: QtBot, shuffles: ShuffleController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("fairshuffle.storage.startup.built_exe", lambda: None)
    window = window_with(qtbot, shuffles, StartWithWindows(registry=FakeRegistry()))

    assert not window.start_box.isEnabled()
    assert window.start_note.text() == START_NOT_AVAILABLE
    window.hide()


def test_keep_date_added_follows_the_controller_both_ways(
    window: SettingsWindow, shuffles: ShuffleController
) -> None:
    window.keep_box.setChecked(True)
    assert shuffles.keep_date_added

    shuffles.set_keep_date_added(False)  # as the picker's own box does
    assert not window.keep_box.isChecked()


def test_esc_and_close_hide_the_window(qtbot: QtBot, window: SettingsWindow) -> None:
    qtbot.keyClick(window, Qt.Key.Key_Escape)
    assert window.isHidden()

    window.open()
    window.close_button.click()
    assert window.isHidden()


def test_every_box_has_a_shortcut_and_a_description(window: SettingsWindow) -> None:
    for box in (window.start_box, window.keep_box):
        assert "&" in box.text()
        assert box.accessibleDescription()


def test_the_daily_update_box_follows_the_controller(
    qtbot: QtBot, shuffles: ShuffleController, registry: FakeRegistry
) -> None:
    updates = UpdateController(lambda: None)
    window = SettingsWindow(shuffles, StartWithWindows(EXE, registry), updates=updates)
    qtbot.addWidget(window)
    window.open()

    assert window.updates_box.isVisible() and window.updates_box.isChecked()
    window.updates_box.click()
    assert not settings.load().check_for_updates
    updates.set_auto_check(True)
    assert window.updates_box.isChecked()
    window.hide()


def test_without_updates_the_box_is_hidden(window: SettingsWindow) -> None:
    assert not window.updates_box.isVisible()
