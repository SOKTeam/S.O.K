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
"""
Library workers: the check of the library, and its changes, off the GUI
thread (sok.library.store).
"""

import time
from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import Signal

from sok.library.store import LibraryStore, Stopped, StoreError
from sok.ui.workers.base import BaseWorker

# At most one progress signal in this many seconds.
PROGRESS_EVERY = 0.1


class LibraryCheckWorker(BaseWorker):
    """Check the library and keep its report.

    Signals:
        progress (dict): Where the check is: phase, folder, folders,
            media_type, done, total.
        finished (str): "done", "stopped", or a StoreError code
            (no_destination).
    """

    progress = Signal(dict)
    finished = Signal(str)

    def __init__(self, store: LibraryStore, auto: bool = False, config=None):
        super().__init__(config)
        self._store = store
        self._auto = auto
        self._stop = False
        self._state: Dict[str, Any] = {}
        self._sent = 0.0

    def stop(self) -> None:
        """Stop at the next step; the report before stays."""
        self._stop = True

    cancel = stop

    def _progress(self, **values: Any) -> None:
        if self._stop:
            raise Stopped()
        phase_changed = values.get("phase") != self._state.get("phase")
        self._state.update(values)
        moment = time.monotonic()
        if phase_changed or moment - self._sent >= PROGRESS_EVERY:
            self._sent = moment
            self.progress.emit(dict(self._state))

    def execute(self) -> None:
        assert self._loop is not None
        try:
            self._loop.run_until_complete(
                self._store.check(self._progress, auto=self._auto)
            )
        except Stopped:
            self.finished.emit("stopped")
            return
        except StoreError as exc:
            self.finished.emit(exc.code)
            return
        self.finished.emit("done")


class LibraryTaskWorker(BaseWorker):
    """Run one change of the library (fix, choose) off the GUI thread.

    Signals:
        finished (object): What the task returned, or a StoreError.
    """

    finished = Signal(object)

    def __init__(self, task: Callable[[], Any], config=None):
        """
        Args:
            task: A function; when it returns a coroutine, the worker's loop
                runs it.
        """
        super().__init__(config)
        self._task = task

    def execute(self) -> None:
        assert self._loop is not None
        result: Optional[Any]
        try:
            result = self._task()
            if hasattr(result, "__await__"):
                result = self._loop.run_until_complete(result)
        except StoreError as exc:
            result = exc
        self.finished.emit(result)
