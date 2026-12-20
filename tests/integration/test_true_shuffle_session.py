"""True shuffle (shuffle/session.py) end to end against the fake Spotify and the fake player.

Each test starts with the user listening to their playlist in the Spotify app, Spotify's own
shuffle on, partway through a song, as they would be when they tick True Shuffle in the tray.
The fake's songs are all 180 s long; a test moves the song on towards its end by setting
progress_ms, as the clock would.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from random import Random
from typing import Any

import pytest
import responses
from fakes.fake_player import FakePlayer
from fakes.fake_spotify import FakeSpotify

from fairshuffle.auth.oauth import SpotifyAuth, Tokens
from fairshuffle.config import load_settings
from fairshuffle.shuffle import session as true_shuffle
from fairshuffle.shuffle.engine import shuffled
from fairshuffle.spotify import player
from fairshuffle.spotify.client import SpotifyClient, new_session
from fairshuffle.spotify.errors import (
    DeviceRestricted,
    NoActiveDevice,
    PremiumRequired,
    SpotifyError,
)

SEED = 7
SOURCE = "spotify:playlist:fakeplaylist1"
SONGS = [f"spotify:track:fakesong{number}" for number in range(1, 251)]  # three writes' worth
NOW = SONGS[9]  # the song playing when True Shuffle is ticked
SONG_MS = 180_000  # how long every fake song is


def rng() -> Random:
    return Random(SEED)  # noqa: S311  # tests want repeatable, not secret


@pytest.fixture
def mock() -> Iterator[responses.RequestsMock]:
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


@pytest.fixture
def spotify(mock: responses.RequestsMock) -> FakeSpotify:
    fake = FakeSpotify(mock)
    fake.add_playlist("fakeplaylist1", list(SONGS))
    return fake


@pytest.fixture
def app(mock: responses.RequestsMock, spotify: FakeSpotify) -> FakePlayer:
    def resolve(uri: str) -> list[str] | None:
        found = spotify.playlists.get(uri.rsplit(":", 1)[-1])
        return [entry for entry in found.uris if entry] if found else None

    fake = FakePlayer(mock, resolve=resolve)
    fake.add_device()
    listening(fake, SONGS, NOW)
    return fake


def listening(app: FakePlayer, songs: list[str], now: str) -> None:
    """The user plays the source playlist in Spotify, with Spotify's shuffle on."""
    app.shuffle = True
    app.context_uri = SOURCE
    app.order = list(songs)
    app.position = songs.index(now)
    app.progress_ms = 42_000
    app.is_playing = True


@pytest.fixture
def client() -> Iterator[SpotifyClient]:
    with new_session() as http:
        tokens = Tokens("fake-access-token-1", "fake-refresh-token-for-tests", 3600, frozenset())
        yield SpotifyClient(SpotifyAuth(http, load_settings(), tokens), sleep=lambda _: None)


def start(client: SpotifyClient, **options: Any) -> true_shuffle.Session:
    return true_shuffle.start(client, rng=rng(), **options)


def near_the_end(app: FakePlayer, left_ms: int = 2_000) -> None:
    app.progress_ms = SONG_MS - left_ms


def hand_over(
    client: SpotifyClient, session: true_shuffle.Session, **options: Any
) -> true_shuffle.Session | true_shuffle.Look:
    options.setdefault("sleep", lambda _: None)
    options.setdefault("clock", lambda: 0.0)
    return true_shuffle.hand_over(client, session, **options)


def started_and_handed_over(client: SpotifyClient, app: FakePlayer) -> true_shuffle.Session:
    """Tick True Shuffle, then the song on plays out and our order takes over."""
    session = start(client)
    near_the_end(app)
    handed = hand_over(client, session)
    assert isinstance(handed, true_shuffle.Session)
    return handed


def expected_order() -> list[str]:
    rest = [song for song in SONGS if song != NOW]
    return shuffled(rest, rng())


def plays(app: FakePlayer) -> list[Any]:
    return [call for call in app.commands() if call.path.endswith("/play")]


# Ticking it: the song on plays out untouched (V1-4)


def test_ticking_it_leaves_the_song_on_playing_untouched(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)

    assert app.current == NOW
    assert app.progress_ms == 42_000
    assert app.context_uri == SOURCE
    assert app.is_playing
    assert plays(app) == []  # no play, so nothing restarts the song
    assert [call.path.rsplit("/", 1)[-1] for call in app.commands()] == ["shuffle"]
    assert app.shuffle is False  # a song that comes on before the hand over is the next one
    assert session.order == tuple(expected_order())  # the rest, in a fair order
    assert session.waiting_on == NOW
    assert not session.handed_over


def test_ticked_with_spotifys_shuffle_already_off_it_sends_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.shuffle = False

    start(client)

    assert app.commands() == []


