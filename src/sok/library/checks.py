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
"""The check of the library: what to look at in the destination folders.

check_library() reads the names and sizes of the files, nothing else, and
changes nothing: it returns a LibraryReport that the screens show and from
which the user decides. It finds, without asking any online service:

- duplicates: several files of one movie, episode, track, book or game;
- the same book in several formats (EPUB and PDF), shown with no choice;
- names that do not follow the name format of the settings;
- episodes in the folder of another season, with the right folder;
- empty folders, and folders that only hold a poster, a .nfo or subtitles.

Duplicates are kept apart when S.O.K cannot be sure they are one item: the
parts of a movie (CD1, CD2), the regions and revisions of a game.
"""

import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from sok.core.batch import group_game_files, normalize_title
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.detection import DISC_FOLDER_PATTERN
from sok.file_operations.game_operations import GameFileOperations
from sok.file_operations.music_operations import MusicFileOperations
from sok.file_operations.video_operations import VideoFileOperations
from sok.library.inventory import (
    COMIC_EXTENSIONS,
    Inventory,
    LibraryFile,
    media_extensions,
    take_inventory,
)
from sok.library.names import follows_format, format_of, optional_values
from sok.library.report import (
    BOOKS,
    DUPLICATE,
    EMPTY_FOLDER,
    FINDING_KINDS,
    FORMATS,
    GAMES,
    MEDIA_TYPES,
    MOVIES,
    MUSIC,
    NAME_FORMAT,
    NO_MEDIA_FOLDER,
    TV,
    WRONG_SEASON_FOLDER,
    FileInfo,
    Finding,
    LibraryReport,
)

# "CD1", "Part 2", "pt.3": one part of a movie, not a copy of it.
MOVIE_PART = re.compile(
    r"(?<![a-z0-9])(?:cd|dis[ck]|part|pt)[\s._\-]*(\d{1,2})(?![0-9])", re.IGNORECASE
)
# A season folder and its number: "Season 2", "Saison 02", "S2"…
SEASON_FOLDER = re.compile(
    r"^(?:season|saison|staffel|temporada|stagione|sezon|series|s)[\s._\-]*(\d{1,3})\b",
    re.IGNORECASE,
)
# "Doctor Who (2005)": the year is not part of the series.
SERIES_YEAR = re.compile(r"[\s._\-]*\(?(?:19|20)\d{2}\)?$")


def _info(file: LibraryFile) -> FileInfo:
    return FileInfo(str(file.path), file.size, file.mtime)


def _stat_info(path: Path) -> FileInfo:
    """A file next to the media (a poster, a .DS_Store), as it is now."""
    try:
        stat = path.stat()
        return FileInfo(str(path), stat.st_size, stat.st_mtime)
    except OSError:
        return FileInfo(str(path), 0, 0.0)


def _duplicates(
    media_type: str,
    groups: Dict[tuple, List[List[LibraryFile]]],
    titles: Dict[tuple, str],
) -> List[Finding]:
    """A DUPLICATE finding for each key that has more than one item."""
    findings = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        files = [file for item in items for file in item]
        inodes = {file.inode for item in items for file in item[:1]}
        findings.append(
            Finding(
                kind=DUPLICATE,
                media_type=media_type,
                title=titles[key],
                files=[_info(file) for file in files],
                details={
                    "items": [[str(file.path) for file in item] for item in items],
                    # Hard links of one file: removing one frees no space.
                    "same_data": len(inodes) < len(items),
                },
            )
        )
    return findings


def _name_finding(media_type: str, file: LibraryFile, fmt: str, parts: Sequence[str]):
    if follows_format(fmt, parts, optional_values(media_type)):
        return None
    return Finding(
        kind=NAME_FORMAT,
        media_type=media_type,
        title=file.path.name,
        files=[_info(file)],
        details={"format": fmt},
    )


