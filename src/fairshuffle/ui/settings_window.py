"""The Settings window, opened from the tray menu (#45).

Each choice has a line under it saying what it does:

- Theme (V1-18): the same as Windows (the default), light or dark.
- Start FairShuffle when I sign in to Windows (#173). Off by default. Only the built
  FairShuffle.exe can start with Windows, so from source the box is greyed out and says why.
- Keep date added when shuffling (slower): the picker's own box (P4-4), kept in step with it.
- Check for updates automatically (V1-4, V1-15): when FairShuffle opens and once a day. On by
  default; the tray menu's Check for updates works either way.

Changes apply at once, as in Windows' own Settings, so there is no OK or Apply: Close (or Esc)
only hides the window. The start with Windows box is read from the registry each time the
window opens, so it matches a change made on Windows' Startup apps page.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fairshuffle.storage.settings import Theme
from fairshuffle.storage.startup import StartWithWindows
from fairshuffle.ui.a11y import announce
from fairshuffle.ui.shuffle import ShuffleController
from fairshuffle.ui.theme import ThemeController
from fairshuffle.ui.updates import AUTO_NOTE, UpdateController

TITLE = "FairShuffle Settings"
START_WITH_WINDOWS = "&Start FairShuffle when I sign in to Windows"
START_NOTE = "FairShuffle waits in the tray, ready to shuffle. Off by default."
START_NOT_AVAILABLE = "Only the installed FairShuffle.exe can start with Windows."
START_FAILED = "Windows didn't allow the change. Try again, or use Settings > Apps > Startup."
AUTO_UPDATES = "Check for &updates automatically"
KEEP_DATE_ADDED = "&Keep date added when shuffling (slower)"
THEME_NAMES = {Theme.SYSTEM: "Same as Windows", Theme.LIGHT: "Light", Theme.DARK: "Dark"}
THEME_NOTE = "How FairShuffle's windows look. The tray icon always matches the taskbar."
CHANGE_APP_NOTE = "Use the Client ID of another Spotify developer app. You then sign in again."
KEEP_NOTE = (
    "Moves the songs one at a time, so each keeps its date added and local files stay. "
    "Unticked, FairShuffle rewrites the list in a few seconds."
)


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setContentsMargins(24, 0, 0, 0)  # under the box's text, not its tick
    font = label.font()
    font.setPointSizeF(font.pointSizeF() * 0.9)
    label.setFont(font)
    return label


class SettingsWindow(QWidget):
    """A small window of choices that take effect at once."""

    def __init__(
        self,
        shuffles: ShuffleController,
        startup: StartWithWindows,
        change_app: Callable[[], None] | None = None,
        updates: UpdateController | None = None,
        theme: ThemeController | None = None,
    ) -> None:
        super().__init__(None, Qt.WindowType.Dialog)
        self._shuffles = shuffles
        self._startup = startup
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(400)

        self.start_box = QCheckBox(START_WITH_WINDOWS)
        self.start_box.toggled.connect(self._on_start_toggled)
        self.start_note = _note(START_NOTE)
        self.start_box.setAccessibleDescription(START_NOTE)

        self.keep_box = QCheckBox(KEEP_DATE_ADDED)
        self.keep_box.setChecked(shuffles.keep_date_added)
        self.keep_box.setAccessibleDescription(KEEP_NOTE)
        self.keep_box.toggled.connect(shuffles.set_keep_date_added)
        shuffles.keep_date_added_changed.connect(self.keep_box.setChecked)
        keep_note = _note(KEEP_NOTE)

        self.updates_box = QCheckBox(AUTO_UPDATES)
        self.updates_box.setAccessibleDescription(AUTO_NOTE)
        updates_note = _note(AUTO_NOTE)
        if updates is not None:
            self.updates_box.setChecked(updates.auto_check_on)
            self.updates_box.toggled.connect(updates.set_auto_check)
            updates.auto_check_changed.connect(self.updates_box.setChecked)
        self.updates_box.setVisible(updates is not None)
        updates_note.setVisible(updates is not None)

        self.theme_list = QComboBox()
        for choice, name in THEME_NAMES.items():
            self.theme_list.addItem(name, choice.value)
        theme_label = QLabel("&Theme")
        theme_label.setBuddy(self.theme_list)
        self.theme_list.setAccessibleName("Theme")
        self.theme_list.setAccessibleDescription(THEME_NOTE)
        theme_note = _note(THEME_NOTE)
        theme_note.setContentsMargins(0, 0, 0, 0)  # there is no tick to line up with
        theme_row = QHBoxLayout()
        theme_row.addWidget(theme_label)
        theme_row.addWidget(self.theme_list)
        theme_row.addStretch()
        if theme is not None:
            self._show_theme(theme.theme)
            # activated is only the user's own pick, so showing a change never makes another.
            self.theme_list.activated.connect(
                lambda _index: theme.choose(Theme(self.theme_list.currentData()))
            )
            theme.changed.connect(self._show_theme)
        for widget in (theme_label, self.theme_list, theme_note):
            widget.setVisible(theme is not None)

        # Opens the setup window to point FairShuffle at another Spotify app (#50).
        self.change_app_button = QPushButton("Change Spotify &app")
        self.change_app_button.setAccessibleDescription(CHANGE_APP_NOTE)
        if change_app is not None:
            self.change_app_button.clicked.connect(change_app)
        self.change_app_button.setVisible(change_app is not None)
        change_note = _note(CHANGE_APP_NOTE)
        change_note.setVisible(change_app is not None)

        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.hide)
        self.close_button.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(6)
        layout.addLayout(theme_row)
        layout.addWidget(theme_note)
        if theme is not None:
            layout.addSpacing(10)
        layout.addWidget(self.start_box)
        layout.addWidget(self.start_note)
        layout.addSpacing(10)
        layout.addWidget(self.keep_box)
        layout.addWidget(keep_note)
        layout.addSpacing(10)
        layout.addWidget(self.updates_box)
        layout.addWidget(updates_note)
        layout.addSpacing(10)
        layout.addWidget(self.change_app_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(change_note)
        layout.addSpacing(14)
        layout.addLayout(buttons)

    def open(self) -> None:
        """Show the window in front, with the boxes as they are now."""
        self._show_start_state()
        self.show()
        self.raise_()
        self.activateWindow()
        controls = (self.theme_list, self.start_box, self.keep_box)
        next(box for box in controls if box.isVisible() and box.isEnabled()).setFocus()

    def _show_theme(self, theme: Theme) -> None:
        self.theme_list.setCurrentIndex(self.theme_list.findData(theme.value))

    def _show_start_state(self, note: str | None = None) -> None:
        available = self._startup.available
        self.start_box.blockSignals(True)  # showing the state, not changing it
        self.start_box.setChecked(self._startup.is_on())
        self.start_box.blockSignals(False)
        self.start_box.setEnabled(available)
        text = note or (START_NOTE if available else START_NOT_AVAILABLE)
        self.start_note.setText(text)
        self.start_box.setAccessibleDescription(text)

    def _on_start_toggled(self, on: bool) -> None:
        changed = self._startup.set_on(on)
        self._show_start_state(None if changed else START_FAILED)
        if not changed:
            announce(self.start_note, START_FAILED)  # the box flipped back; say why (#47)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802  # Qt's name
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
