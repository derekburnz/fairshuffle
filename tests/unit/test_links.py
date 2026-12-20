"""Opening a playlist in Spotify (#174): only the two fixed links, app first, then the web."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QUrl

from fairshuffle.ui.links import open_in_spotify, open_song_in_spotify, playlist_links, song_links


class Opener:
    def __init__(self, *answers: bool) -> None:
        self.answers = list(answers)
        self.opened: list[str] = []

    def __call__(self, url: QUrl) -> bool:
        self.opened.append(url.toString())
        return self.answers.pop(0)


def test_the_app_link_is_tried_first() -> None:
    opener = Opener(True)

    assert open_in_spotify("37i9dQZF1DXcBWIGoYBM5M", opener)
    assert opener.opened == ["spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"]


def test_the_web_page_opens_when_no_app_takes_the_link() -> None:
    opener = Opener(False, True)

    assert open_in_spotify("fakeplaylist1", opener)
    assert opener.opened == [
        "spotify:playlist:fakeplaylist1",
        "https://open.spotify.com/playlist/fakeplaylist1",
    ]


def test_nothing_opens_when_neither_works() -> None:
    assert not open_in_spotify("fakeplaylist1", Opener(False, False))


@pytest.mark.parametrize(
    "bad", ["", "../x", "fake playlist", "fake/id", "x" * 65, "abc:def", "javascript:alert(1)"]
)
def test_anything_but_a_spotify_id_is_refused(bad: str) -> None:
    opener = Opener()

    assert not open_in_spotify(bad, opener)
    assert opener.opened == []
    with pytest.raises(ValueError):
        playlist_links(bad)


@pytest.mark.parametrize(
    ("uri", "app", "web"),
    [
        (
            "spotify:track:fakesong1",
            "spotify:track:fakesong1",
            "https://open.spotify.com/track/fakesong1",
        ),
        (
            "spotify:episode:fakeepisode1",
            "spotify:episode:fakeepisode1",
            "https://open.spotify.com/episode/fakeepisode1",
        ),
    ],
)
def test_a_song_opens_in_the_app_then_the_web(uri: str, app: str, web: str) -> None:
    opener = Opener(False, True)

    assert open_song_in_spotify(uri, opener)
    assert opener.opened == [app, web]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "spotify:playlist:fakeplaylist1",
        "spotify:local:Artist:Album:Title:180",
        "spotify:track:../x",
        "spotify:track:" + "x" * 65,
        "https://open.spotify.com/track/fakesong1",
    ],
)
def test_anything_but_a_song_or_episode_uri_is_refused(bad: str) -> None:
    opener = Opener()

    assert not open_song_in_spotify(bad, opener)
    assert opener.opened == []
    with pytest.raises(ValueError):
        song_links(bad)
