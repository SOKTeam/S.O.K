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
"""The check of the library on S.O.K Server (sok.library, on the server).

A check reads the destination folders (check_library), then asks the
services what the series and albums lack (check_online). It runs in the
slot of the background work (jobs.py): never during an analysis or a
rename. The last report is kept in the options table, so it stays after a
restart; a check stopped, or that failed, keeps the one before.

Each check first empties the days of the S.O.K trash older than the delay
of the settings (library_trash_days); so does the server each night.
When library_weekly is on, the server also checks the library on its own,
at night, a week after the last check.

"Fix" moves files: it takes the slot too, and is one operation of the
history. The findings the user leaves as they are, and the series and
albums the user identifies, are kept in library-choices.json of the data
folder (sok.library.choices); an identified one is looked up at once.
"""

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from datetime import time as day_time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from sok.library import check_library, check_online
from sok.library.actions import (
    fix_findings,
    is_ready,
    purge_trash,
    remember_choice,
)
from sok.library.choices import CHOICES_FILE, LibraryChoices
from sok.library.counts import count_library, counts_of, history_mark
from sok.library.flac_check import checker
from sok.library.online import CACHE_FILE, LookupCache, ServiceLookup, check_item
from sok.library.report import UNIDENTIFIED, LibraryReport
from sok.server.db import Database
from sok.server.events import EventBus
from sok.server.history import History
from sok.server.jobs import LIBRARY, Busy, Jobs
from sok.server.search import api_language
from sok.server.settings import COMICS, MEDIA_TYPES, Settings

logger = logging.getLogger(__name__)

# The options table keeps the last report and the day of the last purge.
REPORT_OPTION = "library_report"
PURGED_OPTION = "library_purged_on"
# The last count of the library, for the home page (sok.library.counts).
COUNTS_OPTION = "library_counts"

# The automatic check and the purge run from this hour (local time).
NIGHT_HOUR = 4
WEEK = timedelta(days=7)
TICK = 60

# At most one progress event in this many seconds.
PROGRESS_EVERY = 0.25

# Phases of a running check.
PURGE = "purge"
READ = "read"
FLAC = "flac"
ONLINE = "online"


