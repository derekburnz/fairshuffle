"""The user's FairShuffle settings, kept between runs in %APPDATA%\\FairShuffle\\settings.json.

It holds whether shuffles keep each song's "date added" (keep-order mode, P4-4) and, since
v1.0 (D17 A, #50), the Client ID of the user's own Spotify app, entered once in the setup window.
A Client ID is a public app name, not a secret (sign-in uses PKCE), but it is tied to the user's
Spotify account, so it is masked in logs like the .env value and never shows in a repr.
Since V1-4 it also holds whether FairShuffle checks GitHub for updates by itself (on by default)
and when it last did, and since V1-18 whether the windows are light, dark or the same as Windows.

A missing or damaged file gives the defaults, and a file that can't be saved only means the
choice is forgotten at the next start, so neither ever stops the app. changed() reads the file
fresh before it writes, so the two windows that save settings never undo each other's change.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from fairshuffle.storage.logging_setup import mask_secret
from fairshuffle.storage.paths import settings_file

MAX_FILE_BYTES = 100_000  # a few bytes in practice; anything bigger isn't ours
# Spotify's Client IDs are 32 hex characters today; letters and digits of a sane length are
# accepted so a future format still works, and nothing else (no spaces, quotes or line breaks).
CLIENT_ID = re.compile(r"[0-9A-Za-z]{16,64}")

log = logging.getLogger(__name__)


class Theme(StrEnum):
    """How the windows are drawn (V1-18). The values are what settings.json holds."""

    SYSTEM = "system"  # the same as Windows
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True)
class Settings:
    keep_date_added: bool = False  # fast mode is the default (D12)
    client_id: str | None = field(default=None, repr=False)  # the user's own Spotify app (D17)
    check_for_updates: bool = True  # ask GitHub once a day for a newer FairShuffle (V1-4)
    last_update_check: int | None = None  # when it last did, in seconds since 1970 (UTC)
    show_now_playing: bool = True  # the now playing panel beside the picker's list (V1-10)
    theme: Theme = Theme.SYSTEM  # light, dark or the same as Windows (V1-18)


def valid_client_id(text: str) -> bool:
    return CLIENT_ID.fullmatch(text) is not None


def load() -> Settings:
    """The saved settings, or the defaults when there are none or they can't be read."""
    path = settings_file()
    try:
        if not path.is_file():
            return Settings()
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("too big")
        # utf-8-sig also reads a file Notepad saved "with BOM", which plain utf-8 refuses.
        data: Any = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except OSError, ValueError, RecursionError:  # RecursionError: deeply nested JSON
        # The OS message can quote the path, which holds the Windows user name.
        log.warning("The settings file couldn't be read; using the defaults")
        return Settings()
    keep = data.get("keep_date_added", False)
    client_id = data.get("client_id")
    if not (isinstance(client_id, str) and valid_client_id(client_id)):
        client_id = None
    else:
        mask_secret(client_id)  # masked wherever it is read, before any log line could hold it
    check = data.get("check_for_updates", True)
    now_playing = data.get("show_now_playing", True)
    theme = data.get("theme")
    last = data.get("last_update_check")
    if not isinstance(last, int) or isinstance(last, bool) or not 0 <= last < 2**40:
        last = None
    return Settings(
        keep_date_added=keep if isinstance(keep, bool) else False,
        client_id=client_id,
        check_for_updates=check if isinstance(check, bool) else True,
        last_update_check=last,
        show_now_playing=now_playing if isinstance(now_playing, bool) else True,
        theme=Theme(theme) if isinstance(theme, str) and theme in Theme else Theme.SYSTEM,
    )


def save(settings: Settings) -> bool:
    """Save the settings. Returns False (and logs) when they couldn't be written."""
    path = settings_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {
            "keep_date_added": settings.keep_date_added,
            "check_for_updates": settings.check_for_updates,
            "show_now_playing": settings.show_now_playing,
            "theme": settings.theme.value,
        }
        if settings.last_update_check is not None:
            data["last_update_check"] = settings.last_update_check
        if settings.client_id is not None:
            data["client_id"] = settings.client_id
        _write_atomically(path, json.dumps(data))
    except OSError:
        log.warning("Saving the settings failed")
        return False
    return True


def changed(**changes: Any) -> Settings:
    """The saved settings, read fresh, with the given fields changed, ready for save(). Reading
    first means a change made in one window keeps whatever another window saved."""
    return replace(load(), **changes)


def _write_atomically(path: Path, text: str) -> None:
    """Write a temp file next to path, then swap it in, so a crash never leaves half a file."""
    handle, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    os.close(handle)
    try:
        with open(temp_name, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
