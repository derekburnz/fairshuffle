"""The Check for updates window and its controller (V1-4). Fake checks; nothing is downloaded."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from fairshuffle.ui.updates import (
    BUSY_NOTE,
    INSTALL_NOTE,
    PORTABLE_NOTE,
    Stage,
    UpdateController,
    UpdateWindow,
)
from fairshuffle.update.installer import UpdateFailed
from fairshuffle.update.release import CheckResult, Release, UpdateCheckFailed

NEW = Release(
    version="1.2.0",
    page_url="https://github.com/derekburnz/fairshuffle/releases/tag/v1.2.0",
    installer_url="https://github.com/derekburnz/fairshuffle/releases/download/v1.2.0/x.exe",
    installer_size=100,
    installer_sha256="ab" * 32,
    checksum_url=None,
)
SETUP = Path("C:/fake/FairShuffle-1.2.0-setup.exe")
NEWER = CheckResult("1.0.1", NEW)


class Harness:
    def __init__(
        self,
        result: CheckResult | Exception = NEWER,
        installable: bool = True,
        download: Callable[..., Path] | None = None,
        start_fails: bool = False,
    ) -> None:
        self.quits = 0
        self.started: list[Path] = []
        self.busy = False
        self.result = result
        self.start_fails = start_fails

        def check() -> CheckResult:
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

        def fake_download(
            latest: Release, progress: Callable[[int, int], None], _c: object
        ) -> Path:
            progress(50, 100)
            progress(100, 100)
            return SETUP

        def start(path: Path) -> None:
            if self.start_fails:
                raise UpdateFailed("Windows didn't let the installer start.")
            self.started.append(path)

        self.controller = UpdateController(
            quit_app=self.quit,
            busy=lambda: self.busy,
            checker=check,
            downloader=download or fake_download,
            start_installer=start,
            can_install=lambda: installable,
        )

    def quit(self) -> None:
        self.quits += 1


def open_window(qtbot: QtBot, harness: Harness) -> UpdateWindow:
    window = UpdateWindow(harness.controller)
    qtbot.addWidget(window)
    window.open()
    qtbot.waitUntil(lambda: harness.controller.status.stage is Stage.ANSWERED)
    return window


def test_up_to_date_says_so(qapp: QApplication, qtbot: QtBot) -> None:
    window = open_window(qtbot, Harness(CheckResult("1.2.0", NEW)))

    assert window.headline.text() == "You have the latest version, FairShuffle 1.2.0."
    assert not window.update_button.isVisible()
    assert window.check_button.isVisible()


def test_a_newer_release_offers_update_now(qapp: QApplication, qtbot: QtBot) -> None:
    window = open_window(qtbot, Harness())

    assert window.headline.text() == "FairShuffle 1.2.0 is available. You have 1.0.1."
    assert window.note.text() == INSTALL_NOTE
    assert window.update_button.isVisible() and window.update_button.isEnabled()
    assert window.release_button.text() == "&What's new"


def test_update_now_downloads_starts_the_installer_and_quits(
    qapp: QApplication, qtbot: QtBot
) -> None:
    harness = Harness()
    window = open_window(qtbot, harness)

    window.update_button.click()
    qtbot.waitUntil(lambda: harness.controller.status.stage is Stage.INSTALLING)

    assert harness.started == [SETUP]
    assert harness.quits == 1
    assert not window.close_button.isEnabled()


def test_a_portable_copy_gets_the_download_page(qapp: QApplication, qtbot: QtBot) -> None:
    window = open_window(qtbot, Harness(installable=False))

    assert not window.update_button.isVisible()
    assert window.note.text() == PORTABLE_NOTE
    assert window.release_button.text() == "Open &download page"


def test_no_update_while_a_shuffle_runs(qapp: QApplication, qtbot: QtBot) -> None:
    harness = Harness()
    harness.busy = True
    window = open_window(qtbot, harness)

    assert window.note.text() == BUSY_NOTE
    assert not window.update_button.isEnabled()
    harness.controller.update_now()
    assert harness.controller.status.stage is Stage.ANSWERED


def test_a_shuffle_started_during_the_download_wins(qapp: QApplication, qtbot: QtBot) -> None:
    harness = Harness()

    def download_then_busy(latest: Release, progress: object, cancelled: object) -> Path:
        harness.busy = True
        return SETUP

    harness.controller._downloader = download_then_busy  # type: ignore[assignment]
    open_window(qtbot, harness)
    harness.controller.update_now()
    qtbot.waitUntil(lambda: harness.controller.status.error is not None)

    assert harness.controller.status.error == BUSY_NOTE
    assert harness.started == [] and harness.quits == 0


def test_a_failed_check_shows_the_message(qapp: QApplication, qtbot: QtBot) -> None:
    window = open_window(qtbot, Harness(UpdateCheckFailed("FairShuffle couldn't reach GitHub.")))

    assert window.headline.text() == "FairShuffle couldn't check for updates."
    assert window.note.text() == "FairShuffle couldn't reach GitHub."
    assert window.check_button.isVisible()


def test_a_failed_download_keeps_the_app_running(qapp: QApplication, qtbot: QtBot) -> None:
    def fails(*_args: object) -> Path:
        raise UpdateFailed("The download stopped.")

    harness = Harness(download=fails)
    window = open_window(qtbot, harness)
    window.update_button.click()
    qtbot.waitUntil(lambda: harness.controller.status.error is not None)

    assert window.note.text() == "The download stopped."
    assert harness.quits == 0
    assert window.update_button.isVisible()


def test_a_blocked_installer_keeps_the_app_running(qapp: QApplication, qtbot: QtBot) -> None:
    harness = Harness(start_fails=True)
    open_window(qtbot, harness)
    harness.controller.update_now()
    qtbot.waitUntil(lambda: harness.controller.status.error is not None)

    assert "installer" in (harness.controller.status.error or "")
    assert harness.quits == 0


def test_a_bug_in_the_check_still_answers(qapp: QApplication, qtbot: QtBot) -> None:
    window = open_window(qtbot, Harness(RuntimeError("bug")))
    assert window.note.text() == "Something went wrong. Try again later."


def test_cancel_reaches_the_download(qapp: QApplication, qtbot: QtBot) -> None:
    seen: list[bool] = []
    harness = Harness()

    def watch_cancel(latest: Release, progress: object, cancelled: Callable[[], bool]) -> Path:
        harness.controller.cancel()
        seen.append(cancelled())
        raise UpdateFailed("The update was cancelled.")

    harness.controller._downloader = watch_cancel  # type: ignore[assignment]
    open_window(qtbot, harness)
    harness.controller.update_now()
    qtbot.waitUntil(lambda: harness.controller.status.error is not None)

    assert seen == [True]


@pytest.mark.parametrize(
    ("result", "page"),
    [(CheckResult("1.0.1", NEW), NEW.page_url), (CheckResult("1.0.1", None), None)],
)
def test_the_release_page_is_a_fixed_github_address(
    qapp: QApplication, qtbot: QtBot, result: CheckResult, page: str | None
) -> None:
    harness = Harness(result)
    open_window(qtbot, harness)
    opened: list[str] = []
    harness.controller.open_release_page(lambda url: opened.append(url.toString()) or True)

    assert opened == [page or "https://github.com/derekburnz/fairshuffle/releases/latest"]
    assert all(QUrl(u).host() == "github.com" for u in opened)
