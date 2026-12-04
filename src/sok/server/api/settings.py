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
"""The settings: /api/settings, /api/settings/browse, /api/settings/test-link
and test-key.

An error gives {"code", "item"} in "detail": unknown_setting,
invalid_value, unknown_key, key_locked, unknown_folder_role or
invalid_folder, and what it is about; the browser answers
"unreadable_folder" for a folder it cannot list.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from sok.__version__ import __version__
from sok.apis.key_check import check_key
from sok.config.api_registry import get_service
from sok.config.config_manager import data_dir
from sok.core.history import LINK
from sok.core.media_manager import reset_media_manager
from sok.file_operations.remux import mkvmerge_path
from sok.file_operations.track_languages import LANGUAGE_CODES, mkvpropedit_path
from sok.server.api.auth import require_login
from sok.server.disks import disks
from sok.server.settings import (
    MEDIA_TYPES,
    PREFERRED_API_SETTINGS,
    SOURCES,
    InvalidSetting,
    Settings,
    UnreadableFolder,
    as_dict,
    browse,
    check_link,
)

router = APIRouter(prefix="/api/settings", dependencies=[Depends(require_login)])


class SettingsChange(BaseModel):
    settings: Optional[Dict[str, Any]] = None
    keys: Optional[Dict[str, str]] = None
    folders: Optional[Dict[str, List[str]]] = None
    notifications: Optional[Dict[str, str]] = None


class LinkTest(BaseModel):
    source: str
    destination: str


class NotificationTest(BaseModel):
    # discord, jellyfin, plex, webhook or script.
    target: str


class KeyTest(BaseModel):
    service: str
    # The key typed, not saved yet; without it, the saved one.
    key: Optional[str] = None
    secret: Optional[str] = None


def settings(request: Request) -> Settings:
    return request.app.state.settings


def _read(request: Request) -> dict:
    current = settings(request)
    values = current.values()
    return {
        "settings": values,
        "languages": request.app.state.config.get_available_languages(),
        # The choices of the preferred_api_* settings.
        "services": current.services(),
        "keys": current.keys(),
        "folders": current.folders(),
        # The addresses, and whether the secrets and the script are set.
        "notifications": current.notifications(),
        # Only the hard link mode needs them.
        "link_checks": (
            [as_dict(check) for check in current.link_checks()]
            if values["file_mode"] == LINK
            else []
        ),
        # Whether MKVToolNix is there, for the convert_to_mkv setting.
        "mkvmerge": mkvmerge_path() is not None,
        # And mkvpropedit, for the fill_track_languages setting.
        "mkvpropedit": mkvpropedit_path() is not None,
        # The languages a track can be given by hand.
        "track_languages": list(LANGUAGE_CODES),
        # The About block: the version, and the folder of the database.
        "about": {"version": __version__, "data": str(data_dir())},
    }


@router.get("")
def read_settings(request: Request) -> dict:
    """The settings, the keys (set or not, locked or not) and the folders."""
    return _read(request)


@router.patch("")
def change_settings(change: SettingsChange, request: Request) -> dict:
    """Change some settings; answers with all of them, as GET does."""
    try:
        settings(request).update(
            change.settings, change.keys, change.folders, change.notifications
        )
    except InvalidSetting as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"code": exc.code, "item": exc.item},
        )
    if change.keys or PREFERRED_API_SETTINGS.keys() & (change.settings or {}).keys():
        # The next search builds its API clients with the new keys and
        # services.
        reset_media_manager()
    if change.settings:
        # The file mode or the language settings may let rows go, or hold
        # them for the languages of their tracks.
        request.app.state.searcher.refresh_languages(release=True)
    if change.settings or change.folders:
        # New destinations, or auto_replace: the copies of the library.
        request.app.state.searcher.refresh_copies(release=True)
    return _read(request)


@router.get("/disks")
def read_disks(request: Request) -> dict:
    """The disks of the destination folders, then of the source folders, and
    the average size of the movies waiting (for "room for about N movies")."""
    folders = settings(request).folders()
    ordered = [path for media_type in MEDIA_TYPES for path in folders[media_type]]
    return {
        "disks": disks(ordered + folders[SOURCES]),
        "movie_size": request.app.state.scans.movie_size(),
    }


@router.get("/browse")
def browse_folders(path: Optional[str] = None) -> dict:
    """The subfolders of a folder of the server, for the folder browser."""
    try:
        return browse(path)
    except UnreadableFolder:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unreadable_folder")


@router.post("/test-link")
def test_link(test: LinkTest) -> dict:
    """Whether a hard link works from a folder to another."""
    return as_dict(check_link(test.source, test.destination))


@router.post("/test-notification")
async def test_notification(test: NotificationTest, request: Request) -> dict:
    """Send a test to a target of the notifications: {"ok", "error"}, the
    error being not_set or why the target refused it."""
    try:
        error = await request.app.state.notifier.test(test.target)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown_target")
    return {"ok": error is None, "error": error}


@router.post("/test-key")
async def test_key(test: KeyTest, request: Request) -> dict:
    """Whether the key of a service works: ok, wrong_key, missing_key,
    rate_limited, service_error, unreachable or unsupported. The key is
    never sent back."""
    config = request.app.state.config
    service = get_service(test.service)
    key, secret = test.key, test.secret
    if service is not None:
        if key is None and service.config_key:
            key = config.get(service.config_key, "")
        if secret is None and service.secret_config_key:
            secret = config.get(service.secret_config_key, "")
    check = await check_key(test.service, (key or "").strip(), (secret or "").strip())
    return {"service": check.service, "status": check.status, "detail": check.detail}
