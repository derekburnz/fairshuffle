"""The playlist picker window (D11 B): search, the playlists you can edit, Shuffle and Undo.

It opens from the tray at 440 by 520 (the D11 mockup's 380, widened in #48 so five buttons fit
with their full labels) and can't be made narrower than its buttons need. Closing
it only hides it, so it opens again where it was with the search and selection kept.

Keyboard: the search box has focus when the window opens; typing filters the list, Down moves
into the list, the arrow keys move between playlists and Esc hides the window. Every row tells a
screen reader its name and item count, and a name too long for the row ends in an ellipsis with
the full name in a tooltip.

When there is nothing to list, the list's space says why instead: no playlists you can edit yet,
a load that failed, or a search with no match. A list of hundreds or thousands of playlists
fills in one go, and while a search narrows it the line underneath says how many it shows.

Shuffle and Undo run through the ShuffleController. While one runs, the line underneath shows
its progress and the time left, a progress bar fills under it and Cancel appears. When a run
needs the user's say (fast mode would drop local files, P4-2, or a fast Undo would remove songs
added since) or may have left the playlist changed, a dialog asks; otherwise the line underneath
says how it went. The "Keep date added (slower)" box above the buttons picks keep-order mode and
is remembered (P4-4).

Each row ends in a Play button (V1-19) that plays the playlist in the Spotify app, starting
Spotify in the background when it isn't running; Enter in the list does the same for the selected
playlist. The line underneath says how it goes.

Opening the window also looks for a newer FairShuffle; when one is out, a banner at the top says
so until it is installed (V1-15).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

from PySide6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QSortFilterProxyModel,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QHelpEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPolygonF,
    QStandardItem,
    QStandardItemModel,
    Qt,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from fairshuffle import __version__
from fairshuffle.shuffle.runner import Mode, Result
from fairshuffle.spotify.models import Playlist
from fairshuffle.storage import settings
from fairshuffle.ui.a11y import announce
from fairshuffle.ui.account import AccountController, AccountState, AccountStatus
from fairshuffle.ui.covers import CoverLoader
from fairshuffle.ui.links import Opener, open_in_spotify
from fairshuffle.ui.now_playing import PANEL_WIDTH, NowPlayingController, NowPlayingPanel
from fairshuffle.ui.play import PlayController, PlayFinished
from fairshuffle.ui.playlists import PlaylistController, PlaylistsState, PlaylistsStatus
from fairshuffle.ui.shuffle import Action, Finished, Progress, ShuffleController
from fairshuffle.ui.spotify_logo import logo_pixmap
from fairshuffle.ui.switch import ToggleSwitch
from fairshuffle.ui.theme import ThemeController, refresh_style_sheets, showing_dark, theme_icon
from fairshuffle.ui.true_shuffle import ToggleState, ToggleStatus, TrueShuffleController
from fairshuffle.ui.updates import UpdateBanner, UpdateController

WINDOW_SIZE = QSize(440, 600)  # taller since V1-3: two-line rows with covers
ROW_HEIGHT = 56  # two lines of text beside a 40-pixel cover (V1-3)
COUNT_SCALE = 0.9  # the item count under the name, a little smaller
COUNT_OPACITY = 0.65  # and dimmer, as Windows 11 draws secondary text
UNTITLED = "Untitled playlist"
TRUE_SHUFFLE_TIP = (
    "Play the playlist you have on in Spotify in a fair random order, without changing it. "
    "Switch off to go back to normal. The same switch as True Shuffle in the tray menu."
)
TRUE_SHUFFLE_TEXT = {  # the word beside the switch, then the line under the title
    ToggleState.OFF: ("Off", "Spotify plays as normal."),
    ToggleState.STARTING: ("On", "Turning on\u2026"),
    ToggleState.ON: ("On", "Your playlists play in a fair random order."),
    ToggleState.STOPPING: ("Off", "Turning off\u2026"),
}
ACCENT_TEXT_SWITCH = 140  # an accent at least this light gets black text, a darker one white
SHUFFLE_TIP = (
    "Rewrite this playlist in a fair random order. Keep date added, in Settings, makes it "
    "slower but keeps each song's date added and any local files."
)
MIN_STEPS_FOR_ESTIMATE = 3  # steps done before the time left is shown
MIN_SECONDS_FOR_ESTIMATE = 2.0  # and seconds gone
OPEN_TIP = "Open this playlist in the Spotify app, ready to play from track 1."
UNDO_TIP = "Put back the order from before this playlist's last shuffle."
CANCEL_TIP = (
    "Stop the shuffle. Keep-order mode stops between moves; fast mode can only stop before it "
    "starts writing."
)
NOT_PUT_BACK = "FairShuffle can't add them back, and neither can Undo."
SIGNED_OUT = "Sign in to Spotify from the tray menu to see your playlists."
EMPTY = (
    "No playlists to shuffle yet. FairShuffle can only reorder playlists you own or collaborate "
    "on. Make one in Spotify, or join one as a collaborator, then press Refresh."
)
LOAD_FAILED = "Couldn't load your playlists. Press Refresh to try again."
KEPT_LIST = "The list shown is from before."
MAX_QUERY_SHOWN = 40  # a longer search is cut in the "no match" line so it still wraps
MAX_NAME_SHOWN = 60  # a longer playlist name is cut in the status line and dialogs

COUNT_ROLE = Qt.ItemDataRole.UserRole + 1  # the "148 items" text shown on the right of a row
ID_ROLE = Qt.ItemDataRole.UserRole + 2  # the playlist's Spotify ID
COVER_ROLE = Qt.ItemDataRole.UserRole + 3  # the temporary link to the playlist's cover, or None
COVER_SIZE = 40  # pixels: the cover drawn at the start of each row (V1-2, V1-3)
COVER_RADIUS = 4  # Spotify's design rules: round cover corners 4 pixels on small screens
LOGO_WIDTH = 70  # the smallest the Spotify logo may be drawn (spotify_logo.MIN_WIDTH)
LOGO_TIP = "Covers and playlists from Spotify. Click to open the selected playlist in Spotify."
CHECK_FOR_UPDATES = "Chec&k for updates"
UPDATES_TIP = "See whether a newer FairShuffle is out, and install it from here."
GET_UPDATE = "&Get update"  # what the same button says while a newer one is out (V1-16)
GET_UPDATE_TIP = "A newer FairShuffle is out. See what's new and install it."
NOW_PLAYING_TIP = "Show or hide what Spotify is playing, with pause, skip and the songs up next."
TO_LIGHT = "Switch to light mode"
TO_DARK = "Switch to dark mode"
THEME_TIP = "Settings can also match Windows."
THEME_ICON = QSize(16, 16)
PLAY_BUTTON = 32  # pixels: the round Play button at the end of each row (V1-19)
PLAY_TIP = "Play this playlist. Spotify starts in the background if it isn't open."
PLAY_HINT = "Press Enter to play it in Spotify"  # said by a screen reader after the row's name
PANEL_GAP = 1  # the line between the list and the now playing panel


def count_text(count: int | None) -> str:
    """ "1 item", "1,204 items", or "" when Spotify didn't give a count."""
    if count is None:
        return ""
    return f"{count:,} item" + ("" if count == 1 else "s")


