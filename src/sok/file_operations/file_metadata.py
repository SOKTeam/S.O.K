# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 S.O.K Team
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""The information of a movie or an episode, written inside its video.

What the music files have with their tags and covers, for the videos: a
player, Windows Explorer or Finder show the real title, the year, the poster
and the summary instead of the name of the release ("Dune.2021.1080p-GRP").

- a movie gets its title, year, director, genres, summary and poster;
- an episode gets its series, season, number and title, and the poster of
  its series.

An MKV gets them with mkvpropedit (MKVToolNix): the title of the file, the
global tags (Matroska names: TITLE, DATE_RELEASED, DIRECTOR, GENRE,
SUMMARY; PART_NUMBER for the season and the episode) and the poster as the
"cover.jpg" attachment. Only the header changes, the file is not written
again. An MP4 or M4V gets the iTunes tags with mutagen, poster included.

S.O.K replaces the information it writes: the title of a release is often
wrong. The global tags of an MKV are all replaced, the tags of its tracks
are kept. Afterwards the file is read again: an MKV must have its title and
its poster, an MP4 its title and the same duration, else MetadataError.

Never with hard links (the file is the torrent's): S.O.K Server writes
them only in copy or move mode, when the write_metadata setting is on.
"""

import hashlib
import json
import logging
import os
import plistlib
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

import requests

from sok.file_operations.remux import MKV, mkvmerge_path
from sok.file_operations.track_languages import mkvpropedit_path

logger = logging.getLogger(__name__)

__all__ = [
    "MP4_EXTENSIONS",
    "MetadataError",
    "VideoInfo",
    "cover_url",
    "download_cover",
    "writable",
    "write_metadata",
]

# The videos whose information can be written.
MP4_EXTENSIONS = (".mp4", ".m4v")
# A mkvpropedit or mkvmerge that does not answer.
TIMEOUT = 120
# The poster of an MKV (the Matroska name) and the size TMDB sends it at.
COVER_NAME = "cover"
TMDB_COVER_BASE = "https://image.tmdb.org/t/p/w780"
DOWNLOAD_TIMEOUT = 15
# What the poster of a movie may weigh: a cover, not a wallpaper.
MAX_COVER_BYTES = 10 * 1024 * 1024
# iTunes keeps a short summary in "desc", the whole one in "ldes".
SHORT_SUMMARY = 255
# The kind of video of the iTunes "stik" tag.
STIK_MOVIE = 9
STIK_EPISODE = 10
# The duration of an MP4 may move this much (seconds) once its tags change.
DURATION_MARGIN = 0.5

# Matroska target levels.
COLLECTION = 70
SEASON = 60
EPISODE = 50
MOVIE = 50


class MetadataError(OSError):
    """The information could not be written; the video is as it was."""


@dataclass
class VideoInfo:
    """What S.O.K writes into a video: a movie, or an episode of a series."""

    title: str
    year: Optional[int] = None
    # "2021-10-22" when the service gives the day.
    date: Optional[str] = None
    directors: List[str] = field(default_factory=list)
    genres: List[str] = field(default_factory=list)
    summary: str = ""
    # An episode: the series is its title, the episode has its own.
    series: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    episode_title: str = ""
    # The poster: an image file on the disk.
    cover: Optional[str] = None

    @property
    def is_episode(self) -> bool:
        return self.series is not None

    def display_title(self) -> str:
        """The title of the file: "Dune", or "Severance - S01E02 - Half Loop"."""
        if not self.is_episode:
            return self.title
        code = ""
        if self.season is not None and self.episode is not None:
            code = f"S{self.season:02d}E{self.episode:02d}"
        parts = [self.series or self.title, code, self.episode_title]
        return " - ".join(part for part in parts if part)

    def fields(self) -> List[str]:
        """The information it holds, in the order the history shows them."""
        names = ["title"]
        if self.is_episode:
            names += [
                name
                for name, value in (
                    ("season", self.season),
                    ("episode", self.episode),
                    ("episode_title", self.episode_title),
                )
                if value not in (None, "")
            ]
        else:
            names += [
                name
                for name, value in (
                    ("year", self.date or self.year),
                    ("director", self.directors),
                    ("genres", self.genres),
                    ("summary", self.summary),
                )
                if value
            ]
        if self.cover:
            names.append("cover")
        return names


def writable(path: str) -> bool:
    """Whether S.O.K can write the information of a video: an MKV with
    mkvpropedit, or an MP4."""
    extension = os.path.splitext(path)[1].lower()
    if extension == MKV:
        return mkvpropedit_path() is not None
    return extension in MP4_EXTENSIONS


def write_metadata(path: str, info: VideoInfo) -> List[str]:
    """Write the information of a movie or an episode into its video.

    Args:
        path: The video: an MKV or an MP4.
        info: What to write.

    Returns:
        The fields written (VideoInfo.fields); empty for a format that has
        none (AVI, TS).

    Raises:
        MetadataError: The tool is missing, failed, or the video does not
            read as expected afterwards.
    """
    extension = os.path.splitext(path)[1].lower()
    if extension == MKV:
        _write_mkv(path, info)
    elif extension in MP4_EXTENSIONS:
        _write_mp4(path, info)
    else:
        return []
    return info.fields()


# ------------------------------------------------------------------ Poster


def cover_url(path: Optional[str]) -> Optional[str]:
    """The URL of the poster of a search result, at the size of a cover."""
    if not path:
        return None
    if path.startswith("//"):
        return f"https:{path}"
    if path.startswith("/"):
        return f"{TMDB_COVER_BASE}{path}"
    return path


def _image_kind(data: bytes) -> Optional[str]:
    """ "jpg" or "png" from the first bytes of an image, None otherwise."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


def download_cover(poster_path: Optional[str], folder: str) -> Optional[str]:
    """Download the poster of a search result into a folder.

    Returns:
        The image file, None without a poster or when it fails: the video
        then gets its information without its poster.
    """
    url = cover_url(poster_path)
    if not url:
        return None
    try:
        response = requests.get(url, timeout=DOWNLOAD_TIMEOUT)
        response.raise_for_status()
        data = response.content
    except requests.RequestException as exc:
        logger.warning("Poster %s not downloaded: %s", url, exc)
        return None
    kind = _image_kind(data)
    if kind is None or len(data) > MAX_COVER_BYTES:
        logger.warning("Poster %s is not a JPEG or PNG image", url)
        return None
    target = os.path.join(folder, f"{hashlib.sha1(url.encode()).hexdigest()}.{kind}")
    with open(target, "wb") as handle:
        handle.write(data)
    return target


# ------------------------------------------------------------------ MKV


def _simple(name: str, value: Any) -> str:
    return f"<Simple><Name>{name}</Name><String>{escape(str(value))}</String></Simple>"


def _tag(level: int, simples: List[str]) -> str:
    if not simples:
        return ""
    return (
        f"<Tag><Targets><TargetTypeValue>{level}</TargetTypeValue></Targets>"
        + "".join(simples)
        + "</Tag>"
    )


def mkv_tags(info: VideoInfo) -> str:
    """The global tags of an MKV, as the XML mkvpropedit reads."""
    tags: List[str] = []
    if info.is_episode:
        tags.append(_tag(COLLECTION, [_simple("TITLE", info.series)]))
        if info.season is not None:
            tags.append(_tag(SEASON, [_simple("PART_NUMBER", info.season)]))
        episode = []
        if info.episode_title:
            episode.append(_simple("TITLE", info.episode_title))
        if info.episode is not None:
            episode.append(_simple("PART_NUMBER", info.episode))
        tags.append(_tag(EPISODE, episode))
    else:
        simples = [_simple("TITLE", info.title)]
        if info.date or info.year:
            simples.append(_simple("DATE_RELEASED", info.date or info.year))
        simples += [_simple("DIRECTOR", name) for name in info.directors]
        simples += [_simple("GENRE", name) for name in info.genres]
        if info.summary:
            simples.append(_simple("SUMMARY", info.summary))
        tags.append(_tag(MOVIE, simples))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<Tags>' + "".join(tags) + "</Tags>\n"
    )


