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
lossy one (MP3) the library has (music_better_version), whether the library
check reads the sound of the FLAC to find suspect ones (find_suspect_flac,
on by default), and whether a sort writes the tags of the album into the
tracks (music_write_tags, with music_replace_tags), off by default. The tags
are never written with hard links: their switches are greyed then
(follow_mode).
"""

from __future__ import annotations

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from sok.core.history import LINK, MOVE
from sok.ui.components.settings.layout import Lines, SwitchLine
from sok.ui.i18n import tr
from sok.ui.theme import ui_font


class MusicSection(QWidget):
    """Replacing an MP3 with a FLAC, finding suspect FLAC, and the tags of
    the tracks."""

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

        self._suspect = SwitchLine()
        self._suspect.box.toggled.connect(
            lambda on: self._config.set("find_suspect_flac", on)
        )
        self._suspect_hint = QLabel()
        self._suspect_hint.setObjectName("SettingHint")
        self._suspect_hint.setFont(ui_font(13))
        self._suspect_hint.setWordWrap(True)
        suspect = QWidget()
        suspect_layout = QVBoxLayout(suspect)
        suspect_layout.setContentsMargins(0, 0, 0, 0)
        suspect_layout.setSpacing(6)
        suspect_layout.addWidget(self._suspect)
        suspect_layout.addWidget(self._suspect_hint)
        lines.add(suspect)

        self._tags = SwitchLine()
        self._tags.box.toggled.connect(self._on_tags)
        self._replace = SwitchLine()
        self._replace.setContentsMargins(16, 0, 0, 0)
        self._replace.box.toggled.connect(
            lambda on: self._config.set("music_replace_tags", on)
        )
        self._tags_hint = QLabel()
        self._tags_hint.setObjectName("SettingHint")
        self._tags_hint.setFont(ui_font(13))
        self._tags_hint.setWordWrap(True)
        tags = QWidget()
        tags_layout = QVBoxLayout(tags)
        tags_layout.setContentsMargins(0, 0, 0, 0)
        tags_layout.setSpacing(6)
        tags_layout.addWidget(self._tags)
        tags_layout.addWidget(self._replace)
        tags_layout.addWidget(self._tags_hint)
        lines.add(tags)
        self._mode = MOVE

    def _on_tags(self, on: bool) -> None:
        self._config.set("music_write_tags", on)
        self._follow()

    def follow_mode(self, mode: str) -> None:
        """Grey the tags with hard links: the file is the one of the torrent."""
        self._mode = mode
        self._follow()
        self._retranslate_tags()

    def _follow(self) -> None:
        link = self._mode == LINK
        self._tags.box.setEnabled(not link)
        self._tags.setEnabled(not link)
        on = self._tags.box.isChecked() and not link
        self._replace.box.setEnabled(on)
        self._replace.setEnabled(on)

    def load(self) -> None:
        """Load settings values into UI."""
        self._better.box.blockSignals(True)
        self._better.box.setChecked(bool(self._config.get("music_better_version")))
        self._better.box.blockSignals(False)
        self._suspect.box.blockSignals(True)
        self._suspect.box.setChecked(bool(self._config.get("find_suspect_flac", True)))
        self._suspect.box.blockSignals(False)
        for line, key in (
            (self._tags, "music_write_tags"),
            (self._replace, "music_replace_tags"),
        ):
            line.box.blockSignals(True)
            line.box.setChecked(bool(self._config.get(key)))
            line.box.blockSignals(False)
        self._mode = self._config.get("file_mode", MOVE)
        self._follow()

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
        self._suspect.label.setText(tr("find_suspect_flac", "Find suspect FLAC"))
        self._suspect_hint.setText(
            tr(
                "find_suspect_flac_hint",
                "S.O.K reads the sound of each FLAC, WAV and AIFF, at the analysis "
                "and at the library check. The first time takes a while, about a second and a "
                "half per track; then only new tracks are read. A suspect FLAC "
                "never replaces anything on its own.",
            )
        )
        self._tags.label.setText(
            tr("music_write_tags", "Write the information into the tracks")
        )
        self._replace.label.setText(
            tr("music_replace_tags", "Replace the information already there")
        )
        self.load()
        self._retranslate_tags()

    def _retranslate_tags(self) -> None:
        if self._mode == LINK:
            self._tags_hint.setText(
                tr(
                    "music_write_tags_link",
                    "Not with hard links: the track is the one of the torrent, "
                    "it must not change. Choose Copy or Move.",
                )
            )
            return
        self._tags_hint.setText(
            tr(
                "music_write_tags_hint",
                "Artist, album, title, track and disc numbers, year, genre, "
                "cover, and the MusicBrainz identifiers. With Replace off, only "
                "the empty fields are filled. A field the service does not know "
                "is never erased. MP3, FLAC, M4A, OGG and Opus.",
            )
        )
