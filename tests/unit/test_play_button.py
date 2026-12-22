"""The Play button on each playlist in the picker, and its controller (V1-19)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest
from fakes.ui_fakes import FakeAccount, HeldJobs, playlist
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHelpEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem, QToolTip
from pytestqt.qtbot import QtBot
from test_true_shuffle_toggle import session

from fairshuffle.shuffle.play import PlayCancelled, Played
from fairshuffle.spotify.errors import NoActiveDevice, SignInRequired
from fairshuffle.ui import play as play_ui
from fairshuffle.ui import true_shuffle as toggle_module
from fairshuffle.ui.account import UNEXPECTED
from fairshuffle.ui.picker import PLAY_TIP, PlaylistPicker
from fairshuffle.ui.play import (
    NEEDS_PLAYBACK_SIGN_IN,
    NOT_SIGNED_IN,
    SIGN_IN_AGAIN,
    TRUE_SHUFFLE_BUSY,
    PlayController,
    PlayFinished,
)
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import Action, Progress, ShuffleController
from fairshuffle.ui.true_shuffle import ToggleState, ToggleStatus, TrueShuffleController


class FakePlay:
    """Stands in for shuffle/play.play_playlist."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, bool, object]] = []
        self.result: object = Played(started_spotify=True)

    def __call__(
        self, _client: object, playlist_id: str, _app: object, *, fair: bool, previous: object,
        sleep: Any,
    ) -> object:  # fmt: skip
        self.asked.append((playlist_id, fair, previous))
        if self.result == "wait":
            sleep(60)
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FakeApp:
    brought_back = 0

    def bring_back(self) -> None:
        self.brought_back += 1


@pytest.fixture
def spotify(monkeypatch: pytest.MonkeyPatch) -> FakePlay:
    fake = FakePlay()
    monkeypatch.setattr(play_ui, "play_playlist", fake)
    return fake


@pytest.fixture
def account(qapp: QApplication) -> FakeAccount:
    account = FakeAccount()
    account.status = replace(account.status, playback=True)
    return account


@pytest.fixture
def toggle(account: FakeAccount, monkeypatch: pytest.MonkeyPatch) -> TrueShuffleController:
    monkeypatch.setattr(toggle_module, "_look", lambda _client, _session: None)
    return TrueShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]


@pytest.fixture
def jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def app() -> FakeApp:
    return FakeApp()


@pytest.fixture
def controller(
    account: FakeAccount,
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    app: FakeApp,
    spotify: FakePlay,
) -> PlayController:
    return PlayController(account, toggle, app=app, runner=jobs)  # type: ignore[arg-type]


@pytest.fixture
def ended(controller: PlayController) -> list[PlayFinished]:
    seen: list[PlayFinished] = []
    controller.finished.connect(seen.append)
    return seen


ONE = playlist(1, "Road Trip", 60)
TWO = playlist(2, "Focus", 35)


def turn_on(toggle: TrueShuffleController, **changes: Any) -> None:
    toggle._session = session(**changes)
    toggle._set(ToggleStatus(ToggleState.ON))


# The controller


def test_play_runs_one_at_a_time_and_says_when_it_plays(
    controller: PlayController, jobs: HeldJobs, spotify: FakePlay, ended: list[PlayFinished]
) -> None:
    controller.play(ONE)
    assert controller.starting == ONE
    controller.play(TWO)  # ignored: one is being started
    assert len(jobs.jobs) == 1

    jobs.release()

    assert spotify.asked == [("fakeplaylist1", False, None)]
    assert controller.starting is None
    assert ended == [PlayFinished(ONE, fair=False)]


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (NoActiveDevice("Open it."), "Open it."),
        (SignInRequired("over"), SIGN_IN_AGAIN),
        (RuntimeError("a bug"), UNEXPECTED),
    ],
)
def test_a_failure_says_why(
    controller: PlayController,
    jobs: HeldJobs,
    spotify: FakePlay,
    ended: list[PlayFinished],
    result: Exception,
    message: str,
) -> None:
    spotify.result = result
    controller.play(ONE)
    jobs.release()

    assert ended == [PlayFinished(ONE, fair=False, message=message)]
    assert controller.starting is None


