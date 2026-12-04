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
"""What a sort writes into the files, on the scene of a page.

The tags of an album on the Music page (tracks_table), the sheet of a book
or a comic on the Books page (sheet_table). Three columns: the field, what
the files have, what S.O.K writes. A field S.O.K writes is in the ink color;
one it keeps repeats the same value, faint, so that what is new shows at a
glance. The last line sums it up: the tracks completed, what happens to the
sheet. See file_operations/album_tags.py (preview_tags) and book_sheets.py
(sheet_summary).
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from sok.file_operations.album_tags import TrackPreview
from sok.file_operations.book_sheets import ADDED, COMPLETE, SheetSummary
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


def book_field_label(field: str) -> str:
    return {
        "series": tr("sheet_field_series", "Series"),
        "number": tr("sheet_field_number", "Number"),
        "title": tr("sheet_field_title", "Volume title"),
        "writer": tr("sheet_field_writer", "Author"),
        "year": tr("tags_field_year", "Year"),
    }[field]


def sheet_state_text(summary: SheetSummary) -> str:
    """What a sort does to the sheet of a file: "ComicInfo.xml added"."""
    if summary.state == COMPLETE:
        return tr("sheet_complete", "already complete")
    if summary.kind == "epub":
        return tr("sheet_epub_completed", "book sheet completed")
    if summary.state == ADDED:
        return tr("sheet_cbz_added", "ComicInfo.xml added")
    return tr("sheet_cbz_completed", "ComicInfo.xml completed")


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


def tracks_table(previews: Sequence[TrackPreview]) -> "TagsTable":
    """The tags of an album: what the tracks have, what S.O.K writes."""
    done = completed(previews)
    return TagsTable(
        tag_rows(previews),
        tr("tags_in_tracks", "In the tracks"),
        (
            tr("tags_completed", "Tracks completed"),
            _count(done, len(previews)),
            bool(done),
        ),
    )


def sheet_table(summary: SheetSummary) -> "TagsTable":
    """The sheet of a book or a comic: what it has, what S.O.K writes."""
    rows = [
        (
            book_field_label(row.field),
            cell_text(row.was),
            cell_text(row.written),
            row.changed,
        )
        for row in summary.rows
    ]
    return TagsTable(
        rows,
        tr("sheet_in_file", "In the file"),
        (
            tr("sheet_in_file", "In the file"),
            sheet_state_text(summary),
            summary.state != COMPLETE,
        ),
    )


# The last line: its label, its value, and whether something is written.
Foot = Tuple[str, str, bool]


class TagsTable(QWidget):
    """What the files have and what S.O.K writes, field by field."""

    LINE = 22
    LABEL = 128

    def __init__(self, rows: List[Row], head: str, foot: Foot):
        super().__init__()
        self._rows = list(rows)
        self._head = head
        self._foot = foot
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
            self._head,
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
        label, value, written = self._foot
        text(0, y, width, label, label_font, "ink-muted")
        p.setFont(value_font)
        p.setPen(parse_color(c["ink"] if written else c["ink-faint"]))
        p.drawText(
            QRectF(0, y, width, self.LINE),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            value,
        )
