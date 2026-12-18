"""Opening a playlist in the Spotify app after a shuffle (#174, a D14 pick).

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
