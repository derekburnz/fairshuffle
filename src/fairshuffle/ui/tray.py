"""FairShuffle's icon in the notification area and its menu."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QAction, QCursor, QGuiApplication
from PySide6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon

from fairshuffle.shuffle.runner import Result
from fairshuffle.storage.startup import StartWithWindows
from fairshuffle.ui.about import build_about_box
from fairshuffle.ui.account import AccountController, AccountState, AccountStatus
from fairshuffle.ui.icons import taskbar_is_light, tray_icon
from fairshuffle.ui.now_playing import NowPlayingController
from fairshuffle.ui.picker import UNTITLED, PlaylistPicker, quoted
from fairshuffle.ui.play import PlayController
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.settings_window import SettingsWindow
from fairshuffle.ui.setup_window import SetupWindow
from fairshuffle.ui.shuffle import Action, Finished, ShuffleController
from fairshuffle.ui.theme import ThemeController
from fairshuffle.ui.true_shuffle import ToggleState, ToggleStatus, TrueShuffleController
from fairshuffle.ui.updates import UpdateController, UpdateWindow
from fairshuffle.update.release import Release

TOOLTIP = "FairShuffle"
THEME_CHECK_MS = 2000  # how often the icon checks the taskbar colour (#44)
# The completion notice. Spotify's own shuffle, or a sort other than Custom order, would hide the
# new order, so the tip says how to play it as written.
PLAY_TIP = (
    "Play it from track 1 with Spotify's shuffle off. If the old order shows, sort the playlist "
    "by Custom order."
)
UPDATE_TIP = "Click here, or pick Check for updates in the menu, to install it."
UNDONE = "The order from before the shuffle is back."
TRUE_SHUFFLE = "&True Shuffle"
TRUE_SHUFFLE_TIP = (
    "Play your playlists in Spotify in a fair random order, without changing them. "
    "Untick to go back to normal."
)
TRUE_SHUFFLE_BUSY = {
    ToggleState.STARTING: "True Shuffle (starting\u2026)",
    ToggleState.STOPPING: "True Shuffle (turning off\u2026)",
}
NOT_FINISHED = (
    "It may have changed. Open FairShuffle and press Undo to put back the order from before."
)

# For each account state: the greyed-out line at the top of the menu, then the account action's
# label and what it does (None hides the action).
_STATUS_LINES = {
    AccountState.CHECKING: "Checking your Spotify sign-in\u2026",
    AccountState.SIGNED_OUT: "Not signed in to Spotify",
    AccountState.SIGNING_IN: "Waiting for you to sign in in your browser\u2026",
    AccountState.SIGNED_IN: "Signed in to Spotify",
    AccountState.SIGN_IN_AGAIN: "Your Spotify sign-in has expired",
    AccountState.SETUP_NEEDED: "Not connected to a Spotify app yet",
    AccountState.UNAVAILABLE: "Couldn't check your Spotify sign-in",
}
_ACTION_LABELS = {
    AccountState.CHECKING: None,
    AccountState.SIGNED_OUT: "&Sign in to Spotify",
    AccountState.SIGNING_IN: "&Cancel sign-in",
    AccountState.SIGNED_IN: "Sign &out",
    AccountState.SIGN_IN_AGAIN: "&Sign in again",
    AccountState.SETUP_NEEDED: "&Set up FairShuffle",
    AccountState.UNAVAILABLE: "&Try again",
}


def _menu_text(text: str) -> str:
    """Show text as it is in a menu: Qt would read a single & as a keyboard shortcut marker."""
    return text.replace("&", "&&")


class TrayIcon(QSystemTrayIcon):
    """The icon in the hidden icons flyout behind the ^ arrow on the Windows 11 taskbar.

    Right-click opens the menu. A left-click opens the playlist picker while signed in (D11) and
    the menu otherwise, and Enter does the same when the icon has keyboard focus (Win+B moves the
    focus to the notification area). Inside the menu the arrow keys move and the underlined
    letters pick an item.
    """

    def __init__(
        self,
        quit_app: Callable[[], None],
        account: AccountController | None = None,
        playlists: PlaylistController | None = None,
        shuffles: ShuffleController | None = None,
        true_shuffle: TrueShuffleController | None = None,
        parent: QObject | None = None,
        taskbar_light: Callable[[], bool] = taskbar_is_light,
        startup: StartWithWindows | None = None,
        offer_setup: bool = True,
        updates: UpdateController | None = None,
        now_playing: NowPlayingController | None = None,
        theme: ThemeController | None = None,
        play: PlayController | None = None,
    ) -> None:
        super().__init__(parent)
        self._startup = startup
        self._settings_window: SettingsWindow | None = None
        self._setup_window: SetupWindow | None = None
        # The setup window opens by itself the first time FairShuffle finds no Client ID (#50).
        self._offer_setup = offer_setup
        # Set when the user started FairShuffle: the picker opens once signed in (V1-9).
        self._open_picker_on_sign_in = False
        # The glyph follows the taskbar: white on a dark one, near-black on a light one (#44).
        # Windows sends no signal Qt hears for the taskbar alone, so a cheap registry read every
        # two seconds catches a change, and Qt's colour scheme signal catches most at once.
        self._taskbar_light = taskbar_light
        self.light_taskbar: bool | None = None
        self.match_taskbar()
        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(THEME_CHECK_MS)
        self._theme_timer.timeout.connect(self.match_taskbar)
        self._theme_timer.start()
        hints = QGuiApplication.styleHints()
        if hints is not None:
            hints.colorSchemeChanged.connect(self.match_taskbar)
        self._quit_app = quit_app
        self._account = account
        self._playlists = playlists
        self._shuffles = shuffles
        self._true_shuffle = true_shuffle
        self._now_playing = now_playing
        self._theme = theme
        self._play = play
        self._about_box: QMessageBox | None = None
        self._updates = updates
        self._update_window: UpdateWindow | None = None
        self._update_toast_showing = False  # the last notification was "update available"
        self._picker: PlaylistPicker | None = None
        self.setToolTip(TOOLTIP)

        # A QSystemTrayIcon is not a widget, so the menu has no Qt parent. This attribute keeps
        # it alive for as long as the icon exists.
        self.menu = QMenu()
        self.status_action = QAction(self.menu)
        self.status_action.setEnabled(False)  # a label, not something to click
        self.account_action = QAction(self.menu)
        self.account_action.triggered.connect(self._on_account_action)
        # Shown only while the saved sign-in predates the player and lacks its scopes (P6-02).
        self.playback_action = QAction("Allow &playback control", self.menu)
        self.playback_action.triggered.connect(self._on_playback_action)
        self.playback_action.setVisible(False)
        # No trailing ellipsis on menu items: Derek chose plain labels on 2026-12-20 (V1-1).
        self.picker_action = QAction("Shuffle a &playlist", self.menu)
        self.picker_action.triggered.connect(self.show_picker)
        self.picker_action.setVisible(False)
        # A tick box: on, the playlist playing in Spotify carries on in a fair random order (M6).
        self.true_shuffle_action = QAction(TRUE_SHUFFLE, self.menu)
        self.true_shuffle_action.setCheckable(True)
        self.true_shuffle_action.setToolTip(TRUE_SHUFFLE_TIP)
        self.true_shuffle_action.triggered.connect(self._on_true_shuffle_action)
        self.true_shuffle_action.setVisible(False)
        if account is not None:
            self.menu.addAction(self.status_action)
            self.menu.addAction(self.account_action)
            self.menu.addAction(self.playback_action)
            self.menu.addSeparator()
            if true_shuffle is not None:
                self.menu.addAction(self.true_shuffle_action)
                true_shuffle.status_changed.connect(self.show_true_shuffle_status)
            if playlists is not None and shuffles is not None:
                self.menu.addAction(self.picker_action)
                shuffles.finished.connect(self.show_finished)
            if true_shuffle is not None or (playlists is not None and shuffles is not None):
                self.menu.addSeparator()
            account.status_changed.connect(self.show_account_status)
            self.show_account_status(account.status)
        # Settings holds the keep-order choice, so it is there whenever shuffling is (#45).
        self.settings_action = QAction("S&ettings", self.menu)
        self.settings_action.triggered.connect(self.show_settings)
        if shuffles is not None:
            self.menu.addAction(self.settings_action)
        # Asks GitHub for a newer FairShuffle and can install it (V1-4).
        self.updates_action = QAction("Check for &updates", self.menu)
        self.updates_action.triggered.connect(self.show_updates)
        if updates is not None:
            self.menu.addAction(self.updates_action)
            updates.update_found.connect(self.show_update_found)
            self.messageClicked.connect(self._on_message_clicked)
        self.about_action = QAction("&About FairShuffle", self.menu)
        self.about_action.triggered.connect(self.show_about)
        self.quit_action = QAction("&Quit", self.menu)
        self.quit_action.triggered.connect(self.quit)
        self.menu.addAction(self.about_action)
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)
        self.setContextMenu(self.menu)

        self.activated.connect(self._on_activated)

    @property
    def about_box(self) -> QMessageBox | None:
        """The About box while it is open, otherwise None."""
        return self._about_box

    def show_about(self) -> None:
        if self._about_box is not None:
            # Already open: bring it forward instead of stacking a second copy.
            self._about_box.raise_()
            self._about_box.activateWindow()
            return
        self._about_box = build_about_box()
        self._about_box.finished.connect(self._forget_about_box)
        self._about_box.open()

    @property
    def settings_window(self) -> SettingsWindow | None:
        """The Settings window once it has been opened, otherwise None."""
        return self._settings_window

    def show_settings(self) -> None:
        """Open the Settings window, or bring it forward if it is open already."""
        if self._shuffles is None:  # pragma: no cover
            return  # the item is only in the menu with a ShuffleController
        if self._settings_window is None:
            startup = self._startup if self._startup is not None else StartWithWindows()
            change_app = self.show_setup if self._account is not None else None
            self._settings_window = SettingsWindow(
                self._shuffles, startup, change_app, updates=self._updates, theme=self._theme
            )
        self._settings_window.open()

    @property
    def update_window(self) -> UpdateWindow | None:
        """The updates window once it has been opened, otherwise None."""
        return self._update_window

    def show_updates(self) -> None:
        """Open the updates window and check GitHub, or bring the window forward."""
        if self._updates is None:  # pragma: no cover
            return  # the item is only in the menu with an UpdateController
        if self._update_window is None:
            self._update_window = UpdateWindow(self._updates)
        self._update_window.open()

    def show_update_found(self, latest: Release) -> None:
        """A quiet check found a newer FairShuffle: say so once; a click opens the window. With
        the picker on screen its banner already says it (V1-15)."""
        if self._picker is not None and self._picker.isVisible():
            return
        self._notify(
            f"FairShuffle {latest.version} is available",
            UPDATE_TIP,
            QSystemTrayIcon.MessageIcon.Information,
            15000,
        )
        self._update_toast_showing = True

    def _notify(self, title: str, text: str, icon: QSystemTrayIcon.MessageIcon, msecs: int) -> None:
        """Every notification goes through here, so a click knows which one it was."""
        self._update_toast_showing = False
        self.showMessage(title, text, icon, msecs)

    def _on_message_clicked(self) -> None:
        if self._update_toast_showing:
            self._update_toast_showing = False
            self.show_updates()

    @property
    def picker(self) -> PlaylistPicker | None:
        """The playlist picker once it has been opened, otherwise None."""
        return self._picker

    def show_picker(self) -> None:
        """Open the playlist picker, or bring it forward if it is open already."""
        account, playlists, shuffles = self._account, self._playlists, self._shuffles
        if account is None or playlists is None or shuffles is None:  # pragma: no cover
            return  # the item is only in the menu with all three
        if self._picker is None:
            self._picker = PlaylistPicker(
                account,
                playlists,
                shuffles,
                true_shuffle=self._true_shuffle,
                now_playing=self._now_playing,
                play=self._play,
                check_for_updates=self.show_updates if self._updates is not None else None,
                updates=self._updates,
                theme=self._theme,
            )
        self._picker.open()

    def show_finished(self, finished: Finished) -> None:
        """The completion notice: a toast once a shuffle or an Undo has changed the playlist, or
        when one stopped after it may have. The picker says the rest and asks when there is a
        choice, but it can be hidden (signed out mid-run, say), and Undo must not go unnoticed.
        """
        outcome = finished.outcome
        if not outcome.changed:
            return
        name = quoted(finished.playlist.name or UNTITLED)
        what = "shuffle" if finished.action is Action.SHUFFLE else "Undo"
        if outcome.result is not Result.DONE:
            title, text = f"The {what} of {name} didn't finish", NOT_FINISHED
            self._notify(title, text, QSystemTrayIcon.MessageIcon.Warning, 10000)
            return
        if finished.action is Action.SHUFFLE:
            title, text = f"Shuffled {name}", PLAY_TIP
        else:
            title, text = f"Put back {name}", UNDONE
        if outcome.message:  # e.g. local files a fast Undo couldn't put back
            text = f"{text} {outcome.message}"
        self._notify(title, text, QSystemTrayIcon.MessageIcon.Information, 10000)

    def show_account_status(self, status: AccountStatus) -> None:
        """Bring the account lines of the menu up to date, and pass on any message once."""
        signed_in = status.state is AccountState.SIGNED_IN
        self.playback_action.setVisible(signed_in and not status.playback)
        self.picker_action.setVisible(
            signed_in and self._playlists is not None and self._shuffles is not None
        )
        self.true_shuffle_action.setVisible(signed_in and self._true_shuffle is not None)
        if not signed_in and self._picker is not None:
            self._picker.hide()
        line = _STATUS_LINES[status.state]
        if status.state is AccountState.SIGNED_IN and status.name:
            line = f"Signed in as {status.name}"
        self.status_action.setText(_menu_text(line))
        label = _ACTION_LABELS[status.state]
        self.account_action.setVisible(label is not None)
        self.account_action.setText(label or "")
        self.setToolTip(f"{TOOLTIP}\n{line}")
        if status.state is AccountState.SIGNED_IN and self._open_picker_on_sign_in:
            self._open_picker_on_sign_in = False
            self.show_picker()
        if status.state is AccountState.SETUP_NEEDED and self._offer_setup:
            self._offer_setup = False  # once per start; the menu item opens it after that
            self.show_setup()
        elif status.message:
            self._notify(TOOLTIP, status.message, QSystemTrayIcon.MessageIcon.Information, 5000)

    @property
    def setup_window(self) -> SetupWindow | None:
        """The setup window once it has been opened, otherwise None."""
        return self._setup_window

    def show_setup(self) -> None:
        """Open the window that connects FairShuffle to the user's Spotify app (#50)."""
        if self._setup_window is None:
            self._setup_window = SetupWindow()
            self._setup_window.saved.connect(self._on_setup_saved)
        self._setup_window.open()

    def _on_setup_saved(self) -> None:
        if self._account is not None:  # pragma: no branch  # setup only shows with an account
            # A new app means a new sign-in, even if signed in before or one is waiting already.
            self._account.restart_sign_in()

    def show_true_shuffle_status(self, status: ToggleStatus) -> None:
        """Keep the tick box in step with the toggle, and pass on any message once."""
        state = status.state
        self.true_shuffle_action.setChecked(state in (ToggleState.STARTING, ToggleState.ON))
        busy = state in (ToggleState.STARTING, ToggleState.STOPPING)
        self.true_shuffle_action.setEnabled(not busy)
        self.true_shuffle_action.setText(TRUE_SHUFFLE_BUSY.get(state, TRUE_SHUFFLE))
        if status.message:
            icon = (
                QSystemTrayIcon.MessageIcon.Warning
                if status.warning
                else QSystemTrayIcon.MessageIcon.Information
            )
            self._notify(status.title or "True Shuffle", status.message, icon, 8000)

    def open_picker_when_signed_in(self) -> None:
        """Open the picker now if signed in, or as soon as the sign-in is ready (V1-9). Used when
        the user starts FairShuffle; a first run shows the setup window first, as before."""
        self._open_picker_on_sign_in = True
        if self._account is not None and self._account.status.state is AccountState.SIGNED_IN:
            self._open_picker_on_sign_in = False
            self.show_picker()

    def show_on_launch(self) -> None:
        """Answer the user starting FairShuffle again while it runs: bring the picker forward,
        or the setup window, or say where the icon is when neither can show yet (V1-9)."""
        state = self._account.status.state if self._account is not None else None
        if state is AccountState.SIGNED_IN and self._playlists is not None:
            self.show_picker()
        elif state is AccountState.SETUP_NEEDED:
            self.show_setup()
        else:
            self.show_already_running()

    def show_already_running(self) -> None:
        """Answer a second launch by pointing at this icon instead of adding another one."""
        self._notify(
            "FairShuffle is already running",
            "It lives here in the notification area. Right-click the icon for the menu.",
            QSystemTrayIcon.MessageIcon.Information,
            5000,
        )

    def quit(self) -> None:
        """Take the icon out of the notification area, then end the app with exit code 0."""
        self.hide()
        self._quit_app()

    def _on_true_shuffle_action(self, checked: bool) -> None:
        if self._true_shuffle is not None:  # pragma: no branch  # only in the menu with one
            self._true_shuffle.toggle(checked)

    def match_taskbar(self) -> None:
        """Swap to the glyph that shows up on the taskbar's current colour, if it changed."""
        light = self._taskbar_light()
        if light != self.light_taskbar:
            self.light_taskbar = light
            self.setIcon(tray_icon(light))

    def _on_account_action(self) -> None:
        account = self._account
        if account is None:  # pragma: no cover  # the action is only in the menu with an account
            return
        state = account.status.state
        if state is AccountState.SIGNING_IN:
            account.cancel_sign_in()
        elif state is AccountState.SIGNED_IN:
            account.sign_out()
        elif state is AccountState.UNAVAILABLE:
            account.start()
        elif state is AccountState.SETUP_NEEDED:
            self.show_setup()
        else:
            account.sign_in()

    def _on_playback_action(self) -> None:
        if self._account is not None:  # pragma: no branch  # only in the menu with an account
            self._account.sign_in()

    def _forget_about_box(self) -> None:
        self._about_box = None

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        # Right-click (Context) already shows the menu through setContextMenu.
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.picker_action.isVisible():
                self.show_picker()
                return
            icon_area = self.geometry()
            self.menu.popup(icon_area.center() if icon_area.isValid() else QCursor.pos())
