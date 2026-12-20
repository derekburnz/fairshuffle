"""Opening a playlist in the Spotify app after a shuffle (#174, a D14 pick), or the song playing
now from the now playing panel (#213).

The Spotify app registers the spotify: link scheme with Windows, so spotify:playlist:<id> opens
the playlist there. When no app answers (Spotify not installed), the same playlist opens on
open.spotify.com in the browser. Only those two fixed forms are ever opened, and only for an
ID made of the letters and digits Spotify uses, so nothing from a reply can steer the link.
No API call and no extra scope is needed.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

_ID = re.compile(r"[0-9A-Za-z]{1,64}")  # base62, as spotify/playlists.py checks
_SONG = re.compile(r"spotify:(track|episode):([0-9A-Za-z]{1,64})")

Opener = Callable[[QUrl], bool]


def playlist_links(playlist_id: str) -> tuple[QUrl, QUrl]:
    """The app link, then the web page. ValueError for anything that isn't a Spotify ID."""
    if not _ID.fullmatch(playlist_id):
        raise ValueError("not a Spotify playlist ID")
    return (
        QUrl(f"spotify:playlist:{playlist_id}"),
        QUrl(f"https://open.spotify.com/playlist/{playlist_id}"),
    )


def open_in_spotify(playlist_id: str, opener: Opener = QDesktopServices.openUrl) -> bool:
    """Open the playlist in the Spotify app, or on the web when no app takes the link."""
    try:
        app, web = playlist_links(playlist_id)
    except ValueError:
        return False
    return opener(app) or opener(web)


def song_links(uri: str) -> tuple[QUrl, QUrl]:
    """The app link, then the web page, for a song or episode URI such as spotify:track:<id>
    (the now playing panel's link back to Spotify). ValueError for anything else."""
    match = _SONG.fullmatch(uri)
    if match is None:
        raise ValueError("not a Spotify song or episode URI")
    kind, item_id = match.groups()
    return QUrl(f"spotify:{kind}:{item_id}"), QUrl(f"https://open.spotify.com/{kind}/{item_id}")


def open_song_in_spotify(uri: str, opener: Opener = QDesktopServices.openUrl) -> bool:
    """Open the song or episode in the Spotify app, or on the web when no app takes the link."""
    try:
        app, web = song_links(uri)
    except ValueError:
        return False
    return opener(app) or opener(web)
