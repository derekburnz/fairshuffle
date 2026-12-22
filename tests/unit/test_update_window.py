"""The Check for updates window and its controller (V1-4). Fake checks; nothing is downloaded."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from fairshuffle.storage import settings
from fairshuffle.ui.updates import (
    BUSY_NOTE,
    DAY_SECONDS,
    FAILED_GAP_SECONDS,
    INSTALL_NOTE,
    OPEN_GAP_SECONDS,
    PORTABLE_NOTE,
    Stage,
    UpdateBanner,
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


class Clock:
    def __init__(self, now: float = 1_766_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def quiet_harness(result: CheckResult | Exception = NEWER) -> tuple[Harness, Clock, list[str]]:
    harness = Harness(result)
    clock = Clock()
    harness.controller._clock = clock  # type: ignore[assignment]
    found: list[str] = []
    harness.controller.update_found.connect(lambda latest: found.append(latest.version))
    return harness, clock, found


def answered(harness: Harness) -> bool:
    return harness.controller.status.stage is Stage.ANSWERED


def test_the_daily_check_is_on_by_default_and_tells_once(qapp: QApplication, qtbot: QtBot) -> None:
    harness, clock, found = quiet_harness()

    harness.controller.auto_check()
    qtbot.waitUntil(lambda: answered(harness))
    assert found == ["1.2.0"]
    assert settings.load().last_update_check == int(clock.now)

    clock.now += DAY_SECONDS - 1  # not a day yet: no request
    harness.controller.auto_check()
    assert answered(harness)

    clock.now += 2  # a day on: checks again, but the same version isn't announced twice
    harness.controller.auto_check()
    qtbot.waitUntil(lambda: answered(harness))
    assert found == ["1.2.0"]
    assert settings.load().last_update_check == int(clock.now)


def test_a_manual_check_never_shows_the_notification(qapp: QApplication, qtbot: QtBot) -> None:
    harness, _clock, found = quiet_harness()
    harness.controller.check()
    qtbot.waitUntil(lambda: answered(harness))
    assert found == []


def test_the_settings_box_turns_the_daily_check_off(qapp: QApplication, qtbot: QtBot) -> None:
    harness, _clock, found = quiet_harness()
    changes: list[bool] = []
    harness.controller.auto_check_changed.connect(changes.append)

    harness.controller.set_auto_check(False)
    harness.controller.auto_check()

    assert not settings.load().check_for_updates
    assert harness.controller.status.stage is Stage.IDLE  # nothing was asked
    assert changes == [False]
    harness.controller.set_auto_check(True)
    assert settings.load().check_for_updates


def test_a_failed_quiet_check_tries_again_later(qapp: QApplication, qtbot: QtBot) -> None:
    harness, _clock, found = quiet_harness(UpdateCheckFailed("offline"))

    harness.controller.auto_check()
    qtbot.waitUntil(lambda: answered(harness))

    assert found == []
    assert settings.load().last_update_check is None  # so the next hourly look checks again


def test_the_timer_runs_the_first_check(qapp: QApplication, qtbot: QtBot) -> None:
    harness, _clock, found = quiet_harness()
    harness.controller.start_daily_checks(first_ms=10, every_ms=60_000)
    qtbot.waitUntil(lambda: found == ["1.2.0"])
    harness.controller.shutdown()


def test_the_window_opened_from_the_notice_keeps_the_answer(
    qapp: QApplication, qtbot: QtBot
) -> None:
    harness, _clock, _found = quiet_harness()
    harness.controller.auto_check()
    qtbot.waitUntil(lambda: answered(harness))
    window = UpdateWindow(harness.controller)
    qtbot.addWidget(window)

    window.open()

    assert answered(harness)  # no second request
    assert window.update_button.isVisible()


def test_opening_checks_even_when_the_daily_check_already_ran(
    qapp: QApplication, qtbot: QtBot
) -> None:
    """V1-15: 1.2.0 came out hours after 1.1.0's daily check, so opening 1.1.0 said nothing."""
    harness, clock, found = quiet_harness()
    settings.save(settings.changed(last_update_check=int(clock.now) - 600))
    harness.controller.auto_check()
    assert harness.controller.status.stage is Stage.IDLE  # the once a day rule holds it back

    harness.controller.check_on_open()

    qtbot.waitUntil(lambda: found == ["1.2.0"])
    assert harness.controller.available == NEWER


def test_opening_again_within_the_hour_trusts_the_last_answer(
    qapp: QApplication, qtbot: QtBot
) -> None:
    harness, clock, _found = quiet_harness()
    harness.controller.check_on_open()
    qtbot.waitUntil(lambda: answered(harness))

    clock.now += OPEN_GAP_SECONDS - 1
    harness.controller.check_on_open()
    assert answered(harness)

    clock.now += 2
    harness.controller.check_on_open()
    assert harness.controller.status.stage is Stage.CHECKING
    harness.controller.check_on_open()  # one at a time
    qtbot.waitUntil(lambda: answered(harness))


def test_the_settings_box_turns_the_check_on_opening_off(qapp: QApplication) -> None:
    harness, _clock, _found = quiet_harness()
    harness.controller.set_auto_check(False)
    harness.controller.check_on_open()
    assert harness.controller.status.stage is Stage.IDLE


def test_a_failed_check_on_opening_is_tried_again_minutes_later(
    qapp: QApplication, qtbot: QtBot
) -> None:
    harness, clock, found = quiet_harness(UpdateCheckFailed("offline"))
    harness.controller.check_on_open()
    qtbot.waitUntil(lambda: answered(harness))

    harness.result = NEWER
    harness.controller.check_on_open()
    assert answered(harness)  # too soon: opening it over and over never floods GitHub
    clock.now += FAILED_GAP_SECONDS
    harness.controller.check_on_open()

    qtbot.waitUntil(lambda: found == ["1.2.0"])


def test_a_failed_quiet_check_keeps_update_now_in_an_open_window(
    qapp: QApplication, qtbot: QtBot
) -> None:
    harness, clock, _found = quiet_harness()
    window = open_window(qtbot, harness)
    harness.result = UpdateCheckFailed("offline")
    clock.now += OPEN_GAP_SECONDS

    harness.controller.check_on_open()
    assert harness.controller.status.stage is Stage.CHECKING
    qtbot.waitUntil(lambda: answered(harness))

    assert window.update_button.isVisible()
    assert "offline" not in window.note.text()


def test_the_banner_shows_a_newer_release_until_a_check_says_otherwise(
    qapp: QApplication, qtbot: QtBot
) -> None:
    harness, _clock, _found = quiet_harness()
    opened: list[bool] = []
    window = QWidget()
    qtbot.addWidget(window)
    banner = UpdateBanner(harness.controller, lambda: opened.append(True), window)
    assert banner.isHidden()

    harness.controller.check()
    assert banner.isHidden()  # nothing to say while the first check runs
    qtbot.waitUntil(lambda: answered(harness))
    assert not banner.isHidden()
    assert banner.label.text() == "FairShuffle 1.2.0 is available. You have 1.0.1."
    banner.button.click()
    assert opened == [True]

    harness.result = UpdateCheckFailed("offline")
    harness.controller.check()
    assert not banner.isHidden()  # no flicker during a later check
    qtbot.waitUntil(lambda: answered(harness))
    assert not banner.isHidden()  # and a failed one doesn't take it away

    harness.result = CheckResult("1.2.0", NEW)
    harness.controller.check()
    qtbot.waitUntil(lambda: answered(harness))
    assert banner.isHidden()
