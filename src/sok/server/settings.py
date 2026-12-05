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
"""The settings of S.O.K Server.

The settings shared with the desktop app (formats, file mode, behavior,
language, API keys) stay in config.json through the ConfigManager, where
the core reads them. The folders and the settings only the server has
(SERVER_SETTINGS) are in the database. A key never leaves the server: the settings only say whether it
is set, and whether an environment variable locks it.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from sok.config.api_registry import get_all_services, get_services_by_media_type
from sok.config.config_manager import ConfigManager
from sok.core.history import FILE_MODES, LINK, MOVE
from sok.core.utils import natural_key
from sok.file_operations.base_operations import can_hard_link
from sok.server.db import Database

# The settings the server shows and changes, with their type.
BOOL_SETTINGS = (
    "create_folders",
    "skip_duplicates",
    "backup_before_rename",
    "subtitles_follow_video",
    "download_posters",
)
FORMAT_SETTINGS = (
    "movie_format",
    "video_format",
    "music_format",
    "book_format",
    "comic_format",
    "game_format",
)
# The service searched for each media type of the registry.
PREFERRED_API_SETTINGS = {
    "preferred_api_video": "video",
    "preferred_api_music": "music",
    "preferred_api_books": "books",
    "preferred_api_games": "games",
}
# The settings of the server only, with their default value: the automatic
# sorting of the source folders, and the minutes between two checks.
SERVER_SETTINGS: Dict[str, Any] = {
    "auto_sort": False,
    "auto_sort_minutes": 5,
    # The room a rename leaves free on each disk it copies to, in GB.
    "free_space_margin_gb": 1,
    # Convert the MP4, M4V, MOV and TS videos to MKV while renaming them,
    # in copy or move mode only (file_operations/remux.py).
    "convert_to_mkv": False,
    # Write the languages S.O.K is sure of into the audio and subtitle
    # tracks without one, in copy or move mode only
    # (file_operations/track_languages.py).
    "fill_track_languages": False,
    # Write the information of the movie or episode (title, year, director,
    # genres, summary, poster) into the MKV and MP4 videos, in copy or move
    # mode only (file_operations/file_metadata.py).
    "write_metadata": False,
    # When a track has no language S.O.K is sure of: "sort" anyway, or the
    # row waits for a choice ("wait_audio": for an audio track, "wait_all":
    # for an audio or subtitle track). See tracks.unsure.
    "unsure_languages": "sort",
    # Check the library each week, at night (server/library.py).
    "library_weekly": True,
    # The days a file stays in the S.O.K trash of the library check.
    "library_trash_days": 30,
    # A movie or an episode the library has in a lower quality, when that is
    # sure: replaced without asking, the old copy to the S.O.K trash
    # (server/copies.py). Off, it waits for Replace.
    "auto_replace": False,
    # Music: a track in a lossless format (FLAC) replaces the same track in
    # a lossy one (MP3) the library has, as a better version; off, both stay.
    "music_better_version": False,
    # Music: read the sound of each FLAC, WAV and AIFF with trueflac
    # (library/flac_check.py), at the analysis and at the library check; a
    # suspect one (likely made from a lossy file) is flagged, never a better
    # version.
    "find_suspect_flac": True,
    # Write the artist, album, title, numbers, year, genre, cover and
    # MusicBrainz ids of the album found into the music tracks, in copy or
    # move mode only (file_operations/album_tags.py): the empty fields, or
    # all of them with music_replace_tags.
    "music_write_tags": False,
    "music_replace_tags": False,
    # Write the series and the number of a book or a comic into the file,
    # ComicInfo.xml of a CBZ or the package of an EPUB, in copy or move mode
    # only (file_operations/book_sheets.py): the empty fields, or all of
    # them with book_replace_series.
    "book_write_series": False,
    "book_replace_series": False,
}
UNSURE_LANGUAGES = ("sort", "wait_audio", "wait_all")
AUTO_SORT_MINUTES = (1, 1440)
FREE_SPACE_MARGIN_GB = (0, 10_000)
LIBRARY_TRASH_DAYS = (1, 365)

# Where the server tells that files were renamed (see notify.py), kept in
# the options table as notify_<field>. The secret ones are never sent back:
# the settings only say whether they are set. An empty value removes one.
NOTIFY_FIELDS = {
    "discord_url": True,
    "webhook_url": True,
    "jellyfin_url": False,
    "jellyfin_key": True,
    "plex_url": False,
    "plex_token": True,
}
NOTIFY_URLS = ("discord_url", "webhook_url", "jellyfin_url", "plex_url")
# The command run after each rename; only an environment variable sets it:
# a command typed in a web page would run anything on the server.
SCRIPT_VARIABLE = "SOK_AFTER_RENAME"
SETTINGS = (
    ("language", "file_mode")
    + BOOL_SETTINGS
    + FORMAT_SETTINGS
    + tuple(PREFERRED_API_SETTINGS)
    + tuple(SERVER_SETTINGS)
)

# The tabs of the interface, each with its destination folders.
MEDIA_TYPES = ("movies", "tv", "music", "books", "games")
SOURCES = "sources"
# The destination of the comics and manga, which live in the Books tab: empty,
# they go with the books.
COMICS = "comics"
FOLDER_ROLES = (SOURCES,) + MEDIA_TYPES + (COMICS,)

# Why a hard link fails between two folders (LinkCheck.problem).
DIFFERENT_DRIVES = "different_drives"
NO_HARD_LINKS = "no_hard_links"
MISSING_FOLDER = "missing_folder"

# Files looked at to find one to link, in a source with many folders.
MAX_SCANNED = 1000

# Folders listed at most by the folder browser, in one folder.
MAX_LISTED = 1000


class InvalidSetting(ValueError):
    """A setting, key or folder that cannot be saved: code and what it is."""

    def __init__(self, code: str, item: str) -> None:
        super().__init__(f"{code}: {item}")
        self.code = code
        self.item = item


@dataclass
class LinkCheck:
    """Whether a hard link works from a source to a destination."""

    source: str
    destination: str
    problem: Optional[str] = None
    # False when the source holds no file to link: only the drives were
    # compared.
    tested: bool = True

    @property
    def ok(self) -> bool:
        return self.problem is None


def _first_file(folder: str) -> Optional[str]:
    """A file of the folder or of its subfolders, if there is one."""
    seen = 0
    for root, _dirs, files in os.walk(folder):
        for name in files:
            return os.path.join(root, name)
        seen += 1
        if seen >= MAX_SCANNED:
            break
    return None


def check_link(source: str, destination: str) -> LinkCheck:
    """Check that a hard link works from a source folder to a destination.

    The two folders must be on the same device, which two Docker mounts are
    not, even on one disk; then a test link of a file of the source must
    work (FAT, exFAT and most network shares have no hard links).
    """
    check = LinkCheck(source, destination)
    try:
        same_device = os.stat(source).st_dev == os.stat(destination).st_dev
    except OSError:
        check.problem = MISSING_FOLDER
        return check
    if not same_device:
        check.problem = DIFFERENT_DRIVES
        return check
    file = _first_file(source)
    if file is None:
        check.tested = False
    elif not can_hard_link(file, destination):
        check.problem = NO_HARD_LINKS
    return check


class Settings:
    """Read and change the settings of the server."""

    def __init__(self, db: Database, config: ConfigManager) -> None:
        self._db = db
        self._config = config

    # ------------------------------------------------------------ Folders

    def folders(self) -> Dict[str, List[str]]:
        """The source folders, and the destination folders of each type."""
        result: Dict[str, List[str]] = {role: [] for role in FOLDER_ROLES}
        with self._db.transaction() as db:
            rows = db.execute(
                "SELECT role, path FROM folders ORDER BY role, position"
            ).fetchall()
        for row in rows:
            if row["role"] in result:
                result[row["role"]].append(row["path"])
        return result

    def _clean_folders(self, folders: Dict[str, List[str]]) -> Dict[str, List[str]]:
        """The folders of the roles given, checked and without duplicates.

        Raises:
            InvalidSetting: An unknown role, or a path that is not an
                existing folder (an absolute path, as seen by the server).
        """
        cleaned: Dict[str, List[str]] = {}
        for role, paths in folders.items():
            if role not in FOLDER_ROLES:
                raise InvalidSetting("unknown_folder_role", role)
            kept: List[str] = []
            for path in paths:
                path = path.strip()
                if not os.path.isabs(path) or not os.path.isdir(path):
                    raise InvalidSetting("invalid_folder", path)
                path = os.path.normpath(path)
                if path not in kept:
                    kept.append(path)
            cleaned[role] = kept
        return cleaned

    def _write_folders(self, folders: Dict[str, List[str]]) -> None:
        with self._db.transaction() as db:
            for role, paths in folders.items():
                db.execute("DELETE FROM folders WHERE role = ?", (role,))
                db.executemany(
                    "INSERT INTO folders (role, position, path) VALUES (?, ?, ?)",
                    [(role, i, path) for i, path in enumerate(paths)],
                )

    def link_checks(self) -> List[LinkCheck]:
        """A check of every source with every destination folder."""
        folders = self.folders()
        destinations = []
        for media_type in MEDIA_TYPES + (COMICS,):
            for path in folders[media_type]:
                if path not in destinations:
                    destinations.append(path)
        return [
            check_link(source, destination)
            for source in folders[SOURCES]
            for destination in destinations
        ]

    # ---------------------------------------------------------- Settings

    def values(self) -> Dict[str, Any]:
        with self._db.transaction() as db:
            stored = {
                row["key"]: json.loads(row["value"])
                for row in db.execute("SELECT key, value FROM options")
            }
        return {
            key: stored.get(key, SERVER_SETTINGS[key])
            if key in SERVER_SETTINGS
            else self._config.get(key)
            for key in SETTINGS
        }

    def value(self, key: str) -> Any:
        """One setting, as values() gives it."""
        return self.values()[key]

    def to_mkv(self) -> bool:
        """Whether the renames convert the videos to MKV: the setting is on
        and the file mode makes new files (never a hard link)."""
        return bool(self.value("convert_to_mkv")) and (
            self._config.get("file_mode", MOVE) != LINK
        )

    def writes_tracks(self) -> bool:
        """Whether a rename may write the languages of the tracks: never
        with hard links, the file of the torrent."""
        return self._config.get("file_mode", MOVE) != LINK

    def fill_languages(self) -> bool:
        """Whether the renames write the missing track languages: the
        setting is on and the file mode is not a hard link (the file of the
        torrent)."""
        return bool(self.value("fill_track_languages")) and (
            self._config.get("file_mode", MOVE) != LINK
        )

    def writes_metadata(self) -> bool:
        """Whether the renames write the information of the movies and
        episodes into the videos: the setting is on and the file mode is not
        a hard link (the file of the torrent)."""
        return bool(self.value("write_metadata")) and (
            self._config.get("file_mode", MOVE) != LINK
        )

    def writes_tags(self) -> bool:
        """Whether the renames write the tags of the album into the music
        tracks: the setting is on and the file mode is not a hard link."""
        return bool(self.value("music_write_tags")) and (
            self._config.get("file_mode", MOVE) != LINK
        )

    def writes_series(self) -> bool:
        """Whether the renames write the series into the books and comics:
        the setting is on and the file mode is not a hard link."""
        return bool(self.value("book_write_series")) and (
            self._config.get("file_mode", MOVE) != LINK
        )

    # ------------------------------------------------------ Notifications

    def notify_values(self) -> Dict[str, str]:
        """The notification fields that are set, secrets included (for the
        server only)."""
        with self._db.transaction() as db:
            return {
                row["key"][len("notify_") :]: json.loads(row["value"])
                for row in db.execute(
                    "SELECT key, value FROM options WHERE substr(key, 1, 7) = 'notify_'"
                )
            }

    def notifications(self) -> Dict[str, Any]:
        """What the settings show of the notifications: the addresses, and
        whether each secret and the script are set."""
        values = self.notify_values()
        return {
            "discord": {"set": "discord_url" in values},
            "webhook": {"set": "webhook_url" in values},
            "jellyfin": {
                "url": values.get("jellyfin_url", ""),
                "set": "jellyfin_key" in values,
            },
            "plex": {"url": values.get("plex_url", ""), "set": "plex_token" in values},
            "script": bool(os.environ.get(SCRIPT_VARIABLE, "").strip()),
        }

    @staticmethod
    def _check_notifications(fields: Dict[str, str]) -> None:
        """Raises InvalidSetting for an unknown field or a wrong address."""
        for key, value in fields.items():
            if key not in NOTIFY_FIELDS:
                raise InvalidSetting("unknown_setting", key)
            if not isinstance(value, str):
                raise InvalidSetting("invalid_value", key)
            value = value.strip()
            if (
                value
                and key in NOTIFY_URLS
                and not value.lower().startswith(("http://", "https://"))
            ):
                raise InvalidSetting("invalid_url", key)

    def _check_values(self, values: Dict[str, Any]) -> None:
        """Raises InvalidSetting for an unknown setting or a wrong value."""
        languages = self._config.get_available_languages()
        for key, value in values.items():
            if key not in SETTINGS:
                raise InvalidSetting("unknown_setting", key)
            valid = (
                (
                    key
                    in BOOL_SETTINGS
                    + (
                        "auto_sort",
                        "convert_to_mkv",
                        "fill_track_languages",
                        "write_metadata",
                        "library_weekly",
                        "auto_replace",
                        "music_better_version",
                        "find_suspect_flac",
                        "music_write_tags",
                        "music_replace_tags",
                        "book_write_series",
                        "book_replace_series",
                    )
                    and isinstance(value, bool)
                )
                or (
                    key == "library_trash_days"
                    and isinstance(value, int)
                    and not isinstance(value, bool)
                    and LIBRARY_TRASH_DAYS[0] <= value <= LIBRARY_TRASH_DAYS[1]
                )
                or (
                    key == "auto_sort_minutes"
                    and isinstance(value, int)
                    and not isinstance(value, bool)
                    and AUTO_SORT_MINUTES[0] <= value <= AUTO_SORT_MINUTES[1]
                )
                or (
                    key == "free_space_margin_gb"
                    and isinstance(value, int)
                    and not isinstance(value, bool)
                    and FREE_SPACE_MARGIN_GB[0] <= value <= FREE_SPACE_MARGIN_GB[1]
                )
                or (key in FORMAT_SETTINGS and isinstance(value, str) and value.strip())
                or (key == "file_mode" and value in FILE_MODES)
                or (key == "unsure_languages" and value in UNSURE_LANGUAGES)
                or (key == "language" and value in languages)
                or (
                    key in PREFERRED_API_SETTINGS
                    and value
                    in [
                        s.id
                        for s in get_services_by_media_type(PREFERRED_API_SETTINGS[key])
                    ]
                )
            )
            if not valid:
                raise InvalidSetting("invalid_value", key)

    # --------------------------------------------------------------- Keys

    def _key_fields(self) -> Iterator[tuple]:
        """(service, config key) of every key a service takes."""
        fields = vars(self._config.config)
        for service in get_all_services():
            keys = [service.config_key]
            if service.requires_secret:
                keys.append(service.secret_config_key)
            for key in keys:
                # Only the keys the settings can save.
                if key and key in fields:
                    yield service, key

    @staticmethod
    def services() -> Dict[str, List[Dict[str, str]]]:
        """The services a preferred_api_* setting can pick, per media type,
        and the comic services (AniList always, Comic Vine with a key: no
        setting picks them)."""
        return {
            media_type: [
                {"id": s.id, "name": s.name}
                for s in get_services_by_media_type(media_type)
            ]
            for media_type in (*PREFERRED_API_SETTINGS.values(), "comics")
        }

    def keys(self) -> List[Dict[str, Any]]:
        """The services and their keys: set or not, locked or not; no value."""
        services: Dict[str, Dict[str, Any]] = {}
        for service, key in self._key_fields():
            entry = services.setdefault(
                service.id,
                {
                    "service": service.id,
                    "name": service.name,
                    "media_type": service.media_type,
                    "url": service.api_key_url,
                    "keys": [],
                },
            )
            entry["keys"].append(
                {
                    "key": key,
                    "set": bool(self._config.get_user_value(key))
                    or self._config.from_env(key),
                    "locked": self._config.env_locked(key),
                }
            )
        return list(services.values())

    def _check_keys(self, keys: Dict[str, str]) -> None:
        """Raises InvalidSetting for an unknown key, or one an environment
        variable locks."""
        known = {key for _service, key in self._key_fields()}
        for key in keys:
            if key not in known:
                raise InvalidSetting("unknown_key", key)
            if self._config.env_locked(key):
                raise InvalidSetting("key_locked", key)

    # ------------------------------------------------------------- Update

    def update(
        self,
        values: Optional[Dict[str, Any]] = None,
        keys: Optional[Dict[str, str]] = None,
        folders: Optional[Dict[str, List[str]]] = None,
        notifications: Optional[Dict[str, str]] = None,
    ) -> None:
        """Change settings, keys (an empty value removes one), folders and
        notification fields (an empty value removes one).

        Everything is checked first: all of it is saved, or nothing.

        Raises:
            InvalidSetting: The first thing that cannot be saved.
        """
        values, keys, notifications = values or {}, keys or {}, notifications or {}
        self._check_values(values)
        self._check_keys(keys)
        self._check_notifications(notifications)
        cleaned = self._clean_folders(folders or {})
        for key, value in values.items():
            if key in SERVER_SETTINGS:
                with self._db.transaction() as db:
                    db.execute(
                        "INSERT OR REPLACE INTO options (key, value) VALUES (?, ?)",
                        (key, json.dumps(value)),
                    )
                continue
            self._config.set(key, value.strip() if isinstance(value, str) else value)
        for key, value in keys.items():
            self._config.set(key, value.strip())
        self._write_folders(cleaned)
        with self._db.transaction() as db:
            for key, value in notifications.items():
                value = (
                    value.strip().rstrip("/") if key in NOTIFY_URLS else value.strip()
                )
                if value:
                    db.execute(
                        "INSERT OR REPLACE INTO options (key, value) VALUES (?, ?)",
                        (f"notify_{key}", json.dumps(value)),
                    )
                else:
                    db.execute("DELETE FROM options WHERE key = ?", (f"notify_{key}",))


class UnreadableFolder(OSError):
    """A folder that is missing, or that the server cannot read."""


def browse(path: Optional[str] = None) -> Dict[str, Any]:
    """The subfolders of a folder of the server, for the folder browser of
    the settings: the browser cannot see the disks of the server.

    Args:
        path: An absolute path; the root of the file system when empty.

    Returns:
        {"path", "parent" (None at the root), "folders": [{"name", "path"}]},
        hidden folders left out, sorted by name, at most MAX_LISTED.

    Raises:
        UnreadableFolder: The path is not an absolute folder, or cannot be
            read.
    """
    folder = Path(path) if path else Path(Path.cwd().anchor)
    if not folder.is_absolute() or not folder.is_dir():
        raise UnreadableFolder(str(folder))
    folder = Path(os.path.normpath(folder))
    folders: List[Dict[str, str]] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.startswith("."):
                    continue
                try:
                    if entry.is_dir():
                        folders.append({"name": entry.name, "path": entry.path})
                except OSError:
                    continue
    except OSError as exc:
        raise UnreadableFolder(str(folder)) from exc
    folders.sort(key=lambda f: natural_key(Path(f["name"])))
    parent = folder.parent
    return {
        "path": str(folder),
        "parent": None if parent == folder else str(parent),
        "folders": folders[:MAX_LISTED],
    }


def as_dict(check: LinkCheck) -> Dict[str, Any]:
    return {
        "source": check.source,
        "destination": check.destination,
        "ok": check.ok,
        "problem": check.problem,
        "tested": check.tested,
    }
