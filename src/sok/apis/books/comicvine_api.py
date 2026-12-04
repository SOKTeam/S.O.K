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
Comic Vine: the series of a comic, and each of its issues.

API Documentation: https://comicvine.gamespot.com/api/documentation
A free key, for non-commercial use only; the data shown must credit Comic
Vine. 200 requests an hour per resource: S.O.K asks once per series for the
series (search) and once for its issues (issues), kept for the session.
Comic Vine refuses generic clients: S.O.K names itself in User-Agent.
"""

from typing import Any, Dict, List, Optional

from sok.__version__ import __version__
from sok.apis.base_api import BaseAPI
from sok.core.exceptions import (
    APIAuthenticationError,
    APIRateLimitError,
    APIResponseError,
)
from sok.core.interfaces import ContentType, MediaType

USER_AGENT = f"S.O.K/{__version__} (+https://github.com/opalehq/S.O.K)"

# status_code of a Comic Vine answer.
STATUS_OK = 1
STATUS_WRONG_KEY = 100
STATUS_RATE_LIMITED = 107
# Comic Vine answers HTTP 420 when it slows a client down.
HTTP_SLOW_DOWN = 420


def _image(image: Any) -> Optional[str]:
    if not isinstance(image, dict):
        return None
    return image.get("medium_url") or image.get("original_url") or None


def comicvine_result(volume: Dict[str, Any]) -> Dict[str, Any]:
    """A volume (a series) of Comic Vine as a search result of S.O.K."""
    publisher = volume.get("publisher") or {}
    year = str(volume.get("start_year") or "")
    return {
        "id": f"comicvine:{volume.get('id')}",
        "title": volume.get("name") or "",
        "authors": [],
        "published_date": year if year.isdigit() else "",
        "publisher": publisher.get("name") if isinstance(publisher, dict) else None,
        "image_url": _image(volume.get("image")),
        "volume_count": volume.get("count_of_issues"),
        "volume_id": volume.get("id"),
        "comic_kind": "comics",
        "service": "comicvine",
    }


class ComicVineApi(BaseAPI):
    """Comic Vine API: comic series and their issues, with a key."""

    def __init__(self, api_key: str) -> None:
        super().__init__(api_key, "https://comicvine.gamespot.com/api/")
        # The issues of each volume read in this session: {volume id:
        # {issue number: issue}}.
        self._issues: Dict[int, Dict[str, Dict[str, Any]]] = {}

    @property
    def api_name(self) -> str:
        return "ComicVine"

    @property
    def supported_media_types(self) -> List[MediaType]:
        return [MediaType.BOOK]

    @property
    def supported_content_types(self) -> List[ContentType]:
        return [ContentType.COMIC]

    async def _get(self, endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """A request with the key, as JSON; its errors as S.O.K errors.

        Raises:
            APIAuthenticationError: The key is wrong.
            APIRateLimitError: Too many requests (status 107 or HTTP 420).
        """
        try:
            body = await self._make_request(
                endpoint,
                {"api_key": self.api_key, "format": "json", **params},
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            )
        except APIResponseError as exc:
            if exc.status == HTTP_SLOW_DOWN:
                raise APIRateLimitError(str(exc), self.api_name) from exc
            raise
        status = body.get("status_code") if isinstance(body, dict) else None
        if status == STATUS_WRONG_KEY:
            raise APIAuthenticationError("ComicVine: wrong key", self.api_name)
        if status == STATUS_RATE_LIMITED:
            raise APIRateLimitError("ComicVine: rate limit", self.api_name)
        return body if isinstance(body, dict) else {}

    async def search(
        self, query: str, content_type: ContentType, **kwargs: Any
    ) -> Dict[str, Any]:
        """The comic series (volumes) whose name is like the query."""
        body = await self._get(
            "search/",
            {
                "query": query,
                "resources": "volume",
                "field_list": "id,name,start_year,publisher,image,count_of_issues",
                "limit": 10,
            },
        )
        volumes = body.get("results") or []
        return {"results": [comicvine_result(v) for v in volumes if v]}

    async def volume_issue(
        self, volume_id: int, number: Any
    ) -> Optional[Dict[str, Any]]:
        """The issue of a series with this number: {"name", "image_url",
        "cover_date"}, or None. The issues of a series are read once."""
        if volume_id not in self._issues:
            body = await self._get(
                "issues/",
                {
                    "filter": f"volume:{volume_id}",
                    "field_list": "issue_number,name,image,cover_date",
                    "limit": 100,
                },
            )
            self._issues[volume_id] = {
                _number_key(issue.get("issue_number")): issue
                for issue in body.get("results") or []
                if issue
            }
        issue = self._issues[volume_id].get(_number_key(number))
        if issue is None:
            return None
        return {
            "name": issue.get("name") or "",
            "image_url": _image(issue.get("image")),
            "cover_date": issue.get("cover_date") or "",
        }

    async def get_details(
        self, item_id: str, content_type: ContentType, **kwargs: Any
    ) -> Dict[str, Any]:
        raise NotImplementedError("Comic Vine details are not used by S.O.K.")

    async def get_related_items(
        self, item_id: str, content_type: ContentType, **kwargs: Any
    ) -> List[Dict[str, Any]]:
        raise NotImplementedError("Comic Vine related items are not used by S.O.K.")


def _number_key(number: Any) -> str:
    """'05', 5 and 5.0 are the same issue number; '1.5' stays 1.5."""
    text = str(number if number is not None else "").strip()
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        return text.casefold()
    return str(int(value)) if value.is_integer() else str(value)
