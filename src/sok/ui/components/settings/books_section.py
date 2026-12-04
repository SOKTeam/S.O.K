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
"""Books section for settings page.

Whether a sort writes the series into the books and comics
(book_write_series, with book_replace_series): off by default. Never with
hard links: the switches are greyed then (follow_mode). See
file_operations/book_sheets.py.
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sok.core.history import LINK, MOVE
from sok.ui.components.settings.layout import Lines, SwitchLine
from sok.ui.i18n import tr
from sok.ui.theme import ui_font


class BooksSection(QWidget):
    """The series written into the books and comics."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        lines = Lines()
        layout.addWidget(lines)

        self._series = SwitchLine()
        self._series.box.toggled.connect(self._on_series)
        self._replace = SwitchLine()
        self._replace.setContentsMargins(16, 0, 0, 0)
        self._replace.box.toggled.connect(
            lambda on: self._config.set("book_replace_series", on)
        )
        self._hint = QLabel()
        self._hint.setObjectName("SettingHint")
        self._hint.setFont(ui_font(13))
        self._hint.setWordWrap(True)
        series = QWidget()
        series_layout = QVBoxLayout(series)
        series_layout.setContentsMargins(0, 0, 0, 0)
        series_layout.setSpacing(6)
        series_layout.addWidget(self._series)
        series_layout.addWidget(self._replace)
        series_layout.addWidget(self._hint)
        lines.add(series)
        self._mode = MOVE

    def _on_series(self, on: bool) -> None:
        self._config.set("book_write_series", on)
        self._follow()

    def follow_mode(self, mode: str) -> None:
        """Grey the switches with hard links: the file is the one of the
        torrent."""
        self._mode = mode
        self._follow()
        self._retranslate_hint()

    def _follow(self) -> None:
        link = self._mode == LINK
        self._series.box.setEnabled(not link)
        self._series.setEnabled(not link)
        on = self._series.box.isChecked() and not link
        self._replace.box.setEnabled(on)
        self._replace.setEnabled(on)

    def load(self) -> None:
        """Load settings values into UI."""
        for line, key in (
            (self._series, "book_write_series"),
            (self._replace, "book_replace_series"),
        ):
            line.box.blockSignals(True)
            line.box.setChecked(bool(self._config.get(key)))
            line.box.blockSignals(False)
        self._mode = self._config.get("file_mode", MOVE)
        self._follow()

    def retranslate(self) -> None:
        """Update translatable UI text."""
        self._series.label.setText(
            tr("book_write_series", "Write the series into the files")
        )
        self._replace.label.setText(
            tr("book_replace_series", "Replace the information already there")
        )
        self.load()
        self._retranslate_hint()

    def _retranslate_hint(self) -> None:
        if self._mode == LINK:
            self._hint.setText(
                tr(
                    "book_write_series_link",
                    "Not with hard links: the file is the one of the torrent, "
                    "it must not change. Choose Copy or Move.",
                )
            )
            return
        self._hint.setText(
            tr(
                "book_write_series_hint",
                "The series and the number of the volume, so that Komga, Kavita "
                "or your reader file them in order; in a CBZ also the title, the "
                "author and the year. With Replace off, only the empty fields are "
                "filled. CBZ and EPUB; a CBR, a CB7 or a PDF is sorted without "
                "them.",
            )
        )
