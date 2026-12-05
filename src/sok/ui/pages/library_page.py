# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 Opale
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""Library page: what the last check of the destination folders found.

The list shows the points by media type (duplicates, names, season
folders, missing episodes and tracks, empty folders), with the words of
what "Fix" does with each; the scene shows the point open: the copy kept,
the new name, what a series lacks, the series to identify. Nothing moves
before "Fix" (Cmd+Return), and a fix is one operation of the History.

The same screen as S.O.K Server, in the window of the app; the check
itself is sok.library.store, run by a worker.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sok.config import get_config_manager
from sok.config.config_manager import data_dir
from sok.library.names import FORMATS
from sok.library.store import (
    FOLDER_KEYS,
    FLAC,
    ONLINE,
    PURGE,
    READ,
    LibraryStore,
    StoreError,
)
from sok.ui import message_box
from sok.ui.components.base import KeyButton, parse_color
from sok.ui.components.media_visual import dominant_color, draw_fan, rounded
from sok.ui.components.scene import _Sheet
from sok.ui.components.search import load_poster
from sok.ui.components.thin_scroll_bar import thin_scroll_bar
from sok.ui.controllers.worker_runner import WorkerRunner
from sok.ui.i18n import number as number_text
from sok.ui.i18n import tr, trn
from sok.ui.pages.batch_page import (
    display_path,
    human_size,
    shortcut_label,
    sized_image_url,
)
from sok.ui.pages.home_page import when_text
from sok.ui.pages.library_texts import (
    count_fields,
    FOLDER_KINDS,
    IDENT,
    INFO,
    LEFT,
    PICK,
    READY,
    act_text,
    candidate_title,
    clue_text,
    done_parts,
    kept_of,
    lead_counts,
    left_reason,
    name,
    none_text,
    row_sub,
    row_title,
    season_word,
    status_of,
    stem,
    warnings_of,
)
from sok.ui.platform import file_manager_key, reveal_in_file_manager
from sok.ui.responsive import SidePanel, fit_display, side_width
from sok.ui.theme import Theme, ui_font
from sok.ui.workers.library_worker import LibraryCheckWorker, LibraryTaskWorker

MEDIA_ORDER = ("movies", "tv", "music", "books", "games")
FILTERS = ("all", READY, PICK, IDENT, INFO, LEFT)


def _palette(widget: QWidget) -> Dict[str, str]:
    return getattr(widget.window(), "c", None) or Theme.DARK


def type_names() -> Dict[str, str]:
    return {
        "movies": tr("movies", "Movies"),
        "tv": tr("tv_shows", "TV Shows"),
        "music": tr("music", "Music"),
        "books": tr("books", "Books"),
        "games": tr("games", "Games"),
    }


def desktop_settings() -> Dict[str, Any]:
    """The settings the check reads, from the settings of the app."""
    config = get_config_manager()
    keys = ["language", "library_trash_days", "library_check_at_launch"]
    keys += list(FOLDER_KEYS.values())
    keys += [key for key, _default, _optional in FORMATS.values()]
    return {key: config.get(key) for key in keys}


def default_store() -> LibraryStore:
    return LibraryStore(data_dir(), desktop_settings)


def _label(font_px: int, weight: int = 400, mono: bool = False) -> QLabel:
    label = QLabel()
    label.setFont(ui_font(font_px, weight, mono=mono))
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _small_caps(label: QLabel) -> QLabel:
    font = ui_font(11, 600)
    font.setLetterSpacing(font.SpacingType.AbsoluteSpacing, 0.88)
    font.setCapitalization(font.Capitalization.AllUppercase)
    label.setFont(font)
    return label


def _draw_folder_icon(p: QPainter, box: QRectF, color: QColor) -> None:
    """A folder in strokes, as the icons of the app."""
    s = box.width() / 24
    path = QPainterPath()
    path.moveTo(box.x() + 3 * s, box.y() + 7 * s)
    path.arcTo(QRectF(box.x() + 3 * s, box.y() + 5 * s, 4 * s, 4 * s), 180, -90)
    path.lineTo(box.x() + 9 * s, box.y() + 5 * s)
    path.lineTo(box.x() + 11 * s, box.y() + 7 * s)
    path.lineTo(box.x() + 19 * s, box.y() + 7 * s)
    path.arcTo(QRectF(box.x() + 17 * s, box.y() + 7 * s, 4 * s, 4 * s), 90, -90)
    path.lineTo(box.x() + 21 * s, box.y() + 17 * s)
    path.arcTo(QRectF(box.x() + 17 * s, box.y() + 15 * s, 4 * s, 4 * s), 0, -90)
    path.lineTo(box.x() + 5 * s, box.y() + 19 * s)
    path.arcTo(QRectF(box.x() + 3 * s, box.y() + 15 * s, 4 * s, 4 * s), 270, -90)
    path.closeSubpath()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, 1.5 * s * 0.75))
    p.drawPath(path)


def _draw_file_icon(p: QPainter, box: QRectF, color: QColor) -> None:
    s = box.width() / 24
    path = QPainterPath()
    path.moveTo(box.x() + 14 * s, box.y() + 3 * s)
    path.lineTo(box.x() + 7 * s, box.y() + 3 * s)
    path.lineTo(box.x() + 7 * s, box.y() + 21 * s)
    path.lineTo(box.x() + 17 * s, box.y() + 21 * s)
    path.lineTo(box.x() + 17 * s, box.y() + 6 * s)
    path.closeSubpath()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, 1.5 * s * 0.75))
    p.drawPath(path)


def _draw_screen_icon(p: QPainter, box: QRectF, color: QColor) -> None:
    """A screen on its foot: a series without a poster."""
    s = box.width() / 24
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, 1.5 * s * 0.75))
    p.drawRoundedRect(
        QRectF(box.x() + 3 * s, box.y() + 5 * s, 18 * s, 12 * s), 2 * s, 2 * s
    )
    p.drawLine(
        QPointF(box.x() + 9 * s, box.y() + 20 * s),
        QPointF(box.x() + 15 * s, box.y() + 20 * s),
    )


def draw_tile(
    p: QPainter,
    rect: QRectF,
    c: Dict[str, str],
    folder: bool,
    screen: bool = False,
) -> None:
    """The drawing of a point without a poster: a folder, a file or a
    screen on a key."""
    p.setPen(QPen(parse_color(c["line"]), 1))
    p.setBrush(parse_color(c["surface"]))
    radius = min(9.0, rect.width() / 4)
    p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    size = min(16.0, rect.width() - 8)
    icon = QRectF(0, 0, size, size)
    icon.moveCenter(rect.center())
    if screen:
        draw = _draw_screen_icon
    else:
        draw = _draw_folder_icon if folder else _draw_file_icon
    draw(p, icon, parse_color(c["ink-faint"]))


# ---------------------------------------------------------------- The list


