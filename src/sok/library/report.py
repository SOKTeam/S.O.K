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
from typing import Any, Dict, List, Optional, Set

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
MISSING_EPISODES = "missing_episodes"
"""Aired episodes of a series that the library lacks (TMDB)."""
MISSING_TRACKS = "missing_tracks"
"""Tracks of an album that the library lacks (Deezer, MusicBrainz)."""
MISSING_VOLUMES = "missing_volumes"
"""Volumes of a numbered series of books between those of the library."""
SUSPECT_FLAC = "suspect_flac"
"""Lossless tracks of an album likely made from a lossy file (trueflac): one
finding per album folder, for info. Never "fake": an old recording or a
filtered master can look the same."""
UNIDENTIFIED = "unidentified"
"""A series or album the online check is not sure of: the user picks it."""
NOT_COMPARED = "not_compared"
"""Seasons numbered in a way no service numbers them: not compared."""

# Why a series or album is UNIDENTIFIED (details.reason).
UNIDENTIFIED_SEVERAL = "several"
"""Several series of that title (and year)."""
UNIDENTIFIED_UNKNOWN = "unknown"
"""The service knows no series or album of that title."""
UNIDENTIFIED_EDITIONS = "editions"
"""The editions of the album have different tracks."""
UNIDENTIFIED_OTHER_TRACKS = "other_tracks"
"""The folder holds a track the album lacks: maybe another edition."""

FINDING_KINDS = (
    DUPLICATE,
    FORMATS,
    NAME_FORMAT,
    WRONG_SEASON_FOLDER,
    EMPTY_FOLDER,
    NO_MEDIA_FOLDER,
    MISSING_EPISODES,
    MISSING_TRACKS,
    MISSING_VOLUMES,
    SUSPECT_FLAC,
    UNIDENTIFIED,
    NOT_COMPARED,
)

# What became of the online part of the check, for each media type it asks
# about (TV and MUSIC).
ONLINE_DONE = "done"
"""Every series or album was looked up."""
ONLINE_QUOTA = "quota"
"""The service refused more requests: the rest waits for the next check."""
ONLINE_OFFLINE = "offline"
"""The service could not be reached."""
ONLINE_NO_KEY = "no_key"
"""The service has no key, or a wrong one: nothing was looked up."""
ONLINE_ERROR = "error"
"""The service answered something else than expected."""
ONLINE_STOPPED = (ONLINE_QUOTA, ONLINE_OFFLINE, ONLINE_ERROR)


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

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FileInfo":
        return cls(data["path"], data["size"], data["mtime"])