def test_it_needs_a_sign_in_that_allows_playback(
    controller: PlayController, account: FakeAccount, jobs: HeldJobs, ended: list[PlayFinished]
) -> None:
    account.status = replace(account.status, playback=False)
    controller.play(ONE)
    account.sign_out()
    controller.play(ONE)

    assert [finished.message for finished in ended] == [NEEDS_PLAYBACK_SIGN_IN, NOT_SIGNED_IN]
    assert jobs.jobs == []


def test_with_true_shuffle_on_it_follows_the_new_order(
    controller: PlayController,
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    spotify: FakePlay,
    ended: list[PlayFinished],
) -> None:
    turn_on(toggle, source_id="fakeplaylist9")
    before = toggle.session
    toggle.hand_over_timer.start(60_000)
    fresh = session(handed_over=True)
    spotify.result = Played(started_spotify=False, session=fresh)

    controller.play(ONE)

    assert toggle.status.state is ToggleState.STARTING  # the switch waits
    assert not toggle.hand_over_timer.isActive()  # the old order can't come after the new one
    assert not toggle.watch_timer.isActive()

    jobs.release()

    assert spotify.asked == [("fakeplaylist1", True, before)]
    assert toggle.status == ToggleStatus(ToggleState.ON)  # no notification: the picker says it
    assert toggle.session is fresh
    assert toggle.watch_timer.isActive()
    assert ended == [PlayFinished(ONE, fair=True)]


def test_a_failed_play_leaves_true_shuffle_as_it_was(
    controller: PlayController, toggle: TrueShuffleController, jobs: HeldJobs, spotify: FakePlay
) -> None:
    turn_on(toggle)
    before = toggle.session
    spotify.result = NoActiveDevice("Open it.")

    controller.play(ONE)
    jobs.release()

    assert toggle.status.state is ToggleState.ON
    assert toggle.session is before
    assert toggle.watch_timer.isActive()


def test_it_waits_for_true_shuffle_to_turn_off(
    controller: PlayController,
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    ended: list[PlayFinished],
) -> None:
    toggle._set(ToggleStatus(ToggleState.STOPPING))
    controller.play(ONE)

    assert ended == [PlayFinished(ONE, fair=False, message=TRUE_SHUFFLE_BUSY)]
    assert jobs.jobs == []


def test_signing_out_or_quitting_stops_the_wait(
    controller: PlayController,
    account: FakeAccount,
    toggle: TrueShuffleController,
    jobs: HeldJobs,
    spotify: FakePlay,
    ended: list[PlayFinished],
) -> None:
    turn_on(toggle)
    spotify.result = "wait"
    controller.play(ONE)
    account.sign_out()
    assert controller.starting is None

    jobs.release()  # its wait of 60 s ends at once

    assert ended == []
    assert toggle.status.state is ToggleState.OFF


def test_cancelled_is_a_quiet_spotify_error() -> None:
    assert str(PlayCancelled("Cancelled.")) == "Cancelled."


# The button in the picker