class FindingRow(QWidget):
    """A point of the check: its poster, what it is, what Fix does.

    Signals:
        clicked: The row was clicked.
    """

    clicked = Signal()
    HEIGHT = 62

    def __init__(self, finding: Dict[str, Any], status: str, sub: str):
        super().__init__()
        self.finding = finding
        self.status = status
        self._title = row_title(finding)
        self._sub = sub
        self._action = act_text(finding, status)
        self._mono = finding["kind"] in FOLDER_KINDS + ("name_format",)
        self._square = finding["media_type"] == "music"
        self._poster: Optional[QPixmap] = None
        self._selected = False
        self._hovered = False
        self.setFixedHeight(self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(self._title)
        url = sized_image_url(finding["details"].get("poster"), "thumb")
        if url:
            w, h = (44, 44) if self._square else (36, 54)
            load_poster(url, w * 2, h * 2, self, self._set_poster)

    def _set_poster(self, pixmap: QPixmap) -> None:
        self._poster = pixmap
        self.update()

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self.update()

    def enterEvent(self, e):  # noqa: N802 - Qt API
        self._hovered = True
        self.update()

    def leaveEvent(self, e):  # noqa: N802 - Qt API
        self._hovered = False
        self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802 - Qt API
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect())
        if self._selected or self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(parse_color(c["surface-raised"]))
            if not self._selected:
                p.setOpacity(0.5)
            p.drawRoundedRect(box, 14, 14)
            p.setOpacity(1)
        if self.status == LEFT:
            p.setOpacity(0.55)
        # The poster, or the drawing of a folder or a file.
        if self._poster is not None:
            w, h = (44, 44) if self._square else (36, 54)
            x, y = 14 + (44 - w) / 2, (self.height() - h) / 2
            p.drawPixmap(
                QPointF(x, y), rounded(self._poster, w, h, 5 if self._square else 4)
            )
        else:
            tile = QRectF(14, (self.height() - 44) / 2, 44, 44)
            folder = self.finding["kind"] in FOLDER_KINDS or not self.finding.get(
                "files"
            )
            draw_tile(p, tile, c, folder)

        right = self.width() - 14
        action_font = ui_font(13)
        action_w = QFontMetrics(action_font).horizontalAdvance(self._action)
        p.setFont(action_font)
        p.setPen(
            parse_color(
                c["accent-text"] if self.status in (PICK, IDENT) else c["ink-faint"]
            )
        )
        p.drawText(
            QRectF(right - action_w, 0, action_w, self.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            self._action,
        )
        left = 14 + 44 + 16
        width = int(right - action_w - 20 - left)
        title_font = ui_font(16, 600)
        title_font.setLetterSpacing(title_font.SpacingType.AbsoluteSpacing, -0.32)
        p.setFont(title_font)
        p.setPen(parse_color(c["ink"]))
        p.drawText(
            left,
            int(self.height() / 2 - 2),
            QFontMetrics(title_font).elidedText(
                self._title, Qt.TextElideMode.ElideRight, width
            ),
        )
        small = ui_font(13, 400, mono=self._mono)
        p.setFont(small)
        p.setPen(parse_color(c["ink-muted"]))
        p.drawText(
            left,
            int(self.height() / 2 + 16),
            QFontMetrics(small).elidedText(
                self._sub, Qt.TextElideMode.ElideMiddle, width
            ),
        )
        p.end()


class _Filters(QWidget):
    """The filters, as words with their count: the one chosen in ink.

    Signals:
        chosen(str): A filter was clicked.
    """

    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        self._items: List[Tuple[str, str, int]] = []
        self._current = "all"
        self._boxes: List[Tuple[QRectF, str]] = []
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_items(self, items: List[Tuple[str, str, int]], current: str) -> None:
        self._items = items
        self._current = current
        self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802 - Qt API
        for box, key in self._boxes:
            if box.contains(e.position()):
                self.chosen.emit(key)
                return

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        word_font, count_font = ui_font(14, 600), ui_font(11, 500, mono=True)
        x = 0.0
        self._boxes = []
        for key, label, count in self._items:
            color = parse_color(c["ink"] if key == self._current else c["ink-faint"])
            p.setPen(color)
            p.setFont(word_font)
            word_w = QFontMetrics(word_font).horizontalAdvance(label)
            p.drawText(QPointF(x, 18), label)
            p.setFont(count_font)
            text = str(count)
            count_w = QFontMetrics(count_font).horizontalAdvance(text)
            p.drawText(QPointF(x + word_w + 4, 18), text)
            self._boxes.append((QRectF(x, 0, word_w + 4 + count_w, 26), key))
            x += word_w + 4 + count_w + 20
        p.end()


class _Bar(QWidget):
    """The progress of a check: a line, full as the services answer, a
    moving third while the folders are read."""

    def __init__(self):
        super().__init__()
        self._value: Optional[float] = None
        self._shift = 0.0
        self.setFixedSize(420, 3)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._step)

    def set_value(self, value: Optional[float]) -> None:
        self._value = value
        if value is None and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def showEvent(self, e):  # noqa: N802 - Qt API
        if self._value is None:
            self._timer.start()

    def hideEvent(self, e):  # noqa: N802 - Qt API
        self._timer.stop()

    def _step(self) -> None:
        self._shift = (self._shift + 0.012) % 1.0
        self.update()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(parse_color(c["line-strong"]))
        p.drawRoundedRect(QRectF(self.rect()), 1.5, 1.5)
        p.setBrush(parse_color(c["accent"]))
        w = self.width()
        if self._value is None:
            start = (self._shift * (w + w / 3)) - w / 3
            p.drawRoundedRect(
                QRectF(max(0, start), 0, min(w / 3, w - max(0, start)), 3), 1.5, 1.5
            )
        else:
            p.drawRoundedRect(QRectF(0, 0, w * self._value, 3), 1.5, 1.5)
        p.end()


class _Steps(QWidget):
    """The steps of a check: trash, folders, FLAC (with find_suspect_flac),
    online."""

    ROW = 41

    def __init__(self):
        super().__init__()
        self._now = 0
        self._phases: Tuple[str, ...] = (PURGE, READ, ONLINE)
        self.setFixedSize(520, self.ROW * 3)

    def set_phase(self, phase: str, flac: bool = False) -> None:
        self._phases = (PURGE, READ, FLAC, ONLINE) if flac else (PURGE, READ, ONLINE)
        self.setFixedSize(520, self.ROW * len(self._phases))
        self._now = self._phases.index(phase) if phase in self._phases else 0
        self.update()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        names = {
            PURGE: tr("web_library_step_trash", "Trash"),
            READ: tr("web_library_step_folders", "Folders"),
            FLAC: tr("web_library_step_flac", "FLAC"),
            ONLINE: tr("web_library_step_online", "Online"),
        }
        labels = [names[phase] for phase in self._phases]
        for i, label in enumerate(labels):
            y = i * self.ROW
            if i:
                p.setPen(QPen(parse_color(c["line"]), 1))
                p.drawLine(QPointF(0, y + 0.5), QPointF(self.width(), y + 0.5))
            p.setFont(ui_font(14))
            p.setPen(parse_color(c["ink"] if i <= self._now else c["ink-faint"]))
            p.drawText(
                QRectF(0, y, 300, self.ROW), Qt.AlignmentFlag.AlignVCenter, label
            )
            if i < self._now:
                state, tone = tr("web_library_step_done", "done"), "ink-faint"
            elif i == self._now:
                state, tone = tr("web_library_step_now", "in progress"), "accent-text"
            else:
                state, tone = tr("web_library_step_wait", "to come"), "ink-faint"
            p.setFont(ui_font(13, 400, mono=True))
            p.setPen(parse_color(c[tone]))
            p.drawText(
                QRectF(0, y, self.width(), self.ROW),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                state,
            )
        p.end()


# --------------------------------------------------------------- The scene


