"""Draws the docs' screenshots from the real windows, with made-up data (#48).

    uv run --group docs python scripts/make_screenshots.py

Nothing here signs in or calls Spotify: a stand-in account says "Signed in as Alex Example",
the playlists are invented and their covers are plain colour gradients drawn here, so no personal
data or real cover art can reach the pictures. Only FairShuffle's own
widgets are drawn (never the desktop), into docs/screenshots/. On Windows the windows use Qt's
windows11 style, as the app does; elsewhere Qt's portable Fusion style.

make_demo.py draws the README's demo video with the same stand-ins.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # draw without a screen

from PIL import Image
from PySide6.QtCore import QObject, QPoint, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QWidget

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fairshuffle.app import create_application  # noqa: E402
from fairshuffle.shuffle.runner import Mode, Outcome, Result  # noqa: E402
from fairshuffle.spotify.models import Playlist  # noqa: E402
from fairshuffle.storage import settings  # noqa: E402
from fairshuffle.storage.settings import Settings, Theme  # noqa: E402
from fairshuffle.storage.startup import StartWithWindows  # noqa: E402
from fairshuffle.ui import playlists as playlists_module  # noqa: E402
from fairshuffle.ui.account import AccountState, AccountStatus  # noqa: E402
from fairshuffle.ui.covers import CoverLoader  # noqa: E402
from fairshuffle.ui.picker import PlaylistPicker  # noqa: E402
from fairshuffle.ui.play import PlayController  # noqa: E402
from fairshuffle.ui.playlists import PlaylistController  # noqa: E402
from fairshuffle.ui.settings_window import SettingsWindow  # noqa: E402
from fairshuffle.ui.setup_window import SetupWindow  # noqa: E402
from fairshuffle.ui.shuffle import Action, Finished, Progress, ShuffleController  # noqa: E402
from fairshuffle.ui.theme import ThemeController  # noqa: E402
from fairshuffle.ui.theme import apply as apply_theme  # noqa: E402
from fairshuffle.ui.tray import TrayIcon  # noqa: E402
from fairshuffle.ui.true_shuffle import TrueShuffleController  # noqa: E402
from fairshuffle.ui.updates import (  # noqa: E402
    Stage,
    UpdateController,
    UpdateStatus,
    UpdateWindow,
)
from fairshuffle.update.release import CheckResult, Release  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
BACKGROUND = QColor("#e8ecf1")  # a soft grey behind each window, like the earlier screenshots
MARGIN = 20
ACCENTS = {Theme.LIGHT: "#0067c0", Theme.DARK: "#4cc2ff"}  # what Windows 11 starts with
EXE = Path("C:/Program Files/FairShuffle/FairShuffle.exe")
PLAYLISTS = (
    ("Road Trip", 60),
    ("Focus Beats", 148),
    ("Morning Run", 64),
    ("Late Night Jazz", 212),
    ("Sunday Chores", 37),
)
# Made-up covers: two colours each, drawn as a gradient. Never real cover art.
COVER_COLOURS = (
    ("#e4572e", "#7b2cbf"),
    ("#3a86ff", "#ffbe0b"),
    ("#2a9d8f", "#264653"),
    ("#c77dff", "#3c096c"),
    ("#f4a261", "#2a9d8f"),
)


class StandInAccount(QObject):
    """Looks signed in to the windows; has no client, so nothing can call Spotify."""

    status_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.client = object()
        self.status = AccountStatus(AccountState.SIGNED_IN, name="Alex Example")


class StandInRegistry:
    """Start with Windows reads and writes this, never the real registry."""

    def __init__(self) -> None:
        self.value: str | None = None

    def read(self) -> str | None:
        return self.value

    def write(self, command: str) -> None:
        self.value = command

    def delete(self) -> None:
        self.value = None

    def switched_off(self) -> bool:
        return False

    def clear_switch(self) -> None:
        pass


class NoBackups(ShuffleController):
    """A ShuffleController that never starts a run and sees a backup for every playlist."""

    def has_backup(self, playlist_id: str) -> bool:
        return True


def run_now(job: Callable[[], Any], done: Callable[[Any], None]) -> None:
    done(job())


def made_up_playlists() -> tuple[Playlist, ...]:
    return tuple(
        Playlist(
            id=f"madeup{number}",
            name=name,
            owner_id="example",
            collaborative=False,
            snapshot_id="example-snapshot",
            item_count=count,
            image_url=f"https://i.scdn.co/image/madeup{number}",  # never fetched: see made_up_cover
        )
        for number, (name, count) in enumerate(PLAYLISTS, start=1)
    )


def made_up_cover(url: str) -> QImage:
    """A gradient in two of COVER_COLOURS, chosen by the playlist's number in its link."""
    start, end = COVER_COLOURS[(int(url.removeprefix("https://i.scdn.co/image/madeup")) - 1) % 5]
    image = QImage(120, 120, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    gradient = QLinearGradient(0, 0, 120, 120)
    gradient.setColorAt(0, QColor(start))
    gradient.setColorAt(1, QColor(end))
    painter.fillRect(image.rect(), gradient)
    painter.end()
    return image


def framed(image: QImage) -> QImage:
    """image on a soft background with a margin, so a white window doesn't melt into a page."""
    out = QImage(
        image.width() + 2 * MARGIN, image.height() + 2 * MARGIN, QImage.Format.Format_RGB32
    )
    out.fill(BACKGROUND)
    painter = QPainter(out)
    painter.drawImage(QPoint(MARGIN, MARGIN), image)
    painter.end()
    return out


def shot(widget: QWidget) -> QImage:
    QApplication.processEvents()
    return framed(widget.grab().toImage())


def save(image: QImage, name: str) -> None:
    path = OUT / name
    if not image.save(str(path)):
        raise SystemExit(f"Couldn't write {path}")
    print(f"wrote {path.relative_to(ROOT)}")


def to_pillow(image: QImage) -> Image.Image:
    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
    size = (rgba.width(), rgba.height())
    data = bytes(rgba.constBits())  # type: ignore[arg-type]
    picture = Image.frombuffer("RGBA", size, data, "raw", "RGBA", rgba.bytesPerLine(), 1)
    return picture.convert("RGB")


def ignore_saved_settings(theme: Theme) -> None:
    """Draw in theme with every setting at its default, whoever runs this: the settings.json on
    this PC is neither read nor written. Call it once the application exists."""
    settings.load = lambda *_args, **_kwargs: Settings()  # type: ignore[assignment]
    settings.save = lambda *_args, **_kwargs: None  # type: ignore[assignment]
    apply_theme(theme)
    # Windows 11's own blue, not the accent colour picked on this PC.
    accent = QPalette()
    accent.setColor(QPalette.ColorRole.Accent, QColor(ACCENTS[theme]))
    QApplication.setPalette(accent)


def main() -> int:
    app = create_application()
    ignore_saved_settings(Theme.LIGHT)
    if sys.platform == "win32":
        app.setStyle("windows11")
    OUT.mkdir(parents=True, exist_ok=True)

    shown = made_up_playlists()
    playlists_module.user_id = lambda _client: "example"  # type: ignore[assignment]
    playlists_module.list_editable_playlists = lambda _client, _owner: list(shown)  # type: ignore[assignment]
    account = StandInAccount()
    lists = PlaylistController(account, runner=run_now)  # type: ignore[arg-type]
    shuffles = NoBackups(account, runner=run_now)  # type: ignore[arg-type]
    covers = CoverLoader(runner=run_now, fetch=made_up_cover)
    true_shuffle = TrueShuffleController(account, runner=run_now)  # type: ignore[arg-type]
    theme = ThemeController()
    picker = PlaylistPicker(
        account,  # type: ignore[arg-type]
        lists,
        shuffles,
        covers=covers,
        true_shuffle=true_shuffle,
        theme=theme,
        play=PlayController(account, true_shuffle, runner=run_now),  # type: ignore[arg-type]
        check_for_updates=lambda: None,  # shows the button; it asks nobody
    )
    picker.open_in_spotify = lambda: None  # type: ignore[method-assign]
    lists.refresh()
    picker.show()
    picker.list.setCurrentIndex(picker.filtered.index(0, 0))
    road_trip = shown[0]

    save(shot(picker), "picker-window.png")

    progress = Progress(Action.SHUFFLE, road_trip, 31, 59, time.monotonic() - 31 * 0.34)
    shuffles._running = progress  # noqa: SLF001  # drawing only
    picker.show_running(progress)
    save(shot(picker), "picker-progress.png")

    shuffles._running = None  # noqa: SLF001
    picker.show_running(None)
    finished = Finished(
        Action.SHUFFLE, road_trip, Mode.KEEP_ORDER, Outcome(Result.DONE, changed=True)
    )
    picker.show_finished(finished)
    save(shot(picker), "picker-shuffled.png")
    picker.hide()

    setup = SetupWindow(open_url=lambda _url: True, redirect_uri="http://127.0.0.1:8888/callback")
    setup.open()
    save(shot(setup), "setup-window.png")
    setup.hide()

    # A made-up newer release, shown without asking GitHub (V1-4).
    updates = UpdateController(app.quit, can_install=lambda: True)
    stand_in = Release(
        version="1.1.0",
        page_url="https://github.com/derekburnz/fairshuffle/releases/tag/v1.1.0",
        installer_url="https://github.com/derekburnz/fairshuffle/releases/download/v1.1.0/x.exe",
        installer_size=1,
        installer_sha256=None,
        checksum_url=None,
    )
    update_window = UpdateWindow(updates)
    update_window.show()
    updates._set(UpdateStatus(Stage.ANSWERED, result=CheckResult("1.0.1", stand_in)))  # noqa: SLF001
    save(shot(update_window), "update-window.png")
    update_window.hide()

    settings_window = SettingsWindow(
        shuffles,
        StartWithWindows(EXE, StandInRegistry()),
        lambda: None,
        updates=updates,
        theme=theme,
    )
    settings_window.open()
    save(shot(settings_window), "settings-window.png")
    settings_window.hide()

    tray = TrayIcon(
        quit_app=app.quit,
        account=account,  # type: ignore[arg-type]
        playlists=lists,
        shuffles=shuffles,
        taskbar_light=lambda: False,
        updates=updates,
        true_shuffle=true_shuffle,
    )
    tray.menu.adjustSize()
    save(framed(tray.menu.grab().toImage()), "tray-menu.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