class LibraryError(Exception):
    """What cannot be done: already_running, scan_running, rename_running,
    no_destination, not_running, unknown_finding, not_unidentified,
    unknown_candidate."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _Stopped(Exception):
    """The user stopped the check."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Library:
    """The checks of the library, their last report and its fixes."""

    def __init__(
        self,
        db: Database,
        settings: Settings,
        events: EventBus,
        jobs: Jobs,
        history: History,
        folder: Optional[Path] = None,
        services: Optional[Callable[[], Any]] = None,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        """
        Args:
            folder: Where the choices and the cache of the answers are kept;
                the folder of the database by default.
            services: Gives the services to ask (ServiceLookup by default).
            now: The local time, for the night runs (the tests change it).
        """
        self._db = db
        self._settings = settings
        self._events = events
        self._jobs = jobs
        self._history = history
        self._folder = Path(folder or db.path.parent)
        self._services = services or self._default_services
        self._now = now
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop = False
        self._running: Optional[Dict[str, Any]] = None
        self._error: Optional[str] = None
        self._published = 0.0

    def _default_services(self) -> ServiceLookup:
        language = self._settings.value("language") or "en"
        return ServiceLookup.from_media_manager(api_language(language))

    def _choices(self) -> LibraryChoices:
        return LibraryChoices(self._folder / CHOICES_FILE)

    def _cache(self) -> LookupCache:
        return LookupCache(self._folder / CACHE_FILE)

    # ------------------------------------------------------------ Folders

    def roots(self) -> Dict[str, List[str]]:
        """The destination folders of each media type."""
        folders = self._settings.folders()
        roots = {media_type: list(folders[media_type]) for media_type in MEDIA_TYPES}
        # The comics are checked with the books.
        roots["books"] += [f for f in folders[COMICS] if f not in roots["books"]]
        return roots

    def _all_roots(self) -> List[str]:
        found: List[str] = []
        for paths in self.roots().values():
            found.extend(p for p in paths if p not in found)
        return found

    # ------------------------------------------------------------- Stored

    def _option(self, key: str) -> Any:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT value FROM options WHERE key = ?", (key,)
            ).fetchone()
        return json.loads(row["value"]) if row else None

    def _set_option(self, key: str, value: Any) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO options (key, value) VALUES (?, ?)",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def _stored(self) -> Optional[Dict[str, Any]]:
        """The last check: date, finished, auto and its report (items kept)."""
        return self._option(REPORT_OPTION)

    def _report(self) -> LibraryReport:
        stored = self._stored()
        if stored is None:
            raise LibraryError("unknown_finding")
        return LibraryReport.from_dict(stored["report"])

    def _save_report(self, report: LibraryReport) -> None:
        stored = self._stored() or {"date": _now(), "finished": _now(), "auto": False}
        stored["report"] = report.to_dict(items=True)
        self._set_option(REPORT_OPTION, stored)

    # ------------------------------------------------------------ Reading

    def status(self) -> Dict[str, Any]:
        """Whether a check runs and how far, the date of the last one and of
        the next automatic one; no findings (the events send this)."""
        stored = self._stored()
        return {
            "running": self._running,
            "error": self._error,
            "last": None
            if stored is None
            else {
                "date": stored["date"],
                "finished": stored["finished"],
                "auto": stored["auto"],
            },
            "next": self.next_check(stored),
            "counts": self._option(COUNTS_OPTION),
        }

    def summary(self) -> Dict[str, Any]:
        """status(), and the last report with its findings: each says whether
        "Fix" takes it as it is (ready) and whether it is left as it is."""
        result = self.status()
        stored = self._stored()
        if stored is None:
            result["report"] = None
            return result
        report = LibraryReport.from_dict(stored["report"])
        choices = self._choices()
        data = report.to_dict()
        for finding, out in zip(report.findings, data["findings"]):
            out["ready"] = is_ready(finding)
            out["left"] = choices.is_left(finding.id)
        result["report"] = data
        return result

    def next_check(self, stored: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """When the weekly check runs next (local time, ISO), or None when it
        is off or there is no destination folder."""
        if not self._settings.value("library_weekly") or not self._all_roots():
            return None
        stored = stored if stored is not None else self._stored()
        if stored is not None:
            day = datetime.fromisoformat(stored["date"]).astimezone().date() + WEEK
        else:
            # Never checked: the first night to come, not right after the
            # setup, when the user wants to sort.
            now = self._now()
            day = now.date() + timedelta(days=int(now.hour >= NIGHT_HOUR))
        when = datetime.combine(day, day_time(NIGHT_HOUR))
        # In the past when overdue: the next tick from NIGHT_HOUR runs it.
        return when.isoformat(timespec="minutes")

    # ------------------------------------------------------------- Events

    def _publish(self) -> None:
        self._events.publish({"type": "library", **self.status()})

    def _publish_soon(self) -> None:
        """Publish from the thread of a check, at most every PROGRESS_EVERY."""
        moment = time.monotonic()
        if moment - self._published < PROGRESS_EVERY:
            return
        self._published = moment
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._publish)

    def _progress(self, **values: Any) -> None:
        if self._stop:
            raise _Stopped()
        assert self._running is not None
        self._running.update(values)
        self._publish_soon()

    # ------------------------------------------------------------ A check

    def start(self, auto: bool = False) -> None:
        """Start a check of the library, in the background.

        Args:
            auto: Started by the server (weekly), not by a click.

        Raises:
            LibraryError: already_running, scan_running, rename_running, or
                no_destination when no destination folder is set.
        """
        try:
            self._jobs.check(LIBRARY)
        except Busy as exc:
            raise LibraryError(exc.code) from exc
        roots = self.roots()
        if not any(roots.values()):
            raise LibraryError("no_destination")
        self._loop = asyncio.get_running_loop()
        self._stop = False
        self._error = None
        self._running = {
            "started": _now(),
            "auto": auto,
            "phase": PURGE,
            "folder": None,
            "folders": 0,
            "media_type": None,
            "done": 0,
            "total": 0,
        }
        self._jobs.start(LIBRARY, self._run(roots, auto))
        self._publish()

    def stop(self) -> None:
        """Stop the running check; the report before it stays.

        Raises:
            LibraryError: not_running.
        """
        if self._running is None:
            raise LibraryError("not_running")
        self._stop = True

    async def _run(self, roots: Dict[str, List[str]], auto: bool) -> None:
        assert self._running is not None
        started = self._running["started"]
        try:
            await asyncio.to_thread(self._purge)
            self._progress(phase=READ)
            folders = 0

            def read(folder: Path) -> None:
                nonlocal folders
                folders += 1
                self._progress(folder=str(folder), folders=folders)

            flac = (
                checker(
                    self._folder,
                    lambda done, total: self._progress(
                        phase=FLAC, folder=None, done=done, total=total
                    ),
                )
                if self._settings.value("find_suspect_flac")
                else None
            )
            report = await asyncio.to_thread(
                check_library, roots, self._settings.values(), read, flac
            )
            self._progress(phase=ONLINE, folder=None)
            await check_online(
                report,
                self._services(),
                self._cache(),
                self._choices(),
                progress=lambda media_type, done, total: self._progress(
                    media_type=media_type, done=done, total=total
                ),
            )
            self._set_option(
                REPORT_OPTION,
                {
                    "date": started,
                    "finished": _now(),
                    "auto": auto,
                    "report": report.to_dict(items=True),
                },
            )
            # The check counted the library too.
            self._set_option(COUNTS_OPTION, counts_of(report, self._mark()))
        except _Stopped:
            logger.info("Library check stopped")
        except Exception as exc:  # noqa: BLE001 - the check must end
            logger.exception("Library check failed", exc_info=exc)
            self._error = "failed"
        finally:
            self._running = None
            self._publish()

    # ------------------------------------------------------------- Counts

    def _mark(self) -> str:
        return history_mark(self._history.operations())

    def counts_due(self) -> bool:
        """Whether to count the library again: never counted, or the history
        changed since (a rename, an undo, a fix)."""
        if not self._all_roots():
            return False
        stored = self._option(COUNTS_OPTION)
        return stored is None or stored.get("mark") != self._mark()

    async def count(self) -> None:
        """Count the library (names and sizes only) and tell the pages."""
        result = await asyncio.to_thread(count_library, self.roots(), self._mark())
        if result is not None:
            self._set_option(COUNTS_OPTION, result)
            self._publish()

    async def count_if_due(self) -> None:
        """Count when due and no check reads the library meanwhile."""
        if self._running is None and self.counts_due():
            await self.count()

    # ------------------------------------------------------------ Trash

    def _purge(self) -> None:
        """Empty the days of the trash older than the delay of the settings."""
        days = int(self._settings.value("library_trash_days"))
        result = purge_trash(self._all_roots(), days, self._history, self._now().date())
        self._set_option(PURGED_OPTION, self._now().date().isoformat())
        if result.days:
            logger.info(
                "Trash emptied: %d files, %d bytes (%s)",
                result.files,
                result.size,
                ", ".join(result.days),
            )

    # ------------------------------------------------------------ Night

    async def run(self) -> None:
        """Purge the trash each night, and check the library each week when
        library_weekly is on (the task of the server)."""
        # The count of the home page, at start: the last one shows meanwhile.
        try:
            await self.count_if_due()
        except Exception as exc:  # noqa: BLE001 - the task must go on
            logger.exception("Counting the library failed", exc_info=exc)
        while True:
            # First wait: the server starts free for the user.
            await asyncio.sleep(TICK)
            try:
                await self.count_if_due()
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - the task must go on
                logger.exception("Night work of the library failed", exc_info=exc)

    async def tick(self) -> None:
        """Do the night work that is due, if the slot is free."""
        now = self._now()
        if now.hour < NIGHT_HOUR or self._jobs.running() or not self._all_roots():
            return
        when = self.next_check()
        if when is not None and datetime.fromisoformat(when) <= now:
            # The check purges first.
            self.start(auto=True)
            return
        if self._option(PURGED_OPTION) != now.date().isoformat():
            # In the slot: a rename must not fill the trash meanwhile.
            await self._jobs.run(LIBRARY, asyncio.to_thread(self._purge))

    # --------------------------------------------------------- Changes

    async def fix(
        self, ids: List[str], keep: Optional[Dict[str, int]] = None
    ) -> Dict[str, Any]:
        """Fix findings of the last report, as one operation of the history.

        The findings left as they are, and those "Fix" does not know what to
        do with, are left (with why); the fixed ones leave the report.

        Raises:
            LibraryError: already_running, scan_running, rename_running.
        """
        try:
            self._jobs.check(LIBRARY)
        except Busy as exc:
            raise LibraryError(exc.code) from exc
        report = self._report()
        choices = self._choices()
        wanted = [
            finding
            for finding in report.findings
            if finding.id in ids and not choices.is_left(finding.id)
        ]
        roots = self._all_roots()
        today = self._now().date()

        result = await self._jobs.run(
            LIBRARY,
            asyncio.to_thread(fix_findings, wanted, roots, keep, self._history, today),
        )
        fixed = set(result.fixed)
        report.findings = [f for f in report.findings if f.id not in fixed]
        self._save_report(report)
        self._publish()
        unknown = [i for i in ids if i not in {f.id for f in wanted}]
        return {
            "fixed": result.fixed,
            "left": {**{i: "unknown" for i in unknown}, **result.left},
            "operation": result.operation_id,
        }

    def leave(self, finding_id: str, left: bool = True) -> None:
        """Leave a finding as it is (or show it again): the next checks keep
        it out.

        Raises:
            LibraryError: unknown_finding (to leave one; showing one again
                works even when the last report no longer has it).
        """
        choices = self._choices()
        if left:
            finding = self._report().finding(finding_id)
            if finding is None:
                raise LibraryError("unknown_finding")
            choices.leave(finding_id, finding.title)
        else:
            choices.show_again(finding_id)
        choices.save()

    async def choose(self, finding_id: str, candidate: Optional[int]) -> str:
        """Keep which series or album an unidentified finding is, then look
        it up at once.

        Args:
            candidate: Its index in details["candidates"], or None for "none
                of these".

        Returns:
            ONLINE_DONE, or why the lookup did not happen (no_key, quota,
            offline, error): the choice is kept all the same.

        Raises:
            LibraryError: unknown_finding, not_unidentified,
                unknown_candidate.
        """
        report = self._report()
        finding = report.finding(finding_id)
        if finding is None:
            raise LibraryError("unknown_finding")
        if finding.kind != UNIDENTIFIED:
            raise LibraryError("not_unidentified")
        candidates = finding.details.get("candidates") or []
        if candidate is not None and not 0 <= candidate < len(candidates):
            raise LibraryError("unknown_candidate")
        choices = self._choices()
        remember_choice(
            finding, None if candidate is None else candidates[candidate], choices
        )
        state = await check_item(
            report, finding_id, self._services(), self._cache(), choices
        )
        self._save_report(report)
        self._publish()
        return state


__all__ = ["Library", "LibraryError"]
