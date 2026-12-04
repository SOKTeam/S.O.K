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
"""Music page: albums and loose tracks, several at once.

The audio files dropped are grouped like on the home page: the tracks of an
album folder make one item, searched as an album; a track on its own is an
item searched as a track (the same engine as S.O.K Server). The scene shows
the cover and the tracks of the album, with their length.
"""

from __future__ import annotations

import dataclasses
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from sok.core.batch import (
    candidate_year,
    parse_album,
    parse_track,
    same_album,
    same_track,
)
from sok.config import get_config_manager
from sok.core.history import LINK, MOVE
from sok.core.interfaces import ContentType, MediaType
from sok.file_operations import MusicFileOperations
from sok.file_operations.album_tags import preview_tags
from sok.file_operations.detection import detect_sources
from sok.ui.components.organize import copies as copies_ui
from sok.ui.components.organize.media_list import Entry
from sok.ui.components.organize.tags_table import TagsTable
from sok.ui.components.organize.track_list import TrackLine, TrackList
from sok.ui.components.scene import Shape
from sok.ui.controllers.worker_runner import WorkerRunner
from sok.ui.i18n import tr, trn
from sok.ui.pages.batch_page import BatchPage, SearchSpec, human_size
from sok.ui.workers import DetailsWorker

ALBUM = SearchSpec(ContentType.ALBUM, parse_album, same_album, False, "album")
TRACK = SearchSpec(ContentType.TRACK, parse_track, same_track, False, "track")


def describe_track(candidate: Dict[str, Any]) -> str:
    """ "Title — Artist (Album, year)", the text of a result."""
    title = candidate.get("title") or tr("unknown", "Unknown")
    text = f"{title} — {candidate['artist']}" if candidate.get("artist") else title
    details = [str(v) for v in (candidate.get("album"), candidate_year(candidate)) if v]
    return f"{text} ({', '.join(details)})" if details else text


def length_text(seconds: Optional[float]) -> str:
    """ "5:20" for a length in seconds, "" when unknown."""
    if not seconds:
        return ""
    minutes, rest = divmod(int(round(seconds)), 60)
    return f"{minutes}:{rest:02d}"


