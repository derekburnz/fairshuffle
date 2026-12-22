"""The player client (spotify/player.py) against the fake Spotify Connect player."""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest
import responses
from fakes.fake_player import FakePlayer

from fairshuffle.auth.oauth import SpotifyAuth, Tokens
from fairshuffle.config import load_settings
from fairshuffle.spotify import player
from fairshuffle.spotify.client import API_BASE, SpotifyClient, new_session
from fairshuffle.spotify.errors import (
    DeviceRestricted,
    NoActiveDevice,
    PlayerRefused,
    PremiumRequired,
    RateLimited,
)

PLAYLIST = "spotify:playlist:fakeplaylist1"
SONGS = [f"spotify:track:fakesong{number}" for number in range(1, 6)]


@pytest.fixture
def spotify() -> Iterator[responses.RequestsMock]:
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


@pytest.fixture
def fake(spotify: responses.RequestsMock) -> FakePlayer:
    fake = FakePlayer(spotify, resolve=lambda uri: list(SONGS) if uri == PLAYLIST else None)
    fake.add_device()
    return fake


@pytest.fixture
def client() -> Iterator[SpotifyClient]:
    with new_session() as http:
        tokens = Tokens("fake-access-token-1", "fake-refresh-token-for-tests", 3600, frozenset())
        yield SpotifyClient(SpotifyAuth(http, load_settings(), tokens), sleep=lambda _: None)


# Reading


