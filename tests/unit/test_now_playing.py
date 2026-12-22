"""The now playing panel's controller (ui/now_playing.py) against the fake Spotify player."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest
import responses
from fakes.fake_player import FakePlayer
from fakes.ui_fakes import FakeAccount, HeldJobs
from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QToolButton
from pytestqt.qtbot import QtBot

from fairshuffle.auth.oauth import SpotifyAuth, Tokens
from fairshuffle.config import load_settings
from fairshuffle.spotify import player
from fairshuffle.spotify.client import API_BASE, SpotifyClient, new_session
from fairshuffle.ui.covers import CoverLoader
from fairshuffle.ui.now_playing import (
    BUTTON_BORDER,
    BUTTON_FILL,
    BUTTON_OFF_SYMBOL,
    BUTTON_PRESSED,
    BUTTON_SYMBOL,
    MAIN_BUTTON,
    NEEDS_PLAYBACK_SIGN_IN,
    NEXT_TIP,
    NO_VOLUME_TIP,
    NOT_SIGNED_IN,
    NOTHING_PLAYING,
    PANEL_WIDTH,
    PAUSE_TIP,
    PLAY_TIP,
    POLL_MS,
    PREVIOUS_TIP,
    QUEUE_EVERY,
    SETTLE_MS,
    SMALL_BUTTON,
    VOLUME_HOLD_MS,
    VOLUME_ICON,
    VOLUME_PAGE,
    VOLUME_SEND_MS,
    VOLUME_STEP,
    VOLUME_TIP,
    Command,
    NowPlayingController,
    NowPlayingPanel,
    PanelState,
    PanelStatus,
    Symbol,
    button_style,
    minutes,
    speaker_pixmap,
    symbol_pixmap,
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


# The volume slider's side of the controller (V1-25) ----------------------------------------------


def volumes_sent(fake: FakePlayer) -> list[str]:
    return [
        call.query["volume_percent"][0]
        for call in fake.commands()
        if call.path.endswith("/me/player/volume")
    ]


def gap_over(panel: NowPlayingController) -> None:
    """What the volume timer does when VOLUME_SEND_MS has passed since the last change went out."""
    panel.volume_timer.stop()
    panel.volume_timer.timeout.emit()


def test_a_look_reads_the_volume_and_whether_it_can_change(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    fake.devices[0].volume_percent = 64
    panel = controller(account)

    panel.watch(True)
    assert (panel.status.volume, panel.status.can_set_volume) == (64, True)

    fake.devices[0].supports_volume = False  # a phone or a speaker with its own volume buttons
    panel.look()
    assert (panel.status.volume, panel.status.can_set_volume) == (64, False)


def test_the_slider_sets_spotifys_volume_at_once(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)
    shown: list[PanelStatus] = []
    panel.status_changed.connect(shown.append)
    fake.calls.clear()

    panel.set_volume(30)

    assert fake.devices[0].volume_percent == 30
    call = fake.commands()[-1]
    assert (call.method, call.path) == ("PUT", "/v1/me/player/volume")
    assert call.query == {"volume_percent": ["30"], "device_id": ["fake-device-1"]}
    assert panel.status.volume == 30
    assert not panel.status.busy
    assert shown == []  # the slider already shows it: no redraw of the panel for each step
    assert gets(fake) == []  # and no extra read to find the device


def test_a_drag_sends_only_the_newest_volume(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()  # the first look

    for percent in (10, 20, 30, 40):
        panel.set_volume(percent)
    assert len(jobs.jobs) == 1  # the first went out, the rest wait for it

    jobs.release()
    assert volumes_sent(fake) == ["10"]
    assert panel.volume_timer.isActive() and panel.volume_timer.interval() == VOLUME_SEND_MS
    assert jobs.jobs == []  # 40 waits for the gap since the last one

    gap_over(panel)
    jobs.release()
    assert volumes_sent(fake) == ["10", "40"]  # 20 and 30 never left the app
    assert fake.devices[0].volume_percent == 40
    gap_over(panel)
    assert jobs.jobs == []  # nothing left to send


def test_a_slow_volume_change_is_never_overtaken(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()

    panel.set_volume(10)
    panel.set_volume(40)
    gap_over(panel)  # the gap is over, but 10 is still on its way
    assert len(jobs.jobs) == 1

    jobs.release()  # 10 is back: 40 goes out right away
    assert len(jobs.jobs) == 1
    jobs.release()
    assert volumes_sent(fake) == ["10", "40"]


def test_spotifys_old_answer_does_not_pull_the_slider_back(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)

    panel.set_volume(30)
    assert panel.volume_hold_timer.isActive()
    assert panel.volume_hold_timer.interval() == VOLUME_HOLD_MS
    fake.devices[0].volume_percent = 50  # Spotify still says the volume from before
    panel.look()
    assert panel.status.volume == 30

    panel.volume_hold_timer.stop()  # later, a volume set in the Spotify app itself is believed
    fake.devices[0].volume_percent = 80
    panel.look()
    assert panel.status.volume == 80


def test_a_refused_volume_says_why_and_the_slider_goes_back(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()
    fake.premium = False

    panel.set_volume(30)
    panel.set_volume(35)  # still waiting when the refusal comes back
    jobs.release()

    assert panel.status.message == player.PREMIUM
    assert panel.settle_timer.isActive()
    assert not panel.volume_hold_timer.isActive()
    gap_over(panel)
    assert jobs.jobs == []  # what was waiting is dropped, not sent after a refusal
    assert volumes_sent(fake) == ["30"]
    panel.look()  # what the settle timer does
    jobs.release()
    assert panel.status.volume == 50

    fake.premium = True
    panel.set_volume(40)
    jobs.release()
    assert fake.devices[0].volume_percent == 40
    assert panel.status.message is None  # a change that worked clears the old refusal


def test_volume_does_nothing_when_it_cannot(fake: FakePlayer, account: FakeAccount) -> None:
    panel = controller(account)
    panel.watch(True)
    panel.set_volume(30)  # nothing is playing
    assert fake.commands() == []

    playing(fake, account)
    fake.devices[0].supports_volume = False
    panel.look()
    panel.set_volume(30)  # the device keeps its own volume
    assert fake.commands() == []
    assert panel.status.volume == 50


def test_a_volume_past_the_ends_is_pulled_in(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    panel = controller(account)
    panel.watch(True)

    panel.set_volume(140)
    panel.set_volume(-5)
    gap_over(panel)

    assert volumes_sent(fake) == ["100", "0"]


def test_the_buttons_still_work_while_the_volume_changes(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()

    panel.set_volume(30)
    assert not panel.status.busy  # the volume doesn't grey Previous, Play and Next
    panel.press(Command.NEXT)
    assert len(jobs.jobs) == 2

    jobs.release()
    jobs.release()
    assert fake.position == 1
    assert fake.devices[0].volume_percent == 30


def test_a_sign_out_drops_a_volume_change_under_way(fake: FakePlayer, account: FakeAccount) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()
    panel.set_volume(30)
    panel.set_volume(60)

    account.sign_out()
    jobs.release()

    assert panel.status.state is PanelState.NOT_SIGNED_IN
    assert panel.status.volume is None
    assert not panel.volume_timer.isActive()
    assert not panel.volume_hold_timer.isActive()
    assert jobs.jobs == []  # 60 is not sent for the account that signed out


def test_a_change_of_account_never_lets_two_volumes_out_at_once(
    fake: FakePlayer, account: FakeAccount
) -> None:
    playing(fake, account)
    jobs = HeldJobs()
    panel = controller(account, jobs)
    panel.watch(True)
    jobs.release()
    panel.set_volume(30)  # on its way

    account.status_changed.emit(account.status)  # the account reports again, still signed in
    jobs.release(1)  # the look that follows shows the song again
    panel.set_volume(60)
    assert len(jobs.jobs) == 1  # 60 waits: 30 has not come back yet

    jobs.release()
    assert len(jobs.jobs) == 1  # now 60 goes
    jobs.release()
    assert volumes_sent(fake) == ["30", "60"]
    assert fake.devices[0].volume_percent == 60


# The panel -----------------------------------------------------------------------------------


class FakePanelController(QObject):
    """Just what NowPlayingPanel reads from the controller, with the presses recorded."""

    status_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.status = PanelStatus(PanelState.NOTHING_PLAYING, message=NOTHING_PLAYING)
        self.pressed: list[Command] = []
        self.watched: list[bool] = []
        self.volumes: list[int] = []

    def press(self, command: Command) -> None:
        self.pressed.append(command)

    def watch(self, on: bool) -> None:
        self.watched.append(on)

    def set_volume(self, percent: int) -> None:
        self.volumes.append(percent)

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


# The playback buttons: white with an outline and dark symbols in light and dark mode (V1-17)


def symbol_image(symbol: Symbol, colour: str = BUTTON_SYMBOL, side: int = 22) -> QImage:
    return symbol_pixmap(symbol, side, 1.0, colour).toImage()


def icon_image(button: QToolButton, mode: QIcon.Mode = QIcon.Mode.Normal) -> QImage:
    size = button.iconSize()
    return button.icon().pixmap(size, 1.0, mode).toImage()


@pytest.mark.parametrize("window", ["#202020", "#f3f3f3"], ids=["dark", "light"])
def test_the_buttons_are_white_on_a_dark_and_a_light_window(
    panel: NowPlayingPanel, fake_controller: FakePanelController, window: str
) -> None:
    palette = QPalette(panel.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(window))
    palette.setColor(QPalette.ColorRole.Button, QColor(window))
    panel.setPalette(palette)
    panel.show()
    fake_controller.show(playing_status())

    for button in (panel.previous_button, panel.play_button, panel.next_button):
        image = button.grab().toImage()
        # Just inside the top of the circle, clear of the symbol in the middle.
        fill = image.pixelColor(image.width() // 2, round(image.height() * 0.12))
        assert fill.lightness() >= QColor(BUTTON_PRESSED).lightness()
        style = button.styleSheet()
        assert f"background-color: {BUTTON_FILL}" in style
        assert f"border: 1px solid {BUTTON_BORDER}" in style
        # The symbol is dark whatever the window's colours are.
        symbol = icon_image(button)
        dark = [
            symbol.pixelColor(x, y)
            for x in range(symbol.width())
            for y in range(symbol.height())
            if symbol.pixelColor(x, y).alpha() == 255
        ]
        assert dark and all(colour.lightness() < 60 for colour in dark)


def test_the_outline_shows_on_a_light_window() -> None:
    fill, border = QColor(BUTTON_FILL), QColor(BUTTON_BORDER)

    assert fill == QColor("white")
    assert contrast(fill, border) >= 3.0  # WCAG's floor for the outline of a control
    assert contrast(fill, QColor(BUTTON_SYMBOL)) >= 4.5
    assert contrast(QColor("#f3f3f3"), border) >= 3.0  # against a light window too


def contrast(first: QColor, second: QColor) -> float:
    def luminance(colour: QColor) -> float:
        def channel(value: float) -> float:
            return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

        return (
            0.2126 * channel(colour.redF())
            + 0.7152 * channel(colour.greenF())
            + 0.0722 * channel(colour.blueF())
        )

    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_each_symbol_has_its_own_shape() -> None:
    images = [symbol_image(symbol) for symbol in Symbol]

    for index, image in enumerate(images):
        assert all(image != other for other in images[index + 1 :])
    middle = 11
    assert symbol_image(Symbol.PLAY).pixelColor(middle, middle).alpha() == 255  # a solid triangle
    assert symbol_image(Symbol.PAUSE).pixelColor(middle, middle).alpha() == 0  # the gap
    assert symbol_image(Symbol.PAUSE).pixelColor(7, middle).alpha() == 255  # its left bar
    # Next's triangle narrows to the right, toward its bar; Previous's narrows to the left.
    left, right = 8, 13
    next_song, previous = symbol_image(Symbol.NEXT), symbol_image(Symbol.PREVIOUS)
    assert column_ink(next_song, right) < column_ink(next_song, left)
    assert column_ink(previous, left) < column_ink(previous, right)


def column_ink(image: QImage, x: int) -> int:
    """How much of one column of pixels a symbol covers."""
    return sum(image.pixelColor(x, y).alpha() for y in range(image.height()))


def test_play_turns_into_pause_while_a_song_plays(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    middle = panel.play_button.iconSize().width() // 2

    fake_controller.show(playing_status(is_playing=True))
    assert icon_image(panel.play_button).pixelColor(middle, middle).alpha() == 0  # two bars

    fake_controller.show(playing_status(is_playing=False))
    assert icon_image(panel.play_button).pixelColor(middle, middle).alpha() == 255  # a triangle


def test_a_greyed_button_gets_a_grey_symbol(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    fake_controller.show(playing_status(busy=True))
    size = panel.next_button.iconSize()
    x, y = size.width() // 3, size.height() // 2  # inside Next's triangle

    normal = icon_image(panel.next_button).pixelColor(x, y)
    greyed = icon_image(panel.next_button, QIcon.Mode.Disabled).pixelColor(x, y)

    assert not panel.next_button.isEnabled()
    assert normal == QColor(BUTTON_SYMBOL)
    assert greyed == QColor(BUTTON_OFF_SYMBOL)
    assert "QToolButton:disabled" in panel.next_button.styleSheet()


def test_the_play_button_is_the_biggest(panel: NowPlayingPanel) -> None:
    assert panel.play_button.width() == MAIN_BUTTON
    assert panel.next_button.width() == panel.previous_button.width() == SMALL_BUTTON
    assert MAIN_BUTTON > SMALL_BUTTON
    assert f"border-radius: {MAIN_BUTTON // 2}px" in button_style(MAIN_BUTTON)  # a circle


# The volume slider (V1-25) ------------------------------------------------------------------------


def test_the_slider_shows_spotifys_volume(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    panel.show()
    assert not panel.volume_row.isVisible()  # nothing is playing

    fake_controller.show(playing_status(volume=64, can_set_volume=True))

    assert panel.volume_row.isVisible()
    assert panel.volume_slider.isEnabled()
    assert (panel.volume_slider.minimum(), panel.volume_slider.maximum()) == (0, 100)
    assert panel.volume_slider.value() == 64
    assert panel.volume_slider.toolTip() == "Volume in Spotify: 64%"
    assert panel.volume_slider.accessibleName() == "Volume"
    assert panel.volume_slider.accessibleDescription() == "Volume in Spotify: 64%"
    assert fake_controller.volumes == []  # showing Spotify's volume is not a change of ours


def test_moving_the_slider_sets_the_volume(
    qtbot: QtBot, panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    panel.show()
    fake_controller.show(playing_status(volume=64, can_set_volume=True))

    panel.volume_slider.setValue(30)  # what a drag does at each step
    qtbot.keyClick(panel.volume_slider, Qt.Key.Key_Right)
    qtbot.keyClick(panel.volume_slider, Qt.Key.Key_PageUp)

    assert fake_controller.volumes == [30, 30 + VOLUME_STEP, 30 + VOLUME_STEP + VOLUME_PAGE]
    assert panel.volume_slider.toolTip() == VOLUME_TIP.format(percent=42)


def test_a_click_on_the_track_goes_there(
    qtbot: QtBot, panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    panel.show()
    fake_controller.show(playing_status(volume=10, can_set_volume=True))
    slider = panel.volume_slider
    spot = QPoint(round(slider.width() * 0.75), slider.height() // 2)

    qtbot.mouseClick(slider, Qt.MouseButton.LeftButton, pos=spot)

    # Three quarters along, give or take the handle's width in this Windows style: not one page
    # step up from 10, which is all Qt's own slider does for a click on the track.
    assert 65 <= slider.value() <= 85
    assert fake_controller.volumes[-1] == slider.value()
    assert not slider.isSliderDown()


def test_a_device_with_its_own_volume_greys_the_slider(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    panel.show()

    fake_controller.show(playing_status(volume=64, can_set_volume=False))

    assert panel.volume_row.isVisible()
    assert not panel.volume_slider.isEnabled()
    assert panel.volume_slider.value() == 64
    assert panel.volume_slider.toolTip() == NO_VOLUME_TIP
    assert panel.volume_icon.toolTip() == NO_VOLUME_TIP


def test_spotifys_answer_does_not_move_a_slider_that_is_held(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    fake_controller.show(playing_status(volume=64, can_set_volume=True))

    panel.volume_slider.setSliderDown(True)
    fake_controller.show(playing_status(volume=20, can_set_volume=True))
    assert panel.volume_slider.value() == 64

    panel.volume_slider.setSliderDown(False)
    fake_controller.show(playing_status(volume=20, can_set_volume=True))
    assert panel.volume_slider.value() == 20
    assert fake_controller.volumes == []


def test_an_unknown_volume_leaves_the_slider_where_it_was(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    fake_controller.show(playing_status(volume=64, can_set_volume=True))

    fake_controller.show(playing_status(volume=None, can_set_volume=True))

    assert panel.volume_slider.value() == 64


def ink(pixmap: QPixmap) -> list[QColor]:
    image = pixmap.toImage()
    return [
        image.pixelColor(x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() == 255
    ]


def test_the_speaker_is_crossed_out_at_zero(
    panel: NowPlayingPanel, fake_controller: FakePanelController
) -> None:
    fake_controller.show(playing_status(volume=40, can_set_volume=True))
    loud = panel.volume_icon.pixmap().toImage()

    panel.volume_slider.setValue(0)
    muted = panel.volume_icon.pixmap().toImage()

    assert muted != loud
    ratio = panel.devicePixelRatioF()
    assert muted == speaker_pixmap(VOLUME_ICON, ratio, text_colour(panel), muted=True).toImage()
    assert fake_controller.volumes == [0]


def text_colour(panel: NowPlayingPanel) -> QColor:
    return panel.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.WindowText)


@pytest.mark.parametrize(("window", "text"), [("#202020", "#ffffff"), ("#f3f3f3", "#1a1a1a")])
def test_the_speaker_takes_the_windows_text_colour(
    panel: NowPlayingPanel, fake_controller: FakePanelController, window: str, text: str
) -> None:
    fake_controller.show(playing_status(volume=40, can_set_volume=True))
    palette = QPalette(panel.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(window))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(text))

    panel.setPalette(palette)  # what a switch between light and dark mode does

    drawn = ink(panel.volume_icon.pixmap())
    assert drawn and all(colour == QColor(text) for colour in drawn)
