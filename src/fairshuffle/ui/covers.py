"""Playlist cover pictures for the picker's rows (V1-2).

Spotify sends each playlist's cover as a temporary link on its image servers (it expires within a
day). The picker asks for a cover only when it draws that row, so a long list downloads only what
is on screen. Downloads run on Qt's thread pool, at most MAX_RUNNING at a time, and the pictures
are kept in memory only, shrunk to the size the row draws, for as long as FairShuffle runs.

Only https links on Spotify's image hosts are fetched (spotify/images.py), with no sign-in token
and no redirects, so nothing else can be reached and the token never leaves for the image
servers. A reply bigger than MAX_BYTES, one that isn't a JPEG, PNG or WebP picture of at most
MAX_SIDE pixels a side, or one Qt can't read is dropped and the row keeps its plain placeholder.
Links are never logged.
"""

from __future__ import annotations

import logging
from collections import OrderedDict, deque
from collections.abc import Callable

import requests
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, Signal
from PySide6.QtGui import QImage, QImageReader

from fairshuffle import __version__
from fairshuffle.spotify.images import is_image_url
from fairshuffle.ui.account import Runner, run_in_thread_pool

log = logging.getLogger(__name__)

MAX_RUNNING = 4  # downloads at once, so covers never crowd out the Spotify calls
MAX_BYTES = 1_000_000  # Spotify's largest cover (640 x 640 JPEG) is far smaller
MAX_KEPT = 1_000  # covers kept in memory; the oldest goes first after that
STORED_SIZE = 120  # pixels: a 40-pixel cover at 300% display scale
LARGE_SIZE = 640  # pixels: the now playing panel's big cover, Spotify's largest
TIMEOUT = (5, 10)  # seconds to connect, then between bytes
MAX_SIDE = 3_000  # pixels; Spotify's covers are 640 at most
IMAGE_FORMATS = (b"jpeg", b"png", b"webp")  # what Spotify serves covers as; nothing else is read

Fetch = Callable[[str], QImage | None]


def fetch_cover(url: str, side: int = STORED_SIZE) -> QImage | None:
    """Download one cover and shrink it to fit side by side pixels (never grown), or None.
    Runs on a worker thread."""
    if not is_image_url(url):
        return None
    try:
        with requests.get(
            url,
            headers={"User-Agent": f"FairShuffle/{__version__}"},
            timeout=TIMEOUT,
            allow_redirects=False,
            stream=True,
        ) as reply:
            if reply.status_code != 200:
                log.info("A playlist cover wasn't available (HTTP %d)", reply.status_code)
                return None
            if not reply.headers.get("Content-Type", "").startswith("image/"):
                return None
            data = bytearray()
            for chunk in reply.iter_content(64 * 1024):
                data += chunk
                if len(data) > MAX_BYTES:
                    return None
    except requests.RequestException as error:
        log.info("Couldn't download a playlist cover (%s)", type(error).__name__)
        return None
    # Check the picture's size before decoding it, so a small file can't unpack into a huge one.
    buffer = QBuffer()
    buffer.setData(QByteArray(bytes(data)))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    size = reader.size()
    if reader.format().data() not in IMAGE_FORMATS or not size.isValid():
        return None
    if size.width() > MAX_SIDE or size.height() > MAX_SIDE:
        return None
    image = reader.read()
    if image.isNull():
        return None
    # Shrunk, never cropped: Spotify's design rules keep cover art whole.
    if image.width() <= side and image.height() <= side:
        return image
    return image.scaled(
        side,
        side,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class CoverLoader(QObject):
    """Downloads covers on request and keeps them, so each one is fetched once per run."""

    cover_ready = Signal(str)  # the link of a cover that has just arrived

    def __init__(
        self,
        runner: Runner = run_in_thread_pool,
        fetch: Fetch | None = None,
        parent: QObject | None = None,
        size: int = STORED_SIZE,
    ) -> None:
        super().__init__(parent)
        self._run = runner
        self._fetch: Fetch = fetch if fetch is not None else lambda url: fetch_cover(url, size)
        self._covers: OrderedDict[str, QImage] = OrderedDict()
        self._failed: set[str] = set()  # links that gave no picture; not asked again
        self._waiting: deque[str] = deque()
        self._asked: set[str] = set()  # waiting or running
        self._running = 0

    def retry_failed(self) -> None:
        """Ask again for covers that gave no picture, as when the user presses Refresh."""
        self._failed.clear()

    def cover(self, url: str | None) -> QImage | None:
        """The cover at url if it has arrived. Otherwise None, and it is fetched if it can be."""
        if not url:
            return None
        image = self._covers.get(url)
        if image is not None:
            self._covers.move_to_end(url)
            return image
        if url not in self._asked and url not in self._failed and is_image_url(url):
            self._asked.add(url)
            self._waiting.append(url)
            self._start_next()
        return None

    def _start_next(self) -> None:
        while self._running < MAX_RUNNING and self._waiting:
            self._running += 1
            self._start(self._waiting.popleft())

    def _start(self, url: str) -> None:
        fetch = self._fetch
        self._run(lambda: fetch(url), lambda result: self._done(url, result))

    def _done(self, url: str, result: object) -> None:
        self._running -= 1
        self._asked.discard(url)
        if isinstance(result, QImage) and not result.isNull():
            self._covers[url] = result
            while len(self._covers) > MAX_KEPT:
                self._covers.popitem(last=False)
            self.cover_ready.emit(url)
        else:
            self._failed.add(url)
        self._start_next()
