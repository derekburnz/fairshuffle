"""Starting the app: Qt settings, logging, the tray icon and the exit code when the user quits."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import QMessageLogContext, QTimer, QtMsgType, qWarning
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from fairshuffle import __version__, app
from fairshuffle.storage.logging_setup import HOME_MASK
from fairshuffle.ui.account import AccountController
from fairshuffle.ui.now_playing import NowPlayingController
from fairshuffle.ui.play import PlayController
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.theme import ThemeController
from fairshuffle.ui.tray import TrayIcon
from fairshuffle.ui.true_shuffle import TrueShuffleController
from fairshuffle.ui.updates import UpdateController


def read_log() -> str:
    """The log file the test wrote, under the temp LOCALAPPDATA that conftest set."""
    for handler in logging.getLogger().handlers:
        handler.flush()
    log_file = Path(os.environ["LOCALAPPDATA"]) / "FairShuffle" / "logs" / "fairshuffle.log"
    return log_file.read_text(encoding="utf-8")


def tray_that_quits_once_running(
    quit_app: Callable[[], None],
    account: AccountController | None = None,
    playlists: PlaylistController | None = None,
    shuffles: ShuffleController | None = None,
    true_shuffle: TrueShuffleController | None = None,
    updates: UpdateController | None = None,
    now_playing: NowPlayingController | None = None,
    theme: ThemeController | None = None,
    play: PlayController | None = None,
) -> TrayIcon:
    tray = TrayIcon(
        quit_app=quit_app,
        account=account,
        playlists=playlists,
        shuffles=shuffles,
        true_shuffle=true_shuffle,
        updates=updates,
        now_playing=now_playing,
        theme=theme,
        play=play,
    )
    # Picks Quit from the menu as soon as the event loop is running.
    QTimer.singleShot(0, tray.quit_action.trigger)
    return tray


def test_create_application_reuses_qt_and_keeps_running_without_windows(
    qapp: QApplication,
) -> None:
    application = app.create_application()

    assert application is qapp
    assert application.applicationName() == "FairShuffle"
    assert application.applicationVersion() == __version__
    assert application.quitOnLastWindowClosed() is False


def test_run_shows_the_tray_icon_and_exits_with_code_zero_on_quit(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    created: list[TrayIcon] = []

    accounts: list[AccountController | None] = []
    lists: list[PlaylistController | None] = []
    runs: list[ShuffleController | None] = []
    toggles: list[TrueShuffleController | None] = []
    checks: list[UpdateController | None] = []
    panels: list[NowPlayingController | None] = []
    themes: list[ThemeController | None] = []
    plays: list[PlayController | None] = []

    def record_tray(
        quit_app: Callable[[], None],
        account: AccountController | None = None,
        playlists: PlaylistController | None = None,
        shuffles: ShuffleController | None = None,
        true_shuffle: TrueShuffleController | None = None,
        updates: UpdateController | None = None,
        now_playing: NowPlayingController | None = None,
        theme: ThemeController | None = None,
        play: PlayController | None = None,
    ) -> TrayIcon:
        themes.append(theme)
        plays.append(play)
        checks.append(updates)
        panels.append(now_playing)
        accounts.append(account)
        lists.append(playlists)
        runs.append(shuffles)
        toggles.append(true_shuffle)
        created.append(
            tray_that_quits_once_running(
                quit_app,
                account,
                playlists,
                shuffles,
                true_shuffle,
                updates,
                now_playing,
                theme,
                play,
            )
        )
        return created[-1]

    monkeypatch.setattr(app, "TrayIcon", record_tray)

    assert app.run() == 0
    assert len(created) == 1
    assert not created[0].isVisible()
    assert isinstance(accounts[0], AccountController)  # the menu has the account items
    assert isinstance(toggles[0], TrueShuffleController)  # and the True Shuffle tick box
    assert isinstance(themes[0], ThemeController)  # and the light and dark switch
    assert isinstance(plays[0], PlayController)  # and Play on each playlist
    assert isinstance(lists[0], PlaylistController)  # and the playlist picker
    assert isinstance(runs[0], ShuffleController)  # with its Shuffle and Undo buttons
    assert isinstance(checks[0], UpdateController)  # and Check for updates (V1-4)
    assert isinstance(panels[0], NowPlayingController)  # and the now playing panel (V1-10)


@pytest.fixture(autouse=True)
def opening_checks(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Count the update checks run() asks for because the user opened it, asking nobody."""
    checks: list[bool] = []
    monkeypatch.setattr(UpdateController, "check_on_open", lambda _self: checks.append(True))
    return checks


