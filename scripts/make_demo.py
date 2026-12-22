"""Draws the README's demo video, docs/screenshots/demo.gif, from the real picker window.

    uv run --group docs python scripts/make_demo.py

The story: play a playlist, turn on True Shuffle and see the songs up next change to a fair random
order, then, briefly, Shuffle the playlist itself. It is drawn like the screenshots (P8-5, make_screenshots.py): the
playlists, songs and covers are made up, nothing signs in, calls Spotify or shows the desktop, and
the mouse pointer is painted on. Every song starts with its place in the playlist, so the change
from 1, 2, 3 to a random order is easy to see. The random order is dealt by FairShuffle's own
shuffle engine from a fixed seed, so every run draws the same film; the app itself deals from the
system's secure random numbers.

Run it on Windows for the look the app has there. The size is the same on every PC, whatever its
display scale.
"""

from __future__ import annotations

import os
import sys
import time
from random import Random

# Before Qt starts: one and a half times normal size on every PC, whatever Windows is set to.
os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
os.environ["QT_SCALE_FACTOR"] = "1.5"
os.environ["QT_FONT_DPI"] = "96"

from make_screenshots import (
    COVER_COLOURS,
    OUT,
    ROOT,
    NoBackups,
    StandInAccount,
    ignore_saved_settings,
    made_up_playlists,
    run_now,
    to_pillow,
)
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QApplication, QWidget

from fairshuffle.app import create_application
from fairshuffle.shuffle.engine import shuffled
from fairshuffle.shuffle.runner import Mode, Outcome, Result
from fairshuffle.spotify.models import Playlist
from fairshuffle.spotify.player import NowPlaying
from fairshuffle.storage.settings import Theme
from fairshuffle.ui import playlists as playlists_module
from fairshuffle.ui.covers import LARGE_SIZE, CoverLoader
from fairshuffle.ui.now_playing import (
    NOTHING_PLAYING,
    NowPlayingController,
    NowPlayingPanel,
    PanelState,
    PanelStatus,
)
from fairshuffle.ui.picker import PlaylistPicker
from fairshuffle.ui.play import PlayController, PlayFinished
from fairshuffle.ui.playlists import PlaylistController
from fairshuffle.ui.shuffle import Action, Finished, Progress
from fairshuffle.ui.theme import ThemeController
from fairshuffle.ui.true_shuffle import ToggleState, ToggleStatus, TrueShuffleController

SCALE = 1.5
WINDOW = (681, 690)  # the picker with its now playing panel, tall enough for five songs up next
MARGIN = 24
CAPTION = 76  # the strip above the window that says what is happening
BACKDROP = QColor("#31415e")
FRAME_MS = 40  # 25 pictures a second while something moves
MOVE_FRAMES = 16
UP_NEXT = 5
DEAL = 7  # the seed of the order shown
# Made-up songs, one for each place in the 60-song playlist: a first and a second word.
FIRST = ("Paper", "Midnight", "Golden", "Distant", "Velvet", "Silver", "Quiet", "Electric")
SECOND = ("Lanterns", "Avenue", "Harbor", "Skyline", "Static", "Meadow", "Signals")
SONG_COVERS = "https://i.scdn.co/image/song"  # the only host CoverLoader takes a link to
ARTISTS = ("Nova Reyes", "Glass Harbor", "The Quiet Hours", "Mara Fields", "Juniper Lane")


def song(place: int) -> NowPlaying:
    """The made-up song at place (from 1) in the playlist, its number in front of its title."""
    title = f"{FIRST[place % len(FIRST)]} {SECOND[place % len(SECOND)]}"
    return NowPlaying(
        uri=None,
        title=f"{place}. {title}",
        artists=ARTISTS[place % len(ARTISTS)],
        image_url=f"{SONG_COVERS}{place}",  # never fetched: see song_cover
        duration_ms=170_000 + place * 1_700,
    )


def disc(back: QColor, front: QColor) -> QImage:
    """A made-up cover: a disc on a plain square. Two flat colours stay smooth in a GIF's 256,
    where a gradient turns into stripes. Never real cover art."""
    image = QImage(240, 240, QImage.Format.Format_RGB32)
    image.fill(back)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(front)
    painter.drawEllipse(QPointF(150, 150), 100, 100)
    painter.end()
    return image


def song_cover(url: str) -> QImage:
    hue = int(url.removeprefix(SONG_COVERS)) * 67 % 360
    return disc(QColor.fromHsv(hue, 170, 120), QColor.fromHsv((hue + 40) % 360, 150, 225))


def playlist_cover(url: str) -> QImage:
    front, back = COVER_COLOURS[(int(url.rpartition("madeup")[2]) - 1) % len(COVER_COLOURS)]
    return disc(QColor(back), QColor(front))


