"""The now playing panel's controller (ui/now_playing.py) against the fake Spotify player."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest
import responses
from fakes.fake_player import FakePlayer
from fakes.ui_fakes import FakeAccount, HeldJobs
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from fairshuffle.auth.oauth import SpotifyAuth, Tokens
from fairshuffle.config import load_settings
from fairshuffle.spotify import player
from fairshuffle.spotify.client import API_BASE, SpotifyClient, new_session
from fairshuffle.ui.covers import CoverLoader
from fairshuffle.ui.now_playing import (
    NEEDS_PLAYBACK_SIGN_IN,
    NEXT_TIP,
    NOT_SIGNED_IN,
    NOTHING_PLAYING,
    PANEL_WIDTH,
    PAUSE_TIP,
    PLAY_TIP,
    POLL_MS,
    PREVIOUS_TIP,
    QUEUE_EVERY,
    SETTLE_MS,
    Command,
    NowPlayingController,
    NowPlayingPanel,
    PanelState,
    PanelStatus,
    minutes,
)

SONGS = [f"spotify:track:fakesong{number}" for number in range(1, 8)]


def run_now(job: Callable[[], Any], done: Callable[[Any], None]) -> None:
    done(job())


@pytest.fixture
def spotify() -> Iterator[responses.RequestsMock]:
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


@pytest.fixture
def fake(spotify: responses.RequestsMock) -> FakePlayer:
    fake = FakePlayer(spotify)
    fake.add_device()
    return fake


@pytest.fixture
def account(qapp: QApplication) -> Iterator[FakeAccount]:
    with new_session() as http:
        tokens = Tokens("fake-access-token-1", "fake-refresh-token-for-tests", 3600, frozenset())
        account = FakeAccount()
        account.client = SpotifyClient(
            SpotifyAuth(http, load_settings(), tokens), sleep=lambda _: None
        )
        yield account


def controller(account: FakeAccount, runner: Any = run_now) -> NowPlayingController:
    return NowPlayingController(account, runner=runner)  # type: ignore[arg-type]


def gets(fake: FakePlayer) -> list[str]:
    return [call.path.removeprefix("/v1") for call in fake.calls if call.method == "GET"]


def playing(fake: FakePlayer, account: FakeAccount) -> None:
    assert isinstance(account.client, SpotifyClient)
    player.play(account.client, uris=SONGS)
    fake.calls.clear()


def test_the_panel_shows_the_song_its_cover_and_whats_next(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    panel = controller(account)

    panel.watch(True)

    status = panel.status
    assert status.state is PanelState.PLAYING
    assert status.song is not None
    assert status.song.uri == SONGS[0]
    assert status.song.image_url == "https://i.scdn.co/image/fake-cover"
    assert status.is_playing
    assert [song.uri for song in status.upcoming] == SONGS[1:]
    assert gets(fake) == ["/me/player", "/me/player/queue"]


def test_it_looks_only_while_the_panel_is_on_screen(fake: FakePlayer, account: FakeAccount) -> None:
    panel = controller(account)
    assert not panel.watching
    assert fake.calls == []

    panel.watch(True)
    assert panel.watching
    assert panel.poll_timer.interval() == POLL_MS

    panel.watch(False)
    assert not panel.watching
    assert not panel.settle_timer.isActive()


def test_the_queue_is_read_again_only_when_it_may_have_changed(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)
    fake.calls.clear()

    panel.look()
    assert gets(fake) == ["/me/player"]  # same song: no queue read

    fake.press_next()  # skipped in the Spotify app itself
    fake.calls.clear()
    panel.look()
    panel.look()
    assert gets(fake) == ["/me/player", "/me/player", "/me/player/queue"]
    assert panel.status.song is not None
    assert panel.status.song.uri == SONGS[1]
    assert [song.uri for song in panel.status.upcoming] == SONGS[2:]


def test_the_queue_is_read_now_and_then_for_songs_added_in_spotify(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)
    fake.calls.clear()

    for _ in range(QUEUE_EVERY):
        panel.look()

    assert gets(fake).count("/me/player/queue") == 1


def test_pause_and_play(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)

    panel.press(Command.PLAY_PAUSE)
    assert not fake.is_playing
    assert panel.settle_timer.isActive()
    assert panel.settle_timer.interval() == SETTLE_MS
    panel.look()  # what the settle timer does
    assert not panel.status.is_playing

    panel.press(Command.PLAY_PAUSE)
    assert fake.is_playing


def test_next_and_previous_follow_spotify(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)

    panel.press(Command.NEXT)
    panel.look()
    assert panel.status.song is not None
    assert panel.status.song.uri == SONGS[1]
    assert [song.uri for song in panel.status.upcoming] == SONGS[2:]

    panel.press(Command.PREVIOUS)
    panel.look()
    assert panel.status.song is not None
    assert panel.status.song.uri == SONGS[0]

    sent = [(call.method, call.path) for call in fake.commands()]
    assert ("POST", "/v1/me/player/next") in sent
    assert ("POST", "/v1/me/player/previous") in sent
    # Each command names the device it was checked against.
    assert all(call.query.get("device_id") == ["fake-device-1"] for call in fake.commands())


def test_a_second_press_waits_for_the_first(account: FakeAccount, fake: FakePlayer) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()  # the first look

    panel.press(Command.NEXT)
    panel.press(Command.NEXT)
    panel.look()  # a look waits too
    assert len(jobs.jobs) == 1
    assert panel.status.busy

    jobs.release()
    assert not panel.status.busy
    assert fake.position == 1


def test_a_refused_command_says_why_and_keeps_the_song(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)
    fake.premium = False

    panel.press(Command.NEXT)

    assert panel.status.state is PanelState.PLAYING
    assert panel.status.message == player.PREMIUM
    assert not panel.status.busy


def test_no_active_device_says_to_open_spotify(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)
    fake.devices[0].is_active = False

    panel.press(Command.PLAY_PAUSE)
    assert panel.status.message == player.NO_DEVICE

    panel.look()
    assert panel.status.state is PanelState.NOTHING_PLAYING
    assert panel.status.message == NOTHING_PLAYING
    assert panel.status.upcoming == ()


def test_buttons_do_nothing_when_nothing_plays(fake: FakePlayer, account: FakeAccount) -> None:
    panel = controller(account)
    panel.watch(True)

    panel.press(Command.NEXT)

    assert fake.commands() == []
    assert panel.status.state is PanelState.NOTHING_PLAYING


def test_a_failed_look_keeps_what_was_shown(
    fake: FakePlayer, account: FakeAccount, spotify: responses.RequestsMock
) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)
    shown = panel.status
    spotify.reset()
    spotify.get(
        f"{API_BASE}/me/player",
        status=500,
        json={"error": {"status": 500, "message": "Server error"}},
    )

    panel.look()

    assert panel.status == shown


def test_signed_out_it_asks_for_a_sign_in_and_reads_nothing(
    fake: FakePlayer, qapp: QApplication
) -> None:
    account = FakeAccount(signed_in=False)
    panel = controller(account)

    panel.watch(True)

    assert panel.status == PanelStatus(PanelState.NOT_SIGNED_IN, message=NOT_SIGNED_IN)
    assert fake.calls == []


def test_without_the_playback_sign_in_it_says_which_item_to_pick(
    fake: FakePlayer, qapp: QApplication
) -> None:
    account = FakeAccount()
    account.status = replace(account.status, playback=False)
    panel = controller(account)

    panel.watch(True)

    assert panel.status.state is PanelState.NEEDS_PLAYBACK_SIGN_IN
    assert panel.status.message == NEEDS_PLAYBACK_SIGN_IN
    assert fake.calls == []


def test_a_sign_out_drops_a_look_under_way(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)

    account.sign_out()
    jobs.release()

    assert panel.status.state is PanelState.NOT_SIGNED_IN
    assert panel.status.song is None


def test_song_titles_stay_out_of_the_status_repr(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)

    assert "Song" not in repr(panel.status)
    assert "Fake Artist" not in repr(panel.status)


# The panel -----------------------------------------------------------------------------------


class FakePanelController(QObject):
    """Just what NowPlayingPanel reads from the controller, with the presses recorded."""

    status_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.status = PanelStatus(PanelState.NOTHING_PLAYING, message=NOTHING_PLAYING)
        self.pressed: list[Command] = []
        self.watched: list[bool] = []

    def press(self, command: Command) -> None:
        self.pressed.append(command)

    def watch(self, on: bool) -> None:
        self.watched.append(on)

    def show(self, status: PanelStatus) -> None:
        self.status = status
        self.status_changed.emit(status)


def song(number: int, title: str | None = None, ms: int | None = 221_000) -> player.NowPlaying:
    return player.NowPlaying(
        f"spotify:track:fakesong{number}",
        title or f"Fake Song {number}",
        "Fake Artist",
        f"https://i.scdn.co/image/fakecover{number}",
        ms,
    )


def teal() -> QImage:
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    return image


@pytest.fixture
def fake_controller(qapp: QApplication) -> FakePanelController:
    return FakePanelController()


@pytest.fixture
def opened_songs() -> list[str]:
    return []


@pytest.fixture
def cover_jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def panel(
    qtbot: QtBot,
    fake_controller: FakePanelController,
    opened_songs: list[str],
    cover_jobs: HeldJobs,
) -> NowPlayingPanel:
    def open_song(uri: str) -> bool:
        opened_songs.append(uri)
        return True

    widget = NowPlayingPanel(
        fake_controller,  # type: ignore[arg-type]
        covers=CoverLoader(runner=cover_jobs, fetch=lambda _url: teal()),
        small_covers=CoverLoader(runner=cover_jobs, fetch=lambda _url: teal()),
        open_song=open_song,
    )
    qtbot.addWidget(widget)
    return widget


def playing_status(**changes: Any) -> PanelStatus:
    values: dict[str, Any] = {
        "state": PanelState.PLAYING,
        "song": song(1),
        "is_playing": True,
        "progress_ms": 84_000,
        "upcoming": (song(2), song(3)),
    }
    values.update(changes)
    return PanelStatus(**values)


def test_nothing_playing_says_so_and_hides_the_buttons(panel: NowPlayingPanel) -> None:
    panel.show()

    assert panel.message.text() == NOTHING_PLAYING
    assert panel.controls.isHidden()
    assert panel.cover.isHidden()
    assert panel.queue_list.count() == 0
    assert panel.width() == PANEL_WIDTH


def test_a_song_shows_its_cover_names_time_and_whats_next(
    panel: NowPlayingPanel, fake_controller: FakePanelController, cover_jobs: HeldJobs
) -> None:
    panel.show()
    fake_controller.show(playing_status())
    assert len(cover_jobs.jobs) == 3  # the big cover, then the two in Up next
    while cover_jobs.jobs:
        cover_jobs.release()

    assert panel.title.full_text() == "Fake Song 1"
    assert panel.artist.full_text() == "Fake Artist"
    assert panel.elapsed.text() == "1:24"
    assert panel.length.text() == "3:41"
    assert panel.time_bar.value() == 84_000
    assert not panel.controls.isHidden()
    assert panel.message.isHidden()
    pixmap = panel.cover.pixmap()
    assert pixmap.toImage().pixelColor(pixmap.width() // 2, pixmap.height() // 2) == QColor("teal")
    assert [panel.queue_list.item(row).text() for row in range(2)] == [
        "Fake Song 2\nFake Artist",
        "Fake Song 3\nFake Artist",
    ]
    assert not panel.queue_list.item(0).icon().isNull()
    assert panel.play_button.accessibleName() == PAUSE_TIP


def test_the_buttons_send_their_commands(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    fake_controller.show(playing_status(is_playing=False))
    assert panel.play_button.toolTip() == PLAY_TIP

    panel.previous_button.click()
    panel.play_button.click()
    panel.next_button.click()

    assert fake_controller.pressed == [Command.PREVIOUS, Command.PLAY_PAUSE, Command.NEXT]
    assert panel.next_button.toolTip() == NEXT_TIP
    assert panel.previous_button.accessibleName() == PREVIOUS_TIP


def test_the_buttons_wait_while_a_command_runs(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    fake_controller.show(playing_status(busy=True))

    assert not panel.next_button.isEnabled()
    assert not panel.play_button.isEnabled()


def test_it_watches_only_while_on_screen(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    assert fake_controller.watched == []

    panel.show()
    panel.hide()

    assert fake_controller.watched == [True, False]


def test_the_time_moves_between_looks(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    panel.show()
    fake_controller.show(playing_status(progress_ms=220_500))
    assert panel.tick_timer.isActive()

    panel.tick_timer.timeout.emit()

    assert panel.elapsed.text() == "3:41"  # never past the end
    fake_controller.show(playing_status(is_playing=False))
    assert not panel.tick_timer.isActive()


def test_a_long_title_is_cut_with_the_whole_title_in_a_tooltip(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    long_title = "A Very Long Song Title " * 6
    panel.show()
    fake_controller.show(playing_status(song=song(1, long_title)))

    assert panel.title.text().endswith("\u2026")
    assert panel.title.toolTip() == long_title
    assert panel.width() == PANEL_WIDTH


def test_the_spotify_logo_opens_the_song(
    panel: NowPlayingPanel, fake_controller: FakePanelController, opened_songs: list[str]
) -> None:
    assert not panel.spotify_logo.isEnabled()
    fake_controller.show(playing_status())

    panel.spotify_logo.click()

    assert opened_songs == ["spotify:track:fakesong1"]


def test_a_failed_command_is_shown_under_the_song(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    panel.show()
    fake_controller.show(playing_status(message=player.PREMIUM))

    assert panel.message.text() == player.PREMIUM
    assert not panel.message.isHidden()
    assert not panel.cover.isHidden()


@pytest.mark.parametrize(
    ("ms", "text"),
    [(None, "0:00"), (0, "0:00"), (65_400, "1:05"), (3_725_000, "1:02:05"), (-5, "0:00")],
)
def test_minutes(ms: int | None, text: str) -> None:
    assert minutes(ms) == text
