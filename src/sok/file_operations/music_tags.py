"""The information S.O.K writes into the music tracks it sorts (the tags).

An album found online gives each of its tracks the artist, the album, the
title, the numbers of the track and of the disc with their totals, the
year, one genre, the cover and, from MusicBrainz, its identifiers. Five
formats: MP3 (ID3), FLAC, M4A, OGG and Opus (with mutagen).

By default only the empty fields are filled; "replace" also changes the
ones the track has. A field the service does not give is never touched,
and a cover the track has is kept: only a track without one gets the
cover of the album, at the size the service serves (about 1000 px).

What a track had before is kept in the history (Move.tags_before), so that
undoing the sort also puts back its old tags (restore_tags).
"""

import base64
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import requests
from mutagen import File, MutagenError
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover

logger = logging.getLogger(__name__)

# The fields, in the order the scene shows them. The numbers are "n/total".
TEXT_FIELDS = (
    "artist",
    "albumartist",
    "album",
    "title",
    "tracknumber",
    "discnumber",
    "date",
    "genre",
    "musicbrainz_albumid",
    "musicbrainz_albumartistid",
    "musicbrainz_artistid",
    "musicbrainz_releasegroupid",
    "musicbrainz_trackid",
)
NUMBERS = ("tracknumber", "discnumber")
# The name of the cover in the lists of fields written.
COVER = "cover"

# The extensions S.O.K writes into.
TAGGED_EXTENSIONS = (".mp3", ".flac", ".m4a", ".ogg", ".opus")

# Vorbis comments (FLAC, OGG, Opus) keep the totals in fields of their own.
_VORBIS_TOTALS = {
    "tracknumber": ("tracktotal", "totaltracks"),
    "discnumber": ("disctotal", "totaldiscs"),
}
COVER_TIMEOUT = 20
# The cover a track gets: a larger image is not embedded (cover.jpg, from
# "Download posters", keeps the full size).
MAX_COVER_BYTES = 2 * 1024 * 1024
# Front cover, in the picture types of ID3 and FLAC.
_FRONT = 3


class TagsError(OSError):
    """A track whose tags could not be read or written."""


@dataclass
class Cover:
    """An image to embed: its bytes and its type."""

    data: bytes
    mime: str = "image/jpeg"


@dataclass
class TrackTags:
    """What a track holds: its text fields ("n/total" numbers) and whether it
    has a cover."""

    values: Dict[str, str] = field(default_factory=dict)
    cover: bool = False


def supported(path: str) -> bool:
    """Whether S.O.K writes into a file of this extension."""
    return path.lower().endswith(TAGGED_EXTENSIONS)


# ----------------------------------------------------------------- Numbers


def split_number(value: Optional[str]) -> Tuple[str, str]:
    """("5", "13") from "5/13"; ("5", "") from "5"; ("", "") from nothing."""
    text = (value or "").strip()
    number, _, total = text.partition("/")
    number = number.strip()
    total = total.strip()
    number = str(int(number)) if number.isdigit() else ""
    total = str(int(total)) if total.isdigit() else ""
    return number, total


def join_number(number: str, total: str) -> str:
    if not number:
        return ""
    return f"{number}/{total}" if total else number


# -------------------------------------------------------------------- Plan


def plan_tags(
    current: Dict[str, str], wanted: Dict[str, str], replace: bool
) -> Dict[str, str]:
    """The fields to write: those of wanted that change the track.

    Without replace, only the empty fields are filled; a number without its
    total gets the total. A field wanted does not give stays as it is.

    Args:
        current: The fields the track has (read_tags).
        wanted: The fields the album found online gives.
        replace: Whether the fields the track has change too.
    """
    out: Dict[str, str] = {}
    for key, value in wanted.items():
        if not value:
            continue
        cur = (current.get(key) or "").strip()
        if key in NUMBERS:
            number, total = split_number(cur)
            new_number, new_total = split_number(value)
            if replace:
                new = join_number(new_number or number, new_total or total)
            else:
                new = join_number(number or new_number, total or new_total)
        elif key == "date":
            # "2013-05-17" already says the year 2013.
            if cur and (not replace or cur[:4] == value[:4]):
                new = cur
            else:
                new = value
        else:
            new = value if replace or not cur else cur
        if new and new != cur:
            out[key] = new
    return out


