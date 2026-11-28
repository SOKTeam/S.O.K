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
"""The audio and subtitle tracks of the videos of S.O.K Server.

An analysis reads the tracks of the videos of the Movies and TV tabs
(track_languages.read_tracks) and keeps them in the tracks table, with the
size and the date of each file: the next analyses read only the new or
changed files. A row then says, per file, how many tracks have no language
and, when fill_track_languages is on, those a rename would fill in from the
names (the text of the subtitles is read only while renaming).
"""

import json
import logging
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sok.file_operations.remux import MKV, mkv_name, mkvmerge_path
from sok.file_operations.track_languages import (
    AUDIO,
    FROM_TEXT,
    KINDS,
    SUBTITLES,
    UNKNOWN,
    Track,
    explain_languages,
    missing,
    original_language,
    plan_languages,
    read_tracks,
)
from sok.server.db import Database

logger = logging.getLogger(__name__)

# The tabs whose files are videos.
VIDEO_TYPES = ("movies", "tv")


def selected_candidate(row: Any) -> Optional[Dict[str, Any]]:
    """The search result picked for a row, or None."""
    if row["selected"] is None:
        return None
    candidates = json.loads(row["candidates"])
    if not 0 <= row["selected"] < len(candidates):
        return None
    return candidates[row["selected"]]


def titles_of(candidate: Optional[Dict[str, Any]]) -> List[str]:
    """The titles of a search result, whose words are not tags of a release
    name."""
    if not candidate:
        return []
    keys = ("title", "name", "original_title", "original_name")
    return [candidate[key] for key in keys if isinstance(candidate.get(key), str)]


def original_of(candidate: Optional[Dict[str, Any]]) -> Optional[str]:
    """The original language of a search result, if the service gives it."""
    return original_language((candidate or {}).get("original_language"))


class TrackCache:
    """The tracks read of the videos, in the tracks table."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def refresh(self, files: Iterable[str]) -> None:
        """Read the tracks of the files new or changed since their last read,
        and forget the files no longer analyzed. Blocks: run it in a thread.
        """
        files = list(dict.fromkeys(files))
        if mkvmerge_path() is None:
            return
        with self._db.transaction() as conn:
            known = {
                row["path"]: (row["size"], row["mtime_ns"])
                for row in conn.execute("SELECT path, size, mtime_ns FROM tracks")
            }
        found = []
        for path in files:
            try:
                stat = os.stat(path)
            except OSError:
                continue
            if known.get(path) == (stat.st_size, stat.st_mtime_ns):
                continue
            tracks = read_tracks(path)
            found.append(
                (
                    path,
                    stat.st_size,
                    stat.st_mtime_ns,
                    None
                    if tracks is None
                    else json.dumps([track.to_dict() for track in tracks]),
                )
            )
        kept = set(files)
        with self._db.transaction() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO tracks (path, size, mtime_ns, tracks)"
                " VALUES (?, ?, ?, ?)",
                found,
            )
            conn.executemany(
                "DELETE FROM tracks WHERE path = ?",
                [(path,) for path in known if path not in kept],
            )

    def tracks(self, files: List[str]) -> Dict[str, List[Track]]:
        """The tracks read of the files that have been, by path."""
        if not files:
            return {}
        with self._db.transaction() as conn:
            rows = conn.execute(
                "SELECT path, tracks FROM tracks WHERE tracks IS NOT NULL"
                f" AND path IN ({', '.join('?' * len(files))})",
                files,
            ).fetchall()
        return {
            row["path"]: [Track.from_dict(t) for t in json.loads(row["tracks"])]
            for row in rows
        }


# ------------------------------------------------------------ Choices


def stamp(path: str) -> Optional[List[int]]:
    """[size, mtime_ns] of a file, or None when it is gone."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    return [info.st_size, info.st_mtime_ns]


def _choice_key(kind: str, position: int) -> str:
    return f"{kind}:{position}"


def read_choices(row: Any) -> Dict[str, Any]:
    """The languages the user gave the tracks of a row: {"choices":
    {"audio:2": "ja"}, "forced": whether it goes without the languages it
    waits for, "files": {path: [size, mtime_ns]}}."""
    raw = row["track_choices"] if "track_choices" in row.keys() else None
    data = json.loads(raw) if raw else {}
    return {
        "choices": data.get("choices") or {},
        "forced": bool(data.get("forced")),
        "files": data.get("files") or {},
    }


def with_choice(
    row: Any, files: List[str], kind: str, position: int, language: Optional[str]
) -> str:
    """The track_choices of a row once a track gets a language (None: back
    to automatic), as JSON. The files of the row now are those it applies
    to: one changed or added later is not concerned."""
    data = read_choices(row)
    key = _choice_key(kind, position)
    if language:
        data["choices"][key] = language
    else:
        data["choices"].pop(key, None)
    data["files"] = {path: stamp(path) for path in files if stamp(path)}
    return json.dumps(data)


def with_forced(row: Any, files: List[str], forced: bool) -> str:
    """The track_choices of a row sorted without the languages it waits for
    ("Ranger sans ces langues"), or waiting again, as JSON. Like a choice,
    it holds for the files of the row now, while they do not change."""
    data = read_choices(row)
    data["forced"] = forced
    data["files"] = {path: stamp(path) for path in files if stamp(path)}
    return json.dumps(data)


def forced_for(row: Any, path: str) -> bool:
    """Whether a file of a row goes without the languages it waits for."""
    data = read_choices(row)
    known = data["files"].get(path)
    return data["forced"] and known is not None and stamp(path) == known


