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
"""The search of the rows of S.O.K Server, and what the tabs show of them.

The batch engine of the desktop app (BatchMatcher) searches each row, as
the batch pages of the desktop app do: a movie, a track, a book or a game
by its file name, a series by its title, an album by its tags or its
folder. A series that is Ready, or picked by hand, gets its details and
the titles of its episodes, which name the episodes, and the folder it
already has in a TV destination (refresh_folders): one folder found is
used as it is, several wait for a choice (rows.folder_pending). A missing
key or a used quota stops the search (SearchStopped); the rows keep what
they had.
"""

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, Union

from sok.config.config_manager import ConfigManager
from sok.file_operations.mixins.parsing import FileParsingMixin
from sok.core.batch import (
    STATUS_READY,
    BatchMatch,
    BatchMatcher,
    QueryParser,
    SameWork,
    book_series,
    candidate_year,
    parse_album,
    parse_book,
    parse_game,
    parse_movie,
    parse_series,
    parse_track,
    same_album,
    same_book,
    same_track,
)
from sok.core.exceptions import APIAuthenticationError, APIError, APIRateLimitError
from sok.core.interfaces import ContentType, MediaType
from sok.core.media_manager import get_media_manager
from sok.core.series import (
    SeriesIdentity,
    fetch_episode_titles,
    find_series_folders,
    season_folders,
    series_identity,
)
from sok.file_operations.album_tags import preview_tags
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import is_comic, same_name
from sok.file_operations.book_sheets import describe_sheet, sheet_summary, writable
from sok.file_operations.comic_pdfs import (
    BOOK,
    COMIC,
    comic_pdfs,
    images_only,
    is_pdf,
)
from sok.file_operations.game_operations import GameFileOperations
from sok.file_operations.music_operations import MusicFileOperations
from sok.file_operations.organize import FileListOrganizerMixin
from sok.file_operations.remux import mkvmerge_path
from sok.file_operations.tags_summary import describe as describe_tags
from sok.file_operations.video_operations import VideoFileOperations
from sok.library.copies import verdict_to_dict
from sok.media.factory import create_media_item
from sok.media.video.series import Series
from sok.server import copies
from sok.server.db import Database
from sok.server.settings import COMICS, Settings
from sok.file_operations.track_languages import KINDS, LANGUAGE_CODES
from sok.server.tracks import (
    VIDEO_TYPES,
    TrackCache,
    choices_for,
    describe_tracks,
    row_tracks,
    selected_candidate,
    unsure,
    with_choice,
    with_forced,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Search:
    """How the rows of one kind are searched and named."""

    content_type: ContentType
    media_type: MediaType
    parse: QueryParser
    # The type of create_media_item.
    factory_type: str
    same_work: Optional[SameWork] = None
    # Results in the language of the settings; not for books, where it would
    # hide books in other languages, nor for music.
    localized: bool = True


# Each kind of row (rows.kind), as the batch pages of the desktop app search it.
SEARCHES: Dict[str, Search] = {
    "movie": Search(ContentType.MOVIE, MediaType.VIDEO, parse_movie, "movie"),
    "episode": Search(ContentType.TV_SERIES, MediaType.VIDEO, parse_series, "tv"),
    "album": Search(
        ContentType.ALBUM, MediaType.MUSIC, parse_album, "album", same_album, False
    ),
    "track": Search(
        ContentType.TRACK, MediaType.MUSIC, parse_track, "track", same_track, False
    ),
    "book": Search(
        ContentType.BOOK, MediaType.BOOK, parse_book, "book", same_book, False
    ),
    "game": Search(ContentType.GAME, MediaType.GAME, parse_game, "game"),
}

# The setting of the service searched for each media type, to name the key
# that is missing.
PREFERRED_API = {
    MediaType.VIDEO: ("preferred_api_video", "tmdb"),
    MediaType.MUSIC: ("preferred_api_music", "deezer"),
    MediaType.BOOK: ("preferred_api_books", "google_books"),
    MediaType.GAME: ("preferred_api_games", "igdb"),
}

# Why a search stopped (SearchStopped.code).
MISSING_KEY = "missing_key"
KEY_REFUSED = "key_refused"
RATE_LIMITED = "rate_limited"

# Length of the overview of a candidate in the answers.
OVERVIEW_LENGTH = 300


class SearchStopped(Exception):
    """A search that cannot go on: a missing or refused key, a used quota.

    After a search of several kinds, others lists the services that
    stopped after this one.
    """

    def __init__(self, code: str, service: str) -> None:
        super().__init__(f"{code}: {service}")
        self.code = code
        self.service = service
        self.others: List["SearchStopped"] = []


def service_id(api_name: str) -> str:
    """The id of a service from the name of its API class: GoogleBooks →
    google_books."""
    from sok.config.api_registry import get_all_services

    wanted = api_name.lower().replace("_", "")
    for service in get_all_services():
        if service.id.replace("_", "") == wanted:
            return service.id
    return api_name.lower()


class UnknownRow(LookupError):
    """No row has this id."""


class InvalidChange(ValueError):
    """A change of a row that cannot be: invalid_selection,
    invalid_destination, invalid_folder."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# The choice of a new folder for a series that has some already
# (rows.series_folder "chosen").
NEW_FOLDER = "new"


def api_language(language: str) -> str:
    """The language of the results: "fr" → "fr-FR", as the desktop app asks."""
    return f"{language}-{language.upper()}" if len(language) == 2 else language


class Searcher:
    """Search the rows, change them, and describe them for the tabs."""

    def __init__(
        self,
        db: Database,
        config: ConfigManager,
        settings: Settings,
        history: Any = None,
    ) -> None:
        self._db = db
        # The History of the renames: the names the library's copies had
        # (copies.compare).
        self._history = history
        self._tracks = TrackCache(db)
        self._config = config
        self._settings = settings
        self._video = VideoFileOperations()
        self._batch_ops: Dict[str, FileListOrganizerMixin] = {
            "music": MusicFileOperations(),
            "books": BookFileOperations(),
            "games": GameFileOperations(),
        }
        # The details of the albums the scenes asked for, by album id: one
        # request per album while the server runs (tags).
        self._albums: Dict[str, Dict[str, Any]] = {}
        # The fake FLAC verdicts are kept beside the database; on_copies is
        # called once the copies are compared again (FlacReader.start).
        self._flac_folder = db.path.parent
        self.on_copies: Optional[Callable[[], None]] = None

    @property
    def _language(self) -> str:
        return api_language(self._config.get("language", "en") or "en")

    def _manager(self, media_type: MediaType) -> Any:
        """The media manager, once sure it has an API for the media type."""
        manager = get_media_manager()
        if not manager.get_available_apis_for_media_type(media_type):
            setting, default = PREFERRED_API[media_type]
            raise SearchStopped(MISSING_KEY, self._config.get(setting) or default)
        return manager

    # ------------------------------------------------------------ Search

    async def search_pending(
        self, progress: Optional[Callable[[int, int], None]] = None
    ) -> int:
        """Search every row not searched yet, kind by kind.

        Args:
            progress: Called with (done, total) after each row.

        Returns:
            The number of rows searched.

        Raises:
            SearchStopped: A key is missing or refused, or the quota is used.
                The kinds of the other services are searched first: a used
                quota of Google Books does not keep the games from their
                search.
        """
        with self._db.transaction() as conn:
            pending = conn.execute(
                "SELECT id, kind, files FROM rows WHERE status = 'pending' ORDER BY id"
            ).fetchall()
        total = len(pending)
        done = 0
        stops: List[SearchStopped] = []
        stopped: set = set()
        for kind, search in SEARCHES.items():
            rows = [r for r in pending if r["kind"] == kind]
            if not rows or search.media_type in stopped:
                continue

            def report(_done: int, _total: int, _file: Path) -> None:
                nonlocal done
                done += 1
                if progress:
                    progress(done, total)

            items = [[Path(f) for f in json.loads(r["files"])] for r in rows]
            try:
                matches = await self._run(self._matcher(kind).match_all(items, report))
            except SearchStopped as exc:
                # The other kinds of this media type use the same service.
                stops.append(exc)
                stopped.add(search.media_type)
                continue
            for row, match in zip(rows, matches):
                await self._save_match(row["id"], kind, match)
        if stops:
            stops[0].others = stops[1:]
            raise stops[0]
        return total

    async def search_row(self, row_id: int, query: Optional[str] = None) -> None:
        """Search one row again, with the text typed or its own text.

        Raises:
            UnknownRow: No row has this id.
            SearchStopped: A key is missing or refused, or the quota is used.
        """
        row = self._row(row_id)
        kind = row["kind"]
        files = [Path(f) for f in json.loads(row["files"])]
        text = (query or "").strip() or None
        before = _sortable(row)
        match = await self._run(self._matcher(kind).match(files, text))
        await self._save_match(row_id, kind, match)
        if kind == "episode":
            self.refresh_folders([row_id])
        self.refresh_languages([row_id])
        await asyncio.to_thread(self.refresh_copies, [row_id])
        self._release(row_id, before)

    def _matcher(self, kind: str) -> BatchMatcher:
        search = SEARCHES[kind]
        return BatchMatcher(
            self._manager(search.media_type),
            search.content_type,
            search.parse,
            self._language if search.localized else None,
            search.same_work,
        )

    @staticmethod
    async def _run(awaitable: Any) -> Any:
        """Await a search; a key or quota problem stops it."""
        try:
            return await awaitable
        except APIAuthenticationError as exc:
            raise SearchStopped(KEY_REFUSED, service_id(exc.api_name)) from exc
        except APIRateLimitError as exc:
            raise SearchStopped(RATE_LIMITED, service_id(exc.api_name)) from exc

    async def _save_match(self, row_id: int, kind: str, match: BatchMatch) -> None:
        details = None
        if (
            kind == "episode"
            and match.status == STATUS_READY
            and match.selected is not None
        ):
            details = await self._series_details(match.candidates[match.selected])
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE rows SET query = ?, year = ?, candidates = ?, selected = ?,"
                " status = ?, details = ? WHERE id = ?",
                (
                    match.query,
                    match.year,
                    json.dumps(match.candidates),
                    match.selected,
                    match.status,
                    json.dumps(details) if details else None,
                    row_id,
                ),
            )

    async def movie_details(self, row: Any) -> Optional[Dict[str, Any]]:
        """The details of the movie picked for a row, with its credits: the
        director and the genres a rename writes into the file
        (write_metadata). None when they fail: the file then gets what the
        search result gives."""
        candidate = selected_candidate(row)
        if not candidate or candidate.get("id") is None:
            return None
        try:
            manager = self._manager(MediaType.VIDEO)
            return await manager.get_details(
                str(candidate["id"]),
                ContentType.MOVIE,
                language=self._language,
                append_to_response="credits",
            )
        except (APIError, SearchStopped, ValueError) as exc:
            logger.warning("Details failed for movie %s: %s", candidate["id"], exc)
            return None

    async def album_details(self, album_id: str) -> Dict[str, Any]:
        """The details of an album of the music service: its tracks with
        their discs, its genres and cover, written into the tracks a rename
        sorts (album_tags.py)."""
        manager = self._manager(MediaType.MUSIC)
        return await manager.get_details(album_id, ContentType.ALBUM)

    async def tags(self, row_id: int) -> Optional[Dict[str, Any]]:
        """What a rename would write into the tracks of a music row, for its
        scene (tags_summary.describe); None when the tags are not written
        (setting off, hard links) or the row has no album yet."""
        row = self._row(row_id)
        if row["media_type"] != "music" or not self._settings.writes_tags():
            return None
        item = self.media_item(row)
        if item is None:
            return None
        album_id = str(getattr(item, "id", "") or "")
        details = self._albums.get(album_id) if album_id else None
        if album_id and details is None:
            try:
                details = await self.album_details(album_id)
            except (APIError, SearchStopped, ValueError) as exc:
                # The table shows the fields of the search result only.
                logger.warning("Details failed for album %s: %s", album_id, exc)
                details = None
            if isinstance(details, dict) and details:
                if len(self._albums) >= 200:
                    self._albums.pop(next(iter(self._albums)))
                self._albums[album_id] = details
        cover = bool((details or {}).get("poster_path") or poster_of(row))
        ops = self.batch_ops("music")
        previews = await asyncio.to_thread(
            preview_tags,
            sorted(json.loads(row["files"])),
            item,
            details,
            bool(self._settings.value("music_replace_tags")),
            ops.extract_info_from_filename,
            cover,
        )
        return describe_tags(previews)

    async def sheet(self, row_id: int) -> Optional[Dict[str, Any]]:
        """What a rename would write into the sheet of a book or a comic, for
        its scene (book_sheets.describe_sheet): {"rows", "state", "kind"};
        a CBR, a CB7 or a PDF gives no rows and the state "cannot". None
        when the series is not written (setting off, hard links), the row
        has no match yet, or its file cannot be read."""
        row = self._row(row_id)
        if row["media_type"] != "books" or not self._settings.writes_series():
            return None
        item = self.media_item(row)
        files = sorted(json.loads(row["files"]))
        if item is None or not files:
            return None
        file = files[0]
        if not writable(file):
            return {"rows": [], "state": "cannot", "kind": Path(file).suffix[1:]}
        summary = await asyncio.to_thread(
            sheet_summary,
            self.batch_ops("books"),
            item,
            file,
            bool(self._settings.value("book_replace_series")),
        )
        return describe_sheet(summary) if summary is not None else None

    async def _series_details(self, candidate: Dict[str, Any]) -> Optional[Dict]:
        """The seasons and the episode titles of a series; None if they fail."""
        manager = self._manager(MediaType.VIDEO)
        series_id = str(candidate.get("id"))
        try:
            details = await manager.get_details(
                series_id, ContentType.TV_SERIES, language=self._language
            )
            episodes = await fetch_episode_titles(
                manager.get_current_api(MediaType.VIDEO),
                series_id,
                details.get("number_of_seasons") or 0,
                self._language,
            )
        except APIError as exc:
            logger.warning("Details failed for series %s: %s", series_id, exc)
            return None
        identity = series_identity(candidate, details, self._video_service())
        return {
            "id": series_id,
            # What finds the folder the series already has.
            "identity": {
                "title": identity.title,
                "year": identity.year,
                "titles": identity.titles,
                "ids": identity.ids,
            },
            "number_of_seasons": details.get("number_of_seasons") or 0,
            "seasons": [
                {"season_number": s.get("season_number"), "name": s.get("name")}
                for s in details.get("seasons", [])
            ],
            "episodes": episodes,
        }

    # ------------------------------------------------------------ Change

    async def change(
        self,
        row_id: int,
        selected: Optional[int] = None,
        destination: Optional[int] = None,
        destinations: int = 1,
        folder: Optional[Union[int, str]] = None,
        track_language: Optional[Dict[str, Any]] = None,
        languages_forced: Optional[bool] = None,
        pdf_kind: Optional[str] = None,
        replace: Optional[bool] = None,
    ) -> None:
        """Pick a candidate (the row is then Ready), a destination folder,
        the folder of a series that has several, the language of a track,
        what a PDF is (a comic or a book), or whether a movie or an episode
        replaces the copy the library has.

        Args:
            row_id: The row.
            selected: Index of the candidate picked.
            destination: Index of the destination folder of its media type.
            destinations: How many destination folders the media type has.
            folder: Index of the existing folder of the series picked, or
                NEW_FOLDER for a new one.
            track_language: {"kind", "position", "language"}: the language
                of a track of its videos (None: back to automatic), for all
                its files.
            languages_forced: True sorts the row without the languages it
                waits for (unsure_languages); False makes it wait again.
            pdf_kind: COMIC or BOOK, for the PDF of a book row: kept for
                the file (comic_pdfs), and the row is searched again as
                what it now is.
            replace: True replaces the copies the library has of its files
                (Replace, Replace anyway), False keeps them (copies.py).

        Raises:
            UnknownRow: No row has this id.
            InvalidChange: invalid_selection, invalid_destination,
                invalid_folder, invalid_track_language, invalid_pdf_kind or
                invalid_replace.
            SearchStopped: With pdf_kind, the search again stopped (a key
                missing or refused, a quota used); the choice is kept.
        """
        row = self._row(row_id)
        before = _sortable(row)
        if pdf_kind is not None:
            await self._set_pdf_kind(row, pdf_kind)
            self._release(row_id, before)
            return
        if replace is not None:
            if copies.describe(row, False) is None:
                raise InvalidChange("invalid_replace")
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE rows SET replace_old = ? WHERE id = ?",
                    (int(replace), row_id),
                )
            self._set_copies_pending([row_id])
            self._release(row_id, before)
            return
        choices = None
        if track_language is not None:
            choices = self._track_choice(row, track_language)
        if languages_forced is not None:
            if row["media_type"] not in VIDEO_TYPES:
                raise InvalidChange("invalid_track_language")
            choices = with_forced(
                row if choices is None else {**dict(row), "track_choices": choices},
                json.loads(row["files"]),
                languages_forced,
            )
        candidates = json.loads(row["candidates"])
        if selected is not None and not 0 <= selected < len(candidates):
            raise InvalidChange("invalid_selection")
        if destination is not None and not 0 <= destination < max(destinations, 1):
            raise InvalidChange("invalid_destination")
        if folder is not None:
            self._choose_folder(row, folder)

        details = row["details"]
        if selected is not None and row["kind"] == "episode":
            current = json.loads(details) if details else None
            wanted = str(candidates[selected].get("id"))
            if not current or current.get("id") != wanted:
                found = await self._series_details(candidates[selected])
                details = json.dumps(found) if found else None
        with self._db.transaction() as conn:
            if selected is not None:
                # A result picked for a PDF of images: the user takes it as
                # the book it is (kind_pending).
                conn.execute(
                    "UPDATE rows SET selected = ?, status = ?, details = ?,"
                    " kind_pending = 0 WHERE id = ?",
                    (selected, STATUS_READY, details, row_id),
                )
            if choices is not None:
                conn.execute(
                    "UPDATE rows SET track_choices = ? WHERE id = ?",
                    (choices, row_id),
                )
            if destination is not None:
                conn.execute(
                    "UPDATE rows SET destination = ? WHERE id = ?",
                    (destination, row_id),
                )
        if selected is not None and row["kind"] == "episode":
            self.refresh_folders([row_id])
        self.refresh_languages([row_id])
        if selected is not None or destination is not None or folder is not None:
            await asyncio.to_thread(self.refresh_copies, [row_id])
        self._release(row_id, before)

    async def _set_pdf_kind(self, row: Any, kind: str) -> None:
        """Keep what the PDF of a book row is, then search it again when it
        changes between book and comic: its series key, its search and its
        destination are those of what it now is."""
        files = json.loads(row["files"])
        if (
            kind not in (COMIC, BOOK)
            or row["kind"] != ContentType.BOOK.value
            or len(files) != 1
            or not is_pdf(files[0])
        ):
            raise InvalidChange("invalid_pdf_kind")
        path = Path(files[0])
        was_comic = is_comic(path)
        try:
            comic_pdfs().set(path, kind)
        except OSError:
            raise InvalidChange("invalid_pdf_kind") from None
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE rows SET kind_pending = 0, series = ? WHERE id = ?",
                (json.dumps(book_series(path) or {}), row["id"]),
            )
        if is_comic(path) != was_comic:
            match = await self._run(self._matcher(row["kind"]).match([path]))
            await self._save_match(row["id"], row["kind"], match)

    def _release(self, row_id: int, before: bool) -> None:
        """Mark a row the user just made Ready (a match, a folder, the
        languages of its tracks): the next pass of the automatic sorting
        takes it, even with no new file (rows.released)."""
        row = self._row(row_id)
        if not before and _sortable(row):
            with self._db.transaction() as conn:
                conn.execute("UPDATE rows SET released = 1 WHERE id = ?", (row_id,))

    def refresh_languages(
        self, row_ids: Optional[Iterable[int]] = None, release: bool = False
    ) -> None:
        """Say again which video rows wait for the languages of their tracks
        (language_pending, the unsure_languages setting): after an
        analysis, a choice, a search, or a change of the settings.

        Args:
            row_ids: These rows only; every video row when None.
            release: A change of the user (the settings): a row that waited
                and no longer does is released for the automatic sorting.
        """
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM rows WHERE media_type IN"
                f" ({', '.join('?' * len(VIDEO_TYPES))})",
                VIDEO_TYPES,
            ).fetchall()
        if row_ids is not None:
            wanted = set(row_ids)
            rows = [r for r in rows if r["id"] in wanted]
        mode = self._settings.value("unsure_languages")
        fill, to_mkv = self._settings.fill_languages(), self._settings.to_mkv()
        writable = self._settings.writes_tracks()
        updates = []
        for row in rows:
            files = json.loads(row["files"])
            # Only a Ready row waits: the others are to pick or search already.
            waits = row["status"] == STATUS_READY and unsure(
                row, files, self._tracks.tracks(files), fill, to_mkv, writable, mode
            )
            freed = release and bool(row["language_pending"]) and not waits
            updates.append((int(waits), int(freed), row["id"]))
        with self._db.transaction() as conn:
            conn.executemany(
                "UPDATE rows SET language_pending = ?,"
                " released = MAX(released, ?) WHERE id = ?",
                updates,
            )

    # ------------------------------------------- A copy the library has

    def auto_replace(self) -> bool:
        """The setting auto_replace (copies.replaces)."""
        return bool(self._settings.value("auto_replace"))

    def flac_checks(self) -> Optional[Any]:
        """The fake FLAC verdicts (flac_check.shared), None with the setting
        find_suspect_flac off."""
        if not self._settings.value("find_suspect_flac"):
            return None
        from sok.library.flac_check import shared

        return shared(self._flac_folder)

    def copy_types(self) -> Tuple[str, ...]:
        """The tabs whose rows are compared with the library: the videos,
        and the music with the setting music_better_version."""
        if self._settings.value("music_better_version"):
            return (*VIDEO_TYPES, "music")
        return VIDEO_TYPES

    def refresh_copies(
        self, row_ids: Optional[Iterable[int]] = None, release: bool = False
    ) -> None:
        """Compare again the Ready movies, episodes and tracks (copy_types)
        with the copies the library has of them (copies.py): after an
        analysis, a search, a choice, a rename (the library changed) or a
        change of the settings. A music row is forgotten when the setting
        music_better_version is off.

        The user's answer (replace_old) stays while the row is compared for
        the same destination and targets and against the same copies.

        Args:
            row_ids: These rows only; every video row when None.
            release: A change of the user (the settings): a row that waited
                and no longer does is released for the automatic sorting.
        """
        compared = self.copy_types()
        every = (*VIDEO_TYPES, "music")
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM rows WHERE media_type IN"
                f" ({', '.join('?' * len(every))})",
                every,
            ).fetchall()
        if row_ids is not None:
            wanted = set(row_ids)
            rows = [r for r in rows if r["id"] in wanted]
        can_read = mkvmerge_path() is not None
        flac = self.flac_checks()
        updates = []
        for row in rows:
            found: Optional[Dict[str, Any]] = None
            answer = row["replace_old"]
            ready = row["status"] == STATUS_READY and row["media_type"] in compared
            item = self.media_item(row) if ready else None
            destination = self.destination(row)
            if item is not None and destination is not None:
                files = json.loads(row["files"])
                names = self.new_names(row["media_type"], item, files, destination)
                targets = [os.path.join(destination, n) for n in names]
                pairs = [(Path(f), Path(t)) for f, t in zip(files, targets)]
                try:
                    verdicts = copies.compare(pairs, self._history, can_read, flac)
                except OSError as exc:
                    logger.warning("Copies of row %s not checked: %s", row["id"], exc)
                    verdicts = [None] * len(files)
                found = {
                    "for": copies.checked_for(destination, targets),
                    "verdicts": [verdict_to_dict(v) for v in verdicts],
                }
                before = copies.stored(row)
                if (
                    not before
                    or before["for"] != found["for"]
                    or _old_paths(before) != _old_paths(found)
                ):
                    answer = None
            if found is not None and not any(found["verdicts"]):
                found, answer = None, None
            updates.append((json.dumps(found) if found else None, answer, row["id"]))
        with self._db.transaction() as conn:
            conn.executemany(
                "UPDATE rows SET copies = ?, replace_old = ? WHERE id = ?", updates
            )
        self._set_copies_pending([u[-1] for u in updates], release)
        if self.on_copies is not None:
            self.on_copies()

    def _set_copies_pending(self, row_ids: List[int], release: bool = False) -> None:
        """Say again which rows wait for an answer about their copies.

        With release, a row that waited and no longer does is released for
        the automatic sorting."""
        if not row_ids:
            return
        auto = self.auto_replace()
        marks = ",".join("?" * len(row_ids))
        with self._db.transaction() as conn:
            rows = conn.execute(
                f"SELECT * FROM rows WHERE id IN ({marks})", row_ids
            ).fetchall()
            for row in rows:
                waits = copies.pending(row, auto)
                freed = release and bool(row["copies_pending"]) and not waits
                conn.execute(
                    "UPDATE rows SET copies_pending = ?,"
                    " released = MAX(released, ?) WHERE id = ?",
                    (int(waits), int(freed), row["id"]),
                )

    # ------------------------------------------------- Existing series folder

    @staticmethod
    def _track_choice(row: Any, change: Dict[str, Any]) -> str:
        """The track_choices of a row with one more choice, as JSON.

        Raises:
            InvalidChange: invalid_track_language, for a row that is not a
                video, a kind, place or language S.O.K does not know.
        """
        kind, position = change.get("kind"), change.get("position")
        language = change.get("language")
        if (
            row["media_type"] not in VIDEO_TYPES
            or kind not in KINDS
            or not isinstance(position, int)
            or isinstance(position, bool)
            or position < 1
            or (language is not None and language not in LANGUAGE_CODES)
        ):
            raise InvalidChange("invalid_track_language")
        return with_choice(row, json.loads(row["files"]), kind, position, language)

    def _video_service(self) -> str:
        """The service of the ids of the series: "tvdb" or "tmdb"."""
        api = get_media_manager().get_current_api(MediaType.VIDEO)
        return "tvdb" if "tvdb" in type(api).__name__.lower() else "tmdb"

    def _identity(self, row: Any) -> Optional[SeriesIdentity]:
        """The identity of the series picked for a row, or None before a
        match. Rows matched before 1.6 have no identity in their details:
        the search result gives its title and its id."""
        candidates = json.loads(row["candidates"])
        selected = row["selected"]
        if selected is None or not 0 <= selected < len(candidates):
            return None
        details = json.loads(row["details"]) if row["details"] else {}
        saved = details.get("identity")
        if saved:
            return SeriesIdentity(
                saved.get("title") or "",
                saved.get("year"),
                list(saved.get("titles") or []),
                dict(saved.get("ids") or {}),
            )
        return series_identity(candidates[selected], None, self._video_service())

    def known_folders(self, ids: Dict[str, str]) -> List[str]:
        """The folders S.O.K put a series in before, from its ids."""
        keys = [f"{service}:{value}" for service, value in ids.items()]
        if not keys:
            return []
        marks = ",".join("?" * len(keys))
        with self._db.transaction() as conn:
            return [
                r["path"]
                for r in conn.execute(
                    f"SELECT path FROM series_folders WHERE series IN ({marks})", keys
                )
            ]

    def remember_folder(self, row: Any, folder: str, date: str) -> None:
        """Keep the folder a series was put in, for its next episodes."""
        identity = self._identity(row)
        if identity is None:
            return
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO series_folders (series, path, date)"
                " VALUES (?, ?, ?)",
                [(f"{s}:{v}", folder, date) for s, v in identity.ids.items()],
            )

    def refresh_folders(self, row_ids: Optional[Iterable[int]] = None) -> None:
        """Look again for the folder each series already has.

        One folder found is chosen (and its destination with it); several
        wait for a choice. A choice made by hand stays while the same
        folders are found.

        Args:
            row_ids: These rows only; every episode row when None.
        """
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM rows WHERE kind = 'episode' ORDER BY id"
            ).fetchall()
        if row_ids is not None:
            wanted = set(row_ids)
            rows = [r for r in rows if r["id"] in wanted]
        roots = self._settings.folders()["tv"]
        for row in rows:
            identity = self._identity(row) if row["status"] == STATUS_READY else None
            matches = (
                find_series_folders(identity, roots, self.known_folders(identity.ids))
                if identity is not None
                else []
            )
            found: Optional[Dict[str, Any]] = None
            destination = row["destination"]
            if matches:
                paths = [m.path for m in matches]
                before = json.loads(row["series_folder"] or "null")
                chosen: Optional[Union[int, str]] = 0 if len(matches) == 1 else None
                if before and [m["path"] for m in before["matches"]] == paths:
                    chosen = before.get("chosen", chosen)
                found = {"matches": [m.to_dict() for m in matches], "chosen": chosen}
                if isinstance(chosen, int):
                    destination = matches[chosen].root
            pending = int(found is not None and found["chosen"] is None)
            with self._db.transaction() as conn:
                conn.execute(
                    "UPDATE rows SET series_folder = ?, folder_pending = ?,"
                    " destination = ? WHERE id = ?",
                    (
                        json.dumps(found) if found else None,
                        pending,
                        destination,
                        row["id"],
                    ),
                )

    def _choose_folder(self, row: Any, folder: Union[int, str]) -> None:
        """Pick one of the folders a series has, or NEW_FOLDER."""
        found = json.loads(row["series_folder"] or "null")
        if not found:
            raise InvalidChange("invalid_folder")
        matches = found["matches"]
        if folder != NEW_FOLDER and not (
            isinstance(folder, int) and 0 <= folder < len(matches)
        ):
            raise InvalidChange("invalid_folder")
        found["chosen"] = folder
        destination = row["destination"]
        if isinstance(folder, int):
            destination = matches[folder]["root"]
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE rows SET series_folder = ?, folder_pending = 0,"
                " destination = ? WHERE id = ?",
                (json.dumps(found), destination, row["id"]),
            )

    @staticmethod
    def chosen_folder(row: Any) -> Optional[Dict[str, Any]]:
        """The existing folder a row's series goes into, or None for a new
        one (also when another destination was picked since)."""
        found = json.loads(row["series_folder"] or "null")
        if not found or not isinstance(found.get("chosen"), int):
            return None
        match = found["matches"][found["chosen"]]
        return match if match["root"] == row["destination"] else None

    # ---------------------------------------------------------- Reading

    def _row(self, row_id: int) -> Any:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM rows WHERE id = ?", (row_id,)).fetchone()
        if row is None:
            raise UnknownRow(row_id)
        return row

    def rows(self, media_type: str) -> List[Dict[str, Any]]:
        """The rows of a tab, as the interface shows them."""
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM rows WHERE media_type = ? ORDER BY id", (media_type,)
            ).fetchall()
        return [self.describe(row) for row in rows]

    def row(self, row_id: int) -> Dict[str, Any]:
        return self.describe(self._row(row_id))

    def describe(self, row: Any) -> Dict[str, Any]:
        """A row with its candidates and, once matched, the new names."""
        candidates = json.loads(row["candidates"])
        details = json.loads(row["details"]) if row["details"] else None
        files = json.loads(row["files"])
        errors = json.loads(row["errors"]) if row["errors"] else {}
        item = self.media_item(row)
        names = (
            self.new_names(row["media_type"], item, files, self.destination(row))
            if item is not None
            else [None] * len(files)
        )
        video = row["media_type"] in VIDEO_TYPES
        tracks = self._tracks.tracks(files) if video else {}
        candidate = selected_candidate(row)
        fill, to_mkv = self._settings.fill_languages(), self._settings.to_mkv()
        writable = self._settings.writes_tracks()
        return {
            "id": row["id"],
            "media_type": row["media_type"],
            "kind": row["kind"],
            "title": row["title"],
            "query": row["query"],
            "year": row["year"],
            "status": row["status"],
            "selected": row["selected"],
            "destination": row["destination"],
            "candidates": [_candidate(c) for c in candidates],
            "files": [
                {
                    "path": path,
                    "name": Path(path).name,
                    "new_name": name,
                    # A comic: a comic archive, or a PDF said to be one.
                    "comic": is_comic(path),
                    # Why the last rename left the file: {"code", "message"}.
                    "error": errors.get(path),
                    # The tracks without a language, and those a rename
                    # fills in; None when not read (not a video).
                    "tracks": describe_tracks(
                        tracks.get(path),
                        path,
                        candidate,
                        fill,
                        to_mkv,
                        choices_for(row, path),
                        writable,
                    ),
                }
                for path, name in zip(files, names)
            ],
            "episodes_found": len(details["episodes"]) if details else None,
            # The folders the series already has: {"matches", "chosen"}, and
            # whether the row waits for a choice among them.
            "series_folder": json.loads(row["series_folder"] or "null"),
            "folder_pending": bool(row["folder_pending"]),
            # The series of a book, read at the scan (book_series): {"key",
            # "name", "number", "source"}; the web gathers the rows of one key.
            "series": _series(row, candidate, files),
            # The PDF of a book row: {"images_only", "choice"} (comic_pdfs),
            # None for any other row.
            "pdf": _pdf(row, files),
            # Waits for the user to say comic or book (a PDF of images):
            # to pick, never sorted until then.
            "kind_pending": bool(row["kind_pending"]),
            # Whether it waits for the languages of its tracks
            # (unsure_languages): it is to pick, never sorted until then.
            "language_pending": bool(row["language_pending"]),
            # The tracks without a language of its videos, for the user to
            # give them one (see tracks.row_tracks); None when not read.
            "track_languages": row_tracks(row, files, tracks, fill, to_mkv, writable)
            if video
            else None,
            # The copies the library has of its files (copies.describe),
            # None when it has none; and whether the row waits for Replace.
            "copies": copies.describe(row, self.auto_replace(), self.destination(row))
            if row["media_type"] in self.copy_types()
            else None,
            "copies_pending": bool(row["copies_pending"]),
            # The fake FLAC check of the lossless tracks of a music row
            # (flac_check.summary): None without any, or with the setting off.
            "flac": self._flac_summary(row, files),
            # What the scene shows without opening the files.
            "size": _size(files),
            "quality": _quality(files[0]) if files else None,
        }

    def _flac_summary(self, row: Any, files: List[str]) -> Optional[Dict[str, Any]]:
        if row["media_type"] != "music":
            return None
        checks = self.flac_checks()
        if checks is None:
            return None
        from sok.library.flac_check import summary

        return summary([Path(f) for f in files], checks)

    def destination(self, row: Any) -> Optional[str]:
        """The destination folder of a row, if its media type has one."""
        folders = self._settings.folders()[row["media_type"]]
        if not folders:
            return None
        return folders[row["destination"] if row["destination"] < len(folders) else 0]

    def comics_folder(self) -> Optional[str]:
        """The destination of the comics and manga, if one is set."""
        folders = self._settings.folders()[COMICS]
        return folders[0] if folders else None

    def media_item(self, row: Any) -> Any:
        """The media item of the candidate picked for a row, or None before a
        match.

        A series gets the titles of its episodes and the folders of its
        seasons ("Season 2 - The Name", in the language of the settings).
        """
        search = SEARCHES.get(row["kind"])
        candidates = json.loads(row["candidates"])
        selected = row["selected"]
        if search is None or selected is None or not candidates:
            return None
        candidate = dict(candidates[selected])
        details = json.loads(row["details"]) if row["details"] else None
        if details:
            candidate["episodes"] = details["episodes"]
        item = create_media_item(
            candidate,
            search.factory_type,
            get_media_manager(),
            language=self._config.get("language", "en") or "en",
        )
        if isinstance(item, Series) and details:
            season_word = self._config.load_language().get("season", "Season")
            item.seasons = season_folders(details, season_word)
        if isinstance(item, Series):
            existing = self.chosen_folder(row)
            if existing:
                item.folder_name = os.path.basename(existing["path"].rstrip("/\\"))
        return item

    def new_names(
        self,
        media_type: str,
        item: Any,
        files: List[str],
        destination: Optional[str],
    ) -> List[str]:
        """The new path of each file of a row under its destination.

        A movie gets its file name, an episode its series and season folders
        (an existing season folder of the destination first), the other kinds
        the folders and the name the desktop batches give them
        (batch_target): the artist and album folder of a track, the author
        folder of a book, the platform folder of a game. A video converted
        to MKV (convert_to_mkv) gets .mkv.
        """
        to_mkv = self._settings.to_mkv()
        if media_type == "movies":
            return [
                self._video.generate_new_filename(item, Path(f).name, to_mkv)
                for f in files
            ]
        if media_type == "tv":
            root = destination or ""
            series = os.path.join(root, item.get_folder_structure()[0])
            names = []
            for file in files:
                name = Path(file).name
                folder = self._video.episode_folder(
                    item, name, series, on_disk=bool(root)
                )
                path = os.path.join(
                    os.path.relpath(folder, root) if root else folder,
                    self._video.generate_new_filename(item, name, to_mkv),
                )
                names.append(Path(path).as_posix())
            return names
        ops = self._batch_ops[media_type]
        alone = len(files) == 1
        names = []
        for file in files:
            folders, name = ops.batch_target(item, Path(file), alone)
            names.append("/".join([*folders, name]))
        return names

    def batch_ops(self, media_type: str) -> Any:
        """The file operations that rename a media type."""
        return self._batch_ops.get(media_type, self._video)


def _sortable(row: Any) -> bool:
    """Whether a rename takes a row: Ready, matched, waiting for nothing."""
    return (
        row["status"] == STATUS_READY
        and row["selected"] is not None
        and not row["folder_pending"]
        and not row["language_pending"]
        and not row["kind_pending"]
        and not row["copies_pending"]
    )


def _old_paths(found: Dict[str, Any]) -> List[Optional[str]]:
    """The copies of the library a row was compared with."""
    return [v["old_path"] if v else None for v in found["verdicts"]]


def _candidate(candidate: Dict[str, Any]) -> Dict[str, Any]:
    """What the interface shows of a search result."""
    overview = candidate.get("overview") or ""
    return {
        "id": candidate.get("id"),
        "title": candidate.get("title") or candidate.get("name"),
        "original_title": candidate.get("original_title")
        or candidate.get("original_name"),
        "by": _by(candidate),
        "year": candidate_year(candidate),
        "poster": candidate.get("poster_path") or candidate.get("image_url"),
        "overview": overview[:OVERVIEW_LENGTH],
        # Of a book, when its service gives them.
        "publisher": _first(candidate.get("publisher") or candidate.get("publishers")),
        "isbn": candidate.get("isbn13") or _first(candidate.get("isbn")),
        # A comic read from its own file (comic_from_file): no service
        # knows it, its series and volume come from the file.
        "from_file": bool(candidate.get("from_file")),
        "series": candidate.get("series"),
        "series_number": candidate.get("series_number"),
        "series_source": candidate.get("series_source"),
        # A comic series: the service that found it (anilist, comicvine),
        # and its kind when it is sure (manga, comics).
        "service": candidate.get("service"),
        "comic_kind": candidate.get("comic_kind"),
    }


# The services that find comic series.
COMIC_SERVICES = ("anilist", "comicvine")


def _series(
    row: Any, candidate: Optional[Dict[str, Any]], files: List[str]
) -> Optional[Dict[str, Any]]:
    """The series of a book row, read at the scan. Matched with a comic
    service: its name as the service writes it when it is the same name
    ("one piece" gives One Piece, never a translation), and the title of
    the volume, read from the file ("volume_title"; a service knows the
    series, not the volume)."""
    series = json.loads(row["series"] or "null") or None
    if not series or not candidate or not files:
        return series
    if candidate.get("service") not in COMIC_SERVICES:
        return series
    found = str(candidate.get("title") or "")
    if same_name(found, series.get("name") or ""):
        series["name"] = found
    local = BookFileOperations().comic_from_file(Path(files[0])) or {}
    title = str(local.get("title") or "")
    series["volume_title"] = "" if same_name(title, series["name"]) else title
    return series


def _pdf(row: Any, files: List[str]) -> Optional[Dict[str, Any]]:
    """What S.O.K reads of the PDF of a book row, and what the user said it
    is: {"images_only", "choice"} (COMIC, BOOK or None)."""
    if row["kind"] != ContentType.BOOK.value or len(files) != 1:
        return None
    if not is_pdf(files[0]):
        return None
    return {
        "images_only": images_only(files[0]),
        "choice": comic_pdfs().choice(files[0]),
    }


def _first(value: Any) -> Optional[str]:
    """A text, or the first text of a list (Open Library gives lists)."""
    if isinstance(value, list):
        value = next((v for v in value if isinstance(v, str) and v), None)
    return value if isinstance(value, str) and value else None


def _by(candidate: Dict[str, Any]) -> Optional[str]:
    """The artist of an album or a track, the authors of a book."""
    artist = candidate.get("artist")
    if isinstance(artist, str) and artist:
        return artist
    authors = [a for a in candidate.get("authors") or [] if isinstance(a, str)]
    return ", ".join(authors) or None


def search_error(exc: SearchStopped) -> Dict[str, Any]:
    """{"code", "service"}, and "others" when other services stopped too."""
    error: Dict[str, Any] = {"code": exc.code, "service": exc.service}
    if exc.others:
        error["others"] = [{"code": o.code, "service": o.service} for o in exc.others]
    return error


def _size(files: List[str]) -> int:
    """The size of the files of a row in bytes, those still there."""
    size = 0
    for path in files:
        try:
            size += os.stat(path).st_size
        except OSError:
            continue
    return size


def _quality(path: str) -> Optional[str]:
    """The quality read from a file name: "2160p · x265 · DTS", or None."""
    info = FileParsingMixin.extract_quality_metadata(Path(path).name)
    parts = [info.get(part) for part in ("quality", "codec", "audio")]
    return " · ".join(part for part in parts if part) or None


def poster_of(row: Any) -> Optional[str]:
    """The poster of the result picked for a row, if it has one."""
    if row["selected"] is None:
        return None
    candidates = json.loads(row["candidates"])
    if not 0 <= row["selected"] < len(candidates):
        return None
    candidate = candidates[row["selected"]]
    return candidate.get("poster_path") or candidate.get("image_url")