def _check_movies(files: List[LibraryFile], fmt: str) -> List[Finding]:
    ops = VideoFileOperations()
    groups: Dict[tuple, List[List[LibraryFile]]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        title = info.get("title") or file.path.stem
        part = MOVIE_PART.search(file.path.stem)
        key = (normalize_title(title), info.get("year"), part and int(part.group(1)))
        finding = _name_finding(MOVIES, file, fmt, [file.path.stem])
        if finding:
            findings.append(finding)
        if key[0]:
            groups[key].append([file])
            year = info.get("year")
            shown = f"{title} ({year})" if year else title
            # The title of a well-named copy: "Heat", not "heat".
            if finding is None:
                titles[key] = shown
            else:
                titles.setdefault(key, shown)
    return _duplicates(MOVIES, groups, titles) + findings


def _series_key(file: LibraryFile, title: str) -> Tuple[str, str]:
    """The series of an episode: the folder under the destination, or the
    title of its name when it lies right in the destination.
    """
    relative = file.relative
    name = relative.parts[0] if len(relative.parts) > 1 else title
    return normalize_title(SERIES_YEAR.sub("", name)), name


def _season_target(file: LibraryFile, season: int) -> Optional[Path]:
    """The folder an episode of another season should go to: the folder of
    its season next to this one, or a new one in the same style.
    """
    folder = file.path.parent
    try:
        siblings = sorted(e.name for e in os.scandir(folder.parent) if e.is_dir())
    except OSError:
        siblings = []
    for name in siblings:
        match = SEASON_FOLDER.match(name)
        if match and int(match.group(1)) == season:
            return folder.parent / name
    match = SEASON_FOLDER.match(folder.name)
    if not match:
        return None
    digits = match.group(1)
    styled = (
        folder.name[: match.start(1)]
        + str(season).zfill(len(digits))
        + folder.name[match.end(1) :]
    )
    return folder.parent / styled


def _check_tv(files: List[LibraryFile], fmt: str) -> Tuple[List[Finding], int]:
    ops = VideoFileOperations()
    groups: Dict[tuple, List[List[LibraryFile]]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    series = set()
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        season, episode = info.get("season"), info.get("episode")
        series_key, series_name = _series_key(file, info.get("title") or "")
        if series_key:
            series.add(series_key)
        if series_key and season is not None and episode is not None:
            key = (series_key, season, episode)
            groups[key].append([file])
            titles.setdefault(key, f"{series_name} S{season:02d}E{episode:02d}")
        folder = SEASON_FOLDER.match(file.path.parent.name)
        if (
            folder
            and season is not None
            and len(file.relative.parts) > 2
            and int(folder.group(1)) != season
        ):
            target = _season_target(file, season)
            findings.append(
                Finding(
                    kind=WRONG_SEASON_FOLDER,
                    media_type=TV,
                    title=file.path.name,
                    files=[_info(file)],
                    target=str(target / file.path.name) if target else None,
                    details={"season": season, "folder_season": int(folder.group(1))},
                )
            )
        finding = _name_finding(TV, file, fmt, [file.path.stem])
        if finding:
            findings.append(finding)
    return _duplicates(TV, groups, titles) + findings, len(series)


def _music_parts(file: LibraryFile) -> List[str]:
    """The folders and name of a track, without the "CD1" folders."""
    folders = [p for p in file.relative.parts[:-1] if not DISC_FOLDER_PATTERN.match(p)]
    return folders + [file.path.stem]


def _check_music(files: List[LibraryFile], fmt: str) -> List[Finding]:
    ops = MusicFileOperations()
    groups: Dict[tuple, List[List[LibraryFile]]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        title = info.get("title") or ""
        number = info.get("track_number")
        disc = DISC_FOLDER_PATTERN.match(file.path.parent.name)
        if normalize_title(title):
            key = (
                str(file.path.parent.parent if disc else file.path.parent),
                file.path.parent.name.casefold() if disc else info.get("disc_number"),
                number,
                normalize_title(title),
            )
            groups[key].append([file])
            album = (file.path.parent.parent if disc else file.path.parent).name
            titles.setdefault(
                key,
                f"{album} · {number:02d} {title}" if number else f"{album} · {title}",
            )
        finding = _name_finding(MUSIC, file, fmt, _music_parts(file))
        if finding:
            findings.append(finding)
    return _duplicates(MUSIC, groups, titles) + findings


def _check_books(files: List[LibraryFile], fmt: str) -> List[Finding]:
    ops = BookFileOperations()
    groups: Dict[tuple, List[LibraryFile]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        title = ops.clean_title(info.get("title") or file.path.stem)
        author = info.get("author") or ""
        number = info.get("series_number")
        key = (normalize_title(author), normalize_title(title), number)
        if key[1]:
            groups[key].append(file)
            titles.setdefault(key, f"{author} - {title}" if author else title)
        # Comics get a name format of their own later: not compared yet.
        if file.path.suffix.lower() not in COMIC_EXTENSIONS:
            finding = _name_finding(BOOKS, file, fmt, [file.path.stem])
            if finding:
                findings.append(finding)
    duplicates = []
    for key, books in groups.items():
        if len(books) < 2:
            continue
        extensions = [book.path.suffix.lower() for book in books]
        if len(set(extensions)) == len(extensions):
            duplicates.append(
                Finding(
                    kind=FORMATS,
                    media_type=BOOKS,
                    title=titles[key],
                    files=[_info(book) for book in books],
                    details={
                        "formats": sorted(e.lstrip(".").upper() for e in extensions)
                    },
                )
            )
        else:
            duplicates.extend(_duplicates(BOOKS, {key: [[b] for b in books]}, titles))
    return duplicates + findings


def _check_games(files: List[LibraryFile], fmt: str) -> Tuple[List[Finding], int]:
    ops = GameFileOperations()
    by_path = {file.path: file for file in files}
    by_folder: Dict[Path, List[Path]] = defaultdict(list)
    for file in files:
        by_folder[file.path.parent].append(file.path)
    groups: Dict[tuple, List[List[LibraryFile]]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    findings = []
    count = 0
    for paths in by_folder.values():
        for game in group_game_files(sorted(paths)):
            count += 1
            item = [by_path[path] for path in game]
            first = item[0]
            info = ops.extract_info_from_filename(first.path.name)
            relative = first.relative
            platform = relative.parts[0] if len(relative.parts) > 1 else ""
            # Another region, revision or language is another version, kept.
            key = (
                normalize_title(platform),
                normalize_title(info.get("title") or ""),
                tuple(info.get("regions") or []),
                info.get("revision"),
                info.get("version"),
                tuple(info.get("languages") or []),
                tuple(info.get("tags") or []),
                info.get("is_hack"),
                info.get("is_beta"),
                info.get("is_demo"),
                info.get("is_proto"),
            )
            if key[1]:
                groups[key].append(item)
                titles.setdefault(
                    key, f"{info['title']} ({platform})" if platform else info["title"]
                )
            finding = _name_finding(GAMES, first, fmt, [first.path.stem])
            if finding:
                findings.append(finding)
    return _duplicates(GAMES, groups, titles) + findings, count


def _check_folders(inventory: Inventory) -> List[Finding]:
    """EMPTY_FOLDER and NO_MEDIA_FOLDER findings: the highest such folders
    only, never the destination folder itself.
    """
    media_type = inventory.status.media_types[0]
    totals: Dict[Path, Tuple[int, List[Path], List[Path]]] = {}
    # The deepest folders first, so that each folder has its subfolders'.
    for path in sorted(inventory.folders, key=lambda p: len(p.parts), reverse=True):
        info = inventory.folders[path]
        busy = info.media + info.other
        side, junk = list(info.side), list(info.junk)
        for sub in info.folders:
            sub_busy, sub_side, sub_junk = totals[sub]
            busy += sub_busy
            side += sub_side
            junk += sub_junk
        totals[path] = (busy, side, junk)

    def unused(path: Path) -> bool:
        return path != inventory.root and totals[path][0] == 0

    findings = []
    for path in sorted(inventory.folders):
        if not unused(path) or unused(path.parent):
            continue
        _, side, junk = totals[path]
        findings.append(
            Finding(
                kind=NO_MEDIA_FOLDER if side else EMPTY_FOLDER,
                media_type=media_type,
                title=path.name,
                folder=str(path),
                files=[_stat_info(p) for p in sorted(side + junk)],
            )
        )
    return findings


def _unique_roots(roots: Dict[str, Iterable[os.PathLike]]) -> Dict[Path, List[str]]:
    """Each destination folder once, with the media types it holds."""
    found: Dict[str, Tuple[Path, List[str]]] = {}
    for media_type in MEDIA_TYPES:
        for folder in roots.get(media_type, []) or []:
            path = Path(os.path.abspath(folder))
            key = os.path.normcase(str(path))
            entry = found.setdefault(key, (path, []))
            if media_type not in entry[1]:
                entry[1].append(media_type)
    return {path: types for path, types in found.values()}


def check_library(
    roots: Dict[str, Iterable[os.PathLike]],
    settings: Dict[str, str],
    progress: Optional[Callable[[Path], None]] = None,
) -> LibraryReport:
    """Check the destination folders.

    Args:
        roots: The destination folders of each media type (MOVIES, TV, MUSIC,
            BOOKS, GAMES). One folder can be the destination of several.
        settings: The settings, for the name formats (movie_format…).
        progress: Called with each folder before it is read; it may raise
            to stop the check.

    Returns:
        The report. A destination folder that is gone is listed as not
        available, and nothing of it is counted or reported.
    """
    report = LibraryReport()
    unique = _unique_roots(roots)
    extensions = media_extensions()
    files: Dict[str, List[LibraryFile]] = defaultdict(list)
    for root, types in unique.items():
        # Destination folders inside this one are checked on their own.
        inside = [
            other
            for other in unique
            if other != root
            and os.path.normcase(str(other)).startswith(
                os.path.normcase(str(root)) + os.sep
            )
        ]
        inventory = take_inventory(root, types, inside, extensions, progress)
        report.roots.append(inventory.status)
        if not inventory.status.available:
            continue
        for file in inventory.files:
            if not file.extra:
                files[file.media_type].append(file)
        report.findings.extend(_check_folders(inventory))

    counts = report.counts
    counts.movies = len(files[MOVIES])
    counts.episodes = len(files[TV])
    counts.tracks = len(files[MUSIC])
    counts.books = len(files[BOOKS])
    counts.comics = sum(f.path.suffix.lower() in COMIC_EXTENSIONS for f in files[BOOKS])

    report.findings.extend(_check_movies(files[MOVIES], format_of(MOVIES, settings)))
    tv_findings, counts.series = _check_tv(files[TV], format_of(TV, settings))
    report.findings.extend(tv_findings)
    report.findings.extend(_check_music(files[MUSIC], format_of(MUSIC, settings)))
    report.findings.extend(_check_books(files[BOOKS], format_of(BOOKS, settings)))
    game_findings, counts.games = _check_games(files[GAMES], format_of(GAMES, settings))
    report.findings.extend(game_findings)

    report.findings.sort(
        key=lambda f: (
            MEDIA_TYPES.index(f.media_type),
            FINDING_KINDS.index(f.kind),
            f.title.casefold(),
        )
    )
    return report
