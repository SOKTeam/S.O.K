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
"""A movie, an episode or a track the library already has: is the new one
better?

When a video is renamed into the library, S.O.K looks for the copy already
there (find_existing): the file of the same name, the same movie in its
folder, the same episode in its season folder. It then compares the two
(compare), from what it reads for sure only:

1. the resolution (720p < 1080p < 4K), which must be known on both sides;
2. the image (HDR, Dolby Vision over SDR);
3. the codec (H.264 < H.265 < AV1);
4. the source (DVD < HDTV < WEB < WEB-DL < BluRay < Remux).

The size is shown, never compared. A criterion unknown on one side is left
out; a tie with such a gap, or an unknown resolution, is UNSURE: the user
picks. The quality of the old copy is read from its name, then from its
original name in the History (S.O.K renamed it "Dune (2021).mkv"), then
from the file itself through MKVToolNix (resolution and codec only).

Replacing (retire) sends the old copy to the S.O.K trash of its destination,
where the library check puts its duplicates, through the journal of the
rename: undoing the rename puts it back. Its subtitles stay, renamed for the
new copy, when the new one has none in their language.

A track (music, with the setting music_better_version) is found by its name
in the album folder, whatever its format, else by its track number. Only the
family of its format decides: lossless (FLAC, ALAC, WAV…) over lossy (MP3,
AAC, OGG…). Within a family, nothing is better: the copy is left. Its bit
rate, depth and sample rate are read (mutagen) for the screens only. A
lossless track that would be better is UNSURE when the fake FLAC check
(sok.library.copies.flac_rule) finds it SUSPECT, or has not read it yet
(CHECKING): it never replaces a copy on its own.
"""

import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from sok.core.batch import normalize_title
from sok.core.history import HistoryStore, Journal, Move
from sok.file_operations.remux import mkvmerge_path
from sok.file_operations.subtitle_language import language_from_name
from sok.file_operations.subtitles import SUBTITLE_EXTENSIONS
from sok.library.checks import MOVIE_PART
from sok.library.inventory import TRASH_FOLDER
from sok.library.quality import (
    CODECS,
    DEFINITIONS,
    HDR,
    LOSSLESS,
    LOSSY,
    SOURCES,
    _first,
)

logger = logging.getLogger(__name__)

__all__ = [
    "BETTER",
    "NOT_BETTER",
    "UNSURE",
    "FROM_NAME",
    "FROM_HISTORY",
    "FROM_FILE",
    "Quality",
    "Verdict",
    "AUDIO_EXTENSIONS",
    "is_audio",
    "quality_of_audio",
    "find_existing",
    "read_quality",
    "compare",
    "judge",
    "retire",
]

# The verdict of a new copy against the old one.
BETTER = "better"
NOT_BETTER = "not_better"
UNSURE = "unsure"

# Where a quality was read.
FROM_NAME = "name"
FROM_HISTORY = "history"
FROM_FILE = "file"

# Why a verdict is what it is: the criterion that decided, or why none did.
RESOLUTION = "resolution"
IMAGE = "image"
CODEC = "codec"
SOURCE = "source"
FORMAT = "format"
SAME = "same"
UNKNOWN_RESOLUTION = "unknown_resolution"
MISSING_INFO = "missing_info"
# A lossless track that would be better: suspect (made from a lossy file,
# sok.library.flac_check), or its sound not read yet.
SUSPECT = "suspect"
CHECKING = "checking"

# Moves of the History followed back to find a name that tells the quality.
MAX_RENAMES = 5
READ_TIMEOUT = 20

VIDEO_EXTENSIONS = {
    ".mkv",
    ".mp4",
    ".m4v",
    ".avi",
    ".mov",
    ".ts",
    ".m2ts",
    ".wmv",
    ".webm",
}
AUDIO_EXTENSIONS = LOSSLESS | LOSSY
# The number a track name starts with: "01 - One More Time", "1-01 Intro".
TRACK_NUMBER = re.compile(r"^(?:(\d{1,2})[-.])?(\d{1,3})(?=\D|$)")
EPISODE = re.compile(r"(?<![a-z0-9])s(\d{1,3})[\s._\-]*e(\d{1,4})", re.I)
YEAR = re.compile(r"(?<![0-9])\(?((?:19|20)\d{2})\)?(?![0-9])")