# -------------------------------------------------------------------- Read


def _first(values: Any) -> str:
    if isinstance(values, list):
        values = values[0] if values else ""
    return str(values or "").strip()


def _open_easy(path: str) -> Any:
    try:
        audio = File(path, easy=True)
    except (MutagenError, OSError, ValueError) as exc:
        raise TagsError(f"Cannot read {path}: {exc}") from exc
    if audio is None:
        raise TagsError(f"Not an audio file S.O.K can tag: {path}")
    return audio


def _vorbis(audio: Any) -> bool:
    """Whether the tags are Vorbis comments (FLAC, OGG, Opus)."""
    return type(audio).__name__ in ("FLAC", "OggVorbis", "OggOpus")


def read_tags(path: str) -> TrackTags:
    """The text fields and the cover of a track.

    Raises:
        TagsError: The file cannot be read.
    """
    audio = _open_easy(path)
    tags = audio.tags or {}
    values: Dict[str, str] = {}
    for key in TEXT_FIELDS:
        try:
            value = _first(tags.get(key))
        except (KeyError, ValueError):
            value = ""
        if key in NUMBERS:
            number, total = split_number(value)
            if _vorbis(audio) and not total:
                for name in _VORBIS_TOTALS[key]:
                    total = split_number(_first(tags.get(name)))[0]
                    if total:
                        break
            value = join_number(number, total)
        if value:
            values[key] = value
    return TrackTags(values, _has_cover(path, audio))


def _has_cover(path: str, audio: Any) -> bool:
    kind = type(audio).__name__
    try:
        if kind == "EasyMP3":
            try:
                return bool(ID3(path).getall("APIC"))
            except ID3NoHeaderError:
                return False
        if kind == "FLAC":
            return bool(FLAC(path).pictures)
        if kind == "EasyMP4":
            mp4_tags = MP4(path).tags
            return mp4_tags is not None and bool(mp4_tags.get("covr"))
        if kind in ("OggVorbis", "OggOpus"):
            return bool((audio.tags or {}).get("metadata_block_picture"))
    except (MutagenError, OSError, ValueError) as exc:
        logger.info("Cover of %s not read: %s", path, exc)
    return False


# ------------------------------------------------------------------- Write


def _set(audio: Any, key: str, value: Optional[str]) -> bool:
    """Set (or remove, value None) one field; False when the format has no
    such field (an M4A has no release group)."""
    tags = audio.tags
    vorbis = _vorbis(audio)
    try:
        if key in NUMBERS and vorbis:
            for name in _VORBIS_TOTALS[key]:
                if name in tags:
                    del tags[name]
            number, total = split_number(value)
            if number:
                tags[key] = number
                if total:
                    tags[_VORBIS_TOTALS[key][0]] = total
            elif key in tags:
                del tags[key]
            return True
        if value is None or value == "":
            if key in tags:
                del tags[key]
        else:
            tags[key] = value
        return True
    except (KeyError, ValueError) as exc:
        logger.debug("No %s in %s: %s", key, type(audio).__name__, exc)
        return False


def write_tags(
    path: str, values: Dict[str, str], cover: Optional[Cover] = None
) -> Tuple[List[str], Dict[str, Optional[str]]]:
    """Write fields (from plan_tags) and a cover into a track.

    The cover is written only when the track has none.

    Returns:
        The fields written (with "cover"), and what they were before, for
        restore_tags: None for a field the track did not have.

    Raises:
        TagsError: The file cannot be read or written.
    """
    current = read_tags(path)
    audio = _open_easy(path)
    if audio.tags is None:
        audio.add_tags()
    written: List[str] = []
    before: Dict[str, Optional[str]] = {}
    for key, value in values.items():
        if key not in TEXT_FIELDS:
            continue
        if _set(audio, key, value):
            written.append(key)
            before[key] = current.values.get(key)
    try:
        if written:
            audio.save()
        if cover is not None and not current.cover:
            _embed(path, audio, cover)
            written.append(COVER)
            before[COVER] = None
    except (MutagenError, OSError, ValueError) as exc:
        raise TagsError(f"Cannot write into {path}: {exc}") from exc
    return written, before


