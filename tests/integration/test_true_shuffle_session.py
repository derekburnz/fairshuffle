"""True shuffle (shuffle/session.py) end to end against the fake Spotify and the fake player.

Each test starts with the user listening to their playlist in the Spotify app, Spotify's own
shuffle on, partway through a song, as they would be when they tick True Shuffle in the tray.
The fake's songs are all 180 s long; a test moves the song on towards its end by setting
progress_ms, as the clock would.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import replace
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
    PlayerRefused,
    PremiumRequired,
    RateLimited,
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


def through_the_queue(
    client: SpotifyClient, app: FakePlayer, session: true_shuffle.Session
) -> true_shuffle.Session:
    """Spotify refuses to queue any more (as if the next top up was refused), then the song on
    ends and Spotify plays the queued songs, each seen by look() and adopted, as the toggle
    does. Leaves the last queued song playing, the one the hand over (V1-5) waits for."""
    session = replace(session, queue_stopped=True)
    for _ in session.queued:
        app.press_next()
        seen = true_shuffle.look(player.playback_state(client), session)
        assert seen.seen is true_shuffle.Seen.SONG_CHANGED
        session = true_shuffle.adopt(session, seen.song)
        session = true_shuffle.top_up(client, session, check_queue=True)
    app.progress_ms = 42_000
    return session


def started_and_handed_over(client: SpotifyClient, app: FakePlayer) -> true_shuffle.Session:
    """Tick True Shuffle, Spotify refuses to queue more, then the song on and the queued songs
    play out and the rest of our order takes over as a song list."""
    session = through_the_queue(client, app, start(client))
    near_the_end(app)
    handed = hand_over(client, session)
    assert isinstance(handed, true_shuffle.Session)
    return handed


def expected_order() -> list[str]:
    """Every song after the one on, in the fair order."""
    rest = [song for song in SONGS if song != NOW]
    return shuffled(rest, rng())


AHEAD = true_shuffle.QUEUE_AHEAD


def queued_now() -> list[str]:
    return expected_order()[:AHEAD]


def handed() -> list[str]:
    """The songs handed over when Spotify refuses to queue more after the first AHEAD."""
    return expected_order()[AHEAD:]


def plays(app: FakePlayer) -> list[Any]:
    return [call for call in app.commands() if call.path.endswith("/play")]


# Ticking it: the song on plays out untouched (V1-5)


def test_ticking_it_leaves_the_song_on_playing_untouched(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)

    assert app.current == NOW
    assert app.progress_ms == 42_000
    assert app.context_uri == SOURCE
    assert app.is_playing
    assert plays(app) == []  # no play, so nothing restarts the song
    assert [call.path.rsplit("/", 1)[-1] for call in app.commands()] == ["shuffle"] + [
        "queue"
    ] * AHEAD
    assert app.shuffle is False
    assert app.queue == queued_now()  # Up next follows the fair order at once (V1-23)
    assert session.queued == tuple(queued_now())
    assert session.order == tuple(expected_order()[AHEAD:])  # queued later, one by one
    assert session.waiting_on == NOW
    assert not session.handed_over


def test_next_plays_the_fair_order_straight_away(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    start(client)

    app.press_next()  # the user skips the song on

    assert app.current == expected_order()[0]
    assert app.context_uri == SOURCE  # a queued song plays inside the playlist, untouched


def test_a_short_playlist_is_queued_whole(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    songs = SONGS[:4]
    spotify.add_playlist("fakeplaylist1", list[str | None](songs))
    listening(app, songs, songs[0])

    session = start(client)

    assert len(session.queued) == 3 and session.order == ()
    assert not session.hands_over and not session.wants_more


# Keeping the queue topped up (V1-23)


def play_next(
    client: SpotifyClient, app: FakePlayer, session: true_shuffle.Session
) -> true_shuffle.Session:
    """The song on ends, the next one comes on, and the toggle adopts it and tops up."""
    app.press_next()
    seen = true_shuffle.look(player.playback_state(client), session)
    assert seen.seen is true_shuffle.Seen.SONG_CHANGED
    check = bool(session.queued)
    session = true_shuffle.adopt(session, seen.song)
    return true_shuffle.top_up(client, session, check_queue=check)


def test_each_song_that_comes_on_is_replaced_in_the_queue(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = play_next(client, app, start(client))

    assert app.current == expected_order()[0]
    assert app.queue == expected_order()[1 : AHEAD + 1]  # still AHEAD fair songs up next
    assert session.queued == tuple(app.queue)
    assert session.order == tuple(expected_order()[AHEAD + 1 :])


def test_every_song_heard_follows_the_fair_order_to_the_end(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    heard: list[str] = []
    while not session.played_out:
        session = play_next(client, app, session)
        heard.append(str(app.current))

    assert heard == expected_order()  # every song after the one on, once, in the fair order
    assert plays(app) == []  # nothing was ever played over a song: no blip
    assert app.context_uri == SOURCE
    assert not session.handed_over


def test_a_full_queue_is_left_alone(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    before = len(app.commands())

    assert true_shuffle.top_up(client, session) == session
    assert len(app.commands()) == before


def test_a_429_only_pauses_the_queueing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = player.add_to_queue
    busy = [True]

    def add_to_queue(client: SpotifyClient, uri: str, device: str | None = None) -> None:
        if busy[0] and len(app.queue) == 4:
            raise RateLimited("Spotify is busy.", 5, False)
        real(client, uri, device)

    monkeypatch.setattr(player, "add_to_queue", add_to_queue)

    session = start(client)
    assert len(session.queued) == 4 and not session.queue_stopped
    assert session.wants_more

    busy[0] = False
    session = true_shuffle.top_up(client, session)

    assert app.queue == queued_now() and session.queued == tuple(queued_now())


def test_a_queue_cleared_in_spotify_is_filled_again(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.queue.clear()  # the user pressed Clear queue in Spotify

    session = play_next(client, app, session)  # the playlist's own next song comes on

    assert app.current == SONGS[SONGS.index(NOW) + 1]
    assert app.queue == expected_order()[AHEAD : 2 * AHEAD]  # the order carries on
    assert session.queued == tuple(app.queue)


def test_a_second_clear_before_any_refilled_song_is_not_trusted(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.queue.clear()
    session = play_next(client, app, session)
    app.queue.clear()  # cleared again before any of the refilled songs came on

    session = play_next(client, app, session)

    assert app.queue == []  # not filled a second time: it might not have been a clear
    assert session.refilled


def test_a_block_of_playlist_songs_queued_ahead_costs_at_most_one_extra_fill(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    at = SONGS.index(NOW) + 1
    block = [song for song in SONGS[at : at + 60] if song not in queued_now()][:25]
    app.queue[:0] = block  # looks like the playlist itself while it fills Spotify's listing

    most = 0
    for _ in range(60):
        session = play_next(client, app, session)
        most = max(most, len(app.queue))

    assert most <= len(block) + 2 * AHEAD
    assert len(app.queue) <= 2 * AHEAD


def test_one_of_ours_listed_alone_is_not_taken_as_cleared(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    last, ours = SONGS[-1], queued_now()[0]
    session = replace(session, queued=(last, ours), order=())
    app.position = len(SONGS) - 1  # the playlist's last song came on through the queue
    app.queue[:] = [ours]  # so Spotify lists only the one of ours left

    session = true_shuffle.adopt(session, last)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert session.queued == tuple(app.queue)


def test_once_unwanted_no_more_songs_are_queued(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    answers = iter([True] * 4)  # shuffle off, three songs in, then the user unticks

    session = start(client, still_wanted=lambda: next(answers, False))

    assert app.queue == queued_now()[:3]
    assert session.queued == tuple(queued_now()[:3])


def test_unticked_before_the_deal_sends_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    start(client, still_wanted=lambda: False)

    assert app.commands() == []  # no shuffle off, no queue: Spotify plays on as it was
    assert app.shuffle is True


def test_a_full_queue_listing_is_never_taken_as_cleared(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    mine = [f"spotify:track:fakemine{number}" for number in range(25)]
    app.queue[:0] = mine  # the user's own songs ahead of ours fill Spotify's listing

    session = play_next(client, app, session)  # one of theirs comes on

    assert session.queued == tuple(queued_now())  # ours are still there, not queued twice
    assert app.queue == mine[1:] + queued_now()


def test_a_song_picked_with_songs_still_queued_keeps_the_queue(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    picked = expected_order()[AHEAD + 5]
    app.position = SONGS.index(picked)  # the user picks a song; Spotify keeps its queue

    seen = true_shuffle.look(player.playback_state(client), session)
    session = true_shuffle.adopt(session, seen.song)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert app.queue == queued_now()  # still there, so nothing was queued twice
    assert session.queued == tuple(queued_now())
    assert picked not in session.order


def test_picking_a_song_that_waits_later_in_the_queue_keeps_the_ones_before_it(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    picked = queued_now()[4]
    app.position = SONGS.index(picked)  # picked in the playlist, not reached through the queue

    seen = true_shuffle.look(player.playback_state(client), session)
    session = true_shuffle.adopt(session, seen.song)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert session.queued == tuple(queued_now())  # all still in Spotify's queue, still ours
    assert app.queue == queued_now()  # nothing queued twice


def test_picking_the_next_queued_song_in_the_playlist_keeps_it_queued(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    picked = queued_now()[0]
    app.position = SONGS.index(picked)  # restarted on the very song queued next (#249)

    seen = true_shuffle.look(player.playback_state(client), session)
    session = true_shuffle.adopt(session, seen.song)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert session.queued == tuple(queued_now())  # Spotify still holds its queued copy
    assert app.queue == queued_now()  # and nothing went in twice


def test_picking_the_last_queued_song_in_the_playlist_keeps_the_queue(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    picked = queued_now()[-1]
    app.position = SONGS.index(picked)  # the playlist started again on the last of ours

    seen = true_shuffle.look(player.playback_state(client), session)
    session = true_shuffle.adopt(session, seen.song)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert session.queued == tuple(queued_now())  # Spotify still holds all ten
    assert app.queue == queued_now()  # and nothing went in twice


def test_a_song_taken_out_of_spotifys_queue_never_makes_it_queue_more_and_more(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.queue.remove(queued_now()[3])  # the user removed one of ours in Spotify

    for _ in range(5):
        session = play_next(client, app, session)
        assert len(app.queue) <= AHEAD  # Spotify can't take extra songs out again


@pytest.mark.parametrize("ahead", [2, 12, 25])
def test_songs_the_user_queued_ahead_of_ours_never_make_it_queue_more_and_more(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, ahead: int
) -> None:
    session = start(client)
    theirs = [song for song in SONGS if song not in expected_order()[:60] and song != NOW]
    theirs = theirs[:ahead]
    app.queue[:0] = theirs  # songs of the same playlist the user queued first

    for _ in range(40):
        session = play_next(client, app, session)
        assert len(app.queue) <= AHEAD + len(theirs)
    assert session.queued == tuple(app.queue[-len(session.queued) :])
    assert len(session.queued) == AHEAD


def test_without_spotifys_queue_a_skip_keeps_them_all_and_queues_nothing_more(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = start(client)
    app.press_next()
    app.press_next()  # two queued songs, the first never seen

    def unreadable(_client: SpotifyClient) -> player.Queue:
        raise RateLimited("Spotify is busy.", 5, False)

    monkeypatch.setattr(player, "queue", unreadable)
    seen = true_shuffle.look(player.playback_state(client), session)
    session = true_shuffle.adopt(session, seen.song)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert session.queued == tuple(queued_now())  # can't tell a skip from a pick: keep them
    assert app.queue == expected_order()[2:AHEAD]  # so nothing more goes in for now

    monkeypatch.undo()  # once the list can be read again, it catches up
    session = play_next(client, app, session)
    assert session.queued == tuple(app.queue)
    assert app.queue == expected_order()[3 : AHEAD + 3]


def test_a_refused_queue_hands_everything_over_later(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken: list[str] = []

    def add_to_queue(_client: object, uri: str, _device: object = None) -> None:
        if len(taken) == 3:
            raise PlayerRefused("Spotify refused that playback command.")
        taken.append(uri)

    monkeypatch.setattr(player, "add_to_queue", add_to_queue)

    session = start(client)

    assert session.queued == tuple(expected_order()[:3])
    assert session.order == tuple(expected_order()[3:])
    assert session.queue_stopped and session.hands_over
    assert true_shuffle.top_up(client, session) == session  # no more tries after a refusal


def test_ticked_with_spotifys_shuffle_already_off_it_sends_nothing(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    app.shuffle = False

    start(client)

    assert {call.path.rsplit("/", 1)[-1] for call in app.commands()} == {"queue"}


def test_when_the_song_ends_our_order_takes_over_from_its_first_song(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = started_and_handed_over(client, app)

    assert app.shuffle is False
    assert app.context_uri is None
    assert app.order == handed()  # not the playlist order, not Spotify's shuffle
    assert app.current == handed()[0]
    assert app.progress_ms == 0
    assert session.handed_over and session.confirmed
    [play] = plays(app)
    assert play.body == {"uris": handed()}  # from the top: no position_ms to ignore


def test_the_hand_over_waits_for_the_last_queued_song(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    near_the_end(app)

    seen = hand_over(client, session)

    assert isinstance(seen, true_shuffle.Look)
    assert seen.seen is true_shuffle.Seen.PLAYING_OUT and seen.ms_left is None
    assert plays(app) == []


def test_the_hand_over_waits_until_just_before_the_song_ends(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = through_the_queue(client, app, start(client))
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
    session = through_the_queue(client, app, start(client))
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
    session = through_the_queue(client, app, start(client))
    near_the_end(app, left_ms)
    app.is_playing = playing
    before = len(app.commands())

    seen = hand_over(client, session)

    assert isinstance(seen, true_shuffle.Look)
    assert seen.seen is true_shuffle.Seen.PLAYING_OUT
    assert seen.ms_left == (left_ms if playing else None)
    assert len(app.commands()) == before
    assert app.current == session.waiting_on


def test_unticked_while_it_waits_for_the_end_nothing_is_played(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = through_the_queue(client, app, start(client))
    near_the_end(app)

    seen = hand_over(client, session, still_wanted=lambda: False)

    assert isinstance(seen, true_shuffle.Look)
    assert plays(app) == []


def test_unticked_after_the_play_nothing_more_is_sent(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = through_the_queue(client, app, start(client))
    app.shuffle = True
    app.deferred_shuffle = True  # the first play starts on Spotify's pick, so it would go again
    near_the_end(app)
    answers = iter([True, True])  # wanted up to the play, then the user unticks

    hand_over(client, session, still_wanted=lambda: next(answers, False))

    assert len(plays(app)) == 1


def test_unticked_before_the_wait_nothing_is_sent(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = through_the_queue(client, app, start(client))
    app.shuffle = True  # would need turning off again
    near_the_end(app)
    before = len(app.commands())

    hand_over(client, session, still_wanted=lambda: False)

    assert len(app.commands()) == before


def test_a_song_picked_in_the_playlist_plays_out_instead(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = through_the_queue(client, app, start(client))
    picked = handed()[5]
    app.from_queue, app.position = None, SONGS.index(picked)  # the user picks a song
    app.progress_ms = 5_000

    seen = hand_over(client, session)

    assert isinstance(seen, true_shuffle.Look)
    assert seen.seen is true_shuffle.Seen.SONG_CHANGED
    assert seen.song == picked
    assert plays(app) == []  # the new song isn't cut either
    session = true_shuffle.adopt(session, seen.song)
    assert session.waiting_on == picked
    assert picked not in session.order
    assert len(session.order) == len(SONGS) - 2 - AHEAD

    near_the_end(app)
    handed_over = hand_over(client, session)

    assert isinstance(handed_over, true_shuffle.Session) and handed_over.handed_over
    assert app.order == list(session.order)


def test_queued_songs_skipped_unseen_are_done_with(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = start(client)
    app.press_next()
    app.press_next()  # two Nexts between looks: the first queued song was never seen

    seen = true_shuffle.look(player.playback_state(client), session)
    session = true_shuffle.adopt(session, seen.song)
    session = true_shuffle.top_up(client, session, check_queue=True)

    assert session.waiting_on == queued_now()[1]
    assert session.queued == tuple(app.queue)  # the skipped one is forgotten, the queue refilled
    assert app.queue == expected_order()[2 : AHEAD + 2]


def test_once_the_last_song_has_come_on_the_round_is_played_out() -> None:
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

    assert adopted.order == () and adopted.played_out
    assert not adopted.handed_over and not adopted.hands_over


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

    session = through_the_queue(client, app, session)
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

    assert session.order == tuple(expected_order()[AHEAD:50])  # the first 10 were queued
    assert NOW not in session.order
    assert len(set(session.order)) == 50 - AHEAD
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
    assert app.order == handed()
    assert true_shuffle.stop(client, session, sleep=lambda _: None)


def test_shuffle_off_that_lands_after_the_play_is_sent_again(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    session = through_the_queue(client, app, start(client))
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
    session = through_the_queue(client, app, start(client))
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
    assert sorted(session.queued + session.order) == sorted([SONGS[0], SONGS[2]])


def test_a_song_listed_twice_still_comes_round_again(
    client: SpotifyClient, spotify: FakeSpotify, app: FakePlayer
) -> None:
    songs = [SONGS[0], SONGS[1], SONGS[0]]
    spotify.add_playlist("fakeplaylist1", list[str | None](songs))
    listening(app, songs, SONGS[0])

    session = start(client)

    assert sorted(session.queued + session.order) == sorted([SONGS[0], SONGS[1]])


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
    session = through_the_queue(client, app, start(client))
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
