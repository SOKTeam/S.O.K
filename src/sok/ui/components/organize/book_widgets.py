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
"""What the books screen shows of the volumes of a series.

VolumeLines goes under the open series of the list: one line per volume,
its number, its title, what the file was and where its number was read; a
click opens the volume. VolumeChips goes on the scene of a series: one chip
per volume number.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from sok.ui.components.base import parse_color
from sok.ui.theme import Theme, ui_font
from sok.ui.tokens import RADIUS


def _palette(widget: QWidget) -> dict[str, str]:
    return getattr(widget.window(), "c", None) or Theme.DARK


@dataclass
class VolumeLine:
    """A volume under its series.

    Attributes:
        key: The key of its item in the list.
        code: "T01", or "—" without a number.
        title: The title of the volume; "" draws untitled.
        was: The name of the file.
        side: What is written at the right: where its number was read, or
            where it is ("to pick", "sorted").
        side_tone: Palette color of side.
    """

    key: Path
    code: str
    title: str
    was: str
    side: str = ""
    side_tone: str = "ink-faint"


class VolumeLines(QWidget):
    """The volumes of the open series, under its row; the one selected is
    lit. A click on a line emits chosen with the key of its volume."""

    chosen = Signal(object)

    LINE = 46
    INDENT = 14 + 36 + 18

    def __init__(
        self,
        lines: List[VolumeLine],
        current: Optional[Path],
        was_label: str,
        untitled: str,
    ):
        super().__init__()
        self._lines = lines
        self._current = current
        self._was_label = was_label
        self._untitled = untitled
        self.setFixedHeight(len(lines) * self.LINE + 6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(400, self.height())

    def line_at(self, y: float) -> Optional[VolumeLine]:
        index = int(y // self.LINE)
        return self._lines[index] if 0 <= index < len(self._lines) else None

    def mousePressEvent(self, e):  # noqa: N802 - Qt API
        line = self.line_at(e.position().y())
        if line is not None:
            self.chosen.emit(line.key)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        code_font = ui_font(13, 500, mono=True)
        title_font = ui_font(15, 500)
        was_font = ui_font(12, 400, mono=True)
        side_font = ui_font(13)
        code_width = QFontMetrics(code_font).horizontalAdvance("T000") + 14
        # A thin line ties the volumes to their series.
        p.setPen(QPen(parse_color(c["line-strong"]), 1))
        p.drawLine(
            self.INDENT - 14, 4, self.INDENT - 14, len(self._lines) * self.LINE - 8
        )
        for i, line in enumerate(self._lines):
            top = i * self.LINE + 4
            if line.key == self._current:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(parse_color(c["surface-raised"]))
                p.drawRoundedRect(
                    QRectF(self.INDENT - 8, top - 2, self.width() - self.INDENT, 42),
                    RADIUS["tag"],
                    RADIUS["tag"],
                )
                p.setBrush(Qt.BrushStyle.NoBrush)
            side_width = 0
            if line.side:
                p.setFont(side_font)
                side_width = QFontMetrics(side_font).horizontalAdvance(line.side) + 16
                p.setPen(parse_color(c[line.side_tone]))
                p.drawText(
                    QRectF(self.width() - side_width - 8, top, side_width, 22),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    line.side,
                )
            p.setFont(code_font)
            p.setPen(parse_color(c["ink-faint"]))
            p.drawText(self.INDENT, top + 16, line.code)
            x = self.INDENT + code_width
            width = self.width() - x - side_width - 16
            p.setFont(title_font)
            p.setPen(parse_color(c["ink" if line.title else "ink-faint"]))
            p.drawText(
                x,
                top + 16,
                QFontMetrics(title_font).elidedText(
                    line.title or self._untitled,
                    Qt.TextElideMode.ElideRight,
                    int(width),
                ),
            )
            p.setFont(was_font)
            p.setPen(parse_color(c["ink-faint"]))
            p.drawText(
                x,
                top + 34,
                QFontMetrics(was_font).elidedText(
                    f"{self._was_label} {line.was}",
                    Qt.TextElideMode.ElideMiddle,
                    int(width),
                ),
            )
        p.end()


class VolumeChips(QWidget):
    """The volume numbers of a series on the scene, centered, in chips."""

    HEIGHT, GAP, PAD = 30, 6, 10

    def __init__(self, codes: List[str]):
        super().__init__()
        self._codes = codes
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self._height(400))

    def _font(self):
        return ui_font(12, 400, mono=True)

    def _rows(self, width: int) -> List[List[str]]:
        metrics = QFontMetrics(self._font())
        rows: List[List[str]] = [[]]
        used = 0
        for code in self._codes:
            chip = metrics.horizontalAdvance(code) + 2 * self.PAD
            if rows[-1] and used + chip > width:
                rows.append([])
                used = 0
            rows[-1].append(code)
            used += chip + self.GAP
        return rows

    def _height(self, width: int) -> int:
        rows = len(self._rows(width))
        return 16 + rows * self.HEIGHT + (rows - 1) * self.GAP

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self.setFixedHeight(self._height(self.width()))

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self._font()
        metrics = QFontMetrics(font)
        p.setFont(font)
        y = 16.0
        for row in self._rows(self.width()):
            widths = [metrics.horizontalAdvance(code) + 2 * self.PAD for code in row]
            x = (self.width() - sum(widths) - self.GAP * (len(row) - 1)) / 2
            for code, width in zip(row, widths):
                rect = QRectF(x, y, width, self.HEIGHT)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(parse_color(c["surface-raised"]))
                p.drawRoundedRect(rect, 7, 7)
                p.setPen(parse_color(c["ink"]))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, code)
                x += width + self.GAP
            y += self.HEIGHT + self.GAP
        p.end()
