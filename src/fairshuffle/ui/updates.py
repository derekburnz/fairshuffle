"""Check for updates (V1-4): the tray item's window and the work behind it.

"Check for updates" asks GitHub for the newest release on a worker thread and opens a small
window with the answer. When a newer FairShuffle is out, "Update now" downloads its installer,
checks it (update/installer.py), starts it and quits, and the installer puts the new version in
place and starts it again. A copy the installer didn't put on this PC (the portable zip, or a run
from source) gets "Open download page" instead, since updating it would leave a second copy.

FairShuffle also checks by itself, quietly. Opening it always checks (V1-15): when the user starts
it, and when the picker opens if the last answer in this run is over an hour old. A copy left
running, or started with Windows, checks once a day (V1-4 A): a minute after it starts, then hourly
it asks whether a day has passed since the last check. A newer release shows a banner in the picker
until it is installed, and a notification when the picker isn't on screen; both open this window. A
failed quiet check is only logged. Settings has a box to turn all of these off, and the time of the
last check is kept in settings.json.

The window never updates while a shuffle or an Undo is running: quitting then would stop the
run part way, so "Update now" waits, greyed out, and says why.
"""

from __future__ import annotations

import enum
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fairshuffle import __version__
from fairshuffle.storage import settings
from fairshuffle.ui.a11y import announce
from fairshuffle.update import installer, release
from fairshuffle.update.installer import UpdateFailed
from fairshuffle.update.release import CheckResult, Release, UpdateCheckFailed

TITLE = "FairShuffle Updates"
CHECKING = "Checking for updates\u2026"
UP_TO_DATE = "You have the latest version, FairShuffle {current}."
AVAILABLE = "FairShuffle {latest} is available. You have {current}."
INSTALL_NOTE = (
    "FairShuffle closes, installs the update and opens again. Your sign-in and settings stay."
)
PORTABLE_NOTE = (
    "This copy wasn't installed with the FairShuffle installer, so it can't update itself. "
    "Download the new version from its release page."
)
BUSY_NOTE = "Wait for the shuffle to finish, then update."
DOWNLOADING = "Downloading FairShuffle {latest}\u2026"
STARTING = "Starting the installer. FairShuffle will close and open again."

AUTO_NOTE = (
    "Asks GitHub for a newer FairShuffle when you open it and once a day. "
    "Nothing about you is sent."
)
BANNER_TIP = "See what's new and install it."
DAY_SECONDS = 24 * 60 * 60
FIRST_CHECK_MS = 60_000  # a minute after start, once the sign-in check is done
RECHECK_MS = 60 * 60 * 1000  # then hourly, to see whether a day has passed
OPEN_GAP_SECONDS = 60 * 60  # opening the picker again sooner than this trusts the last answer
FAILED_GAP_SECONDS = 5 * 60  # and after a failed check it waits this long before asking again

log = logging.getLogger(__name__)


class Stage(enum.Enum):
    IDLE = enum.auto()
    CHECKING = enum.auto()
    ANSWERED = enum.auto()  # result or error is set
    DOWNLOADING = enum.auto()
    INSTALLING = enum.auto()


@dataclass(frozen=True, slots=True)
class UpdateStatus:
    stage: Stage
    result: CheckResult | None = None
    error: str | None = None
    done: int = 0  # download progress in bytes
    total: int = 0


Checker = Callable[[], CheckResult]
Downloader = Callable[[Release, Callable[[int, int], None], Callable[[], bool]], Path]


class _Relay(QObject):
    finished = Signal(object)
    progress = Signal(int, int)


class _Job(QRunnable):
    def __init__(self, work: Callable[[], Any], relay: _Relay) -> None:
        super().__init__()
        self._work = work
        self._relay = relay

    def run(self) -> None:
        try:
            result: Any = self._work()
        except Exception as error:  # a bug must still reach the main thread
            log.error("Update task failed (%s)", type(error).__name__)
            result = UpdateFailed("Something went wrong. Try again later.")
        self._relay.finished.emit(result)


