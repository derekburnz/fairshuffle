"""True shuffle (shuffle/session.py) end to end against the fake Spotify and the fake player.

Each test starts with the user listening to their playlist in the Spotify app, Spotify's own
shuffle on, partway through a song, as they would be when they tick True Shuffle in the tray.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from random import Random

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


def start(client: SpotifyClient) -> true_shuffle.Session:
    return true_shuffle.start(client, rng=rng(), sleep=lambda _: None)


def expected_order() -> list[str]:
    rest = [song for song in SONGS if song != NOW]
    return [NOW, *shuffled(rest, rng())]


def test_the_song_on_now_carries_on_and_the_rest_follow_in_our_order(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)

    assert app.shuffle is False
    assert app.order == expected_order()  # not the playlist order, not Spotify's shuffle
    assert app.current == NOW
    assert app.progress_ms == 42_000  # same point in the song, so the music doesn't jump
    assert app.is_playing
    assert session.confirmed
    assert session.order == tuple(expected_order())


def test_a_song_change_while_the_playlist_is_read_is_the_song_that_carries_on(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    # Live test run 4 (#160): the song on changed between the first read and the play.
    def next_song_after_first_read(reads: int) -> None:
        if reads == 1:
            app.press_next()
            app.progress_ms = 5_000

    app.after_state_read = next_song_after_first_read

    session = start(client)

    moved_on = SONGS[SONGS.index(NOW) + 1]
    assert session.order[0] == moved_on
    assert app.current == moved_on
    assert app.progress_ms == 5_000  # the newer read's point in the song


def test_a_song_list_that_starts_at_0_s_jumps_back_to_the_same_point(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.uris_ignore_position = True  # live test run 5 (#160)

    start(client)

    assert app.current == NOW
    assert app.progress_ms == 42_000
    seeks = [call for call in app.commands() if call.path.endswith("/seek")]
    assert [call.query["position_ms"] for call in seeks] == [["42000"]]


def test_no_seek_when_the_play_kept_the_point(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    start(client)

    assert not [call for call in app.commands() if call.path.endswith("/seek")]


def test_both_reads_are_logged_without_songs(
    client: SpotifyClient,
    spotify: FakeSpotify,
    app: FakePlayer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)

    start(client)

    assert "Player read again before dealing: same song yes, 42 s then 42 s in" in caplog.text
    assert "fakesong" not in caplog.text


def test_a_different_playlist_by_the_second_read_keeps_the_first(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    def other_playlist_after_first_read(reads: int) -> None:
        if reads == 1:
            app.context_uri = "spotify:playlist:fakeotherplaylist"

    app.after_state_read = other_playlist_after_first_read

    session = start(client)

    assert session.order[0] == NOW  # dealt for the playlist whose songs were read


def test_the_playlist_playing_is_never_changed(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    start(client)

    assert spotify.playlists["fakeplaylist1"].uris == SONGS
    assert all("/fakeplaylist1/" not in call.path for call in spotify.writes())


def test_nothing_is_added_to_the_library(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    start(client)

    assert spotify.writes() == []  # the order goes to Spotify as a song list, not a playlist
    assert app.context_uri is None
    [first, *_] = [call for call in app.commands() if call.path.endswith("/play")]
    assert first.body is not None and first.body["uris"] == expected_order()


def test_a_long_playlist_plays_a_fair_sample_of_max_songs(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(true_shuffle, "MAX_SONGS", 50)

    session = start(client)

    assert session.order == tuple(expected_order()[:50])
    assert session.order[0] == NOW
    assert len(set(session.order)) == 50
    assert session.left_for_later == 200
    assert app.order == list(session.order)


def test_it_knows_while_our_order_is_still_playing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.press_next()
    assert true_shuffle.is_ours(player.playback_state(client), session)

    listening(app, SONGS, NOW)  # the user picks the playlist again in Spotify
    assert not true_shuffle.is_ours(player.playback_state(client), session)


def test_next_and_previous_in_spotify_follow_our_order(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)

    app.press_next()
    app.press_next()
    app.press_previous()

    assert app.current == session.order[1]
    assert app.shuffle is False


def test_spotify_answering_commands_with_a_non_json_reply_still_works(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.command_reply = (200, "not json")  # the live test's failure (#117)

    session = start(client)

    assert session.confirmed
    assert app.order == expected_order()
    assert true_shuffle.stop(client, session, sleep=lambda _: None)


def test_shuffle_off_that_lands_after_the_play_is_sent_again(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.deferred_shuffle = True  # "The order of execution is not guaranteed"

    session = start(client)

    assert session.confirmed
    assert app.shuffle is False
    assert app.order == list(session.order)
    plays = [call for call in app.commands() if call.path.endswith("/play")]
    assert len(plays) == 2  # the first started on Spotify's pick of song, so it went again


def test_ticked_while_paused_it_stays_paused(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.is_playing = False

    start(client)

    assert app.current == NOW
    assert app.is_playing is False


def test_local_files_and_missing_songs_are_left_out_and_counted(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    spotify.add_playlist(
        "fakeplaylist1", ["spotify:local:A:B:C:180", None, *SONGS[:3]], local=frozenset({0})
    )
    listening(app, SONGS[:3], SONGS[1])

    session = start(client)

    assert session.skipped == 2
    assert session.order[0] == SONGS[1]
    assert sorted(session.order) == sorted(SONGS[:3])


def test_a_song_listed_twice_still_plays_twice(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    songs = [SONGS[0], SONGS[1], SONGS[0]]
    spotify.add_playlist("fakeplaylist1", list[str | None](songs))
    listening(app, songs, SONGS[0])

    session = start(client)

    assert sorted(session.order) == sorted(songs)


@pytest.mark.parametrize(
    "context",
    [None, "spotify:album:fakealbum1", "spotify:collection:fakeuser"],
    ids=["nothing-or-a-song-list", "album", "liked-songs"],
)
def test_only_a_playlist_playing_now_can_be_true_shuffled(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, context: str | None
) -> None:
    app.context_uri = context

    with pytest.raises(true_shuffle.NothingToPlay, match="Play one of your playlists"):
        start(client)

    assert app.commands() == []


def test_someone_elses_playlist_is_explained(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    spotify.add_playlist("fakeplaylist1", list(SONGS), editable=False)

    with pytest.raises(true_shuffle.NothingToPlay, match="you made or collaborate on"):
        start(client)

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


def test_a_failed_play_puts_spotifys_shuffle_back(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(*_args: object, **_kwargs: object) -> None:
        raise SpotifyError("Spotify had a problem (502).")

    monkeypatch.setattr(player, "play", refused)

    with pytest.raises(SpotifyError):
        start(client)

    assert app.shuffle is True  # back to how the user had it
    assert app.context_uri == SOURCE


def test_turning_it_off_goes_back_to_the_playlist_from_the_song_playing_now(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.press_next()
    now = app.current
    assert now is not None

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.shuffle is True  # back to how the user had it
    # With Spotify's shuffle back on, the fake plays the playlist back to front from there.
    assert app.order[app.position] == list(reversed(SONGS))[SONGS.index(now)]


def test_turning_it_off_puts_shuffle_back_when_the_play_lands_last(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    # Live test run 4 (#161): the play landed after the shuffle and left it off.
    session = start(client)
    app.play_resets_shuffle = True

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.shuffle is True
    shuffles = [call for call in app.commands() if call.path.endswith("/shuffle")]
    assert shuffles[-1].query["state"] == ["true"]
    plays = [call for call in app.commands() if call.path.endswith("/play")]
    assert plays[-1].body is not None and "context_uri" in plays[-1].body
    assert len([call for call in plays if call.body and "context_uri" in call.body]) == 1


def test_turning_it_off_with_shuffle_off_before_leaves_it_off(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.shuffle = False
    session = start(client)

    assert true_shuffle.stop(client, session, sleep=lambda _: None)

    assert app.context_uri == SOURCE
    assert app.shuffle is False


def test_turning_it_off_after_moving_on_in_spotify_changes_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.context_uri = "spotify:playlist:fakeotherplaylist"
    before = len(app.commands())

    assert not true_shuffle.stop(client, session, sleep=lambda _: None)

    assert len(app.commands()) == before


def test_turning_it_off_while_paused_stays_paused(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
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

    session = start(client)
    true_shuffle.stop(client, session, sleep=lambda _: None)

    assert "fakesong" not in caplog.text
    assert "fakeplaylist1" not in caplog.text
    assert "250 songs" in caplog.text
    assert "fakesong" not in repr(session)
