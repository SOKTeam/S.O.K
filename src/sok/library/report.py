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
"""What a check of the library found: counts, findings, folders it could not read.

Everything here is plain data that turns into JSON (`to_dict`), so S.O.K
Server can keep a report and send it to the browser as it is.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# The media types of the library, in the order of the screens. The names are
# the folder roles of S.O.K Server.
MOVIES = "movies"
TV = "tv"
MUSIC = "music"
BOOKS = "books"
GAMES = "games"
MEDIA_TYPES = (MOVIES, TV, MUSIC, BOOKS, GAMES)

# What a finding is about.
DUPLICATE = "duplicate"
"""Several files are the same item: the user picks the one to keep."""
FORMATS = "formats"
"""The same book in several formats (EPUB and PDF): shown, no choice asked."""
NAME_FORMAT = "name_format"
"""A file name that does not follow the name format of the settings."""
WRONG_SEASON_FOLDER = "wrong_season_folder"
"""An episode in the folder of another season."""
EMPTY_FOLDER = "empty_folder"
"""A folder with nothing in it (or only .DS_Store, Thumbs.db, desktop.ini)."""
NO_MEDIA_FOLDER = "no_media_folder"
"""A folder with a poster, a .nfo or subtitles, but no media file."""

FINDING_KINDS = (
    DUPLICATE,
    FORMATS,
    NAME_FORMAT,
    WRONG_SEASON_FOLDER,
    EMPTY_FOLDER,
    NO_MEDIA_FOLDER,
)


@dataclass
class FileInfo:
    """A file as the check saw it: enough to notice that it changed since.

    Attributes:
        path: The file.
        size: Its size in bytes.
        mtime: The time it was last changed (seconds).
    """

    path: str
    size: int
    mtime: float

    def to_dict(self) -> Dict[str, Any]:
        return {"path": self.path, "size": self.size, "mtime": self.mtime}


@dataclass
class Finding:
    """One thing of the library to look at.

    Attributes:
        kind: DUPLICATE, FORMATS, NAME_FORMAT, WRONG_SEASON_FOLDER,
            EMPTY_FOLDER or NO_MEDIA_FOLDER.
        media_type: MOVIES, TV, MUSIC, BOOKS or GAMES.
        title: What it is about, for the screens: "Heat (1995)",
            "Severance S01E02", a folder name.
        files: The files concerned, as they were during the check. A folder
            finding lists the files inside the folder.
        folder: The folder of a folder finding, else None.
        target: Where the check proposes to put the file (the season folder
            of an episode), or None.
        details: What else the screens show, such as the format the name
            should follow, or `same_data` when duplicates are hard links of
            one file (removing one frees no space).
    """

    kind: str
    media_type: str
    title: str
    files: List[FileInfo] = field(default_factory=list)
    folder: Optional[str] = None
    target: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        """The same id for the same finding in the next check."""
        parts = [self.kind, self.folder or ""] + sorted(f.path for f in self.files)
        return hashlib.sha1("\0".join(parts).encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "media_type": self.media_type,
            "title": self.title,
            "files": [f.to_dict() for f in self.files],
            "folder": self.folder,
            "target": self.target,
            "details": self.details,
        }


@dataclass
class Counts:
    """What the library holds, for the "Your library" block of the home page.

    Attributes:
        movies: Movie files.
        series: Series folders that hold episodes.
        episodes: Episode files.
        tracks: Audio files.
        books: Book files, comics included.
        comics: Comics and manga files (CBZ, CBR, CB7).
        games: Games (the .cue and .bin of one game count once).
    """

    movies: int = 0
    series: int = 0
    episodes: int = 0
    tracks: int = 0
    books: int = 0
    comics: int = 0
    games: int = 0

    def to_dict(self) -> Dict[str, int]:
        return dict(self.__dict__)


@dataclass
class RootStatus:
    """A destination folder and whether the check could read it.

    Attributes:
        path: The folder.
        media_types: The media types it is a destination of.
        available: False when the folder is gone (a disk unplugged): its
            media are then neither counted nor missing.
        unreadable: Folders inside it that could not be read (rights).
    """

    path: str
    media_types: List[str]
    available: bool = True
    unreadable: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "media_types": list(self.media_types),
            "available": self.available,
            "unreadable": list(self.unreadable),
        }


@dataclass
class LibraryReport:
    """The result of check_library().

    Attributes:
        roots: Each destination folder checked.
        counts: What the library holds (available folders only).
        findings: What to look at, by media type then kind.
    """

    roots: List[RootStatus] = field(default_factory=list)
    counts: Counts = field(default_factory=Counts)
    findings: List[Finding] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """True when every destination folder could be read."""
        return all(root.available and not root.unreadable for root in self.roots)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "roots": [root.to_dict() for root in self.roots],
            "counts": self.counts.to_dict(),
            "findings": [finding.to_dict() for finding in self.findings],
            "complete": self.complete,
        }
