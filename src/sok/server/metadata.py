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
"""What S.O.K Server writes into the videos it renames (write_metadata).

A movie gets the title, the date and the summary of its search result,
with the director and the genres of its details: one more request to the
video service per movie, made only while renaming. An episode gets the
title of its series, the season and the number read from its name before
the rename, and the title of the episode the analysis fetched. Both get the
poster of their search result (file_operations/file_metadata.py).
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from sok.file_operations.file_metadata import VideoInfo
from sok.server.tracks import selected_candidate


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _names(value: Any) -> List[str]:
    """Names from a list of {"name"} or of strings, or a "A, B" string."""
    if isinstance(value, str):
        items: List[Any] = value.split(",")
    elif isinstance(value, list):
        items = value
    else:
        return []
    names: List[str] = []
    for item in items:
        name = _text(item.get("name") if isinstance(item, dict) else item)
        if name and name not in names and name.upper() != "N/A":
            names.append(name)
    return names


def directors_of(details: Optional[Dict[str, Any]]) -> List[str]:
    """The directors of a movie: TMDB credits, or the "Director" of OMDb."""
    if not details:
        return []
    crew = (details.get("credits") or {}).get("crew") or []
    names = _names(
        [
            person
            for person in crew
            if isinstance(person, dict) and person.get("job") == "Director"
        ]
    )
    return names or _names(details.get("directors") or details.get("Director"))


def genres_of(details: Optional[Dict[str, Any]]) -> List[str]:
    """The genres of a movie: TMDB {"name"} objects, strings, or "A, B"."""
    if not details:
        return []
    return _names(details.get("genres") or details.get("Genre"))


def _number(value: Any) -> Optional[int]:
    """A season or episode number: an int, or digits from a name pattern."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = _text(value)
    return int(text) if text.isdigit() else None


def _year(date: str) -> Optional[int]:
    return int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None


def video_info(
    row: Any,
    source: str,
    details: Optional[Dict[str, Any]] = None,
    episode_of: Optional[Any] = None,
) -> Optional[VideoInfo]:
    """What to write into a video of a row, None before a match.

    Args:
        row: The row of the video (rows table).
        source: Its path before the rename: its name gives an episode's
            season and number.
        details: A movie's details with its credits (Searcher.movie_details).
        episode_of: Reads the season and episode of a file name
            (VideoFileOperations.extract_info_from_filename).
    """
    candidate = selected_candidate(row)
    if not candidate:
        return None
    title = _text(candidate.get("title") or candidate.get("name"))
    if not title:
        return None
    if row["media_type"] == "tv":
        info = VideoInfo(title=title, series=title)
        parsed = episode_of(Path(source).name) if episode_of else {}
        season, episode = _number(parsed.get("season")), _number(parsed.get("episode"))
        if season is not None and episode is not None:
            info.season, info.episode = season, episode
            saved = json.loads(row["details"]) if row["details"] else {}
            code = f"S{season:02d}E{episode:02d}"
            info.episode_title = _text((saved.get("episodes") or {}).get(code))
        return info
    details = details or {}
    date = _text(details.get("release_date") or candidate.get("release_date"))
    return VideoInfo(
        title=_text(details.get("title")) or title,
        year=_year(date),
        date=date or None,
        directors=directors_of(details),
        genres=genres_of(details),
        summary=_text(details.get("overview") or candidate.get("overview")),
    )


def poster_path(row: Any) -> Optional[str]:
    """The poster of the search result picked for a row."""
    candidate = selected_candidate(row) or {}
    path = candidate.get("poster_path")
    return path if isinstance(path, str) and path else None