@pytest.fixture
def picker(
    qtbot: QtBot,
    account: FakeAccount,
    controller: PlayController,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[PlaylistPicker]:
    monkeypatch.setattr("fairshuffle.ui.playlists.user_id", lambda _client: "fakeuser")
    monkeypatch.setattr(
        "fairshuffle.ui.playlists.list_editable_playlists", lambda _client, _owner: [ONE, TWO]
    )
    list_jobs = HeldJobs()
    lists = PlaylistController(account, runner=list_jobs)  # type: ignore[arg-type]
    shuffles = ShuffleController(account, runner=HeldJobs())  # type: ignore[arg-type]
    window = PlaylistPicker(
        account,  # type: ignore[arg-type]
        lists,
        shuffles,
        opener=lambda _url: True,
        play=controller,
    )
    qtbot.addWidget(window)
    lists.refresh()
    list_jobs.release()
    window.show()
    yield window
    window.hide()


def button_centre(picker: PlaylistPicker, row: int) -> QPoint:
    area = picker.list.visualRect(picker.filtered.index(row, 0))
    return picker.rows.play_rect(area).center()


def click(qtbot: QtBot, picker: PlaylistPicker, position: QPoint) -> None:
    qtbot.mouseClick(picker.list.viewport(), Qt.MouseButton.LeftButton, pos=position)


def move(picker: PlaylistPicker, position: QPoint) -> None:
    where = QPointF(position)
    none = Qt.MouseButton.NoButton
    event = QMouseEvent(
        QEvent.Type.MouseMove, where, where, none, none, Qt.KeyboardModifier.NoModifier
    )
    QApplication.sendEvent(picker.list.viewport(), event)


def test_clicking_play_on_a_row_plays_that_playlist(
    picker: PlaylistPicker, jobs: HeldJobs, spotify: FakePlay, qtbot: QtBot
) -> None:
    click(qtbot, picker, button_centre(picker, 1))

    assert picker.status_label.text() == "Starting “Focus” in Spotify…"
    assert not picker.rows.play_enabled
    click(qtbot, picker, button_centre(picker, 0))  # greyed out meanwhile
    assert len(jobs.jobs) == 1

    jobs.release()

    assert spotify.asked == [("fakeplaylist2", False, None)]
    assert picker.status_label.text() == "Playing “Focus” from track 1."
    assert picker.rows.play_enabled


def test_a_click_beside_the_button_only_selects(
    picker: PlaylistPicker, jobs: HeldJobs, qtbot: QtBot
) -> None:
    beside = button_centre(picker, 1) - QPoint(60, 0)
    click(qtbot, picker, beside)

    assert jobs.jobs == []
    assert picker.selected_playlist_id() == "fakeplaylist2"


def test_a_press_dragged_onto_the_button_doesnt_play(
    picker: PlaylistPicker, jobs: HeldJobs, qtbot: QtBot
) -> None:
    left, view = Qt.MouseButton.LeftButton, picker.list.viewport()
    qtbot.mousePress(view, left, pos=button_centre(picker, 0))
    qtbot.mouseRelease(view, left, pos=button_centre(picker, 1))

    assert jobs.jobs == []


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_in_the_list_plays_the_selected_playlist(
    picker: PlaylistPicker, jobs: HeldJobs, spotify: FakePlay, qtbot: QtBot, key: Qt.Key
) -> None:
    picker.list.setCurrentIndex(picker.filtered.index(1, 0))
    qtbot.keyClick(picker.list, key)
    jobs.release()

    assert spotify.asked == [("fakeplaylist2", False, None)]


def test_a_failure_and_a_fair_order_show_under_the_list(
    picker: PlaylistPicker, controller: PlayController
) -> None:
    controller.finished.emit(PlayFinished(ONE, fair=True))
    assert picker.status_label.text() == "Playing “Road Trip” in a fair random order."

    controller.finished.emit(PlayFinished(ONE, fair=True, message="Open Spotify."))
    assert picker.status_label.text() == "Open Spotify."


def test_play_waits_while_a_shuffle_rewrites_a_playlist(
    picker: PlaylistPicker, jobs: HeldJobs, qtbot: QtBot
) -> None:
    picker._shuffles._running = Progress(Action.SHUFFLE, ONE)
    picker.show_running(picker._shuffles.running)

    click(qtbot, picker, button_centre(picker, 0))
    qtbot.keyClick(picker.list, Qt.Key.Key_Return)

    assert jobs.jobs == []


def test_the_button_lights_up_under_the_mouse(picker: PlaylistPicker) -> None:
    before = picker.list.viewport().grab().toImage()
    move(picker, button_centre(picker, 1))
    assert picker.rows.hovered == "fakeplaylist2"
    assert picker.list.viewport().grab().toImage() != before

    QApplication.sendEvent(picker.list.viewport(), QEvent(QEvent.Type.Leave))
    assert picker.rows.hovered is None


def test_the_buttons_tooltip_says_what_it_does(
    picker: PlaylistPicker, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(QToolTip, "showText", lambda _at, text, *_rest: shown.append(text))
    index = picker.filtered.index(0, 0)
    option = QStyleOptionViewItem()
    option.rect = picker.list.visualRect(index)  # type: ignore[attr-defined]
    centre = button_centre(picker, 0)
    event = QHelpEvent(QEvent.Type.ToolTip, centre, picker.list.viewport().mapToGlobal(centre))

    assert picker.rows.helpEvent(event, picker.list, option, index)
    assert shown == [PLAY_TIP]


def test_open_in_spotify_brings_a_hidden_spotify_back(picker: PlaylistPicker, app: FakeApp) -> None:
    picker.open_in_spotify()
    assert app.brought_back == 1


def test_a_screen_reader_hears_that_enter_plays(picker: PlaylistPicker) -> None:
    index = picker.filtered.index(0, 0)
    assert "Enter" in index.data(Qt.ItemDataRole.AccessibleDescriptionRole)
