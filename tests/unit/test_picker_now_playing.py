"""The now playing panel beside the picker's list (V1-10): shown by default, hidden with the
button by the heading, the window widening and narrowing to fit, the choice remembered."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fakes.ui_fakes import FakeAccount, HeldJobs, playlist
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from fairshuffle import __version__
from fairshuffle.storage import settings
from fairshuffle.ui.now_playing import PANEL_WIDTH, NowPlayingController
from fairshuffle.ui.picker import PANEL_GAP, WINDOW_SIZE, PlaylistPicker
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import Action, Progress, ShuffleController
from fairshuffle.ui.updates import UpdateController
from fairshuffle.update.release import CheckResult, Release


@pytest.fixture
def account(qapp: QApplication) -> FakeAccount:
    return FakeAccount(signed_in=False)  # signed out: the panel reads nothing from Spotify


@pytest.fixture
def controller(account: FakeAccount) -> NowPlayingController:
    return NowPlayingController(account, runner=HeldJobs())  # type: ignore[arg-type]


def make_picker(
    qtbot: QtBot, account: FakeAccount, controller: NowPlayingController | None
) -> PlaylistPicker:
    lists = PlaylistController(account, runner=HeldJobs())  # type: ignore[arg-type]
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    window = PlaylistPicker(
        account,  # type: ignore[arg-type]
        lists,
        shuffles,
        now_playing=controller,
    )
    qtbot.addWidget(window)
    return window


@pytest.fixture
def picker(
    qtbot: QtBot, account: FakeAccount, controller: NowPlayingController
) -> Iterator[PlaylistPicker]:
    window = make_picker(qtbot, account, controller)
    window.show()
    yield window
    window.hide()


def test_the_panel_sits_right_of_the_list_and_shows_by_default(picker: PlaylistPicker) -> None:
    panel = picker.now_playing
    assert panel is not None
    assert picker.now_playing_button is not None
    assert picker.now_playing_button.isChecked()
    assert panel.isVisible()
    assert panel.x() > picker.list.x() + picker.list.width()
    # The list column keeps at least its own width (wider on Windows, where the buttons need it).
    assert picker.width() >= WINDOW_SIZE.width() + PANEL_WIDTH + PANEL_GAP


def test_the_button_hides_the_panel_and_narrows_the_window(
    picker: PlaylistPicker, controller: NowPlayingController
) -> None:
    assert picker.now_playing_button is not None and picker.now_playing is not None
    with_panel = picker.width()

    picker.now_playing_button.click()

    assert not picker.now_playing.isVisible()
    assert picker.width() == with_panel - PANEL_WIDTH - PANEL_GAP
    assert not settings.load().show_now_playing
    assert not controller.watching

    picker.now_playing_button.click()

    assert picker.now_playing.isVisible()
    assert picker.width() == with_panel
    assert settings.load().show_now_playing


def test_a_hidden_panel_stays_hidden_next_time(
    qtbot: QtBot, account: FakeAccount, controller: NowPlayingController
) -> None:
    settings.save(settings.Settings(show_now_playing=False))

    window = make_picker(qtbot, account, controller)
    window.show()

    assert window.now_playing is not None and window.now_playing_button is not None
    assert not window.now_playing.isVisible()
    assert not window.now_playing_button.isChecked()
    plain = make_picker(qtbot, account, None)  # the same window with no panel at all
    plain.show()
    assert window.width() == plain.width()
    window.hide()
    plain.hide()


def test_without_a_controller_there_is_no_panel_or_button(
    qtbot: QtBot, account: FakeAccount
) -> None:
    window = make_picker(qtbot, account, None)

    assert window.now_playing is None
    assert window.now_playing_button is None


def test_signed_out_the_panel_asks_for_a_sign_in(picker: PlaylistPicker) -> None:
    assert picker.now_playing is not None
    assert "Sign in" in picker.now_playing.message.text()


def test_the_foot_shows_the_version_and_the_button_row_checks_for_updates(
    qtbot: QtBot, account: FakeAccount
) -> None:
    checked: list[bool] = []
    lists = PlaylistController(account, runner=HeldJobs())  # type: ignore[arg-type]
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    window = PlaylistPicker(
        account,  # type: ignore[arg-type]
        lists,
        shuffles,
        check_for_updates=lambda: checked.append(True),
    )
    qtbot.addWidget(window)

    assert window.version_label.text() == f"FairShuffle {__version__}"
    assert window.updates_button is not None
    assert window.updates_button.text().replace("&", "") == "Check for updates"
    window.updates_button.click()
    assert checked == [True]


def test_without_updates_there_is_only_the_version(qtbot: QtBot, account: FakeAccount) -> None:
    window = make_picker(qtbot, account, None)

    assert window.updates_button is None
    assert window.version_label.text() == f"FairShuffle {__version__}"


def test_opening_the_picker_looks_for_an_update_and_the_button_gets_it(
    qtbot: QtBot, account: FakeAccount
) -> None:
    new = Release("9.9.9", "https://github.com/x", "https://github.com/x.exe", 1, None, None)
    updates = UpdateController(lambda: None, checker=lambda: CheckResult("1.0.1", new))
    opened: list[bool] = []
    window = PlaylistPicker(
        account,  # type: ignore[arg-type]
        PlaylistController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        ShuffleController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        check_for_updates=lambda: opened.append(True),
        updates=updates,
    )
    qtbot.addWidget(window)
    banner = window.update_banner
    button = window.updates_button
    assert banner is not None and banner.isHidden()
    assert button is not None and button.text() == "Chec&k for updates"

    window.open()

    qtbot.waitUntil(banner.isVisible)
    assert banner.y() < window.heading.y()  # above the playlists
    assert button.text() == "&Get update"  # the same button, in the row with Shuffle (V1-16)
    middle, neighbour = button.geometry().center().y(), window.open_button.geometry().center().y()
    assert abs(middle - neighbour) <= 1
    button.click()
    assert opened == [True]
    window.hide()


def test_cancel_takes_the_updates_buttons_place_while_a_shuffle_runs(
    qtbot: QtBot, account: FakeAccount
) -> None:
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    window = PlaylistPicker(
        account,  # type: ignore[arg-type]
        PlaylistController(account, runner=HeldJobs()),  # type: ignore[arg-type]
        shuffles,
        check_for_updates=lambda: None,
    )
    qtbot.addWidget(window)
    window.show()
    button = window.updates_button
    assert button is not None and button.isVisible()
    width = window.width()

    shuffles._running = Progress(Action.SHUFFLE, playlist(1))
    window.show_running(shuffles.running)
    qtbot.wait(10)
    assert window.cancel_button.isVisible() and not button.isVisible()
    assert window.width() == width  # the row never widens the window mid-run

    shuffles._running = None
    window.show_running(None)
    qtbot.wait(10)
    assert button.isVisible() and not window.cancel_button.isVisible()
    assert window.width() == width
    window.hide()
