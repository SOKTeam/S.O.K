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
"""What the user told the check about series and albums it could not identify.

When the online check is not sure which series or album a folder is, it
reports it as UNIDENTIFIED and the user picks it, once: the choice is kept
in `library-choices.json` in the data folder, and the next checks use it.
"None of these" is kept too, so the question is not asked again.

The findings the user leaves as they are ("Leave as is") are kept here too,
by finding id: they do not come back at the next checks.

The choices are found again by the folder name ("The Office (2005)",
"Daft Punk - Discovery"), not its path: they hold when the library moves to
another disk. Unlike the cache, they never expire.
"""

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from sok.core.batch import normalize_title

logger = logging.getLogger(__name__)

CHOICES_FILE = "library-choices.json"


def series_key(name: str) -> str:
    return "tv:" + normalize_title(name)


def album_key(artist: str, album: str) -> str:
    return f"music:{normalize_title(artist)}:{normalize_title(album)}"


def left_key(finding_id: str) -> str:
    return "left:" + finding_id


class LibraryChoices:
    """The identities the user picked, by folder name."""

    def __init__(self, path: Optional[Path]):
        """Read the choices. A missing or broken file means no choice yet.

        Args:
            path: The choices file, or None to keep them in memory only.
        """
        self.path = path
        self._choices: Dict[str, Dict[str, Any]] = {}
        if path is None:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                self._choices = data
        except (OSError, ValueError):
            pass

    def series(self, name: str) -> Optional[Dict[str, Any]]:
        """{"id": TMDB id}, {"id": None} for "none of these", or None."""
        return self._choices.get(series_key(name))

    def album(self, artist: str, album: str) -> Optional[Dict[str, Any]]:
        """{"source", "id"}, {"id": None} for "none of these", or None."""
        return self._choices.get(album_key(artist, album))

    def choose_series(self, name: str, tmdb_id: Optional[str]) -> None:
        """Keep the TMDB id of a series; None: it is none of the candidates."""
        self._choices[series_key(name)] = {"id": tmdb_id}

    def choose_album(
        self,
        artist: str,
        album: str,
        source: Optional[str],
        album_id: Optional[str],
        poster: Optional[str] = None,
    ) -> None:
        """Keep the edition of an album (and its cover); None: it is none of
        the candidates."""
        self._choices[album_key(artist, album)] = {
            "source": source,
            "id": album_id,
            "poster": poster,
        }

    def leave(self, finding_id: str, title: str = "") -> None:
        """Leave a finding as it is: the next checks no longer show it."""
        self._choices[left_key(finding_id)] = {"title": title}

    def show_again(self, finding_id: str) -> None:
        """Show again a finding left as it is."""
        self._choices.pop(left_key(finding_id), None)

    def is_left(self, finding_id: str) -> bool:
        return left_key(finding_id) in self._choices

    def forget(self, key: str) -> None:
        self._choices.pop(key, None)

    def save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                json.dump(self._choices, out, ensure_ascii=False, indent=1)
            os.replace(name, self.path)
        except OSError as exc:
            logger.warning("Could not save the library choices: %s", exc)
