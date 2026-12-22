"""The now playing panel beside the picker's list (V1-10): the song on now in the Spotify app with
its cover, play or pause, next and previous, a volume slider and the songs coming next.

NowPlayingController reads and commands Spotify; NowPlayingPanel shows what it reports.

FairShuffle still plays no audio: like a network management station polling a switch over SNMP,
it reads the Spotify app's state every few seconds and sends it commands. The reads run only
while the panel is on screen (watch(True)), so a hidden panel costs nothing.

Each look reads GET /me/player (the song, its cover, play or pause, how far in). The queue (GET
/me/player/queue) changes far less often, so it is read again only when the song changes, after
one of our commands, or every QUEUE_EVERY looks for songs added in Spotify meanwhile.

Spotify's player pages say the order of execution is not guaranteed across Player calls, so
after a command the panel looks again a moment later (SETTLE_MS) rather than guessing the result.
Like the other controllers, anything that talks to Spotify runs on Qt's thread pool and reports
back through a signal, and a generation number drops a result that arrives after a sign-out.

The volume slider (V1-25) sets the volume of the device Spotify plays on (PUT /me/player/volume),
not Windows' own volume. A drag makes a burst of changes, so they are rate limited the way a
router holds back a burst of routing updates: the first goes out at once, and after that only
the newest one, at most every VOLUME_SEND_MS and never two at a time.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

import shiboken6
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QHideEvent,
    QIcon,
    QImage,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyleOptionSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from fairshuffle.spotify import player
from fairshuffle.spotify.client import SpotifyClient
from fairshuffle.spotify.errors import SignInRequired, SpotifyError
from fairshuffle.ui.account import (
    UNEXPECTED,
    AccountController,
    AccountState,
    AccountStatus,
    run_in_thread_pool,
)
from fairshuffle.ui.covers import LARGE_SIZE, CoverLoader
from fairshuffle.ui.links import open_song_in_spotify
from fairshuffle.ui.spotify_logo import logo_pixmap

# How often to look while the panel is on screen: quick enough that a skip in the Spotify app
# shows within a couple of seconds, at one small read each time.
POLL_MS = 2_000
QUEUE_EVERY = 8  # looks between queue reads when nothing else asks for one (about 16 s)
SETTLE_MS = 400  # the look after a command waits this long for Spotify to carry it out
VOLUME_SEND_MS = 300  # while the slider moves, the newest volume goes out at most this often
# After a volume change Spotify can still report the old volume for a moment (it promises no
# order between Player calls). Its answer is not believed for this long, or the slider would jump
# back under the user's hand.
VOLUME_HOLD_MS = 1_500

NOT_SIGNED_IN = "Sign in to Spotify from the tray menu to see what's playing."
NEEDS_PLAYBACK_SIGN_IN = 'Pick "Allow playback control" in the tray menu to see what\'s playing.'
NOTHING_PLAYING = "Nothing is playing. Play something in the Spotify app."
SIGN_IN_AGAIN = "Spotify needs you to sign in again."

PANEL_WIDTH = 240  # pixels, beside the picker's 440-pixel list column
COVER_SIDE = 208  # the big cover: the panel's width less its margins
QUEUE_COVER = 32  # the small covers in Up next
COVER_RADIUS = 4  # Spotify's design rules: round cover corners 4 pixels on small screens
LOGO_WIDTH = 70  # the smallest the Spotify logo may be drawn (spotify_logo.MIN_WIDTH)
TICK_MS = 1_000  # the time bar moves on its own between looks
PLAY_TIP = "Play in Spotify"
PAUSE_TIP = "Pause Spotify"
NEXT_TIP = "Next song"
PREVIOUS_TIP = "Previous song"
LOGO_TIP = "Covers and songs from Spotify. Click to open the song playing now in Spotify."
VOLUME_TIP = "Volume in Spotify: {percent}%"
NO_VOLUME_TIP = "The device Spotify is playing on has its own volume control."
VOLUME_ICON = 18  # pixels across: the speaker beside the slider
VOLUME_STEP = 2  # percent for one press of an arrow key
VOLUME_PAGE = 10  # percent for Page Up or Page Down
# Previous, Play or Pause and Next are white with an outline and a dark symbol in light and dark
# mode alike (V1-17): white stands out on a dark window, and the outline keeps the button's
# shape on a light one. The colours are fixed, so they never depend on the Windows theme, where
# Qt's own media symbols came out dark on dark.
BUTTON_FILL = "#ffffff"
BUTTON_BORDER = "#767676"  # 4.5 to 1 against white, so the outline shows on a light window
BUTTON_SYMBOL = "#1a1a1a"
BUTTON_HOVER = "#ebebeb"
BUTTON_PRESSED = "#d6d6d6"
BUTTON_OFF_FILL = "#f2f2f2"  # greyed while a command runs
BUTTON_OFF_BORDER = "#bdbdbd"
BUTTON_OFF_SYMBOL = "#a3a3a3"
SMALL_BUTTON = 36  # pixels across: Previous and Next
MAIN_BUTTON = 44  # Play or Pause, a little bigger
ICON_SCALES = (1.0, 2.0, 3.0)  # a sharp symbol at 100%, 200% and 300% display scale

log = logging.getLogger(__name__)

Runner = Callable[[Callable[[], Any], Callable[[Any], None]], None]


class PanelState(Enum):
    NOT_SIGNED_IN = auto()
    NEEDS_PLAYBACK_SIGN_IN = auto()
    NOTHING_PLAYING = auto()
    PLAYING = auto()  # a song is loaded, playing or paused (is_playing says which)


@dataclass(frozen=True)
class PanelStatus:
    state: PanelState
    song: player.NowPlaying | None = field(default=None, repr=False)
    is_playing: bool = False
    progress_ms: int | None = None
    upcoming: tuple[player.NowPlaying, ...] = field(default=(), repr=False)
    message: str | None = field(default=None, repr=False)  # the last command's failure, if any
    busy: bool = False  # a command is under way; the buttons wait for it
    volume: int | None = None  # 0 to 100 on the device Spotify plays on; None when it doesn't say
    can_set_volume: bool = False  # False for a device with only its own volume buttons


class Command(Enum):
    PLAY_PAUSE = auto()
    NEXT = auto()
    PREVIOUS = auto()


@dataclass(frozen=True)
class _Seen:
    state: player.PlaybackState | None
    queue: tuple[player.NowPlaying, ...] | None  # None: not read this time, keep the last one


@dataclass(frozen=True)
class _Failed:
    message: str


class NowPlayingController(QObject):
    """Reads what Spotify plays while the panel watches, and sends its button presses."""

    status_changed = Signal(object)  # a PanelStatus

    def __init__(
        self,
        account: AccountController,
        runner: Runner = run_in_thread_pool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._account = account
        self._run = runner
        self._status = PanelStatus(PanelState.NOTHING_PLAYING)
        self._generation = 0
        self._looking = False
        self._looks = 0
        self._want_queue = True
        self._device_id: str | None = None  # where the last look found Spotify playing
        self._volume_wanted: int | None = None  # the slider's newest volume, not sent yet
        self._volume_sending = False
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(POLL_MS)
        self.poll_timer.timeout.connect(self.look)
        self.settle_timer = QTimer(self)
        self.settle_timer.setSingleShot(True)
        self.settle_timer.setInterval(SETTLE_MS)
        self.settle_timer.timeout.connect(self.look)
        self.volume_timer = QTimer(self)  # the gap between two volume changes
        self.volume_timer.setSingleShot(True)
        self.volume_timer.setInterval(VOLUME_SEND_MS)
        self.volume_timer.timeout.connect(self._send_volume)
        self.volume_hold_timer = QTimer(self)
        self.volume_hold_timer.setSingleShot(True)
        self.volume_hold_timer.setInterval(VOLUME_HOLD_MS)
        account.status_changed.connect(self._on_account_status)
        self._set(self._signed_out_status() or self._status)

    @property
    def status(self) -> PanelStatus:
        return self._status

    @property
    def watching(self) -> bool:
        return self.poll_timer.isActive()

    def watch(self, on: bool) -> None:
        """Start looking (the panel came on screen) or stop (it was hidden or closed)."""
        if on and not self.poll_timer.isActive():
            self._want_queue = True
            self.poll_timer.start()
            self.look()
        elif not on:
            self.poll_timer.stop()
            self.settle_timer.stop()

    def look(self) -> None:
        """Read Spotify's player now. Skipped while a look or a command is under way."""
        client = self._ready_client()
        if client is None or self._looking or self._status.busy:
            return
        self._looking = True
        self._looks += 1
        with_queue = self._want_queue or self._looks % QUEUE_EVERY == 0
        self._want_queue = False
        generation = self._generation
        self._run(lambda: _look(client, with_queue), lambda seen: self._seen(generation, seen))

    def press(self, command: Command) -> None:
        """A button in the panel. Ignored while another command is under way or nothing plays."""
        client = self._ready_client()
        status = self._status
        if client is None or status.busy or status.state is not PanelState.PLAYING:
            return
        playing = status.is_playing
        generation = self._generation
        self._set(_replace(status, busy=True, message=None))
        self._run(
            lambda: _send(client, command, playing),
            lambda result: self._sent(generation, result),
        )

    def set_volume(self, percent: int) -> None:
        """The volume slider moved. Ignored when nothing plays or the device has its own volume.

        The first change goes out at once. While it is under way, or within VOLUME_SEND_MS of
        it, later ones only replace the volume that goes out next, so a drag across the slider
        costs a few calls rather than one per step.
        """
        status = self._status
        ready = status.state is PanelState.PLAYING and status.can_set_volume
        if self._ready_client() is None or not ready:
            return
        percent = max(0, min(100, percent))
        self._volume_wanted = percent
        # No signal: the slider already shows it, and redrawing the panel at every step of a
        # drag would be wasted work.
        self._status = _replace(status, volume=percent)
        if not self._volume_sending and not self.volume_timer.isActive():
            self._send_volume()

    def _send_volume(self) -> None:
        client = self._ready_client()
        percent = self._volume_wanted
        if client is None or percent is None or self._volume_sending:
            return
        self._volume_wanted = None
        self._volume_sending = True
        self.volume_timer.start()
        generation, device_id = self._generation, self._device_id
        self._run(
            lambda: _send_volume(client, percent, device_id),
            lambda result: self._volume_sent(generation, result),
        )

    # Results ------------------------------------------------------------------------------------

    def _seen(self, generation: int, seen: object) -> None:
        if generation != self._generation:
            return
        self._looking = False
        if isinstance(seen, _Failed):
            if seen.message == SIGN_IN_AGAIN:
                self._set(_replace(self._status, message=seen.message))
            return  # a failed look changes nothing; the next one tries again
        if not isinstance(seen, _Seen):
            return
        state = seen.state
        if state is None or state.item is None:
            self._want_queue = True
            self._device_id = self._volume_wanted = None
            self._set(PanelStatus(PanelState.NOTHING_PLAYING, message=NOTHING_PLAYING))
            return
        device = state.device
        self._device_id = device.id if device is not None else None
        volume = device.volume_percent if device is not None else None
        if self._changing_volume():
            volume = self._status.volume  # ours is newer than what Spotify says just now
        previous = self._status.song
        if previous is None or previous.uri != state.item.uri:
            self._want_queue = seen.queue is None  # the song changed: read the queue next time
        upcoming = seen.queue if seen.queue is not None else self._status.upcoming
        self._set(
            PanelStatus(
                PanelState.PLAYING,
                song=state.item,
                is_playing=state.is_playing,
                progress_ms=state.progress_ms,
                upcoming=upcoming,
                message=self._status.message,
                volume=volume,
                can_set_volume=(
                    device is not None and device.supports_volume and not device.is_restricted
                ),
            )
        )

    def _changing_volume(self) -> bool:
        waiting = self._volume_wanted is not None or self._volume_sending
        return waiting or self.volume_hold_timer.isActive()

    def _volume_sent(self, generation: int, result: object) -> None:
        self._volume_sending = False  # whichever sign-in sent it, it is back: the next may go
        if generation == self._generation:
            if isinstance(result, _Failed):
                # Say why, drop what was waiting and read the real volume back for the slider.
                self._volume_wanted = None
                self.volume_hold_timer.stop()
                self._set(_replace(self._status, message=result.message))
                self.settle_timer.start()
                return
            self.volume_hold_timer.start()
            if self._status.message is not None:
                self._set(_replace(self._status, message=None))
        if self._volume_wanted is not None and not self.volume_timer.isActive():
            self._send_volume()

    def _sent(self, generation: int, result: object) -> None:
        if generation != self._generation:
            return
        message = result.message if isinstance(result, _Failed) else None
        self._set(_replace(self._status, busy=False, message=message))
        self._want_queue = True
        self.settle_timer.start()

    # Sign-in --------------------------------------------------------------------------------------

    def _ready_client(self) -> SpotifyClient | None:
        client = self._account.client
        account = self._account.status
        if client is None or account.state is not AccountState.SIGNED_IN or not account.playback:
            return None
        return client

    def _signed_out_status(self) -> PanelStatus | None:
        account = self._account.status
        if self._account.client is None or account.state is not AccountState.SIGNED_IN:
            return PanelStatus(PanelState.NOT_SIGNED_IN, message=NOT_SIGNED_IN)
        if not account.playback:
            return PanelStatus(PanelState.NEEDS_PLAYBACK_SIGN_IN, message=NEEDS_PLAYBACK_SIGN_IN)
        return None

    def _on_account_status(self, _status: AccountStatus) -> None:
        self._generation += 1  # anything under way belongs to the old sign-in
        self._looking = False
        self.settle_timer.stop()
        # A volume change still on its way keeps _volume_sending until it is back, so the next
        # one can't overtake it even when the account only changed, not signed out.
        self._device_id = self._volume_wanted = None
        self.volume_timer.stop()
        self.volume_hold_timer.stop()
        signed_out = self._signed_out_status()
        if signed_out is not None:
            self._set(signed_out)
            return
        self._want_queue = True
        self._set(PanelStatus(PanelState.NOTHING_PLAYING))
        if self.watching:
            self.look()

    def _set(self, status: PanelStatus) -> None:
        self._status = status
        self.status_changed.emit(status)


