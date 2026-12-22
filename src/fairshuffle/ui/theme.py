"""Light mode, dark mode or the same as Windows, for every FairShuffle window (V1-18).

FairShuffle follows the Windows app mode until the user picks one. The picker's sun or moon
button flips between light and dark, and Settings has all three choices, so there is a way back
to following Windows. The choice is kept in settings.json.

Qt does the recolouring: overriding its colour scheme gives every open window a new palette, and
widgets that draw their own colours already redraw when their palette changes. The tray icon is
not part of this. It sits on the Windows taskbar, so it keeps following the taskbar's colour.
"""

from __future__ import annotations

import logging
import math

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from fairshuffle.storage import settings
from fairshuffle.storage.settings import Theme

log = logging.getLogger(__name__)

SCHEMES = {
    Theme.SYSTEM: Qt.ColorScheme.Unknown,  # Qt then follows Windows again, changes included
    Theme.LIGHT: Qt.ColorScheme.Light,
    Theme.DARK: Qt.ColorScheme.Dark,
}
DARK_BELOW = 128  # a window background darker than this (0 to 255) counts as dark


def apply(theme: Theme) -> None:
    """Draw every window in theme, now and until the next call."""
    hints = QGuiApplication.styleHints()
    if hints is not None:
        hints.setColorScheme(SCHEMES[theme])


def showing_dark() -> bool:
    """Whether the windows are drawn dark right now, whichever way that came about."""
    return QGuiApplication.palette().window().color().lightness() < DARK_BELOW


def refresh_style_sheets(window: QWidget) -> None:
    """Recolour the widgets in window that have a style sheet, after its palette changed.

    Qt works out palette(...) in a style sheet when the sheet is set and keeps that answer, for
    the widget and everything in it. So a switch would leave them in the old theme's colours,
    white text on white included, until each sheet is set again.
    """
    for widget in window.findChildren(QWidget):
        sheet = widget.styleSheet()
        if sheet:
            widget.setStyleSheet("")
            widget.setStyleSheet(sheet)


class ThemeController(QObject):
    """The one place the theme is changed, so the picker's button and Settings always agree."""

    changed = Signal(object)  # the Theme just picked

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.theme = settings.load().theme
        if self.theme is not Theme.SYSTEM:  # Qt follows Windows by itself
            apply(self.theme)

    def choose(self, theme: Theme) -> None:
        """Switch to theme at once and remember it."""
        if theme is self.theme:
            return
        self.theme = theme
        log.info("Theme set to %s", theme.value)
        apply(theme)
        settings.save(settings.changed(theme=theme))
        self.changed.emit(theme)

    def flip(self) -> None:
        """The other of light and dark from what is on screen now."""
        self.choose(Theme.LIGHT if showing_dark() else Theme.DARK)


def theme_icon(dark: bool, colour: QColor, size: QSize, ratio: float = 1.0) -> QIcon:
    """What a click gives: a sun while the window is dark, a moon while it is light."""
    pixmap = QPixmap(size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size.width() / 16, size.height() / 16)  # drawn on a 16 by 16 grid
    if dark:
        painter.setPen(QPen(colour, 1.4, c=Qt.PenCapStyle.RoundCap))
        painter.setBrush(colour)
        painter.drawEllipse(QPointF(8, 8), 2.6, 2.6)
        for ray in range(8):
            angle = ray * math.pi / 4
            x, y = math.cos(angle), math.sin(angle)
            painter.drawLine(QPointF(8 + 5.4 * x, 8 + 5.4 * y), QPointF(8 + 7 * x, 8 + 7 * y))
    else:
        moon, bite = QPainterPath(), QPainterPath()
        moon.addEllipse(QRectF(1.8, 1.8, 12.4, 12.4))
        bite.addEllipse(QRectF(5.8, 0.2, 10.6, 10.6))
        painter.fillPath(moon.subtracted(bite), colour)
    painter.end()
    return QIcon(pixmap)