def _embed(path: str, audio: Any, cover: Cover) -> None:
    kind = type(audio).__name__
    if kind == "EasyMP3":
        try:
            id3 = ID3(path)
        except ID3NoHeaderError:
            id3 = ID3()
        id3.add(
            APIC(encoding=3, mime=cover.mime, type=_FRONT, desc="", data=cover.data)
        )
        id3.save(path)
    elif kind == "FLAC":
        flac = FLAC(path)
        flac.add_picture(_picture(cover))
        flac.save()
    elif kind == "EasyMP4":
        mp4 = MP4(path)
        if mp4.tags is None:
            mp4.add_tags()
        mp4_tags = mp4.tags
        if mp4_tags is None:
            raise ValueError("No tags in the M4A")
        kind_of = (
            MP4Cover.FORMAT_PNG if cover.mime == "image/png" else MP4Cover.FORMAT_JPEG
        )
        mp4_tags["covr"] = [MP4Cover(cover.data, imageformat=kind_of)]
        mp4.save()
    elif kind in ("OggVorbis", "OggOpus"):
        data = base64.b64encode(_picture(cover).write()).decode("ascii")
        audio.tags["metadata_block_picture"] = [data]
        audio.save()


def _picture(cover: Cover) -> Picture:
    picture = Picture()
    picture.type = _FRONT
    picture.mime = cover.mime
    picture.data = cover.data
    return picture


def _remove_cover(path: str) -> None:
    audio = _open_easy(path)
    kind = type(audio).__name__
    if kind == "EasyMP3":
        try:
            id3 = ID3(path)
        except ID3NoHeaderError:
            return
        id3.delall("APIC")
        id3.save(path)
    elif kind == "FLAC":
        flac = FLAC(path)
        flac.clear_pictures()
        flac.save()
    elif kind == "EasyMP4":
        mp4 = MP4(path)
        if mp4.tags is not None and "covr" in mp4.tags:
            del mp4.tags["covr"]
            mp4.save()
    elif kind in ("OggVorbis", "OggOpus"):
        if audio.tags and "metadata_block_picture" in audio.tags:
            del audio.tags["metadata_block_picture"]
            audio.save()


def restore_tags(path: str, before: Dict[str, Optional[str]]) -> None:
    """Put back the fields a sort wrote (write_tags gave before).

    Raises:
        TagsError: The file cannot be read or written.
    """
    try:
        audio = _open_easy(path)
        if audio.tags is None:
            audio.add_tags()
        changed = False
        for key, value in before.items():
            if key in TEXT_FIELDS:
                changed = _set(audio, key, value) or changed
        if changed:
            audio.save()
        if COVER in before and before[COVER] is None:
            _remove_cover(path)
    except (MutagenError, OSError, ValueError) as exc:
        raise TagsError(f"Cannot put back the tags of {path}: {exc}") from exc


# ------------------------------------------------------------------- Cover


def embed_url(url: Optional[str]) -> Optional[str]:
    """The URL of the cover a track gets: the Cover Art Archive serves 1200
    px instead of the 500 px of the scene; Deezer's "cover_xl" is 1000 px
    and Spotify's largest 640 px."""
    if not url:
        return None
    return re.sub(r"/front-(250|500)$", "/front-1200", url)


def download_cover(url: Optional[str]) -> Optional[Cover]:
    """The cover at url, or None when it fails or is too large."""
    url = embed_url(url)
    if not url:
        return None
    try:
        response = requests.get(url, timeout=COVER_TIMEOUT)
        response.raise_for_status()
    except requests.RequestException as exc:
        logger.warning("Cover download failed for %s: %s", url, exc)
        return None
    mime = response.headers.get("Content-Type", "").split(";")[0].strip()
    if mime not in ("image/jpeg", "image/png"):
        logger.warning("Not a JPEG or PNG cover: %s (%s)", url, mime)
        return None
    if len(response.content) > MAX_COVER_BYTES:
        logger.info("Cover too large to embed: %s", url)
        return None
    return Cover(response.content, mime)