class ElidedLabel(QLabel):
    """One line of text that ends in an ellipsis when it doesn't fit, with the whole text in a
    tooltip, so a long song title never widens the panel."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self.setAccessibleName(text)
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, self.width())
        self.setText(shown)
        self.setToolTip(self._full if shown != self._full else "")


class NowPlayingPanel(QWidget):
    """The panel: cover, title, artist, a time bar, three buttons, a volume slider and Up next.

    It looks at Spotify only while it is on screen: shown, it tells the controller to watch;
    hidden (or its window hidden or minimised), to stop.
    """

    def __init__(
        self,
        controller: NowPlayingController,
        parent: QWidget | None = None,
        covers: CoverLoader | None = None,
        small_covers: CoverLoader | None = None,
        open_song: Callable[[str], bool] = open_song_in_spotify,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._open_song = open_song
        self.covers = CoverLoader(parent=self, size=LARGE_SIZE) if covers is None else covers
        self.small_covers = CoverLoader(parent=self) if small_covers is None else small_covers
        self._status = controller.status
        self._progress = 0
        self.setFixedWidth(PANEL_WIDTH)
        self.setAccessibleName("Now playing")

        self.heading = QLabel("Now playing")
        heading_font = QFont(self.heading.font())
        heading_font.setPointSizeF(heading_font.pointSizeF() * 1.25)
        heading_font.setWeight(QFont.Weight.DemiBold)
        self.heading.setFont(heading_font)

        self.cover = QLabel()
        self.cover.setFixedSize(COVER_SIDE, COVER_SIDE)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setAccessibleName("Cover")
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)

        self.title = ElidedLabel()
        title_font = QFont(self.title.font())
        title_font.setPointSizeF(title_font.pointSizeF() * 1.1)
        title_font.setWeight(QFont.Weight.DemiBold)
        self.title.setFont(title_font)
        self.artist = ElidedLabel()

        self.time_bar = QProgressBar()
        self.time_bar.setTextVisible(False)
        self.time_bar.setMaximumHeight(6)
        self.time_bar.setAccessibleName("Time in the song")
        self.elapsed = QLabel()
        self.length = QLabel()
        times = QHBoxLayout()
        times.setContentsMargins(0, 0, 0, 0)
        times.addWidget(self.elapsed)
        times.addStretch()
        times.addWidget(self.length)
        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(TICK_MS)
        self.tick_timer.timeout.connect(self._tick)

        self.previous_button = self._button(Symbol.PREVIOUS, PREVIOUS_TIP, SMALL_BUTTON)
        self.play_button = self._button(Symbol.PLAY, PLAY_TIP, MAIN_BUTTON)
        # Drawn once: the Play or Pause button swaps between the two on every look.
        self._play_icon = self.play_button.icon()
        self._pause_icon = control_icon(Symbol.PAUSE, MAIN_BUTTON // 2)
        self.next_button = self._button(Symbol.NEXT, NEXT_TIP, SMALL_BUTTON)
        self.previous_button.clicked.connect(lambda: controller.press(Command.PREVIOUS))
        self.play_button.clicked.connect(lambda: controller.press(Command.PLAY_PAUSE))
        self.next_button.clicked.connect(lambda: controller.press(Command.NEXT))
        self.controls = QWidget()  # hidden with the song when nothing plays
        controls = QHBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.addStretch()
        controls.addWidget(self.previous_button)
        controls.addWidget(self.play_button)
        controls.addWidget(self.next_button)
        controls.addStretch()

        self.volume_icon = QLabel()
        self.volume_icon.setFixedSize(VOLUME_ICON, VOLUME_ICON)
        self.volume_slider = VolumeSlider()
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setSingleStep(VOLUME_STEP)
        self.volume_slider.setPageStep(VOLUME_PAGE)
        self.volume_slider.setAccessibleName("Volume")
        self.volume_slider.valueChanged.connect(self._volume_moved)
        self.volume_row = QWidget()  # hidden with the song when nothing plays
        volume = QHBoxLayout(self.volume_row)
        volume.setContentsMargins(0, 0, 0, 0)
        volume.setSpacing(8)
        volume.addWidget(self.volume_icon)
        volume.addWidget(self.volume_slider, stretch=1)

        self.up_next = QLabel("Up next")
        up_next_font = QFont(self.up_next.font())
        up_next_font.setWeight(QFont.Weight.DemiBold)
        self.up_next.setFont(up_next_font)
        self.queue_list = QListWidget()
        self.queue_list.setIconSize(QSize(QUEUE_COVER, QUEUE_COVER))
        self.queue_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.queue_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.queue_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.queue_list.setFrameShape(QListWidget.Shape.NoFrame)
        self.queue_list.setStyleSheet("QListWidget { background: transparent; }")
        self.queue_list.setAccessibleName("Up next")

        # Spotify's design rules: cover art carries the full Spotify logo and links back.
        self.spotify_logo = QToolButton()
        self.spotify_logo.setAutoRaise(True)
        self.spotify_logo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spotify_logo.setToolTip(LOGO_TIP)
        self.spotify_logo.setAccessibleName("Open the song in Spotify")
        self.spotify_logo.clicked.connect(self.open_song)
        self._draw_logo()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(6)
        layout.addWidget(self.heading)
        layout.addWidget(self.cover)
        layout.addWidget(self.message)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(self.title)
        names.addWidget(self.artist)
        layout.addLayout(names)
        layout.addWidget(self.time_bar)
        layout.addLayout(times)
        layout.addWidget(self.controls)
        layout.addWidget(self.volume_row)
        layout.addWidget(self.up_next)
        layout.addWidget(self.queue_list, stretch=1)
        layout.addWidget(self.spotify_logo, alignment=Qt.AlignmentFlag.AlignRight)

        self.covers.cover_ready.connect(lambda _url: self._draw_cover())
        self.small_covers.cover_ready.connect(lambda _url: self._fill_queue_covers())
        controller.status_changed.connect(self.show_status)
        self.show_status(controller.status)

    def _button(self, symbol: Symbol, tip: str, side: int) -> QToolButton:
        """A round white button with an outline and a dark symbol (V1-17)."""
        button = QToolButton()
        button.setIcon(control_icon(symbol, side // 2))
        button.setIconSize(QSize(side // 2, side // 2))
        button.setFixedSize(side, side)
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(button_style(side))
        return button

    # Shown on screen or not ---------------------------------------------------------------------

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._controller.watch(True)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        # At quit Qt can hide the panel after its timer or the controller's are already gone.
        if shiboken6.isValid(self.tick_timer):
            self.tick_timer.stop()
        with contextlib.suppress(RuntimeError):  # the controller's C++ side went first
            self._controller.watch(False)

    # What the controller reports ------------------------------------------------------------------

    def show_status(self, status: PanelStatus) -> None:
        self._status = status
        song = status.song if status.state is PanelState.PLAYING else None
        has_song = song is not None
        shown_with_song = (
            self.cover,
            self.title,
            self.artist,
            self.time_bar,
            self.controls,
            self.volume_row,
        )
        for widget in shown_with_song:
            widget.setVisible(has_song)
        self.elapsed.setVisible(has_song)
        self.length.setVisible(has_song)
        self.message.setText(status.message or "")
        self.message.setVisible(bool(status.message))
        ready = has_song and not status.busy
        for button in (self.previous_button, self.play_button, self.next_button):
            button.setEnabled(ready)
        playing = has_song and status.is_playing
        tip = PAUSE_TIP if playing else PLAY_TIP
        self.play_button.setIcon(self._pause_icon if playing else self._play_icon)
        self.play_button.setToolTip(tip)
        self.play_button.setAccessibleName(tip)
        self.spotify_logo.setEnabled(has_song and song is not None and song.uri is not None)
        self.volume_slider.setEnabled(has_song and status.can_set_volume)
        # Not while the handle is held: Spotify's answer must not pull it from under the mouse.
        if status.volume is not None and not self.volume_slider.isSliderDown():
            with QSignalBlocker(self.volume_slider):  # Spotify's volume, not a change of ours
                self.volume_slider.setValue(status.volume)
        self._show_volume()
        if song is not None:
            self.title.set_full_text(song.title)
            self.artist.set_full_text(song.artists)
            self._progress = status.progress_ms or 0
            self._show_time()
            self._draw_cover()
        if playing and self.isVisible():
            self.tick_timer.start()
        else:
            self.tick_timer.stop()
        self._fill_queue(status.upcoming if has_song else ())

    def open_song(self) -> None:
        song = self._status.song
        if song is not None and song.uri is not None:
            self._open_song(song.uri)

    def _volume_moved(self, percent: int) -> None:
        self._controller.set_volume(percent)
        self._show_volume()

    def _show_volume(self) -> None:
        """The slider's tooltip and the speaker beside it, crossed out at 0."""
        percent = self.volume_slider.value()
        enabled = self.volume_slider.isEnabled()
        tip = VOLUME_TIP.format(percent=percent) if enabled else NO_VOLUME_TIP
        self.volume_slider.setToolTip(tip)
        self.volume_slider.setAccessibleDescription(tip)
        self.volume_icon.setToolTip(tip)
        group = QPalette.ColorGroup.Active if enabled else QPalette.ColorGroup.Disabled
        colour = self.palette().color(group, QPalette.ColorRole.WindowText)
        ratio = self.devicePixelRatioF()
        self.volume_icon.setPixmap(speaker_pixmap(VOLUME_ICON, ratio, colour, muted=percent == 0))

    def _tick(self) -> None:
        self._progress += TICK_MS
        self._show_time()

    def _show_time(self) -> None:
        song = self._status.song
        length = song.duration_ms if song is not None else None
        if length:
            self._progress = min(self._progress, length)
            self.time_bar.setRange(0, length)
            self.time_bar.setValue(self._progress)
        else:
            self.time_bar.setRange(0, 1)
            self.time_bar.setValue(0)
        self.elapsed.setText(minutes(self._progress))
        self.length.setText(minutes(length) if length else "")

    def _draw_cover(self) -> None:
        song = self._status.song
        image = self.covers.cover(song.image_url) if song is not None else None
        self.cover.setPixmap(rounded(image, COVER_SIDE, self.devicePixelRatioF()))

    def _fill_queue(self, upcoming: tuple[player.NowPlaying, ...]) -> None:
        self.queue_list.clear()
        for song in upcoming:
            item = QListWidgetItem(f"{song.title}\n{song.artists}")
            item.setData(Qt.ItemDataRole.UserRole, song.image_url)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{song.title}, {song.artists}")
            self.queue_list.addItem(item)
        self.up_next.setVisible(bool(upcoming))
        self._fill_queue_covers()

    def _fill_queue_covers(self) -> None:
        ratio = self.devicePixelRatioF()
        for row in range(self.queue_list.count()):
            item = self.queue_list.item(row)
            url = item.data(Qt.ItemDataRole.UserRole)
            image = self.small_covers.cover(url if isinstance(url, str) else None)
            item.setIcon(QIcon(rounded(image, QUEUE_COVER, ratio)))

    def _draw_logo(self) -> None:
        """The black logo on a light window, the white one on a dark window, as Spotify asks."""
        dark = self.palette().color(self.backgroundRole()).lightness() < 128
        pixmap = logo_pixmap(LOGO_WIDTH, white=dark, device_pixel_ratio=self.devicePixelRatioF())
        self.spotify_logo.setIcon(pixmap)
        self.spotify_logo.setIconSize(pixmap.deviceIndependentSize().toSize())

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            self._draw_logo()
            self._show_volume()


