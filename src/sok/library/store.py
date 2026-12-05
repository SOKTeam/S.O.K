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
"""The check of the library in the desktop app: its last report, kept in a
file of the data folder, and what the screen does with it.

No Qt: the page runs these in a worker thread. A check first empties the
days of the S.O.K trash older than library_trash_days, reads the
destination folders, then asks the services what the series and albums
lack. A check stopped, or that failed, keeps the report before it.

The app has no weekly check (it is not always open): it checks on demand,
once when the destination folders are first set, and at launch when
library_check_at_launch is on and the last check is over a week old.
"""

import json
import logging
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from sok.library.actions import (
    TRASH_DAYS,
    FixReport,
    fix_findings,
    is_ready,
    purge_trash,
    remember_choice,
)
from sok.library.checks import check_library
from sok.library.choices import CHOICES_FILE, LibraryChoices
from sok.library.counts import count_library, counts_of, history_mark
from sok.library.flac_check import checker
from sok.library.online import CACHE_FILE, LookupCache, check_item, check_online
from sok.library.report import (
    BOOKS,
    GAMES,
    MOVIES,
    MUSIC,
    TV,
    UNIDENTIFIED,
    LibraryReport,
)

logger = logging.getLogger(__name__)

REPORT_FILE = "library-report.json"
COUNTS_FILE = "library-counts.json"
WEEK = timedelta(days=7)

# Phases of a running check.
PURGE = "purge"
READ = "read"
FLAC = "flac"
ONLINE = "online"

# The settings of the desktop app that hold the destination folders. TV
# shows go with the movies while their own folder is not set.
FOLDER_KEYS = {
    MOVIES: "default_video_path",
    TV: "default_series_path",
    MUSIC: "default_music_path",
    BOOKS: "default_books_path",
    GAMES: "default_games_path",
}


class StoreError(Exception):
    """What cannot be done: no_destination, unknown_finding,
    not_unidentified, unknown_candidate."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class Stopped(Exception):
    """The user stopped the check."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def desktop_roots(settings: Dict[str, Any]) -> Dict[str, List[str]]:
    """The destination folders of the desktop settings, by media type."""
    roots: Dict[str, List[str]] = {}
    for media_type, key in FOLDER_KEYS.items():
        value = str(settings.get(key) or "").strip()
        if not value and media_type == TV:
            value = str(settings.get(FOLDER_KEYS[MOVIES]) or "").strip()
        roots[media_type] = [value] if value else []
    # The comics are checked with the books.
    comics = str(settings.get("default_comics_path") or "").strip()
    if comics and comics not in roots[BOOKS]:
        roots[BOOKS].append(comics)
    return roots


