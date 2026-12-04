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
"""Comic media adapter: the series AniList and Comic Vine find.

Like a book, plus what tells a series apart: all its titles (AniList gives
English, romaji, native titles and synonyms), its kind (manga or comics),
the service that found it, its number of volumes, and the Comic Vine id of
the series to read its issues.
"""

from __future__ import annotations

from typing import Any, Dict, List

from sok.core.interfaces import ContentType

from .base import BaseAdapter, _clean_str
from .book import BookAdapter, _authors

# Kept as the services give them.
COMIC_KEYS = (
    "titles",
    "publisher",
    "comic_kind",
    "service",
    "volume_count",
    "volume_id",
)


class ComicAdapter(BaseAdapter):
    """Adapter for the comic series of AniList and Comic Vine."""

    def adapt_search(
        self, content_type: ContentType, results: List[Dict[str, Any]]
    ) -> Dict[str, List[Dict[str, Any]]]:
        normalized = []
        for item in results:
            entry = {
                "id": item.get("id"),
                "poster_path": item.get("poster_path") or item.get("image_url"),
                "media_type": content_type.value,
                "title": _clean_str(item.get("title") or item.get("name")),
                "authors": _authors(item),
                "published_date": _clean_str(item.get("published_date")),
            }
            entry.update({k: item[k] for k in COMIC_KEYS if item.get(k) is not None})
            normalized.append(entry)
        return {"results": normalized}

    def adapt_details(
        self, content_type: ContentType, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return BookAdapter().adapt_details(content_type, payload)