class _Visual(QWidget):
    """The big visual of the scene: a poster on its floor, a drawn folder,
    or the posters of the library fanned out."""

    def __init__(self):
        super().__init__()
        self._poster: Optional[QPixmap] = None
        self._square = False
        self._folder = ""
        self._fan: List[QPixmap] = []
        self._token = 0
        self.setFixedHeight(260)

    def show_poster(self, url: Optional[str], square: bool, folder: str) -> None:
        """A poster to load (shown once loaded), else the folder drawn."""
        self._token += 1
        self._poster, self._fan = None, []
        self._square, self._folder = square, folder
        if url:
            token = self._token

            def loaded(pixmap: QPixmap) -> None:
                if token == self._token:
                    self._poster = pixmap
                    self.update()
                    self.loaded()

            w, h = (200, 200) if square else (150, 225)
            load_poster(url, w * 2, h * 2, self, loaded)
        self.setFixedHeight(250 if (url and not square) else 230)
        self.update()

    def show_fan(self, urls: List[str]) -> None:
        self._token += 1
        self._poster, self._folder, self._fan = None, "", []
        token = self._token
        for url in urls[:3]:

            def loaded(pixmap: QPixmap) -> None:
                if token == self._token:
                    self._fan.append(pixmap)
                    self.update()
                    self.loaded()

            load_poster(url, 240, 360, self, loaded)
        self.setFixedHeight(240 if urls else 0)
        self.setVisible(bool(urls))
        self.update()

    # Set by the scene: the light follows the poster.
    loaded: Callable[[], None] = staticmethod(lambda: None)

    def color(self) -> Optional[QColor]:
        if self._poster is not None:
            return dominant_color(self._poster)
        if self._fan:
            return dominant_color(self._fan[0])
        return None

    def _floor(self, p: QPainter, y: float, span: float) -> None:
        center = QPointF(self.width() / 2, y)
        floor = QRadialGradient(center, span / 2)
        floor.setColorAt(0, QColor(0, 0, 0, 170))
        floor.setColorAt(1, QColor(0, 0, 0, 0))
        p.save()
        p.translate(center)
        p.scale(1, 18 / span)
        p.translate(-center)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(floor)
        p.drawEllipse(center, span / 2, span / 2)
        p.restore()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ratio = self.devicePixelRatioF()
        if self._fan:
            w, h, step = 120, 180, 60
            span = w + step * (len(self._fan) - 1)
            self._floor(p, h + 18, span)
            covers: List[Tuple[Optional[QPixmap], str]] = [(pm, "") for pm in self._fan]
            draw_fan(p, covers, (self.width() - span) / 2, 10, (w, h), step, 12, ratio)
        elif self._poster is not None:
            w, h = (200, 200) if self._square else (150, 225)
            x = (self.width() - w) / 2
            self._floor(p, h + 14, w + 60)
            p.drawPixmap(QPointF(x, 4), rounded(self._poster, w, h, 12))
        elif self._folder:
            # A folder drawn: its tab, its body, its name.
            w, h = 190, 130
            x, y = (self.width() - w) / 2, 40
            self._floor(p, y + h + 12, w + 40)
            p.setPen(QPen(parse_color(c["line"]), 1))
            p.setBrush(parse_color(c["key"]))
            p.drawRoundedRect(QRectF(x + 16, y - 12, 64, 20), 8, 8)
            p.setBrush(parse_color(c["surface-raised"]))
            p.drawRoundedRect(QRectF(x, y, w, h), 14, 14)
            font = ui_font(12, 400, mono=True)
            p.setFont(font)
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(
                QRectF(x + 12, y + h - 34, w - 24, 22),
                Qt.AlignmentFlag.AlignCenter,
                QFontMetrics(font).elidedText(
                    self._folder, Qt.TextElideMode.ElideMiddle, int(w - 24)
                ),
            )
        p.end()