class VolumeSlider(QSlider):
    """A slider that goes to where it is clicked, as volume sliders do. Qt's own only moves one
    page step toward a click on the track."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() is Qt.MouseButton.LeftButton:
            option = QStyleOptionSlider()
            self.initStyleOption(option)
            handle = self.style().subControlRect(
                QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self
            )
            if not handle.contains(event.position().toPoint()):
                # Put the middle of the handle under the mouse; Qt then starts a drag from there.
                span = self.width() - handle.width()
                x = round(event.position().x() - handle.width() / 2)
                self.setValue(
                    QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), x, span)
                )
        super().mousePressEvent(event)


def speaker_pixmap(side: int, scale: float, colour: QColor, *, muted: bool) -> QPixmap:
    """A speaker in colour on a clear background, with sound waves, or a cross when muted."""
    pixmap = QPixmap(round(side * scale), round(side * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    body = QPainterPath()
    body.addPolygon(
        QPolygonF(
            [
                QPointF(side * 0.08, side * 0.36),
                QPointF(side * 0.26, side * 0.36),
                QPointF(side * 0.48, side * 0.16),
                QPointF(side * 0.48, side * 0.84),
                QPointF(side * 0.26, side * 0.64),
                QPointF(side * 0.08, side * 0.64),
                QPointF(side * 0.08, side * 0.36),
            ]
        )
    )
    painter.fillPath(body, colour)
    pen = QPen(colour, side * 0.09)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    if muted:
        left, right, top, bottom = side * 0.64, side * 0.9, side * 0.37, side * 0.63
        painter.drawLine(QPointF(left, top), QPointF(right, bottom))
        painter.drawLine(QPointF(left, bottom), QPointF(right, top))
    else:
        for radius in (side * 0.16, side * 0.32):  # two arcs opening to the right
            box = QRectF(side * 0.5 - radius, side * 0.5 - radius, radius * 2, radius * 2)
            painter.drawArc(box, -45 * 16, 90 * 16)
    painter.end()
    return pixmap


class Symbol(Enum):
    """What a playback button shows."""

    PLAY = auto()
    PAUSE = auto()
    NEXT = auto()
    PREVIOUS = auto()


def button_style(side: int) -> str:
    """The style sheet of one round playback button, side pixels across. The focus ring is a
    thicker dark outline, so the button the keyboard is on shows on the white fill."""
    return (
        f"QToolButton {{ background-color: {BUTTON_FILL}; border: 1px solid {BUTTON_BORDER};"
        f" border-radius: {side // 2}px; }}"
        f"QToolButton:hover {{ background-color: {BUTTON_HOVER}; }}"
        f"QToolButton:pressed {{ background-color: {BUTTON_PRESSED}; }}"
        f"QToolButton:focus {{ border: 2px solid {BUTTON_SYMBOL}; }}"
        f"QToolButton:disabled {{ background-color: {BUTTON_OFF_FILL};"
        f" border: 1px solid {BUTTON_OFF_BORDER}; }}"
    )


def control_icon(symbol: Symbol, side: int) -> QIcon:
    """The symbol as an icon side pixels across: dark, and grey for a greyed button. Drawn here
    rather than taken from the Windows style, so it looks the same in light and dark mode."""
    icon = QIcon()
    for scale in ICON_SCALES:
        icon.addPixmap(symbol_pixmap(symbol, side, scale, BUTTON_SYMBOL), QIcon.Mode.Normal)
        icon.addPixmap(symbol_pixmap(symbol, side, scale, BUTTON_OFF_SYMBOL), QIcon.Mode.Disabled)
    return icon


def symbol_pixmap(symbol: Symbol, side: int, scale: float, colour: str) -> QPixmap:
    """One playback symbol in colour on a clear background."""
    pixmap = QPixmap(round(side * scale), round(side * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.fillPath(symbol_path(symbol, side), QColor(colour))
    painter.end()
    return pixmap


def symbol_path(symbol: Symbol, side: float) -> QPainterPath:
    """The outline of a symbol in a square side across: a triangle for Play, two bars for Pause,
    a triangle running into a bar for Next, and its mirror image for Previous."""
    path = QPainterPath()
    top, bottom, middle = side * 0.18, side * 0.82, side * 0.5
    if symbol is Symbol.PAUSE:
        bar = side * 0.2
        path.addRoundedRect(QRectF(side * 0.22, top, bar, bottom - top), 1, 1)
        path.addRoundedRect(QRectF(side * 0.58, top, bar, bottom - top), 1, 1)
        return path
    if symbol is Symbol.PLAY:  # set a little right of centre, where a triangle looks centred
        path.addPolygon(_triangle(side * 0.27, side * 0.85, top, bottom, middle))
        return path
    bar = side * 0.14
    if symbol is Symbol.NEXT:
        path.addPolygon(_triangle(side * 0.14, side * 0.68, top, bottom, middle))
        path.addRect(QRectF(side * 0.72, top, bar, bottom - top))
    else:
        path.addPolygon(_triangle(side * 0.86, side * 0.32, top, bottom, middle))
        path.addRect(QRectF(side * 0.14, top, bar, bottom - top))
    return path


def _triangle(base_x: float, tip_x: float, top: float, bottom: float, middle: float) -> QPolygonF:
    """A triangle with an upright side at base_x and its point at tip_x, closed."""
    return QPolygonF(
        [
            QPointF(base_x, top),
            QPointF(base_x, bottom),
            QPointF(tip_x, middle),
            QPointF(base_x, top),
        ]
    )


def minutes(ms: int | None) -> str:
    """3:41 for 221,000 ms; 1:02:05 past an hour (a long podcast episode)."""
    seconds = max(0, (ms or 0) // 1000)
    hours, rest = divmod(seconds, 3600)
    if hours:
        return f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
    return f"{rest // 60}:{rest % 60:02d}"


def rounded(image: QImage | None, side: int, ratio: float) -> QPixmap:
    """The cover shrunk to fit side by side pixels with 4-pixel corners, never cropped; a plain
    grey square while it loads or when there is none."""
    pixmap = QPixmap(round(side * ratio), round(side * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if image is None or image.isNull():
        path = QPainterPath()
        path.addRoundedRect(0, 0, side, side, COVER_RADIUS, COVER_RADIUS)
        painter.fillPath(path, Qt.GlobalColor.lightGray)
    else:
        scaled = image.scaled(
            round(side * ratio),
            round(side * ratio),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        width, height = scaled.width() / ratio, scaled.height() / ratio
        x, y = (side - width) / 2, (side - height) / 2
        path = QPainterPath()
        path.addRoundedRect(x, y, width, height, COVER_RADIUS, COVER_RADIUS)
        painter.setClipPath(path)
        painter.drawImage(QRectF(x, y, width, height), scaled)
    painter.end()
    return pixmap


def _replace(status: PanelStatus, **changes: Any) -> PanelStatus:
    values = {name: getattr(status, name) for name in PanelStatus.__dataclass_fields__}
    values.update(changes)
    return PanelStatus(**values)


def _look(client: SpotifyClient, with_queue: bool) -> object:
    """On the worker: the player state, and the queue when asked for."""

    def work() -> _Seen:
        state = player.playback_state(client)
        upcoming = None
        if with_queue and state is not None and state.item is not None:
            upcoming = player.queue(client).upcoming
        return _Seen(state, upcoming)

    return _guarded(work)


def _send(client: SpotifyClient, command: Command, playing: bool) -> object:
    """On the worker: one button press, sent to the device Spotify is playing on."""

    def work() -> None:
        device = player.controllable_device(client)
        if command is Command.PLAY_PAUSE:
            (player.pause if playing else player.resume)(client, device.id)
        elif command is Command.NEXT:
            player.next_track(client, device.id)
        else:
            player.previous_track(client, device.id)

    return _guarded(work)


def _send_volume(client: SpotifyClient, percent: int, device_id: str | None) -> object:
    """On the worker: the slider's volume, for the device the last look saw (the one whose
    volume the slider shows). No device ID means the device Spotify is active on."""
    return _guarded(lambda: player.set_volume(client, percent, device_id))


def _guarded(work: Callable[[], object]) -> object:
    """Run work on the worker; a Spotify error becomes its message, anything else a fixed one."""
    try:
        return work()
    except SignInRequired:
        return _Failed(SIGN_IN_AGAIN)
    except SpotifyError as error:
        return _Failed(str(error))
    except Exception as error:  # a bug of ours: logged by class only, never with data
        log.error("Now playing failed (%s)", type(error).__name__)
        return _Failed(UNEXPECTED)
