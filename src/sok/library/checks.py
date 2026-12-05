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
- empty folders, and folders that only hold a poster, a .nfo or subtitles;
- volumes missing between those of a numbered series of books (Tome 1, 2
  and 4: Tome 3).

It also lists the series and albums of the library in the report, for
check_online() to look up what they lack.

Duplicates are kept apart when S.O.K cannot be sure they are one item: the
parts of a movie (CD1, CD2), the regions and revisions of a game.
"""

import os
import re
import string
from collections import defaultdict
from pathlib import Path
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
    Union,
)

from sok.core.batch import group_game_files, normalize_title
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import find_volume, is_comic
from sok.file_operations.detection import DISC_FOLDER_PATTERN
from sok.file_operations.game_operations import GameFileOperations
from sok.file_operations.music_operations import MusicFileOperations
from sok.file_operations.video_operations import VideoFileOperations
from sok.library.inventory import (
    Inventory,
    LibraryFile,
    media_extensions,
    take_inventory,
)
from sok.library.names import (
    RELEASE_TAG,
    follows_format,
    format_of,
    optional_values,
    propose_name,
)
from sok.library.quality import best_copy
from sok.library.report import (
    BOOKS,
    DUPLICATE,
    EMPTY_FOLDER,
    FORMATS,
    GAMES,
    MEDIA_TYPES,
    MISSING_VOLUMES,
    MOVIES,
    MUSIC,
    NAME_FORMAT,
    NO_MEDIA_FOLDER,
    TV,
    WRONG_SEASON_FOLDER,
    AlbumItem,
    FileInfo,
    Finding,
    LibraryReport,
    SUSPECT_FLAC,
    SeriesItem,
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
YEAR_END = re.compile(r"[\s._\-]*\(?((?:19|20)\d{2})\)?$")
# "2001 - Discovery": the year before an album.
YEAR_START = re.compile(r"^\(?(?:19|20)\d{2}\)?[\s._\-]+")
# "{tmdb-95396}", "[imdbid-tt1234]": the ids media servers read in a name.
ID_TAG = re.compile(r"\s*[\[{]\s*(tmdb|tvdb|imdb)(?:id)?[\s=\-]?(\w+)\s*[\]}]", re.I)
# "S01E01E02", "S01E03-E04", "S01E01-03": the episodes of one file.
EPISODES = re.compile(
    r"(?<![a-z0-9])s(\d{1,3})((?:[\s._\-]*e\d{1,4})+)(?:-(\d{1,4}))?(?!\d)", re.I
)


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
    suspect: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Finding]:
    """A DUPLICATE finding for each key that has more than one item.

    A copy in `suspect` (a FLAC likely made from a lossy file) is never kept
    by default: the user picks.
    """
    suspect = suspect or {}
    findings = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        files = [file for item in items for file in item]
        inodes = {file.inode for item in items for file in item[:1]}
        paths = [[str(file.path) for file in item] for item in items]
        # The copy kept by default: the best quality, or None when the names
        # do not tell or when it is a suspect FLAC (the user picks).
        keep = best_copy(paths)
        if keep is not None and paths[keep][0] in suspect:
            keep = None
        details: Dict[str, Any] = {
            "items": paths,
            # Hard links of one file: removing one frees no space.
            "same_data": len(inodes) < len(items),
            "keep": keep,
        }
        flagged = {
            path: suspect[path] for item in paths for path in item if path in suspect
        }
        if flagged:
            details["suspect"] = flagged
        findings.append(
            Finding(
                kind=DUPLICATE,
                media_type=media_type,
                title=titles[key],
                files=[_info(file) for file in files],
                details=details,
            )
        )
    return findings


# Words of a release name that are no part of a title: "MULTi", "VOSTFR"…
RELEASE_WORD = re.compile(
    r"(?<![a-z0-9])(?:multi|vostfr|vff|vfq|vf2?|truefrench|french|english|"
    r"subbed|dubbed|proper|repack|internal|extended|uncut|remastered)(?![a-z0-9])",
    re.I,
)


def _words(text: str) -> str:
    """The title words of a piece of release name: "Half.Loop.1080p-GRP" is
    "Half Loop".
    """
    text = re.sub(r"[._]+", " ", text)
    for pattern in (
        RELEASE_TAG,
        RELEASE_WORD,
        re.compile(r"(?<![0-9])(?:19|20)\d{2}(?![0-9])"),
    ):
        found = pattern.search(text)
        if found:
            text = text[: found.start()]
    text = text.strip(" -[(")
    return _cased(text)


def _cased(text: str) -> str:
    """ "heat" is "Heat": a title all in small letters gets capitals."""
    text = re.sub(r"\s+", " ", (text or "").replace("_", " ")).strip()
    return string.capwords(text) if text.islower() else text


def _name_finding(
    media_type: str,
    file: LibraryFile,
    fmt: str,
    parts: Sequence[str],
    values: Optional[Dict[str, object]] = None,
):
    """A NAME_FORMAT finding when the name does not follow the format, with
    the name the format gives as `target` when the name tells every value
    the format needs (else no rename is proposed).
    """
    if follows_format(fmt, parts, optional_values(media_type)):
        return None
    target = None
    if values:
        name = propose_name(media_type, fmt, values, file.path.suffix)
        # A name already taken (the other copy of a duplicate) is no rename.
        if name and name != file.path.name and not file.path.with_name(name).exists():
            target = str(file.path.with_name(name))
    return Finding(
        kind=NAME_FORMAT,
        media_type=media_type,
        title=file.path.name,
        files=[_info(file)],
        target=target,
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
        finding = _name_finding(
            MOVIES,
            file,
            fmt,
            [file.path.stem],
            {
                "title": _cased(info.get("title") or ""),
                "year": info.get("year"),
                "quality": info.get("quality"),
            },
        )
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


def _split_name(name: str) -> Tuple[str, Optional[int], Optional[str]]:
    """The title, year and TMDB id of "Severance (2022) {tmdb-95396}"."""
    tmdb_id = None
    for match in ID_TAG.finditer(name):
        if match.group(1).lower() == "tmdb" and match.group(2).isdigit():
            tmdb_id = match.group(2)
    title = ID_TAG.sub("", name).strip()
    year = YEAR_END.search(title)
    if year and year.start() > 0:
        return title[: year.start()].strip(), int(year.group(1)), tmdb_id
    return title, None, tmdb_id


def _series_key(file: LibraryFile, title: str) -> Tuple[str, str]:
    """The series of an episode: the folder under the destination, or the
    title of its name when it lies right in the destination.
    """
    relative = file.relative
    name = relative.parts[0] if len(relative.parts) > 1 else title
    return normalize_title(_split_name(name)[0]), name


def _episode_numbers(stem: str, season, episode) -> Tuple[Optional[int], Set[int]]:
    """The season and episodes of a file: two for "S01E01E02"."""
    match = EPISODES.search(stem)
    if not match:
        return season, {episode} if episode is not None else set()
    numbers = [int(n) for n in re.findall(r"\d+", match.group(2))]
    if match.group(3) and int(match.group(3)) > numbers[-1]:
        last = min(int(match.group(3)), numbers[-1] + 20)
        numbers += range(numbers[-1] + 1, last + 1)
    return int(match.group(1)), set(numbers)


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


def _check_tv(
    files: List[LibraryFile], fmt: str
) -> Tuple[List[Finding], List[SeriesItem]]:
    ops = VideoFileOperations()
    groups: Dict[tuple, List[List[LibraryFile]]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    series: Dict[str, SeriesItem] = {}
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        season, episode = info.get("season"), info.get("episode")
        series_key, series_name = _series_key(file, info.get("title") or "")
        if series_key:
            item = series.get(series_key)
            if item is None:
                title, year, tmdb_id = _split_name(series_name)
                in_folder = len(file.relative.parts) > 1
                item = series[series_key] = SeriesItem(
                    name=series_name,
                    title=title,
                    year=year,
                    tmdb_id=tmdb_id,
                    folder=str(file.root / file.relative.parts[0])
                    if in_folder
                    else None,
                )
            number, episodes = _episode_numbers(file.path.stem, season, episode)
            if number is not None and episodes:
                item.episodes.setdefault(number, set()).update(episodes)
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
        values = None
        if series_key and season is not None and episode is not None:
            code = EPISODES.search(file.path.stem)
            values = {
                "title": _split_name(series_name)[0]
                if len(file.relative.parts) > 1
                else _cased(info.get("title") or ""),
                "season": season,
                "episode": episode,
                "season_num": season,
                "episode_num": episode,
                "episode_title": _words(file.path.stem[code.end() :]) if code else "",
                "year": _split_name(series_name)[1],
            }
        finding = _name_finding(TV, file, fmt, [file.path.stem], values)
        if finding:
            findings.append(finding)
    return _duplicates(TV, groups, titles) + findings, list(series.values())


def _music_parts(file: LibraryFile) -> List[str]:
    """The folders and name of a track, without the "CD1" folders."""
    folders = [p for p in file.relative.parts[:-1] if not DISC_FOLDER_PATTERN.match(p)]
    return folders + [file.path.stem]


def _album_item(folder: Path, root: Path) -> Optional[AlbumItem]:
    """The artist and album of an album folder: "Daft Punk - Discovery", or
    "Discovery" in a "Daft Punk" folder. None when the folder tells no artist.
    """
    if folder == root or root not in folder.parents:
        return None
    name = ID_TAG.sub("", folder.name).strip()
    if " - " in name:
        artist, album = name.split(" - ", 1)
    elif folder.parent != root:
        artist, album = folder.parent.name, name
    else:
        return None
    album = YEAR_START.sub("", album)
    year = YEAR_END.search(album)
    if year and year.start() > 0:
        album = album[: year.start()]
    artist, album = artist.strip(), album.strip()
    if not normalize_title(artist) or not normalize_title(album):
        return None
    return AlbumItem(artist=artist, album=album, folder=str(folder))


def _clue_of(verdict: Any) -> Dict[str, Any]:
    """What the screens say of a suspect track: its clue, and the cut or the
    encoder it found."""
    clue: Dict[str, Any] = {"clue": str(verdict.clue.value) if verdict.clue else None}
    if verdict.codec:
        clue["codec"] = verdict.codec
    if verdict.cutoff_hz:
        clue["cutoff_hz"] = round(float(verdict.cutoff_hz))
    return clue


def _suspect_albums(
    files: List[LibraryFile],
    verdicts: Mapping[Path, Any],
    albums: Dict[Path, Optional[AlbumItem]],
) -> List[Finding]:
    """A SUSPECT_FLAC finding for each album folder with suspect tracks."""
    checked: Dict[Path, List[LibraryFile]] = defaultdict(list)
    for file in files:
        if file.path in verdicts:
            disc = DISC_FOLDER_PATTERN.match(file.path.parent.name)
            checked[file.path.parent.parent if disc else file.path.parent].append(file)
    findings = []
    for folder, tracks in checked.items():
        suspect = [f for f in tracks if verdicts[f.path].status == "suspect"]
        if not suspect:
            continue
        suspect.sort(key=lambda f: str(f.path))
        clues = [_clue_of(verdicts[f.path]) for f in suspect]
        album = albums.get(folder)
        # The clue the most tracks share, for the row.
        common = max(clues, key=clues.count)
        findings.append(
            Finding(
                kind=SUSPECT_FLAC,
                media_type=MUSIC,
                title=f"{album.artist} - {album.album}" if album else folder.name,
                files=[_info(f) for f in suspect],
                folder=str(folder),
                details={
                    "tracks": len(tracks),
                    **common,
                    "suspect": [
                        {"path": str(f.path), **clue} for f, clue in zip(suspect, clues)
                    ],
                },
            )
        )
    return findings


def _check_music(
    files: List[LibraryFile],
    fmt: str,
    verdicts: Optional[Mapping[Path, Any]] = None,
) -> Tuple[List[Finding], List[AlbumItem]]:
    verdicts = verdicts or {}
    ops = MusicFileOperations()
    groups: Dict[tuple, List[List[LibraryFile]]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    albums: Dict[Path, Optional[AlbumItem]] = {}
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        title = info.get("title") or ""
        number = info.get("track_number")
        disc = DISC_FOLDER_PATTERN.match(file.path.parent.name)
        album_folder = file.path.parent.parent if disc else file.path.parent
        if album_folder not in albums:
            albums[album_folder] = _album_item(album_folder, file.root)
        album_item = albums[album_folder]
        if album_item is not None:
            album_item.titles.append(title or file.path.stem)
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
        # "01_one_more_time": the words are cut by underscores.
        spaced = ops.extract_info_from_filename(re.sub(r"_+", " ", file.path.name))
        finding = _name_finding(
            MUSIC,
            file,
            fmt,
            _music_parts(file),
            {
                "track": spaced.get("track_number"),
                "title": _cased(re.sub(r"[._]+", " ", spaced.get("title") or "")),
                "artist": album_item.artist if album_item else "",
                "album": album_item.album if album_item else "",
            },
        )
        if finding:
            findings.append(finding)
    found = [album for album in albums.values() if album is not None]
    suspect = {
        str(path): _clue_of(verdict)
        for path, verdict in verdicts.items()
        if verdict.status == "suspect"
    }
    return (
        _duplicates(MUSIC, groups, titles, suspect)
        + findings
        + _suspect_albums(files, verdicts, albums),
        found,
    )


def _check_books(files: List[LibraryFile], fmt: str) -> List[Finding]:
    ops = BookFileOperations()
    groups: Dict[tuple, List[LibraryFile]] = defaultdict(list)
    titles: Dict[tuple, str] = {}
    findings = []
    for file in files:
        info = ops.extract_info_from_filename(file.path.name)
        title = ops.clean_title(info.get("title") or file.path.stem)
        # A comic rarely names its author: its series tells it apart.
        author = info.get("author") or info.get("series") or ""
        number = info.get("series_number")
        key = (normalize_title(author), normalize_title(title), number)
        if key[1]:
            groups[key].append(file)
            titles.setdefault(key, f"{author} - {title}" if author else title)
        # Comics get a name format of their own later: not compared yet.
        if not is_comic(file.path):
            finding = _name_finding(
                BOOKS,
                file,
                fmt,
                [file.path.stem],
                # Only "Author - Title" names tell which is which.
                {
                    "author": _cased(author),
                    "title": _cased(title),
                    "year": info.get("year"),
                }
                if author
                and normalize_title(file.path.stem).startswith(normalize_title(author))
                else None,
            )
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


def _check_volumes(files: List[LibraryFile]) -> List[Finding]:
    """MISSING_VOLUMES findings: the numbers missing between the first and
    the last volume of a series, in one folder. Nothing is asked online:
    services know too little about which book belongs to which series.
    """
    series: Dict[Tuple[Path, str], Tuple[str, Set[int]]] = {}
    for file in files:
        volume = find_volume(file.path.stem)
        # "Tome 1,5" is a special issue: not counted.
        if not volume or not isinstance(volume[1], int):
            continue
        # "Tome 01.cbz" in an "Astérix" folder: the folder names the series.
        name = volume[0] or file.path.parent.name
        key = (file.path.parent, normalize_title(name))
        if not key[1]:
            continue
        series.setdefault(key, (name, set()))[1].add(volume[1])
    findings = []
    for (folder, _), (name, owned) in series.items():
        if len(owned) < 2 or max(owned) - min(owned) > 300:
            continue
        missing = sorted(set(range(min(owned), max(owned) + 1)) - owned)
        if missing:
            findings.append(
                Finding(
                    kind=MISSING_VOLUMES,
                    media_type=BOOKS,
                    title=name,
                    folder=str(folder),
                    details={"owned": sorted(owned), "missing": missing},
                )
            )
    return findings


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


def _unique_roots(
    roots: Mapping[str, Iterable[Union[str, os.PathLike]]],
) -> Dict[Path, List[str]]:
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
    roots: Mapping[str, Iterable[Union[str, os.PathLike]]],
    settings: Dict[str, str],
    progress: Optional[Callable[[Path], None]] = None,
    flac: Optional[Callable[[List[Path]], Mapping[Path, Any]]] = None,
) -> LibraryReport:
    """Check the destination folders.

    Args:
        roots: The destination folders of each media type (MOVIES, TV, MUSIC,
            BOOKS, GAMES). One folder can be the destination of several.
        settings: The settings, for the name formats (movie_format…).
        progress: Called with each folder before it is read; it may raise
            to stop the check.
        flac: The fake FLAC check (flac_check.check_files with its cache),
            given the music files once they are all read; it returns the
            trueflac verdict of each lossless track. None: not checked.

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
    counts.comics = sum(is_comic(f.path) for f in files[BOOKS])

    report.findings.extend(_check_movies(files[MOVIES], format_of(MOVIES, settings)))
    tv_findings, report.series = _check_tv(files[TV], format_of(TV, settings))
    counts.series = len(report.series)
    report.findings.extend(tv_findings)
    verdicts = flac([f.path for f in files[MUSIC]]) if flac else None
    music_findings, report.albums = _check_music(
        files[MUSIC], format_of(MUSIC, settings), verdicts
    )
    report.findings.extend(music_findings)
    report.findings.extend(_check_books(files[BOOKS], format_of(BOOKS, settings)))
    report.findings.extend(_check_volumes(files[BOOKS]))
    game_findings, counts.games = _check_games(files[GAMES], format_of(GAMES, settings))
    report.findings.extend(game_findings)
    report.sort()
    return report