class _Pick(QWidget):
    """A choice of the scene: a round mark, a line (a path or a title), a
    line under it, and a small poster for a series.

    Signals:
        clicked: It was chosen.
    """

    clicked = Signal()

    def __init__(self, text: str, sub: str, mono: bool, poster: Optional[str] = None):
        super().__init__()
        self._text, self._sub, self._mono = text, sub, mono
        self.chosen = False
        self._hovered = False
        self._poster: Optional[QPixmap] = None
        self._with_poster = poster is not None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(text)
        self.setFixedHeight(64 if self._with_poster else (58 if sub else 40))
        url = sized_image_url(poster, "thumb") if poster else None
        if url:
            load_poster(url, 60, 90, self, self._set_poster)

    def _set_poster(self, pixmap: QPixmap) -> None:
        self._poster = pixmap
        self.update()

    def enterEvent(self, e):  # noqa: N802 - Qt API
        self._hovered = True
        self.update()

    def leaveEvent(self, e):  # noqa: N802 - Qt API
        self._hovered = False
        self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802 - Qt API
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.chosen or self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(parse_color(c["surface-raised"]))
            if not self.chosen:
                p.setOpacity(0.6)
            p.drawRoundedRect(QRectF(self.rect()), 10, 10)
            p.setOpacity(1)
        mark = QRectF(12, 13, 16, 16)
        if self.chosen:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(parse_color(c["accent"]))
            p.drawEllipse(mark)
            p.setBrush(parse_color(c["on-accent"]))
            p.drawEllipse(mark.center(), 3, 3)
        else:
            p.setPen(QPen(parse_color(c["line-strong"]), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(mark.adjusted(0.75, 0.75, -0.75, -0.75))
        left = 40
        if self._with_poster:
            tile = QRectF(40, 9, 30, 45)
            if self._poster is not None:
                p.drawPixmap(tile.topLeft(), rounded(self._poster, 30, 45, 4))
            else:
                draw_tile(p, tile, c, folder=False, screen=True)
            left = 82
        width = int(self.width() - left - 12)
        font = ui_font(13, 400, mono=True) if self._mono else ui_font(14)
        p.setFont(font)
        p.setPen(parse_color(c["ink"]))
        p.drawText(
            left,
            26,
            QFontMetrics(font).elidedText(
                self._text, Qt.TextElideMode.ElideMiddle, width
            ),
        )
        if self._sub:
            small = ui_font(13)
            p.setFont(small)
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(
                left,
                46,
                QFontMetrics(small).elidedText(
                    self._sub, Qt.TextElideMode.ElideRight, width
                ),
            )
        p.end()


class _Dots(QWidget):
    """A season: one dot per episode aired, hollow when it is missing."""

    def __init__(self, label: str, total: int, missing: List[int]):
        super().__init__()
        self._label, self._total, self._missing = label, total, set(missing)
        self.setFixedHeight(18)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(ui_font(13))
        p.setPen(parse_color(c["ink-muted"]))
        p.drawText(QRectF(0, 0, 80, 18), Qt.AlignmentFlag.AlignVCenter, self._label)
        x = 88.0
        for number in range(1, self._total + 1):
            if x + 10 > self.width():
                break
            box = QRectF(x, 4, 10, 10)
            if number in self._missing:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(parse_color(c["line-strong"]), 1))
                p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(parse_color(c["ink-muted"]))
                p.drawRoundedRect(box, 3, 3)
            x += 13
        p.end()


_TRACK_NUMBER = re.compile(r"^\s*(?:\d+-)?(\d{1,3})\b\s*[-._]?\s*")


def _track_code(path: str) -> str:
    """The number of a track from its name: "04" for "04 - Inertia Creeps"."""
    found = _TRACK_NUMBER.match(name(path))
    return found.group(1).zfill(2) if found else ""


def _track_title(path: str) -> str:
    """The name of a track without its number and extension: "Inertia Creeps"."""
    return _TRACK_NUMBER.sub("", stem(path), count=1) or stem(path)


class _Missing(QWidget):
    """What a series, an album or a book series lacks: code, title, date.

    With `suspect`, the suspect tracks of an album: the code in grey, the
    clue in the caution color (a row with no clue stays grey).
    """

    ROW = 37

    def __init__(self, rows: List[Tuple[str, str, str]], suspect: bool = False):
        super().__init__()
        self._rows = rows
        self._suspect = suspect
        self.setFixedHeight(self.ROW * len(rows))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        mono, text = ui_font(13, 400, mono=True), ui_font(13)
        for i, (code, title, extra) in enumerate(self._rows):
            y = i * self.ROW
            if i:
                p.setPen(QPen(parse_color(c["line"]), 1))
                p.drawLine(QPointF(0, y + 0.5), QPointF(self.width(), y + 0.5))
            box = QRectF(0, y, self.width(), self.ROW)
            p.setFont(mono)
            p.setPen(parse_color(c["ink-faint" if self._suspect else "accent-text"]))
            p.drawText(box, Qt.AlignmentFlag.AlignVCenter, code)
            if self._suspect:
                p.setFont(text)
            extra_w = QFontMetrics(p.font()).horizontalAdvance(extra)
            p.setPen(
                parse_color(c["caution" if self._suspect and code else "ink-faint"])
            )
            p.drawText(
                box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, extra
            )
            p.setFont(text)
            # The tracks with nothing suspect are summed up in grey.
            p.setPen(
                parse_color(c["ink-faint" if self._suspect and not code else "ink"])
            )
            # No code column when no row has a code (what a folder holds).
            left = 76 if any(row[0] for row in self._rows) else 0
            width = int(self.width() - left - extra_w - 12)
            p.drawText(
                QRectF(left, y, width, self.ROW),
                Qt.AlignmentFlag.AlignVCenter,
                QFontMetrics(text).elidedText(
                    title, Qt.TextElideMode.ElideRight, width
                ),
            )
        p.end()


class LibraryScene(QWidget):
    """The point open, or the library when none is.

    Signals:
        keep(str, int): The copy kept of a duplicate changed.
        choose(str, object): A series or album was picked (index, or None).
        leave(str, bool): Leave a point as it is, or show it again.
        reveal(str): Show a path in the file manager.
    """

    keep = Signal(str, int)
    choose = Signal(str, object)
    leave = Signal(str, bool)
    reveal = Signal(str)
    light_changed = Signal()

    def __init__(self):
        super().__init__()
        self.inline_light = False
        self._color = QColor(128, 128, 128)
        self._has_light = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(44, 60, 44, 36)
        layout.setSpacing(0)
        self._visual = _Visual()
        self._visual.loaded = self._poster_loaded  # type: ignore[method-assign]
        layout.addWidget(self._visual)
        layout.addSpacing(18)
        self._title = QLabel()
        title = ui_font(30, 650)
        title.setLetterSpacing(title.SpacingType.AbsoluteSpacing, -1.05)
        self._title.setFont(title)
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        layout.addWidget(self._title)
        layout.addSpacing(6)
        self._sub = QLabel()
        self._sub.setFont(ui_font(14))
        self._sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._sub)
        layout.addSpacing(22)
        self._body = QVBoxLayout()
        self._body.setSpacing(0)
        layout.addLayout(self._body)
        layout.addStretch()
        self._labels: List[Tuple[QLabel, str]] = []

    # ------------------------------------------------------------ Light

    def _poster_loaded(self) -> None:
        color = self._visual.color()
        if color is not None:
            self._color, self._has_light = color, True
            self.update()
            self.light_changed.emit()

    def paint_light_into(self, p: QPainter, offset: QPointF, area: QRectF) -> None:
        if not self._has_light:
            return
        center = offset + QPointF(self.width() / 2, 180)
        light = QRadialGradient(center, 420)
        tint = QColor(self._color)
        tint.setAlphaF(0.14)
        light.setColorAt(0, tint)
        tint.setAlphaF(0)
        light.setColorAt(1, tint)
        p.fillRect(area, light)

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self.light_changed.emit()

    # ------------------------------------------------------------ Parts

    def _clear(self) -> None:
        while self._body.count():
            item = self._body.takeAt(0)
            widget = item.widget() if item else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()
            elif item is not None and item.layout() is not None:
                inner = item.layout()
                while inner.count():
                    sub = inner.takeAt(0)
                    child = sub.widget() if sub else None
                    if child is not None:
                        child.hide()
                        child.deleteLater()
        self._labels = []

    def _text(
        self,
        text: str,
        tone: str = "ink-muted",
        px: int = 14,
        mono: bool = False,
        top: int = 0,
    ) -> QLabel:
        label = _label(px, mono=mono)
        label.setText(text)
        if mono:
            label.setWordWrap(True)
        self._labels.append((label, tone))
        if top:
            self._body.addSpacing(top)
        self._body.addWidget(label)
        return label

    def _caption(self, text: str, top: int = 20) -> None:
        label = _small_caps(QLabel(text))
        self._labels.append((label, "ink-faint"))
        self._body.addSpacing(top)
        self._body.addWidget(label)
        self._body.addSpacing(6)

    def _say(self, text: str, tone: str = "ink-muted") -> None:
        label = self._text(text, tone, top=20)
        label.setContentsMargins(0, 0, 0, 0)

    def _keys(self, keys: List[KeyButton]) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()
        for key in keys:
            row.addWidget(key)
        row.addStretch()
        self._body.addSpacing(24)
        self._body.addLayout(row)

    def _restyle(self) -> None:
        c = _palette(self)
        self._title.setStyleSheet(f"color: {c['ink']}; background: transparent;")
        self._sub.setStyleSheet(f"color: {c['ink-muted']}; background: transparent;")
        for label, tone in self._labels:
            family = (
                f'font-family: "{Theme.MONO}";' if label.font().fixedPitch() else ""
            )
            label.setStyleSheet(f"color: {c[tone]}; background: transparent; {family}")

    def changeEvent(self, e):  # noqa: N802 - Qt API
        super().changeEvent(e)
        if e.type() in (e.Type.StyleChange, e.Type.PaletteChange):
            self._restyle()

    # ------------------------------------------------------------ Shows

    def show_library(
        self,
        counts: Dict[str, int],
        posters: List[str],
        files_text: str,
        running: bool,
    ) -> None:
        """The library: its posters, what it holds."""
        self._clear()
        self._has_light = False
        self._visual.show_fan(
            [u for u in (sized_image_url(p, "scene") for p in posters) if u]
        )
        self._title.setText(tr("web_library_yours", "Your library"))
        self._sub.setText(
            tr("web_library_reading", "being read") if running else files_text
        )
        names = type_names()
        sheet = _Sheet()
        fields = [(n, v) for n, v, _gone in count_fields(counts, names)]
        sheet.set_fields(fields)
        self._body.addWidget(sheet)
        self._restyle()
        self.update()
        self.light_changed.emit()

    def show_finding(
        self, f: Dict[str, Any], keep: Dict[str, int], trash_days: int
    ) -> None:
        self._clear()
        self._has_light = False
        details = f["details"]
        kind = f["kind"]
        self._visual.setVisible(True)
        self._visual.show_poster(
            sized_image_url(details.get("poster"), "scene"),
            f["media_type"] == "music",
            name(
                f.get("folder")
                or (f["files"][0]["path"] if f.get("files") else f["title"])
            ),
        )
        self._title.setText(row_title(f))
        self._sub.setText(type_names().get(f["media_type"], ""))

        if kind == "duplicate":
            kept = kept_of(f, keep)
            self._caption(tr("web_library_keep", "Keep"), top=0)
            sizes = {file["path"]: file["size"] for file in f.get("files") or []}
            for index, copy in enumerate(details.get("items") or []):
                path = copy[0]
                extension = path.rsplit(".", 1)[-1].upper() if "." in name(path) else ""
                words = [extension, human_size(sizes.get(path, 0))]
                clue = (details.get("suspect") or {}).get(path)
                if clue:
                    words.append(
                        tr("web_library_suspect_copy", "suspect: {clue}").format(
                            clue=clue_text(clue)
                        )
                    )
                if kept == index:
                    words.append(
                        tr("web_library_kept_best", "kept, best quality")
                        if index == details.get("keep")
                        else tr("web_library_kept", "kept")
                    )
                elif kept is not None:
                    words.append(tr("web_library_to_trash", "to the trash"))
                pick = _Pick(short(path), " · ".join(w for w in words if w), mono=True)
                pick.chosen = kept == index
                pick.setToolTip(path)
                pick.clicked.connect(lambda i=index: self.keep.emit(f["id"], i))
                self._body.addWidget(pick)
            if kept is None and details.get("suspect"):
                self._say(
                    tr(
                        "web_library_dup_suspect",
                        "S.O.K usually keeps the FLAC. This one is suspect: you pick. The other copy goes to the S.O.K trash, on the same disk.",
                    )
                )
            elif kept is None:
                self._say(
                    tr(
                        "web_library_dup_pick",
                        "Pick the copy to keep. The other goes to the S.O.K trash, on the same disk.",
                    )
                )
            else:
                self._say(
                    tr(
                        "web_library_dup_say",
                        "The other copy goes to the S.O.K trash, on the same disk. It is emptied after {days} days: until then, the History puts it back.",
                    ).format(days=trash_days)
                )
            if details.get("same_data"):
                self._say(
                    tr(
                        "web_library_same_data",
                        "These copies are hard links of one file: the one in the trash frees no room while the other stays.",
                    ),
                    "caution",
                )
        elif kind == "formats":
            for file in f.get("files") or []:
                self._text(
                    f"{short(file['path'])} · {human_size(file['size'])}",
                    "ink",
                    13,
                    mono=True,
                    top=4,
                )
            self._say(
                tr(
                    "web_library_formats_say",
                    "Each format stays: a reader takes the EPUB, the PDF keeps the layout. Nothing to fix.",
                )
            )
        elif kind in ("name_format", "wrong_season_folder"):
            files = f.get("files") or []
            source = files[0]["path"] if files else ""
            if f.get("target"):
                label = (
                    tr("web_library_new_name", "New name")
                    if kind == "name_format"
                    else tr("web_library_goes_to", "Goes to")
                )
                self._caption(label, top=0)
                self._text(short(f["target"]), "ink", 13, mono=True)
                self._caption(tr("web_library_was", "Was"))
                self._text(short(source), "ink-faint", 13, mono=True)
            else:
                self._say(
                    tr(
                        "web_library_no_name_say",
                        "This name does not follow your format, and S.O.K cannot tell which name to give: rename it yourself, or leave it as is.",
                    )
                )
        elif kind == "missing_episodes":
            missing = details.get("missing") or []
            for season in details.get("seasons") or []:
                self._body.addSpacing(6)
                self._body.addWidget(
                    _Dots(
                        season_word(season["season"]),
                        season["aired"],
                        [
                            m["episode"]
                            for m in missing
                            if m["season"] == season["season"]
                        ],
                    )
                )
            self._caption(tr("web_library_missing", "Missing"))
            rows = []
            for m in missing:
                day = ""
                try:
                    day = datetime.fromisoformat(m["air_date"]).strftime("%d/%m/%Y")
                except (KeyError, TypeError, ValueError):
                    pass
                rows.append((f"S{m['season']:02d}E{m['episode']:02d}", m["title"], day))
            self._body.addWidget(_Missing(rows))
            self._say(
                tr(
                    "web_library_episodes_say",
                    "Only the episodes already aired count, in the seasons you have, without the specials. S.O.K downloads nothing: the list is a reminder.",
                )
            )
        elif kind == "missing_tracks":
            self._caption(tr("web_library_missing", "Missing"), top=0)
            self._body.addWidget(
                _Missing(
                    [
                        (f"{m['number']:02d}", m["title"], "")
                        for m in details.get("missing") or []
                    ]
                )
            )
            source = (
                "MusicBrainz" if details.get("source") == "musicbrainz" else "Deezer"
            )
            self._say(
                tr(
                    "web_library_tracks_say",
                    "The album is known for sure ({source}): with editions that differ, S.O.K says nothing.",
                ).format(source=source)
            )
        elif kind == "suspect_flac":
            tracks = details.get("suspect") or []
            rows = [
                (_track_code(t["path"]), _track_title(t["path"]), clue_text(t))
                for t in tracks
            ]
            rest = (details.get("tracks") or 0) - len(tracks)
            if rest > 0:
                rows.append(
                    (
                        "",
                        trn(
                            "web_library_suspect_rest",
                            rest,
                            "{n} other track, nothing suspect",
                            "{n} other tracks, nothing suspect",
                        ),
                        "",
                    )
                )
            self._body.addWidget(_Missing(rows, suspect=True))
            self._say(
                tr(
                    "web_library_suspect_say",
                    "These tracks were likely made from a compressed file (MP3, AAC…). Nothing moves: it is for info.",
                )
            )
        elif kind == "missing_volumes":
            self._caption(tr("web_library_missing", "Missing"), top=0)
            self._body.addWidget(
                _Missing(
                    [
                        (
                            f"#{n}",
                            tr("web_library_volume", "Volume {n}").format(n=n),
                            "",
                        )
                        for n in details.get("missing") or []
                    ]
                )
            )
            self._say(
                tr(
                    "web_library_volumes_say",
                    "Only the volumes between your first and your last count: S.O.K does not know where a series ends.",
                )
            )
        elif kind == "not_compared":
            self._say(
                tr(
                    "web_library_not_compared_say",
                    "TMDB numbers these episodes otherwise (often an anime): S.O.K does not compare them. With a TVDB key, it tries TVDB too.",
                )
            )
        elif kind == "unidentified":
            self._caption(tr("web_library_in_library", "In your library"), top=0)
            self._text(short(f.get("folder") or ""), "ink", 13, mono=True)
            self._caption(
                tr("web_library_which_edition", "Which edition?")
                if f["media_type"] == "music"
                else tr("web_library_which_series", "Which series?")
            )
            for index, candidate in enumerate(details.get("candidates") or []):
                if candidate.get("tracks"):
                    sub = trn(
                        "web_library_tracks",
                        candidate["tracks"],
                        "{n} track",
                        "{n} tracks",
                    )
                    if candidate.get("artist"):
                        sub += f" · {candidate['artist']}"
                else:
                    sub = candidate.get("overview") or ""
                pick = _Pick(
                    candidate_title(candidate),
                    sub,
                    mono=False,
                    poster=candidate.get("poster") or "",
                )
                pick.clicked.connect(lambda i=index: self.choose.emit(f["id"], i))
                self._body.addWidget(pick)
            none = _Pick(none_text(f), "", mono=False)
            none.clicked.connect(lambda: self.choose.emit(f["id"], None))
            self._body.addWidget(none)
            self._say(
                tr(
                    "web_library_ident_album_say",
                    "S.O.K is not sure which edition this is. Pick yours, once: S.O.K keeps it and compares the album at once, without “Fix”.",
                )
                if f["media_type"] == "music"
                else tr(
                    "web_library_ident_series_say",
                    "S.O.K is not sure which series this is. Pick the right one, once: S.O.K keeps it and compares its episodes at once, without “Fix”.",
                )
            )
        elif kind in FOLDER_KINDS:
            self._caption(tr("web_library_folder", "Folder"), top=0)
            self._text(short(f.get("folder") or ""), "ink", 13, mono=True)
            if f.get("files"):
                self._caption(tr("web_library_inside", "What it holds"))
                self._body.addWidget(
                    _Missing(
                        [
                            ("", name(file["path"]), human_size(file["size"]))
                            for file in f["files"]
                        ]
                    )
                )
            self._say(
                tr(
                    "web_library_empty_say",
                    "The folder is empty: it is removed, nothing else. If it is no longer empty when you fix, it stays.",
                )
                if kind == "empty_folder"
                else tr(
                    "web_library_no_media_say",
                    "No media left, only side files. The whole folder goes to the S.O.K trash, emptied after {days} days.",
                ).format(days=trash_days)
            )

        keys = []
        # The file manager shows what Fix would move; not what is missing.
        where = (
            f.get("folder")
            if kind == "suspect_flac"
            else (f["files"][0]["path"] if f.get("files") else None) or f.get("folder")
        )
        if where and kind not in ("missing_episodes", "missing_tracks", "unidentified"):
            key, default = file_manager_key()
            reveal = KeyButton(tr(key, default), small=True)
            reveal.clicked.connect(lambda: self.reveal.emit(where))
            keys.append(reveal)
        leave = KeyButton(
            tr("web_library_show_again", "Show again")
            if f.get("left")
            else tr("web_library_leave", "Leave as is"),
            small=True,
        )
        leave.clicked.connect(lambda: self.leave.emit(f["id"], not f.get("left")))
        keys.append(leave)
        self._keys(keys)
        self._restyle()
        self.update()
        self.light_changed.emit()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        rect = QRectF(self.rect())
        if not self.inline_light:
            p.fillRect(rect, parse_color(c["bg"]))
            self.paint_light_into(p, QPointF(0, 0), rect)
        p.setPen(QPen(parse_color(c["line"]), 1))
        p.drawLine(QPointF(0.5, 0), QPointF(0.5, rect.height()))
        p.end()


