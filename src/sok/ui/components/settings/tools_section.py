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
"""Tools section for settings page.

The programs S.O.K uses when they are there. MKVToolNix reads the
resolution and codec of a video whose name says nothing, to compare it with
a new copy (a better version). S.O.K looks for it on its own
(remux.find_mkvmerge); when it is not found, the user picks mkvmerge. Off,
the quality of a file is read from its name only.
"""

from __future__ import annotations

import os
import sys
from typing import Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from sok.file_operations.remux import find_mkvmerge, mkvmerge_version
from sok.ui.components.base import KeyButton
from sok.ui.components.settings.layout import Lines, SwitchLine, _Leader
from sok.ui.i18n import tr
from sok.ui.theme import ui_font

DOWNLOAD = "mkvtoolnix.download"


def program_in(path: str) -> str:
    """mkvmerge itself when the user picked the macOS app."""
    if path.endswith(".app"):
        inside = os.path.join(path, "Contents", "MacOS", "mkvmerge")
        if os.path.isfile(inside):
            return inside
    return path


def shown_path(path: str) -> str:
    """ "/Applications/MKVToolNix-92.0.app/…/mkvmerge", "~/…" for the home."""
    marker = ".app/Contents/MacOS/"
    if marker in path:
        app, name = path.split(marker, 1)
        path = f"{app}.app/…/{name}"
    home = os.path.expanduser("~")
    if path.startswith(home + os.sep):
        path = "~" + path[len(home) :]
    return path


class _ValueLine(QWidget):
    """name ....... value [key]."""

    def __init__(self, with_key: bool = True, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.name = QLabel()
        self.name.setObjectName("SheetName")
        self.name.setFont(ui_font(14))
        self.value = QLabel()
        self.value.setObjectName("SheetValueMono")
        self.value.setFont(ui_font(13, 400, mono=True))
        self.value.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.key = KeyButton("", small=True)
        layout.addWidget(self.name)
        layout.addWidget(_Leader(), 1)
        layout.addWidget(self.value)
        if with_key:
            layout.addSpacing(12)
            layout.addWidget(self.key)
        else:
            self.key.setParent(self)
            self.key.hide()

    # A long path is cut in its middle: the line keeps the width of the
    # settings.
    MAX_VALUE = 340

    def set_value(self, text: str, warn: bool = False) -> None:
        font = ui_font(13, 400, mono=not warn)
        self.value.setText(
            QFontMetrics(font).elidedText(
                text, Qt.TextElideMode.ElideMiddle, self.MAX_VALUE
            )
        )
        self.value.setToolTip(text)
        self.value.setObjectName("SheetValue" if warn else "SheetValueMono")
        self.value.setProperty("tone", "warn" if warn else "")
        self.value.setFont(font)
        self.value.style().unpolish(self.value)
        self.value.style().polish(self.value)


class ToolsSection(QWidget):
    """MKVToolNix: on or off, where it is, its version."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        # The version of each program, read once.
        self._versions: Dict[str, Optional[str]] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        lines = Lines()
        layout.addWidget(lines)

        self._switch = SwitchLine()
        self._switch.box.toggled.connect(self._on_toggled)
        lines.add(self._switch)
        self._program = _ValueLine()
        self._program.key.clicked.connect(self._choose)
        lines.add(self._program)
        self._version = _ValueLine(with_key=False)
        lines.add(self._version)
        self._hint = QLabel()
        self._hint.setObjectName("SettingHint")
        self._hint.setFont(ui_font(13))
        self._hint.setWordWrap(True)
        self._hint.setTextFormat(Qt.TextFormat.PlainText)
        lines.add(self._hint)

    # ------------------------------------------------------------ program

    def _chosen(self) -> str:
        return str(self._config.get("mkvtoolnix_path", "") or "").strip()

    def program(self) -> Optional[str]:
        """The mkvmerge S.O.K uses when on: the one chosen, else the one
        found; None when neither is there."""
        chosen = self._chosen()
        if chosen:
            return chosen if os.path.isfile(chosen) else None
        return find_mkvmerge()

    def _version_of(self, program: str) -> Optional[str]:
        if program not in self._versions:
            self._versions[program] = mkvmerge_version(program)
        return self._versions[program]

    def _choose(self) -> None:
        start = os.path.dirname(self.program() or "") or (
            "/Applications" if sys.platform == "darwin" else ""
        )
        path, _ = QFileDialog.getOpenFileName(
            self, tr("tools_choose_mkvmerge", "Choose mkvmerge"), start
        )
        if not path:
            return
        path = program_in(path)
        if self._version_of(path) is None:
            self._hint.setText(
                tr("tools_not_mkvmerge", "This program is not mkvmerge.")
            )
            self._hint.setProperty("tone", "warn")
            self._repolish(self._hint)
            return
        self._config.set("mkvtoolnix_path", path)
        self.load()

    def _on_toggled(self, on: bool) -> None:
        self._config.set("use_mkvtoolnix", on)
        self.load()

    @staticmethod
    def _repolish(label: QLabel) -> None:
        label.style().unpolish(label)
        label.style().polish(label)

    # ------------------------------------------------------------ display

    def load(self) -> None:
        """Load settings values into UI."""
        on = self._config.get("use_mkvtoolnix", True) is not False
        self._switch.box.blockSignals(True)
        self._switch.box.setChecked(on)
        self._switch.box.blockSignals(False)
        program = self.program() if on else None
        chosen = bool(self._chosen())
        self._program.setVisible(on)
        self._version.setVisible(on and program is not None)
        self._hint.setProperty("tone", "")
        self._repolish(self._hint)
        if not on:
            self._hint.setText(
                tr(
                    "tools_mkvtoolnix_off",
                    "Off: S.O.K reads the quality of a file from its name only.",
                )
            )
            return
        if program is None:
            self._program.name.setText(tr("tools_program", "Program"))
            self._program.set_value(tr("tools_not_found", "not found"), warn=True)
            self._program.key.setText(tr("tools_choose_mkvmerge", "Choose mkvmerge"))
            self._hint.setText(
                tr(
                    "tools_mkvtoolnix_missing",
                    "S.O.K looked for it in Applications and in the PATH. It is "
                    "free on {site}; without it, the quality is read from the "
                    "file name only.",
                ).format(site=DOWNLOAD)
            )
            return
        self._program.name.setText(
            tr("tools_chosen", "Chosen") if chosen else tr("tools_found", "Found")
        )
        self._program.set_value(shown_path(program))
        self._program.key.setText(tr("tools_change", "Change"))
        self._version.name.setText(tr("tools_version", "Version"))
        self._version.set_value(self._version_of(program) or "?")
        self._hint.setText(
            tr(
                "tools_mkvtoolnix_hint",
                "Reads the resolution and codec of a file whose name says "
                "nothing, to compare two versions.",
            )
        )

    def retranslate(self) -> None:
        """Update translatable UI text."""
        self._switch.label.setText("MKVToolNix")
        self.load()
