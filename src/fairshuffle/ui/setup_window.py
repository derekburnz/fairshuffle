"""The first-run setup window: connect FairShuffle to the user's own Spotify app (#50, D17 A).

Spotify only answers apps it knows, and an app in development mode takes at most five users, so
every FairShuffle user registers their own free app once and pastes its Client ID here. The
window says what to do in three steps, shows the Redirect URI to copy into the dashboard and
saves the Client ID in settings.json. It opens by itself at the first start and from the tray
menu ("Set up FairShuffle...") or the Settings window ("Change Spotify app...") later.

A Client ID is not a secret (sign-in uses PKCE, so there is no client secret anywhere), but it
is tied to the user's Spotify account: it is never logged, and mask_secret() is told about it
as soon as it is saved. The links the window opens are fixed https addresses.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from fairshuffle import config
from fairshuffle.storage import settings
from fairshuffle.storage.logging_setup import mask_secret
from fairshuffle.ui.a11y import announce

TITLE = "Set up FairShuffle"
DASHBOARD_URL = "https://developer.spotify.com/dashboard"
GUIDE_URL = "https://github.com/derekburnz/fairshuffle/blob/main/docs/spotify-setup.md"
INTRO = (
    "FairShuffle works through your own free Spotify developer app. Setting it up takes about "
    "five minutes, once. The account that owns the app needs Spotify Premium."
)
STEP_1 = (
    "1. Open the Spotify Developer Dashboard, sign in and click Create app. Use any name "
    'without the word "Spotify", tick Web API, and add this Redirect URI exactly:'
)
STEP_2 = "2. Save the app, then copy the Client ID from its Basic Information page."
STEP_3 = "3. Paste the Client ID here and press Save. FairShuffle then asks you to sign in."
NO_SECRET = "FairShuffle never needs the client secret. Leave it hidden."  # noqa: S105  # advice
INVALID = "That doesn't look like a Client ID: 32 letters and digits, no spaces."
SAVE_FAILED = "Couldn't save the Client ID. Check that FairShuffle can write to your AppData."
COPIED = "Copied."
SET_ELSEWHERE = (
    "A SPOTIFY_CLIENT_ID in your environment or in a .env file is used instead of the Client "
    "ID saved here. Remove it there to use this one."
)


class SetupWindow(QWidget):
    """Asks for the Client ID of the user's Spotify app and saves it."""

    saved = Signal()  # a new Client ID is saved; the tray then starts the sign-in

    def __init__(
        self,
        open_url: Callable[[QUrl], bool] = QDesktopServices.openUrl,
        redirect_uri: str | None = None,
        set_elsewhere: Callable[[], bool] = config.client_id_set_elsewhere,
    ) -> None:
        super().__init__(None, Qt.WindowType.Dialog)
        self._open_url = open_url
        self._set_elsewhere = set_elsewhere
        self._usual_note = NO_SECRET
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(460)

        intro = _label(INTRO)
        step_1 = _label(STEP_1)
        self.dashboard_button = QPushButton("Open the Spotify &Developer Dashboard")
        self.dashboard_button.clicked.connect(lambda: self._open_url(QUrl(DASHBOARD_URL)))
        self.redirect = QLineEdit(redirect_uri or config.redirect_uri())
        self.redirect.setReadOnly(True)
        self.redirect.setAccessibleName("Redirect URI to add in the dashboard")
        self.copy_button = QPushButton("C&opy")
        self.copy_button.setAccessibleName("Copy the Redirect URI")
        self.copy_button.clicked.connect(self._copy_redirect)
        redirect_row = QHBoxLayout()
        redirect_row.addWidget(self.redirect, stretch=1)
        redirect_row.addWidget(self.copy_button)
        step_2 = _label(STEP_2)
        step_3 = _label(STEP_3)

        self.client_id = QLineEdit()
        self.client_id.setPlaceholderText("Client ID")
        self.client_id.setAccessibleName("Client ID of your Spotify app")
        self.client_id.setMaxLength(64)
        self.client_id.textChanged.connect(self._on_text_changed)
        self.client_id.returnPressed.connect(self.save)
        self.note = _label(NO_SECRET)

        self.guide_button = QPushButton("Step-by-step &guide")
        self.guide_button.clicked.connect(lambda: self._open_url(QUrl(GUIDE_URL)))
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.hide)
        self.save_button = QPushButton("&Save")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.save)
        buttons = QHBoxLayout()
        buttons.addWidget(self.guide_button)
        buttons.addStretch()
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(intro)
        layout.addSpacing(4)
        layout.addWidget(step_1)
        layout.addWidget(self.dashboard_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addLayout(redirect_row)
        layout.addWidget(step_2)
        layout.addWidget(step_3)
        layout.addWidget(self.client_id)
        layout.addWidget(self.note)
        layout.addSpacing(8)
        layout.addLayout(buttons)
        self._on_text_changed("")

    def open(self) -> None:
        """Show the window in front with the Client ID box empty and focused."""
        self.client_id.clear()
        # A developer's .env (or one next to the exe) wins over settings.json; say so here,
        # or saving would seem to work while sign-in kept using the other Client ID.
        self._usual_note = SET_ELSEWHERE if self._set_elsewhere() else NO_SECRET
        self.note.setText(self._usual_note)
        self.show()
        self.raise_()
        self.activateWindow()
        self.client_id.setFocus()

    def save(self) -> None:
        text = self.client_id.text().strip()
        if not settings.valid_client_id(text):
            self._say(INVALID)
            return
        if not settings.save(settings.changed(client_id=text)):
            self._say(SAVE_FAILED)
            return
        mask_secret(text)
        self.client_id.clear()
        self.hide()
        self.saved.emit()

    def _on_text_changed(self, text: str) -> None:
        self.save_button.setEnabled(bool(text.strip()))
        if self.note.text() == INVALID:
            self.note.setText(self._usual_note)

    def _copy_redirect(self) -> None:
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:  # pragma: no branch  # there is one whenever Qt runs
            clipboard.setText(self.redirect.text())
        announce(self.copy_button, COPIED)

    def _say(self, text: str) -> None:
        self.note.setText(text)
        announce(self.note, text)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802  # Qt's name
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)


def _label(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label
