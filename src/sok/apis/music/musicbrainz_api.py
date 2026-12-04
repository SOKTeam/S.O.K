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
"""
MusicBrainz API implementation.

API Documentation: https://musicbrainz.org/doc/MusicBrainz_API
Note: Free API, no authentication required. Rate limit: 1 request/second.
"""

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional
from sok.apis.base_api import BaseAPI
from sok.core.exceptions import APIResponseError
from sok.core.interfaces import MediaType, ContentType

logger = logging.getLogger(__name__)

# Answers 503 "busy": retries, waiting BUSY_WAIT seconds more each time.
BUSY_RETRIES = 2
BUSY_WAIT = 2.0


class MusicBrainzApi(BaseAPI):
    """
    MusicBrainz API implementation for music metadata.

    MusicBrainz is an open music encyclopedia that collects music metadata
    and makes it available to the public. No API key required.
    """

    USER_AGENT = "S.O.K/1.0 (https://github.com/sok-team/sok)"
    # MusicBrainz answers 503 above one request per second.
    MIN_INTERVAL = 1.0

    def __init__(self):
        """Initialize MusicBrainz API (no API key required)."""
        super().__init__("", "https://musicbrainz.org/ws/2/")
        self._last_request = 0.0
        self._throttle_lock: Optional[asyncio.Lock] = None
        self._throttle_loop: Optional[asyncio.AbstractEventLoop] = None

    async def _make_request(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        method: str = "GET",
        data: Optional[str] = None,
        json_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Send a request, at most one per second.

        A batch searches several tracks at once; without waiting, most
        requests would be refused. MusicBrainz answers 503 when it is busy
        or the requests come too fast: the request is then sent again, after
        a longer wait each time.
        """
        attempt = 0
        while True:
            await self._wait_turn()
            try:
                return await super()._make_request(
                    endpoint, params, headers, method, data, json_data
                )
            except APIResponseError as exc:
                if exc.status != 503 or attempt == BUSY_RETRIES:
                    raise
            attempt += 1
            logger.info("MusicBrainz busy, retrying %s", endpoint)
            await asyncio.sleep(BUSY_WAIT * attempt)

    async def _wait_turn(self) -> None:
        """Wait until a second has passed since the last request."""
        loop = asyncio.get_running_loop()
        if self._throttle_loop is not loop:
            # A lock only works in the event loop of its first use.
            self._throttle_lock = asyncio.Lock()
            self._throttle_loop = loop
        assert self._throttle_lock is not None
        async with self._throttle_lock:
            wait = self._last_request + self.MIN_INTERVAL - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    @property
    def supported_media_types(self) -> List[MediaType]:
        """Get supported media types.

        Returns:
            List containing MUSIC media type.
        """
        return [MediaType.MUSIC]

    @property
    def supported_content_types(self) -> List[ContentType]:
        """Get supported content types.

        Returns:
            List containing ALBUM, TRACK, ARTIST content types.
        """
        return [ContentType.ALBUM, ContentType.TRACK, ContentType.ARTIST]

    def _get_headers(self) -> Dict[str, str]:
        """Get HTTP headers for MusicBrainz requests.

        Returns:
            Headers dict with User-Agent and Accept.
        """
        return {"User-Agent": self.USER_AGENT, "Accept": "application/json"}

    async def search(
        self, query: str, content_type: ContentType, **kwargs
    ) -> Dict[str, Any]:
        """Search for music on MusicBrainz.

        Args:
            query: Search query.
            content_type: Type of content (ALBUM, TRACK, ARTIST).
            **kwargs: Additional parameters (max_results).

        Returns:
            Search results with 'results' key.
        """
        limit = kwargs.get("max_results", 10)

        if content_type == ContentType.ALBUM:
            return await self._search_releases(query, limit)
        elif content_type == ContentType.ARTIST:
            return await self._search_artists(query, limit)
        elif content_type == ContentType.TRACK:
            return await self._search_recordings(
                query, limit, kwargs.get("title"), kwargs.get("artist")
            )

        return {"results": []}

    async def _search_releases(self, query: str, limit: int) -> Dict[str, Any]:
        """Search for album releases on MusicBrainz.

        Args:
            query: Search query string.
            limit: Maximum number of results.

        Returns:
            Dictionary containing release search results.
        """
        params = {"query": query, "limit": limit, "fmt": "json"}

        response = await self._make_request(
            "release", params, headers=self._get_headers()
        )

        results = []
        for release in response.get("releases", []):
            artist_credit = release.get("artist-credit", [{}])
            artist_name = artist_credit[0].get("name", "") if artist_credit else ""

            results.append(
                {
                    "id": release.get("id"),
                    "title": release.get("title"),
                    "artist": artist_name,
                    "release_date": release.get("date", ""),
                    "country": release.get("country", ""),
                    "status": release.get("status", ""),
                    "barcode": release.get("barcode", ""),
                    "poster_path": _cover_url(release.get("id")),
                }
            )

        return {"results": results}

    async def _search_artists(self, query: str, limit: int) -> Dict[str, Any]:
        """Search for artists on MusicBrainz.

        Args:
            query: Search query string.
            limit: Maximum number of results.

        Returns:
            Dictionary containing artist search results.
        """
        params = {"query": query, "limit": limit, "fmt": "json"}

        response = await self._make_request(
            "artist", params, headers=self._get_headers()
        )

        results = []
        for artist in response.get("artists", []):
            results.append(
                {
                    "id": artist.get("id"),
                    "name": artist.get("name"),
                    "type": artist.get("type", ""),
                    "country": artist.get("country", ""),
                    "disambiguation": artist.get("disambiguation", ""),
                    "begin_date": artist.get("life-span", {}).get("begin", ""),
                }
            )

        return {"results": results}

    async def _search_recordings(
        self,
        query: str,
        limit: int,
        title: Optional[str] = None,
        artist: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Search for track recordings on MusicBrainz.

        A song has many recordings (studio, live, remasters) on many
        releases (its album, singles, compilations). Each release is a
        result, all sorted together with the most likely first (see
        _release_rank), so the album of the track can be chosen. Track
        numbers are left out: they differ from one edition to another.

        Args:
            query: Free search text, used without title and artist.
            limit: Maximum number of recordings, 100 (the most MusicBrainz
                gives) for a precise search: a hit song has more than a
                hundred recordings, and the studio one is not always first.
            title: Track title, for a precise search.
            artist: Artist name, for a precise search.

        Returns:
            Dictionary containing one result per album.
        """
        if title and artist:
            # The recordings of DJ mixes ("part of … DJ-mix") are a third of
            # the results of a hit, and never the track of a file.
            query = (
                f'recording:"{_lucene(title)}" AND artist:"{_lucene(artist)}"'
                ' AND NOT comment:"dj mix"'
            )
            limit = max(limit, 100)
        params = {"query": query, "limit": limit, "fmt": "json"}

        response = await self._make_request(
            "recording", params, headers=self._get_headers()
        )

        recordings = response.get("recordings", [])
        found = []
        for recording in recordings:
            artist_name = _credited_artist(recording)
            for release in recording.get("releases") or []:
                found.append((_release_rank(release), recording, artist_name, release))

        if (
            title
            and artist
            and recordings
            and not any(
                _album_type(release.get("release-group", {})) not in OTHER_RELEASES
                for _, _, _, release in found
            )
        ):
            # A hit lists only some releases of its recording: a song on
            # hundreds of compilations can come back without its own album.
            # The most released recording is the song itself: ask for all
            # of its releases.
            song = max(recordings, key=lambda r: len(r.get("releases") or []))
            more = await self._make_request(
                "release",
                {
                    "recording": song.get("id"),
                    "status": "official",
                    "inc": "release-groups",
                    "limit": 100,
                    "fmt": "json",
                },
                headers=self._get_headers(),
            )
            artist_name = _credited_artist(song)
            for release in more.get("releases", []):
                found.append((_release_rank(release), song, artist_name, release))
        found.sort(key=lambda entry: entry[0])

        results = []
        seen_albums = set()
        for _, recording, artist_name, release in found:
            album = release.get("title", "")
            if album.casefold() in seen_albums:
                continue
            seen_albums.add(album.casefold())
            results.append(
                {
                    "id": recording.get("id"),
                    "title": recording.get("title"),
                    "artist": artist_name,
                    "album": album,
                    "album_type": _album_type(release.get("release-group", {})),
                    "release_date": release.get("date", ""),
                    "duration": recording.get("length", 0),
                    "poster_path": _cover_url(release.get("id")),
                }
            )

        return {"results": results}

    async def get_details(
        self, item_id: str, content_type: ContentType, **kwargs
    ) -> Dict[str, Any]:
        """Get detailed information from MusicBrainz.

        Args:
            item_id: MusicBrainz ID (MBID).
            content_type: Type of content.
            **kwargs: Additional parameters.

        Returns:
            Detailed information dictionary.
        """
        if content_type == ContentType.ALBUM:
            return await self._get_release_details(item_id)
        elif content_type == ContentType.ARTIST:
            return await self._get_artist_details(item_id)
        elif content_type == ContentType.TRACK:
            return await self._get_recording_details(item_id)

        return {}

    async def _get_release_details(self, mbid: str) -> Dict[str, Any]:
        """Get detailed release information from MusicBrainz.

        Args:
            mbid: MusicBrainz release ID.

        Returns:
            Dictionary containing release details with tracks.
        """
        params = {
            "inc": "artists+recordings+labels+release-groups+genres+artist-credits",
            "fmt": "json",
        }

        response = await self._make_request(
            f"release/{mbid}", params, headers=self._get_headers()
        )

        artist_credit = response.get("artist-credit", [{}])
        artist_name = _credit_name(artist_credit)
        group = response.get("release-group") or {}

        tracks = []
        for medium in response.get("media", []):
            for track in medium.get("tracks", []):
                credit = track.get("artist-credit") or []
                tracks.append(
                    {
                        "position": track.get("position"),
                        "disc": medium.get("position") or 1,
                        "number": track.get("position"),
                        "title": track.get("title"),
                        "duration": track.get("length", 0),
                        "artist": _credit_name(credit) or artist_name,
                        "artist_id": _credit_id(credit),
                        "recording_id": (track.get("recording") or {}).get("id"),
                    }
                )

        return {
            "id": response.get("id"),
            "source": "musicbrainz",
            "title": response.get("title"),
            "artist": artist_name,
            "artist_id": _credit_id(artist_credit),
            "release_group_id": group.get("id"),
            "release_date": response.get("date", ""),
            "country": response.get("country", ""),
            "barcode": response.get("barcode", ""),
            # The genres most voted first: those of the album (release
            # group), else of this edition.
            "genres": _genres(group.get("genres") or response.get("genres")),
            "poster_path": _cover_url(response.get("id")),
            "tracks": tracks,
            "track_count": len(tracks),
        }

    async def _get_artist_details(self, mbid: str) -> Dict[str, Any]:
        """Get detailed artist information from MusicBrainz.

        Args:
            mbid: MusicBrainz artist ID.

        Returns:
            Dictionary containing artist details.
        """
        params = {"inc": "releases+release-groups", "fmt": "json"}

        response = await self._make_request(
            f"artist/{mbid}", params, headers=self._get_headers()
        )

        return {
            "id": response.get("id"),
            "name": response.get("name"),
            "type": response.get("type", ""),
            "country": response.get("country", ""),
            "disambiguation": response.get("disambiguation", ""),
            "begin_date": response.get("life-span", {}).get("begin", ""),
            "end_date": response.get("life-span", {}).get("end", ""),
        }

    async def _get_recording_details(self, mbid: str) -> Dict[str, Any]:
        """Get detailed recording information from MusicBrainz.

        Args:
            mbid: MusicBrainz recording ID.

        Returns:
            Dictionary containing recording details.
        """
        params = {"inc": "artists+releases", "fmt": "json"}

        response = await self._make_request(
            f"recording/{mbid}", params, headers=self._get_headers()
        )

        artist_credit = response.get("artist-credit", [{}])
        artist_name = artist_credit[0].get("name", "") if artist_credit else ""

        return {
            "id": response.get("id"),
            "title": response.get("title"),
            "artist": artist_name,
            "duration": response.get("length", 0),
        }

    async def get_related_items(
        self, item_id: str, content_type: ContentType, **kwargs
    ) -> List[Dict[str, Any]]:
        """Get related items (not supported by MusicBrainz).

        Args:
            item_id: MusicBrainz item ID.
            content_type: Type of content.
            **kwargs: Additional parameters.

        Returns:
            Empty list as MusicBrainz doesn't have this endpoint.
        """
        return []


# Releases that are not the own album of a track.
OTHER_RELEASES = {"compilation", "live", "remix"}


def _credit_name(credit: List[Dict[str, Any]]) -> str:
    """The name of an artist credit: "Daft Punk feat. Pharrell Williams"."""
    return "".join(
        part.get("name", "") + part.get("joinphrase", "")
        for part in credit
        if isinstance(part, dict)
    )


def _credit_id(credit: List[Dict[str, Any]]) -> Optional[str]:
    """The MusicBrainz id of the first artist of a credit."""
    for part in credit:
        if isinstance(part, dict) and (part.get("artist") or {}).get("id"):
            return part["artist"]["id"]
    return None


def _genres(genres: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Genre names, most voted first, as "Electronic"."""
    ranked = sorted(
        (g for g in genres or [] if isinstance(g, dict) and g.get("name")),
        key=lambda g: -(g.get("count") or 0),
    )
    return [str(g["name"]).title() for g in ranked]


def _cover_url(release_id: Optional[str]) -> Optional[str]:
    """Front cover of a release on the Cover Art Archive, the image service
    of MusicBrainz. The link answers 404 when the release has none."""
    if not release_id:
        return None
    return f"https://coverartarchive.org/release/{release_id}/front-500"


def _lucene(text: str) -> str:
    """Escape a value for a MusicBrainz (Lucene) query."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _album_type(group: Dict[str, Any]) -> str:
    """ "album", "single", "ep", "compilation", "live" or "remix".

    Like Spotify's album_type, with the secondary types of MusicBrainz that
    mean the track is not on its own album.
    """
    secondary = group.get("secondary-types") or []
    for kind in ("Compilation", "Live", "Remix", "DJ-mix"):
        if kind in secondary:
            return "remix" if kind == "DJ-mix" else kind.lower()
    return str(group.get("primary-type") or "").lower()


def _credited_artist(recording: Dict[str, Any]) -> str:
    """Name of the first artist credited on a recording."""
    credit = recording.get("artist-credit") or [{}]
    return credit[0].get("name", "")


def _release_rank(release: Dict[str, Any]) -> tuple:
    """Sort key of the releases of a song: the first release first.

    Official releases first; compilations, live and remix releases last;
    then the oldest first: the release a track came out on (its album, or
    its single or EP).
    """
    kind = _album_type(release.get("release-group", {}))
    return (
        release.get("status", "Official") != "Official",
        kind in OTHER_RELEASES,
        release.get("date") or "9999",
    )
