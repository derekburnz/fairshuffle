"""Playlist covers (V1-2): choosing the picture, downloading it safely and the loader's queue."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import requests
from fakes.ui_fakes import HeldJobs
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QColor, QImage, QImageWriter
from PySide6.QtWidgets import QApplication

from fairshuffle.spotify.images import best_image, is_image_url
from fairshuffle.spotify.playlists import _playlist  # pyright: ignore[reportPrivateUsage]
from fairshuffle.ui import covers
from fairshuffle.ui.covers import (
    LARGE_SIZE,
    MAX_BYTES,
    MAX_RUNNING,
    MAX_SIDE,
    STORED_SIZE,
    CoverLoader,
    fetch_cover,
)

COVER = "https://i.scdn.co/image/fakecover1"


def png(width: int = 300, height: int = 300) -> bytes:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    QImageWriter(buffer, QByteArray(b"PNG")).write(image)
    return bytes(data.data())


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (COVER, True),
        ("https://mosaic.scdn.co/640/fakeA", True),
        ("https://image-cdn-ak.spotifycdn.com/image/fake", True),
        ("http://i.scdn.co/image/fake", False),  # not https
        ("https://i.scdn.co.example.com/image/fake", False),  # not Spotify's host
        ("https://example.com/i.scdn.co/fake", False),
        ("https://i.scdn.co/image/fa ke", False),  # a space can't be in the path
        ("https://i.scdn.co/" + "a" * 2_000, False),  # too long
    ],
)
def test_only_spotify_https_image_links_count(url: str, ok: bool) -> None:
    assert is_image_url(url) is ok


def test_a_playlist_keeps_the_smallest_cover_big_enough_for_the_row() -> None:
    images = [
        {"url": "https://mosaic.scdn.co/640/fake", "width": 640, "height": 640},
        {"url": "https://mosaic.scdn.co/300/fake", "width": 300, "height": 300},
        {"url": "https://mosaic.scdn.co/60/fake", "width": 60, "height": 60},
    ]
    entry = {
        "id": "fakeplaylist1",
        "name": "Fake",
        "owner": {"id": "fakeuser"},
        "snapshot_id": "fake-snapshot",
        "items": {"total": 3},
        "images": images,
    }

    playlist = _playlist(entry)

    assert playlist is not None
    assert playlist.image_url == "https://mosaic.scdn.co/300/fake"
    assert best_image(images, 50) == "https://mosaic.scdn.co/60/fake"


def test_an_uploaded_cover_without_a_size_is_still_used() -> None:
    assert best_image([{"url": COVER, "width": None, "height": None}], 80) == COVER


@pytest.mark.parametrize("images", [None, [], [{"url": "https://example.com/a.jpg"}], "x"])
def test_no_usable_cover_means_none(images: object) -> None:
    assert best_image(images) is None


def test_the_cover_link_doesnt_make_two_lists_differ() -> None:
    entry: dict[str, Any] = {
        "id": "fakeplaylist1",
        "owner": {"id": "fakeuser"},
        "snapshot_id": "fake-snapshot",
    }
    first = _playlist({**entry, "images": [{"url": COVER}]})
    second = _playlist({**entry, "images": [{"url": COVER + "x"}]})
    assert first == second  # links expire and change; the playlist is the same


class FakeReply:
    def __init__(self, status: int = 200, body: bytes = b"", kind: str = "image/png") -> None:
        self.status_code = status
        self.headers = {"Content-Type": kind}
        self._body = body

    def __enter__(self) -> FakeReply:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def iter_content(self, size: int) -> Iterator[bytes]:
        for start in range(0, len(self._body), size):
            yield self._body[start : start + size]


class FakeGet:
    """Stands in for requests.get: records each call and gives back the reply the test set."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.reply: object = FakeReply(body=png())

    def __call__(self, url: str, **kwargs: Any) -> object:
        self.calls.append({"url": url, **kwargs})
        if isinstance(self.reply, BaseException):
            raise self.reply
        return self.reply


@pytest.fixture
def gets(monkeypatch: pytest.MonkeyPatch) -> FakeGet:
    fake = FakeGet()
    monkeypatch.setattr(covers.requests, "get", fake)
    return fake


def test_a_cover_downloads_without_a_token_or_redirects_and_is_shrunk(
    qapp: QApplication, gets: FakeGet
) -> None:
    image = fetch_cover(COVER)

    assert image is not None
    assert (image.width(), image.height()) == (STORED_SIZE, STORED_SIZE)
    (call,) = gets.calls
    assert call["url"] == COVER
    assert call["allow_redirects"] is False
    assert "Authorization" not in call["headers"]
    assert call["timeout"]