class LibraryStore:
    """The last check of the library and its changes."""

    def __init__(
        self,
        folder: Path,
        settings: Callable[[], Dict[str, Any]],
        services: Optional[Callable[[], Any]] = None,
        history: Any = None,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        """
        Args:
            folder: The data folder: the report, the choices and the cache of
                the answers are kept there.
            settings: Gives the settings (folders, name formats, trash days).
            services: Gives the services to ask (ServiceLookup by default).
            history: The history (get_history() by default).
            now: The local time (the tests change it).
        """
        self.folder = Path(folder)
        self._settings = settings
        self._services = services
        self._history = history
        self._now = now

    @property
    def path(self) -> Path:
        return self.folder / REPORT_FILE

    def _choices(self) -> LibraryChoices:
        return LibraryChoices(self.folder / CHOICES_FILE)

    def _cache(self) -> LookupCache:
        return LookupCache(self.folder / CACHE_FILE)

    def _lookup(self) -> Any:
        if self._services is not None:
            return self._services()
        from sok.library.online import ServiceLookup

        language = str(self._settings().get("language") or "en")
        if len(language) == 2:
            language = f"{language}-{language.upper()}"
        return ServiceLookup.from_media_manager(language)

    # ------------------------------------------------------------ Folders

    def roots(self) -> Dict[str, List[str]]:
        return desktop_roots(self._settings())

    def all_roots(self) -> List[str]:
        found: List[str] = []
        for paths in self.roots().values():
            found.extend(p for p in paths if p not in found)
        return found

    # ------------------------------------------------------------- Stored

    def stored(self) -> Optional[Dict[str, Any]]:
        """The last check: date, finished, auto and its report (items kept),
        or None when the library was never checked."""
        try:
            with open(self.path, encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Could not read %s: %s", self.path, exc)
            return None
        return data if isinstance(data, dict) and "report" in data else None

    def _write(self, data: Dict[str, Any], path: Optional[Path] = None) -> None:
        """Write the report (or another file of the store) whole or not at
        all."""
        self.folder.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False)
            os.replace(temp, path or self.path)
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise

    def report(self) -> Optional[LibraryReport]:
        stored = self.stored()
        return None if stored is None else LibraryReport.from_dict(stored["report"])

    def _save_report(self, report: LibraryReport) -> None:
        stored = self.stored() or {"date": _now(), "finished": _now(), "auto": False}
        stored["report"] = report.to_dict(items=True)
        self._write(stored)

    def summary(self) -> Optional[Dict[str, Any]]:
        """The last check as the screen reads it (date, finished, auto and
        the report): each finding says whether "Fix" takes it as it is
        (ready) and whether it is left as it is (left). None when never
        checked."""
        stored = self.stored()
        if stored is None:
            return None
        report = LibraryReport.from_dict(stored["report"])
        choices = self._choices()
        data = report.to_dict()
        for finding, out in zip(report.findings, data["findings"]):
            out["ready"] = is_ready(finding)
            out["left"] = choices.is_left(finding.id)
        return {
            "date": stored["date"],
            "finished": stored["finished"],
            "auto": stored["auto"],
            "report": data,
        }

    def due_at_launch(self) -> bool:
        """Whether the app checks the library as it starts: the setting is
        on, there is a destination folder, and the last check is over a
        week old (or there was none)."""
        settings = self._settings()
        if not settings.get("library_check_at_launch") or not self.all_roots():
            return False
        stored = self.stored()
        if stored is None:
            return True
        try:
            last = datetime.fromisoformat(stored["date"])
        except (KeyError, ValueError):
            return True
        return datetime.now(timezone.utc) - last >= WEEK

    def never_checked(self) -> bool:
        return not self.path.exists()

    # ------------------------------------------------------------- Counts

    def _mark(self) -> str:
        history = self._history
        if history is None:
            from sok.core.history import get_history

            history = get_history()
        return history_mark(history.operations())

    def counts(self) -> Optional[Dict[str, Any]]:
        """The last count of the library (see sok.library.counts), or None
        when it was never counted."""
        try:
            with open(self.folder / COUNTS_FILE, encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            logger.warning("Could not read %s: %s", COUNTS_FILE, exc)
            return None
        return data if isinstance(data, dict) and "counts" in data else None

    def counts_due(self) -> bool:
        """Whether to count again: never counted, or the history changed
        since (a rename, an undo, a fix)."""
        if not self.all_roots():
            return False
        stored = self.counts()
        return stored is None or stored.get("mark") != self._mark()

    def count(self) -> Optional[Dict[str, Any]]:
        """Count the library now and keep it; None without destination
        folder."""
        result = count_library(self.roots(), self._mark())
        if result is not None:
            self._write(result, self.folder / COUNTS_FILE)
        return result

    # ------------------------------------------------------------ A check

    def _trash_days(self) -> int:
        try:
            return int(self._settings().get("library_trash_days") or TRASH_DAYS)
        except (TypeError, ValueError):
            return TRASH_DAYS

    def purge(self) -> None:
        """Empty the days of the trash older than the delay of the settings."""
        result = purge_trash(
            self.all_roots(), self._trash_days(), self._history, self._now().date()
        )
        if result.days:
            logger.info(
                "Trash emptied: %d files, %d bytes (%s)",
                result.files,
                result.size,
                ", ".join(result.days),
            )

    async def check(
        self,
        progress: Callable[..., None],
        auto: bool = False,
    ) -> None:
        """Check the library and keep the report.

        Args:
            progress: Called with the phase and how far it is (phase, folder,
                folders, media_type, done, total; FLAC gives done and total
                tracks); it may raise Stopped.
            auto: Started by the app (at launch or at the first folders).

        Raises:
            StoreError: no_destination.
            Stopped: The user stopped it; the report before stays.
        """
        roots = self.roots()
        if not any(roots.values()):
            raise StoreError("no_destination")
        started = _now()
        progress(phase=PURGE)
        self.purge()
        progress(phase=READ, folder=None, folders=0)
        folders = 0

        def read(folder: Path) -> None:
            nonlocal folders
            folders += 1
            progress(phase=READ, folder=str(folder), folders=folders)

        settings = self._settings()
        flac = (
            checker(
                self.folder,
                lambda done, total: progress(phase=FLAC, done=done, total=total),
            )
            if settings.get("find_suspect_flac", True)
            else None
        )
        report = check_library(roots, settings, read, flac)
        progress(phase=ONLINE, folder=None)
        await check_online(
            report,
            self._lookup(),
            self._cache(),
            self._choices(),
            progress=lambda media_type, done, total: progress(
                phase=ONLINE, media_type=media_type, done=done, total=total
            ),
        )
        self._write(
            {
                "date": started,
                "finished": _now(),
                "auto": auto,
                "report": report.to_dict(items=True),
            }
        )
        # The check counted the library too.
        self._write(counts_of(report, self._mark()), self.folder / COUNTS_FILE)

    # --------------------------------------------------------- Changes

    def fix(self, ids: List[str], keep: Optional[Dict[str, int]] = None) -> FixReport:
        """Fix findings of the last report, as one operation of the history.

        The findings left as they are, and the ids the report no longer has,
        are left ("unknown"); the fixed ones leave the report.
        """
        report = self.report()
        if report is None:
            raise StoreError("unknown_finding")
        choices = self._choices()
        wanted = [
            finding
            for finding in report.findings
            if finding.id in ids and not choices.is_left(finding.id)
        ]
        result = fix_findings(
            wanted, self.all_roots(), keep, self._history, self._now().date()
        )
        for unknown in ids:
            if unknown not in {f.id for f in wanted}:
                result.left[unknown] = "unknown"
        fixed = set(result.fixed)
        report.findings = [f for f in report.findings if f.id not in fixed]
        self._save_report(report)
        return result

    def leave(self, finding_id: str, left: bool = True) -> None:
        """Leave a finding as it is (or show it again): the next checks keep
        it out."""
        choices = self._choices()
        if left:
            report = self.report()
            finding = report.finding(finding_id) if report else None
            if finding is None:
                raise StoreError("unknown_finding")
            choices.leave(finding_id, finding.title)
        else:
            choices.show_again(finding_id)
        choices.save()

    async def choose(self, finding_id: str, candidate: Optional[int]) -> str:
        """Keep which series or album an unidentified finding is, then look
        it up at once.

        Returns:
            ONLINE_DONE, or why the lookup did not happen (no_key, quota,
            offline, error): the choice is kept all the same.
        """
        report = self.report()
        finding = report.finding(finding_id) if report else None
        if report is None or finding is None:
            raise StoreError("unknown_finding")
        if finding.kind != UNIDENTIFIED:
            raise StoreError("not_unidentified")
        candidates = finding.details.get("candidates") or []
        if candidate is not None and not 0 <= candidate < len(candidates):
            raise StoreError("unknown_candidate")
        choices = self._choices()
        remember_choice(
            finding, None if candidate is None else candidates[candidate], choices
        )
        state = await check_item(
            report, finding_id, self._lookup(), self._cache(), choices
        )
        self._save_report(report)
        return state


__all__ = [
    "LibraryStore",
    "StoreError",
    "Stopped",
    "desktop_roots",
    "REPORT_FILE",
    "PURGE",
    "READ",
    "ONLINE",
]
