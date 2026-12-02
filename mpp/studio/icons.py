"""Vector icons rendered at runtime (no icon fonts, no binary assets)."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_PATHS: dict[str, str] = {
    "dashboard": '<rect x="3" y="3" width="7" height="9" rx="1.8"/>'
    '<rect x="14" y="3" width="7" height="5" rx="1.8"/>'
    '<rect x="14" y="12" width="7" height="9" rx="1.8"/>'
    '<rect x="3" y="16" width="7" height="5" rx="1.8"/>',
    "bot": '<rect x="4" y="7" width="16" height="12" rx="4"/>'
    '<path d="M12 3v4"/><circle cx="9" cy="13" r="1.2"/><circle cx="15" cy="13" r="1.2"/>'
    '<path d="M9 17h6"/>',
    "sparkles": '<path d="M12 3l1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9z"/>'
    '<path d="M18 15l.9 2.1L21 18l-2.1.9L18 21l-.9-2.1L15 18l2.1-.9z"/>',
    "network": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/>'
    '<path d="M12 3c2.6 2.4 4 5.6 4 9s-1.4 6.6-4 9c-2.6-2.4-4-5.6-4-9s1.4-6.6 4-9z"/>',
    "users": '<circle cx="9" cy="8" r="3.4"/><path d="M2.8 20a6.4 6.4 0 0 1 12.4 0"/>'
    '<path d="M16.5 5.2a3.4 3.4 0 0 1 0 6.6"/><path d="M18 20a6 6 0 0 0-2.2-4.6"/>',
    "list": '<path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/>'
    '<path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/>',
    "gear": '<circle cx="12" cy="12" r="3.1"/>'
    '<path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.2a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.2a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3h.1a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.2a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8v.1a1.6 1.6 0 0 0 1.5 1h.2a2 2 0 1 1 0 4h-.2a1.6 1.6 0 0 0-1.5 1z"/>',
    "refresh": '<path d="M21 12a9 9 0 1 1-2.6-6.4"/><path d="M21 3v6h-6"/>',
    "play": '<path d="M6 4.5v15l13-7.5z"/>',
    "pause": '<rect x="6" y="4" width="4" height="16" rx="1.2"/>'
    '<rect x="14" y="4" width="4" height="16" rx="1.2"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M10.8 12.2 20 3"/>'
    '<path d="M17 6l2.5 2.5"/><path d="M14.5 8.5 17 11"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/>'
    '<path d="M12 3a15 15 0 0 1 0 18a15 15 0 0 1 0-18z"/>',
    "activity": '<path d="M3 12h4l3 8 4-16 3 8h4"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.4 8.3-8 9-4.6-.7-8-4-8-9V6z"/>'
    '<path d="m9 12 2 2 4-4"/>',
    "alert": '<path d="M10.3 4.2 2.6 17.6A2 2 0 0 0 4.3 20.6h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 0-3.4 0z"/>'
    '<path d="M12 9v4.5"/><path d="M12 17h.01"/>',
    "send": '<path d="M21 3 3 10.5l6.5 2.5L12 21z"/><path d="M9.5 13 21 3"/>',
    "chart": '<path d="M4 20V9"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M22 20H2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "check": '<path d="m4 12.5 5 5L20 6.5"/>',
    "plus": '<path d="M12 5v14"/><path d="M5 12h14"/>',
}


def icon(name: str, color: str = "#334155", size: int = 18) -> QIcon:
    path = _PATHS.get(name)
    if not path:
        return QIcon()
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.7" stroke-linecap="round" '
        f'stroke-linejoin="round">{path}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    image = QImage(size * 2, size * 2, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter)
    painter.end()
    pixmap = QPixmap.fromImage(image)
    return QIcon(pixmap)


def pixmap(name: str, color: str, size: int) -> QPixmap:
    return icon(name, color, size).pixmap(size, size)


def app_icon(size: int = 64) -> QIcon:
    return icon("send", "#6366F1", size)