def list_summary(count: int, matching: int | None = None) -> str:
    """ "1,204 playlists you can edit", or "Showing 12 of 1,204 playlists" while searching."""
    if matching is not None:
        return f"Showing {matching:,} of {count:,} playlist" + ("" if count == 1 else "s")
    if count == 1:
        return "1 playlist you can edit"
    return f"{count:,} playlists you can edit"


def no_match(query: str) -> str:
    return f"No playlists match {quoted(query, MAX_QUERY_SHOWN)}."


def quoted(text: str, limit: int = MAX_NAME_SHOWN) -> str:
    """text in curly quotes, cut with an ellipsis past limit characters."""
    text = text.strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return f"\u201c{text}\u201d"


def running_text(progress: Progress, now: float | None = None) -> str:
    """ "Shuffling “Road trip”… 12 of 59 steps, about 20 seconds left", for the line under
    the list. now is time.monotonic() unless a test gives it."""
    name = quoted(progress.playlist.name or UNTITLED)
    verb = "Shuffling" if progress.action is Action.SHUFFLE else "Putting back"
    if progress.total:
        steps = "step" if progress.total == 1 else "steps"
        text = f"{verb} {name}\u2026 {progress.done:,} of {progress.total:,} {steps}"
        left = time_left(progress, time.monotonic() if now is None else now)
        return f"{text}, {left}" if left else text
    return f"{verb} {name}\u2026"


def time_left(progress: Progress, now: float) -> str:
    """ "about 20 seconds left" from the pace so far, or "" until there is enough to go on.

    Keep-order runs go at a steady pace (one move each, paced), so the estimate settles after
    a few steps. It is rounded so it doesn't flicker: 5 seconds under a minute, then minutes.
    """
    elapsed = now - progress.started
    remaining = progress.total - progress.done
    if (
        progress.done < MIN_STEPS_FOR_ESTIMATE
        or elapsed < MIN_SECONDS_FOR_ESTIMATE
        or not remaining
    ):
        return ""
    seconds = elapsed / progress.done * remaining
    if seconds < 60:
        rounded = max(5, 5 * round(seconds / 5))
        return "less than a minute left" if rounded >= 60 else f"about {rounded} seconds left"
    minutes = round(seconds / 60)
    return f"about {minutes} minute{'' if minutes == 1 else 's'} left"


def starting_text(playlist: Playlist) -> str:
    return f"Starting {quoted(playlist.name or UNTITLED)} in Spotify\u2026"


def played_text(finished: PlayFinished) -> str:
    """How a press of Play ended, for the line under the list."""
    if finished.message is not None:
        return finished.message
    how = " in a fair random order" if finished.fair else " from track 1"
    return f"Playing {quoted(finished.playlist.name or UNTITLED)}{how}."


def finished_text(finished: Finished) -> str:
    """How a run ended, for the line under the list."""
    outcome = finished.outcome
    name = quoted(finished.playlist.name or UNTITLED)
    if outcome.result is Result.DONE and outcome.changed:
        if finished.action is Action.SHUFFLE:
            done = f"Shuffled {name}. Play it from track 1 with Spotify's shuffle off."
        else:
            done = f"Put back the order of {name} from before the shuffle."
        return f"{done} {outcome.message}".strip()
    return outcome.message


