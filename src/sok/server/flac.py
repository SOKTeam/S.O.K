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
"""The fake FLAC check of the new tracks, in the background.

Once the copies of the rows are compared (after an analysis, a search, a
choice, a change of the settings), FlacReader reads the sound of the
lossless tracks of the Ready music rows that were not read yet, with
sok.library.flac_check (a second and a half a track, 4 at once). Then it
compares the copies of those rows again: a FLAC that would replace an MP3
waited as "checking" and is now better, or suspect (never replaced on its
own), and the rows say which tracks are suspect.

It runs beside the jobs of the server (analysis, renames): it never holds
their slot. The events "flac" say when it starts and ends; the interface
reads the rows again at the end.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, List, Optional, Set, Tuple

from sok.server.db import Database
from sok.server.events import EventBus
from sok.core.batch import STATUS_READY
from sok.server.search import Searcher

logger = logging.getLogger(__name__)


class FlacReader:
    """Read the sound of the new lossless tracks, one round at a time."""

    def __init__(self, db: Database, searcher: Searcher, events: EventBus) -> None:
        self._db = db
        self._searcher = searcher
        self._events = events
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._task: Optional[asyncio.Task] = None
        self._again = False
        self._stopping = False
        self.progress: Optional[Tuple[int, int]] = None

    def attach(self) -> None:
        """Listen to the comparisons of the searcher (from the event loop)."""
        self._loop = asyncio.get_running_loop()
        self._searcher.on_copies = self.start

    def start(self) -> None:
        """Read what is new, soon; from any thread."""
        if self._loop is None or self._stopping:
            return
        self._loop.call_soon_threadsafe(self._start)

    def _start(self) -> None:
        if self._task is not None and not self._task.done():
            self._again = True
            return
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        """Stop the reading at once (the server stops)."""
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def wait(self) -> None:
        """Wait for the reading, if any (for the tests)."""
        while self._task is not None and not self._task.done():
            await asyncio.shield(self._task)

    def _wanted(self, checks: Any) -> Tuple[List[int], List[Path]]:
        """The Ready music rows with tracks not read, and those tracks."""
        from sok.library.flac_check import is_checked

        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT id, files FROM rows WHERE media_type = 'music' AND status = ?",
                (STATUS_READY,),
            ).fetchall()
        ids: List[int] = []
        paths: List[Path] = []
        seen: Set[Path] = set()
        for row in rows:
            todo = [
                Path(f)
                for f in json.loads(row["files"])
                if is_checked(Path(f)) and checks.get(Path(f)) is None
            ]
            if todo:
                ids.append(row["id"])
                for path in todo:
                    if path not in seen:
                        seen.add(path)
                        paths.append(path)
        return ids, paths

    async def _run(self) -> None:
        from sok.library.flac_check import check_files

        while True:
            self._again = False
            checks = self._searcher.flac_checks()
            if checks is None:
                return
            ids, paths = await asyncio.to_thread(self._wanted, checks)
            if paths:
                self._publish(0, len(paths))
                try:
                    await asyncio.to_thread(
                        check_files,
                        paths,
                        checks,
                        lambda: self._stopping,
                        self._publish_threadsafe,
                    )
                except Exception as exc:  # noqa: BLE001 - the server goes on
                    logger.exception("Fake FLAC check failed", exc_info=exc)
                finally:
                    await asyncio.to_thread(checks.save)
                    self.progress = None
                if self._stopping:
                    return
                # The library changed nothing: only these rows, released for
                # the automatic sorting if they no longer wait.
                await asyncio.to_thread(self._compare, ids)
                self._events.publish({"type": "flac", "running": False})
            if not self._again:
                return

    def _compare(self, ids: List[int]) -> None:
        # Comparing calls on_copies: what it finds is read in the next round.
        self._searcher.refresh_copies(ids, release=True)

    def _publish_threadsafe(self, done: int, total: int) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._publish, done, total)

    def _publish(self, done: int, total: int) -> None:
        self.progress = (done, total)
        self._events.publish(
            {"type": "flac", "running": True, "done": done, "total": total}
        )
