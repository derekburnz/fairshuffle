"""Play (shuffle/play.py) end to end against the fake Spotify and the fake player (V1-19)."""

from __future__ import annotations

from collections.abc import Iterator
from random import Random
from typing import Any

import pytest
import responses
from fakes.fake_player import FakePlayer
from fakes.fake_spotify import FakeSpotify

from fairshuffle.auth.oauth import SpotifyAuth, Tokens
from fairshuffle.config import load_settings
from fairshuffle.shuffle import play as play_module
from fairshuffle.shuffle import session as true_shuffle
from fairshuffle.shuffle.play import NOT_CONNECTED, NOT_READY, PlayCancelled, play_playlist
from fairshuffle.spotify.client import SpotifyClient, new_session
from fairshuffle.spotify.errors import (
    DeviceRestricted,
    NoActiveDevice,
    PremiumRequired,
    SignInRequired,
    SpotifyError,
)

PC = "FAKE-PC"
PLAYLIST = "fakeplaylist1"
SOURCE = f"spotify:playlist:{PLAYLIST}"
SONGS = [f"spotify:track:fakesong{number}" for number in range(1, 121)]


@pytest.fixture(autouse=True)
def pc_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("platform.node", lambda: PC)
    monkeypatch.delenv("COMPUTERNAME", raising=False)


@pytest.fixture
def mock() -> Iterator[responses.RequestsMock]:
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


@pytest.fixture
def spotify(mock: responses.RequestsMock) -> FakeSpotify:
    fake = FakeSpotify(mock)
    fake.add_playlist(PLAYLIST, list(SONGS))
    return fake


@pytest.fixture
def connect(mock: responses.RequestsMock, spotify: FakeSpotify) -> FakePlayer:
    """Spotify Connect with no device yet."""

    def resolve(uri: str) -> list[str] | None:
        found = spotify.playlists.get(uri.rsplit(":", 1)[-1])
        return [entry for entry in found.uris if entry] if found else None

    return FakePlayer(mock, resolve=resolve)


@pytest.fixture
def client() -> Iterator[SpotifyClient]:
    with new_session() as http:
        tokens = Tokens("fake-access-token-1", "fake-refresh-token-for-tests", 3600, frozenset())
        yield SpotifyClient(SpotifyAuth(http, load_settings(), tokens), sleep=lambda _: None)


class FakeApp:
    """The Spotify app on this PC. Started, it shows up in Connect after some seconds."""

    def __init__(self, connect: FakePlayer, running: bool = False, takes: float = 3) -> None:
        self._connect = connect
        self.is_running = running
        self.takes: float | None = takes  # None: it never connects
        self.log: list[str] = []
        self.clock = 0.0
        self._started_at: float | None = None

    def running(self) -> bool:
        return self.is_running

    def start(self) -> None:
        self.log.append("start")
        self.is_running = True
        self._started_at = self.clock

    def tuck_away(self) -> bool:
        self.log.append("tuck")
        return True

    def bring_back(self) -> None:
        self.log.append("bring back")

    def sleep(self, seconds: float) -> None:
        self.clock += seconds
        if self._started_at is None or self.takes is None:
            return
        if self.clock - self._started_at >= self.takes and not self._connect.devices:
            self._connect.add_device("fake-pc-device", name=PC, is_active=False)


@pytest.fixture
def app(connect: FakePlayer) -> FakeApp:
    return FakeApp(connect)


def press(client: SpotifyClient, app: FakeApp, **options: Any) -> play_module.Played:
    options.setdefault("fair", False)
    return play_playlist(client, PLAYLIST, app, sleep=app.sleep, **options)


# Spotify closed: it starts in the background