def choose(parent: QWidget, title: str, text: str, buttons: Sequence[str], default: int) -> int:
    """Ask with a dialog and return the index of the button pressed. The last button is the
    one Esc and the close button press, so it must be the safe choice."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, QMessageBox.StandardButton.NoButton)
    box.setParent(parent, box.windowFlags())
    box.setTextFormat(Qt.TextFormat.PlainText)  # the text quotes a playlist name
    pressed = [box.addButton(label, QMessageBox.ButtonRole.ActionRole) for label in buttons]
    box.setDefaultButton(pressed[default])
    box.setEscapeButton(pressed[-1])
    box.exec()
    clicked = box.clickedButton()
    box.deleteLater()
    return pressed.index(clicked) if clicked in pressed else len(buttons) - 1  # type: ignore[arg-type]


def row_text_colour(palette: QPalette, selected: bool, scheme: Qt.ColorScheme) -> QColor:
    """The colour of a row's name, count and Play button (#239).

    In light and dark mode Windows marks the selected row with a faint grey, so its text keeps the
    normal colour: the highlighted text colour is white in light mode and would vanish. A high
    contrast theme, which Qt reports as an unknown scheme, fills the row with the highlight colour.
    """
    filled = selected and scheme is Qt.ColorScheme.Unknown
    return palette.color(QPalette.ColorRole.HighlightedText if filled else QPalette.ColorRole.Text)


class PlaylistRowDelegate(QStyledItemDelegate):
    """Draws a row as the playlist's cover, then its name, cut with an ellipsis if needed, with
    the item count under it in smaller, dimmer type (V1-3), at a fixed height so long lists
    scroll smoothly.

    A cover is asked for only when its row is drawn, so only the rows on screen download theirs.
    Until it arrives, or when the playlist has none, a plain rounded square holds its place.

    With show_play set the row ends in a round Play button (V1-19). It is drawn rather than being
    a widget, so a list of thousands of rows stays light; a click on it sends play_clicked.
    """

    MARGIN = 12
    play_clicked = Signal(str)  # the playlist's Spotify ID

    def __init__(self, covers: CoverLoader | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._covers = covers
        self.show_play = False
        self.play_enabled = True
        self.hovered: str | None = None  # the playlist whose Play button is under the mouse
        self._pressed: str | None = None

    def play_rect(self, row: QRect) -> QRect:
        """Where the Play button sits in a row."""
        left = row.right() - self.MARGIN - PLAY_BUTTON + 1
        return QRect(left, row.top() + (row.height() - PLAY_BUTTON) // 2, PLAY_BUTTON, PLAY_BUTTON)

    def on_play(self, row: QRect, position: QPoint) -> bool:
        return self.show_play and self.play_rect(row).contains(position)

    def editorEvent(
        self,
        event: QEvent,
        model: QAbstractItemModel,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        """A click counts when it is pressed and let go on the same Play button."""
        if isinstance(event, QMouseEvent) and event.button() is Qt.MouseButton.LeftButton:
            playlist_id = index.data(ID_ROLE)
            on_play = self.on_play(option.rect, event.position().toPoint())
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                self._pressed = playlist_id if on_play else None
            elif event.type() == QEvent.Type.MouseButtonRelease:
                pressed, self._pressed = self._pressed, None
                if on_play and pressed == playlist_id and self.play_enabled:
                    self.play_clicked.emit(playlist_id)
                    return True
        return super().editorEvent(event, model, option, index)

    def helpEvent(
        self,
        event: QHelpEvent,
        view: QAbstractItemView,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        """Over the Play button the tooltip says what it does instead of the playlist's name."""
        if index.isValid() and self.on_play(option.rect, event.pos()):
            QToolTip.showText(event.globalPos(), PLAY_TIP, view, self.play_rect(option.rect))
            return True
        return super().helpEvent(event, view, option, index)

    def sizeHint(
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        return QSize(option.rect.width(), ROW_HEIGHT)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        self.initStyleOption(option, index)
        name = option.text
        option.text = ""  # the style draws the background, selection and focus; we draw text
        style = option.widget.style() if option.widget is not None else None
        if style is not None:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        count = str(index.data(COUNT_ROLE) or "")
        rect = option.rect.adjusted(self.MARGIN, 0, -self.MARGIN, 0)
        if self._covers is not None:
            url = index.data(COVER_ROLE)
            cover = self._covers.cover(url if isinstance(url, str) else None)
            top = rect.top() + (rect.height() - COVER_SIZE) // 2
            self._draw_cover(painter, option, rect.left(), top, cover)
            rect.setLeft(rect.left() + COVER_SIZE + self.MARGIN)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        scheme = QGuiApplication.styleHints().colorScheme()
        colour = row_text_colour(option.palette, selected, scheme)
        if self.show_play:
            hovered = self.play_enabled and index.data(ID_ROLE) == self.hovered
            button = self.play_rect(option.rect)
            self._draw_play(painter, button, colour, option.palette, hovered)
            rect.setRight(button.left() - self.MARGIN)
        name_font = QFont(option.font)
        name_font.setWeight(QFont.Weight.DemiBold)
        count_font = QFont(option.font)
        count_font.setPointSizeF(option.font.pointSizeF() * COUNT_SCALE)
        middle = rect.top() + rect.height() // 2
        left = Qt.AlignmentFlag.AlignLeft
        painter.save()
        # The name sits just above the middle of the row and the count, dimmer, just below it.
        painter.setPen(colour)
        painter.setFont(name_font)
        name_rect = rect.adjusted(0, 0, 0, -(rect.bottom() - middle) - 1)
        elided = QFontMetrics(name_font).elidedText(
            name, Qt.TextElideMode.ElideRight, name_rect.width()
        )
        painter.drawText(name_rect, left | Qt.AlignmentFlag.AlignBottom, elided)
        if count:
            dim = QColor(colour)
            dim.setAlphaF(COUNT_OPACITY)
            painter.setPen(dim)
            painter.setFont(count_font)
            count_rect = rect.adjusted(0, middle - rect.top() + 2, 0, 0)
            painter.drawText(count_rect, left | Qt.AlignmentFlag.AlignTop, count)
        painter.restore()

    def _draw_play(
        self, painter: QPainter, button: QRect, colour: QColor, palette: QPalette, hovered: bool
    ) -> None:
        """A ring with a play triangle in the row's text colour, so it shows in light and dark;
        filled with the accent colour under the mouse, and faint while it can't be used."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.play_enabled:
            painter.setOpacity(0.35)
        circle = QRectF(button).adjusted(1, 1, -1, -1)
        sign = colour
        if hovered:
            fill = palette.color(QPalette.ColorRole.Accent)
            sign = QColor("black" if fill.lightness() >= ACCENT_TEXT_SWITCH else "white")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
        else:
            painter.setPen(QPen(colour, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(circle)
        # Set a little to the right: a triangle's weight is towards its flat side.
        centre, size = circle.center(), PLAY_BUTTON / 5
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sign)
        painter.drawPolygon(
            QPolygonF(
                [
                    centre + QPointF(-size * 0.7, -size),
                    centre + QPointF(-size * 0.7, size),
                    centre + QPointF(size * 1.1, 0),
                ]
            )
        )
        painter.restore()

    @staticmethod
    def _draw_cover(
        painter: QPainter, option: QStyleOptionViewItem, left: int, top: int, cover: QImage | None
    ) -> None:
        """The cover whole (shrunk, never cropped) with rounded corners, or a placeholder."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if cover is None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(option.palette.color(option.palette.ColorRole.Mid))
            painter.setOpacity(0.35)
            painter.drawRoundedRect(left, top, COVER_SIZE, COVER_SIZE, COVER_RADIUS, COVER_RADIUS)
        else:
            # A cover that isn't square is fitted inside the square, centred, so none is lost.
            size = cover.size().scaled(COVER_SIZE, COVER_SIZE, Qt.AspectRatioMode.KeepAspectRatio)
            x = left + (COVER_SIZE - size.width()) / 2
            y = top + (COVER_SIZE - size.height()) / 2
            path = QPainterPath()
            path.addRoundedRect(x, y, size.width(), size.height(), COVER_RADIUS, COVER_RADIUS)
            painter.setClipPath(path)
            painter.drawImage(QRectF(x, y, size.width(), size.height()), cover)
        painter.restore()


class TrueShuffleCard(QFrame):
    """The True Shuffle switch at the top of the picker (V1-3): the same switch as the tray
    menu's tick box, so either one turns it on or off and both always agree.

    It says its state three ways, so it reads at a glance: the switch filled with the accent
    colour or empty, the word On or Off beside it, and a line saying what is happening.
    """

    def __init__(self, controller: TrueShuffleController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self.setObjectName("trueShuffleCard")
        self.setStyleSheet(
            "#trueShuffleCard { background: palette(alternate-base); border-radius: 6px; }"
        )
        self.title = QLabel("True Shuffle")
        title_font = QFont(self.title.font())
        title_font.setWeight(QFont.Weight.DemiBold)
        self.title.setFont(title_font)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.state_word = QLabel()
        self.state_word.setFont(title_font)
        self.switch = ToggleSwitch("True Shuffle")
        self.switch.setToolTip(TRUE_SHUFFLE_TIP)
        self.switch.clicked.connect(controller.toggle)
        self.title.setBuddy(self.switch)

        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self.title)
        text.addWidget(self.detail)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.addLayout(text, stretch=1)
        row.addWidget(self.state_word)
        row.addWidget(self.switch)
        controller.status_changed.connect(self.show_status)
        self.show_status(controller.status)

    def show_status(self, status: ToggleStatus) -> None:
        state = status.state
        on = state in (ToggleState.STARTING, ToggleState.ON)
        self.switch.setChecked(on)
        self.switch.setEnabled(state in (ToggleState.OFF, ToggleState.ON))
        word, detail = TRUE_SHUFFLE_TEXT[state]
        if status.warning and status.message:  # why it couldn't start or stop, until next time
            detail = status.message
        self.state_word.setText(word)
        self.detail.setText(detail)
        self.switch.setAccessibleDescription(detail)
        # On is drawn in the accent colour, like the switch; Off in the plain text colour.
        role = "accent" if state is ToggleState.ON else "text"
        self.state_word.setStyleSheet(f"color: palette({role});")


class PlaylistPicker(QWidget):
    """The window that lists the playlists FairShuffle can reorder."""

    def __init__(
        self,
        account: AccountController,
        playlists: PlaylistController,
        shuffles: ShuffleController,
        parent: QWidget | None = None,
        opener: Opener | None = None,
        covers: CoverLoader | None = None,
        true_shuffle: TrueShuffleController | None = None,
        now_playing: NowPlayingController | None = None,
        now_playing_panel: NowPlayingPanel | None = None,
        check_for_updates: Callable[[], None] | None = None,
        updates: UpdateController | None = None,
        theme: ThemeController | None = None,
        play: PlayController | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self._account = account
        self.covers = CoverLoader(parent=self) if covers is None else covers
        self._open: Callable[[str], bool] = (
            open_in_spotify if opener is None else lambda pid: open_in_spotify(pid, opener)
        )
        self._playlists = playlists
        self._shuffles = shuffles
        self._shown_playlists: tuple[Playlist, ...] = ()
        self.setWindowTitle("FairShuffle")
        self.resize(WINDOW_SIZE)
        # Only the height has a fixed minimum: the width follows the layout, so a narrow window
        # can never cut a button's label short (#48).
        self.setMinimumHeight(360)

        # Who is signed in shows in the tray menu; the window keeps to the playlists (V1-3).
        self.true_shuffle = TrueShuffleCard(true_shuffle) if true_shuffle is not None else None
        self.heading = QLabel("Your playlists")
        heading_font = QFont(self.heading.font())
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.25)
        heading_font.setWeight(QFont.Weight.DemiBold)
        self.heading.setFont(heading_font)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search playlists")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search playlists")
        self.search.installEventFilter(self)

        self.model = QStandardItemModel(self)
        self.filtered = QSortFilterProxyModel(self)
        self.filtered.setSourceModel(self.model)
        self.filtered.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search.textChanged.connect(self.filtered.setFilterFixedString)
        self.search.textChanged.connect(lambda _text: self.show_playlists(playlists.status))

        self.list = QListView()
        self.list.setModel(self.filtered)
        self.rows = PlaylistRowDelegate(self.covers, self.list)
        self.list.setItemDelegate(self.rows)
        self._play = play
        if play is not None:  # a Play button on every row (V1-19)
            self.rows.show_play = True
            self.rows.play_clicked.connect(self.play)
            self.list.setMouseTracking(True)
            self.list.installEventFilter(self)
            self.list.viewport().installEventFilter(self)
        self.covers.cover_ready.connect(lambda _url: self.list.viewport().update())
        self.list.setUniformItemSizes(True)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setAccessibleName("Playlists you can edit")
        self.list.selectionModel().currentChanged.connect(lambda *_: self._update_buttons())

        # Shown in the list's place when there is nothing to list, saying why.
        self.placeholder = QLabel()
        self.placeholder.setTextFormat(Qt.TextFormat.PlainText)
        self.placeholder.setWordWrap(True)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setContentsMargins(16, 16, 16, 16)
        self.body = QStackedWidget()
        self.body.addWidget(self.list)
        self.body.addWidget(self.placeholder)

        self.status_label = QLabel()
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        # Shown while a run goes: filling as Spotify confirms each write, or a moving bar until
        # the run knows how many writes it needs (#46).
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)  # the line above says it in words
        self.progress_bar.setAccessibleName("Shuffle progress")
        self.progress_bar.setVisible(False)

        self.refresh_button = QPushButton("&Refresh")
        self.refresh_button.clicked.connect(playlists.refresh)
        self.undo_button = QPushButton("&Undo")
        self.undo_button.setToolTip(UNDO_TIP)
        self.undo_button.clicked.connect(self.undo)
        self.cancel_button = QPushButton("&Cancel")
        self.cancel_button.setToolTip(CANCEL_TIP)
        self.cancel_button.clicked.connect(shuffles.cancel)
        self.cancel_button.setVisible(False)
        self.shuffle_button = QPushButton("&Shuffle")
        self.shuffle_button.setToolTip(SHUFFLE_TIP)
        # The window's main button, filled with the Windows accent colour (V1-3). Qt's
        # windows11 style only outlines a default button in dark mode, so the fill is set here.
        self.shuffle_button.setDefault(True)
        self._style_shuffle_button()
        self.shuffle_button.clicked.connect(self.shuffle)
        # Opens the selected playlist in Spotify, shuffled or not (#174, V1-8).
        self.open_button = QPushButton("&Open in Spotify")
        self.open_button.setToolTip(OPEN_TIP)
        self.open_button.clicked.connect(self.open_in_spotify)

        # Spotify's design rules: its cover art carries the full Spotify logo and links back to
        # Spotify. The logo opens the selected playlist there (V1-2).
        self.spotify_logo = QToolButton()
        self.spotify_logo.setAutoRaise(True)
        self.spotify_logo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spotify_logo.setToolTip(LOGO_TIP)
        self.spotify_logo.setAccessibleName("Open in Spotify")
        self.spotify_logo.setAccessibleDescription(LOGO_TIP)
        self.spotify_logo.clicked.connect(self.open_selected_in_spotify)
        self._draw_logo()

        buttons = QHBoxLayout()
        buttons.addWidget(self.refresh_button)
        # Opens the updates window, the same as the tray menu item (V1-13). It reads Get update,
        # outlined in the accent colour, while a newer FairShuffle is out (V1-16).
        self.updates_button: QPushButton | None = None
        if check_for_updates is not None:
            self.updates_button = QPushButton()
            self.updates_button.clicked.connect(check_for_updates)
            buttons.addWidget(self.updates_button)
        buttons.addStretch()
        buttons.addWidget(self.open_button)
        buttons.addWidget(self.undo_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.shuffle_button)
        # The now playing panel sits to the right of everything else (V1-10), with a button by
        # the heading that shows or hides it; the choice is remembered in settings.json.
        self.now_playing: NowPlayingPanel | None = now_playing_panel
        if self.now_playing is None and now_playing is not None:
            self.now_playing = NowPlayingPanel(now_playing)
        self.now_playing_button: QToolButton | None = None
        self.panel_line: QFrame | None = None
        heading_row = QHBoxLayout()
        heading_row.addWidget(self.heading, stretch=1)
        if self.now_playing is not None:
            self.now_playing_button = QToolButton()
            self.now_playing_button.setText("Now playing")
            self.now_playing_button.setCheckable(True)
            self.now_playing_button.setToolTip(NOW_PLAYING_TIP)
            self.now_playing_button.setAccessibleName("Show now playing")
            heading_row.addWidget(self.now_playing_button)
        # A sun in dark mode, a moon in light mode: a click switches to the other (V1-18).
        self._theme = theme  # kept: a signal connection alone doesn't keep it alive
        self.theme_button: QToolButton | None = None
        if theme is not None:
            self.theme_button = QToolButton()
            self.theme_button.setIconSize(THEME_ICON)
            self.theme_button.clicked.connect(theme.flip)
            self._show_theme_button()
            heading_row.addWidget(self.theme_button)

        layout = self.column = QVBoxLayout()  # everything but the now playing panel
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(10)
        # Says a newer FairShuffle is out, above everything else, until it is installed (V1-15).
        self._updates = updates
        self.update_banner: UpdateBanner | None = None
        if updates is not None and check_for_updates is not None:
            self.update_banner = UpdateBanner(updates, self)
            layout.addWidget(self.update_banner)
        if self.true_shuffle is not None:
            layout.addWidget(self.true_shuffle)
        layout.addLayout(heading_row)
        layout.addWidget(self.search)
        layout.addWidget(self.body, stretch=1)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status_label, stretch=1)
        status_row.addWidget(self.spotify_logo, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(status_row)
        layout.addWidget(self.progress_bar)
        layout.addLayout(buttons)
        # The version at the foot of the window, so an update is easy to confirm afterwards (V1-13).
        self.version_label = QLabel(f"FairShuffle {__version__}")
        self.version_label.setTextFormat(Qt.TextFormat.PlainText)
        self.version_label.setEnabled(False)  # drawn dimmer, as secondary text
        layout.addWidget(self.version_label)
        if updates is not None:
            updates.status_changed.connect(self._show_updates_button)
        self._show_updates_button()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addLayout(layout, stretch=1)
        if self.now_playing is not None and self.now_playing_button is not None:
            self.panel_line = QFrame()  # a thin line in the window's divider colour
            self.panel_line.setFixedWidth(PANEL_GAP)
            self.panel_line.setStyleSheet("background: palette(mid);")
            outer.addWidget(self.panel_line)
            outer.addWidget(self.now_playing)
            shown = settings.load().show_now_playing
            self.now_playing_button.setChecked(shown)
            self._place_panel(shown)
            self.resize(self.width() + (PANEL_WIDTH + PANEL_GAP if shown else 0), self.height())
            self.now_playing_button.toggled.connect(self.show_now_playing)

        account.status_changed.connect(self.show_account_status)
        playlists.status_changed.connect(self.show_playlists)
        shuffles.running_changed.connect(self.show_running)
        shuffles.finished.connect(self.show_finished)
        if play is not None:
            play.starting_changed.connect(self.show_starting)
            play.finished.connect(self.show_played)
        self.show_account_status(account.status)
        self.show_playlists(playlists.status)

    def show_now_playing(self, shown: bool) -> None:
        """Show or hide the now playing panel, widening or narrowing the window to fit, and
        remember the choice. A hidden panel reads nothing from Spotify."""
        if self.now_playing is None or self.now_playing.isHidden() != shown:
            return
        change = PANEL_WIDTH + PANEL_GAP
        width = self.width() + (change if shown else -change)  # before the layout grows it
        self._place_panel(shown)
        outer = self.layout()
        if outer is not None:  # the new minimum width first, so a narrower window is allowed
            outer.activate()
        self.resize(width, self.height())
        settings.save(settings.changed(show_now_playing=shown))

    def _place_panel(self, shown: bool) -> None:
        if self.now_playing is not None and self.panel_line is not None:
            self.now_playing.setVisible(shown)
            self.panel_line.setVisible(shown)
        if self.now_playing_button is not None:
            self.now_playing_button.setChecked(shown)
            self.now_playing_button.setArrowType(
                Qt.ArrowType.RightArrow if shown else Qt.ArrowType.LeftArrow
            )
            self.now_playing_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def open(self) -> None:
        """Show the window in front, with focus in the search box, load the list if needed and
        look for a newer FairShuffle."""
        self.show()
        self.raise_()
        self.activateWindow()
        self.search.setFocus()
        self._playlists.load_if_needed()
        if self._updates is not None:
            self._updates.check_on_open()

    def show_account_status(self, status: AccountStatus) -> None:
        if self.true_shuffle is not None:  # True Shuffle needs a sign-in, as in the tray menu
            self.true_shuffle.setVisible(status.state is AccountState.SIGNED_IN)
        self._update_buttons()

    def selected_playlist(self) -> Playlist | None:
        playlist_id = self.selected_playlist_id()
        if playlist_id is None or self.body.currentWidget() is not self.list:
            return None
        return next((p for p in self._shown_playlists if p.id == playlist_id), None)

    def shuffle(self) -> None:
        playlist = self.selected_playlist()
        if playlist is not None:
            self._shuffles.shuffle(playlist)

    def undo(self) -> None:
        playlist = self.selected_playlist()
        if playlist is not None:
            self._shuffles.undo(playlist)

    def show_running(self, progress: Progress | None) -> None:
        if progress is not None:
            self.status_label.setText(running_text(progress))
            if progress.total:
                self.progress_bar.setRange(0, progress.total)
                self.progress_bar.setValue(progress.done)
            else:
                self.progress_bar.setRange(0, 0)  # busy: the run is still reading and planning
        self.progress_bar.setVisible(progress is not None)
        self._update_buttons()

    def show_finished(self, finished: Finished) -> None:
        """Say how a run ended, asking first when the user has a choice to make."""
        outcome = finished.outcome
        self._say(finished_text(finished))
        self._update_buttons()
        if self._account.status.state is not AccountState.SIGNED_IN:
            return  # signed out mid-run: nothing more can be done for this account here
        if outcome.result is Result.NEEDS_CONFIRM:
            self._bring_forward()
            if finished.action is Action.SHUFFLE:
                self._ask_fast_losses(finished)
            else:
                self._ask_undo_losses(finished)
        elif outcome.changed and outcome.result is not Result.DONE:
            self._bring_forward()
            self._offer_undo(finished)

    def _ask_fast_losses(self, finished: Finished) -> None:
        """P4-2: fast mode would drop local files or songs Spotify no longer has."""
        playlist, losses = finished.playlist, finished.outcome.losses
        answer = choose(
            self,
            f"Shuffle {quoted(playlist.name or UNTITLED)}?",
            f"{finished.outcome.message} {NOT_PUT_BACK}",
            ["Use &keep-order mode", "Shuffle &fast anyway", "Cancel"],
            default=0,
        )
        if answer == 0:
            self._shuffles.shuffle(playlist, Mode.KEEP_ORDER)
        elif answer == 1:
            self._shuffles.shuffle(playlist, Mode.FAST, allowed_losses=losses)
        else:
            self._say("Cancelled. Nothing was changed.")

    def _ask_undo_losses(self, finished: Finished) -> None:
        playlist, losses = finished.playlist, finished.outcome.losses
        answer = choose(
            self,
            f"Undo the shuffle of {quoted(playlist.name or UNTITLED)}?",
            finished.outcome.message,
            ["Use &keep-order mode", "&Undo anyway", "Cancel"],
            default=0,
        )
        if answer == 0:  # #126, P7-1: the same way out the shuffle question offers
            self._shuffles.undo(playlist, Mode.KEEP_ORDER)
        elif answer == 1:
            self._shuffles.undo(playlist, Mode.FAST, allowed_losses=losses)
        else:
            self._say("Cancelled. Nothing was changed.")

    def _offer_undo(self, finished: Finished) -> None:
        """The run stopped after something may have been written: offer the backup."""
        what = "shuffle" if finished.action is Action.SHUFFLE else "Undo"
        answer = choose(
            self,
            f"The {what} didn't finish",
            finished.outcome.message,
            ["&Undo now", "&Leave it"],
            default=0,
        )
        if answer == 0:
            # Undo in the mode that was running: after a fast run cut off between its replace
            # and its adds, the playlist is short, and only a fast Undo can fill it back in.
            self._shuffles.undo(finished.playlist, finished.mode)

    def open_selected_in_spotify(self) -> None:
        """The Spotify logo's link back: the selected playlist in the Spotify app (or the web)."""
        self.open_in_spotify()

    def _draw_logo(self) -> None:
        """The black logo on a light window, the white one on a dark window, as Spotify asks."""
        dark = self.palette().color(self.backgroundRole()).lightness() < 128
        pixmap = logo_pixmap(LOGO_WIDTH, white=dark, device_pixel_ratio=self.devicePixelRatioF())
        self.spotify_logo.setIcon(pixmap)
        self.spotify_logo.setIconSize(pixmap.deviceIndependentSize().toSize())

    def _style_shuffle_button(self) -> None:
        """Fill Shuffle with the accent colour, with text that reads on it; plain when greyed."""
        palette = self.palette()
        fill = palette.color(QPalette.ColorRole.Accent)
        text = "#000000" if fill.lightness() >= ACCENT_TEXT_SWITCH else "#ffffff"
        ring = palette.color(QPalette.ColorRole.Text).name()
        self.shuffle_button.setStyleSheet(
            f"QPushButton:enabled {{ background-color: {fill.name()}; color: {text};"
            f" border: 1px solid {fill.darker(115).name()}; border-radius: 4px;"
            " padding: 5px 16px; }"
            f"QPushButton:enabled:hover {{ background-color: {fill.lighter(108).name()}; }}"
            f"QPushButton:enabled:pressed {{ background-color: {fill.darker(110).name()}; }}"
            f"QPushButton:enabled:focus {{ border: 2px solid {ring}; }}"
        )

    def changeEvent(self, event: QEvent) -> None:
        """Redraw what isn't recoloured by itself when the window goes light or dark."""
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            self._draw_logo()
            self._style_shuffle_button()
            self._show_updates_button()
            self._show_theme_button()
            refresh_style_sheets(self)

    def _show_theme_button(self) -> None:
        button = self.theme_button
        if button is None:
            return
        dark = showing_dark()
        colour = self.palette().color(QPalette.ColorRole.ButtonText)
        button.setIcon(theme_icon(dark, colour, THEME_ICON, self.devicePixelRatioF()))
        action = TO_LIGHT if dark else TO_DARK
        button.setToolTip(f"{action}. {THEME_TIP}")
        button.setAccessibleName(action)
        button.setAccessibleDescription(THEME_TIP)

    def open_in_spotify(self) -> None:
        """Open the selected playlist in Spotify, shuffled or not (V1-8)."""
        playlist = self.selected_playlist()
        if playlist is None:
            return
        if self._play is not None:
            self._play.show_spotify()
        if not self._open(playlist.id):
            self._say("Couldn't open Spotify. Open the playlist there yourself.")

    def play(self, playlist_id: str | None = None) -> None:
        """Play a playlist in Spotify: the one whose Play button was clicked, or the selected one
        (Enter in the list). Not mid-run, when its order is half written."""
        wanted = self.selected_playlist_id() if playlist_id is None else playlist_id
        playlist = next((item for item in self._shown_playlists if item.id == wanted), None)
        if self._play is not None and playlist is not None and self.rows.play_enabled:
            self._play.play(playlist)

    def show_starting(self, playlist: Playlist | None) -> None:
        if playlist is not None:
            self._say(starting_text(playlist))
        self._update_buttons()

    def show_played(self, finished: PlayFinished) -> None:
        self._say(played_text(finished))

    def _bring_forward(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _show_updates_button(self, _status: object = None) -> None:
        """Check for updates, or Get update while a newer FairShuffle is out (V1-16)."""
        button = self.updates_button
        if button is None:
            return
        found = self._updates is not None and self._updates.available is not None
        button.setText(GET_UPDATE if found else CHECK_FOR_UPDATES)
        button.setToolTip(GET_UPDATE_TIP if found else UPDATES_TIP)
        button.setAccessibleDescription(button.toolTip())
        accent = self.palette().color(QPalette.ColorRole.Accent).name()
        button.setStyleSheet(
            f"QPushButton {{ border: 2px solid {accent}; border-radius: 4px; padding: 4px 12px; }}"
            f"QPushButton:hover {{ background: palette(midlight); }}"
            "QPushButton:focus { border-color: palette(text); }"
            if found
            else ""
        )

    def _update_buttons(self) -> None:
        running = self._shuffles.running is not None
        signed_in = self._account.status.state is AccountState.SIGNED_IN
        playlist = self.selected_playlist() if signed_in else None
        ready = playlist is not None and not running
        self.shuffle_button.setEnabled(ready)
        self.undo_button.setEnabled(ready and self._shuffles.has_backup(playlist.id))  # type: ignore[union-attr]
        # Cancel takes the updates button's place mid-run, when an update can't start anyway
        # (V1-16). One goes before the other comes, so the row never widens the window.
        if self.updates_button is not None and running:
            self.updates_button.setVisible(False)
        self.cancel_button.setVisible(running)
        if self.updates_button is not None and not running:
            self.updates_button.setVisible(True)
        # Any playlist opens in Spotify, but not mid-run, when its order is half written.
        self.open_button.setEnabled(ready)
        can_play = signed_in and not running and (self._play is None or self._play.starting is None)
        if can_play != self.rows.play_enabled:
            self.rows.play_enabled = can_play
            self.list.viewport().update()
        loading = self._playlists.status.state is PlaylistsState.LOADING
        self.refresh_button.setEnabled(not loading and not running)

    def show_playlists(self, status: PlaylistsStatus) -> None:
        """Fill the list from status and say what is going on underneath it."""
        if status.playlists != self._shown_playlists:
            self._fill(status.playlists)
        total = len(status.playlists)
        matching = self.filtered.rowCount() if self.search.text() else None
        running = self._shuffles.running
        if running is not None:
            self.status_label.setText(running_text(running))  # the run's progress comes first
        elif self._play is not None and self._play.starting is not None:
            self.status_label.setText(starting_text(self._play.starting))
        elif status.state is PlaylistsState.LOADING:
            self.status_label.setText("Loading your playlists…")
        elif status.state is PlaylistsState.FAILED:
            message = status.message or "Couldn't load your playlists."
            text = f"{message} {KEPT_LIST}" if total else message
            if text != self.status_label.text():  # typing a search redraws this; say it once
                self._say(text)
        elif status.state is PlaylistsState.READY:
            self.status_label.setText(list_summary(total, matching) if total else "")
        else:
            self.status_label.setText(SIGNED_OUT)
        self._show_placeholder(self._placeholder_text(status, total, matching))
        self._update_buttons()

    def _placeholder_text(self, status: PlaylistsStatus, total: int, matching: int | None) -> str:
        """Why the list is empty, or "" when it has rows (or is still loading its first rows)."""
        if total and matching == 0:
            return no_match(self.search.text())
        if total:
            return ""
        if status.state is PlaylistsState.FAILED:
            return LOAD_FAILED
        if status.state is PlaylistsState.READY:
            return EMPTY
        return ""

    def _say(self, text: str) -> None:
        """Show text on the status line and have a screen reader read it (#47). For results and
        problems only: the running progress changes too often to read out each step."""
        self.status_label.setText(text)
        announce(self.status_label, text)

    def _show_placeholder(self, text: str) -> None:
        if text != self.placeholder.text():
            announce(self.placeholder, text)  # why the list is empty, said once per change
        self.placeholder.setText(text)
        self.body.setCurrentWidget(self.placeholder if text else self.list)

    def _fill(self, playlists: tuple[Playlist, ...]) -> None:
        selected = self.selected_playlist_id()
        self.covers.retry_failed()  # a new list is a fresh chance for covers that didn't load
        self.model.clear()
        rows: list[QStandardItem] = []
        for playlist in playlists:
            name = playlist.name or UNTITLED
            count = count_text(playlist.item_count)
            row = QStandardItem(name)
            row.setData(count, COUNT_ROLE)
            row.setData(playlist.id, ID_ROLE)
            row.setData(playlist.image_url, COVER_ROLE)
            # Qt shows a tooltip that looks like HTML as HTML, and a collaborator can name a
            # playlist "<img src=...>", so the tooltip is always our own HTML with the name escaped.
            tooltip = f"{name}\n{count}" if count else name
            row.setToolTip(Qt.convertFromPlainText(tooltip, Qt.WhiteSpaceMode.WhiteSpaceNormal))
            row.setData(f"{name}, {count}" if count else name, Qt.ItemDataRole.AccessibleTextRole)
            if self._play is not None:
                row.setData(PLAY_HINT, Qt.ItemDataRole.AccessibleDescriptionRole)
            rows.append(row)
        if rows:
            self.model.invisibleRootItem().appendRows(rows)  # one update for thousands of rows
        self._shown_playlists = playlists
        self._select(selected)

    def selected_playlist_id(self) -> str | None:
        index = self.list.currentIndex()
        value = index.data(ID_ROLE) if index.isValid() else None
        return value if isinstance(value, str) else None

    def _select(self, playlist_id: str | None) -> None:
        """Select playlist_id again after a refresh, or the first row if it is gone."""
        model: QAbstractItemModel = self.filtered
        for row in range(model.rowCount()):
            index = model.index(row, 0)
            if index.data(ID_ROLE) == playlist_id:
                self.list.setCurrentIndex(index)
                return
        if model.rowCount() > 0:
            self.list.setCurrentIndex(model.index(0, 0))

    def eventFilter(self, watched: object, event: object) -> bool:
        """Down in the search box moves into the list, as in Windows' own search boxes. Enter in
        the list plays the selected playlist, and the mouse lights up the Play button it is on."""
        if (
            watched is self.search
            and isinstance(event, QKeyEvent)
            and event.type() == QKeyEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Down
            and self.filtered.rowCount() > 0
        ):
            self.list.setFocus()
            if not self.list.currentIndex().isValid():
                self.list.setCurrentIndex(self.filtered.index(0, 0))
            return True
        if self._play is not None and isinstance(event, QEvent):
            if watched is self.list and isinstance(event, QKeyEvent):
                enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                if enter and event.type() == QEvent.Type.KeyPress:
                    if not event.isAutoRepeat():
                        self.play()
                    return True
            elif watched is self.list.viewport():
                if event.type() == QEvent.Type.MouseMove and isinstance(event, QMouseEvent):
                    self._hover_play(event.position().toPoint())
                elif event.type() == QEvent.Type.Leave:
                    self._hover_play(None)
        return super().eventFilter(watched, event)  # type: ignore[arg-type]

    def _hover_play(self, position: QPoint | None) -> None:
        hovered = None
        if position is not None:
            index = self.list.indexAt(position)
            if index.isValid() and self.rows.on_play(self.list.visualRect(index), position):
                hovered = index.data(ID_ROLE)
        if hovered != self.rows.hovered:
            self.rows.hovered = hovered
            self.list.viewport().update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
