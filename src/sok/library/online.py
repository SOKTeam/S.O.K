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
"""The online part of the check: what the series and albums of the library lack.

check_online() looks up the series and albums that check_library() listed,
and adds to its report:

- MISSING_EPISODES: aired episodes of a series (TMDB), only in the seasons
  the library holds at least one episode of; season 0 (specials) is left out;
- MISSING_TRACKS: tracks of an album (Deezer, then MusicBrainz).

It reports only what it is sure of. A series is looked up only when TMDB
knows one series of that title (and year, when the folder gives one), or
when the folder name holds its TMDB id. An album only when its artist and
title match, and every edition the service knows has the same number of
tracks: a deluxe edition with bonus tracks would make up missing tracks.

The answers of the services are kept in a cache file of the data folder:
a series still airing is asked again after a day, an ended series or an
album after 90 days, so that the next check asks almost nothing.

When a service refuses more requests (its quota) or cannot be reached, the
check of that media type stops there: what was found is kept, and the
report says the check is partial (`report.online`).
"""

import asyncio
import json
import logging
import os
import re
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Tuple

from sok.core.batch import normalize_title
from sok.core.exceptions import (
    APIAuthenticationError,
    APIConnectionError,
    APIError,
    APINotFoundError,
    APIRateLimitError,
    APITimeoutError,
)
from sok.library.choices import CHOICES_FILE, LibraryChoices
from sok.library.report import (
    BOOKS,
    MISSING_EPISODES,
    MOVIES,
    MISSING_TRACKS,
    MUSIC,
    NOT_COMPARED,
    ONLINE_DONE,
    ONLINE_ERROR,
    ONLINE_NO_KEY,
    ONLINE_OFFLINE,
    ONLINE_QUOTA,
    TV,
    UNIDENTIFIED,
    UNIDENTIFIED_EDITIONS,
    UNIDENTIFIED_OTHER_TRACKS,
    UNIDENTIFIED_SEVERAL,
    UNIDENTIFIED_UNKNOWN,
    AlbumItem,
    Finding,
    LibraryReport,
    SeriesItem,
)

logger = logging.getLogger(__name__)

CACHE_FILE = "library-cache.json"
DAY = 86400.0
# How long an answer is kept, in days.
KEEP_AIRING = 1
KEEP_DONE = 90
KEEP_SEARCH = 30
KEEP_NOT_FOUND = 7
# The TMDB statuses of a series that still gets episodes.
AIRING = {"returning series", "in production", "planned", "pilot"}
MUSIC_SOURCES = ("deezer", "musicbrainz")
BOOK_SOURCES = ("google_books", "openlibrary")
# The episode orders of TVDB tried when TMDB numbers a season otherwise.
TVDB_ORDERS = ("default", "absolute")
# The candidates an UNIDENTIFIED finding offers.
CANDIDATES = 8
# Requests sent at once to one service.
PARALLEL = 6

# "(Remastered)", "[Deluxe]", " - Radio Edit": what an edition adds to a title.
EDITION = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]|\s+-\s+.*$")


