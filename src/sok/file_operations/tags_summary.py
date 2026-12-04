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
"""The tags of an album as the scene shows them, for the desktop and the web.

One row per field: what the tracks have and what a sort writes, each a Cell
the interface puts into words. A field kept repeats its value (shown faint);
a field written is marked changed. See album_tags.py (preview_tags).
"""

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Sequence

from sok.file_operations.album_tags import TrackPreview
from sok.file_operations.music_tags import join_number, split_number

# The MusicBrainz ids, shown as one row.
MUSICBRAINZ = (
    "musicbrainz_albumid",
    "musicbrainz_albumartistid",
    "musicbrainz_artistid",
    "musicbrainz_releasegroupid",
    "musicbrainz_trackid",
)

# The text fields of the table, in order; then "cover" and "musicbrainz".
FIELDS = (
    "artist",
    "albumartist",
    "album",
    "title",
    "tracknumber",
    "discnumber",
    "date",
    "genre",
)


@dataclass(frozen=True)
class Cell:
    """One value of the table.

    kind:
        none: "—" (no track has it; for the cover, "none").
        value: one value for every track (value).
        count: k tracks of n have it.
        numbers: track or disc numbers, from low to high (equal for one);
            no_total when a track has no total.
        all: every track has a cover.
        fixed: n titles corrected.
        album_cover: the cover of the album is embedded.
        ids: the MusicBrainz identifiers are written.
    """

    kind: str
    value: str = ""
    k: int = 0
    n: int = 0
    low: str = ""
    high: str = ""
    no_total: bool = False


@dataclass(frozen=True)
class TagRow:
    field: str
    was: Cell
    written: Cell
    changed: bool


def _summary(values: Sequence[str]) -> Cell:
    filled = [v for v in values if v]
    if not filled:
        return Cell("none")
    if len(filled) == len(values) and len(set(filled)) == 1:
        return Cell("value", filled[0])
    return Cell("count", k=len(filled), n=len(values))


def _numbers(values: Sequence[str]) -> Cell:
    numbers = [split_number(v) for v in values]
    have = [n for n in numbers if n[0]]
    if not have:
        return Cell("none")
    if len(have) < len(values):
        return Cell("count", k=len(have), n=len(values))
    low = min(have, key=lambda n: int(n[0]))
    high = max(have, key=lambda n: int(n[0]))
    return Cell(
        "numbers",
        low=join_number(*low),
        high=join_number(*high),
        no_total=any(not total for _, total in have),
    )


def tag_summary(previews: Sequence[TrackPreview]) -> List[TagRow]:
    """The rows of the table for the tracks of an album."""
    n = len(previews)
    if not n:
        return []

    def current(key: str) -> List[str]:
        return [(p.current.values.get(key, "") if p.current else "") for p in previews]

    def after(key: str) -> List[str]:
        return [p.changes.get(key, cur) for p, cur in zip(previews, current(key))]

    rows: List[TagRow] = []
    for key in FIELDS:
        show = _numbers if key in ("tracknumber", "discnumber") else _summary
        changed = [p for p in previews if key in p.changes]
        was = show(current(key))
        if not changed:
            rows.append(TagRow(key, was, was, False))
            continue
        written = show(after(key))
        # Titles that change, each its own: how many were corrected.
        fixed = [p for p in changed if p.current and p.current.values.get(key)]
        if key == "title" and fixed and len(set(after(key))) > 1:
            written = Cell("fixed", n=len(fixed))
        rows.append(TagRow(key, was, written, True))

    covers = sum(1 for p in previews if p.current and p.current.cover)
    if not covers:
        had = Cell("none")
    elif covers == n:
        had = Cell("all")
    else:
        had = Cell("count", k=covers, n=n)
    added = any(p.cover for p in previews)
    rows.append(TagRow("cover", had, Cell("album_cover") if added else had, added))

    with_ids = sum(
        1 for p in previews if p.current and p.current.values.get("musicbrainz_albumid")
    )
    ids_had = Cell("count", k=with_ids, n=n) if with_ids else Cell("none")
    ids = any(key in p.changes for p in previews for key in MUSICBRAINZ)
    rows.append(TagRow("musicbrainz", ids_had, Cell("ids") if ids else ids_had, ids))
    return rows


def completed(previews: Sequence[TrackPreview]) -> int:
    """The tracks a sort would write into."""
    return sum(1 for p in previews if p.changes or p.cover)


def describe(previews: Sequence[TrackPreview]) -> Dict[str, Any]:
    """The table as JSON, for the web: {"rows", "completed", "total"}."""
    return {
        "rows": [asdict(row) for row in tag_summary(previews)],
        "completed": completed(previews),
        "total": len(previews),
    }
