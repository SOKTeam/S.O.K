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
"""The renames of S.O.K Server: the Ready rows of a tab go to their folder.

A rename takes the rows of one tab, all those that are Ready (or picked by
hand) or a list of them, and runs in the background like an analysis, never
at the same time as one. The file operations of the desktop batches move
them, with the file mode, the behavior settings, the subtitles and the
posters of the settings; the whole rename is one operation of the history.

With hard links, every source and destination of the rename are tested
first: if one pair cannot be linked, nothing is renamed and the error says
which folders. A copy, or a move to another disk, needs room: if a disk
would keep less than the free_space_margin_gb setting, nothing is renamed
either (not_enough_space). A video converted to MKV (convert_to_mkv, copy
or move mode) is a new file: it needs its size even on the same disk. The
files renamed leave the table; a file that fails (a conversion too), or is
skipped as a duplicate, stays on its row with why.

In copy or move mode, the MKV videos renamed get the languages the user
gave their tracks without one, and with fill_track_languages those S.O.K is
sure of (track_languages.py); the history notes them. A video whose languages
cannot be written stays renamed, with a warning.

With write_metadata, in copy or move mode too, the MKV and MP4 videos get the
information of their movie or episode and its poster (metadata.py,
file_metadata.py): a movie's details are fetched once, before the files move.
A video whose information cannot be written stays renamed, with a warning.
"""

import asyncio
import json
import logging
import os
import shutil
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sok.config.config_manager import ConfigManager
from sok.core.batch import STATUS_READY
from sok.core.history import COPY, LINK, MOVE, Journal, content_kind, record
from sok.file_operations.album_tags import AlbumTagger, fetch_details
from sok.file_operations.book_sheets import SheetWriter
from sok.file_operations.artwork import save_artwork
from sok.file_operations.base_operations import can_hard_link
from sok.file_operations.file_metadata import (
    MetadataError,
    download_cover,
    write_metadata,
)
from sok.file_operations.remux import MKV, convertible
from sok.file_operations.track_languages import TrackLanguageError, fill_languages
from sok.server import copies
from sok.server.db import Database
from sok.server.events import EventBus
from sok.server.history import History
from sok.server.jobs import RENAME, Busy, Jobs
from sok.server.metadata import poster_path, video_info
from sok.server.notify import Notifier
from sok.server.search import Searcher, poster_of
from sok.server.settings import (
    DIFFERENT_DRIVES,
    MEDIA_TYPES,
    MISSING_FOLDER,
    NO_HARD_LINKS,
    SERVER_SETTINGS,
    Settings,
)
from sok.server.tracks import (
    VIDEO_TYPES,
    choices_for,
    original_of,
    selected_candidate,
    titles_of,
)

logger = logging.getLogger(__name__)

# State of a rename (renames.status).
RUNNING = "running"
DONE = "done"
FAILED = "failed"
INTERRUPTED = "interrupted"

# A rename that would fill a disk.
NOT_ENOUGH_SPACE = "not_enough_space"
# Decimal, as the disks of the interface count.
GB = 1000**3

# Why a file stayed on its row (rows.errors).
ALREADY_EXISTS = "already_exists"
RENAME_FAILED = "failed"


class RenameError(Exception):
    """A rename that cannot start: unknown_type, nothing_to_rename,
    no_destination, scan_running, already_running, a hard link problem
    (different_drives, no_hard_links, missing_folder) with the folders, or
    not_enough_space with the destination, and the bytes needed and free."""

    def __init__(self, code: str, **details: str) -> None:
        super().__init__(code)
        self.code = code
        self.details = details

    def detail(self) -> Dict[str, str]:
        return {"code": self.code, **self.details}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def link_problem(file: str, folder: str) -> Optional[str]:
    """Why a file cannot be hard linked into a folder, or None."""
    try:
        same_device = os.stat(file).st_dev == os.stat(folder).st_dev
    except OSError:
        return MISSING_FOLDER
    if not same_device:
        return DIFFERENT_DRIVES
    if not can_hard_link(file, folder):
        return NO_HARD_LINKS
    return None


