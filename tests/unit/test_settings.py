"""The settings file: the "Keep date added" choice survives a restart, and a bad file is ignored."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from fairshuffle.storage import settings
from fairshuffle.storage.paths import settings_file
from fairshuffle.storage.settings import Settings


def test_settings_live_under_roaming_app_data() -> None:
    assert settings_file() == Path(os.environ["APPDATA"]) / "FairShuffle" / "settings.json"


def test_without_a_file_the_defaults_pick_fast_mode() -> None:
    assert settings.load() == Settings(keep_date_added=False)


def test_a_saved_choice_reads_back() -> None:
    assert settings.save(Settings(keep_date_added=True))

    assert settings.load() == Settings(keep_date_added=True)
    assert not list(settings_file().parent.glob(".tmp-*"))  # the temp file was swapped in


def test_a_file_saved_with_a_byte_order_mark_still_reads() -> None:
    """Notepad's "UTF-8 with BOM" must not count as damaged and forget the Client ID."""
    client_id = "0123456789abcdef0123456789abcdef"  # fake, in Spotify's 32-hex format
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(
        f'{{"keep_date_added": true, "client_id": "{client_id}"}}', encoding="utf-8-sig"
    )

    assert settings.load() == Settings(keep_date_added=True, client_id=client_id)


@pytest.mark.parametrize(
    "text",
    ["not json", "[]", '{"keep_date_added": "yes"}', '{"keep_date_added": 1}', ""],
)
def test_a_damaged_file_gives_the_defaults(text: str) -> None:
    settings_file().parent.mkdir(parents=True)
    settings_file().write_text(text, encoding="utf-8")

    assert settings.load() == Settings()


def test_an_oversized_file_is_not_read() -> None:
    settings_file().parent.mkdir(parents=True)
    settings_file().write_text(" " * (settings.MAX_FILE_BYTES + 1), encoding="utf-8")

    assert settings.load() == Settings()


def test_a_failed_save_is_logged_without_the_path(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Access is denied", str(settings_file()))

    monkeypatch.setattr(settings, "_write_atomically", refuse)
    caplog.set_level(logging.WARNING)

    assert not settings.save(Settings(keep_date_added=True))
    assert caplog.messages == ["Saving the settings failed"]
    assert settings.load() == Settings()


def test_deeply_nested_json_gives_the_defaults() -> None:
    # json.loads raises RecursionError, not ValueError, on deep nesting; the app must still start.
    settings_file().parent.mkdir(parents=True)
    settings_file().write_text("[" * 99_000, encoding="utf-8")

    assert settings.load() == Settings()


def test_update_checks_are_on_by_default_and_read_back() -> None:
    assert settings.load().check_for_updates
    assert settings.load().last_update_check is None

    assert settings.save(Settings(check_for_updates=False, last_update_check=1_766_000_000))

    assert settings.load() == Settings(check_for_updates=False, last_update_check=1_766_000_000)


@pytest.mark.parametrize(
    "text",
    [
        '{"check_for_updates": "no", "last_update_check": "today"}',
        '{"check_for_updates": 0, "last_update_check": -5}',
        '{"last_update_check": true}',
        '{"last_update_check": 1e30}',
    ],
)
def test_odd_update_values_give_the_defaults(text: str) -> None:
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(text, encoding="utf-8")

    loaded = settings.load()
    assert loaded.check_for_updates
    assert loaded.last_update_check is None


def test_the_now_playing_panel_shows_by_default_and_its_choice_is_kept() -> None:
    assert settings.load().show_now_playing

    assert settings.save(Settings(show_now_playing=False))

    assert not settings.load().show_now_playing


@pytest.mark.parametrize("value", ['"no"', "0", "null", "[]"])
def test_an_odd_now_playing_value_shows_the_panel(value: str) -> None:
    settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings_file().write_text(f'{{"show_now_playing": {value}}}', encoding="utf-8")

    assert settings.load().show_now_playing