@pytest.mark.parametrize(
    ("argv", "checks"), [(["FairShuffle.exe"], [True]), (["FairShuffle.exe", "--background"], [])]
)
def test_only_a_start_by_the_user_checks_for_an_update_at_once(
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
    opening_checks: list[bool],
    argv: list[str],
    checks: list[bool],
) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    monkeypatch.setattr(app, "TrayIcon", tray_that_quits_once_running)
    monkeypatch.setattr("sys.argv", argv)

    assert app.run() == 0
    assert opening_checks == checks


def test_run_explains_and_exits_with_code_one_without_a_notification_area(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    messages: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "critical", staticmethod(lambda _parent, _title, text: messages.append(text))
    )

    assert app.run() == 1
    assert messages == ["FairShuffle needs the Windows notification area, which is not available."]


def test_run_steps_aside_when_fairshuffle_is_already_running(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, instance_key: str
) -> None:
    first_copy = app.SingleInstance(key=instance_key)
    assert first_copy.acquire()

    def no_second_icon(**_: object) -> TrayIcon:
        raise AssertionError("a second launch must not create a tray icon")

    monkeypatch.setattr(app, "TrayIcon", no_second_icon)
    try:
        assert app.run() == 0
    finally:
        first_copy.release()


def test_a_later_launch_makes_the_running_copy_point_at_its_icon(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, instance_key: str
) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    titles: list[str] = []

    def tray_that_records_messages(quit_app: Callable[[], None], **_: object) -> TrayIcon:
        tray = TrayIcon(quit_app=quit_app)  # no account: its notices would race this one

        def record_then_quit(title: str, *_: object) -> None:
            titles.append(title)
            tray.quit_action.trigger()

        monkeypatch.setattr(tray, "showMessage", record_then_quit)
        # Launches FairShuffle again once the first copy's event loop is running.
        QTimer.singleShot(0, lambda: app.SingleInstance(key=instance_key).acquire())
        return tray

    monkeypatch.setattr(app, "TrayIcon", tray_that_records_messages)

    assert app.run() == 0
    assert titles == ["FairShuffle is already running"]


def test_run_logs_the_start_and_the_quit(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    monkeypatch.setattr(app, "TrayIcon", tray_that_quits_once_running)

    assert app.run() == 0

    text = read_log()
    assert f"INFO fairshuffle.app: FairShuffle {__version__} starting" in text
    assert "INFO fairshuffle.app: FairShuffle quit with exit code 0" in text


def test_qt_messages_reach_the_log_with_the_home_folder_masked(qapp: QApplication) -> None:
    app.start_logging()

    qWarning(f"QLockFile: could not open {Path.home() / 'Temp' / 'x.lock'}")

    text = read_log()
    assert "WARNING fairshuffle.qt: QLockFile: could not open " in text
    assert str(Path.home()) not in text
    assert HOME_MASK in text


@pytest.mark.parametrize(
    ("mode", "level"),
    [
        (QtMsgType.QtDebugMsg, logging.DEBUG),
        (QtMsgType.QtInfoMsg, logging.INFO),
        (QtMsgType.QtWarningMsg, logging.WARNING),
        (QtMsgType.QtCriticalMsg, logging.ERROR),
        (QtMsgType.QtFatalMsg, logging.CRITICAL),
    ],
)
def test_qt_message_levels_map_to_logging_levels(
    mode: QtMsgType, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="fairshuffle.qt"):
        app._log_qt_message(mode, QMessageLogContext(), "100% done")

    assert [(r.name, r.levelno, r.getMessage()) for r in caplog.records] == [
        ("fairshuffle.qt", level, "100% done")
    ]


def test_a_logging_problem_never_stops_the_app(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def logs_folder_locked(**_: object) -> None:
        raise PermissionError(13, "Permission denied", "C:/Users/fake-user/AppData/Local")

    monkeypatch.setattr(app, "setup_logging", logs_folder_locked)

    app.start_logging()

    assert caplog.messages == ["Logging to a file is off: Permission denied"]


@pytest.mark.parametrize(
    ("argv", "quiet"),
    [
        (["FairShuffle.exe"], False),  # Start menu, desktop icon, the installer's last page
        (["FairShuffle.exe", "--background"], True),  # Windows sign-in (the Run entry)
        (["--background"], False),  # only arguments count, not the program name
    ],
)
def test_only_the_sign_in_start_is_quiet(argv: list[str], quiet: bool) -> None:
    assert app.started_quietly(argv) is quiet