@dataclass
class Finding:
    """One thing of the library to look at.

    Attributes:
        kind: One of FINDING_KINDS.
        media_type: MOVIES, TV, MUSIC, BOOKS or GAMES.
        title: What it is about, for the screens: "Heat (1995)",
            "Severance S01E02", a folder name.
        files: The files concerned, as they were during the check. A folder
            finding lists the files inside the folder.
        folder: The folder of a folder finding, else None.
        target: Where the check proposes to put the file (the season folder
            of an episode), or None.
        details: What else the screens show, such as the format the name
            should follow, `same_data` when duplicates are hard links of
            one file (removing one frees no space), or what is `missing`.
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
        if not self.files:
            # A missing item: several series of one folder are told apart.
            parts.append(self.title)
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

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Finding":
        return cls(
            kind=data["kind"],
            media_type=data["media_type"],
            title=data["title"],
            files=[FileInfo.from_dict(f) for f in data.get("files", [])],
            folder=data.get("folder"),
            target=data.get("target"),
            details=dict(data.get("details") or {}),
        )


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

    @classmethod
    def from_dict(cls, data: Dict[str, int]) -> "Counts":
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in data.items() if k in known})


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

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RootStatus":
        return cls(
            data["path"],
            list(data.get("media_types", [])),
            data.get("available", True),
            list(data.get("unreadable", [])),
        )


@dataclass
class SeriesItem:
    """A series of the library, as the online check looks it up.

    Attributes:
        name: Its folder name ("Severance (2022)"), or its title when its
            episodes lie right in the destination folder.
        title: The name without its year and ids, to search.
        year: The year of the name, if any.
        tmdb_id: The TMDB id written in the name ("{tmdb-95396}"), if any.
        folder: Its folder, or None.
        episodes: The episode numbers of each season the library holds.
    """

    name: str
    title: str
    year: Optional[int] = None
    tmdb_id: Optional[str] = None
    folder: Optional[str] = None
    episodes: Dict[int, Set[int]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "year": self.year,
            "tmdb_id": self.tmdb_id,
            "folder": self.folder,
            "episodes": {str(s): sorted(e) for s, e in self.episodes.items()},
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SeriesItem":
        return cls(
            name=data["name"],
            title=data["title"],
            year=data.get("year"),
            tmdb_id=data.get("tmdb_id"),
            folder=data.get("folder"),
            episodes={int(s): set(e) for s, e in (data.get("episodes") or {}).items()},
        )


@dataclass
class AlbumItem:
    """An album folder of the library, as the online check looks it up.

    Attributes:
        artist: The artist, from the folder names.
        album: The album, without its year.
        folder: The album folder.
        titles: The titles of its tracks.
    """

    artist: str
    album: str
    folder: str
    titles: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artist": self.artist,
            "album": self.album,
            "folder": self.folder,
            "titles": list(self.titles),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AlbumItem":
        return cls(
            data["artist"], data["album"], data["folder"], list(data.get("titles", []))
        )


@dataclass
class LibraryReport:
    """The result of check_library() and check_online().

    Attributes:
        roots: Each destination folder checked.
        counts: What the library holds (available folders only).
        findings: What to look at, by media type then kind.
        online: What became of the online part, by media type (ONLINE_DONE,
            ONLINE_QUOTA…). Empty until check_online() runs.
        series: The series to look up online (not sent to the screens).
        albums: The albums to look up online (not sent to the screens).
    """

    roots: List[RootStatus] = field(default_factory=list)
    counts: Counts = field(default_factory=Counts)
    findings: List[Finding] = field(default_factory=list)
    online: Dict[str, str] = field(default_factory=dict)
    series: List[SeriesItem] = field(default_factory=list, repr=False)
    albums: List[AlbumItem] = field(default_factory=list, repr=False)

    @property
    def complete(self) -> bool:
        """True when every destination folder could be read, and no service
        stopped the online part before its end.
        """
        return all(
            root.available and not root.unreadable for root in self.roots
        ) and not any(state in ONLINE_STOPPED for state in self.online.values())

    def sort(self) -> None:
        """Order the findings by media type, kind, then title."""
        self.findings.sort(
            key=lambda f: (
                MEDIA_TYPES.index(f.media_type),
                FINDING_KINDS.index(f.kind),
                f.title.casefold(),
            )
        )

    def to_dict(self, items: bool = False) -> Dict[str, Any]:
        """The report for the screens; with `items`, also the series and
        albums, to save it and look one of them up again later."""
        data = {
            "roots": [root.to_dict() for root in self.roots],
            "counts": self.counts.to_dict(),
            "findings": [finding.to_dict() for finding in self.findings],
            "online": dict(self.online),
            "complete": self.complete,
        }
        if items:
            data["series"] = [item.to_dict() for item in self.series]
            data["albums"] = [item.to_dict() for item in self.albums]
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LibraryReport":
        """A report saved with to_dict(items=True)."""
        return cls(
            roots=[RootStatus.from_dict(r) for r in data.get("roots", [])],
            counts=Counts.from_dict(data.get("counts") or {}),
            findings=[Finding.from_dict(f) for f in data.get("findings", [])],
            online=dict(data.get("online") or {}),
            series=[SeriesItem.from_dict(i) for i in data.get("series", [])],
            albums=[AlbumItem.from_dict(i) for i in data.get("albums", [])],
        )

    def finding(self, finding_id: str) -> Optional[Finding]:
        """The finding of this id, or None."""
        return next((f for f in self.findings if f.id == finding_id), None)
