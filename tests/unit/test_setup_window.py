"""The first-run setup window (#50, D17 A): the Client ID of the user's own Spotify app."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from fairshuffle.storage import logging_setup, settings
from fairshuffle.ui.account import AccountController, AccountState, AccountStatus
from fairshuffle.ui.settings_window import SettingsWindow
from fairshuffle.ui.setup_window import (
    DASHBOARD_URL,
    GUIDE_URL,
    INVALID,
    NO_SECRET,
    SAVE_FAILED,
    SET_ELSEWHERE,
    SetupWindow,
)
from fairshuffle.ui.tray import TrayIcon

CLIENT_ID = "0123456789abcdef0123456789abcdef"  # fake, in Spotify's 32-hex format


class Opened:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def __call__(self, url: QUrl) -> bool:
        self.urls.append(url.toString())
        return True


@pytest.fixture
def opened() -> Opened:
    return Opened()


@pytest.fixture
def window(qtbot: QtBot, opened: Opened) -> Iterator[SetupWindow]:
    window = SetupWindow(
        open_url=opened,
        redirect_uri="http://127.0.0.1:8888/callback",
        set_elsewhere=lambda: False,  # the test run's fake SPOTIFY_CLIENT_ID would say otherwise
    )
    qtbot.addWidget(window)
    window.open()
    yield window
    window.hide()


def test_it_shows_the_redirect_uri_to_copy_and_an_empty_box(window: SetupWindow) -> None:
    assert window.redirect.text() == "http://127.0.0.1:8888/callback"
    assert window.redirect.isReadOnly()
    assert window.client_id.text() == ""
    assert not window.save_button.isEnabled()
    assert window.note.text() == NO_SECRET


def test_copy_puts_the_redirect_uri_on_the_clipboard(window: SetupWindow) -> None:
    window.copy_button.click()

    clipboard = QApplication.clipboard()
    assert clipboard is not None
    assert clipboard.text() == "http://127.0.0.1:8888/callback"


def test_the_buttons_open_only_the_two_fixed_pages(window: SetupWindow, opened: Opened) -> None:
    window.dashboard_button.click()
    window.guide_button.click()

    assert opened.urls == [DASHBOARD_URL, GUIDE_URL]
    assert all(url.startswith("https://") for url in opened.urls)


def test_a_client_id_is_saved_masked_and_reported(qtbot: QtBot, window: SetupWindow) -> None:
    window.client_id.setText(f"  {CLIENT_ID}  ")  # pasted with spaces around it

    with qtbot.waitSignal(window.saved):
        window.save_button.click()

    assert settings.load().client_id == CLIENT_ID
    assert CLIENT_ID in logging_setup._masked_values
    assert not window.isVisible()
    assert window.client_id.text() == ""


def test_saving_keeps_the_keep_order_choice(window: SetupWindow) -> None:
    settings.save(settings.Settings(keep_date_added=True))
    window.client_id.setText(CLIENT_ID)

    window.save()

    assert settings.load() == settings.Settings(keep_date_added=True, client_id=CLIENT_ID)


@pytest.mark.parametrize("text", ["abc", "0123456789abcdef 0123456789abcdef", "'; drop", "é" * 32])
def test_something_that_isnt_a_client_id_is_refused(window: SetupWindow, text: str) -> None:
    window.client_id.setText(text)

    window.save()

    assert window.note.text() == INVALID
    assert window.isVisible()
    assert settings.load().client_id is None


def test_typing_again_clears_the_complaint(window: SetupWindow) -> None:
    window.client_id.setText("abc")
    window.save()
    window.client_id.setText("abcd")

    assert window.note.text() == NO_SECRET


def test_a_failed_save_says_so(window: SetupWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "save", lambda _settings: False)
    window.client_id.setText(CLIENT_ID)

    window.save()

    assert window.note.text() == SAVE_FAILED
    assert window.isVisible()


def test_a_saved_client_id_survives_a_keep_order_change() -> None:
    settings.save(settings.Settings(client_id=CLIENT_ID))

    settings.save(settings.changed(keep_date_added=True))

    assert settings.load().client_id == CLIENT_ID


def test_a_damaged_client_id_in_the_file_is_ignored() -> None:
    settings.settings_file().parent.mkdir(parents=True, exist_ok=True)
    settings.settings_file().write_text('{"client_id": "not valid!"}', encoding="utf-8")

    assert settings.load().client_id is None


def test_a_loaded_client_id_is_masked_for_the_log() -> None:
    other = "fedcba9876543210fedcba9876543210"  # fake
    settings.save(settings.Settings(client_id=other))

    settings.load()

    assert other in logging_setup._masked_values


def test_the_client_id_stays_out_of_repr() -> None:
    assert CLIENT_ID not in repr(settings.Settings(client_id=CLIENT_ID))


# The tray: the window opens by itself once, from the menu after that, and a save signs in.


@pytest.fixture
def account(qapp: QApplication) -> AccountController:
    return AccountController(runner=lambda job, done: None)


def test_the_tray_opens_setup_once_when_no_client_id_is_found(
    account: AccountController, monkeypatch: pytest.MonkeyPatch
) -> None:
    tray = TrayIcon(quit_app=lambda: None, account=account)
    shown: list[str] = []
    monkeypatch.setattr(tray, "showMessage", lambda _title, text, *_: shown.append(text))

    tray.show_account_status(AccountStatus(AccountState.SETUP_NEEDED))
    first = tray.setup_window
    assert first is not None and first.isVisible()
    first.hide()
    tray.show_account_status(AccountStatus(AccountState.SETUP_NEEDED, message="Not set up."))

    assert not first.isVisible()  # not again on its own; a message instead
    assert shown == ["Not set up."]
    account._status = AccountStatus(AccountState.SETUP_NEEDED)  # as the controller would be
    tray.account_action.trigger()  # "Set up FairShuffle..."
    assert first.isVisible()
    first.hide()
    tray.hide()


def test_saving_in_setup_starts_the_sign_in(
    account: AccountController, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(account, "sign_in", lambda: calls.append("sign_in"))
    tray = TrayIcon(quit_app=lambda: None, account=account, offer_setup=False)
    tray.show_setup()
    window = tray.setup_window
    assert window is not None
    window.client_id.setText(CLIENT_ID)

    window.save()

    assert calls == ["sign_in"]
    tray.hide()


def test_settings_offers_to_change_the_spotify_app(qtbot: QtBot) -> None:
    from fakes.ui_fakes import FakeAccount, HeldJobs

    from fairshuffle.storage.startup import StartWithWindows
    from fairshuffle.ui.shuffle import ShuffleController

    shuffles = ShuffleController(FakeAccount(), runner=HeldJobs())  # type: ignore[arg-type]
    changes: list[str] = []
    window = SettingsWindow(shuffles, StartWithWindows(None), lambda: changes.append("change"))
    qtbot.addWidget(window)

    window.change_app_button.click()

    assert changes == ["change"]
    plain = SettingsWindow(shuffles, StartWithWindows(None))
    qtbot.addWidget(plain)
    assert plain.change_app_button.isHidden()


def test_a_client_id_set_in_the_environment_or_env_is_pointed_out(
    qtbot: QtBot, opened: Opened
) -> None:
    """Otherwise Save would seem to work while sign-in kept the other Client ID (v1.0 review)."""
    window = SetupWindow(open_url=opened, redirect_uri="x", set_elsewhere=lambda: True)
    qtbot.addWidget(window)
    window.open()

    assert window.note.text() == SET_ELSEWHERE
    window.client_id.setText("not valid")
    window.save()
    window.client_id.setText("x")
    assert window.note.text() == SET_ELSEWHERE  # back to the right note, not NO_SECRET
    window.hide()
