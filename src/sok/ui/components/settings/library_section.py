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
"""Library section for settings page.

The check of the library: the days a file stays in the S.O.K trash, as
words, and whether the app checks the library at launch when the last
check is over a week old (off by default: the app has no weekly check).
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sok.ui.components.settings.layout import ChoiceLine, Lines, SwitchLine
from sok.ui.i18n import tr, trn
from sok.ui.theme import ui_font

TRASH_DAYS = ("7", "30", "90")
DEFAULT_TRASH_DAYS = "30"


class LibrarySection(QWidget):
    """The trash delay and the check at launch."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        lines = Lines()
        layout.addWidget(lines)

        self._trash = ChoiceLine(TRASH_DAYS)
        self._trash.choice.chosen.connect(
            lambda days: self._config.set("library_trash_days", int(days))
        )
        self._trash_hint = self._hint()
        trash = QWidget()
        trash_layout = QVBoxLayout(trash)
        trash_layout.setContentsMargins(0, 0, 0, 6)
        trash_layout.setSpacing(6)
        trash_layout.addWidget(self._trash)
        trash_layout.addWidget(self._trash_hint)
        lines.add(trash)

        self._launch = SwitchLine()
        self._launch.box.toggled.connect(
            lambda on: self._config.set("library_check_at_launch", on)
        )
        self._launch_hint = self._hint()
        launch = QWidget()
        launch_layout = QVBoxLayout(launch)
        launch_layout.setContentsMargins(0, 0, 0, 0)
        launch_layout.setSpacing(6)
        launch_layout.addWidget(self._launch)
        launch_layout.addWidget(self._launch_hint)
        lines.add(launch)

    @staticmethod
    def _hint() -> QLabel:
        hint = QLabel()
        hint.setObjectName("SettingHint")
        hint.setFont(ui_font(13))
        hint.setWordWrap(True)
        return hint

    def load(self) -> None:
        """Load settings values into UI."""
        days = str(self._config.get("library_trash_days", 30))
        self._trash.choice.set_value(days if days in TRASH_DAYS else DEFAULT_TRASH_DAYS)
        self._launch.box.blockSignals(True)
        self._launch.box.setChecked(bool(self._config.get("library_check_at_launch")))
        self._launch.box.blockSignals(False)

    def retranslate(self) -> None:
        """Update translatable UI text."""
        self._trash.name.setText(tr("library_trash_days", "Days in the trash"))
        self._trash.choice.set_texts(
            trn("library_n_days", int(days), "{n} day", "{n} days")
            for days in TRASH_DAYS
        )
        self._trash_hint.setText(
            tr(
                "library_trash_hint",
                "A fix of the library puts duplicates and folders without media "
                "in the S.O.K trash, on the same disk. Until it is emptied, the "
                "History puts them back.",
            )
        )
        self._launch.label.setText(
            tr("library_check_at_launch", "Check the library at launch")
        )
        self._launch_hint.setText(
            tr(
                "library_check_at_launch_hint",
                "When the last check is over a week old. Otherwise S.O.K "
                "checks only when you ask, from the Library.",
            )
        )
        self.load()
