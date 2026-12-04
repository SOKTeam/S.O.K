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
AniList: the series of a manga.

API Documentation: https://docs.anilist.co/
Free for non-commercial use, no key. 90 requests a minute (30 while the
service says it is degraded): S.O.K asks once per series. AniList knows a
series (its titles, authors, year, cover, number of volumes), not each
volume.
"""

from typing import Any, Dict, List

from sok.apis.base_api import BaseAPI
from sok.core.interfaces import ContentType, MediaType

# The manga series with this title, best matches first. Light novels are
# books, not comics: they are left out.
SEARCH_QUERY = """
query ($search: String) {
  Page(perPage: 10) {
    media(search: $search, type: MANGA, sort: SEARCH_MATCH, format_not: NOVEL) {
      id
      title { romaji english native }
      synonyms
      startDate { year }
      volumes
      coverImage { large }
      staff(perPage: 6, sort: RELEVANCE) {
        edges { role node { name { full } } }
      }
    }
  }
}
"""

# The roles of the authors of a manga ("Story & Art", "Story", "Art"); not
# the translators, letterers or editors.
AUTHOR_ROLES = ("story", "art", "original creator")


def _authors(media: Dict[str, Any]) -> List[str]:
    edges = ((media.get("staff") or {}).get("edges")) or []
    names: List[str] = []
    for edge in edges:
        role = str(edge.get("role") or "").casefold()
        name = (((edge.get("node") or {}).get("name")) or {}).get("full")
        if name and any(role.startswith(r) for r in AUTHOR_ROLES) and name not in names:
            names.append(name)
    return names


def anilist_result(media: Dict[str, Any]) -> Dict[str, Any]:
    """A manga series of AniList as a search result of S.O.K."""
    title = media.get("title") or {}
    titles = [
        t
        for t in (
            title.get("english"),
            title.get("romaji"),
            title.get("native"),
            *(media.get("synonyms") or []),
        )
        if t
    ]
    year = (media.get("startDate") or {}).get("year")
    return {
        "id": f"anilist:{media.get('id')}",
        "title": titles[0] if titles else "",
        "titles": list(dict.fromkeys(titles)),
        "authors": _authors(media),
        "published_date": str(year) if year else "",
        "image_url": (media.get("coverImage") or {}).get("large"),
        "volume_count": media.get("volumes"),
        "comic_kind": "manga",
        "service": "anilist",
    }


class AniListApi(BaseAPI):
    """AniList GraphQL API: manga series, without a key."""

    def __init__(self) -> None:
        super().__init__("", "https://graphql.anilist.co")

    @property
    def supported_media_types(self) -> List[MediaType]:
        return [MediaType.BOOK]

    @property
    def supported_content_types(self) -> List[ContentType]:
        return [ContentType.COMIC]

    async def search(
        self, query: str, content_type: ContentType, **kwargs: Any
    ) -> Dict[str, Any]:
        """The manga series whose title is like the query.

        Raises:
            APIRateLimitError: Too many requests (429).
        """
        response = await self._make_request(
            "",
            method="POST",
            headers={"Accept": "application/json"},
            json_data={"query": SEARCH_QUERY, "variables": {"search": query}},
        )
        media = (((response or {}).get("data") or {}).get("Page") or {}).get(
            "media"
        ) or []
        return {"results": [anilist_result(m) for m in media if m]}

    async def get_details(
        self, item_id: str, content_type: ContentType, **kwargs: Any
    ) -> Dict[str, Any]:
        raise NotImplementedError("AniList details are not used by S.O.K.")

    async def get_related_items(
        self, item_id: str, content_type: ContentType, **kwargs: Any
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError("AniList related items are not used by S.O.K.")