class MusicPage(BatchPage):
    """Page for batch music renaming: albums and loose tracks."""

    kind = "music"
    scene_shape = Shape.COVER
    default_path_type = "music"
    media_type = MediaType.MUSIC
    content_type = ContentType.TRACK
    factory_type = "track"
    parse = staticmethod(parse_track)
    same_work = staticmethod(same_track)
    localized = False
    describe = staticmethod(describe_track)
    grid = True
    show_found_in = False
    thumb_size = (480, 480)

    def __init__(self, parent: Optional[QWidget] = None):
        # Key of every item that is an album.
        self._albums: set[Path] = set()
        self._tags: Dict[Path, Dict[str, Any]] = {}
        # The details of each album shown, by its id, for the tags its
        # tracks get (music_write_tags): fetched once, one at a time.
        self._album_details: Dict[str, Dict[str, Any]] = {}
        self._details_queue: List[str] = []
        super().__init__(parent)
        self._details_runner = WorkerRunner(self)
        # The tracks the library has, with the setting music_better_version.
        self.compares_copies = self._wants_copies()

    @staticmethod
    def _wants_copies() -> bool:
        return bool(get_config_manager().get("music_better_version", False))

    def showEvent(self, event) -> None:
        """Follow the settings: with music_better_version changed, the items
        are compared again, or no longer; the scene shows the tags anew."""
        wanted = self._wants_copies()
        if wanted != self.compares_copies:
            self.compares_copies = wanted
            for entry in self._list.entries():
                entry.copies, entry.copies_for, entry.replace = None, (), False
            if self._phase != "running":
                self._refresh_previews_and_action()
        elif self._phase != "running":
            # The tags settings or the file mode may have changed.
            current = self._list.current()
            if current is not None and self._list.entry(current) is not None:
                self._show_scene(current)
        super().showEvent(event)

    def stop_workers(self) -> None:
        super().stop_workers()
        self._details_runner.stop()

    # ------------------------------------------------------------ Tags

    @staticmethod
    def writes_tags() -> bool:
        """Whether a sort writes the tags of the album into the tracks:
        the setting is on and the files are not hard links."""
        config = get_config_manager()
        return bool(config.get("music_write_tags")) and (
            config.get("file_mode", MOVE) != LINK
        )

    def _details_of(self, item: Any) -> Optional[Dict[str, Any]]:
        """The details of an album, or None while they load (asked here)."""
        album_id = str(getattr(item, "id", "") or "")
        if not album_id:
            return None
        if album_id in self._album_details:
            return self._album_details[album_id]
        if album_id not in self._details_queue:
            self._details_queue.append(album_id)
            self._next_details()
        return None

    def _next_details(self) -> None:
        if not self._details_queue or self._details_runner.is_running():
            return
        album_id = self._details_queue[0]
        self._details_runner.run(
            DetailsWorker(album_id, "album"),
            lambda details, a=album_id: self._on_details(a, details),
            lambda _err, a=album_id: self._on_details(a, {}),
        )

    def _on_details(self, album_id: str, details: Dict[str, Any]) -> None:
        if album_id in self._details_queue:
            self._details_queue.remove(album_id)
        self._album_details[album_id] = details or {}
        current = self._list.current()
        entry = self._list.entry(current) if current is not None else None
        if entry is not None and self._phase != "running":
            self._show_scene(entry.key)
        self._next_details()

    def _tags_table(self, entry: Entry) -> Optional[QWidget]:
        """What the sort writes into the tracks of an album."""
        item = self._media_item(entry.candidate, entry.files)
        if item is None:
            return None
        details = self._details_of(item)
        candidate = entry.candidate or {}
        cover = bool((details or {}).get("poster_path") or candidate.get("poster_path"))
        previews = preview_tags(
            [str(f) for f in sorted(entry.files)],
            item,
            details,
            bool(get_config_manager().get("music_replace_tags")),
            self._ops.extract_info_from_filename,
            cover,
        )
        return TagsTable(previews) if previews else None

    def make_ops(self) -> MusicFileOperations:
        return MusicFileOperations()

    def organize_method(self) -> Callable[..., Dict[str, Any]]:
        return self._ops.organize_items_batch

    def page_title(self) -> str:
        return tr("music", "Music")

    def query_placeholder(self) -> str:
        return tr("batch_music_placeholder", "Album or title (optional artist)")

    # ------------------------------------------------------------- Items

    def group_files(self, files: List[Path]) -> List[List[Path]]:  # type: ignore[override]
        """An item per album folder, and one per track on its own."""
        report = detect_sources(files)
        items: List[List[Path]] = []
        seen: set[Path] = set()
        for group in report.groups:
            mine = [f for f in group.files if f in files and f not in seen]
            if not mine:
                continue
            if group.kind == ContentType.ALBUM:
                items.append(mine)
                self._albums.add(mine[0])
            else:
                items.extend([f] for f in mine)
            seen.update(mine)
        items.extend([f] for f in files if f not in seen)
        return items

    def search_spec(self, files: Optional[List[Path]] = None) -> SearchSpec:
        return ALBUM if files and files[0] in self._albums else TRACK

    def _is_album(self, entry: Entry) -> bool:
        return entry.key in self._albums

    def _tags_of(self, file: Path) -> Dict[str, Any]:
        if file not in self._tags:
            try:
                self._tags[file] = self._ops.read_metadata(str(file)) or {}
            except (OSError, ValueError):
                self._tags[file] = {}
        return self._tags[file]

    def preview_name(self, item: Any, file: Path) -> str:
        folders, name = self._ops.batch_target(item, file, True)
        return "/".join([*folders, name])

    # ---------------------------------------------------------- Display

    def count_of(self, entry: Entry) -> int:
        return len(entry.files)

    def lead_prefix(self, entries: List[Entry]) -> List[str]:
        albums = sum(1 for e in entries if self._is_album(e))
        if not albums:
            return []
        return [trn("batch_album_count", albums, "In {n} album.", "In {n} albums.")]

    def _fields(self, entry: Entry, item: Any) -> List[Tuple[str, str]]:
        """No dotted sheet: the scene lists the tracks instead."""
        return []

    def _row_data(self, entry: Entry):
        data = super()._row_data(entry)
        if entry.status == "pending" or data.unknown:
            if self._is_album(entry):
                tracks = trn(
                    "batch_tracks", len(entry.files), "{n} track", "{n} tracks"
                )
                data.note = f"{tracks} · ?" if data.unknown else tracks
            return data
        item = self._media_item(entry.candidate, entry.files)
        artist = self.item_author(item)
        if self._is_album(entry):
            data.note = " · ".join(x for x in (artist, data.year) if x)
        else:
            album = getattr(item, "album", "") or ""
            data.note = " · ".join(x for x in (artist, album) if x)
        data.by, data.year = "", ""
        if data.verdict or data.verdict_ink:
            data.verdict, data.verdict_ink = self._tile_verdict(entry, data.status), ""
        return data

    @staticmethod
    def _tile_verdict(entry: Entry, status: str) -> str:
        """The line of a tile for an album the library has, short enough for
        its width: "MP3 → FLAC · to replace", "already there, FLAC"."""
        found = copies_ui.verdicts(entry)
        better = [v for v in found if v.verdict == copies_ui.BETTER]
        if better and len(better) == len(found):
            change = copies_ui.change_text(better[0])
            return f"{change} · {status}" if status else change
        if len(found) == 1 or len({v.verdict for v in found}) == 1:
            return copies_ui.episode_verdict(found[0])[0]
        return copies_ui.pack_text(entry)

    def scene_subtitle(self, item: Any, candidate: Dict[str, Any]) -> str:
        entry = self._list.entry(self._list.current())
        year = getattr(item, "year", None) or candidate_year(candidate)
        parts = [self.item_author(item), str(year or "")]
        if entry is not None and self._is_album(entry):
            parts.append(
                trn("batch_tracks", len(entry.files), "{n} track", "{n} tracks")
            )
        else:
            parts[1] = getattr(item, "album", "") or parts[1]
        return " · ".join(p for p in parts if p)

    def scene_destination(self, entry: Entry) -> str:
        dest = self._dest_drop.get_path()
        if not dest or not entry.new_name:
            return ""
        if self._is_album(entry):
            return str(dest / os.path.dirname(entry.new_name)) + os.sep
        return str(dest / entry.new_name)

    # ----------------------------------------------------------- Copies

    def copies_count(self, n: int) -> str:
        return trn("batch_tracks", n, "{n} track", "{n} tracks")

    def copy_code(self, file: Path) -> str:
        """ "03": the number of a track of an album that stays."""
        found = re.match(r"\s*(\d{1,3})", file.stem)
        return f"{int(found.group(1)):02d}" if found else file.name

    def copies_extra(self, entry: Entry) -> Optional[QWidget]:
        """The before / after of a track, or of an album as a whole: the
        first verdict that decides, and the sizes of all its copies."""
        found = copies_ui.verdicts(entry)
        if not found:
            return None
        shown = next((v for v in found if v.verdict == copies_ui.BETTER), found[0])
        if len(found) > 1:
            shown = dataclasses.replace(
                shown,
                old_size=sum(v.old_size or 0 for v in found) or None,
                new_size=sum(v.new_size or 0 for v in found) or None,
            )
        comma = get_config_manager().get("language", "en") != "en"
        return copies_ui.CompareTable(
            shown, lambda size: human_size(size) if size else "—", comma
        )

    def _show_scene(self, key: Path) -> None:
        super()._show_scene(key)
        entry = self._list.entry(key)
        if entry is None or not self._is_album(entry) or entry.candidate is None:
            if entry is None or not copies_ui.verdicts(entry):
                self._scene.set_extra(None)
            return
        if self.compares_copies and copies_ui.verdicts(entry):
            # The before / after replaces the tracks (copies_extra).
            return
        if self.writes_tags():
            table = self._tags_table(entry)
            if table is not None:
                self._scene.set_extra(table)
                self._fit_after_extra()
                return
        lines = []
        for index, file in enumerate(sorted(entry.files), start=1):
            tags = self._tags_of(file)
            info = self._ops.extract_info_from_filename(file.name)
            raw = str(tags.get("track_number") or info.get("track_number") or index)
            digits = raw.split("/")[0].strip()
            number = int(digits) if digits.isdigit() else index
            title = tags.get("title") or info.get("title") or file.stem
            lines.append(
                TrackLine(f"{number:02d}", title, length_text(tags.get("duration")))
            )
        more = len(lines) - 6
        self._scene.set_extra(
            TrackList(
                lines, trn("batch_more_tracks", more, "+ {n} track", "+ {n} tracks")
            )
        )
        self._fit_after_extra()

    def _fit_after_extra(self) -> None:
        """Fit the scene again with what it shows under the cover: the
        cover gets smaller in a low window, and the keys stay in view."""
        self._fit_scene()
        # Once the widget is laid out.
        QTimer.singleShot(0, self._fit_scene)
