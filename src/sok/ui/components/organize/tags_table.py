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
"""The tags of an album on the scene of the Music page.

Three columns: the field, what the tracks have, what S.O.K writes. A field
S.O.K writes is in the ink color; one it keeps repeats the same value,
faint, so that what is new shows at a glance. The last line counts the
tracks completed. See file_operations/album_tags.py (preview_tags).
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from sok.file_operations.album_tags import TrackPreview
from sok.file_operations.tags_summary import Cell, completed, tag_summary
from sok.ui.components.base import parse_color
from sok.ui.i18n import tr
from sok.ui.theme import Theme, ui_font

# (label, what the tracks have, what S.O.K writes, written).
Row = Tuple[str, str, str, bool]


def _count(k: int, n: int) -> str:
    return tr("tags_count", "{k} of {n}").format(k=k, n=n)


def cell_text(cell: Cell, field: str = "") -> str:
    """A cell of the table in words."""
    if cell.kind == "value":
        return cell.value
    if cell.kind == "count":
        return _count(cell.k, cell.n)
    if cell.kind == "numbers":
        text = cell.low
        if cell.high != cell.low:
            text = tr("tags_range", "{a} to {b}").format(a=cell.low, b=cell.high)
        if cell.no_total:
            text = tr("tags_no_total", "{range}, no total").format(range=text)
        return text
    if cell.kind == "all":
        return tr("tags_all", "all")
    if cell.kind == "fixed":
        return tr("tags_fixed", "{n} fixed").format(n=cell.n)
    if cell.kind == "album_cover":
        return tr("tags_cover_album", "the album's")
    if cell.kind == "ids":
        return tr("tags_ids", "identifiers")
    return tr("tags_none", "none") if field == "cover" else "—"


def field_label(field: str) -> str:
    return {
        "artist": tr("tags_field_artist", "Artist"),
        "albumartist": tr("tags_field_albumartist", "Album artist"),
        "album": tr("tags_field_album", "Album"),
        "title": tr("tags_field_title", "Title"),
        "tracknumber": tr("tags_field_track", "Track"),
        "discnumber": tr("tags_field_disc", "Disc"),
        "date": tr("tags_field_year", "Year"),
        "genre": tr("tags_field_genre", "Genre"),
        "cover": tr("tags_field_cover", "Cover"),
        "musicbrainz": "MusicBrainz",
    }[field]


def tag_rows(previews: Sequence[TrackPreview]) -> List[Row]:
    """The lines of the table for the tracks of an album, in words."""
    return [
        (
            field_label(row.field),
            cell_text(row.was, row.field),
            cell_text(row.written, row.field),
            row.changed,
        )
        for row in tag_summary(previews)
    ]


def _palette(widget: QWidget) -> dict[str, str]:
    return getattr(widget.window(), "c", None) or Theme.DARK


class TagsTable(QWidget):
    """The tags of an album: what the tracks have, what S.O.K writes."""

    LINE = 22
    LABEL = 128

    def __init__(self, previews: Sequence[TrackPreview]):
        super().__init__()
        self._rows = tag_rows(previews)
        self._total = len(previews)
        self._done = completed(previews)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.LINE * (len(self._rows) + 2) + 6)

    def rows(self) -> List[Row]:
        return list(self._rows)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        column = (width - self.LABEL) / 2
        head = ui_font(11, 600)
        head.setLetterSpacing(head.SpacingType.AbsoluteSpacing, 0.88)
        head.setCapitalization(head.Capitalization.AllUppercase)
        label_font, value_font = ui_font(13), ui_font(12, mono=True)

        def text(x: float, y: float, w: float, value: str, font, tone: str) -> None:
            p.setFont(font)
            p.setPen(parse_color(c[tone]))
            shown = QFontMetrics(font).elidedText(
                value, Qt.TextElideMode.ElideRight, int(w - 8)
            )
            p.drawText(
                QRectF(x, y, w, self.LINE),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                shown,
            )

        text(
            self.LABEL,
            0,
            column,
            tr("tags_in_tracks", "In the tracks"),
            head,
            "ink-faint",
        )
        text(
            self.LABEL + column,
            0,
            column,
            tr("tags_sok_writes", "S.O.K writes"),
            head,
            "ink-faint",
        )
        y = self.LINE
        for label, was, written, changed in self._rows:
            p.setPen(QPen(parse_color(c["line"]), 1))
            p.drawLine(0, int(y), width, int(y))
            text(0, y, self.LABEL, label, label_font, "ink-muted")
            text(self.LABEL, y, column, was, value_font, "ink-faint")
            text(
                self.LABEL + column,
                y,
                column,
                written,
                value_font,
                "ink" if changed else "ink-faint",
            )
            y += self.LINE
        p.setPen(QPen(parse_color(c["line"]), 1))
        p.drawLine(0, int(y), width, int(y))
        y += 6
        text(
            0,
            y,
            width,
            tr("tags_completed", "Tracks completed"),
            label_font,
            "ink-muted",
        )
        p.setFont(value_font)
        p.setPen(parse_color(c["ink"] if self._done else c["ink-faint"]))
        p.drawText(
            QRectF(0, y, width, self.LINE),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            _count(self._done, self._total),
        )
