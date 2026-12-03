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
"""The inventory of the destination folders: what files are where.

It only lists names, sizes and dates (os.scandir and stat): it never opens
a file and never writes anything. Links to other places are not followed,
and the hidden folders (the S.O.K trash folder among them) are left out.
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import COMIC_EXTENSIONS
from sok.file_operations.detection import (
    EPISODE_PATTERN,
    SAMPLE_PATTERN,
    SEASON_FOLDER_PATTERN,
)
from sok.file_operations.game_operations import GameFileOperations
from sok.file_operations.music_operations import MusicFileOperations
from sok.file_operations.subtitles import SUBTITLE_EXTENSIONS
from sok.file_operations.video_operations import VideoFileOperations
from sok.library.report import (
    BOOKS,
    GAMES,
    MEDIA_TYPES,
    MOVIES,
    MUSIC,
    TV,
    RootStatus,
)

# The folder where S.O.K puts what the user sends away (a duplicate), in each
# destination folder; hidden, so the scans leave it out.
TRASH_FOLDER = ".sok-trash"

# Files the systems leave in folders: a folder with only these is empty.
JUNK_FILES = {".ds_store", "thumbs.db", "desktop.ini"}

# Files that go with a media file but are not one: a folder with only these
# (and no media) has lost its media.
SIDE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".bmp",
    ".tbn",
    ".nfo",
    ".sfv",
    ".md5",
    ".nzb",
    ".url",
    *SUBTITLE_EXTENSIONS,
}

# Extras of a movie or a series (Plex, Jellyfin and Kodi names): they are
# not the movie itself, so they are neither counted nor compared.
EXTRA_FOLDERS = {
    "extras",
    "featurettes",
    "trailers",
    "behind the scenes",
    "deleted scenes",
    "interviews",
    "scenes",
    "shorts",
    "samples",
    "sample",
    "other",
}
EXTRA_SUFFIX = re.compile(
    r"-(?:trailer|featurette|behindthescenes|deleted|interview|scene|short|other)$",
    re.IGNORECASE,
)


def media_extensions() -> Dict[str, Set[str]]:
    """The extensions of the media files of each media type."""
    video = {e.lower() for e in VideoFileOperations().supported_extensions}
    return {
        MOVIES: video,
        TV: video,
        MUSIC: {e.lower() for e in MusicFileOperations().supported_extensions},
        BOOKS: {e.lower() for e in BookFileOperations().supported_extensions}
        | COMIC_EXTENSIONS,
        GAMES: {e.lower() for e in GameFileOperations().supported_extensions},
    }


@dataclass
class LibraryFile:
    """A media file of the library.

    Attributes:
        path: The file.
        root: The destination folder it is in.
        media_type: MOVIES, TV, MUSIC, BOOKS or GAMES.
        size: Size in bytes.
        mtime: Time of the last change.
        inode: (device, inode): two paths with the same one are hard links
            of one file.
        extra: A trailer, a sample or a bonus, not the media itself.
    """

    path: Path
    root: Path
    media_type: str
    size: int
    mtime: float
    inode: Tuple[int, int]
    extra: bool = False

    @property
    def relative(self) -> Path:
        """The path under its destination folder."""
        return self.path.relative_to(self.root)


@dataclass
class FolderInfo:
    """What one folder holds directly.

    Attributes:
        path: The folder.
        media: Media files.
        side: Posters, .nfo, subtitles.
        junk: .DS_Store, Thumbs.db, desktop.ini.
        other: Anything else, or what could not be looked at (a link, a
            hidden folder, a folder that cannot be read): a folder with any
            of these is never proposed for removal.
        folders: Its subfolders that were looked at.
    """

    path: Path
    media: int = 0
    side: List[Path] = field(default_factory=list)
    junk: List[Path] = field(default_factory=list)
    other: int = 0
    folders: List[Path] = field(default_factory=list)


@dataclass
class Inventory:
    """The files of one destination folder.

    Attributes:
        status: The folder, its media types, and what could not be read.
        files: Its media files.
        folders: Every folder looked at, the destination folder included.
    """

    status: RootStatus
    files: List[LibraryFile] = field(default_factory=list)
    folders: Dict[Path, FolderInfo] = field(default_factory=dict)

    @property
    def root(self) -> Path:
        return Path(self.status.path)


def _is_extra(relative: Path) -> bool:
    """A trailer, a sample or a bonus of a movie or a series."""
    folders = {part.casefold() for part in relative.parts[:-1]}
    if folders & EXTRA_FOLDERS:
        return True
    return bool(
        SAMPLE_PATTERN.search(relative.stem) or EXTRA_SUFFIX.search(relative.stem)
    )


def _video_type(relative: Path, media_types: Set[str]) -> str:
    """MOVIES or TV for a video of a folder that is both destinations."""
    if MOVIES not in media_types:
        return TV
    if TV not in media_types:
        return MOVIES
    if EPISODE_PATTERN.search(relative.name):
        return TV
    if any(SEASON_FOLDER_PATTERN.search(part) for part in relative.parts[:-1]):
        return TV
    return MOVIES


def take_inventory(
    root: Path,
    media_types: Iterable[str],
    skip: Iterable[Path] = (),
    extensions: Optional[Dict[str, Set[str]]] = None,
    progress: Optional[Callable[[Path], None]] = None,
) -> Inventory:
    """List the media files of a destination folder and what each folder holds.

    Args:
        root: The destination folder.
        media_types: The media types it is a destination of (one folder can
            hold the movies and the series).
        skip: Other destination folders inside it, inventoried on their own.
        extensions: media_extensions(), when the caller has it already.
        progress: Called with each folder before it is read; it may raise to
            stop the check.

    Returns:
        The inventory. A folder that is gone gives `available` False and
        nothing else.
    """
    types = set(media_types)
    status = RootStatus(path=str(root), media_types=sorted(types))
    inventory = Inventory(status=status)
    if not root.is_dir():
        status.available = False
        return inventory
    extensions = extensions or media_extensions()
    by_extension: Dict[str, str] = {}
    for media_type in (t for t in MEDIA_TYPES if t in types):
        for ext in extensions[media_type]:
            by_extension.setdefault(ext, media_type)
    skipped = {os.path.normcase(str(p)) for p in skip}

    pending = [root]
    while pending:
        folder = pending.pop()
        info = FolderInfo(path=folder)
        inventory.folders[folder] = info
        if progress:
            progress(folder)
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            status.unreadable.append(str(folder))
            info.other += 1
            continue
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_symlink():
                    info.other += 1
                elif entry.is_dir():
                    if (
                        entry.name.startswith(".")
                        or os.path.normcase(entry.path) in skipped
                    ):
                        info.other += 1
                    else:
                        info.folders.append(path)
                        pending.append(path)
                elif entry.name.casefold() in JUNK_FILES:
                    info.junk.append(path)
                else:
                    ext = os.path.splitext(entry.name)[1].lower()
                    file_type = by_extension.get(ext)
                    if file_type is None:
                        if ext in SIDE_EXTENSIONS:
                            info.side.append(path)
                        else:
                            info.other += 1
                        continue
                    stat = entry.stat()
                    relative = path.relative_to(root)
                    if file_type in (MOVIES, TV):
                        file_type = _video_type(relative, types)
                    info.media += 1
                    inventory.files.append(
                        LibraryFile(
                            path=path,
                            root=root,
                            media_type=file_type,
                            size=stat.st_size,
                            mtime=stat.st_mtime,
                            inode=(stat.st_dev, stat.st_ino),
                            extra=file_type in (MOVIES, TV) and _is_extra(relative),
                        )
                    )
            except OSError:
                status.unreadable.append(str(path))
                info.other += 1
    return inventory
