"""What a sort writes into each music track, from the album found online.

The album's details (one request to the music service per album, made
before the files move) give its tracks: each file is matched to one of
them by its title, else by its disc and number (from its tags, else its
name), and gets its fields (music_tags.py). A file matched to no track gets
the fields of the album only, and keeps its title and number.

Never with hard links: the file is the one of the torrent, it must not
change.
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from sok.core.batch import normalize_title
from sok.core.history import Journal
from sok.file_operations.music_tags import (
    Cover,
    TagsError,
    TrackTags,
    download_cover,
    plan_tags,
    read_tags,
    split_number,
    supported,
    write_tags,
)
from sok.media.music.album import Album
from sok.media.music.track import Track

logger = logging.getLogger(__name__)


def _year(value: Any) -> str:
    text = str(value or "")
    return text[:4] if text[:4].isdigit() else ""


def album_fields(item: Any, details: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """The fields of an album, the same for each of its tracks."""
    details = details or {}
    artist = details.get("artist") or getattr(item, "artist", "") or ""
    year = _year(details.get("release_date")) or _year(getattr(item, "year", None))
    genres = details.get("genres") or []
    fields = {
        "albumartist": artist,
        "album": details.get("title") or getattr(item, "title", "") or "",
        "date": year,
        "genre": str(genres[0]) if genres else (getattr(item, "genre", "") or ""),
    }
    if details.get("source") == "musicbrainz":
        fields["musicbrainz_albumid"] = details.get("id") or ""
        fields["musicbrainz_albumartistid"] = details.get("artist_id") or ""
        fields["musicbrainz_releasegroupid"] = details.get("release_group_id") or ""
    return {key: str(value) for key, value in fields.items() if value}


def _number(value: Any) -> int:
    number = split_number(str(value or ""))[0]
    return int(number) if number else 0


def match_track(
    tracks: List[Dict[str, Any]], tags: Dict[str, str], name_info: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """The track of the album a file is: the only one with its title, else
    the one with its disc and number. None when neither tells.

    Args:
        tracks: The tracks of the album's details ({disc, number, title}).
        tags: The fields the file has (read_tags).
        name_info: What its name says ({"title", "track_number"}).
    """
    title = normalize_title(tags.get("title") or name_info.get("title") or "")
    if title:
        same = [t for t in tracks if normalize_title(t.get("title") or "") == title]
        if len(same) == 1:
            return same[0]
    number = _number(tags.get("tracknumber")) or _number(name_info.get("track_number"))
    if not number:
        return None
    disc = _number(tags.get("discnumber")) or 1
    same = [
        t
        for t in tracks
        if _number(t.get("number")) == number and (_number(t.get("disc")) or 1) == disc
    ]
    return same[0] if len(same) == 1 else None


def track_fields(
    tracks: List[Dict[str, Any]], track: Dict[str, Any], source: Optional[str]
) -> Dict[str, str]:
    """The fields of one track of the album: title, artist and numbers."""
    disc = _number(track.get("disc")) or 1
    on_disc = [t for t in tracks if (_number(t.get("disc")) or 1) == disc]
    discs = max((_number(t.get("disc")) or 1 for t in tracks), default=1)
    number = _number(track.get("number"))
    fields = {
        "title": str(track.get("title") or ""),
        "artist": str(track.get("artist") or ""),
        "tracknumber": f"{number}/{len(on_disc)}" if number else "",
        "discnumber": f"{disc}/{discs}",
    }
    if source == "musicbrainz":
        fields["musicbrainz_trackid"] = str(track.get("recording_id") or "")
        fields["musicbrainz_artistid"] = str(track.get("artist_id") or "")
    return {key: value for key, value in fields.items() if value}


def wanted_fields(
    item: Any,
    details: Optional[Dict[str, Any]],
    tags: Dict[str, str],
    name_info: Dict[str, Any],
) -> Dict[str, str]:
    """All the fields a file of item should have."""
    if isinstance(item, Track):
        number = getattr(item, "track_number", 0) or 0
        fields = {
            "title": item.title or "",
            "artist": item.artist or "",
            "album": item.album or "",
            "tracknumber": str(number) if number else "",
            "date": _year(getattr(item, "year", None)),
        }
        return {key: value for key, value in fields.items() if value}
    fields = album_fields(item, details)
    tracks = (details or {}).get("tracks") or []
    track = match_track(tracks, tags, name_info) if tracks else None
    if track is not None:
        fields.update(track_fields(tracks, track, (details or {}).get("source")))
    elif fields.get("albumartist"):
        fields["artist"] = fields["albumartist"]
    return fields


def final_tags(
    files: Iterable[str],
    item: Any,
    details: Optional[Dict[str, Any]],
    replace: bool,
    name_info: Callable[[str], Dict[str, Any]],
) -> Dict[str, Dict[str, str]]:
    """The title and number each track of an album has once its tags are
    written, by path: what it has, or what the sort writes (plan_tags). Its
    name follows them, so that the name and the tags say the same thing. A
    track that cannot be read is left out: it keeps the name it would get.
    """
    found: Dict[str, Dict[str, str]] = {}
    if not isinstance(item, Album):
        return found
    for path in files:
        if not supported(path):
            continue
        try:
            current = read_tags(path)
        except TagsError:
            continue
        wanted = wanted_fields(
            item, details, current.values, name_info(Path(path).name)
        )
        after = {**current.values, **plan_tags(current.values, wanted, replace)}
        fields = {key: after[key] for key in ("title", "tracknumber") if after.get(key)}
        if fields:
            found[path] = fields
    return found


class AlbumTagger:
    """Writes the tags of the tracks of one sort, the covers downloaded once.

    Args:
        details: The details of each album item, by id(item).
        replace: Whether the fields a track has change too.
        name_info: Reads a file name, without its folder ({"title",
            "track_number"}).
        cover_of: The cover of a URL (download_cover by default).
    """

    def __init__(
        self,
        details: Dict[int, Dict[str, Any]],
        replace: bool,
        name_info: Callable[[str], Dict[str, Any]],
        cover_of: Optional[Callable[[Optional[str]], Optional[Cover]]] = None,
    ) -> None:
        self._details = details
        self._replace = replace
        self._name_info = name_info
        self._cover_of = cover_of or (lambda url: download_cover(url))
        self._covers: Dict[str, Optional[Cover]] = {}
        # The tracks whose tags could not be written: {"file", "warning"}.
        self.warnings: List[Dict[str, str]] = []

    def _cover(self, item: Any, details: Optional[Dict[str, Any]]) -> Optional[Cover]:
        url = (details or {}).get("poster_path") or getattr(item, "poster_url", None)
        if not url:
            return None
        if url not in self._covers:
            self._covers[url] = self._cover_of(url)
        return self._covers[url]

    def name_tracks(self, mappings: Iterable[Tuple[Any, Any]]) -> None:
        """Before the files move: each album learns the title and number its
        tracks get (final_tags), for their names to follow."""
        files: Dict[int, List[str]] = {}
        items: Dict[int, Any] = {}
        for file, item in mappings:
            if isinstance(item, Album):
                files.setdefault(id(item), []).append(str(file))
                items[id(item)] = item
        for key, item in items.items():
            item.final_tags.update(
                final_tags(
                    files[key],
                    item,
                    self._details.get(key),
                    self._replace,
                    self._name_info,
                )
            )

    def write(
        self,
        moved: Iterable[Dict[str, Any]],
        item_of: Dict[str, Any],
        journal: Optional[Journal],
    ) -> int:
        """Write into each track moved; one that fails stays sorted, with
        its warning. Returns the number of tracks written into."""
        moves = {move.target: move for move in journal.moves} if journal else {}
        count = 0
        for entry in moved:
            source, target = str(entry["from"]), str(entry["to"])
            item = item_of.get(source)
            if not isinstance(item, (Album, Track)) or not supported(target):
                continue
            details = self._details.get(id(item))
            move = moves.get(target)
            try:
                current = read_tags(target)
                wanted = wanted_fields(
                    item, details, current.values, self._name_info(Path(source).name)
                )
                values = plan_tags(current.values, wanted, self._replace)
                cover = self._cover(item, details)
                if not values and (cover is None or current.cover):
                    continue
                written, before = write_tags(target, values, cover)
            except TagsError as exc:
                logger.warning("%s", exc)
                self.warnings.append({"file": source, "warning": str(exc)})
                if move is not None:
                    move.tags_error = str(exc)
                continue
            if written:
                count += 1
                if move is not None:
                    move.tags = written
                    move.tags_before = before
        return count


async def fetch_details(
    get_details: Callable[[str], Any], items: Iterable[Any]
) -> Dict[int, Dict[str, Any]]:
    """The details of each album, by id(item); an album whose details fail
    gets the fields of its search result only.

    Args:
        get_details: Coroutine giving the details of an album id.
        items: The media items of the sort.
    """
    found: Dict[int, Dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, Album) or id(item) in found:
            continue
        album_id = getattr(item, "id", None)
        if not album_id:
            continue
        try:
            details = await get_details(str(album_id))
        except Exception as exc:  # noqa: BLE001 - the tracks sort anyway
            logger.warning("Details failed for album %s: %s", album_id, exc)
            continue
        if isinstance(details, dict) and details:
            found[id(item)] = details
    return found


@dataclass
class TrackPreview:
    """What a sort would write into one track: what it has (None when it
    cannot be read) and the fields that would change."""

    path: str
    current: Optional[TrackTags]
    changes: Dict[str, str] = field(default_factory=dict)
    cover: bool = False


def preview_tags(
    files: Iterable[str],
    item: Any,
    details: Optional[Dict[str, Any]],
    replace: bool,
    name_info: Callable[[str], Dict[str, Any]],
    cover: bool,
) -> List[TrackPreview]:
    """What a sort of these files would write, for the scene: read only.

    Args:
        files: The tracks of the item.
        item: Their Album or Track.
        details: The details of the album, if fetched.
        replace: Whether the fields a track has change too.
        name_info: Reads a file name, without its folder.
        cover: Whether the album has a cover to embed.
    """
    previews = []
    for path in files:
        if not supported(path):
            continue
        try:
            current = read_tags(path)
        except TagsError:
            previews.append(TrackPreview(path, None))
            continue
        wanted = wanted_fields(
            item, details, current.values, name_info(Path(path).name)
        )
        previews.append(
            TrackPreview(
                path,
                current,
                plan_tags(current.values, wanted, replace),
                cover and not current.cover,
            )
        )
    return previews