def choices_for(row: Any, path: str) -> Dict[Tuple[str, int], str]:
    """The choices of a row that apply to one of its files: none when the
    file changed since they were made."""
    data = read_choices(row)
    known = data["files"].get(path)
    if not data["choices"] or known is None or stamp(path) != known:
        return {}
    found: Dict[Tuple[str, int], str] = {}
    for key, language in data["choices"].items():
        kind, _, position = key.partition(":")
        if position.isdigit():
            found[(kind, int(position))] = language
    return found


# ------------------------------------------------------------ Describing


def _final_name(path: str, to_mkv: bool) -> str:
    name = os.path.basename(path)
    return mkv_name(name) if to_mkv else name


def describe_tracks(
    tracks: Optional[List[Track]],
    path: str,
    candidate: Optional[Dict[str, Any]],
    fill: bool,
    to_mkv: bool,
    choices: Optional[Dict[Tuple[str, int], str]] = None,
    writable: bool = True,
) -> Optional[Dict[str, Any]]:
    """What a row says of the tracks of a file, or None before a read.

    {"audio": n, "subtitles": n} without a language, and "filled": the
    languages a rename writes, when the video is an MKV once renamed
    (to_mkv: converted) and the file mode is not a hard link (writable):
    the choices of the user, and with fill on, those S.O.K is sure of from
    the names.
    """
    if tracks is None:
        return None
    counts = missing(tracks)
    filled: List[str] = []
    name = os.path.basename(path)
    if writable and _final_name(path, to_mkv).lower().endswith(MKV):
        plan = (
            plan_languages(tracks, name, titles_of(candidate), original_of(candidate))
            if fill
            else {}
        )
        for track in tracks:
            picked = (choices or {}).get((track.kind, track.position))
            if track.language is None and picked:
                plan[track.id] = picked
        filled = list(dict.fromkeys(plan[i] for i in sorted(plan)))
    return {**counts, "filled": filled}


# The kinds of track a row waits for, per unsure_languages setting.
WAITED = {"sort": (), "wait_audio": (AUDIO,), "wait_all": (AUDIO, SUBTITLES)}


def unsure(
    row: Any,
    files: List[str],
    tracks: Dict[str, List[Track]],
    fill: bool,
    to_mkv: bool,
    writable: bool,
    mode: str,
) -> bool:
    """Whether a row waits for the languages of its tracks (the
    unsure_languages setting): one of its videos has a track of a kind the
    setting waits for with no language once renamed, neither in the file,
    nor chosen, nor guessed for sure (with fill on).

    Never for what cannot be written (hard links, an MP4 not converted),
    for a text subtitle (read while renaming), or for a file sorted without
    them by hand (forced_for).
    """
    kinds = WAITED.get(mode, ())
    if not kinds or not writable:
        return False
    candidate = selected_candidate(row)
    titles, original = titles_of(candidate), original_of(candidate)
    for path in files:
        if path not in tracks or forced_for(row, path):
            continue
        if not _final_name(path, to_mkv).lower().endswith(MKV):
            continue
        choices = choices_for(row, path)
        explained = explain_languages(
            tracks[path], os.path.basename(path), titles, original
        )
        for track in tracks[path]:
            if track.language is not None or track.kind not in kinds:
                continue
            code, reason = explained.get(track.id, (None, UNKNOWN))
            if reason == FROM_TEXT or (track.kind, track.position) in choices:
                continue
            if not (fill and code):
                return True
    return False


def row_tracks(
    row: Any,
    files: List[str],
    tracks: Dict[str, List[Track]],
    fill: bool,
    to_mkv: bool,
    writable: bool,
) -> Optional[Dict[str, Any]]:
    """The tracks without a language of the videos of a row, for the user to
    give them one; None when none was read.

    One entry per track kind and place ("the 2nd audio track"), for all the
    files of the row: "missing" in how many of the "files" read, what S.O.K
    does ("language" and "reason", explain_languages, from the first file
    that misses it; a reason without a language says why not) and the
    user's "choice". "blocked": why nothing can be written: "link" (hard
    links) or "convert" (an MP4 without the conversion to MKV), else None.
    "auto": whether S.O.K writes its guesses (fill_track_languages).
    """
    read = [path for path in files if path in tracks]
    if not read:
        return None
    candidate = selected_candidate(row)
    titles, original = titles_of(candidate), original_of(candidate)
    choices = read_choices(row)["choices"]
    entries: Dict[Tuple[str, int], Dict[str, Any]] = {}
    counts: Dict[Tuple[str, int], int] = {}
    for path in read:
        explained = explain_languages(
            tracks[path], os.path.basename(path), titles, original
        )
        for track in tracks[path]:
            if track.language is not None:
                continue
            key = (track.kind, track.position)
            entry = entries.get(key)
            if entry is None:
                code, reason = explained.get(track.id, (None, UNKNOWN))
                entry = entries[key] = {
                    "kind": track.kind,
                    "position": track.position,
                    "name": track.name,
                    "codec": track.codec,
                    "channels": track.channels,
                    "text": track.text,
                    "missing": 0,
                    "language": code,
                    "reason": reason,
                    "choice": choices.get(_choice_key(*key)),
                }
            counts[key] = counts.get(key, 0) + 1
    for key, entry in entries.items():
        entry["missing"] = counts[key]
    blocked = None
    if not writable:
        blocked = "link"
    elif any(not _final_name(path, to_mkv).lower().endswith(MKV) for path in read):
        blocked = "convert"
    order = {kind: i for i, kind in enumerate(KINDS)}
    data = read_choices(row)
    return {
        "files": len(read),
        "blocked": blocked,
        # Whether the row was let go without the languages it waited for.
        "forced": data["forced"],
        "auto": fill,
        "original": original,
        "tracks": sorted(
            entries.values(), key=lambda e: (order[e["kind"]], e["position"])
        ),
    }