class StillPanel(NowPlayingController):
    """The now playing panel's controller, told what to show; it never asks Spotify."""

    def watch(self, on: bool) -> None:
        pass

    def show_nothing(self) -> None:
        self._set(PanelStatus(PanelState.NOTHING_PLAYING, message=NOTHING_PLAYING))

    def show(self, order: list[int], at: int, seconds: int) -> None:
        """The song at order[at], seconds in, with the next few of order after it."""
        self._set(
            PanelStatus(
                PanelState.PLAYING,
                song=song(order[at]),
                is_playing=True,
                progress_ms=seconds * 1000,
                upcoming=tuple(song(place) for place in order[at + 1 : at + 1 + UP_NEXT]),
            )
        )


class Film:
    """Collects the frames: the window as it is now, the caption above it and the pointer."""

    def __init__(self, window: QWidget) -> None:
        self.window = window
        self.frames: list[tuple[Image.Image, int]] = []
        self.pointer = QPointF(WINDOW[0] * 0.55, WINDOW[1] * 0.75)
        self.title = ""
        self.detail = ""

    def say(self, title: str, detail: str = "") -> None:
        self.title, self.detail = title, detail

    def hold(self, ms: int) -> None:
        self._add(self._still(), ms)

    def move_to(self, x: float, y: float) -> None:
        """Slide the pointer to a place in the window, slowing down at the end."""
        start, end = self.pointer, QPointF(x, y)
        still = self._still()
        for step in range(1, MOVE_FRAMES + 1):
            eased = 1 - (1 - step / MOVE_FRAMES) ** 3
            self.pointer = start + (end - start) * eased
            self._add(still, FRAME_MS)

    def move_to_widget(self, widget: QWidget) -> None:
        middle = widget.mapTo(self.window, widget.rect().center())
        self.move_to(middle.x(), middle.y())

    def click(self) -> None:
        """A ring that spreads from the pointer, so a click can be seen."""
        still = self._still()
        for ring in (6, 11, 16, 20):
            self._add(still, FRAME_MS + 10, ring)

    def _still(self) -> QImage:
        """The backdrop, caption and window, without the pointer."""
        QApplication.processEvents()
        width, height = self.window.width(), self.window.height()
        size = (width + 2 * MARGIN, height + CAPTION + MARGIN)
        out = QImage(round(size[0] * SCALE), round(size[1] * SCALE), QImage.Format.Format_RGB32)
        out.setDevicePixelRatio(SCALE)
        out.fill(BACKDROP)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.window.font())
        font.setPixelSize(22)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(QRect(MARGIN, 10, width, 30), left, self.title)
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor("#d3dcec"))
        painter.drawText(QRect(MARGIN, 40, width, 24), left, self.detail)
        rounded = QPainterPath()
        rounded.addRoundedRect(QRectF(MARGIN, CAPTION, width, height), 8, 8)
        painter.setClipPath(rounded)
        painter.drawPixmap(QPoint(MARGIN, CAPTION), self.window.grab())
        painter.end()
        return out

    def _add(self, still: QImage, ms: int, ring: int = 0) -> None:
        out = still.copy()
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(self.pointer + QPointF(MARGIN, CAPTION))
        if ring:
            painter.setPen(QPen(QColor("#ffffff"), 2.5))
            painter.drawEllipse(QPointF(0, 0), ring, ring)
        arrow = QPolygonF(
            [QPointF(*point) for point in ((0, 0), (0, 18), (4.5, 14), (7.5, 21), (10.5, 19.7))]
            + [QPointF(*point) for point in ((7.6, 13), (13.4, 13))]
        )
        painter.setPen(QPen(QColor("#111111"), 1.2))
        painter.setBrush(QColor("#ffffff"))
        painter.drawPolygon(arrow)
        painter.end()
        self.frames.append((to_pillow(out), ms))

    def save(self, name: str) -> None:
        """One set of 256 colours for the whole film and no dithering, so what doesn't move is
        the same in every frame and the file stays small."""
        pictures = [picture for picture, _ in self.frames]
        sample = pictures[:: max(1, len(pictures) // 12)]
        sheet = Image.new("RGB", (pictures[0].width, pictures[0].height * len(sample)))
        for row, picture in enumerate(sample):
            sheet.paste(picture, (0, row * picture.height))
        palette = sheet.quantize(256, method=Image.Quantize.MEDIANCUT)
        flat = [p.quantize(palette=palette, dither=Image.Dither.NONE) for p in pictures]
        path = OUT / name
        flat[0].save(
            path,
            save_all=True,
            append_images=flat[1:],
            duration=[ms for _, ms in self.frames],
            loop=0,
            optimize=False,
        )
        seconds = sum(ms for _, ms in self.frames) / 1000
        size = path.stat().st_size / 1_000_000
        print(f"wrote {path.relative_to(ROOT)}: {seconds:.0f} seconds, {size:.1f} MB")


def play_out(film: Film, panel: NowPlayingPanel, start: int, end: int) -> None:
    """The song's time bar runs ahead from start to end seconds in a second or so."""
    frames = 20
    for step in range(1, frames + 1):
        panel._progress = 1000 * (start + (end - start) * step // frames)  # noqa: SLF001
        panel._show_time()  # noqa: SLF001
        film.hold(60)


def main() -> int:
    app = create_application()
    ignore_saved_settings(Theme.DARK)
    if sys.platform == "win32":
        app.setStyle("windows11")

    shown = made_up_playlists()
    road_trip: Playlist = shown[0]
    playlists_module.user_id = lambda _client: "example"  # type: ignore[assignment]
    playlists_module.list_editable_playlists = lambda _client, _owner: list(shown)  # type: ignore[assignment]
    account = StandInAccount()
    lists = PlaylistController(account, runner=run_now)  # type: ignore[arg-type]
    shuffles = NoBackups(account, runner=run_now)  # type: ignore[arg-type]
    toggle = TrueShuffleController(account, runner=run_now)  # type: ignore[arg-type]
    play = PlayController(account, toggle, runner=run_now)  # type: ignore[arg-type]
    playing = StillPanel(account)  # type: ignore[arg-type]
    panel = NowPlayingPanel(
        playing,
        covers=CoverLoader(runner=run_now, fetch=song_cover, size=LARGE_SIZE),
        small_covers=CoverLoader(runner=run_now, fetch=song_cover),
    )
    for place in range(1, 61):  # fetched before the film starts, so no cover pops in late
        panel.covers.cover(song(place).image_url)
        panel.small_covers.cover(song(place).image_url)
    panel.tick_timer.setInterval(3_600_000)  # the time bar moves only when the film says so
    picker = PlaylistPicker(
        account,  # type: ignore[arg-type]
        lists,
        shuffles,
        covers=CoverLoader(runner=run_now, fetch=playlist_cover),
        true_shuffle=toggle,
        now_playing=playing,
        now_playing_panel=panel,
        check_for_updates=lambda: None,  # shows the button; it asks nobody
        play=play,
        theme=ThemeController(),
    )
    playing.show_nothing()
    lists.refresh()
    picker.resize(*WINDOW)
    picker.show()
    picker.list.setFocus()
    picker.list.setCurrentIndex(picker.filtered.index(0, 0))
    QApplication.processEvents()
    film = Film(picker)

    # 1. Play a playlist: it plays in its saved order.
    film.say("Play one of your playlists", "Here, or in the Spotify app as usual.")
    film.hold(1500)
    row = picker.list.visualRect(picker.filtered.index(0, 0))
    button = picker.rows.play_rect(row).center()
    spot = picker.list.viewport().mapTo(picker, button)
    film.move_to(spot.x(), spot.y())
    picker._hover_play(button)  # noqa: SLF001
    film.click()
    in_order = list(range(1, 61))
    play._set_starting(road_trip)  # noqa: SLF001
    film.hold(600)
    play._set_starting(None)  # noqa: SLF001
    picker.show_played(PlayFinished(road_trip, fair=False))
    playing.show(in_order, 0, 0)
    film.say("Play one of your playlists", "It plays in its saved order: 1, 2, 3, 4, 5, 6.")
    film.hold(2400)

    card = picker.true_shuffle
    if card is None:
        raise SystemExit("The picker has no True Shuffle card")
    # 2. True Shuffle: Up next turns random, and follows once the song playing now ends.
    film.say("Turn on True Shuffle", "One switch, here or in the tray menu.")
    film.hold(700)
    picker._hover_play(None)  # noqa: SLF001
    film.move_to_widget(card.switch)
    film.click()
    # The film shows the order the moment the switch turns on (Derek, V1-22). In the app Up next
    # follows Spotify, which gets the fair order when the song playing now ends (V1-5, V1-12).
    fair = shuffled(in_order[1:], Random(DEAL))  # noqa: S311  # a film, not a real shuffle
    toggle._set(ToggleStatus(ToggleState.ON))  # noqa: SLF001
    playing.show([in_order[0], *fair], 0, 0)
    film.say("Turn on True Shuffle", "The songs up next are in a fair random order.")
    film.hold(2600)
    film.say("Turn on True Shuffle", "The song playing now carries on to its end first.")
    play_out(film, panel, 0, 171)
    playing.show(fair, 0, 0)
    film.say("Every song is equally likely to be next", "The playlist itself is not changed.")
    film.hold(3200)
    film.say("Next follows the fair order", "In Spotify too, on any of your devices.")
    film.move_to_widget(panel.next_button)
    for at in (1, 2):
        film.click()
        playing.show(fair, at, 0)
        film.hold(1200)

    # 3. Briefly: Shuffle, which writes a new order into the playlist.
    film.say("Or shuffle the playlist itself", "Shuffle saves a new random order in Spotify.")
    film.move_to_widget(picker.shuffle_button)
    film.click()
    started = time.monotonic()
    for done in range(0, 60, 6):
        progress = Progress(Action.SHUFFLE, road_trip, done, 59, started - done * 0.34)
        shuffles._running = progress  # noqa: SLF001
        picker.show_running(progress)
        film.hold(110)
    shuffles._running = None  # noqa: SLF001
    picker.show_running(None)
    picker.show_finished(
        Finished(Action.SHUFFLE, road_trip, Mode.KEEP_ORDER, Outcome(Result.DONE, changed=True))
    )
    film.say("Or shuffle the playlist itself", "Undo puts the old order back.")
    film.hold(3000)
    film.save("demo.gif")
    picker.hide()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
