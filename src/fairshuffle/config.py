"""Reads FairShuffle's Spotify settings: the Client ID and the Redirect URI.

They come from the environment first, then from a .env file: the gitignored one at the top of
the project folder when running from source (P2-3), or one next to FairShuffle.exe (P5-4; the
build never ships one). A value set in the shell always wins, which also lets tests give every
run fake values without ever reading a developer's real .env.

Since v1.0 (D17 A, #50) most people never make a .env: FairShuffle asks for the Client ID of
their own Spotify app once, in the setup window, and keeps it in settings.json. That is the last
place looked, so a developer's .env still wins.

The Client ID is registered with mask_secret() as soon as it is read, so it can't reach a log.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

from fairshuffle.auth.loopback import InvalidRedirectUri, RedirectTarget
from fairshuffle.storage import settings as saved_settings
from fairshuffle.storage.logging_setup import mask_secret

CLIENT_ID_VARIABLE = "SPOTIFY_CLIENT_ID"
REDIRECT_URI_VARIABLE = "SPOTIFY_REDIRECT_URI"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
PLACEHOLDER_CLIENT_ID = "your-client-id-here"  # the value in .env.example
NOT_SET_UP = (
    'FairShuffle needs the Client ID of your own Spotify app. Pick "Set up FairShuffle" in the '
    "tray menu; it takes about five minutes, once."
)


class ConfigError(Exception):
    """A Spotify setting is missing or unusable. The message says how to fix it."""


@dataclass(frozen=True, slots=True)
class SpotifySettings:
    client_id: str = field(repr=False)
    redirect_uri: str
    redirect: RedirectTarget


def dev_env_file() -> Path | None:
    """The .env to read: next to FairShuffle.exe in a PyInstaller build (P5-4), in the project
    folder when running from a source checkout, else None."""
    if _built():
        return Path(sys.executable).resolve().parent / ".env"
    project = Path(__file__).resolve().parents[2]  # src/fairshuffle/config.py -> project folder
    if not (project / "pyproject.toml").is_file():
        return None
    return project / ".env"


def _built() -> bool:
    """True in the PyInstaller build, which sets sys.frozen."""
    return bool(getattr(sys, "frozen", False))


def _reader(env_file: Path | None) -> Callable[[str], str]:
    path = env_file if env_file is not None else dev_env_file()
    file_values = dotenv_values(path) if path is not None and path.is_file() else {}

    def read(name: str) -> str:
        return (os.environ.get(name) or file_values.get(name) or "").strip()

    return read


def client_id_set_elsewhere(env_file: Path | None = None) -> bool:
    """True when the environment or a .env names a Client ID, which wins over settings.json."""
    value = _reader(env_file)(CLIENT_ID_VARIABLE)
    return bool(value) and value != PLACEHOLDER_CLIENT_ID


def redirect_uri(env_file: Path | None = None) -> str:
    """The Redirect URI to register in the Spotify dashboard, for the setup window to show."""
    return _reader(env_file)(REDIRECT_URI_VARIABLE) or DEFAULT_REDIRECT_URI


def load_settings(env_file: Path | None = None) -> SpotifySettings:
    """Read the settings from the environment, then env_file (default: the dev or exe .env),
    then the Client ID saved by the setup window."""
    read = _reader(env_file)
    client_id = read(CLIENT_ID_VARIABLE)
    if client_id == PLACEHOLDER_CLIENT_ID:
        client_id = ""
    client_id = client_id or saved_settings.load().client_id or ""
    if not client_id:
        raise ConfigError(NOT_SET_UP)
    mask_secret(client_id)

    redirect_uri = read(REDIRECT_URI_VARIABLE) or DEFAULT_REDIRECT_URI
    try:
        redirect = RedirectTarget.parse(redirect_uri)
    except InvalidRedirectUri as error:
        raise ConfigError(f"{REDIRECT_URI_VARIABLE} can't be used: {error}") from None
    return SpotifySettings(client_id=client_id, redirect_uri=redirect_uri, redirect=redirect)
