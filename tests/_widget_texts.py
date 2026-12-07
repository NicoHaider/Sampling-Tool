"""Alle Texte eines Widget-Baums – für Tests, die das Fehlen eines Elements belegen.

Gesucht wird nach dem, was der Anwender sieht oder Tests adressieren (Text,
Titel, Tooltip, Platzhalter, Objektname, Einträge von Auswahllisten), nicht nach
geratenen Widget-Klassen.
"""

from __future__ import annotations

from PyQt6.QtWidgets import QComboBox, QTabWidget, QWidget


def widget_texts(root: QWidget) -> list[str]:
    texts: list[str] = [root.windowTitle(), root.objectName(), root.toolTip()]
    for widget in root.findChildren(QWidget):
        texts.extend((widget.objectName(), widget.toolTip(), widget.accessibleName()))
        for getter in ("text", "title", "placeholderText"):
            value = getattr(widget, getter, None)
            if callable(value):
                result = value()
                if isinstance(result, str):
                    texts.append(result)
        if isinstance(widget, QComboBox):
            texts.extend(widget.itemText(i) for i in range(widget.count()))
        if isinstance(widget, QTabWidget):
            texts.extend(widget.tabText(i) for i in range(widget.count()))
    return [text for text in texts if text]
