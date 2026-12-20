"""The tray icon: tooltip, menu, About, Quit and opening the menu without a right-click."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon
from pytestqt.qtbot import QtBot

from fairshuffle.ui.tray import TOOLTIP, TrayIcon
from fairshuffle.ui.updates import Stage, UpdateController
from fairshuffle.update.release import CheckResult, Release


class QuitRecorder:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> None:
        self.calls += 1


@pytest.fixture
def quit_app() -> QuitRecorder:
    return QuitRecorder()


@pytest.fixture
def tray(qapp: QApplication, quit_app: QuitRecorder) -> Iterator[TrayIcon]:
    icon = TrayIcon(quit_app=quit_app)
    yield icon
    icon.hide()
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QMessageBox):
            widget.close()


def test_the_icon_follows_the_taskbar_colour(qapp: QApplication, quit_app: QuitRecorder) -> None:
    light = [False]
    icon = TrayIcon(quit_app=quit_app, taskbar_light=lambda: light[0])
    dark_key = icon.icon().cacheKey()
    assert icon.light_taskbar is False

    light[0] = True
    icon.match_taskbar()
    light_key = icon.icon().cacheKey()
    icon.match_taskbar()  # no change: the icon is not redrawn

    assert icon.light_taskbar is True
    assert light_key != dark_key
    assert icon.icon().cacheKey() == light_key
    icon.hide()


def test_tooltip_reads_fairshuffle(tray: TrayIcon) -> None:
    assert tray.toolTip() == TOOLTIP == "FairShuffle"
    assert not tray.icon().isNull()


def test_menu_has_about_then_quit_with_keyboard_shortcuts(tray: TrayIcon) -> None:
    labels = [action.text() for action in tray.menu.actions() if not action.isSeparator()]

    assert tray.contextMenu() is tray.menu
    # The & marks the underlined letter that picks the item from the keyboard.
    assert labels == ["&About FairShuffle", "&Quit"]


def test_quit_removes_the_icon_then_ends_the_app(tray: TrayIcon, quit_app: QuitRecorder) -> None:
    tray.show()
    assert tray.isVisible()

    tray.quit_action.trigger()

    assert not tray.isVisible()
    assert quit_app.calls == 1


def test_about_opens_one_box_at_a_time(tray: TrayIcon) -> None:
    tray.about_action.trigger()
    tray.about_action.trigger()

    boxes = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox)]
    visible = [box for box in boxes if box.isVisible()]
    assert len(visible) == 1
    assert visible[0].windowTitle() == "About FairShuffle"


def test_about_can_open_again_after_it_is_closed(tray: TrayIcon, qtbot: QtBot) -> None:
    tray.show_about()
    first = next(w for w in QApplication.topLevelWidgets() if isinstance(w, QMessageBox))
    first.accept()
    qtbot.waitUntil(lambda: tray.about_box is None)

    tray.show_about()

    assert tray.about_box is not None
    assert tray.about_box is not first
    assert tray.about_box.isVisible()


@pytest.mark.parametrize(
    ("reason", "opens_menu"),
    [
        (QSystemTrayIcon.ActivationReason.Trigger, True),
        (QSystemTrayIcon.ActivationReason.Context, False),
        (QSystemTrayIcon.ActivationReason.DoubleClick, False),
    ],
)
def test_left_click_or_enter_opens_the_menu(
    tray: TrayIcon,
    monkeypatch: pytest.MonkeyPatch,
    reason: QSystemTrayIcon.ActivationReason,
    opens_menu: bool,
) -> None:
    popups: list[QPoint] = []
    monkeypatch.setattr(tray.menu, "popup", lambda pos, *_: popups.append(pos))

    tray.activated.emit(reason)

    assert bool(popups) is opens_menu


def test_already_running_message_points_at_the_icon(
    tray: TrayIcon, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(tray, "showMessage", lambda title, text, *_: shown.append((title, text)))

    tray.show_already_running()

    assert shown == [
        (
            "FairShuffle is already running",
            "It lives here in the notification area. Right-click the icon for the menu.",
        )
    ]


def test_check_for_updates_sits_above_about_and_opens_one_window(
    qapp: QApplication, quit_app: QuitRecorder, qtbot: QtBot
) -> None:
    updates = UpdateController(quit_app, checker=lambda: CheckResult("1.0.1", None))
    icon = TrayIcon(quit_app=quit_app, updates=updates)
    labels = [action.text() for action in icon.menu.actions() if not action.isSeparator()]
    assert labels == ["Check for &updates", "&About FairShuffle", "&Quit"]

    icon.updates_action.trigger()
    window = icon.update_window
    assert window is not None and window.isVisible()
    qtbot.waitUntil(lambda: updates.status.stage is Stage.ANSWERED)
    icon.updates_action.trigger()
    assert icon.update_window is window  # brought forward, not a second copy
    qtbot.waitUntil(lambda: updates.status.stage is Stage.ANSWERED)
    window.hide()
    icon.hide()


def test_the_daily_notice_opens_the_window_when_clicked(
    qapp: QApplication, quit_app: QuitRecorder, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = Release("1.2.0", "https://github.com/x", "https://github.com/x.exe", 1, None, None)
    updates = UpdateController(quit_app, checker=lambda: CheckResult("1.0.1", new))
    icon = TrayIcon(quit_app=quit_app, updates=updates)
    shown: list[str] = []
    monkeypatch.setattr(icon, "showMessage", lambda title, *_: shown.append(title))

    updates.auto_check()
    qtbot.waitUntil(lambda: shown == ["FairShuffle 1.2.0 is available"])
    icon.messageClicked.emit()

    assert icon.update_window is not None and icon.update_window.isVisible()
    icon.update_window.hide()
    icon.hide()


def test_a_click_on_another_notice_doesnt_open_updates(
    qapp: QApplication, quit_app: QuitRecorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    updates = UpdateController(quit_app, checker=lambda: CheckResult("1.0.1", None))
    icon = TrayIcon(quit_app=quit_app, updates=updates)
    monkeypatch.setattr(icon, "showMessage", lambda *_: None)

    icon.show_already_running()
    icon.messageClicked.emit()

    assert icon.update_window is None
    icon.hide()