# ---------------------------------------------------------------- The page


class LibraryPage(QWidget):
    """The check of the library: the last report, its fixes, a new check.

    Signals:
        light_changed: The light of the page moved.
        history_requested: Open the History.
    """

    light_changed = Signal()
    history_requested = Signal()

    def __init__(self, store: Optional[LibraryStore] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.store = store or default_store()
        self._runner = WorkerRunner(self)
        self._tasks = WorkerRunner(self)
        self._summary: Optional[Dict[str, Any]] = None
        self._running: Optional[Dict[str, Any]] = None
        self._keep: Dict[str, int] = {}
        self._filter = "all"
        self._open_id: Optional[str] = None
        self._done: Optional[Dict[str, Any]] = None
        self._rows: List[FindingRow] = []
        self._list_labels: List[QLabel] = []
        self._build()
        self.retranslateUi()

    # ------------------------------------------------------------ Build

    def _build(self) -> None:
        columns = QHBoxLayout(self)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)
        self._stack = QStackedWidget()
        columns.addWidget(self._stack, 1)

        # Never checked: one sentence and a key.
        empty = QWidget()
        empty.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        empty_layout = QVBoxLayout(empty)
        empty_layout.setContentsMargins(120, 0, 120, 40)
        empty_layout.addStretch()
        self._empty_title = QLabel()
        title = ui_font(52, 650)
        title.setLetterSpacing(title.SpacingType.AbsoluteSpacing, -2.08)
        self._empty_title.setFont(title)
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_title.setTextFormat(Qt.TextFormat.RichText)
        empty_layout.addWidget(self._empty_title)
        empty_layout.addSpacing(12)
        self._empty_text = _label(17)
        self._empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_text.setFixedWidth(600)
        text_row = QHBoxLayout()
        text_row.addStretch()
        text_row.addWidget(self._empty_text)
        text_row.addStretch()
        empty_layout.addLayout(text_row)
        empty_layout.addSpacing(26)
        self._check_now = KeyButton("", primary=True)
        self._check_now.clicked.connect(lambda: self.start_check())
        key_row = QHBoxLayout()
        key_row.addStretch()
        key_row.addWidget(self._check_now)
        key_row.addStretch()
        empty_layout.addLayout(key_row)
        empty_layout.addStretch()
        self._stack.addWidget(empty)

        # The report: heading, filters and list in a scroll, the keys under.
        main = QWidget()
        main.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        scroll = QScrollArea()
        thin_scroll_bar(scroll)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setStyleSheet("background: transparent;")
        content = QWidget()
        content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        left = QVBoxLayout(content)
        left.setContentsMargins(26, 40, 40, 20)
        left.setSpacing(0)
        scroll.setWidget(content)
        self._scroll = scroll

        head = QVBoxLayout()
        head.setContentsMargins(14, 0, 14, 0)
        head.setSpacing(0)
        self._kicker = _small_caps(QLabel())
        head.addWidget(self._kicker)
        head.addSpacing(8)
        self._title = QLabel()
        self._title.setFont(ui_font(52, 650))
        self._title.setTextFormat(Qt.TextFormat.RichText)
        self._title.setWordWrap(True)
        head.addWidget(self._title)
        head.addSpacing(12)
        self._lead = _label(17)
        self._lead.setTextFormat(Qt.TextFormat.RichText)
        head.addWidget(self._lead)
        self._warnings = _label(14)
        head.addSpacing(10)
        head.addWidget(self._warnings)
        left.addLayout(head)

        # The progress of a check.
        self._progress = QWidget()
        progress = QVBoxLayout(self._progress)
        progress.setContentsMargins(14, 18, 14, 0)
        progress.setSpacing(8)
        self._bar = _Bar()
        progress.addWidget(self._bar)
        self._where = _label(13, mono=True)
        self._where.setWordWrap(False)
        progress.addWidget(self._where)
        progress.addSpacing(20)
        self._steps = _Steps()
        progress.addWidget(self._steps)
        left.addWidget(self._progress)

        left.addSpacing(22)
        self._filters = _Filters()
        self._filters.chosen.connect(self._choose_filter)
        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(14, 0, 14, 0)
        filter_row.addWidget(self._filters, 1)
        left.addLayout(filter_row)
        left.addSpacing(6)
        self._list = QVBoxLayout()
        self._list.setSpacing(2)
        left.addLayout(self._list)
        left.addStretch()
        main_layout.addWidget(scroll, 1)

        dock = QHBoxLayout()
        dock.setContentsMargins(40, 14, 40, 28)
        dock.setSpacing(10)
        self._fix_btn = KeyButton("", primary=True)
        self._fix_btn.set_shortcut(shortcut_label("↩"))
        self._fix_btn.clicked.connect(self.fix)
        self._history_btn = KeyButton("")
        self._history_btn.clicked.connect(self.history_requested.emit)
        self._again_btn = KeyButton("")
        self._again_btn.clicked.connect(lambda: self.start_check())
        self._stop_btn = KeyButton("")
        self._stop_btn.clicked.connect(self.stop_check)
        for key in (self._fix_btn, self._history_btn, self._again_btn, self._stop_btn):
            dock.addWidget(key)
        self._note = _label(13)
        dock.addWidget(self._note, 1)
        main_layout.addLayout(dock)
        self._stack.addWidget(main)

        self._scene = LibraryScene()
        self._scene.keep.connect(self._set_keep)
        self._scene.choose.connect(self._choose_identity)
        self._scene.leave.connect(self._leave)
        self._scene.reveal.connect(reveal_in_file_manager)
        scene_scroll = QScrollArea()
        thin_scroll_bar(scene_scroll)
        scene_scroll.setWidgetResizable(True)
        scene_scroll.setFrameShape(QFrame.Shape.NoFrame)
        scene_scroll.setFixedWidth(side_width(1440))
        scene_scroll.setWidget(self._scene)
        self._scene_scroll = scene_scroll
        self._panel = SidePanel(
            self, columns, scene_scroll, lambda: tr("back_to_list", "List")
        )
        scene_scroll.viewport().setStyleSheet("background: transparent;")
        self._scene.light_changed.connect(self.light_changed.emit)
        self._panel.moved.connect(self.light_changed.emit)
        scene_scroll.verticalScrollBar().valueChanged.connect(self.light_changed)

        # Cmd+Return fixes, as Cmd+R renames on the media pages.
        fix = QShortcut(QKeySequence("Ctrl+Return"), self)
        fix.activated.connect(self.fix)

    def light_source(self):
        if self._panel.narrow or not self._scene_scroll.isVisible():
            return None
        return self._scene

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self._panel.fit(self.width())
        self._scene.inline_light = not self._panel.narrow
        self.light_changed.emit()
        self._scene_scroll.setFixedWidth(self._panel.column_width(self.width()))
        fit_display([self._title, self._empty_title], self.width())

    def _restyle(self) -> None:
        c = _palette(self)
        for label, role in (
            (self._kicker, "ink-faint"),
            (self._title, "ink"),
            (self._lead, "ink-muted"),
            (self._warnings, "caution"),
            (self._where, "ink-faint"),
            (self._note, "ink-faint"),
            (self._empty_title, "ink"),
            (self._empty_text, "ink-muted"),
        ):
            family = f'font-family: "{Theme.MONO}";' if label is self._where else ""
            label.setStyleSheet(f"color: {c[role]}; background: transparent; {family}")
        for label in self._list_labels:
            label.setStyleSheet(f"color: {c['ink-faint']}; background: transparent;")

    def changeEvent(self, e):  # noqa: N802 - Qt API
        super().changeEvent(e)
        if e.type() in (e.Type.StyleChange, e.Type.PaletteChange):
            self._restyle()
            self._render()

    def retranslateUi(self) -> None:
        self._panel.retranslate()
        self._check_now.setText(tr("web_library_check_now", "Check now"))
        self._fix_btn.setText(tr("web_library_fix", "Fix"))
        self._history_btn.setText(tr("web_library_see_history", "See the history"))
        self._again_btn.setText(tr("web_library_check_again", "Check again"))
        self._stop_btn.setText(tr("web_library_stop", "Stop"))
        self.refresh()

    # ------------------------------------------------------------ State

    def refresh(self) -> None:
        """Read the last report again and show it."""
        if self._running is None:
            self._summary = self.store.summary()
        self._render()

    def _findings(self) -> List[Dict[str, Any]]:
        if not self._summary:
            return []
        return self._summary["report"]["findings"]

    def _status(self, finding: Dict[str, Any]) -> str:
        return status_of(finding, self._keep)

    def _muted(self, text: str) -> str:
        c = _palette(self)
        return f"<span style='color:{c['ink-muted']}'>{_html(text)}</span>"

    def _render(self) -> None:
        c = _palette(self)
        never = self._summary is None and self._running is None
        self._stack.setCurrentIndex(0 if never else 1)
        if never:
            self._empty_title.setText(
                _html(tr("web_library_never_1", "Not checked"))
                + self._muted(tr("web_library_never_2", " yet."))
            )
            self._empty_text.setText(
                tr(
                    "web_library_never_text",
                    "S.O.K reads your destination folders and says what to look at: duplicates, names to fix, episodes and tracks missing, empty folders. Nothing moves before you fix.",
                )
            )
            self._scene_scroll.setVisible(False)
            self._restyle()
            self.light_changed.emit()
            return
        self._scene_scroll.setVisible(True)
        running = self._running
        findings = self._findings()
        shown = [f for f in findings if self._status(f) != LEFT]
        counts = {s: 0 for s in (READY, PICK, IDENT, INFO, LEFT)}
        for finding in findings:
            counts[self._status(finding)] += 1
        report = self._summary["report"] if self._summary else None

        # The heading.
        self._progress.setVisible(running is not None)
        self._warnings.setVisible(False)
        if running is not None:
            started = _local(running.get("started"))
            self._kicker.setText(
                tr(
                    "web_library_running_since", "Check in progress · started at {time}"
                ).format(time=started.strftime("%H:%M") if started else "")
            )
            self._title.setText(
                _html(tr("web_library_running_1", "Reading"))
                + " "
                + self._muted(tr("web_library_running_2", "the library."))
            )
            flac = bool(get_config_manager().get("find_suspect_flac", True))
            self._lead.setText(
                _html(
                    tr(
                        "web_library_running_text_flac",
                        "No file is changed. S.O.K reads the names and sizes, then the sound of the FLAC (long the first time), then the services say what the series and albums lack.",
                    )
                    if flac
                    else tr(
                        "web_library_running_text",
                        "Names and sizes only: no file is opened or changed. Then the services say what the series and albums lack.",
                    )
                )
            )
            phase = running.get("phase", PURGE)
            self._steps.set_phase(phase, flac)
            total = running.get("total") or 0
            self._bar.set_value(
                (running.get("done") or 0) / total
                if phase in (ONLINE, FLAC) and total
                else None
            )
            if phase == PURGE:
                self._where.setText(
                    tr("web_library_phase_purge", "Emptying the old days of the trash")
                )
            elif phase == READ:
                folders = trn(
                    "web_library_folders_read",
                    running.get("folders") or 0,
                    "{n} folder read",
                    "{n} folders read",
                )
                folder = running.get("folder")
                self._where.setText(
                    f"{display_path_text(folder)} · {folders}" if folder else folders
                )
            elif phase == FLAC:
                self._where.setText(
                    tr(
                        "web_library_phase_flac", "Sound of the FLAC · {done} / {total}"
                    ).format(
                        done=number_text(running.get("done") or 0),
                        total=number_text(total),
                    )
                )
            else:
                kind = type_names().get(running.get("media_type") or "", "")
                self._where.setText(f"{kind} · {running.get('done', 0)} / {total}")
        elif self._done is not None:
            done = self._done
            moment = _local(done["at"])
            self._kicker.setText(
                tr("web_library_fixed_at", "Fixed at {time}").format(
                    time=moment.strftime("%H:%M") if moment else ""
                )
            )
            self._title.setText(
                _html(
                    trn(
                        "web_library_n_fixed",
                        len(done["fixed"]),
                        "{n} point",
                        "{n} points",
                    )
                )
                + " "
                + self._muted(tr("web_library_fixed_word", "fixed."))
            )
            lines = [
                _html(
                    ", ".join(
                        done_parts(
                            [f for f in done["findings"] if f["id"] in done["fixed"]]
                        )
                    )
                    + "."
                )
                + f" <b style='color:{c['ink']}; font-weight:500'>"
                + _html(tr("web_library_undo_hint", "Everything can be undone"))
                + "</b> "
                + _html(tr("web_library_undo_hint_2", "from the History."))
            ]
            for finding_id, reason in done["left"].items():
                finding = next(
                    (f for f in done["findings"] if f["id"] == finding_id), None
                )
                if finding is not None:
                    lines.append(
                        f"<span style='color:{c['caution']}'>"
                        + _html(f"{row_title(finding)}: {left_reason(reason)}.")
                        + "</span>"
                    )
            self._lead.setText("<br>".join(lines))
        elif report is not None:
            assert self._summary is not None
            moment = _local(self._summary["date"])
            when = when_text(moment) if moment else ""
            checked = tr("web_library_checked", "Checked {when}").format(when=when)
            if not report.get("complete", True):
                checked = f"{tr('web_library_partial', 'Partial check')} · {checked}"
            self._kicker.setText(checked)
            if shown:
                self._title.setText(
                    _html(
                        trn(
                            "web_library_n_points",
                            len(shown),
                            "{n} point",
                            "{n} points",
                        )
                    )
                    + " "
                    + self._muted(tr("web_library_to_look_at", "to look at."))
                )
            else:
                self._title.setText(
                    _html(tr("web_library_clean_1", "Nothing"))
                    + " "
                    + self._muted(tr("web_library_clean_2", "to report."))
                )
            roots = [r for r in report.get("roots") or [] if r.get("available")]
            roots_text = (
                display_path_text(roots[0]["path"])
                if len(roots) == 1
                else trn(
                    "web_library_n_folders", len(roots), "{n} folder", "{n} folders"
                )
            )
            lead = tr("web_library_lead_in", "In {roots}, {files}.").format(
                roots=roots_text, files=self._files_text(report["counts"])
            )
            if shown:
                lead += f" {lead_counts(counts)}."
            else:
                lead += " " + tr(
                    "web_library_clean_text",
                    "No duplicate, no name to fix, no episode or track missing.",
                )
            self._lead.setText(_html(lead))
            warnings = warnings_of(report, type_names())
            self._warnings.setText("\n".join(warnings))
            self._warnings.setVisible(bool(warnings))

        # The filters and the list.
        self._render_list(findings, shown, counts, running is not None)

        # The keys.
        ready = [f for f in shown if self._status(f) == READY]
        self._fix_btn.set_count(len(ready))
        self._fix_btn.setEnabled(bool(ready))
        self._fix_btn.setVisible(running is None and self._done is None and bool(shown))
        self._history_btn.setVisible(running is None and self._done is not None)
        self._again_btn.setVisible(running is None)
        self._stop_btn.setVisible(running is not None)
        self._note.setText(
            tr(
                "web_library_fix_note",
                "Nothing moves before “Fix”. Each fix goes to the History and can be undone.",
            )
            if running is None and self._done is None and shown
            else ""
        )

        # The scene.
        open_finding = self._open_finding()
        if open_finding is not None and running is None:
            self._scene.show_finding(open_finding, self._keep, self._trash_days())
        else:
            posters = [
                f["details"]["poster"] for f in findings if f["details"].get("poster")
            ]
            unique = list(dict.fromkeys(posters))[:3]
            self._scene.show_library(
                report["counts"] if report else {},
                unique,
                self._files_text(report["counts"]) if report else "",
                running is not None,
            )
        for row in self._rows:
            row.set_selected(
                open_finding is not None and row.finding["id"] == open_finding["id"]
            )
        self._restyle()
        self.light_changed.emit()

    def _files_text(self, counts: Dict[str, int]) -> str:
        total = sum(
            counts.get(key, 0)
            for key in ("movies", "episodes", "tracks", "books", "games")
        )
        return trn("web_n_files", total, "{n} file", "{n} files")

    def _visible(self) -> List[Dict[str, Any]]:
        findings = self._findings()
        if self._done is not None:
            return [f for f in findings if self._status(f) not in (READY, LEFT)]
        if self._filter == "all":
            return [f for f in findings if self._status(f) != LEFT]
        return [f for f in findings if self._status(f) == self._filter]

    def _open_finding(self) -> Optional[Dict[str, Any]]:
        visible = self._visible()
        found = next((f for f in self._findings() if f["id"] == self._open_id), None)
        if found is not None:
            return found
        if self._done is not None:
            return None
        return visible[0] if visible else None

    def _render_list(
        self,
        findings: List[Dict[str, Any]],
        shown: List[Dict[str, Any]],
        counts: Dict[str, int],
        running: bool,
    ) -> None:
        while self._list.count():
            item = self._list.takeAt(0)
            widget = item.widget() if item else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._rows, self._list_labels = [], []
        self._filters.setVisible(bool(findings) and not running)
        if running:
            return
        if self._done is not None:
            visible = self._visible()
            self._filters.set_items(
                [("still", tr("web_library_still", "Still to look at"), len(visible))],
                "still",
            )
        else:
            labels = {
                "all": tr("web_library_filter_all", "All"),
                READY: tr("web_library_filter_ready", "Ready"),
                PICK: tr("web_library_filter_pick", "To pick"),
                IDENT: tr("web_library_filter_ident", "To identify"),
                INFO: tr("web_library_filter_info", "For info"),
                LEFT: tr("web_library_filter_left", "Left"),
            }
            items = []
            for key in FILTERS:
                n = len(shown) if key == "all" else counts.get(key, 0)
                if key == "all" or n or self._filter == key:
                    items.append((key, labels[key], n))
            self._filters.set_items(items, self._filter)
            visible = self._visible()
        names = type_names()
        order = {media: i for i, media in enumerate(MEDIA_ORDER)}
        visible = sorted(visible, key=lambda f: order.get(f["media_type"], 9))
        last_type = None
        for finding in visible:
            if finding["media_type"] != last_type:
                last_type = finding["media_type"]
                n = sum(1 for f in visible if f["media_type"] == last_type)
                label = _small_caps(QLabel(f"{names.get(last_type, last_type)}  {n}"))
                label.setContentsMargins(14, 14, 14, 6)
                self._list_labels.append(label)
                self._list.addWidget(label)
            sub = row_sub(finding, self._keep)
            if finding["kind"] in FOLDER_KINDS:
                sub = short(sub)
            row = FindingRow(finding, self._status(finding), sub)
            row.clicked.connect(lambda f=finding: self._open(f["id"]))
            self._rows.append(row)
            self._list.addWidget(row)

    def _trash_days(self) -> int:
        try:
            return int(get_config_manager().get("library_trash_days", 30))
        except (TypeError, ValueError):
            return 30

    # ------------------------------------------------------------ Actions

    def _choose_filter(self, key: str) -> None:
        if key == "still":
            return
        self._filter = key
        self._open_id = None
        self._render()

    def _open(self, finding_id: str) -> None:
        self._open_id = finding_id
        self._render()
        self._panel.open()

    def _set_keep(self, finding_id: str, index: int) -> None:
        self._keep[finding_id] = index
        self._open_id = finding_id
        self._render()

    def is_running(self) -> bool:
        return self._running is not None

    def start_check(self, auto: bool = False) -> None:
        """Check the library in the background (nothing when one runs)."""
        if self._running is not None:
            return
        if not self.store.all_roots():
            if not auto:
                message_box.information(
                    self,
                    tr("web_library", "Library"),
                    tr(
                        "web_library_no_destination",
                        "Add a destination folder in the settings first.",
                    ),
                )
            return
        self._done = None
        self._open_id = None
        self._running = {
            "started": datetime.now().astimezone().isoformat(),
            "phase": PURGE,
        }
        worker = LibraryCheckWorker(self.store, auto=auto)
        self._runner.run(
            worker,
            self._check_ended,
            self._check_failed,
            on_progress=self._check_progress,
        )
        self._render()

    def _check_progress(self, values: Dict[str, Any]) -> None:
        if self._running is not None:
            self._running.update(values)
            self._render()

    def _check_ended(self, state: str) -> None:
        self._running = None
        self._keep = {}
        self.refresh()

    def _check_failed(self, error: str) -> None:
        self._running = None
        self.refresh()
        message_box.critical(
            self, tr("error", "Error"), f"{tr('error_prefix', 'Error:')} {error}"
        )

    def stop_check(self) -> None:
        self._runner.stop(cancel=True)
        self._running = None
        self.refresh()

    def fix(self) -> None:
        """Fix the points ready, as one operation of the History."""
        if (
            self._running is not None
            or self._done is not None
            or self._tasks.is_running()
        ):
            return
        ready = [f for f in self._findings() if self._status(f) == READY]
        if not ready:
            return
        keep = {
            f["id"]: kept for f in ready if (kept := kept_of(f, self._keep)) is not None
        }
        ids = [f["id"] for f in ready]

        def ended(result: Any) -> None:
            if isinstance(result, StoreError):
                self.refresh()
                return
            self._done = {
                "fixed": list(result.fixed),
                "left": dict(result.left),
                "findings": ready,
                "at": datetime.now().astimezone().isoformat(),
            }
            self._keep, self._open_id = {}, None
            self.refresh()

        self._tasks.run(
            LibraryTaskWorker(lambda: self.store.fix(ids, keep)),
            ended,
            self._task_failed,
        )

    def _choose_identity(self, finding_id: str, candidate: Optional[int]) -> None:
        if self._tasks.is_running():
            return
        finding = next((f for f in self._findings() if f["id"] == finding_id), None)

        def ended(result: Any) -> None:
            self.refresh()
            # The point became what the series or album lacks, or went.
            again = next(
                (
                    f
                    for f in self._findings()
                    if finding is not None
                    and f["folder"] == finding["folder"]
                    and f["media_type"] == finding["media_type"]
                ),
                None,
            )
            self._open_id = again["id"] if again else None
            self._render()

        self._tasks.run(
            LibraryTaskWorker(lambda: self.store.choose(finding_id, candidate)),
            ended,
            self._task_failed,
        )

    def _leave(self, finding_id: str, left: bool) -> None:
        try:
            self.store.leave(finding_id, left)
        except StoreError:
            pass
        if left and self._filter != LEFT:
            visible = [f for f in self._visible() if f["id"] != finding_id]
            self._open_id = visible[0]["id"] if visible else None
        self.refresh()

    def _task_failed(self, error: str) -> None:
        self.refresh()
        message_box.critical(
            self, tr("error", "Error"), f"{tr('error_prefix', 'Error:')} {error}"
        )

    def stop_workers(self) -> None:
        self._runner.stop(cancel=True)
        self._tasks.stop()


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _local(value: Optional[str]) -> Optional[datetime]:
    """A date of the report (UTC) in local time, naive."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment


def short(path: str) -> str:
    """A path with "~" for the home folder, its last folders when long."""
    from pathlib import Path

    return display_path(Path(path), 64) if path else ""


def display_path_text(path: str) -> str:
    from pathlib import Path

    return display_path(Path(path), 48)


__all__ = ["LibraryPage", "LibraryScene", "FindingRow", "default_store"]