@dataclass(frozen=True)
class Quality:
    """What is known of the quality of a video or a track; 0 or None is
    unknown.

    Of a video: resolution, codec and source are ranks of quality.py (the
    higher, the better); hdr is True for HDR or Dolby Vision, False for SDR.
    Of a track: format is its extension ("flac"), lossless its family, then
    its bit rate (kbit/s), bit depth and sample rate (Hz) when read.
    """

    resolution: int = 0
    hdr: Optional[bool] = None
    codec: int = 0
    source: int = 0
    read_from: str = FROM_NAME
    format: str = ""
    lossless: Optional[bool] = None
    bitrate: int = 0
    bits: int = 0
    sample_rate: int = 0


@dataclass
class Verdict:
    """A new copy against the old one."""

    verdict: str
    # The criterion that decided (RESOLUTION…), SAME, or why it is unsure.
    reason: str
    new: Quality
    old: Quality
    old_path: str
    new_size: Optional[int] = None
    old_size: Optional[int] = None
    # The subtitles of the old copy kept for the new one.
    kept_subtitles: List[str] = field(default_factory=list)
    # The fake FLAC check of a new lossless track: {"status": ok, suspect
    # or unreadable, and the clue of a suspect one}; None when not read.
    flac: Optional[Dict[str, Any]] = None


# ----------------------------------------------------------------- reading


def quality_of_name(name: str, read_from: str = FROM_NAME) -> Optional[Quality]:
    """What a name says of the quality of its video, or None if nothing.

    A name that gives the resolution is SDR unless it says HDR: release
    names always say it. Without the resolution, the image is unknown.
    """
    resolution = _first(DEFINITIONS, name)
    codec = _first(CODECS, name)
    source = _first(SOURCES, name)
    hdr: Optional[bool] = True if HDR.search(name) else None
    if hdr is None and resolution:
        hdr = False
    if not (resolution or codec or source or hdr):
        return None
    return Quality(resolution, hdr, codec, source, read_from)


def _original_names(path: Path, history: Optional[HistoryStore]) -> List[str]:
    """The names the file had before S.O.K renamed it, the latest first."""
    if history is None:
        return []
    names: List[str] = []
    current = str(path)
    moves = [move for op in reversed(history.operations()) for move in op.moves]
    for _ in range(MAX_RENAMES):
        move: Optional[Move] = next(
            (m for m in moves if m.target == current and not m.undone), None
        )
        if move is None:
            break
        names.append(os.path.basename(move.source))
        current = move.source
    return names


def _resolution_rank(width: int, height: int) -> int:
    """The rank of a picture size; the width first: a 1920x800 movie is
    1080p, cropped."""
    if width >= 3200 or height >= 2000:
        return 5
    if width >= 1700 or height >= 1000:
        return 4
    if width >= 1200 or height >= 700:
        return 3
    if height >= 560:
        return 2
    return 1 if width and height else 0


def _codec_rank(codec: str) -> int:
    text = codec.lower()
    if "av1" in text:
        return 3
    if "hevc" in text or "h.265" in text or "h265" in text:
        return 2
    if "avc" in text or "h.264" in text or "h264" in text:
        return 1
    return 0