class UpdateController(QObject):
    """Checks GitHub, downloads and starts the installer, and reports each step."""

    status_changed = Signal(object)  # an UpdateStatus
    update_found = Signal(object)  # a Release, once per version, from a quiet check
    auto_check_changed = Signal(bool)

    def __init__(
        self,
        quit_app: Callable[[], None],
        busy: Callable[[], bool] = lambda: False,
        checker: Checker | None = None,
        downloader: Downloader | None = None,
        start_installer: Callable[[Path], None] = installer.start_installer,
        can_install: Callable[[], bool] = installer.can_install_here,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__()
        self._quit_app = quit_app
        self._busy = busy
        self._checker = checker or (lambda: release.check(requests.Session()))
        self._downloader = downloader or _download
        self._start_installer = start_installer
        self._can_install = can_install
        self._cancel = threading.Event()
        self._relay = _Relay()
        self._relay.progress.connect(self._on_progress)
        self._relays: set[_Relay] = set()
        self._clock = clock
        self._quiet = False
        self._announced: set[str] = set()
        self._asked_at: float | None = None  # when the last check in this run ended, and
        self._open_gap = OPEN_GAP_SECONDS  # how long opening the picker waits before another
        self.available: CheckResult | None = None  # the newer release found, until a check says no
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.auto_check)
        self.status = UpdateStatus(Stage.IDLE)

    @property
    def auto_check_on(self) -> bool:
        return settings.load().check_for_updates

    def set_auto_check(self, on: bool) -> None:
        """The Settings box: turn the automatic checks on or off, saved at once."""
        if on != self.auto_check_on:
            settings.save(settings.changed(check_for_updates=on))
            log.info("Automatic update checks turned %s", "on" if on else "off")
        self.auto_check_changed.emit(on)

    def start_daily_checks(
        self, first_ms: int = FIRST_CHECK_MS, every_ms: int = RECHECK_MS
    ) -> None:
        """Check a minute after start, then look hourly for a day since the last check."""
        QTimer.singleShot(first_ms, self, self.auto_check)
        self._timer.start(every_ms)

    def auto_check(self) -> None:
        """A quiet check, when the box is ticked and a day has passed since the last one."""
        saved = settings.load()
        if not saved.check_for_updates:
            return
        last = saved.last_update_check
        if last is not None and 0 <= self._clock() - last < DAY_SECONDS:
            return
        if self.status.stage in (Stage.CHECKING, Stage.DOWNLOADING, Stage.INSTALLING):
            return
        self._quiet = True
        self.check()

    def check_on_open(self) -> None:
        """A quiet check because the user opened FairShuffle (V1-15), when the box is ticked. It
        ignores the once a day rule, so a release published since the last check still shows."""
        if not settings.load().check_for_updates:
            return
        last = self._asked_at
        if last is not None and 0 <= self._clock() - last < self._open_gap:
            return
        if self.status.stage in (Stage.CHECKING, Stage.DOWNLOADING, Stage.INSTALLING):
            return
        self._quiet = True
        self.check()

    @property
    def can_install(self) -> bool:
        return self._can_install()

    @property
    def busy(self) -> bool:
        return self._busy()

    def check(self) -> None:
        """Ask GitHub for the newest release, unless a check or a download is under way."""
        if self.status.stage in (Stage.CHECKING, Stage.DOWNLOADING, Stage.INSTALLING):
            return
        if not self._quiet:
            log.info("Update check: asked from the menu")
        self._set(UpdateStatus(Stage.CHECKING))
        self._run(self._check_job, self._on_checked)

    def update_now(self) -> None:
        """Download, check and start the installer for the newer release just found."""
        result = self.status.result
        if (
            self.status.stage is not Stage.ANSWERED
            or result is None
            or result.latest is None
            or not result.newer
            or not self._can_install()
            or self._busy()
        ):
            return
        latest = result.latest
        self._cancel.clear()
        self._set(UpdateStatus(Stage.DOWNLOADING, result=result, total=latest.installer_size))
        relay = self._relay
        cancel = self._cancel

        def job() -> Path | UpdateFailed:
            try:
                return self._downloader(latest, relay.progress.emit, cancel.is_set)
            except UpdateFailed as error:
                return error

        self._run(job, self._on_downloaded)

    def cancel(self) -> None:
        """Stop a download. The partial file is thrown away."""
        if self.status.stage is Stage.DOWNLOADING:
            self._cancel.set()

    def open_release_page(self, opener: Callable[[QUrl], bool] = QDesktopServices.openUrl) -> None:
        result = self.status.result
        page = result.latest.page_url if result and result.latest else release.RELEASES_PAGE
        opener(QUrl(page))

    def shutdown(self) -> None:
        """At Quit: stop a download so its thread ends with the app, and the daily timer."""
        self._cancel.set()
        self._timer.stop()

    def _check_job(self) -> CheckResult | UpdateCheckFailed:
        try:
            return self._checker()
        except UpdateCheckFailed as error:
            return error

    def _on_checked(self, outcome: object) -> None:
        quiet, self._quiet = self._quiet, False
        self._asked_at = self._clock()
        if not isinstance(outcome, CheckResult):
            self._open_gap = FAILED_GAP_SECONDS
            if quiet and self.available is not None:
                # Nobody asked, so an open window keeps offering the release already found.
                self._set(UpdateStatus(Stage.ANSWERED, result=self.available))
            else:
                self._set(UpdateStatus(Stage.ANSWERED, error=str(outcome)))
            return  # a quiet check tries again within the hour; the log says why
        self._open_gap = OPEN_GAP_SECONDS
        settings.save(settings.changed(last_update_check=int(self._asked_at)))
        self.available = outcome if outcome.newer and outcome.latest is not None else None
        latest = outcome.latest
        if outcome.newer and latest is not None:
            log.info("Update check: FairShuffle %s is available", latest.version)
        else:
            log.info("Update check: up to date")
        self._set(UpdateStatus(Stage.ANSWERED, result=outcome))
        if quiet and outcome.newer and latest is not None and latest.version not in self._announced:
            self._announced.add(latest.version)
            self.update_found.emit(latest)

    def _on_progress(self, done: int, total: int) -> None:
        if self.status.stage is Stage.DOWNLOADING:
            self._set(UpdateStatus(Stage.DOWNLOADING, self.status.result, done=done, total=total))

    def _on_downloaded(self, outcome: object) -> None:
        result = self.status.result
        if not isinstance(outcome, Path):
            self._set(UpdateStatus(Stage.ANSWERED, result=result, error=str(outcome)))
            return
        if self._busy():  # a shuffle started during the download: don't cut it short
            self._set(UpdateStatus(Stage.ANSWERED, result=result, error=BUSY_NOTE))
            return
        try:
            self._start_installer(outcome)
        except UpdateFailed as error:
            self._set(UpdateStatus(Stage.ANSWERED, result=result, error=str(error)))
            return
        self._set(UpdateStatus(Stage.INSTALLING, result=result))
        self._quit_app()  # the installer waits for this copy to close (fairshuffle.iss)

    def _run(self, work: Callable[[], Any], done: Callable[[object], None]) -> None:
        relay = _Relay()
        self._relays.add(relay)

        def deliver(result: object) -> None:
            self._relays.discard(relay)
            done(result)

        relay.finished.connect(deliver)
        QThreadPool.globalInstance().start(_Job(work, relay))

    def _set(self, status: UpdateStatus) -> None:
        self.status = status
        self.status_changed.emit(status)


