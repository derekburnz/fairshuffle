"""Accessibility pass (#47): every control has a name Narrator can read, Tab reaches each one in
reading order, and results that appear away from the focus are announced."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes.fake_registry import FakeRegistry
from fakes.ui_fakes import FakeAccount, HeldJobs, playlist
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from fairshuffle.shuffle.runner import Outcome, Result
from fairshuffle.spotify.errors import SpotifyUnavailable
from fairshuffle.storage.startup import StartWithWindows
from fairshuffle.ui.a11y import accessible_name, announce
from fairshuffle.ui.picker import PlaylistPicker
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.settings_window import START_FAILED, SettingsWindow
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.theme import ThemeController
from fairshuffle.ui.updates import UpdateController

EXE = Path("C:/Program Files/FairShuffle/FairShuffle.exe")


class Said:
    """Records what would have been announced to a screen reader."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, _widget: QWidget, text: str) -> None:
        if text:
            self.lines.append(text)


@pytest.fixture
def said(monkeypatch: pytest.MonkeyPatch) -> Said:
    fake = Said()
    monkeypatch.setattr("fairshuffle.ui.picker.announce", fake)
    monkeypatch.setattr("fairshuffle.ui.settings_window.announce", fake)
    return fake


@pytest.fixture
def account(qapp: QApplication) -> FakeAccount:
    return FakeAccount()


@pytest.fixture
def jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def shuffles(account: FakeAccount, jobs: HeldJobs) -> ShuffleController:
    return ShuffleController(account, runner=jobs)  # type: ignore[arg-type]


@pytest.fixture
def lists(
    account: FakeAccount, jobs: HeldJobs, monkeypatch: pytest.MonkeyPatch
) -> PlaylistController:
    monkeypatch.setattr("fairshuffle.ui.playlists.user_id", lambda _client: "fakeuser")
    return PlaylistController(account, runner=jobs)  # type: ignore[arg-type]


@pytest.fixture
def picker(
    qtbot: QtBot,
    account: FakeAccount,
    lists: PlaylistController,
    shuffles: ShuffleController,
) -> Iterator[PlaylistPicker]:
    window = PlaylistPicker(account, lists, shuffles)  # type: ignore[arg-type]
    qtbot.addWidget(window)
    yield window
    window.hide()


def load(
    jobs: HeldJobs, lists: PlaylistController, monkeypatch: pytest.MonkeyPatch, *shown: object
) -> None:
    monkeypatch.setattr(
        "fairshuffle.ui.playlists.list_editable_playlists", lambda _client, _owner: list(shown)
    )
    lists.refresh()
    jobs.release()


def tab_stops(window: QWidget) -> list[QWidget]:
    """The window's controls in the order Tab visits them, hidden ones included."""
    stops: list[QWidget] = []
    widget = window.nextInFocusChain()
    while widget is not None and widget is not window and widget not in stops:
        if widget.focusPolicy() & Qt.FocusPolicy.TabFocus and window.isAncestorOf(widget):
            stops.append(widget)
        widget = widget.nextInFocusChain()
    return stops


def test_every_picker_control_has_a_name_narrator_can_read(picker: PlaylistPicker) -> None:
    stops = tab_stops(picker)

    assert stops
    assert all(accessible_name(widget) for widget in stops), [
        type(widget).__name__ for widget in stops if not accessible_name(widget)
    ]


def test_tab_goes_through_the_picker_in_reading_order(picker: PlaylistPicker) -> None:
    order = [
        picker.search,
        picker.list,
        picker.refresh_button,
        picker.open_button,
        picker.undo_button,
        picker.cancel_button,
        picker.shuffle_button,
    ]

    stops = [widget for widget in tab_stops(picker) if widget in order]

    assert stops == order


def test_each_playlist_row_reads_its_name_and_count(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load(jobs, lists, monkeypatch, playlist(1, "Road Trip", 60))

    row = picker.filtered.index(0, 0)

    assert row.data(Qt.ItemDataRole.AccessibleTextRole) == "Road Trip, 60 items"


def test_the_spotify_logo_says_what_it_does(picker: PlaylistPicker) -> None:
    assert picker.spotify_logo.accessibleName() == "Open in Spotify"
    assert picker.spotify_logo.accessibleDescription() == picker.spotify_logo.toolTip()


def test_a_finished_shuffle_is_announced(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
    said: Said,
) -> None:
    load(jobs, lists, monkeypatch, playlist(1, "Road Trip", 60))
    monkeypatch.setattr(
        "fairshuffle.ui.shuffle.shuffle_playlist",
        lambda *_args: Outcome(Result.DONE, changed=True),
    )

    picker.shuffle_button.click()
    jobs.release()

    assert said.lines == [picker.status_label.text()]
    assert said.lines[0].startswith("Shuffled \u201cRoad Trip\u201d.")


def test_a_failed_load_is_announced_once_while_the_user_types(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
    said: Said,
) -> None:
    def unreachable(_client: object, _owner: str) -> list[object]:
        raise SpotifyUnavailable("Couldn't reach Spotify (ConnectionError).")

    monkeypatch.setattr("fairshuffle.ui.playlists.list_editable_playlists", unreachable)
    lists.refresh()
    jobs.release()
    picker.search.setText("ro")
    picker.search.setText("roa")

    assert said.lines.count("Couldn't reach Spotify (ConnectionError).") == 1


def test_why_the_list_is_empty_is_announced_once(
    picker: PlaylistPicker,
    jobs: HeldJobs,
    lists: PlaylistController,
    monkeypatch: pytest.MonkeyPatch,
    said: Said,
) -> None:
    load(jobs, lists, monkeypatch, playlist(1, "Road Trip", 60))

    picker.search.setText("zz")
    picker.search.setText("zz")  # no change, nothing new to say
    picker.search.setText("")

    assert said.lines == ["No playlists match \u201czz\u201d."]


def test_every_settings_control_has_a_name_and_tab_order(
    qtbot: QtBot, shuffles: ShuffleController
) -> None:
    window = SettingsWindow(
        shuffles,
        StartWithWindows(EXE, FakeRegistry()),
        lambda: None,
        UpdateController(lambda: None),
        ThemeController(),
    )
    qtbot.addWidget(window)

    stops = tab_stops(window)

    assert stops == [
        window.theme_list,
        window.start_box,
        window.keep_box,
        window.updates_box,
        window.change_app_button,
        window.close_button,
    ]
    assert all(accessible_name(widget) for widget in stops)
    assert window.theme_list.accessibleDescription()
    assert window.start_box.accessibleDescription()
    assert window.keep_box.accessibleDescription()
    assert window.updates_box.accessibleDescription()


def test_a_refused_start_with_windows_change_is_announced(
    qtbot: QtBot, shuffles: ShuffleController, said: Said
) -> None:
    window = SettingsWindow(shuffles, StartWithWindows(EXE, FakeRegistry(refuse=True)))
    qtbot.addWidget(window)
    window.open()

    window.start_box.setChecked(True)

    assert said.lines == [START_FAILED]
    window.hide()


def test_announce_says_nothing_for_empty_text(qtbot: QtBot) -> None:
    widget = QWidget()
    qtbot.addWidget(widget)

    announce(widget, "")  # must not raise
    announce(widget, "Shuffled.")  # no screen reader runs in tests: a no-op that must not raise