def test_a_cover_that_isnt_square_is_shrunk_whole(qapp: QApplication, gets: FakeGet) -> None:
    gets.reply = FakeReply(body=png(300, 150))

    image = fetch_cover(COVER)

    assert image is not None
    assert (image.width(), image.height()) == (STORED_SIZE, STORED_SIZE // 2)  # never cropped


@pytest.mark.parametrize(
    "reply",
    [
        FakeReply(status=404),
        FakeReply(status=302),
        FakeReply(body=b"<html>", kind="text/html"),
        FakeReply(body=b"not an image at all"),
        FakeReply(body=b"x" * (MAX_BYTES + 1)),
        requests.ConnectionError("fake"),
    ],
)
def test_a_bad_reply_gives_no_cover(qapp: QApplication, gets: FakeGet, reply: object) -> None:
    gets.reply = reply

    assert fetch_cover(COVER) is None


def test_a_link_off_spotifys_hosts_is_never_fetched(gets: FakeGet) -> None:
    assert fetch_cover("https://example.com/cover.png") is None
    assert gets.calls == []


def cover_image() -> QImage:
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor("teal"))
    return image


@pytest.fixture
def jobs() -> HeldJobs:
    return HeldJobs()


@pytest.fixture
def loader(qapp: QApplication, jobs: HeldJobs) -> CoverLoader:
    return CoverLoader(runner=jobs, fetch=lambda _url: cover_image())


def test_a_cover_is_fetched_once_and_kept(loader: CoverLoader, jobs: HeldJobs) -> None:
    ready: list[str] = []
    loader.cover_ready.connect(ready.append)

    assert loader.cover(COVER) is None
    assert loader.cover(COVER) is None  # asked again while it downloads: still one download
    assert len(jobs.jobs) == 1
    jobs.release()

    assert ready == [COVER]
    assert loader.cover(COVER) is not None
    assert jobs.jobs == []


def test_only_a_few_covers_download_at_once(loader: CoverLoader, jobs: HeldJobs) -> None:
    for number in range(MAX_RUNNING + 3):
        loader.cover(f"{COVER}{number}")

    assert len(jobs.jobs) == MAX_RUNNING
    jobs.release()
    assert len(jobs.jobs) == MAX_RUNNING  # the next one starts as one finishes


def test_a_failed_cover_waits_for_the_next_list(qapp: QApplication, jobs: HeldJobs) -> None:
    loader = CoverLoader(runner=jobs, fetch=lambda _url: None)
    loader.cover(COVER)
    jobs.release()

    assert loader.cover(COVER) is None
    assert jobs.jobs == []  # not asked again while this list is on show

    loader.retry_failed()
    loader.cover(COVER)
    assert len(jobs.jobs) == 1


@pytest.mark.parametrize("url", [None, "", "https://example.com/cover.png"])
def test_no_link_or_a_foreign_link_downloads_nothing(
    loader: CoverLoader, jobs: HeldJobs, url: str | None
) -> None:
    assert loader.cover(url) is None
    assert jobs.jobs == []


def test_a_picture_too_big_to_be_a_cover_is_never_decoded(
    qapp: QApplication, gets: FakeGet
) -> None:
    gets.reply = FakeReply(body=png(MAX_SIDE + 1, 10))

    assert fetch_cover(COVER) is None


def test_only_cover_picture_formats_are_read(qapp: QApplication, gets: FakeGet) -> None:
    gets.reply = FakeReply(body=b"GIF89a" + b"\x00" * 64, kind="image/gif")

    assert fetch_cover(COVER) is None


def test_a_big_cover_is_kept_at_its_own_size_never_grown(qapp: QApplication, gets: FakeGet) -> None:
    image = fetch_cover(COVER, LARGE_SIZE)

    assert image is not None
    assert (image.width(), image.height()) == (300, 300)


def test_a_loader_for_big_covers_asks_for_the_big_size(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[int] = []

    def fake_fetch(_url: str, side: int = STORED_SIZE) -> QImage:
        asked.append(side)
        return cover_image()

    monkeypatch.setattr("fairshuffle.ui.covers.fetch_cover", fake_fetch)
    jobs = HeldJobs()
    loader = CoverLoader(runner=jobs, size=LARGE_SIZE)
    loader.cover(COVER)
    jobs.release()

    assert asked == [LARGE_SIZE]
