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
"""Music section for settings page.

Whether a track in a lossless format (FLAC) replaces the same track in a
lossy one (MP3) the library has (music_better_version, off by default).
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sok.ui.components.settings.layout import Lines, SwitchLine
from sok.ui.i18n import tr
from sok.ui.theme import ui_font


class MusicSection(QWidget):
    """Replacing an MP3 with a FLAC."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        lines = Lines()
        layout.addWidget(lines)

        self._better = SwitchLine()
        self._better.box.toggled.connect(
            lambda on: self._config.set("music_better_version", on)
        )
        self._better_hint = QLabel()
        self._better_hint.setObjectName("SettingHint")
        self._better_hint.setFont(ui_font(13))
        self._better_hint.setWordWrap(True)
        better = QWidget()
        better_layout = QVBoxLayout(better)
        better_layout.setContentsMargins(0, 0, 0, 0)
        better_layout.setSpacing(6)
        better_layout.addWidget(self._better)
        better_layout.addWidget(self._better_hint)
        lines.add(better)

    def load(self) -> None:
        """Load settings values into UI."""
        self._better.box.blockSignals(True)
        self._better.box.setChecked(bool(self._config.get("music_better_version")))
        self._better.box.blockSignals(False)

    def retranslate(self) -> None:
        """Update translatable UI text."""
        self._better.label.setText(
            tr("music_better_version", "Replace an MP3 with a FLAC")
        )
        self._better_hint.setText(
            tr(
                "music_better_version_hint",
                "An album in FLAC replaces the same album in MP3, once you tap "
                "Replace. Off: both stay.",
            )
        )
        self.load()