def _identify(path: str) -> Dict[str, Any]:
    """What mkvmerge reads of an MKV, {} when it cannot."""
    program = mkvmerge_path()
    if program is None:
        return {}
    try:
        result = subprocess.run(
            [program, "--identification-format", "json", "--identify", path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
            check=False,
        )
        info = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.warning("Cannot read %s: %s", path, exc)
        return {}
    return info if isinstance(info, dict) else {}


def _covers(identified: Dict[str, Any]) -> List[str]:
    """The names of the poster attachments of an MKV: cover.jpg, cover.png."""
    return [
        str(attachment.get("file_name"))
        for attachment in identified.get("attachments") or []
        if os.path.splitext(str(attachment.get("file_name") or ""))[0].lower()
        == COVER_NAME
    ]


def _write_mkv(path: str, info: VideoInfo) -> None:
    program = mkvpropedit_path()
    if program is None:
        raise MetadataError(
            "Information not written: mkvpropedit (MKVToolNix) is not installed"
        )
    before = _identify(path)
    with tempfile.TemporaryDirectory(prefix="sok-tags-") as folder:
        tags = os.path.join(folder, "tags.xml")
        with open(tags, "w", encoding="utf-8") as handle:
            handle.write(mkv_tags(info))
        command = [
            program,
            "--quiet",
            path,
            "--edit",
            "info",
            "--set",
            f"title={info.display_title()}",
            "--tags",
            f"global:{tags}",
        ]
        if info.cover:
            # The old poster goes: the new one takes its name.
            for name in _covers(before):
                command += ["--delete-attachment", f"name:{name}"]
            kind = os.path.splitext(info.cover)[1].lstrip(".").lower()
            command += [
                "--attachment-name",
                f"{COVER_NAME}.{kind}",
                "--attachment-mime-type",
                "image/png" if kind == "png" else "image/jpeg",
                "--add-attachment",
                info.cover,
            ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MetadataError(f"Information not written: {exc}") from exc
    # mkvpropedit: 0 done, 1 done with warnings, 2 failed.
    if result.returncode > 1:
        message = (result.stdout or result.stderr).strip().splitlines()
        raise MetadataError(
            "Information not written: "
            + (message[-1] if message else f"mkvpropedit stopped ({result.returncode})")
        )
    _check_mkv(path, info, before)


def _check_mkv(path: str, info: VideoInfo, before: Dict[str, Any]) -> None:
    """Raises MetadataError when the MKV does not read as written."""
    after = _identify(path)
    if not after:
        if not before:
            # Without mkvmerge nothing can be read again: mkvpropedit said yes.
            return
        raise MetadataError("Information not written: the video cannot be read")
    tracks = [t.get("type") for t in after.get("tracks") or []]
    if before and tracks != [t.get("type") for t in before.get("tracks") or []]:
        raise MetadataError("Information not written: the video does not read the same")
    title = ((after.get("container") or {}).get("properties") or {}).get("title")
    if title != info.display_title():
        raise MetadataError("Information not written: the video has not its title")
    if info.cover and not _covers(after):
        raise MetadataError("Information not written: the video has not its poster")


# ------------------------------------------------------------------ MP4


def _write_mp4(path: str, info: VideoInfo) -> None:
    from mutagen import MutagenError
    from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm

    try:
        video = MP4(path)
        length = getattr(video.info, "length", 0) or 0
        if video.tags is None:
            video.add_tags()
        tags = video.tags
        assert tags is not None
        tags["©nam"] = [info.episode_title or info.title]
        if info.is_episode:
            tags["stik"] = [STIK_EPISODE]
            tags["tvsh"] = [info.series or info.title]
            if info.season is not None:
                tags["tvsn"] = [info.season]
            if info.episode is not None:
                tags["tves"] = [info.episode]
            if info.season is not None and info.episode is not None:
                tags["tven"] = [f"S{info.season:02d}E{info.episode:02d}"]
        else:
            tags["stik"] = [STIK_MOVIE]
            if info.date or info.year:
                tags["©day"] = [str(info.date or info.year)]
            if info.genres:
                tags["©gen"] = list(info.genres)
            if info.summary:
                tags["desc"] = [info.summary[:SHORT_SUMMARY]]
                tags["ldes"] = [info.summary]
            if info.directors:
                # Where iTunes and the Apple TV app read the director.
                movi = plistlib.dumps(
                    {"directors": [{"name": name} for name in info.directors]}
                )
                tags["----:com.apple.iTunes:iTunMOVI"] = [MP4FreeForm(movi)]
        if info.cover:
            with open(info.cover, "rb") as handle:
                data = handle.read()
            kind = (
                MP4Cover.FORMAT_PNG
                if info.cover.lower().endswith(".png")
                else MP4Cover.FORMAT_JPEG
            )
            tags["covr"] = [MP4Cover(data, imageformat=kind)]
        video.save()
    except (MutagenError, OSError, ValueError) as exc:
        raise MetadataError(f"Information not written: {exc}") from exc
    _check_mp4(path, info, length)


def _check_mp4(path: str, info: VideoInfo, length: float) -> None:
    """Raises MetadataError when the MP4 does not read as written."""
    from mutagen import MutagenError
    from mutagen.mp4 import MP4

    try:
        video = MP4(path)
    except (MutagenError, OSError) as exc:
        raise MetadataError(
            f"Information not written: the video cannot be read: {exc}"
        ) from exc
    after = getattr(video.info, "length", 0) or 0
    if abs(after - length) > DURATION_MARGIN:
        raise MetadataError("Information not written: the video does not read the same")
    title = video.tags.get("©nam") if video.tags is not None else None
    if title != [info.episode_title or info.title]:
        raise MetadataError("Information not written: the video has not its title")
