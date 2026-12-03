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
"""What the library holds, for the "Your library" block of the home pages.

Counting reads the destination folders like a check, names and sizes only,
without asking any service. The app and the server count at start, then
again each time the history changed (a rename, an undo, a fix): history_mark()
says when. The last count is shown at once; a check of the library brings
its own counts too (counts_of()).
"""

import os
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Union

from sok.library.checks import check_library
from sok.library.report import MEDIA_TYPES, LibraryReport


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def history_mark(operations: List[Any]) -> str:
    """A mark of the history that changes with each rename, undo or fix: the
    counts are taken again when it is no longer the one they were taken at."""
    undone = sum(
        bool(move.undone) or bool(getattr(move, "purged", None))
        for operation in operations
        for move in operation.moves
    )
    folders = sum(
        bool(getattr(operation, "folders_back", False)) for operation in operations
    )
    newest = operations[0].id if operations else ""
    return f"{len(operations)}:{newest}:{undone}:{folders}"


def counts_of(report: LibraryReport, mark: str = "") -> Dict[str, Any]:
    """The counts of a report: what each media type holds, the media types
    whose destination folder is not there (a disk unplugged: "unavailable",
    never zero) and those folders (gone), the date and the mark of the
    history."""
    unavailable: List[str] = []
    gone: List[str] = []
    for root in report.roots:
        if not root.available:
            gone.append(root.path)
            unavailable.extend(t for t in root.media_types if t not in unavailable)
    return {
        "counts": report.counts.to_dict(),
        "unavailable": [t for t in MEDIA_TYPES if t in unavailable],
        "gone": gone,
        "date": _now(),
        "mark": mark,
    }


def count_library(
    roots: Mapping[str, Iterable[Union[str, os.PathLike]]],
    mark: str = "",
) -> Optional[Dict[str, Any]]:
    """Count what the destination folders hold (see counts_of()), or None
    when there is no destination folder."""
    if not any(roots.get(t) for t in MEDIA_TYPES):
        return None
    return counts_of(check_library(roots, {}), mark)


__all__ = ["count_library", "counts_of", "history_mark"]