def _download(
    latest: Release, progress: Callable[[int, int], None], cancelled: Callable[[], bool]
) -> Path:
    with requests.Session() as session:
        return installer.download(latest, session, progress=progress, cancelled=cancelled)


class UpdateBanner(QFrame):
    """The line at the top of the picker while a newer FairShuffle is out (V1-15).

    It stays until the update is installed. A later check that fails leaves it up, and while a
    check runs it keeps showing the last answer, so it never flickers.
    """

    def __init__(
        self, updates: UpdateController, open_updates: Callable[[], None], parent: QWidget
    ) -> None:
        super().__init__(parent)  # never without one: shown alone it would be its own window
        self._updates = updates
        self.setObjectName("updateBanner")
        self.setStyleSheet(
            "#updateBanner { background: palette(alternate-base); border-radius: 6px;"
            " border: 1px solid palette(accent); }"
        )
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setWordWrap(True)
        font = self.label.font()
        font.setBold(True)
        self.label.setFont(font)
        self.button = QPushButton("&Get update")
        self.button.setToolTip(BANNER_TIP)
        self.button.setAccessibleDescription(BANNER_TIP)
        self.button.clicked.connect(open_updates)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.addWidget(self.label, stretch=1)
        row.addWidget(self.button)
        updates.status_changed.connect(self.refresh)
        self.refresh()

    def refresh(self, _status: object = None) -> None:
        found = self._updates.available
        text = ""
        if found is not None and found.latest is not None:
            text = AVAILABLE.format(latest=found.latest.version, current=found.current)
        if text != self.label.text():
            self.label.setText(text)
            if text:
                announce(self.label, text)
        self.setVisible(bool(text))