def test_nothing_playing_anywhere_reads_as_none(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.devices[0].is_active = False

    assert player.playback_state(client) is None


def test_the_state_says_what_is_playing_and_where(fake: FakePlayer, client: SpotifyClient) -> None:
    player.play(client, context_uri=PLAYLIST)

    state = player.playback_state(client)

    assert state is not None
    assert state.is_playing
    assert not state.shuffle
    assert state.repeat == "off"
    assert state.context_uri == PLAYLIST
    assert state.device is not None and state.device.name == "Fake PC"
    assert state.item is not None
    assert state.item.uri == SONGS[0]
    assert state.item.artists == "Fake Artist"
    assert state.item.image_url == "https://i.scdn.co/image/fake-cover"
    assert fake.calls[-1].query["additional_types"] == ["track,episode"]


def test_the_state_tolerates_odd_fields(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    spotify.get(
        f"{API_BASE}/me/player",
        json={
            "device": "not an object",
            "shuffle_state": "yes",
            "repeat_state": "sometimes",
            "context": {"uri": "javascript:alert(1)"},
            "item": {"type": "ad"},
            "is_playing": 1,
            "progress_ms": -5,
        },
    )

    state = player.playback_state(client)

    assert state == player.PlaybackState(
        device=None,
        is_playing=False,
        shuffle=False,
        repeat="off",
        context_uri=None,
        item=player.NowPlaying(None, "Unknown title", "Unknown artist", None, None),
        progress_ms=None,
    )


def test_an_episode_shows_its_show_and_cover(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    spotify.get(
        f"{API_BASE}/me/player",
        json={
            "is_playing": True,
            "item": {
                "type": "episode",
                "uri": "spotify:episode:fakeepisode1",
                "name": "Episode 1",
                "show": {"name": "Fake Show"},
                "images": [{"url": "https://i.scdn.co/image/fake-episode", "width": 64}],
                "duration_ms": 60_000,
            },
        },
    )

    state = player.playback_state(client)

    assert state is not None and state.item is not None
    assert (state.item.title, state.item.artists) == ("Episode 1", "Fake Show")
    assert state.item.image_url == "https://i.scdn.co/image/fake-episode"
    assert state.item.duration_ms == 60_000


def test_the_queue_lists_the_songs_coming_next_in_order(
    fake: FakePlayer, client: SpotifyClient
) -> None:
    player.play(client, uris=SONGS)
    player.next_track(client)

    queue = player.queue(client)

    assert queue.current is not None
    assert queue.current.uri == SONGS[1]
    assert [song.uri for song in queue.upcoming] == SONGS[2:]
    assert queue.upcoming[0].image_url == "https://i.scdn.co/image/fake-cover"
    assert fake.calls[-1].path == "/v1/me/player/queue"


def test_the_queue_is_empty_when_nothing_plays(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.devices[0].is_active = False

    queue = player.queue(client)

    assert queue.current is None
    assert queue.upcoming == ()


def test_the_queue_keeps_only_what_the_panel_shows(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    song = {"type": "track", "uri": "spotify:track:fakesong1", "name": "Song", "artists": []}
    spotify.get(
        f"{API_BASE}/me/player/queue",
        json={
            "currently_playing": None,
            "queue": [song] * (player.MAX_QUEUE_SHOWN + 5) + [None, "odd"],
        },
    )

    queue = player.queue(client)

    assert len(queue.upcoming) == player.MAX_QUEUE_SHOWN
    assert queue.current is None


def test_the_queue_skips_ads_and_odd_entries(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    song = {"type": "track", "uri": "spotify:track:fakesong1", "name": "Song", "artists": []}
    spotify.get(
        f"{API_BASE}/me/player/queue",
        json={"currently_playing": "odd", "queue": [None, 7, song, {"type": "ad"}]},
    )

    queue = player.queue(client)

    assert queue.current is None
    assert [entry.uri for entry in queue.upcoming] == ["spotify:track:fakesong1"]


def test_queue_song_names_stay_out_of_its_repr(fake: FakePlayer, client: SpotifyClient) -> None:
    player.play(client, uris=SONGS)

    assert "Song" not in repr(player.queue(client))


def test_devices_are_listed(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.add_device("fake-device-2", name="Fake Phone", type="Smartphone", is_active=False)

    found = player.devices(client)

    assert [(device.id, device.type, device.is_active) for device in found] == [
        ("fake-device-1", "Computer", True),
        ("fake-device-2", "Smartphone", False),
    ]


def test_device_names_and_songs_stay_out_of_reprs(fake: FakePlayer, client: SpotifyClient) -> None:
    player.play(client, context_uri=PLAYLIST)

    state = player.playback_state(client)

    assert "Fake PC" not in repr(state)
    assert "fakesong" not in repr(state)
    assert "Fake Artist" not in repr(state)


def test_the_controllable_device_is_the_active_one(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.add_device("fake-device-2", is_active=False)

    assert player.controllable_device(client).id == "fake-device-1"


def test_no_active_device_is_reported_before_any_command(
    fake: FakePlayer, client: SpotifyClient
) -> None:
    fake.devices[0].is_active = False

    with pytest.raises(NoActiveDevice, match="Open the Spotify app"):
        player.controllable_device(client)

    assert fake.commands() == []


def test_a_restricted_device_is_reported_before_any_command(
    fake: FakePlayer, client: SpotifyClient
) -> None:
    fake.devices[0].is_restricted = True

    with pytest.raises(DeviceRestricted):
        player.controllable_device(client)


# Commands


def test_shuffle_turns_off_and_on(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.shuffle = True

    player.set_shuffle(client, False)
    assert fake.shuffle is False
    player.set_shuffle(client, True, device_id="fake-device-1")
    assert fake.shuffle is True

    assert [call.query for call in fake.commands()] == [
        {"state": ["false"]},
        {"state": ["true"], "device_id": ["fake-device-1"]},
    ]


def test_a_playlist_plays_from_the_offset(fake: FakePlayer, client: SpotifyClient) -> None:
    player.play(client, context_uri=PLAYLIST, offset=2)

    assert fake.current == SONGS[2]
    assert fake.commands()[-1].body == {"context_uri": PLAYLIST, "offset": {"position": 2}}


def test_a_list_of_songs_plays_in_that_order(fake: FakePlayer, client: SpotifyClient) -> None:
    order = list(reversed(SONGS))

    player.play(client, uris=order)

    assert fake.order == order
    assert fake.commands()[-1].body == {"uris": order}


def test_pause_resume_next_and_previous(fake: FakePlayer, client: SpotifyClient) -> None:
    player.play(client, context_uri=PLAYLIST)

    player.pause(client)
    assert not fake.is_playing
    player.resume(client)
    assert fake.is_playing
    player.next_track(client)
    player.next_track(client)
    assert fake.current == SONGS[2]
    player.previous_track(client)
    assert fake.current == SONGS[1]

    assert [(call.method, call.path) for call in fake.commands()][1:] == [
        ("PUT", "/v1/me/player/pause"),
        ("PUT", "/v1/me/player/play"),
        ("POST", "/v1/me/player/next"),
        ("POST", "/v1/me/player/next"),
        ("POST", "/v1/me/player/previous"),
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"context_uri": PLAYLIST, "uris": SONGS},
        {"context_uri": "spotify:album:fakealbum1"},
        {"context_uri": "https://evil.example/playlist"},
        {"context_uri": PLAYLIST, "offset": -1},
        {"context_uri": PLAYLIST, "offset": True},
        {"context_uri": PLAYLIST, "offset": 1.5},
        {"uris": ["spotify:track:fakesong1"] * (player.MAX_PLAY_URIS + 1)},
        {"uris": []},
        {"uris": ["spotify:local:Artist:Album:Title:180"]},  # local files can't be played
        {"uris": SONGS, "offset": 1},
        {"context_uri": PLAYLIST, "device_id": "../me"},
    ],
)
def test_bad_play_requests_never_leave_the_app(
    fake: FakePlayer, client: SpotifyClient, arguments: dict[str, object]
) -> None:
    with pytest.raises(ValueError):
        player.play(client, **arguments)  # type: ignore[arg-type]

    assert fake.calls == []


# Refusals


@pytest.mark.parametrize(
    "command",
    [
        lambda client: player.set_shuffle(client, False),
        lambda client: player.play(client, context_uri=PLAYLIST),
        lambda client: player.pause(client),
        lambda client: player.next_track(client),
        lambda client: player.previous_track(client),
    ],
    ids=["shuffle", "play", "pause", "next", "previous"],
)
def test_a_free_account_is_told_premium_is_needed(
    fake: FakePlayer, client: SpotifyClient, command: object
) -> None:
    fake.premium = False

    with pytest.raises(PremiumRequired, match="Premium") as caught:
        command(client)  # type: ignore[operator]

    assert caught.value.reason == "PREMIUM_REQUIRED"  # kept for the log and the live test


def test_a_command_with_no_active_device_says_to_open_spotify(
    fake: FakePlayer, client: SpotifyClient
) -> None:
    fake.devices[0].is_active = False

    with pytest.raises(NoActiveDevice) as caught:
        player.play(client, context_uri=PLAYLIST)

    assert caught.value.reason == "NO_ACTIVE_DEVICE"


def test_an_unknown_device_counts_as_no_device(fake: FakePlayer, client: SpotifyClient) -> None:
    with pytest.raises(NoActiveDevice):
        player.pause(client, device_id="fake-device-9")


def test_a_restricted_device_refuses_commands(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.devices[0].is_restricted = True

    with pytest.raises(PlayerRefused, match="refused that playback command"):
        player.next_track(client)


def test_a_reason_code_is_quoted_on_other_refusals(fake: FakePlayer, client: SpotifyClient) -> None:
    player.play(client, context_uri=PLAYLIST)
    player.pause(client)

    with pytest.raises(PlayerRefused, match=r"\(UNKNOWN\)") as caught:
        player.pause(client)  # already paused

    assert caught.value.reason == "UNKNOWN"


def test_rate_limits_still_come_through(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    spotify.put(
        f"{API_BASE}/me/player/pause",
        status=429,
        headers={"Retry-After": "3600"},
        json={"error": {"status": 429, "message": "slow down"}},
    )

    with pytest.raises(RateLimited):
        player.pause(client)


def test_commands_log_the_route_but_never_the_device(
    fake: FakePlayer, client: SpotifyClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    player.play(client, context_uri=PLAYLIST, device_id="fake-device-1")

    assert "fake-device-1" not in caplog.text
    assert "fakeplaylist1" not in caplog.text
    assert "PUT /me/player/play" in caplog.text


# Images


@pytest.mark.parametrize(
    ("images", "expected"),
    [
        (None, None),
        ([], None),
        (
            [
                {"url": "https://i.scdn.co/image/big", "width": 640},
                {"url": "https://i.scdn.co/image/mid", "width": 300},
                {"url": "https://i.scdn.co/image/small", "width": 64},
            ],
            "https://i.scdn.co/image/mid",
        ),
        ([{"url": "https://i.scdn.co/image/small", "width": 64}], "https://i.scdn.co/image/small"),
        (
            [{"url": "https://mosaic.scdn.co/640/fake", "width": None, "height": None}],
            "https://mosaic.scdn.co/640/fake",
        ),
        (
            [{"url": "https://image-cdn-ak.spotifycdn.com/image/fake", "width": None}],
            "https://image-cdn-ak.spotifycdn.com/image/fake",
        ),
        ([{"url": "http://i.scdn.co/image/plain-http", "width": 640}], None),
        ([{"url": "https://evil.example/i.scdn.co/x", "width": 640}], None),
        ([{"url": "https://scdn.co.evil.example/x", "width": 640}], None),
        ([{"url": "https://i.scdn.co/image/x\x00y", "width": 640}], None),
        ([{"url": "https://i.scdn.co/image\\x", "width": 640}], None),
        ([{"url": "https://i.scdn.co/image/caf\u00e9", "width": 640}], None),
        (["not an object", {"width": 640}], None),
    ],
)
def test_the_best_image_is_a_spotify_https_link(images: object, expected: str | None) -> None:
    assert player.best_image(images) == expected


@pytest.mark.parametrize(
    "raw", ["", "not json", '"a JSON string"', "[]"], ids=["empty", "text", "string", "list"]
)
def test_a_command_spotify_accepts_with_an_odd_reply_still_succeeds(
    fake: FakePlayer, client: SpotifyClient, raw: str
) -> None:
    fake.command_reply = (200, raw)  # what the live test (#117) got back from Spotify

    player.set_shuffle(client, False)
    player.play(client, context_uri=PLAYLIST)
    player.next_track(client)

    assert fake.shuffle is False
    assert fake.current is not None


def test_seek_jumps_to_a_point_in_the_song(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.order, fake.position, fake.is_playing = ["spotify:track:fakesong1"], 0, True

    player.seek(client, 61_000, "fake-device-1")

    assert fake.progress_ms == 61_000
    call = fake.commands()[-1]
    assert call.method == "PUT" and call.path.endswith("/me/player/seek")
    assert call.query == {"position_ms": ["61000"], "device_id": ["fake-device-1"]}


def test_a_negative_seek_never_leaves_the_app(fake: FakePlayer, client: SpotifyClient) -> None:
    with pytest.raises(ValueError, match="negative"):
        player.seek(client, -1)
    assert fake.commands() == []


def test_add_to_queue_puts_one_song_next_in_line(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.order, fake.position, fake.is_playing = ["spotify:track:fakesong1"], 0, True

    player.add_to_queue(client, "spotify:track:fakesong2", "fake-device-1")

    assert fake.queue == ["spotify:track:fakesong2"]
    call = fake.commands()[-1]
    assert call.method == "POST" and call.path.endswith("/me/player/queue")
    assert call.query == {"uri": ["spotify:track:fakesong2"], "device_id": ["fake-device-1"]}
    fake.press_next()
    assert fake.current == "spotify:track:fakesong2"


@pytest.mark.parametrize("uri", ["spotify:local:A:B:C:180", "spotify:playlist:fakeplaylist1", ""])
def test_only_a_track_or_episode_is_queued(
    fake: FakePlayer, client: SpotifyClient, uri: str
) -> None:
    with pytest.raises(ValueError, match="track or an episode"):
        player.add_to_queue(client, uri)
    assert fake.commands() == []


def test_a_429_on_a_queue_add_is_handed_back_at_once_not_sent_late(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    spotify.post(f"{API_BASE}/me/player/queue", status=429, headers={"Retry-After": "2"})

    with pytest.raises(RateLimited):
        player.add_to_queue(client, "spotify:track:fakesong2")

    assert len(spotify.calls) == 1  # a song queued late could land after True Shuffle went off


# Volume (PUT /me/player/volume, checked against Spotify's reference 2026-12-22)


def test_the_device_says_how_loud_it_is_and_whether_that_can_change(
    fake: FakePlayer, client: SpotifyClient
) -> None:
    fake.devices[0].volume_percent = 64
    fake.add_device("fake-device-2", is_active=False, supports_volume=False, volume_percent=None)
    player.play(client, context_uri=PLAYLIST)

    state = player.playback_state(client)
    found = player.devices(client)

    assert state is not None and state.device is not None
    assert (state.device.volume_percent, state.device.supports_volume) == (64, True)
    assert (found[1].volume_percent, found[1].supports_volume) == (None, False)


@pytest.mark.parametrize("volume", [-1, 101, "50", True, 12.5])
def test_a_volume_spotify_made_up_is_not_believed(
    spotify: responses.RequestsMock, client: SpotifyClient, volume: object
) -> None:
    device = {"id": "fake-device-1", "name": "Fake PC", "type": "Computer", "is_active": True}
    spotify.get(
        f"{API_BASE}/me/player/devices",
        json={"devices": [{**device, "volume_percent": volume, "supports_volume": "yes"}]},
    )

    found = player.devices(client)[0]

    assert found.volume_percent is None
    assert found.supports_volume is False  # only a real true counts


def test_set_volume_sends_the_percent_to_the_device(
    fake: FakePlayer, client: SpotifyClient
) -> None:
    player.set_volume(client, 35, "fake-device-1")

    assert fake.devices[0].volume_percent == 35
    call = fake.commands()[-1]
    assert call.method == "PUT" and call.path.endswith("/me/player/volume")
    assert call.query == {"volume_percent": ["35"], "device_id": ["fake-device-1"]}
    assert call.body is None


@pytest.mark.parametrize("percent", [0, 100])
def test_silent_and_full_volume_are_allowed(
    fake: FakePlayer, client: SpotifyClient, percent: int
) -> None:
    player.set_volume(client, percent)

    assert fake.devices[0].volume_percent == percent
    assert fake.commands()[-1].query == {"volume_percent": [str(percent)]}


@pytest.mark.parametrize("percent", [-1, 101, 50.0, True, "50"])
def test_a_volume_outside_0_to_100_never_leaves_the_app(
    fake: FakePlayer, client: SpotifyClient, percent: object
) -> None:
    with pytest.raises(ValueError, match="0 to 100"):
        player.set_volume(client, percent)  # pyright: ignore[reportArgumentType]
    assert fake.commands() == []


def test_a_device_with_its_own_volume_refuses(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.devices[0].supports_volume = False

    with pytest.raises(PlayerRefused):
        player.set_volume(client, 20)

    assert fake.devices[0].volume_percent == 50


def test_volume_needs_premium_and_a_device(fake: FakePlayer, client: SpotifyClient) -> None:
    fake.premium = False
    with pytest.raises(PremiumRequired):
        player.set_volume(client, 20)

    fake.premium = True
    fake.devices[0].is_active = False
    with pytest.raises(NoActiveDevice):
        player.set_volume(client, 20)


def test_a_429_on_a_volume_change_is_handed_back_at_once_not_sent_late(
    spotify: responses.RequestsMock, client: SpotifyClient
) -> None:
    spotify.put(f"{API_BASE}/me/player/volume", status=429, headers={"Retry-After": "2"})

    with pytest.raises(RateLimited):
        player.set_volume(client, 20)

    assert len(spotify.calls) == 1  # by then the slider has moved on: the newest volume wins