def quality_of_file(path: Path) -> Optional[Quality]:
    """The resolution and codec of a video, read by mkvmerge; None when
    MKVToolNix is missing or off, or cannot read it."""
    program = mkvmerge_path()
    if program is None:
        return None
    try:
        result = subprocess.run(
            [program, "--identification-format", "json", "--identify", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=READ_TIMEOUT,
            check=False,
        )
        info = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.info("Better version: cannot read %s: %s", path, exc)
        return None
    tracks = info.get("tracks") if isinstance(info, dict) else None
    for track in tracks or []:
        if not isinstance(track, dict) or track.get("type") != "video":
            continue
        properties = track.get("properties") or {}
        size = re.match(r"(\d+)x(\d+)", str(properties.get("pixel_dimensions", "")))
        resolution = _resolution_rank(*map(int, size.groups())) if size else 0
        codec = _codec_rank(
            f"{track.get('codec', '')} {properties.get('codec_id', '')}"
        )
        if resolution or codec:
            return Quality(resolution, None, codec, 0, FROM_FILE)
    return None


def is_audio(path: Path) -> bool:
    """Whether a file is a track (music), by its extension."""
    return path.suffix.lower() in AUDIO_EXTENSIONS


def quality_of_audio(path: Path, read_file: bool = True) -> Quality:
    """The quality of a track: its family from its extension, then, with
    read_file, its bit rate, depth and sample rate from the file (mutagen
    reads the header only: quick)."""
    extension = path.suffix.lower()
    bitrate = bits = sample_rate = 0
    if read_file:
        try:
            from mutagen import File

            info = getattr(File(str(path)), "info", None)
        except Exception as exc:  # mutagen raises its own errors too
            logger.info("Better version: cannot read %s: %s", path, exc)
            info = None
        if info is not None:
            bitrate = int(getattr(info, "bitrate", 0) or 0) // 1000
            bits = int(getattr(info, "bits_per_sample", 0) or 0)
            sample_rate = int(getattr(info, "sample_rate", 0) or 0)
    return Quality(
        read_from=FROM_FILE if bitrate or bits or sample_rate else FROM_NAME,
        format=extension.lstrip("."),
        lossless=extension in LOSSLESS,
        bitrate=bitrate,
        bits=bits,
        sample_rate=sample_rate,
    )


def read_quality(
    path: Path, history: Optional[HistoryStore] = None, read_file: bool = True
) -> Quality:
    """The quality of a video: from its name, else its original name in the
    History, else the file itself. The first that gives the resolution wins;
    without one, what the name says (maybe nothing). A track: see
    quality_of_audio."""
    if is_audio(path):
        return quality_of_audio(path, read_file)
    found = quality_of_name(path.name)
    if found and found.resolution:
        return found
    for name in _original_names(path, history):
        earlier = quality_of_name(name, FROM_HISTORY)
        if earlier and earlier.resolution:
            return earlier
    if read_file:
        from_file = quality_of_file(path)
        if from_file and from_file.resolution:
            return from_file
    return found or Quality()


# ----------------------------------------------------------------- comparing


def compare(new: Quality, old: Quality) -> Tuple[str, str]:
    """(verdict, reason) of a new copy against the old one."""
    if new.format or old.format:
        return _compare_audio(new, old)
    if not new.resolution or not old.resolution:
        return UNSURE, UNKNOWN_RESOLUTION
    gap = False
    criteria = (
        (RESOLUTION, new.resolution, old.resolution),
        (IMAGE, new.hdr, old.hdr),
        (CODEC, new.codec or None, old.codec or None),
        (SOURCE, new.source or None, old.source or None),
    )
    for reason, mine, theirs in criteria:
        if mine is None or theirs is None:
            gap = gap or mine != theirs
            continue
        if mine != theirs:
            return (BETTER if mine > theirs else NOT_BETTER), reason
    return (UNSURE, MISSING_INFO) if gap else (NOT_BETTER, SAME)


def _compare_audio(new: Quality, old: Quality) -> Tuple[str, str]:
    """Lossless over lossy; within a family, the copy is left (SAME)."""
    if new.lossless is None or old.lossless is None:
        return UNSURE, MISSING_INFO
    if new.lossless != old.lossless:
        return (BETTER if new.lossless else NOT_BETTER), FORMAT
    return NOT_BETTER, SAME


def _size(path: Path) -> Optional[int]:
    try:
        return os.path.getsize(path)
    except OSError:
        return None


def judge(
    new_file: Path,
    old_file: Path,
    history: Optional[HistoryStore] = None,
    read_file: bool = True,
) -> Verdict:
    """The verdict of a new copy (still under its release name) against the
    copy the library has; read_file=False reads no file (names only)."""
    new = read_quality(new_file, None, read_file)
    old = read_quality(old_file, history, read_file)
    verdict, reason = compare(new, old)
    return Verdict(
        verdict,
        reason,
        new,
        old,
        str(old_file),
        new_size=_size(new_file),
        old_size=_size(old_file),
    )


# ----------------------------------------------------------------- finding


def _videos(folder: Path) -> List[Path]:
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [
        folder / name
        for name in names
        if Path(name).suffix.lower() in VIDEO_EXTENSIONS and (folder / name).is_file()
    ]


def _movie_key(stem: str) -> Tuple[str, Optional[str], Optional[str]]:
    """(title, year, part) of a movie name: "Dune (2021)" and
    "Dune.2021.1080p.BluRay" are the same movie."""
    part = MOVIE_PART.search(stem)
    words = re.sub(r"[._]+", " ", stem)
    year = None
    for found in YEAR.finditer(words):
        # The last year that is not the start of the name: "1917 (2019)".
        if found.start() > 0:
            year = found.group(1)
            words = words[: found.start()]
            break
    return normalize_title(words.strip(" -[(")), year, part and part.group(1)


def _tracks(folder: Path) -> List[Path]:
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [
        folder / name
        for name in names
        if Path(name).suffix.lower() in AUDIO_EXTENSIONS and (folder / name).is_file()
    ]


def _track_number(stem: str) -> Optional[Tuple[int, int]]:
    """(disc, number) a track name starts with; disc 0 when not said."""
    found = TRACK_NUMBER.match(stem.strip())
    if not found:
        return None
    return int(found.group(1) or 0), int(found.group(2))


def find_existing(target: Path, source: Optional[Path] = None) -> Optional[Path]:
    """The copy the library already has of the video or track going to
    target.

    In this order: the file at target; for a track, a track of the same
    name in another format in the target folder, else the only one of the
    same number; for an episode, a video of the same season and episode in
    the target folder; for a movie, a video of the same title and year in
    the target folder (a folder of its own). None when the library has
    none, or the only one is the source itself.
    """

    def other(path: Path) -> bool:
        if source is None:
            return True
        try:
            return not os.path.samefile(path, source)
        except OSError:
            return True

    if os.path.lexists(target) and other(target):
        return target
    folder = target.parent
    if folder.name == TRASH_FOLDER or not folder.is_dir():
        return None
    if is_audio(target):
        tracks = [t for t in _tracks(folder) if other(t)]
        same_name = [t for t in tracks if t.stem.casefold() == target.stem.casefold()]
        if same_name:
            return same_name[0]
        number = _track_number(target.stem)
        same_number = [t for t in tracks if number and _track_number(t.stem) == number]
        return same_number[0] if len(same_number) == 1 else None
    episode = EPISODE.search(target.stem)
    if episode:
        wanted = (int(episode.group(1)), int(episode.group(2)))
        for video in _videos(folder):
            found = EPISODE.search(video.stem)
            if found and (int(found.group(1)), int(found.group(2))) == wanted:
                if other(video):
                    return video
        return None
    key = _movie_key(target.stem)
    if not key[0]:
        return None
    for video in _videos(folder):
        if _movie_key(video.stem) == key and other(video):
            return video
    return None


# ----------------------------------------------------------------- replacing


def _side_files(path: Path) -> List[Path]:
    """The files of the same name as a video: "Dune (2021).fr.srt"."""
    try:
        names = sorted(os.listdir(path.parent))
    except OSError:
        return []
    return [
        path.parent / name
        for name in names
        if name != path.name
        and name.startswith(path.stem + ".")
        and Path(name).suffix.lower() not in VIDEO_EXTENSIONS
        and (path.parent / name).is_file()
    ]


def subtitle_language(ending: str) -> str:
    """The language of a subtitle by its ending (".fr.forced.srt" is "fr");
    "" when the name says none."""
    return language_from_name(ending) or ""


def kept_subtitles(old_file: Path, new_languages: Iterable[str]) -> List[Path]:
    """The subtitles of the old copy the new one has no equivalent of: their
    language is not among new_languages ("" for a subtitle of no known
    language)."""
    have = {(language or "").lower() for language in new_languages}
    return [
        side
        for side in _side_files(old_file)
        if side.suffix.lower() in SUBTITLE_EXTENSIONS
        and subtitle_language(side.name[len(old_file.stem) :]).lower() not in have
    ]


def _free(path: Path) -> Path:
    if not os.path.lexists(path):
        return path
    for number in range(2, 1000):
        other = path.with_name(f"{path.stem} ({number}){path.suffix}")
        if not os.path.lexists(other):
            return other
    raise FileExistsError(path)


def trash_path(path: Path, roots: Sequence[Path], day: Optional[date] = None) -> Path:
    """Where the old copy goes: <destination>/.sok-trash/<date>/<its path>,
    on the same disk. The deepest destination that holds it; its own folder
    when none does."""
    root = None
    for candidate in roots:
        try:
            path.relative_to(candidate)
        except ValueError:
            continue
        if root is None or len(candidate.parts) > len(root.parts):
            root = candidate
    if root is None:
        root = path.parent
    folder = root / TRASH_FOLDER / (day or date.today()).isoformat()
    return _free(folder / path.relative_to(root))


def _move(source: Path, target: Path, journal: Journal, follows=None) -> None:
    created = []
    folder = target.parent
    while not folder.exists():
        created.append(folder)
        folder = folder.parent
    for new in reversed(created):
        os.mkdir(new)
    journal.created_folders([str(new) for new in created])
    os.rename(source, target)
    journal.moved(str(source), str(target), None, follows=follows and str(follows))


def retire(
    old_file: Path,
    new_target: Path,
    roots: Sequence[Path],
    journal: Journal,
    new_languages: Iterable[str] = (),
    day: Optional[date] = None,
) -> List[Path]:
    """Make room for the new copy: the old one goes to the S.O.K trash with
    its side files, except its subtitles the new copy lacks
    (kept_subtitles), renamed for new_target. Call it before the new copy
    is put in place: undoing the rename puts the new copy back first, then
    the old one.

    Returns:
        The kept subtitles, at their new place.
    """
    keep = set(kept_subtitles(old_file, new_languages))
    sides = _side_files(old_file)
    target = trash_path(old_file, roots, day)
    _move(old_file, target, journal)
    kept: List[Path] = []
    for side in sides:
        ending = side.name[len(old_file.stem) :]
        if side in keep:
            place = new_target.with_name(new_target.stem + ending)
            if place == side:
                kept.append(side)
                continue
            if not os.path.lexists(place):
                _move(side, place, journal, follows=new_target)
                kept.append(place)
                continue
        _move(side, _free(target.with_name(target.stem + ending)), journal, target)
    return kept


def subtitle_languages(
    subtitles: Iterable[Path], tracks: Optional[Iterable[object]] = None
) -> Set[str]:
    """The languages of the subtitles a new copy brings: its subtitle files
    and, when read, its subtitle tracks ("" for one of no known language)."""
    found = {subtitle_language(Path(path).name) for path in subtitles}
    for track in tracks or []:
        if getattr(track, "kind", "") != "subtitles":
            continue
        found.add(track_language(getattr(track, "language", None)))
    return found


def track_language(code: Optional[str]) -> str:
    """The short code of a track language: "fre", "fr-FR" are "fr"; "" when
    none."""
    if not code:
        return ""
    if code.lower() == "pt-br":
        return "pt-BR"
    base = code.split("-")[0]
    return language_from_name(base) or base.lower()
