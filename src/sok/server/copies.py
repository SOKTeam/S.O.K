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
"""A Ready movie, episode or track the library already has (sok.library.copies).

Each video row keeps, in rows.copies, what it was compared for (its
destination and the targets of its files) and a Verdict per file (None for
a file the library lacks). rows.replace_old is the user's answer: 1 Replace,
0 keep the old copy, NULL none yet. Without an answer, the setting
auto_replace replaces a better version that is sure (no copy unsure).

rows.copies_pending is 1 while a rename takes no file of the row: a better
or unsure copy without Replace, every file already there as good. The row
is then "to pick" in the counts and never sorted, by hand or automatically.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sok.library import copies as rules
from sok.library.better_version import Verdict, trash_path

# What each verdict counts as in a season pack.
NEW = "new"


def stored(row: Any) -> Optional[Dict[str, Any]]:
    """{"for", "verdicts"} of a row, or None when not compared."""
    return json.loads(row["copies"]) if row["copies"] else None


def verdicts(row: Any) -> Optional[List[Optional[Verdict]]]:
    """The Verdict of each file of a row, or None when not compared."""
    found = stored(row)
    if found is None:
        return None
    return [rules.verdict_from_dict(v) for v in found["verdicts"]]


def replaces(row: Any, auto_replace: bool) -> bool:
    """Whether a rename of the row replaces the copies of the library: the
    user's answer, else auto_replace for a sure better version."""
    if row["replace_old"] is not None:
        return bool(row["replace_old"])
    return auto_replace and rules.sure(verdicts(row))


def files_to_sort(row: Any, auto_replace: bool) -> List[Path]:
    """The files of a row a rename takes now (rules.files_to_sort)."""
    files = [Path(f) for f in json.loads(row["files"])]
    return rules.files_to_sort(files, verdicts(row), replaces(row, auto_replace))


def pending(row: Any, auto_replace: bool) -> bool:
    """Whether the row waits: a rename would take none of its files."""
    return verdicts(row) is not None and not files_to_sort(row, auto_replace)


def replacing(row: Any, files: List[Path], auto_replace: bool) -> Dict[str, str]:
    """Source file -> the copy it replaces, for the files a rename takes."""
    if not replaces(row, auto_replace):
        return {}
    every = [Path(f) for f in json.loads(row["files"])]
    return rules.replacing(every, verdicts(row), files)


def describe(
    row: Any, auto_replace: bool, destination: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """What the interface shows of the copies of a row, None when the
    library has none of its files.

    {"state": better, unsure, left or partial; "replace": what a rename
    does; "answer": the user's (True, False or None); "files": a verdict
    (verdict_to_dict, with "trash": where Replace sends the old copy
    today) or None per file; "pack": counts of better, unsure, not_better
    and new files}.
    """
    found = verdicts(row)
    files = [Path(f) for f in json.loads(row["files"])]
    now = rules.state(files, found)
    if not now or found is None:
        return None
    pack: Dict[str, int] = {}
    for verdict in found:
        kind = verdict.verdict if verdict is not None else NEW
        pack[kind] = pack.get(kind, 0) + 1
    answer = row["replace_old"]
    return {
        "state": now,
        "replace": replaces(row, auto_replace),
        "answer": None if answer is None else bool(answer),
        "files": [_with_trash(v, destination) for v in found],
        "pack": pack,
    }


def _with_trash(
    verdict: Optional[Verdict], destination: Optional[str]
) -> Optional[Dict[str, Any]]:
    data = rules.verdict_to_dict(verdict)
    if data is not None:
        roots = [Path(destination)] if destination else []
        data["trash"] = str(trash_path(Path(data["old_path"]), roots))
    return data


def checked_for(destination: str, targets: List[str]) -> List[Any]:
    """What a row is compared for: its destination and its targets."""
    return [destination, targets]


def compare(
    pairs: List[Tuple[Path, Path]], history: Any, can_read: bool, flac: Any = None
) -> List[Optional[Verdict]]:
    """The verdicts of the pairs: from the names and the History, then from
    the files (mkvmerge) when a name does not tell the resolution. With
    flac (the fake FLAC verdicts), a lossless track follows rules.flac_rule."""
    found = rules.compare_pairs(pairs, history, False, flac)
    if can_read and rules.needs_file(found):
        found = rules.compare_pairs(pairs, history, True, flac)
    return found
