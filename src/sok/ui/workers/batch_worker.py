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
"""Workers for batch search and organization."""

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Signal

from sok.core.batch import BatchMatcher, QueryParser, SameWork
from sok.core.interfaces import ContentType, MediaType
from sok.core.media_manager import get_media_manager
from sok.core.exceptions import APINotFoundError, UnsupportedMediaTypeError
from sok.core.history import LINK, MOVE, content_kind, record
from sok.file_operations.album_tags import AlbumTagger, fetch_details
from sok.file_operations.artwork import save_artwork
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_sheets import SheetWriter
from sok.file_operations.music_operations import MusicFileOperations
from sok.media.books.book import Book
from sok.media.music.album import Album
from sok.media.music.track import Track
from sok.ui.workers.base import BaseWorker

logger = logging.getLogger(__name__)


class BatchSearchWorker(BaseWorker):
    """Worker that searches the online database once per item of a batch.

    Signals:
        progress (int, str): Percent complete and current filename.
        finished (list): One sok.core.batch.BatchMatch per item, in order.
    """

    progress = Signal(int, str)
    finished = Signal(list)

    def __init__(
        self,
        items: Sequence[Sequence[Path]],
        media_type: MediaType,
        content_type: ContentType,
        parse: QueryParser,
        query: Optional[str] = None,
        same_work: Optional[SameWork] = None,
        localized: bool = True,
        config=None,
    ):
        """Initialize the worker.

        Args:
            items: The files of each item to look up.
            media_type: Media type whose selected API is used.
            content_type: What to search, such as ContentType.MOVIE.
            parse: Reads the query and the year from the files of an item.
            query: Search text typed by the user, for a single item.
            same_work: Tells when several results are one work.
            localized: Ask for results in the language of the app. Left out
                for books, where it would hide books in other languages.
            config: Optional ConfigManager.
        """
        super().__init__(config)
        self._items = [list(item) for item in items]
        self._media_type = media_type
        self._content_type = content_type
        self._parse = parse
        self._query = query
        self._same_work = same_work
        self._localized = localized
        self._manager = get_media_manager()

    def execute(self):
        """Run the async batch search."""
        if not self._loop:
            return
        results = self._loop.run_until_complete(self._search_all())
        self.finished.emit(results)

    async def _search_all(self) -> list:
        """Search every item with the batch matcher."""
        try:
            self._manager.get_current_api(self._media_type)
        except (UnsupportedMediaTypeError, APINotFoundError) as exc:
            logger.error("No %s API configured", self._media_type.value, exc_info=exc)
            raise RuntimeError(
                f"No API configured for {self._media_type.value}."
            ) from exc

        api_lang = None
        if self._localized:
            lang = self._config.get("language", "en")
            api_lang = f"{lang}-{lang.upper()}" if len(lang) == 2 else lang
        matcher = BatchMatcher(
            self._manager, self._content_type, self._parse, api_lang, self._same_work
        )

        if self._query is not None:
            return [await matcher.match(self._items[0], self._query)]

        def on_progress(done: int, total: int, file: Path) -> None:
            self.progress.emit(int((done / total) * 100) if total else 100, file.name)

        return await matcher.match_all(self._items, on_progress)


# Organizes (file, media item) pairs, such as organize_movies_batch().
OrganizeBatch = Callable[..., Dict[str, Any]]


class StopRequested(Exception):
    """Raised between two files when the user stops a rename."""


