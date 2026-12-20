"""The now playing panel's controller (ui/now_playing.py) against the fake Spotify player."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import pytest
import responses
from fakes.fake_player import FakePlayer
from fakes.ui_fakes import FakeAccount, HeldJobs
from PySide6.QtWidgets import QApplication

from fairshuffle.auth.oauth import SpotifyAuth, Tokens
from fairshuffle.config import load_settings
from fairshuffle.spotify import player
from fairshuffle.spotify.client import API_BASE, SpotifyClient, new_session
from fairshuffle.ui.now_playing import (
    NEEDS_PLAYBACK_SIGN_IN,
    NOT_SIGNED_IN,
    NOTHING_PLAYING,
    POLL_MS,
    QUEUE_EVERY,
    SETTLE_MS,
    Command,
    NowPlayingController,
    PanelState,
    PanelStatus,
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