class Renamer:
    """Start the renames and keep their results in the database."""

    def __init__(
        self,
        db: Database,
        config: ConfigManager,
        events: EventBus,
        searcher: Searcher,
        history: History,
        jobs: Jobs,
        notifier: Optional[Notifier] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._config = config
        self._events = events
        self._searcher = searcher
        self._history = history
        self._jobs = jobs
        self._notifier = notifier
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._progress: Optional[Dict[str, int]] = None
        with db.transaction() as conn:
            # The server stopped during a rename.
            conn.execute(
                "UPDATE renames SET status = ?, finished = ? WHERE status = ?",
                (INTERRUPTED, _now(), RUNNING),
            )

    def start(
        self,
        media_type: str,
        row_ids: Optional[List[int]] = None,
        auto: bool = False,
    ) -> int:
        """Start renaming the Ready rows of a tab, in the background.

        Args:
            media_type: The tab: movies, tv, music, books or games.
            row_ids: Only these rows; all the Ready rows of the tab when None.
                The rows not Ready are left out.
            auto: Started by the automatic sorting (Watcher), not by a click.

        Returns:
            The id of the rename.

        Raises:
            RenameError: See its codes.
        """
        if media_type not in MEDIA_TYPES:
            raise RenameError("unknown_type")
        try:
            self._jobs.check(RENAME)
        except Busy as exc:
            raise RenameError(exc.code) from exc
        rows = self._ready_rows(media_type, row_ids)
        if not rows:
            raise RenameError("nothing_to_rename")
        if self._searcher.destination(rows[0]) is None:
            raise RenameError("no_destination")
        mode = self._config.get("file_mode", MOVE)
        if mode == LINK:
            self._check_links(rows)
        else:
            try:
                self._check_space(rows, mode)
            except RenameError as exc:
                if auto and self._notifier is not None:
                    self._notifier.problem_later(
                        {"media_type": media_type, "auto": True, **exc.detail()}
                    )
                raise
        with self._db.transaction() as conn:
            rename_id = conn.execute(
                "INSERT INTO renames (media_type, started, status, auto)"
                " VALUES (?, ?, ?, ?)",
                (media_type, _now(), RUNNING, int(auto)),
            ).lastrowid
        assert rename_id is not None
        self._loop = asyncio.get_running_loop()
        self._jobs.start(
            RENAME, self._run(rename_id, media_type, [r["id"] for r in rows])
        )
        self._publish()
        return rename_id

    def _ready_rows(self, media_type: str, row_ids: Optional[List[int]]) -> List[Any]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM rows WHERE media_type = ? AND status = ?"
                " AND selected IS NOT NULL AND folder_pending = 0"
                " AND language_pending = 0 AND kind_pending = 0"
                " AND copies_pending = 0 ORDER BY id",
                (media_type, STATUS_READY),
            ).fetchall()
        if row_ids is not None:
            wanted = set(row_ids)
            rows = [row for row in rows if row["id"] in wanted]
        return rows

    def _check_links(self, rows: List[Any]) -> None:
        """Test a hard link for each drive of the files and each destination.

        Raises:
            RenameError: The first pair that cannot be linked.
        """
        tested = set()
        for row in rows:
            destination = self._searcher.destination(row)
            assert destination is not None
            for file in json.loads(row["files"]):
                try:
                    device = os.stat(file).st_dev
                except OSError:
                    # A file gone since the analysis fails on its own row.
                    continue
                if (device, destination) in tested:
                    continue
                tested.add((device, destination))
                problem = link_problem(file, destination)
                if problem:
                    raise RenameError(
                        problem,
                        source=str(Path(file).parent),
                        destination=destination,
                    )

    def _to_mkv(self) -> bool:
        """Whether the videos are converted to MKV (never with hard links)."""
        return self._settings is not None and self._settings.to_mkv()

    def _writes_tracks(self) -> bool:
        """Whether the renames may write track languages (not hard links)."""
        return self._settings is not None and self._settings.writes_tracks()

    def _fill(self) -> bool:
        """Whether the renames write the missing track languages."""
        return self._settings is not None and self._settings.fill_languages()

    def _writes_metadata(self) -> bool:
        """Whether the renames write the information into the videos."""
        return self._settings is not None and self._settings.writes_metadata()

    async def _movie_details(
        self, media_type: str, plans: List[Tuple[Any, Any, str, List[Path]]]
    ) -> Dict[int, Dict[str, Any]]:
        """The details of each movie renamed, by row id, when its information
        is written: its director and genres."""
        if media_type != "movies" or not self._writes_metadata():
            return {}
        found: Dict[int, Dict[str, Any]] = {}
        for row, item, _, _ in plans:
            if item is None:
                continue
            details = await self._searcher.movie_details(row)
            if details:
                found[row["id"]] = details
        return found

    def _writes_tags(self) -> bool:
        """Whether the renames write the tags of the albums into the tracks."""
        return self._settings is not None and self._settings.writes_tags()

    async def _album_details(
        self, media_type: str, plans: List[Tuple[Any, Any, str, List[Path]]]
    ) -> Dict[int, Dict[str, Any]]:
        """The details of each album renamed, by id(item), when its tags are
        written: its tracks, genres and cover."""
        if media_type != "music" or not self._writes_tags():
            return {}
        return await fetch_details(
            self._searcher.album_details,
            [item for _, item, _, _ in plans if item is not None],
        )

    def _margin(self) -> int:
        """The bytes a rename leaves free on each disk."""
        key = "free_space_margin_gb"
        value = (
            self._settings.value(key)
            if self._settings is not None
            else SERVER_SETTINGS[key]
        )
        return int(value) * GB

    def _check_space(self, rows: List[Any], mode: str) -> None:
        """Check each disk that receives copies keeps the margin free.

        A copy takes the size of its file on the disk of its destination; a
        move takes it only to another disk (on the same one, it is a rename),
        or when the video is converted to MKV (a new file).

        Raises:
            RenameError: not_enough_space, for the first disk short of room.
        """
        needed: Dict[int, int] = defaultdict(int)
        folder_of: Dict[int, str] = {}
        to_mkv = self._to_mkv()
        auto = self._searcher.auto_replace()
        for row in rows:
            destination = self._searcher.destination(row)
            assert destination is not None
            try:
                device = os.stat(destination).st_dev
            except OSError:
                # A missing destination fails on its own when renaming.
                continue
            folder_of.setdefault(device, destination)
            for file in map(str, copies.files_to_sort(row, auto)):
                try:
                    stat = os.stat(file)
                except OSError:
                    continue
                converted = (
                    to_mkv and row["media_type"] in VIDEO_TYPES and convertible(file)
                )
                if mode == COPY or stat.st_dev != device or converted:
                    needed[device] += stat.st_size
        margin = self._margin()
        for device, size in needed.items():
            folder = folder_of[device]
            free = shutil.disk_usage(folder).free
            if size + margin > free:
                raise RenameError(
                    NOT_ENOUGH_SPACE,
                    destination=folder,
                    needed=str(size),
                    free=str(free),
                    margin=str(margin),
                )

    # ------------------------------------------------------------ Running

    async def _run(self, rename_id: int, media_type: str, row_ids: List[int]) -> None:
        try:
            with self._db.transaction() as conn:
                conn.executemany(
                    "UPDATE rows SET errors = NULL WHERE id = ?",
                    [(row_id,) for row_id in row_ids],
                )
                rows = [
                    conn.execute(
                        "SELECT * FROM rows WHERE id = ?", (row_id,)
                    ).fetchone()
                    for row_id in row_ids
                ]
            plans = [self._plan(row) for row in rows if row is not None]
            details = await self._movie_details(media_type, plans)
            albums = await self._album_details(media_type, plans)
            result = await asyncio.to_thread(
                self._rename, media_type, plans, details, albums
            )
            result["covers"] = _covers(plans, result)
            if media_type == "tv":
                self._remember_folders(plans, result)
            self._apply(plans, result)
            if media_type in self._searcher.copy_types():
                # The library changed: the copies of the rows still there.
                await asyncio.to_thread(self._searcher.refresh_copies)
        except Exception as exc:  # noqa: BLE001 - the rename must end
            logger.exception("Rename %s failed", rename_id, exc_info=exc)
            self._finish(
                rename_id, FAILED, {"code": "failed", "message": str(exc)[:500]}
            )
            return
        self._finish(rename_id, DONE, None, result)
        if self._notifier is not None and result["moved"]:
            with self._db.transaction() as conn:
                auto = conn.execute(
                    "SELECT auto FROM renames WHERE id = ?", (rename_id,)
                ).fetchone()["auto"]
            self._notifier.renamed_later(
                {
                    "media_type": media_type,
                    "auto": bool(auto),
                    "renamed": len(result["moved"]),
                    # Videos renamed whose track languages were not written.
                    "languages_failed": len(result.get("warnings", [])),
                    # And those whose information was not written.
                    "metadata_failed": len(result.get("metadata_warnings", [])),
                    "files": [
                        {"from": str(m["from"]), "to": str(m["to"])}
                        for m in result["moved"]
                    ],
                }
            )

    def _plan(self, row: Any) -> Tuple[Any, Any, str, List[Path]]:
        """(row, media item, destination, files) of a row to rename: the
        files a rename takes now (copies.files_to_sort; all of them for a
        row the library has none of)."""
        destination = self._searcher.destination(row)
        assert destination is not None
        files = copies.files_to_sort(row, self._searcher.auto_replace())
        return row, self._searcher.media_item(row), destination, files

    def _rename(
        self,
        media_type: str,
        plans: List[Tuple[Any, Any, str, List[Path]]],
        details: Optional[Dict[int, Dict[str, Any]]] = None,
        albums: Optional[Dict[int, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Rename the files of the rows, as one operation of the history.

        Runs in a thread: the file operations block. details: the details of
        the movies whose information is written, by row id; albums: the
        details of the albums whose tags are written, by id(item).
        """
        total = sum(len(files) for _, item, _, files in plans if item is not None)
        done_before = 0

        def progress(current: int, _total: int, _name: str) -> None:
            self._set_progress(done_before + current, total)

        reports: List[Dict[str, Any]] = []
        mappings_by_dest: Dict[str, List[Tuple[Path, Any]]] = defaultdict(list)
        for _, item, destination, files in plans:
            if item is not None:
                mappings_by_dest[destination].extend((f, item) for f in files)
        first = next((item for _, item, _, _ in plans if item is not None), None)
        ops = self._searcher.batch_ops(media_type)
        # Only the videos can be converted to MKV; the comics of the Books
        # tab go to their own folder, or with the books.
        options: Dict[str, Any] = {}
        if media_type in VIDEO_TYPES:
            options["to_mkv"] = self._to_mkv()
        elif media_type == "books":
            comics = self._searcher.comics_folder()
            options["comics_path"] = comics or ""
        if media_type in self._searcher.copy_types():
            # The copies of the library the new files replace: to the trash,
            # in the same operation of the history.
            auto = self._searcher.auto_replace()
            options["replacing"] = {
                source: old
                for row, item, _, files in plans
                if item is not None
                for source, old in copies.replacing(row, files, auto).items()
            }
        # The languages of the tracks: never with hard links; the guesses with
        # fill_track_languages, the user's choices always.
        write = media_type in VIDEO_TYPES and self._writes_tracks()
        auto = self._fill()
        row_of = {str(f): row for row, _, _, files in plans for f in files}
        # Read before the files move: a choice holds for an unchanged file.
        picked = {path: choices_for(row, path) for path, row in row_of.items()}
        warnings: List[Dict[str, str]] = []
        # The information of the movies and episodes, with their posters
        # downloaded once into a folder that goes at the end.
        info = (
            _Information(ops, details or {})
            if media_type in VIDEO_TYPES and self._writes_metadata()
            else None
        )
        # The tags of the music tracks, from the details of their album.
        tagger = (
            AlbumTagger(
                albums or {},
                bool(self._settings and self._settings.value("music_replace_tags")),
                ops.extract_info_from_filename,
            )
            if media_type == "music" and self._writes_tags()
            else None
        )
        if tagger is not None:
            # Their names follow the title and number they get.
            tagger.name_tracks(m for found in mappings_by_dest.values() for m in found)
        # The series of the books and comics, read before the files move.
        sheets = (
            SheetWriter(ops, bool(self._settings.value("book_replace_series")))
            if media_type == "books"
            and self._settings is not None
            and self._settings.writes_series()
            else None
        )
        if sheets is not None:
            sheets.prepare(m for found in mappings_by_dest.values() for m in found)
        try:
            with record(content_kind(first), store=self._history) as journal:
                for destination, mappings in mappings_by_dest.items():
                    start = len(reports)
                    if media_type == "movies":
                        batches = [(mappings, ops.organize_movies_batch)]
                    elif media_type == "tv":
                        # One series at a time, with its own folder.
                        batches = [
                            ([(f, item) for f in files], _series_organizer(ops, item))
                            for item, files in _by_item(mappings)
                        ]
                    else:
                        batches = [(mappings, ops.organize_items_batch)]
                    for batch, organize in batches:
                        report = organize(
                            batch, destination, progress_callback=progress, **options
                        )
                        _spread_errors(report, [f for f, _ in batch])
                        if write:
                            warnings += _fill_languages(
                                report, row_of, picked, auto, journal
                            )
                        if info is not None:
                            info.write(report, row_of, journal)
                        if tagger is not None:
                            tagger.write(
                                report.get("moved", []),
                                {str(f): item for f, item in batch},
                                journal,
                            )
                        if sheets is not None:
                            sheets.write(report.get("moved", []), journal)
                        reports.append(report)
                        done_before += len(batch)
                    moved = [m for r in reports[start:] for m in r.get("moved", [])]
                    if self._config.get("download_posters") and moved:
                        save_artwork(mappings, moved, destination)
        finally:
            if info is not None:
                info.close()
        return {
            "moved": [m for r in reports for m in r.get("moved", [])],
            "subtitles": [s for r in reports for s in r.get("subtitles", [])],
            "skipped": [s for r in reports for s in r.get("skipped", [])],
            "errors": [e for r in reports for e in r.get("errors", [])],
            # The files renamed whose track languages could not be written.
            "warnings": warnings,
            "languages": sum(1 for move in journal.moves if move.languages),
            # The videos whose information was written, and those it failed.
            "metadata": sum(1 for move in journal.moves if move.metadata),
            "metadata_warnings": info.warnings if info is not None else [],
            # The tracks whose tags were written, and those it failed.
            "tags": sum(1 for move in journal.moves if move.tags),
            # And the books and comics whose series was.
            "tags_warnings": (tagger.warnings if tagger is not None else [])
            + (sheets.warnings if sheets is not None else []),
            "operation": journal.operation_id,
        }

    def _remember_folders(
        self, plans: List[Tuple[Any, Any, str, List[Path]]], result: Dict[str, Any]
    ) -> None:
        """Keep the folder of each series renamed: its next episodes go
        there, even when its name matches no title."""
        moved = {str(m["from"]) for m in result["moved"]}
        for row, item, destination, files in plans:
            if item is None or not any(str(f) in moved for f in files):
                continue
            folder = os.path.join(destination, item.get_folder_structure()[0])
            self._searcher.remember_folder(row, folder, _now())

    def _apply(
        self, plans: List[Tuple[Any, Any, str, List[Path]]], result: Dict[str, Any]
    ) -> None:
        """The files renamed leave their row; the others keep why they stayed.

        A row left without files is removed.
        """
        moved = {m["from"] for m in result["moved"]}
        why: Dict[str, Dict[str, str]] = {}
        for skipped in result["skipped"]:
            why[skipped["file"]] = {
                "code": ALREADY_EXISTS,
                "message": skipped.get("reason", ""),
            }
        for error in result["errors"]:
            why[error["file"]] = {"code": RENAME_FAILED, "message": error["error"]}
        with self._db.transaction() as conn:
            for row, _item, _dest, files in plans:
                # The files of a season pack already in the library, as
                # good, stay in the row without an error.
                taken = {str(f) for f in files}
                left = [f for f in json.loads(row["files"]) if f not in moved]
                if not left:
                    conn.execute("DELETE FROM rows WHERE id = ?", (row["id"],))
                    continue
                errors = {
                    path: why.get(path, {"code": RENAME_FAILED, "message": ""})
                    for path in left
                    if path in taken
                }
                conn.execute(
                    "UPDATE rows SET files = ?, errors = ? WHERE id = ?",
                    (json.dumps(left), json.dumps(errors), row["id"]),
                )

    def _set_progress(self, done: int, total: int) -> None:
        """Called from the thread of the rename."""
        self._progress = {"done": done, "total": total}
        event = {"type": "progress", "phase": "rename", **self._progress}
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._events.publish, event)

    def _finish(
        self,
        rename_id: int,
        status: str,
        error: Optional[Dict[str, str]],
        result: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._progress = None
        summary = None
        if result is not None:
            summary = {
                "renamed": len(result["moved"]),
                "subtitles": len(result["subtitles"]),
                "skipped": result["skipped"],
                "errors": result["errors"],
                "warnings": result.get("warnings", []),
                # The videos whose track languages were written.
                "languages": result.get("languages", 0),
                # The videos whose information was written, and those not.
                "metadata": result.get("metadata", 0),
                "metadata_warnings": result.get("metadata_warnings", []),
                # The music tracks whose tags were written, and those not.
                "tags": result.get("tags", 0),
                "tags_warnings": result.get("tags_warnings", []),
                "operation": result["operation"],
                # The posters of the rows renamed, for the history.
                "covers": result.get("covers", []),
            }
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE renames SET status = ?, finished = ?, error = ?, result = ?"
                " WHERE id = ?",
                (
                    status,
                    _now(),
                    json.dumps(error) if error else None,
                    json.dumps(summary) if summary else None,
                    rename_id,
                ),
            )
        self._publish()

    def _publish(self) -> None:
        self._events.publish({"type": "rename", **self.current()})

    # ------------------------------------------------------------ Reading

    def current(self) -> Dict[str, Any]:
        """The last rename, with its result once done."""
        with self._db.transaction() as conn:
            rename = conn.execute(
                "SELECT * FROM renames ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if rename is None:
            return {"rename": None}
        return {
            "rename": {
                "id": rename["id"],
                "media_type": rename["media_type"],
                "status": rename["status"],
                "started": rename["started"],
                "finished": rename["finished"],
                "auto": bool(rename["auto"]),
                "error": json.loads(rename["error"]) if rename["error"] else None,
                "result": json.loads(rename["result"]) if rename["result"] else None,
                "progress": self._progress if rename["status"] == RUNNING else None,
            }
        }


def _by_item(
    mappings: List[Tuple[Path, Any]],
) -> List[Tuple[Any, List[Path]]]:
    """The files of each media item, in order: one series at a time."""
    groups: Dict[int, Tuple[Any, List[Path]]] = {}
    for file, item in mappings:
        groups.setdefault(id(item), (item, []))[1].append(file)
    return list(groups.values())


def _series_organizer(ops: Any, item: Any) -> Any:
    """organize_files_list for the files of one series, called like the
    batches of the other media types."""

    def organize(
        mappings: List[Tuple[Path, Any]], destination: str, **kwargs: Any
    ) -> Dict[str, Any]:
        return ops.organize_files_list(
            [f for f, _ in mappings], destination, item, **kwargs
        )

    return organize


def _fill_languages(
    report: Dict[str, Any],
    row_of: Dict[str, Any],
    picked: Dict[str, Dict[Tuple[str, int], str]],
    auto: bool,
    journal: Journal,
) -> List[Dict[str, str]]:
    """Write the missing track languages into the MKV videos a batch renamed,
    and note them in the history: the user's choices (picked, by source),
    and with auto (fill_track_languages) what S.O.K is sure of.

    A video whose languages cannot be written stays renamed: its warning is
    returned, {"file", "warning"}, and kept in the history.
    """
    warnings = []
    moves = {move.target: move for move in journal.moves}
    for moved in report.get("moved", []):
        target = str(moved["to"])
        if not target.lower().endswith(MKV):
            continue
        source = str(moved["from"])
        choices = picked.get(source) or {}
        if not auto and not choices:
            continue
        row = row_of.get(source)
        candidate = selected_candidate(row) if row is not None else None
        move = moves.get(target)
        try:
            written = fill_languages(
                target,
                titles_of(candidate),
                original_of(candidate),
                release_name=Path(moved["from"]).name,
                choices=choices,
                auto=auto,
            )
        except Exception as exc:  # noqa: BLE001 - the video is renamed already
            if not isinstance(exc, TrackLanguageError):
                logger.exception("Track languages of %s", target, exc_info=exc)
            logger.warning("%s: %s", target, exc)
            warnings.append({"file": str(moved["from"]), "warning": str(exc)})
            if move is not None:
                move.languages_error = str(exc)
            continue
        if written and move is not None:
            move.languages = written
    return warnings


class _Information:
    """Write the information of their movie or episode into the videos a
    rename moved (write_metadata), and note it in the history."""

    def __init__(self, ops: Any, details: Dict[int, Dict[str, Any]]) -> None:
        self._ops = ops
        self._details = details
        self._folder = tempfile.TemporaryDirectory(prefix="sok-covers-")
        # Poster path of a search result → the image downloaded, or None.
        self._covers: Dict[str, Optional[str]] = {}
        # The videos whose information could not be written: {"file",
        # "warning"}.
        self.warnings: List[Dict[str, str]] = []

    def _cover(self, row: Any) -> Optional[str]:
        path = poster_path(row)
        if path is None:
            return None
        if path not in self._covers:
            self._covers[path] = download_cover(path, self._folder.name)
        return self._covers[path]

    def write(
        self, report: Dict[str, Any], row_of: Dict[str, Any], journal: Journal
    ) -> None:
        """Write into each video a batch renamed; one that fails stays
        renamed, with its warning."""
        moves = {move.target: move for move in journal.moves}
        for moved in report.get("moved", []):
            source, target = str(moved["from"]), str(moved["to"])
            row = row_of.get(source)
            if row is None:
                continue
            info = video_info(
                row,
                source,
                self._details.get(row["id"]),
                getattr(self._ops, "extract_info_from_filename", None),
            )
            if info is None:
                continue
            move = moves.get(target)
            try:
                info.cover = self._cover(row)
                written = write_metadata(target, info)
            except Exception as exc:  # noqa: BLE001 - the video is renamed already
                if not isinstance(exc, MetadataError):
                    logger.exception("Information of %s", target, exc_info=exc)
                logger.warning("%s: %s", target, exc)
                self.warnings.append({"file": source, "warning": str(exc)})
                if move is not None:
                    move.metadata_error = str(exc)
                continue
            if written and move is not None:
                move.metadata = written

    def close(self) -> None:
        self._folder.cleanup()


def _spread_errors(report: Dict[str, Any], files: List[Path]) -> None:
    """Give an error of a whole batch, such as a series folder that cannot be
    created, to each of its files not renamed."""
    sources = {str(f) for f in files}
    moved = {m["from"] for m in report.get("moved", [])}
    errors = []
    for error in report.get("errors", []):
        if error["file"] in sources:
            errors.append(error)
        else:
            errors.extend(
                {"file": source, "error": error["error"]}
                for source in sorted(sources - moved)
            )
    report["errors"] = errors


# The covers an operation of the history keeps.
COVERS = 3


def _covers(
    plans: List[Tuple[Any, Any, str, List[Path]]], result: Dict[str, Any]
) -> List[str]:
    """The posters of the rows that had files renamed, at most COVERS."""
    moved = {str(m["from"]) for m in result["moved"]}
    covers: List[str] = []
    for row, _item, _destination, files in plans:
        poster = poster_of(row)
        if poster and poster not in covers and any(str(f) in moved for f in files):
            covers.append(poster)
        if len(covers) >= COVERS:
            break
    return covers
