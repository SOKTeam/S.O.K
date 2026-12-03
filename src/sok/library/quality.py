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
"""Which copy of a duplicate is the best, from what its name says.

A duplicate keeps its best copy by default, so that the user only confirms.
The quality is read from the name only (the check opens no file):
definition first, then HDR and codec, then source; for music, a lossless
format before a lossy one. When the names say nothing, or two copies tie,
best_copy() returns None and the user picks.
"""

import re
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

# The higher, the better.
DEFINITIONS = (
    (re.compile(r"(?<![a-z0-9])(?:2160p|4k|uhd)(?![a-z0-9])", re.I), 5),
    (re.compile(r"(?<![a-z0-9])1080[pi](?![a-z0-9])", re.I), 4),
    (re.compile(r"(?<![a-z0-9])720p(?![a-z0-9])", re.I), 3),
    (re.compile(r"(?<![a-z0-9])576p(?![a-z0-9])", re.I), 2),
    (re.compile(r"(?<![a-z0-9])480p(?![a-z0-9])", re.I), 1),
)
HDR = re.compile(
    r"(?<![a-z0-9])(?:hdr10\+?|hdr|dv|dolby[\s._\-]?vision)(?![a-z0-9])", re.I
)
CODECS = (
    (re.compile(r"(?<![a-z0-9])av1(?![a-z0-9])", re.I), 3),
    (re.compile(r"(?<![a-z0-9])(?:x265|h\.?265|hevc)(?![a-z0-9])", re.I), 2),
    (re.compile(r"(?<![a-z0-9])(?:x264|h\.?264|avc)(?![a-z0-9])", re.I), 1),
)
SOURCES = (
    (re.compile(r"(?<![a-z0-9])remux(?![a-z0-9])", re.I), 6),
    (re.compile(r"(?<![a-z0-9])(?:blu-?ray|bdrip|brrip)(?![a-z0-9])", re.I), 5),
    (re.compile(r"(?<![a-z0-9])web-?dl(?![a-z0-9])", re.I), 4),
    (re.compile(r"(?<![a-z0-9])(?:web-?rip|web)(?![a-z0-9])", re.I), 3),
    (re.compile(r"(?<![a-z0-9])hdtv(?![a-z0-9])", re.I), 2),
    (re.compile(r"(?<![a-z0-9])(?:dvdrip|dvd)(?![a-z0-9])", re.I), 1),
)
LOSSLESS = {".flac", ".alac", ".wav", ".aiff", ".aif", ".ape", ".wv", ".dsf"}
LOSSY = {".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma"}


def _first(patterns, name: str) -> int:
    return next((rank for pattern, rank in patterns if pattern.search(name)), 0)


def quality(path: str) -> Optional[Tuple[int, ...]]:
    """What the name of a file says of its quality, or None if nothing."""
    name = Path(path).name
    extension = Path(path).suffix.lower()
    if extension in LOSSLESS:
        return (2,)
    if extension in LOSSY:
        return (1,)
    rank = (
        _first(DEFINITIONS, name),
        1 if HDR.search(name) else 0,
        _first(CODECS, name),
        _first(SOURCES, name),
    )
    return rank if any(rank) else None


def best_copy(items: Sequence[Sequence[str]]) -> Optional[int]:
    """The index of the best of the copies (each a list of files), or None
    when a copy says nothing of its quality, or the best ones tie.
    """
    ranks: List[Tuple[int, ...]] = []
    for files in items:
        rank = quality(files[0]) if files else None
        if rank is None:
            return None
        ranks.append(rank)
    best = max(ranks)
    if ranks.count(best) > 1:
        return None
    return ranks.index(best)
