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
"""Base API client implementation.

Provides the foundational BaseAPI class that all media API clients inherit from.
Handles HTTP session management, request lifecycle, and connection pooling.
"""

import asyncio
import threading
import weakref

import aiohttp
from typing import Dict, Any, Optional
from sok.core.exceptions import (
    APIAuthenticationError,
    APIConnectionError,
    APINotFoundError,
    APIRateLimitError,
    APIResponseError,
    APITimeoutError,
)
from sok.core.interfaces import MediaAPI


# Every API client made, to close their sessions when an event loop ends.
_CLIENTS: "weakref.WeakSet[BaseAPI]" = weakref.WeakSet()


async def close_loop_sessions() -> None:
    """Close the sessions every API client opened in the running event loop.

    A search worker calls it before closing its loop, so no session is left
    open on a loop that is gone.
    """
    for client in list(_CLIENTS):
        await client.close()


class BaseAPI(MediaAPI):
    """Common base class for all API implementations.

    Provides shared functionality for HTTP requests, session management,
    and connection handling. All specific API implementations should
    inherit from this class.

    Attributes:
        api_key: API authentication key.
        base_url: Base URL for API requests.
    """

    def __init__(self, api_key: str, base_url: str):
        """Initialize the API client.

        Args:
            api_key: API authentication key.
            base_url: Base URL for all API requests.
        """
        self.api_key: str = api_key
        self.base_url: str = base_url
        # One session per event loop. Each search worker runs its own loop
        # in its own thread, and several pages search at once (a drop on
        # the home page fills Movies and TV Shows, both on TMDB): a worker
        # must never close or reuse the session of another one.
        self._sessions: Dict[asyncio.AbstractEventLoop, aiohttp.ClientSession] = {}
        self._sessions_lock = threading.Lock()
        _CLIENTS.add(self)

    @staticmethod
    def _running_loop() -> Optional[asyncio.AbstractEventLoop]:
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            return None

    @property
    def session(self) -> Optional[aiohttp.ClientSession]:
        """The HTTP session of the running event loop, or None."""
        loop = self._running_loop()
        with self._sessions_lock:
            return self._sessions.get(loop) if loop is not None else None

    @session.setter
    def session(self, value: Optional[aiohttp.ClientSession]) -> None:
        """Set the HTTP session of the running event loop.

        Args:
            value: The aiohttp ClientSession to use, or None to clear.
        """
        loop = self._running_loop()
        if loop is None:
            return
        with self._sessions_lock:
            if value is None:
                self._sessions.pop(loop, None)
            else:
                self._sessions[loop] = value

    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Return the session of the running event loop, opening it if needed.

        The sessions of the loops already closed (workers that ended) are
        forgotten; those of the other running loops are left alone.

        Returns:
            The aiohttp session for the current event loop.
        """
        loop = asyncio.get_running_loop()
        with self._sessions_lock:
            for other in [one for one in self._sessions if one.is_closed()]:
                del self._sessions[other]
            session = self._sessions.get(loop)
            if session is None or session.closed:
                session = aiohttp.ClientSession()
                self._sessions[loop] = session
            return session

    async def __aenter__(self) -> "BaseAPI":
        """Enter async context manager.

        Opens a session for the current event loop.

        Returns:
            Self for use in async with statement.
        """
        await self._ensure_session()
        return self

    async def __aexit__(self, *args) -> None:
        """Exit async context manager.

        Closes the session of the current event loop.
        """
        loop = asyncio.get_running_loop()
        with self._sessions_lock:
            session = self._sessions.pop(loop, None)
        if session is not None:
            await session.close()

    async def _make_request(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        method: str = "GET",
        data: Optional[str] = None,
        json_data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Make an HTTP request to the API.

        Automatically manages session lifecycle and handles event loop changes.

        Args:
            endpoint: API endpoint path (appended to base_url).
            params: Query parameters.
            headers: HTTP headers.
            method: HTTP method ('GET' or 'POST').
            data: Raw string data for POST requests.
            json_data: JSON data for POST requests.

        Returns:
            Parsed JSON response as dictionary.
        """
        session = await self._ensure_session()

        if params is None:
            params = {}

        url = f"{self.base_url}{endpoint}"

        try:
            if method.upper() == "POST":
                async with session.post(
                    url, params=params, headers=headers, data=data, json=json_data
                ) as response:
                    return await self._read_response(response)
            else:
                async with session.get(url, params=params, headers=headers) as response:
                    return await self._read_response(response)
        except aiohttp.ContentTypeError as exc:
            raise APIResponseError(
                f"{self.api_name}: the response is not JSON", self.api_name
            ) from exc
        except aiohttp.ClientError as exc:
            raise APIConnectionError(
                f"{self.api_name}: request failed: {exc}", self.api_name
            ) from exc
        except asyncio.TimeoutError as exc:
            raise APITimeoutError(
                f"{self.api_name}: the request timed out", self.api_name
            ) from exc

    @property
    def api_name(self) -> str:
        """Name of the service in error messages, from the class name."""
        return type(self).__name__.removesuffix("Api").removesuffix("API")

    async def _read_response(self, response: aiohttp.ClientResponse) -> Any:
        """Return the JSON of a response, or raise the error it reports.

        Services answer errors with a JSON body too, so reading it without
        the status turned an exhausted quota or a wrong key into an empty
        result.

        Raises:
            APIAuthenticationError: 401 or 403, a missing or wrong key.
            APINotFoundError: 404.
            APIRateLimitError: 429, too many requests or the quota is used.
            APIResponseError: Any other error status.
        """
        status = response.status
        if status < 400:
            return await response.json()

        detail = await self._error_detail(response)
        message = f"{self.api_name}: HTTP {status}" + (f": {detail}" if detail else "")
        if status in (401, 403):
            raise APIAuthenticationError(message, self.api_name)
        if status == 404:
            raise APINotFoundError(message, self.api_name)
        if status == 429:
            retry_after = response.headers.get("Retry-After", "")
            raise APIRateLimitError(
                message,
                self.api_name,
                int(retry_after) if retry_after.isdigit() else 0,
            )
        raise APIResponseError(message, self.api_name, status)

    @staticmethod
    async def _error_detail(response: aiohttp.ClientResponse) -> str:
        """The message of an error response, whatever its shape."""
        try:
            body = await response.json(content_type=None)
        except (aiohttp.ClientError, ValueError):
            try:
                return (await response.text())[:200].strip()
            except aiohttp.ClientError:
                return ""
        if not isinstance(body, dict):
            return ""
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or "")[:200]
        for key in ("status_message", "message", "error", "Error"):
            if body.get(key):
                return str(body[key])[:200]
        return ""

    async def close(self) -> None:
        """Close the aiohttp session of the running event loop.

        The sessions of other loops belong to other workers and are left
        alone. Safe to call multiple times. Errors during close are silently
        ignored.
        """
        loop = asyncio.get_running_loop()
        with self._sessions_lock:
            session = self._sessions.pop(loop, None)
        if session is not None:
            try:
                await session.close()
            except Exception:
                pass