def test_with_spotify_closed_it_starts_hidden_and_plays_from_track_1(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    played = press(client, app)

    assert played.started_spotify and played.session is None
    assert app.log[0] == "start"
    assert set(app.log[1:]) == {"tuck"}  # hidden all along, never brought back
    assert connect.context_uri == SOURCE
    assert connect.current == SONGS[0]
    assert connect.is_playing and not connect.shuffle


def test_with_true_shuffle_on_a_fair_order_plays_from_its_first_song(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    fair = list(reversed(SONGS))
    monkeypatch.setattr(true_shuffle, "shuffled", lambda songs, _rng: list(reversed(songs)))

    played = press(client, app, fair=True)

    assert connect.context_uri is None
    assert connect.order == fair
    assert connect.current == fair[0] and connect.is_playing
    session = played.session
    assert session is not None and session.handed_over and session.confirmed
    assert session.source_id == PLAYLIST and session.device_id == "fake-pc-device"


def test_an_app_that_quit_a_moment_ago_is_started_again(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    connect.add_device("fake-pc-device", name=PC, is_active=True)  # Spotify still lists it

    assert press(client, app).started_spotify
    assert app.log[0] == "start"


def test_an_app_that_never_connects_comes_back_to_the_taskbar(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    app.takes = None

    with pytest.raises(NoActiveDevice, match="check that you're signed in") as error:
        press(client, app)

    assert str(error.value) == NOT_CONNECTED
    assert app.log[-1] == "bring back"
    assert play_module.CONNECT_SECONDS <= app.clock <= play_module.CONNECT_SECONDS + 1
    assert connect.commands() == []


@pytest.mark.parametrize("error", [SignInRequired("over"), ValueError("a bug")])
def test_any_failure_after_starting_it_brings_the_window_back(
    client: SpotifyClient, app: FakeApp, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def play(*_args: Any, **_options: Any) -> None:
        raise error

    monkeypatch.setattr(play_module.player, "play", play)

    with pytest.raises(type(error)):
        press(client, app)

    assert app.log[-1] == "bring back"


def test_a_playlist_that_cant_be_played_starts_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakeApp
) -> None:
    spotify.add_playlist(PLAYLIST, [])

    with pytest.raises(true_shuffle.NothingToPlay, match="no songs yet"):
        press(client, app, fair=True)

    assert app.log == ["bring back"]  # never started; shows only what an earlier Play hid


# Spotify open already: its window is left alone


def test_an_open_app_plays_without_being_started_or_hidden(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    app.is_running = True
    connect.add_device("fake-pc-device", name=PC, is_active=False)
    connect.shuffle = True

    assert not press(client, app).started_spotify

    assert app.log == []
    assert connect.order == SONGS and connect.current == SONGS[0]
    assert not connect.shuffle


def test_it_plays_where_spotify_is_active(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    connect.add_device("fake-phone", name="Fake phone", type="Smartphone", is_active=True)

    assert not press(client, app).started_spotify  # no need for the app on this PC

    assert app.log == []
    assert connect.active is not None and connect.active.id == "fake-phone"
    assert connect.is_playing


def test_an_open_app_that_isnt_listed_says_to_wait(client: SpotifyClient, app: FakeApp) -> None:
    app.is_running = True

    with pytest.raises(NoActiveDevice) as error:
        press(client, app)

    assert str(error.value) == NOT_READY
    assert app.log == ["bring back"]  # shows it only if an earlier Play had hidden it


@pytest.mark.parametrize("running", [True, False], ids=["open", "closed"])
def test_it_never_plays_on_another_computer_by_guessing(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp, running: bool
) -> None:
    app.is_running = running
    app.takes = None
    connect.add_device("fake-work-pc", name="Work", is_active=False)

    with pytest.raises(NoActiveDevice):
        press(client, app)

    assert connect.commands() == []


def test_a_device_that_isnt_ready_is_tried_again(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    app.is_running = True
    connect.add_device("fake-pc-device", name=PC, is_active=False)
    real_play = play_module.player.play
    refusals = [NoActiveDevice("not yet"), NoActiveDevice("not yet")]

    def play(*args: Any, **options: Any) -> None:
        if refusals:
            raise refusals.pop()
        real_play(*args, **options)

    monkeypatch.setattr(play_module.player, "play", play)

    press(client, app)

    assert connect.is_playing


# Refusals and reading back


def test_shuffle_that_turns_off_late_doesnt_restart_the_song(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    app.is_running = True
    connect.add_device("fake-pc-device", name=PC)
    connect.shuffle = True
    connect.deferred_shuffle = True

    press(client, app)

    assert not connect.shuffle
    assert connect.context_uri == SOURCE


def test_free_accounts_and_restricted_devices_say_why(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    app.is_running = True
    device = connect.add_device("fake-pc-device", name=PC)
    connect.premium = False
    with pytest.raises(PremiumRequired):
        press(client, app)

    device.is_restricted = True
    with pytest.raises(DeviceRestricted):
        press(client, app)


def test_quitting_stops_the_wait_at_once(client: SpotifyClient, app: FakeApp) -> None:
    def sleep(_seconds: float) -> None:
        raise PlayCancelled("Cancelled.")

    with pytest.raises(PlayCancelled):
        play_playlist(client, PLAYLIST, app, fair=False, sleep=sleep)

    assert app.log == ["start", "bring back"]


# The fair order


def test_the_shuffle_setting_from_before_true_shuffle_carries_over(
    client: SpotifyClient, connect: FakePlayer, app: FakeApp
) -> None:
    app.is_running = True
    connect.add_device("fake-pc-device", name=PC)
    connect.shuffle = True
    first = press(client, app, fair=True).session
    assert first is not None and first.shuffle_was_on

    second = press(client, app, fair=True, previous=first).session

    assert second is not None and second.shuffle_was_on  # though it was off by then


def test_every_song_is_dealt_the_first_place_fairly(
    client: SpotifyClient, spotify: FakeSpotify
) -> None:
    spotify.add_playlist(PLAYLIST, list(SONGS[:4]))
    rng = Random(7)  # noqa: S311  # tests want repeatable, not secret
    firsts = [true_shuffle.deal_fresh(client, PLAYLIST, rng=rng).order[0] for _ in range(400)]

    assert all(70 <= firsts.count(song) <= 130 for song in SONGS[:4])


def test_someone_elses_playlist_or_only_local_files_cant_be_dealt(
    client: SpotifyClient, spotify: FakeSpotify
) -> None:
    spotify.add_playlist(PLAYLIST, list(SONGS), editable=False)
    with pytest.raises(true_shuffle.NothingToPlay, match="made or collaborate"):
        true_shuffle.deal_fresh(client, PLAYLIST)

    spotify.add_playlist(PLAYLIST, ["spotify:local:a:b:c:1"], local=frozenset({0}))
    with pytest.raises(SpotifyError, match="Local files"):
        true_shuffle.deal_fresh(client, PLAYLIST)