def test_when_the_song_ends_our_order_takes_over_from_its_first_song(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = started_and_handed_over(client, app)

    assert app.shuffle is False
    assert app.context_uri is None
    assert app.order == expected_order()  # not the playlist order, not Spotify's shuffle
    assert app.current == expected_order()[0]
    assert app.progress_ms == 0
    assert session.handed_over and session.confirmed
    [play] = plays(app)
    assert play.body == {"uris": expected_order()}  # from the top: no position_ms to ignore


def test_the_hand_over_waits_until_just_before_the_song_ends(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    near_the_end(app, 3_000)
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        if not plays(app):
            waits.append(seconds)

    hand_over(client, session, sleep=sleep)

    assert waits == [(3_000 - true_shuffle.PLAY_LEAD_MS) / 1000]


def test_the_time_the_read_took_comes_off_the_wait(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    near_the_end(app, 3_000)
    times = iter([10.0, 10.5])
    waits: list[float] = []

    hand_over(client, session, sleep=waits.append, clock=lambda: next(times))

    assert waits[0] == pytest.approx((3_000 - true_shuffle.PLAY_LEAD_MS - 500) / 1000)


@pytest.mark.parametrize(
    ("left_ms", "playing"),
    [(60_000, True), (2_000, False)],
    ids=["too-early", "paused"],
)
def test_too_early_or_paused_it_waits_and_changes_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, left_ms: int, playing: bool
) -> None:
    session = start(client)
    near_the_end(app, left_ms)
    app.is_playing = playing
    before = len(app.commands())

    seen = hand_over(client, session)

    assert isinstance(seen, true_shuffle.Look)
    assert seen.seen is true_shuffle.Seen.PLAYING_OUT
    assert seen.ms_left == (left_ms if playing else None)
    assert len(app.commands()) == before
    assert app.current == NOW


def test_unticked_while_it_waits_for_the_end_nothing_is_played(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    near_the_end(app)

    seen = hand_over(client, session, still_wanted=lambda: False)

    assert isinstance(seen, true_shuffle.Look)
    assert plays(app) == []


def test_unticked_after_the_play_nothing_more_is_sent(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.shuffle = True
    app.deferred_shuffle = True  # the first play starts on Spotify's pick, so it would go again
    near_the_end(app)
    answers = iter([True, True])  # wanted up to the play, then the user unticks

    hand_over(client, session, still_wanted=lambda: next(answers, False))

    assert len(plays(app)) == 1


def test_unticked_before_the_wait_nothing_is_sent(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.shuffle = True  # would need turning off again
    near_the_end(app)
    before = len(app.commands())

    hand_over(client, session, still_wanted=lambda: False)

    assert len(app.commands()) == before


def test_a_song_that_comes_on_first_plays_out_instead(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.press_next()  # the user skips before the song on ends
    app.progress_ms = 5_000
    moved_on = app.current
    assert moved_on is not None

    seen = hand_over(client, session)

    assert isinstance(seen, true_shuffle.Look)
    assert seen.seen is true_shuffle.Seen.SONG_CHANGED
    assert seen.song == moved_on
    assert plays(app) == []  # the new song isn't cut either
    session = true_shuffle.adopt(session, seen.song)
    assert session.waiting_on == moved_on
    assert moved_on not in session.order
    assert len(session.order) == len(SONGS) - 2

    near_the_end(app)
    handed = hand_over(client, session)

    assert isinstance(handed, true_shuffle.Session) and handed.handed_over
    assert app.order == list(session.order)


def test_adopting_the_last_song_left_means_nothing_to_hand_over() -> None:
    waiting = true_shuffle.Session(
        source_id="fakeplaylist1",
        order=("spotify:track:fakesong2",),
        original=("spotify:track:fakesong1", "spotify:track:fakesong2"),
        skipped=0,
        left_for_later=0,
        shuffle_was_on=False,
        device_id=None,
        waiting_on="spotify:track:fakesong1",
    )

    adopted = true_shuffle.adopt(waiting, "spotify:track:fakesong2")

    assert adopted.handed_over and adopted.order == ()


def test_a_one_song_playlist_simply_plays_on(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    spotify.add_playlist("fakeplaylist1", [NOW])
    listening(app, [NOW], NOW)

    session = start(client)

    assert session.handed_over and session.order == ()
    assert app.commands() == []


# What True Shuffle sees while it is on


def test_it_sorts_what_spotify_plays(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    assert true_shuffle.look(player.playback_state(client), session).seen is (
        true_shuffle.Seen.PLAYING_OUT
    )

    near_the_end(app)
    handed = hand_over(client, session)
    assert isinstance(handed, true_shuffle.Session)
    app.press_next()
    assert true_shuffle.look(player.playback_state(client), handed).seen is true_shuffle.Seen.OURS

    app.context_uri = "spotify:playlist:fakeotherplaylist"  # the user starts another playlist
    seen = true_shuffle.look(player.playback_state(client), handed)
    assert seen.seen is true_shuffle.Seen.NEW_PLAYLIST
    assert seen.playlist_id == "fakeotherplaylist"

    listening(app, SONGS, NOW)  # or the same playlist again: it gets a fresh order too
    seen = true_shuffle.look(player.playback_state(client), handed)
    assert seen.seen is true_shuffle.Seen.NEW_PLAYLIST
    assert seen.playlist_id == "fakeplaylist1"

    app.context_uri = "spotify:album:fakealbum1"
    assert true_shuffle.look(player.playback_state(client), handed).seen is true_shuffle.Seen.OTHER
    assert true_shuffle.look(None, None).seen is true_shuffle.Seen.OTHER


def test_with_nothing_dealt_yet_any_playlist_is_new(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    seen = true_shuffle.look(player.playback_state(client), None)

    assert seen.seen is true_shuffle.Seen.NEW_PLAYLIST
    assert seen.playlist_id == "fakeplaylist1"


def test_a_playlist_started_while_on_keeps_the_shuffle_setting_from_before(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    first = started_and_handed_over(client, app)
    assert first.shuffle_was_on is True
    listening(app, SONGS, NOW)
    app.shuffle = False  # True Shuffle turned it off for the first playlist

    second = start(client, previous=first)

    assert second.shuffle_was_on is True  # unticking still puts the user's own setting back


# The order


def test_the_playlist_playing_is_never_changed(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    started_and_handed_over(client, app)

    assert spotify.playlists["fakeplaylist1"].uris == SONGS
    assert all("/fakeplaylist1/" not in call.path for call in spotify.writes())


def test_nothing_is_added_to_the_library(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    started_and_handed_over(client, app)

    assert spotify.writes() == []  # the order goes to Spotify as a song list, not a playlist
    assert app.context_uri is None


def test_a_long_playlist_plays_a_fair_sample_of_max_songs(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(true_shuffle, "MAX_SONGS", 50)

    session = started_and_handed_over(client, app)

    assert session.order == tuple(expected_order()[:50])
    assert NOW not in session.order
    assert len(set(session.order)) == 50
    assert session.left_for_later == 199  # 250, less the song that played out, less 50
    assert app.order == list(session.order)


def test_next_and_previous_in_spotify_follow_our_order(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = started_and_handed_over(client, app)

    app.press_next()
    app.press_next()
    app.press_previous()

    assert app.current == session.order[1]
    assert app.shuffle is False


def test_spotify_answering_commands_with_a_non_json_reply_still_works(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.command_reply = (200, "not json")  # the live test's failure (#117)

    session = started_and_handed_over(client, app)

    assert session.confirmed
    assert app.order == expected_order()
    assert true_shuffle.stop(client, session, sleep=lambda _: None)


def test_shuffle_off_that_lands_after_the_play_is_sent_again(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.shuffle = True  # the user turned Spotify's shuffle back on meanwhile
    app.deferred_shuffle = True  # "The order of execution is not guaranteed"
    near_the_end(app)

    handed = hand_over(client, session)

    assert isinstance(handed, true_shuffle.Session) and handed.confirmed
    assert app.shuffle is False
    assert app.order == list(session.order)
    assert len(plays(app)) == 2  # the first started on Spotify's pick of song, so it went again


def test_a_read_that_lags_the_play_is_given_a_moment_first(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    near_the_end(app)
    order: list[str] = []

    def sleep(_seconds: float) -> None:
        order.append("wait")

    def read(_reads: int) -> None:
        order.append("read")

    app.after_state_read = read

    hand_over(client, session, sleep=sleep)

    assert order == ["read", "wait", "wait", "read"]  # look, wait for the end, settle, check
    assert len(plays(app)) == 1


def test_local_files_and_missing_songs_are_left_out_and_counted(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    spotify.add_playlist(
        "fakeplaylist1", ["spotify:local:A:B:C:180", None, *SONGS[:3]], local=frozenset({0})
    )
    listening(app, SONGS[:3], SONGS[1])

    session = start(client)

    assert session.skipped == 2
    assert sorted(session.order) == sorted([SONGS[0], SONGS[2]])


def test_a_song_listed_twice_still_comes_round_again(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    songs = [SONGS[0], SONGS[1], SONGS[0]]
    spotify.add_playlist("fakeplaylist1", list[str | None](songs))
    listening(app, songs, SONGS[0])

    session = start(client)

    assert sorted(session.order) == sorted([SONGS[0], SONGS[1]])


# When there is nothing to deal, or Spotify refuses


@pytest.mark.parametrize(
    "context",
    [None, "spotify:album:fakealbum1", "spotify:collection:fakeuser"],
    ids=["nothing-or-a-song-list", "album", "liked-songs"],
)
def test_only_a_playlist_playing_now_can_be_true_shuffled(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, context: str | None
) -> None:
    app.context_uri = context

    with pytest.raises(true_shuffle.NothingToPlay, match="Play one of your playlists") as raised:
        start(client)

    assert raised.value.playlist_id is None
    assert app.commands() == []


def test_someone_elses_playlist_is_explained(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    spotify.add_playlist("fakeplaylist1", list(SONGS), editable=False)

    with pytest.raises(true_shuffle.NothingToPlay, match="you made or collaborate on") as raised:
        start(client)

    assert raised.value.playlist_id == "fakeplaylist1"  # so it isn't tried again and again
    assert app.shuffle is True  # nothing changed in Spotify


def test_a_playlist_of_only_local_files_has_nothing_to_play(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    spotify.add_playlist("fakeplaylist1", ["spotify:local:A:B:C:180"], local=frozenset({0}))

    with pytest.raises(true_shuffle.NothingToPlay, match="Local files"):
        start(client)

    assert app.commands() == []


def test_with_no_spotify_app_open_nothing_changes(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.devices[0].is_active = False

    with pytest.raises(NoActiveDevice):
        start(client)

    assert app.commands() == []


def test_a_device_that_takes_no_commands_is_told_before_anything_changes(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.devices[0].is_restricted = True

    with pytest.raises(DeviceRestricted):
        start(client)

    assert app.commands() == []


def test_spotify_open_with_nothing_playing_asks_for_a_playlist(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.context_uri, app.order, app.is_playing = None, [], False

    with pytest.raises(true_shuffle.NothingToPlay, match="Play one of your playlists"):
        start(client)

    assert app.commands() == []


def test_a_free_account_is_told_before_playback_changes(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.premium = False

    with pytest.raises(PremiumRequired):
        start(client)

    assert app.shuffle is True  # the user's own shuffle setting is untouched


def test_a_failed_hand_over_puts_spotifys_shuffle_back(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = start(client)
    near_the_end(app)

    def refused(*_args: object, **_kwargs: object) -> None:
        raise SpotifyError("Spotify had a problem (502).")

    monkeypatch.setattr(player, "play", refused)

    with pytest.raises(SpotifyError):
        hand_over(client, session)

    assert app.shuffle is True  # back to how the user had it
    assert app.context_uri == SOURCE


# Turning it off


def test_turning_it_off_goes_back_to_the_playlist_from_the_song_playing_now(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = started_and_handed_over(client, app)
    app.press_next()
    now = app.current
    assert now is not None

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.shuffle is True  # back to how the user had it
    # With Spotify's shuffle back on, the fake plays the playlist back to front from there.
    assert app.order[app.position] == list(reversed(SONGS))[SONGS.index(now)]


def test_turning_it_off_before_the_hand_over_only_puts_shuffle_back(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.shuffle is True
    assert app.current == NOW and app.progress_ms == 42_000
    assert plays(app) == []


def test_turning_it_off_before_the_hand_over_after_moving_on_changes_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.context_uri = "spotify:album:fakealbum1"
    before = len(app.commands())

    assert not true_shuffle.stop(client, session, sleep=lambda _: None)

    assert len(app.commands()) == before


def test_turning_it_off_puts_shuffle_back_when_the_play_lands_last(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    # Live test run 4 (#161): the play landed after the shuffle and left it off.
    session = started_and_handed_over(client, app)
    app.play_resets_shuffle = True

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.shuffle is True
    shuffles = [call for call in app.commands() if call.path.endswith("/shuffle")]
    assert shuffles[-1].query["state"] == ["true"]
    assert plays(app)[-1].body is not None and "context_uri" in plays(app)[-1].body
    assert len([call for call in plays(app) if call.body and "context_uri" in call.body]) == 1


def test_turning_it_off_with_shuffle_off_before_leaves_it_off(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.shuffle = False
    session = started_and_handed_over(client, app)

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.shuffle is False


def test_turning_it_off_after_moving_on_in_spotify_changes_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = started_and_handed_over(client, app)
    app.context_uri = "spotify:playlist:fakeotherplaylist"
    before = len(app.commands())

    assert not true_shuffle.stop(client, session, sleep=lambda _: None)

    assert len(app.commands()) == before


def test_turning_it_off_while_paused_stays_paused(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = started_and_handed_over(client, app)
    app.is_playing = False

    true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.is_playing is False


def test_the_log_has_counts_but_no_songs_or_playlists(
    client: SpotifyClient,
    spotify: FakeSpotify,
    app: FakePlayer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    session = started_and_handed_over(client, app)
    true_shuffle.stop(client, session, sleep=lambda _: None)

    assert "fakesong" not in caplog.text
    assert "fakeplaylist1" not in caplog.text
    assert "249 songs" in caplog.text
    assert "fakesong" not in repr(session)