class BatchOrganizeWorker(BaseWorker):
    """Worker that renames/moves files, each with its own media item.

    Signals:
        progress (int, str): Percent complete and current filename.
        file_started (str, int, int): Name of the file about to be moved,
            its number and the number of files, before each file.
        finished (dict): Report with total/success/errors/skipped, and
            "stopped" when the user stopped it.
    """

    progress = Signal(int, str)
    file_started = Signal(str, int, int)
    finished = Signal(dict)

    def __init__(
        self,
        mappings: List[Tuple[Path, Any]],
        dest_path: str,
        organize: OrganizeBatch,
        config=None,
        replacing: Optional[Dict[str, str]] = None,
    ):
        """Initialize the worker.

        Args:
            mappings: List of (file, media item) tuples.
            dest_path: Destination directory.
            organize: Method of the file operations that moves the files,
                such as VideoFileOperations.organize_movies_batch.
            config: Optional ConfigManager.
            replacing: Source file -> the copy of the library it replaces
                (a better version); passed to organize only when given.
        """
        super().__init__(config)
        self._mappings = mappings
        self._dest = dest_path
        self._organize = organize
        self._replacing = dict(replacing or {})
        self._stop = False
        self._started = 0

    def request_stop(self) -> None:
        """Stop before the next file; the files already moved stay moved."""
        self._stop = True

    def _on_progress(self, current: int, total: int, filename: str):
        # Called before each file. A series counts its own files, so the
        # number of the run is kept here.
        if self._stop:
            raise StopRequested
        self._started += 1
        self.file_started.emit(filename, self._started, len(self._mappings))
        if total > 0:
            pct = int((current / total) * 100)
            self.progress.emit(pct, f"({current}/{total}) {filename}")

    def _tagger(self) -> Optional[AlbumTagger]:
        """What writes the tags of the albums into the tracks of the sort,
        their details fetched before the files move; None when the tags are
        not written (the setting is off, or hard links)."""
        if not self._config.get("music_write_tags") or self._loop is None:
            return None
        if self._config.get("file_mode", MOVE) == LINK:
            return None
        items = [item for _, item in self._mappings]
        if not any(isinstance(item, (Album, Track)) for item in items):
            return None
        manager = get_media_manager()
        self.progress.emit(0, "Fetching album details...")
        details = self._loop.run_until_complete(
            fetch_details(
                lambda album_id: manager.get_details(album_id, ContentType.ALBUM),
                items,
            )
        )
        return AlbumTagger(
            details,
            bool(self._config.get("music_replace_tags")),
            MusicFileOperations().extract_info_from_filename,
        )

    def _sheets(self) -> Optional[SheetWriter]:
        """What writes the series into the books and comics of the sort,
        read before the files move; None when it is not written (the
        setting is off, or hard links)."""
        if not self._config.get("book_write_series"):
            return None
        if self._config.get("file_mode", MOVE) == LINK:
            return None
        if not any(isinstance(item, Book) for _, item in self._mappings):
            return None
        sheets = SheetWriter(
            BookFileOperations(), bool(self._config.get("book_replace_series"))
        )
        sheets.prepare(self._mappings)
        return sheets

    def execute(self):
        """Execute the batch rename."""
        if not self._mappings:
            self.finished.emit({"total": 0, "success": 0, "errors": [], "skipped": []})
            return

        self.progress.emit(0, "Preparing...")
        stopped = False
        report: Dict[str, Any]
        tagger = self._tagger()
        if tagger is not None:
            # Their names follow the title and number they get.
            tagger.name_tracks(self._mappings)
        sheets = self._sheets()
        with record(content_kind(self._mappings[0][1])) as journal:
            try:
                more: Dict[str, Any] = (
                    {"replacing": self._replacing} if self._replacing else {}
                )
                report = self._organize(
                    mappings=self._mappings,
                    dest_path=str(self._dest),
                    dry_run=False,
                    progress_callback=self._on_progress,
                    **more,
                )
            except StopRequested:
                # The report of the run is lost with the exception: what
                # moved is in the journal.
                stopped = True
                moved = [
                    {"from": m.source, "to": m.target}
                    for m in journal.moves
                    if m.follows is None
                ]
                report = {
                    "total_files": len(self._mappings),
                    "total_moved": len(moved),
                    "moved": moved,
                    "errors": [],
                    "skipped": [],
                }
            if tagger is not None and report.get("moved"):
                self.progress.emit(100, "Writing tags...")
                tagger.write(
                    report["moved"],
                    {str(source): item for source, item in self._mappings},
                    journal,
                )
            if sheets is not None and report.get("moved"):
                self.progress.emit(100, "Writing the series...")
                sheets.write(report["moved"], journal)
            if self._config.get("download_posters") and report.get("moved"):
                self.progress.emit(100, "Downloading posters...")
                save_artwork(self._mappings, report["moved"], str(self._dest))
        self.progress.emit(100, "Done!")
        self.finished.emit(
            {
                "total": report.get("total_files", 0),
                "success": report.get("total_moved", 0),
                "moved": report.get("moved", []),
                "subtitles": len(report.get("subtitles", [])),
                "errors": report.get("errors", []),
                "skipped": report.get("skipped", []),
                "operation": journal.operation_id,
                "stopped": stopped,
                # The music tracks whose tags were written, and those not;
                # and the books and comics whose series was.
                "tags": sum(1 for move in journal.moves if move.tags),
                "tags_warnings": (tagger.warnings if tagger is not None else [])
                + (sheets.warnings if sheets is not None else []),
            }
        )


# (key of the item, what it was checked for, [(source file, its target)]).
CopiesJob = Tuple[Path, Tuple[Any, ...], List[Tuple[Path, Path]]]


class CopiesWorker(BaseWorker):
    """Worker that compares Ready items with the copies the library already
    has, reading the files with mkvmerge (better_version.py): the page
    compares them from their names at once, then asks this worker for the
    ones a name could not tell.

    Signals:
        finished (dict): {key: (what it was checked for, [Verdict or None
            per file])}.
    """

    finished = Signal(object)

    def __init__(self, jobs: Sequence[CopiesJob], config=None, flac: Any = None):
        super().__init__(config)
        self._jobs = list(jobs)
        self._flac = flac

    def execute(self):
        # sok.library reads the library with the file operations.
        from sok.core.history import get_history
        from sok.library.copies import compare_pairs

        history = get_history()
        results: Dict[Path, Any] = {}
        for key, checked_for, pairs in self._jobs:
            results[key] = (
                checked_for,
                compare_pairs(pairs, history, True, self._flac),
            )
        self.finished.emit(results)


class FlacWorker(BaseWorker):
    """Worker that reads the sound of new lossless tracks: the fake FLAC
    check (sok.library.flac_check), a second and a half a track, 4 at once.

    The verdicts go into the shared cache, saved at the end, a stopped
    reading included.

    Signals:
        finished (list): The tracks read.
    """

    finished = Signal(object)

    def __init__(self, paths: Sequence[Path], checks: Any, config=None):
        super().__init__(config)
        self._paths = list(paths)
        self._checks = checks
        self._stopped = False

    def cancel(self) -> None:
        """Stop the reading within about a second (WorkerRunner.stop)."""
        self._stopped = True

    def execute(self):
        from sok.library.flac_check import check_files

        try:
            found = check_files(self._paths, self._checks, cancel=lambda: self._stopped)
        finally:
            self._checks.save()
        self.finished.emit(list(found))