class LookupCache:
    """The answers of the services, kept in a JSON file between checks."""

    def __init__(self, path: Optional[Path]):
        """Read the cache file. A missing or broken file starts an empty cache.

        Args:
            path: The cache file, or None to keep nothing on disk.
        """
        self.path = path
        self._entries: Dict[str, Dict[str, Any]] = {}
        if path is None:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                entries = json.load(handle)
            if isinstance(entries, dict):
                self._entries = entries
        except (OSError, ValueError):
            pass

    def get(self, key: str) -> Tuple[bool, Any]:
        """(True, answer) when the answer is known and fresh, else (False, None)."""
        entry = self._entries.get(key)
        if not isinstance(entry, dict):
            return False, None
        if time.time() - entry.get("at", 0) > entry.get("days", 0) * DAY:
            return False, None
        return True, entry.get("data")

    def put(self, key: str, data: Any, days: int) -> None:
        self._entries[key] = {"at": time.time(), "days": days, "data": data}

    def save(self) -> None:
        """Write the fresh answers; the old ones are dropped."""
        if self.path is None:
            return
        now = time.time()
        fresh = {
            key: entry
            for key, entry in self._entries.items()
            if now - entry.get("at", 0) <= entry.get("days", 0) * DAY
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(fresh, out, ensure_ascii=False)
            os.replace(name, self.path)
        except OSError as exc:
            logger.warning("Could not save the library cache: %s", exc)


class Services(Protocol):
    """What check_online() asks the services. ServiceLookup asks the real
    ones; the tests give their own answers.
    """

    def has(self, media_type: str) -> bool:
        """Whether a service of this media type is set up (TMDB needs a key)."""

    def has_tvdb(self) -> bool:
        """Whether TVDB has a key."""

    async def find_series(self, title: str) -> List[Dict[str, Any]]:
        """Series of that title: [{id, name, original_name, year, overview,
        poster}].
        """

    async def series_info(self, tmdb_id: str) -> Dict[str, Any]:
        """{status, tvdb_id, poster, seasons: {"1": episode count}}."""

    async def tvdb_season(
        self, tvdb_id: str, season: int, order: str
    ) -> List[Dict[str, Any]]:
        """Like season_episodes, from TVDB in one of its TVDB_ORDERS."""

    async def season_episodes(self, tmdb_id: str, season: int) -> List[Dict[str, Any]]:
        """[{episode, title, air_date ("2022-02-18" or None)}]."""

    async def find_albums(
        self, source: str, artist: str, album: str
    ) -> List[Dict[str, Any]]:
        """Albums of a source: [{id, title, artist, tracks (count), poster}]."""

    async def album_tracks(self, source: str, album_id: str) -> List[Dict[str, Any]]:
        """[{disc, number, title}]."""

    async def movie_poster(self, title: str, year: Optional[int]) -> Optional[str]:
        """The poster of a movie (a TMDB path), when one movie has that title
        and year."""

    async def book_cover(self, author: str, title: str) -> Optional[str]:
        """The cover of a book (a URL), when a book has that title."""


class ServiceLookup:
    """The real services: TMDB, Deezer and MusicBrainz, as S.O.K set them up."""

    def __init__(self, apis: Dict[str, Any], language: str = "en"):
        self.apis = apis
        self.language = language

    @classmethod
    def from_media_manager(cls, language: str = "en") -> "ServiceLookup":
        from sok.core.media_manager import get_media_manager

        return cls(dict(get_media_manager().apis), language)

    def has(self, media_type: str) -> bool:
        if media_type in (TV, MOVIES):
            return "tmdb" in self.apis
        if media_type == BOOKS:
            return any(source in self.apis for source in BOOK_SOURCES)
        return any(source in self.apis for source in MUSIC_SOURCES)

    def has_tvdb(self) -> bool:
        return "tvdb" in self.apis

    async def find_series(self, title: str) -> List[Dict[str, Any]]:
        raw = await self.apis["tmdb"].search_tv(title, self.language)
        return [
            {
                "id": str(result.get("id")),
                "name": result.get("name") or "",
                "original_name": result.get("original_name") or "",
                "year": _year(result.get("first_air_date")),
                "overview": result.get("overview") or "",
                "poster": result.get("poster_path") or None,
            }
            for result in raw.get("results", [])
        ]

    async def series_info(self, tmdb_id: str) -> Dict[str, Any]:
        raw = await self.apis["tmdb"].get_tv_details(tmdb_id, self.language)
        return {
            "status": raw.get("status") or "",
            "tvdb_id": (raw.get("external_ids") or {}).get("tvdb_id"),
            "poster": raw.get("poster_path") or None,
            "seasons": {
                str(season.get("season_number")): season.get("episode_count") or 0
                for season in raw.get("seasons", [])
            },
        }

    async def season_episodes(self, tmdb_id: str, season: int) -> List[Dict[str, Any]]:
        raw = await self.apis["tmdb"].get_tv_episodes(tmdb_id, season, self.language)
        return [
            {
                "episode": episode.get("episode_number"),
                "title": episode.get("name") or "",
                "air_date": episode.get("air_date") or None,
            }
            for episode in raw
        ]

    async def tvdb_season(
        self, tvdb_id: str, season: int, order: str
    ) -> List[Dict[str, Any]]:
        api = self.apis["tvdb"]
        found: List[Dict[str, Any]] = []
        params: Dict[str, Any] = {"page": 0}
        if order == "default":
            params["season"] = season
        while True:
            data = await api._make_authenticated_request(
                f"series/{tvdb_id}/episodes/{order}", params
            )
            for episode in (data.get("data") or {}).get("episodes") or []:
                if order == "default":
                    number = episode.get("number")
                else:
                    # One run of numbers over the whole series; no specials.
                    if not episode.get("seasonNumber"):
                        continue
                    number = episode.get("absoluteNumber") or episode.get("number")
                if number:
                    found.append(
                        {
                            "episode": number,
                            "title": episode.get("name") or "",
                            "air_date": episode.get("aired") or None,
                        }
                    )
            if not (data.get("links") or {}).get("next") or params["page"] >= 20:
                return found
            params["page"] += 1

    async def find_albums(
        self, source: str, artist: str, album: str
    ) -> List[Dict[str, Any]]:
        if source not in self.apis:
            return []
        if source == "deezer":
            query = f'artist:"{artist}" album:"{album}"'
            data = await self._deezer("search/album", {"q": query, "limit": 50})
            return [
                {
                    "id": str(result.get("id")),
                    "title": result.get("title") or "",
                    "artist": (result.get("artist") or {}).get("name") or "",
                    "tracks": result.get("nb_tracks") or 0,
                    "poster": result.get("cover_big") or result.get("cover") or None,
                }
                for result in data.get("data", [])
            ]
        api = self.apis["musicbrainz"]
        query = f'release:"{_lucene(album)}" AND artist:"{_lucene(artist)}"'
        data = await api._make_request(
            "release",
            {"query": query, "limit": 50, "fmt": "json"},
            headers=api._get_headers(),
        )
        return [
            {
                "id": release.get("id"),
                "title": release.get("title") or "",
                "artist": "".join(
                    credit.get("name", "") + credit.get("joinphrase", "")
                    for credit in release.get("artist-credit", [])
                ),
                "tracks": release.get("track-count") or 0,
                "poster": None,
            }
            for release in data.get("releases", [])
            if (release.get("status") or "Official") == "Official"
        ]

    async def album_tracks(self, source: str, album_id: str) -> List[Dict[str, Any]]:
        if source == "deezer":
            data = await self._deezer(f"album/{album_id}/tracks", {"limit": 300})
            return [
                {
                    "disc": track.get("disk_number") or 1,
                    "number": track.get("track_position"),
                    "title": track.get("title") or "",
                }
                for track in data.get("data", [])
            ]
        api = self.apis["musicbrainz"]
        data = await api._make_request(
            f"release/{album_id}",
            {"inc": "recordings", "fmt": "json"},
            headers=api._get_headers(),
        )
        return [
            {
                "disc": medium.get("position") or 1,
                "number": track.get("position"),
                "title": track.get("title") or "",
            }
            for medium in data.get("media", [])
            for track in medium.get("tracks", [])
        ]

    async def movie_poster(self, title: str, year: Optional[int]) -> Optional[str]:
        raw = await self.apis["tmdb"].search_movie(title, self.language)
        wanted = normalize_title(title)
        same = [
            result
            for result in raw.get("results", [])
            if wanted
            in (
                normalize_title(result.get("title") or ""),
                normalize_title(result.get("original_title") or ""),
            )
            and (year is None or _year(result.get("release_date")) == year)
        ]
        return (same[0].get("poster_path") or None) if len(same) == 1 else None

    async def book_cover(self, author: str, title: str) -> Optional[str]:
        from sok.core.interfaces import ContentType

        # A source that fails (Google Books has a small daily quota) hands
        # over to the next; the error counts only when every one failed.
        failed: Optional[Exception] = None
        answered = False
        for source in BOOK_SOURCES:
            if source not in self.apis:
                continue
            query = f"{title} {author}".strip()
            try:
                raw = await self.apis[source].search(query, ContentType.BOOK)
            except APIError as exc:
                failed = exc
                continue
            answered = True
            wanted = normalize_title(title)
            for result in raw.get("results", []):
                if normalize_title(result.get("title") or "") == wanted:
                    if result.get("image_url"):
                        return result["image_url"]
        if failed is not None and not answered:
            raise failed
        return None

    async def _deezer(self, endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """A Deezer request, with its errors told apart: Deezer answers a
        used quota and a failed connection with the same error type.
        """
        try:
            return await self.apis["deezer"]._make_request(endpoint, params)
        except APIError as exc:
            if type(exc) is not APIError:
                raise
            text = str(exc).lower()
            if "quota" in text:
                raise APIRateLimitError(str(exc), "deezer") from exc
            if "request failed" in text:
                raise APIConnectionError(str(exc), "deezer") from exc
            raise


def _year(value: Any) -> Optional[int]:
    text = str(value or "")
    return int(text[:4]) if text[:4].isdigit() else None


def _lucene(text: str) -> str:
    return re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", text)


def _core(title: str) -> str:
    """A title without what an edition adds: "One More Time (Radio Edit)"."""
    core = normalize_title(EDITION.sub("", title))
    return core or normalize_title(title)


def _state_of(exc: BaseException) -> Optional[str]:
    """What an error of a service means for the rest of the check, or None
    when only this item is unknown.
    """
    if isinstance(exc, APINotFoundError):
        return None
    if isinstance(exc, APIRateLimitError):
        return ONLINE_QUOTA
    if isinstance(exc, APIAuthenticationError):
        return ONLINE_NO_KEY
    if isinstance(exc, (APIConnectionError, APITimeoutError, OSError)):
        return ONLINE_OFFLINE
    return ONLINE_ERROR


class _Run:
    """One media type of an online check: stops at the first refusal."""

    def __init__(self, media_type: str, total: int, progress):
        self.media_type = media_type
        self.state: Optional[str] = None
        self.total = total
        self.done = 0
        self.progress = progress
        self.gate = asyncio.Semaphore(PARALLEL)
        # The poster of each series or album looked up, by its folder.
        self.posters: Dict[str, Optional[str]] = {}

    @property
    def stopped(self) -> bool:
        return self.state is not None

    def fail(self, exc: BaseException) -> bool:
        """Note an error; True when the item alone is unknown."""
        state = _state_of(exc)
        if state is None:
            return True
        if self.state is None:
            logger.warning("Library check of %s stopped: %s", self.media_type, exc)
            self.state = state
        return False

    def step(self) -> None:
        self.done += 1
        if self.progress:
            self.progress(self.media_type, self.done, self.total)


async def _cached(cache: LookupCache, key: str, fetch, keep) -> Any:
    """The answer of the cache, or of the service, then kept `keep(answer)` days."""
    known, data = cache.get(key)
    if known:
        return data
    data = await fetch()
    cache.put(key, data, keep(data))
    return data


def _unidentified(
    item_title: str, media_type: str, folder, reason, query, candidates, **more
):
    return Finding(
        kind=UNIDENTIFIED,
        media_type=media_type,
        title=item_title,
        folder=folder,
        details={
            "reason": reason,
            "query": query,
            "candidates": candidates[:CANDIDATES],
            **more,
        },
    )


async def _series_id(
    item: SeriesItem, services: Services, cache: LookupCache, choices: LibraryChoices
) -> Tuple[Optional[str], Optional[Finding]]:
    """The TMDB id of a series when there is no doubt, else an UNIDENTIFIED
    finding for the user to pick it (once: the choice is kept).
    """
    choice = choices.series(item.name)
    if choice is not None:
        return choice.get("id"), None
    if item.tmdb_id:
        return item.tmdb_id, None
    wanted = normalize_title(item.title)
    if not wanted:
        return None, None
    results = await _cached(
        cache,
        f"tmdb:find:{wanted}",
        lambda: services.find_series(item.title),
        lambda found: KEEP_SEARCH if found else KEEP_NOT_FOUND,
    )
    same = [
        result
        for result in results
        if wanted
        in (normalize_title(result["name"]), normalize_title(result["original_name"]))
    ]
    if item.year is not None:
        same = [result for result in same if result["year"] == item.year]
    if len(same) == 1:
        return same[0]["id"], None
    reason = UNIDENTIFIED_SEVERAL if same else UNIDENTIFIED_UNKNOWN
    return None, _unidentified(
        item.name, TV, item.folder, reason, item.title, same or results
    )


def _keep_series(status: str) -> int:
    return KEEP_AIRING if status.lower() in AIRING else KEEP_DONE


async def _season(
    services: Services,
    cache: LookupCache,
    info: Dict[str, Any],
    tmdb_id: str,
    number: int,
    owned: Set[int],
    keep: int,
    single_season: bool,
) -> Optional[Tuple[str, List[Dict[str, Any]]]]:
    """The episodes of a season numbered as the library numbers them: TMDB,
    else TVDB (its aired order, then its absolute order, which anime often
    follow) when its key is set. None when no service numbers them so.

    The absolute order numbers the episodes over the whole series: it is
    tried only when the library holds one season of the series.
    """
    episodes = await _cached(
        cache,
        f"tmdb:season:{tmdb_id}:{number}",
        lambda: services.season_episodes(tmdb_id, number),
        lambda _: keep,
    )
    if owned <= {episode["episode"] for episode in episodes}:
        return "tmdb", episodes
    tvdb_id = info.get("tvdb_id")
    if not tvdb_id or not services.has_tvdb():
        return None
    for order in TVDB_ORDERS if single_season else TVDB_ORDERS[:1]:
        episodes = await _cached(
            cache,
            f"tvdb:season:{tvdb_id}:{number}:{order}",
            lambda o=order: services.tvdb_season(str(tvdb_id), number, o),
            lambda _: keep,
        )
        if episodes and owned <= {episode["episode"] for episode in episodes}:
            return f"tvdb-{order}", episodes
    return None


async def _missing_episodes(
    item: SeriesItem,
    services: Services,
    cache: LookupCache,
    choices: LibraryChoices,
    today: date,
    run: _Run,
) -> Optional[Finding]:
    tmdb_id, unidentified = await _series_id(item, services, cache, choices)
    if tmdb_id is None or run.stopped:
        return unidentified
    info = await _cached(
        cache,
        f"tmdb:tv:{tmdb_id}",
        lambda: services.series_info(tmdb_id),
        lambda data: _keep_series(data.get("status") or ""),
    )
    run.posters[item.folder or item.name] = info.get("poster")
    keep = _keep_series(info.get("status") or "")
    seasons = []
    missing = []
    not_compared = []
    for number in sorted(item.episodes):
        owned = item.episodes[number]
        count = info.get("seasons", {}).get(str(number), 0)
        # Specials are left out.
        if number == 0 or run.stopped:
            continue
        if count and owned >= set(range(1, count + 1)):
            continue
        found = await _season(
            services,
            cache,
            info,
            tmdb_id,
            number,
            owned,
            keep,
            len([n for n in item.episodes if n]) == 1,
        )
        if found is None:
            # "S01E150" in a season of 24: another numbering, not compared.
            not_compared.append(number)
            continue
        source, episodes = found
        aired = [
            episode
            for episode in episodes
            if episode.get("air_date") and episode["air_date"] <= today.isoformat()
        ]
        lacking = [episode for episode in aired if episode["episode"] not in owned]
        if not lacking:
            continue
        seasons.append(
            {
                "season": number,
                "source": source,
                "aired": len(aired),
                "owned": sorted(owned & {episode["episode"] for episode in aired}),
            }
        )
        missing += [
            {
                "season": number,
                "episode": episode["episode"],
                "title": episode.get("title") or "",
                "air_date": episode["air_date"],
            }
            for episode in lacking
        ]
    details: Dict[str, Any] = {
        "tmdb_id": tmdb_id,
        "seasons": seasons,
        "missing": missing,
    }
    if not_compared:
        details["not_compared"] = not_compared
    if missing:
        kind = MISSING_EPISODES
    elif not_compared:
        kind = NOT_COMPARED
    else:
        return None
    return Finding(
        kind=kind, media_type=TV, title=item.name, folder=item.folder, details=details
    )


def _edition(
    results: List[Dict[str, Any]], artist: str, album: str
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """The album among the search results, and its editions.

    Returns (album, editions) when one track count is shared by all its
    editions, (None, editions) when they differ, (None, []) when the
    service does not know the album.
    """
    wanted_artist, wanted = normalize_title(artist), normalize_title(album)
    editions = [
        result
        for result in results
        if normalize_title(result["artist"]) == wanted_artist
        and _core(result["title"]) == _core(album)
    ]
    exact = [
        result for result in editions if normalize_title(result["title"]) == wanted
    ]
    if not exact:
        return None, []
    if len({result["tracks"] for result in editions}) != 1:
        return None, editions
    return exact[0], editions


async def _missing_tracks(
    item: AlbumItem,
    services: Services,
    cache: LookupCache,
    choices: LibraryChoices,
    run: _Run,
) -> Optional[Finding]:
    title = f"{item.artist} - {item.album}"
    choice = choices.album(item.artist, item.album)
    chosen = choice is not None
    album: Optional[Dict[str, Any]] = None
    editions: List[Dict[str, Any]] = []
    first: List[Dict[str, Any]] = []
    if choice is not None:
        if not choice.get("id"):
            return None  # "None of these": not checked
        source, album = choice["source"], {"id": choice["id"]}
        run.posters[item.folder] = choice.get("poster")
    else:
        for source in MUSIC_SOURCES:
            key = f"{source}:album:{normalize_title(item.artist)}:{normalize_title(item.album)}"
            results = await _cached(
                cache,
                key,
                lambda s=source: services.find_albums(s, item.artist, item.album),
                lambda found: KEEP_DONE if found else KEEP_NOT_FOUND,
            )
            first = first or [dict(r, source=source) for r in results]
            album, editions = _edition(results, item.artist, item.album)
            editions = [dict(edition, source=source) for edition in editions]
            if editions or run.stopped:
                break
    if run.stopped:
        return None
    if album is None:
        reason = UNIDENTIFIED_EDITIONS if editions else UNIDENTIFIED_UNKNOWN
        return _unidentified(
            title,
            MUSIC,
            item.folder,
            reason,
            title,
            editions or first,
            artist=item.artist,
            album=item.album,
        )
    if not chosen:
        run.posters[item.folder] = album.get("poster")
    tracks = await _cached(
        cache,
        f"{source}:tracks:{album['id']}",
        lambda: services.album_tracks(source, album["id"]),
        lambda _: KEEP_DONE,
    )
    cores = {_core(track["title"]) for track in tracks}
    owned = {_core(title) for title in item.titles}
    if not tracks:
        return None
    # A track of the folder that the album lacks: maybe another edition,
    # unless the user picked this one.
    if not chosen and not owned <= cores:
        return _unidentified(
            title,
            MUSIC,
            item.folder,
            UNIDENTIFIED_OTHER_TRACKS,
            title,
            editions,
            artist=item.artist,
            album=item.album,
        )
    missing = [
        {"disc": track["disc"], "number": track["number"], "title": track["title"]}
        for track in tracks
        if _core(track["title"]) not in owned
    ]
    if not missing:
        return None
    return Finding(
        kind=MISSING_TRACKS,
        media_type=MUSIC,
        title=title,
        folder=item.folder,
        details={
            "source": source,
            "album_id": album["id"],
            "total": len(tracks),
            "missing": missing,
        },
    )


async def _run_items(run: _Run, items, look) -> List[Finding]:
    """Look each item up, PARALLEL at a time, until a service refuses."""

    async def one(item) -> Optional[Finding]:
        async with run.gate:
            if run.stopped:
                return None
            try:
                return await look(item)
            except (APIError, OSError, asyncio.TimeoutError) as exc:
                run.fail(exc)
                return None
            except (KeyError, TypeError, ValueError) as exc:
                logger.warning("Unexpected answer for %r: %s", item, exc)
                return None
            finally:
                run.step()

    # A task group: when the progress raises (the check is stopped), the
    # other lookups stop before it goes up.
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(one(item)) for item in items]
    except ExceptionGroup as group_error:
        raise group_error.exceptions[0] from None
    found = [task.result() for task in tasks]
    return [finding for finding in found if finding is not None]


def _named(name: str) -> str:
    """A name without its file extension ("Heat (1995).mkv" → "Heat (1995)")."""
    return re.sub(r"\.[A-Za-z0-9]{2,4}$", "", name)


def _movie_of(finding: Finding) -> Optional[Tuple[str, int]]:
    """The title and year of the movie of a finding, from its proposed name,
    its title or its folder: only when a name has both."""
    from sok.library.checks import _split_name

    names = [Path(finding.target).name] if finding.target else []
    names.append(finding.title)
    if finding.files:
        names.append(Path(finding.files[0].path).parent.name)
    if finding.folder:
        names.append(Path(finding.folder).name)
    for name in names:
        title, year, _ = _split_name(_named(name))
        if title and year:
            return title, year
    return None


def _book_of(finding: Finding) -> Optional[Tuple[str, str]]:
    """The author and title of the book of a finding: "Frank Herbert - Dune
    (1965)", or the title in its author folder."""
    from sok.library.checks import _split_name

    if not finding.files:
        return None
    path = Path(finding.target or finding.files[0].path)
    stem = _named(path.name)
    if " - " in stem:
        author, title = stem.split(" - ", 1)
    else:
        author, title = path.parent.name, stem
    title = _split_name(title)[0]
    return (author.strip(), title.strip()) if title.strip() else None


def _poster_of(path: str, posters: Dict[str, Optional[str]]) -> Optional[str]:
    """The poster of the series or album folder a path is in."""
    found, length = None, -1
    for folder, poster in posters.items():
        if poster and (path == folder or path.startswith(folder + os.sep)):
            if len(folder) > length:
                found, length = poster, len(folder)
    return found


async def _add_posters(
    report: LibraryReport,
    services: Services,
    cache: LookupCache,
    posters: Dict[str, Optional[str]],
    progress: Optional[Callable[[str, int, int], None]],
) -> None:
    """Give each finding the poster or cover of what it is about
    (details["poster"]): the series and albums looked up already have
    theirs; the movies and books are looked up here. Optional: a service
    that refuses only leaves the rest without one."""
    movies: Dict[Tuple[str, int], Optional[str]] = {}
    books: Dict[Tuple[str, str], Optional[str]] = {}
    for finding in report.findings:
        if finding.media_type == MOVIES and (movie := _movie_of(finding)):
            movies[movie] = None
        elif finding.media_type == BOOKS and (book := _book_of(finding)):
            books[book] = None

    async def look_movie(subject: Tuple[str, int]) -> None:
        title, year = subject
        movies[subject] = await _cached(
            cache,
            f"tmdb:poster:{normalize_title(title)}:{year}",
            lambda: services.movie_poster(title, year),
            lambda found: KEEP_DONE if found else KEEP_NOT_FOUND,
        )

    async def look_book(subject: Tuple[str, str]) -> None:
        author, title = subject
        books[subject] = await _cached(
            cache,
            f"book:cover:{normalize_title(author)}:{normalize_title(title)}",
            lambda: services.book_cover(author, title),
            lambda found: KEEP_DONE if found else KEEP_NOT_FOUND,
        )

    jobs: Tuple[Tuple[str, Dict[Any, Optional[str]], Any], ...] = (
        (MOVIES, movies, look_movie),
        (BOOKS, books, look_book),
    )
    for media_type, subjects, look in jobs:
        if subjects and services.has(media_type):
            run = _Run(media_type, len(subjects), progress)
            await _run_items(run, list(subjects), look)

    for finding in report.findings:
        if finding.details.get("poster") or finding.kind == UNIDENTIFIED:
            continue
        poster = None
        if finding.media_type == MOVIES and (subject := _movie_of(finding)):
            poster = movies.get(subject)
        elif finding.media_type == BOOKS and (subject_book := _book_of(finding)):
            poster = books.get(subject_book)
        elif finding.media_type in (TV, MUSIC):
            path = finding.folder or (finding.files[0].path if finding.files else "")
            poster = _poster_of(path, posters) if path else None
        if poster:
            finding.details["poster"] = poster


async def check_online(
    report: LibraryReport,
    services: Optional[Services] = None,
    cache: Optional[LookupCache] = None,
    choices: Optional[LibraryChoices] = None,
    today: Optional[date] = None,
    progress: Optional[Callable[[str, int, int], None]] = None,
) -> LibraryReport:
    """Add to a report of check_library() what the series and albums lack.

    Args:
        report: The report; its findings and `online` are completed.
        services: The services to ask; the ones S.O.K set up by default.
        cache: The cache of answers; the cache file of the data folder by
            default. It is saved at the end, even after a refusal.
        choices: The series and albums the user identified; the choices
            file of the data folder by default. Only read.
        today: The day episodes must have aired by; today by default.
        progress: Called with the media type, the items looked up and their
            total, after each item.

    Returns:
        The same report.
    """
    if services is None:
        services = ServiceLookup.from_media_manager()
    if cache is None or choices is None:
        from sok.config.config_manager import data_dir

        cache = cache or LookupCache(data_dir() / CACHE_FILE)
        choices = choices or LibraryChoices(data_dir() / CHOICES_FILE)
    today = today or date.today()

    def episodes(item: SeriesItem, run: _Run):
        return _missing_episodes(item, services, cache, choices, today, run)

    def tracks(item: AlbumItem, run: _Run):
        return _missing_tracks(item, services, cache, choices, run)

    jobs = (
        (TV, [item for item in report.series if item.episodes], episodes),
        (MUSIC, [item for item in report.albums if item.titles], tracks),
    )
    posters: Dict[str, Optional[str]] = {}
    try:
        for media_type, items, look in jobs:
            if not items:
                continue
            if not services.has(media_type):
                report.online[media_type] = ONLINE_NO_KEY
                continue
            run = _Run(media_type, len(items), progress)
            report.findings.extend(
                await _run_items(run, items, lambda item, r=run, f=look: f(item, r))
            )
            report.online[media_type] = run.state or ONLINE_DONE
            posters.update(run.posters)
        await _add_posters(report, services, cache, posters, progress)
    finally:
        cache.save()
    report.sort()
    return report


async def check_item(
    report: LibraryReport,
    finding_id: str,
    services: Optional[Services] = None,
    cache: Optional[LookupCache] = None,
    choices: Optional[LibraryChoices] = None,
    today: Optional[date] = None,
) -> str:
    """Look up again the series or album of one finding, at once: after the
    user identified it, what it lacks shows without a whole new check.

    The finding is replaced by what the lookup finds (nothing, missing
    episodes or tracks, or a new question). When a service refuses, it is
    kept as it is.

    Args:
        report: A report that kept its series and albums (check_library(),
            or LibraryReport.from_dict() of to_dict(items=True)).
        finding_id: The finding, of a series or an album.
        services, cache, choices, today: As for check_online().

    Returns:
        ONLINE_DONE, or why the lookup did not happen (ONLINE_NO_KEY,
        ONLINE_QUOTA, ONLINE_OFFLINE, ONLINE_ERROR).

    Raises:
        LookupError: No finding of this id, or no series or album of it.
    """
    finding = report.finding(finding_id)
    if finding is None:
        raise LookupError(finding_id)
    item: Any = None
    if finding.media_type == TV:
        item = next(
            (
                i
                for i in report.series
                if i.name == finding.title and i.folder == finding.folder
            ),
            None,
        )
    elif finding.media_type == MUSIC:
        item = next((i for i in report.albums if i.folder == finding.folder), None)
    if item is None:
        raise LookupError(finding_id)
    if services is None:
        services = ServiceLookup.from_media_manager()
    if cache is None or choices is None:
        from sok.config.config_manager import data_dir

        cache = cache or LookupCache(data_dir() / CACHE_FILE)
        choices = choices or LibraryChoices(data_dir() / CHOICES_FILE)
    if not services.has(finding.media_type):
        return ONLINE_NO_KEY
    run = _Run(finding.media_type, 1, None)

    def look(one: Any) -> Any:
        if finding.media_type == TV:
            return _missing_episodes(
                one, services, cache, choices, today or date.today(), run
            )
        return _missing_tracks(one, services, cache, choices, run)

    try:
        found = await _run_items(run, [item], look)
    finally:
        cache.save()
    if run.state is not None:
        return run.state
    for new in found:
        poster = _poster_of(new.folder or "", run.posters) if new.folder else None
        if poster and new.kind != UNIDENTIFIED:
            new.details["poster"] = poster
    report.findings.remove(finding)
    report.findings.extend(found)
    report.sort()
    return ONLINE_DONE


__all__ = [
    "CACHE_FILE",
    "LookupCache",
    "ServiceLookup",
    "Services",
    "check_item",
    "check_online",
]