class UpdateWindow(QWidget):
    """A small window that shows the check's answer and the update's progress."""

    def __init__(self, updates: UpdateController) -> None:
        super().__init__(None, Qt.WindowType.Dialog)
        self._updates = updates
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(420)

        self.headline = QLabel()
        self.headline.setTextFormat(Qt.TextFormat.PlainText)
        self.headline.setWordWrap(True)
        font = self.headline.font()
        font.setBold(True)
        self.headline.setFont(font)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)

        self.release_button = QPushButton("&What's new")
        self.release_button.clicked.connect(lambda: updates.open_release_page())
        self.update_button = QPushButton("&Update now")
        self.update_button.clicked.connect(updates.update_now)
        self.check_button = QPushButton("&Check again")
        self.check_button.clicked.connect(updates.check)
        self.cancel_button = QPushButton("&Cancel")
        self.cancel_button.clicked.connect(updates.cancel)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.hide)
        buttons = QHBoxLayout()
        buttons.addWidget(self.release_button)
        buttons.addStretch()
        for button in (self.update_button, self.check_button, self.cancel_button):
            buttons.addWidget(button)
        buttons.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(self.headline)
        layout.addWidget(self.note)
        layout.addWidget(self.progress_bar)
        layout.addSpacing(6)
        layout.addLayout(buttons)

        updates.status_changed.connect(self.show_status)
        self.show_status(updates.status)

    def open(self) -> None:
        """Show the window in front and check GitHub, unless a check or download is under way
        or a newer release was just found (the notification's click)."""
        self.show()
        self.raise_()
        self.activateWindow()
        status = self._updates.status
        found = status.stage is Stage.ANSWERED and status.result is not None and status.result.newer
        if not found or status.error:
            self._updates.check()

    def show_status(self, status: UpdateStatus) -> None:
        current = status.result.current if status.result else __version__
        latest = status.result.latest if status.result else None
        newer = bool(status.result and status.result.newer and latest)
        version = latest.version if latest else ""
        headline, note = "", ""
        if status.stage in (Stage.IDLE, Stage.CHECKING):
            headline = CHECKING
        elif status.stage is Stage.DOWNLOADING:
            headline = DOWNLOADING.format(latest=version)
            note = INSTALL_NOTE
        elif status.stage is Stage.INSTALLING:
            headline = STARTING
        elif newer:
            headline = AVAILABLE.format(latest=version, current=current)
            if not self._updates.can_install:
                note = PORTABLE_NOTE
            elif self._updates.busy:
                note = BUSY_NOTE
            else:
                note = INSTALL_NOTE
        elif status.result is not None:
            headline = UP_TO_DATE.format(current=current)
        else:
            headline = "FairShuffle couldn't check for updates."
        if status.error:
            note = status.error  # what went wrong wins over the usual note

        self.headline.setText(headline)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        downloading = status.stage is Stage.DOWNLOADING
        self.progress_bar.setVisible(downloading)
        if downloading:
            self.progress_bar.setRange(0, max(status.total, 1))
            self.progress_bar.setValue(min(status.done, status.total))
        answered = status.stage is Stage.ANSWERED
        installable = newer and self._updates.can_install
        self.update_button.setVisible(answered and installable)
        self.update_button.setEnabled(not self._updates.busy)
        self.release_button.setVisible(newer and status.stage is not Stage.INSTALLING)
        self.release_button.setText(
            "Open &download page" if newer and not installable else "&What's new"
        )
        self.check_button.setVisible(answered and not newer)
        self.cancel_button.setVisible(downloading)
        self.close_button.setEnabled(status.stage is not Stage.INSTALLING)
        default = self.update_button if self.update_button.isVisible() else self.close_button
        default.setDefault(True)
        self.adjustSize()  # the note's length changes with each stage; never cut it off
        announce(self.headline, headline)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802  # Qt's name
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
