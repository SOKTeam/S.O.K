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
"""An item the library already has: what its row and its scene say.

The Movies and TV Shows screens check, for each Ready item, whether the
library already has its file (sok.library.better_version). Entry.copies
then holds a Verdict per file (None for a file the library lacks), and the
item is in one of these states:

- "" : nothing in the library, sorted as usual;
- BETTER: a better version of a copy; it waits for "Replace";
- UNSURE: the quality of a copy is unknown; it waits for "Replace" too;
- LEFT: every file is already there, as good or better: never sorted,
  unless the user taps "Replace anyway";
- PARTIAL: a season pack whose files the library lacks go, the others
  (already there, as good) stay.

CompareTable is the before / after of the scene of a movie; EpisodeVerdicts
lists the episodes of a season pack with what each is.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from sok.library.better_version import BETTER, NOT_BETTER, UNSURE, Quality, Verdict
from sok.ui.components.base import parse_color
from sok.ui.i18n import tr, trn
from sok.ui.theme import Theme, ui_font

if TYPE_CHECKING:
    from sok.ui.components.organize.media_list import Entry

LEFT = "left"
PARTIAL = "partial"

RESOLUTIONS = {5: "4K", 4: "1080p", 3: "720p", 2: "576p", 1: "480p"}
CODECS = {3: "AV1", 2: "x265", 1: "x264"}
SOURCES = {6: "Remux", 5: "BluRay", 4: "WEB-DL", 3: "WEB", 2: "HDTV", 1: "DVD"}


# ----------------------------------------------------------------- state


def verdicts(entry: "Entry") -> List[Verdict]:
    return [v for v in (entry.copies or []) if v is not None]


def state(entry: "Entry") -> str:
    """BETTER, UNSURE, LEFT, PARTIAL or "" (see the module)."""
    found = verdicts(entry)
    if not found:
        return ""
    kinds = {v.verdict for v in found}
    if BETTER in kinds:
        return BETTER
    if UNSURE in kinds:
        return UNSURE
    if len(found) == len(entry.files):
        return LEFT
    return PARTIAL


def waits(entry: "Entry") -> bool:
    """Whether the item waits for the user: a better or unsure copy."""
    return not entry.replace and state(entry) in (BETTER, UNSURE)


def files_to_sort(entry: "Entry") -> List[Path]:
    """The files of the item a sort moves now.

    Without "Replace": all of them when the library has none, the ones it
    lacks for a PARTIAL pack, none otherwise. With "Replace": all but the
    ones already there as good, unless every copy is (Replace anyway).
    """
    now = state(entry)
    pairs = list(zip(entry.files, entry.copies or [None] * len(entry.files)))
    if not now:
        return list(entry.files)
    if not entry.replace:
        if now == PARTIAL:
            return [file for file, verdict in pairs if verdict is None]
        return []
    if now == LEFT:
        return list(entry.files)
    return [
        file
        for file, verdict in pairs
        if verdict is None or verdict.verdict != NOT_BETTER
    ]


def replacing(entry: "Entry", files: Sequence[Path]) -> Dict[str, str]:
    """Source file -> the copy of the library it replaces, for files."""
    chosen = set(files)
    return {
        str(file): verdict.old_path
        for file, verdict in zip(entry.files, entry.copies or [])
        if verdict is not None and file in chosen
    }


def compare_pairs(
    pairs: Sequence[Tuple[Path, Path]], history, read_file: bool
) -> List[Optional[Verdict]]:
    """A Verdict per (source file, target): the copy the library has at or
    near the target against the file; None when it has none. With
    read_file, the files are read too (mkvmerge): the qualities and the
    subtitle tracks of the new file."""
    from sok.file_operations.subtitles import plan_subtitles
    from sok.file_operations.track_languages import read_tracks
    from sok.file_operations.video_operations import VideoFileOperations
    from sok.library.better_version import (
        find_existing,
        judge,
        kept_subtitles,
        subtitle_languages,
    )

    extensions = VideoFileOperations().supported_extensions
    verdicts: List[Optional[Verdict]] = []
    for source, target in pairs:
        old = find_existing(target, source)
        if old is None:
            verdicts.append(None)
            continue
        verdict = judge(source, old, history, read_file)
        languages = subtitle_languages(
            [Path(t) for _, t in plan_subtitles(source, str(target), extensions)],
            (read_tracks(str(source)) or []) if read_file else [],
        )
        verdict.kept_subtitles = [p.name for p in kept_subtitles(old, languages)]
        verdicts.append(verdict)
    return verdicts


def needs_file(verdicts: Sequence[Optional[Verdict]]) -> bool:
    """Whether reading the files could tell more: a resolution unknown."""
    return any(
        v is not None and (not v.old.resolution or not v.new.resolution)
        for v in verdicts
    )


# ----------------------------------------------------------------- texts


def quality_parts(quality: Quality) -> Dict[str, str]:
    """The quality as the scene writes it; "" for what is unknown."""
    image = "" if quality.hdr is None else ("HDR" if quality.hdr else "SDR")
    return {
        "resolution": RESOLUTIONS.get(quality.resolution, ""),
        "image": image,
        "codec": CODECS.get(quality.codec, ""),
        "source": SOURCES.get(quality.source, ""),
    }


def change_text(verdict: Verdict) -> str:
    """ "1080p → 4K": the criterion that decided, old then new."""
    old, new = quality_parts(verdict.old), quality_parts(verdict.new)
    reason = verdict.reason if verdict.reason in old else "resolution"
    if old[reason] and new[reason]:
        return f"{old[reason]} → {new[reason]}"
    return new[reason] or old[reason]


def pack_text(entry: "Entry") -> str:
    """ "3 better · 2 new · 1 already there" for a season pack."""
    copies = entry.copies or []
    counts = {BETTER: 0, UNSURE: 0, NOT_BETTER: 0, "": 0}
    for verdict in copies:
        counts[verdict.verdict if verdict else ""] += 1
    parts = []
    if counts[BETTER]:
        parts.append(
            trn("copies_pack_better", counts[BETTER], "{n} better", "{n} better")
        )
    if counts[""]:
        parts.append(trn("copies_pack_new", counts[""], "{n} new", "{n} new"))
    if counts[NOT_BETTER]:
        parts.append(
            trn(
                "copies_pack_there",
                counts[NOT_BETTER],
                "{n} already there",
                "{n} already there",
            )
        )
    if counts[UNSURE]:
        parts.append(
            trn("copies_pack_unsure", counts[UNSURE], "{n} unsure", "{n} unsure")
        )
    return " · ".join(parts)


def row_line(entry: "Entry") -> Tuple[str, str]:
    """(text, part in the ink color) of the second line of a row, before
    "was …": ("Better version · ", "1080p → 4K"); ("", "") for none."""
    found = verdicts(entry)
    if not found:
        return "", ""
    if len(entry.files) > 1:
        return pack_text(entry), ""
    verdict = found[0]
    if verdict.verdict == BETTER:
        return tr("copies_row_better", "Better version") + " · ", change_text(verdict)
    there = tr("copies_row_there", "Already in your library") + " · "
    if verdict.verdict == UNSURE:
        return there + tr("copies_row_unknown", "quality unknown"), ""
    if verdict.reason == "same":
        return there + tr("copies_row_same", "same quality"), ""
    old = quality_parts(verdict.old)["resolution"]
    if verdict.reason == "resolution" and old:
        return there, tr("copies_row_in", "in {quality}").format(quality=old)
    return there, tr("copies_row_better_there", "better")


def status_word(entry: "Entry") -> Tuple[str, str]:
    """(word at the right of the row, its palette color); ("", "") for
    none."""
    if entry.replace:
        return "", ""
    now = state(entry)
    if now == BETTER:
        return tr("copies_status_replace", "to replace"), "accent-text"
    if now == UNSURE:
        return tr("copies_status_pick", "to pick"), "accent-text"
    if now == LEFT:
        return tr("copies_status_left", "left"), "ink-faint"
    return "", ""


def trash_days(config) -> int:
    try:
        return int(config.get("library_trash_days", 30) or 30)
    except (TypeError, ValueError):
        return 30


def short_path(path: str) -> str:
    """A path from the home folder: "~/Films/Dune (2021)/…"."""
    home = os.path.expanduser("~")
    if path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path


# ----------------------------------------------------------------- widgets


def _palette(widget: QWidget) -> dict[str, str]:
    return getattr(widget.window(), "c", None) or Theme.DARK


class CompareTable(QWidget):
    """Before / after on the scene: what the library has, what arrives.

    The better value of each criterion is in the ink color, the other one
    faint; an unknown value of the old copy in the caution color. The size
    is shown, never compared. The last line says where each quality was
    read.
    """

    LINE = 28
    LABEL = 104

    def __init__(self, verdict: Verdict, size_text):
        super().__init__()
        self._verdict = verdict
        self._size_text = size_text
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.LINE * 7)

    def _rows(self) -> List[Tuple[str, str, str, str]]:
        """(label, old, new, winner: "old", "new" or "")."""
        verdict = self._verdict
        old, new = quality_parts(verdict.old), quality_parts(verdict.new)
        unknown = tr("copies_unknown", "unknown")
        ranks = {
            "resolution": (
                verdict.old.resolution or None,
                verdict.new.resolution or None,
            ),
            "image": (verdict.old.hdr, verdict.new.hdr),
            "codec": (verdict.old.codec or None, verdict.new.codec or None),
            "source": (verdict.old.source or None, verdict.new.source or None),
        }
        rows = []
        for key, label in (
            ("resolution", tr("copies_resolution", "Resolution")),
            ("image", tr("copies_image", "Image")),
            ("codec", tr("copies_codec", "Codec")),
            ("source", tr("copies_source", "Source")),
        ):
            mine, theirs = ranks[key][1], ranks[key][0]
            winner = ""
            if mine is not None and theirs is not None and mine != theirs:
                winner = "new" if mine > theirs else "old"
            rows.append((label, old[key] or unknown, new[key] or "—", winner))
        rows.append(
            (
                tr("copies_size", "Size"),
                self._size_text(verdict.old_size),
                self._size_text(verdict.new_size),
                "",
            )
        )
        return rows

    def _read_from(self) -> Tuple[str, str]:
        names = {
            "name": tr("copies_from_name", "file name"),
            "history": tr("copies_from_history", "original name"),
            "file": tr("copies_from_file", "the file"),
        }
        verdict = self._verdict
        old = (
            names.get(verdict.old.read_from, "")
            if verdict.old.resolution
            else tr("copies_from_nothing", "nothing sure")
        )
        return old, names.get(verdict.new.read_from, "")

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        column = (width - self.LABEL) / 2
        head = ui_font(11, 600)
        head.setLetterSpacing(head.SpacingType.AbsoluteSpacing, 0.88)
        head.setCapitalization(head.Capitalization.AllUppercase)
        label_font, value_font, small = ui_font(14), ui_font(13, mono=True), ui_font(12)
        unknown = tr("copies_unknown", "unknown")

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
            tr("copies_in_library", "In your library"),
            head,
            "ink-faint",
        )
        text(
            self.LABEL + column,
            0,
            column,
            tr("copies_arrives", "Arrives"),
            head,
            "ink-faint",
        )
        y = self.LINE
        for label, old, new, winner in self._rows():
            p.setPen(QPen(parse_color(c["line"]), 1))
            p.drawLine(0, int(y) + 0, width, int(y) + 0)
            text(0, y, self.LABEL, label, label_font, "ink-muted")
            old_tone = (
                "caution"
                if old == unknown
                else "ink"
                if winner == "old"
                else "ink-faint"
            )
            text(self.LABEL, y, column, old, value_font, old_tone)
            text(
                self.LABEL + column,
                y,
                column,
                new,
                value_font,
                "ink" if winner == "new" else "ink-faint",
            )
            y += self.LINE
        p.setPen(QPen(parse_color(c["line"]), 1))
        p.drawLine(0, int(y), width, int(y))
        old_from, new_from = self._read_from()
        text(0, y, self.LABEL, tr("copies_read_in", "Read in"), small, "ink-faint")
        text(self.LABEL, y, column, old_from, small, "ink-faint")
        text(self.LABEL + column, y, column, new_from, small, "ink-faint")
        p.end()


class EpisodeVerdicts(QWidget):
    """The episodes of a season pack on the scene: code, title, verdict."""

    LINE = 30

    def __init__(self, lines: List[Tuple[str, str, str, str]]):
        """lines: (code, title, verdict text, kind: BETTER, NOT_BETTER,
        UNSURE or "" for new)."""
        super().__init__()
        self._lines = lines
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.LINE * max(1, len(lines)))

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        width = self.width()
        code_font, title_font = ui_font(12, mono=True), ui_font(13)
        y = 0
        for i, (code, title, what, kind) in enumerate(self._lines):
            if i:
                p.setPen(QPen(parse_color(c["line"]), 1))
                p.drawLine(0, y, width, y)
            rect = QRectF(0, y, width, self.LINE)
            p.setFont(code_font)
            p.setPen(parse_color(c["ink-faint"]))
            p.drawText(rect, Qt.AlignmentFlag.AlignVCenter, code)
            what_font = code_font if kind in (BETTER, NOT_BETTER) else title_font
            what_width = QFontMetrics(what_font).horizontalAdvance(what)
            p.setFont(what_font)
            p.setPen(
                parse_color(
                    c[
                        "ink"
                        if kind == BETTER
                        else "caution"
                        if kind == UNSURE
                        else "ink-faint"
                        if kind == NOT_BETTER
                        else "ink-muted"
                    ]
                )
            )
            p.drawText(
                rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, what
            )
            p.setFont(title_font)
            p.setPen(parse_color(c["ink"]))
            room = width - 52 - what_width - 12
            shown = QFontMetrics(title_font).elidedText(
                title, Qt.TextElideMode.ElideRight, int(max(0, room))
            )
            p.drawText(
                QRectF(52, y, room, self.LINE), Qt.AlignmentFlag.AlignVCenter, shown
            )
            y += self.LINE
        p.end()


def episode_verdict(verdict: Optional[Verdict]) -> Tuple[str, str]:
    """(text, kind) of an episode of a pack."""
    if verdict is None:
        return tr("copies_episode_new", "new"), ""
    if verdict.verdict == BETTER:
        return change_text(verdict), BETTER
    if verdict.verdict == UNSURE:
        return tr("copies_episode_unsure", "unsure"), UNSURE
    old = quality_parts(verdict.old)["resolution"]
    there = tr("copies_episode_there", "already there")
    return (f"{there}, {old}" if old else there), NOT_BETTER
