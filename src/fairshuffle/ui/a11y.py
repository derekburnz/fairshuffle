"""Helpers that let screen readers such as Narrator follow FairShuffle (#47).

Narrator reads a control when it gets focus, but a line of text that changes somewhere else in
the window (a shuffle finishing, a load failing) is silent unless the app announces it. Qt 6.8
added announcement events for that; Windows passes them to Narrator through UI Automation.
"""

from __future__ import annotations

from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent
from PySide6.QtWidgets import QWidget


def announce(widget: QWidget, text: str) -> None:
    """Ask the screen reader to say text, after whatever it is saying now. Does nothing for an
    empty text. Cheap when no screen reader is running, so callers needn't check."""
    if not text:
        return
    event = QAccessibleAnnouncementEvent(widget, text)
    event.setPoliteness(QAccessible.AnnouncementPoliteness.Polite)
    QAccessible.updateAccessibility(event)


def accessible_name(widget: QWidget) -> str:
    """The name a screen reader says for widget: its accessible name, or the text Qt reads from
    it (a button's label without the & of its shortcut, say)."""
    interface = QAccessible.queryAccessibleInterface(widget)
    if interface is None:  # pragma: no cover  # every QWidget has one
        return ""
    return interface.text(QAccessible.Text.Name).strip()
