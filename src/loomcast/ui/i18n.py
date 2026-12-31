"""Qt bindings for the shared language catalog.

Only explicitly bound captions are refreshed. A switch does not rebuild panels,
emit data changes or touch user text in entry fields.
"""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QWidget

from ..core.identifiers import identifier
from ..localization import display_name, label, message


def language(widget: QWidget) -> str:
    return getattr(widget.window(), "ui_language", "en")


def display(widget: QWidget, key: str) -> str:
    return display_name(key, language(widget))


def tr(widget: QWidget, source: str) -> str:
    return label(source, language(widget))


def notice(widget: QWidget, source: str) -> str:
    return message(source, language(widget))


def caption(widget):
    widget.setProperty("sourceCaption", widget.text())
    return widget


def tooltip(widget, source: str) -> None:
    widget.setProperty("sourceTip", source)
    widget.setToolTip(tr(widget, source))


def placeholder(widget, source: str) -> None:
    widget.setProperty("sourcePlaceholder", source)
    widget.setPlaceholderText(tr(widget, source))


def refresh_captions(root: QWidget) -> None:
    lang = language(root)
    for widget in (root, *root.findChildren(QWidget)):
        if source := widget.property("sourceCaption"):
            widget.setText(label(source, lang))
        if source := widget.property("sourceTip"):
            widget.setToolTip(label(source, lang))
        if source := widget.property("sourcePlaceholder"):
            widget.setPlaceholderText(label(source, lang))


def add_choices(combo: QComboBox, choices) -> None:
    """Store the canonical value even for editable landmark choices."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    for key in choices:
        combo.addItem(key, key)


def selection(combo: QComboBox) -> str:
    if combo.isEditable() and combo.currentText() != combo.itemText(combo.currentIndex()):
        return identifier(combo.currentText().strip())
    return combo.currentData() or ""


def select(combo: QComboBox, key: str) -> None:
    index = combo.findData(key)
    if index >= 0:
        combo.setCurrentIndex(index)
        if combo.isEditable():
            combo.setEditText(combo.itemText(index))
    elif combo.isEditable():
        combo.setEditText(key)


def refresh_choices(combo: QComboBox, titles=None, *, names=False) -> None:
    """Update item labels without changing an active, possibly unfinished edit."""
    key = selection(combo)
    raw = combo.currentText()
    editing = combo.isEditable() and combo.findData(key) < 0
    with QSignalBlocker(combo):
        for index in range(combo.count()):
            value = combo.itemData(index)
            title = titles.get(value, value) if titles else value
            combo.setItemText(index, display(combo, title) if names else tr(combo, title))
            combo.setItemData(index, title, Qt.ItemDataRole.ToolTipRole)
        if editing:
            combo.setEditText(raw)
        else:
            select(combo, key)
