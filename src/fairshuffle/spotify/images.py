"""Choosing a cover picture from the images list Spotify sends with a playlist, album or show.

Spotify lists up to three images, widest first, and can leave width and height out (null), as it
does for a playlist cover the user uploaded. Each link is temporary: the docs say it expires in
less than a day, so a link is used for the current list only and never saved (Rule 4, checked
2026-12-20 against the GET /me/playlists reference).
"""

from __future__ import annotations

import re
from typing import Any, TypeGuard

# The path is printable ASCII with no backslash, so the link can't carry anything odd onward.
_IMAGE_HOST = re.compile(r"https://([a-z0-9-]+\.)*(scdn\.co|spotifycdn\.com)/[!-\[\]-~]*")
MAX_URL_LENGTH = 2_000


def is_image_url(url: str) -> bool:
    """True for an https link on one of Spotify's image hosts, the only ones FairShuffle fetches."""
    return len(url) <= MAX_URL_LENGTH and _IMAGE_HOST.fullmatch(url) is not None


def best_image(images: Any, size: int = 300) -> str | None:
    """The https URL of the smallest image at least size pixels wide, else the largest one.

    Only links on Spotify's image hosts are kept, so a reply can't point the app at another
    server.
    """
    if not isinstance(images, list):
        return None
    usable: list[tuple[int, str]] = []
    for image in images:
        if not isinstance(image, dict):
            continue
        url = image.get("url")
        width = image.get("width")
        if isinstance(url, str) and is_image_url(url):
            usable.append((width if _is_count(width) else 0, url))
    if not usable:
        return None
    big_enough = [entry for entry in usable if entry[0] >= size]
    if big_enough:
        return min(big_enough)[1]
    return max(usable)[1]


def _is_count(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
