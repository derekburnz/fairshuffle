"""An on/off switch drawn like the toggle switches in Windows 11 Settings (V1-3).

Derek asked that True Shuffle in the picker show at a glance whether it is on or off, so the
switch is filled with the Windows accent colour when on and is an empty outline when off, and the
word "On" or "Off" sits beside it. Qt has no switch of its own; this one is a checkable button,
so Space toggles it, it takes keyboard focus and a screen reader hears its name and whether it
is checked.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import QAbstractButton, QWidget

WIDTH = 40  # the Windows 11 toggle switch's size, in pixels
HEIGHT = 20
KNOB_OFF = 12  # the knob shrinks when off and grows when on, as in Windows
KNOB_ON = 14


def accent(palette: QPalette) -> QColor:
    """The Windows accent colour, which Qt reads from Windows on Windows 11."""
    return palette.color(QPalette.ColorRole.Accent)


class ToggleSwitch(QAbstractButton):
    """A checkable button drawn as a switch. Its text is only for screen readers."""

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.sizeHint())

    def sizeHint(self) -> QSize:
        return QSize(WIDTH + 4, HEIGHT + 4)  # room for the focus ring

    def paintEvent(self, event: QPaintEvent) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        on = self.isChecked()
        track = QRectF(2.5, 2.5, WIDTH - 1, HEIGHT - 1)
        radius = track.height() / 2
        if not self.isEnabled():
            painter.setOpacity(0.45)
        if on:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent(palette))
        else:
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(track, radius, radius)
        knob = KNOB_ON if on else KNOB_OFF
        centre_y = track.center().y()
        left = track.right() - 3 - knob if on else track.left() + 4
        painter.setPen(Qt.PenStyle.NoPen)
        # On the accent the knob takes the colour Windows puts on accent buttons; off, the text's.
        knob_colour = palette.color(
            QPalette.ColorRole.HighlightedText if on else QPalette.ColorRole.Text
        )
        painter.setBrush(knob_colour)
        painter.drawEllipse(QRectF(left, centre_y - knob / 2, knob, knob))
        if self.hasFocus():
            painter.setOpacity(1.0)
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            ring = QRectF(0.5, 0.5, WIDTH + 3, HEIGHT + 3)
            painter.drawRoundedRect(ring, ring.height() / 2, ring.height() / 2)
        painter.end()
