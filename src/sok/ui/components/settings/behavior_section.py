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
"""Behavior section for settings page.

The file mode (move, hard link or copy) comes first, then one switch per
behavior: folder creation, posters, backups, subtitles, log. A file the
library already has is compared with it (a better version), so the app
no longer offers to skip duplicates.
"""

from __future__ import annotations

from typing import Dict

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sok.core.history import COPY, LINK, MOVE
from sok.ui.components.settings.layout import ChoiceLine, Lines, Switch, SwitchLine
from sok.ui.i18n import tr
from sok.ui.theme import ui_font

FILE_MODE_LABELS = [
    (MOVE, "file_mode_move", "Move"),
    (LINK, "file_mode_link", "Hard link"),
    (COPY, "file_mode_copy", "Copy"),
]

# (translation key, default, setting) of each switch.
BEHAVIORS = [
    ("create_missing_folders", "Create missing folders", "create_folders"),
    ("download_posters", "Download posters", "download_posters"),
    ("backup_before_rename", "Backup before renaming", "backup_before_rename"),
    ("subtitles_follow_video", "Move subtitles with videos", "subtitles_follow_video"),
    ("log_operations", "Log operations", "log_operations"),
]


class BehaviorSection(QWidget):
    """The file mode and the behaviors of a rename."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        self._toggles: Dict[str, Switch] = {}
        self._lines: Dict[str, SwitchLine] = {}
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        lines = Lines()
        layout.addWidget(lines)
        lines.add(self._create_file_mode_row())
        for _tr_key, _default, config_key in BEHAVIORS:
            line = SwitchLine()
            line.box.toggled.connect(
                lambda checked, k=config_key: self._config.set(k, checked)
            )
            self._toggles[config_key] = line.box
            self._lines[config_key] = line
            lines.add(line)

    def _create_file_mode_row(self) -> QWidget:
        """The file mode as words on its line, and what a hard link does."""
        self._file_mode_line = ChoiceLine(
            [mode for mode, _key, _default in FILE_MODE_LABELS]
        )
        self.file_mode_choice = self._file_mode_line.choice
        self.file_mode_choice.chosen.connect(
            lambda mode: self._config.set("file_mode", mode)
        )
        self._file_mode_hint = QLabel()
        self._file_mode_hint.setObjectName("SettingHint")
        self._file_mode_hint.setFont(ui_font(13))
        self._file_mode_hint.setWordWrap(True)
        box = QWidget()
        box_layout = QVBoxLayout(box)
        box_layout.setContentsMargins(0, 0, 0, 6)
        box_layout.setSpacing(6)
        box_layout.addWidget(self._file_mode_line)
        box_layout.addWidget(self._file_mode_hint)
        return box

    def _translate_file_mode(self) -> None:
        self._file_mode_line.name.setText(tr("file_mode", "File mode"))
        self._file_mode_hint.setText(
            tr(
                "file_mode_hint",
                "A hard link leaves the original in place, so torrents keep "
                "seeding, without using more space. The destination must be on "
                "the same drive.",
            )
        )
        self.file_mode_choice.set_texts(
            tr(key, default) for _mode, key, default in FILE_MODE_LABELS
        )

    def load(self):
        """Load settings values into UI."""
        for key, toggle in self._toggles.items():
            toggle.blockSignals(True)
            toggle.setChecked(self._config.get(key, False))
            toggle.blockSignals(False)
        mode = self._config.get("file_mode", MOVE)
        modes = [m for m, _key, _default in FILE_MODE_LABELS]
        self.file_mode_choice.set_value(mode if mode in modes else MOVE)

    def retranslate(self):
        """Update translatable UI text."""
        self._translate_file_mode()
        for tr_key, default, config_key in BEHAVIORS:
            self._lines[config_key].label.setText(tr(tr_key, default))
        self.load()
