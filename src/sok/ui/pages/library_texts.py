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
"""The words of the library screen, from a finding of the last check.

Kept apart from the widgets so the tests read them without a window. The
texts are those of the screen of S.O.K Server (keys web_library_*): the app
and the server say the same thing.
"""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any, Dict, List, Optional

from sok.ui.i18n import decimal, number, tr, trn

# The state of a finding on the screen.
READY = "ready"
PICK = "pick"
IDENT = "ident"
INFO = "info"
LEFT = "left"
STATUSES = (READY, PICK, IDENT, INFO, LEFT)

FOLDER_KINDS = ("empty_folder", "no_media_folder")
SEASON_FOLDER = re.compile(
    r"^(season|saison|staffel|temporada|stagione|sezon|сезон|s)\s*\d+$", re.IGNORECASE
)


def name(path: str) -> str:
    return PurePath(path).name if path else ""


def parent(path: str) -> str:
    return str(PurePath(path).parent) if path else ""


def stem(path: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]{2,4}$", "", name(path))


def kept_of(finding: Dict[str, Any], keep: Dict[str, int]) -> Optional[int]:
    """The copy kept of a duplicate: the user's, else the best one."""
    if finding["id"] in keep:
        return keep[finding["id"]]
    return finding["details"].get("keep")


def status_of(finding: Dict[str, Any], keep: Dict[str, int]) -> str:
    if finding.get("left"):
        return LEFT
    if finding["kind"] == "unidentified":
        return IDENT
    if finding["kind"] == "duplicate":
        return PICK if kept_of(finding, keep) is None else READY
    return READY if finding.get("ready") else INFO


def act_text(finding: Dict[str, Any], status: str) -> str:
    """The words of the action, at the end of a row."""
    if status == LEFT:
        return tr("web_library_act_left", "Left")
    if status == PICK:
        return tr("web_library_act_pick", "To pick")
    if status == IDENT:
        return tr("web_library_act_ident", "To identify")
    if status == INFO:
        return tr("web_library_act_info", "For info")
    kind = finding["kind"]
    if kind == "name_format":
        return tr("web_library_act_rename", "Rename")
    if kind == "wrong_season_folder":
        return tr("web_library_act_move", "Move")
    if kind == "empty_folder":
        return tr("web_library_act_delete", "Delete")
    return tr("web_library_act_trash", "To the trash")


def season_word(number: int) -> str:
    return tr("web_library_season", "Season {n}").format(n=number)


def row_title(finding: Dict[str, Any]) -> str:
    kind = finding["kind"]
    if kind == "name_format" and finding.get("target"):
        return stem(finding["target"])
    if kind in ("wrong_season_folder", "name_format"):
        return stem(finding["title"])
    folder = finding.get("folder")
    if folder and kind in FOLDER_KINDS:
        # "Lost/Season 1": a season folder says nothing without its series.
        if SEASON_FOLDER.match(name(folder)):
            return f"{name(parent(folder))}/{name(folder)}"
        return name(folder)
    return finding["title"]


def reason_text(finding: Dict[str, Any]) -> str:
    details = finding["details"]
    count = len(details.get("candidates") or [])
    reason = details.get("reason")
    if reason == "several":
        return trn(
            "web_library_reason_several",
            count,
            "{n} series of this name",
            "{n} series of this name",
        )
    if reason == "editions":
        return trn(
            "web_library_reason_editions",
            count,
            "{n} edition that differs",
            "{n} editions that differ",
        )
    if reason == "other_tracks":
        return tr(
            "web_library_reason_other_tracks", "a track is not on the album found"
        )
    if finding["media_type"] == "music":
        return tr("web_library_reason_unknown_album", "album not found")
    return tr("web_library_reason_unknown_series", "series not found")


def clue_text(clue: Dict[str, Any]) -> str:
    """Why a track is a suspect FLAC: "highs cut at 16.4 kHz", "MP3 encoder
    traces"."""
    if clue.get("clue") == "grid" and clue.get("codec"):
        return tr("web_flac_grid", "{codec} encoder traces").format(codec=clue["codec"])
    if clue.get("cutoff_hz"):
        return tr("web_flac_cut", "highs cut at {khz} kHz").format(
            khz=decimal(clue["cutoff_hz"] / 1000)
        )
    return ""


def suspect_sub(finding: Dict[str, Any]) -> str:
    """The row of a suspect_flac finding: "3 tracks of 11 suspect · highs cut
    at 16.4 kHz"."""
    details = finding["details"]
    count = trn(
        "web_library_suspect_sub",
        len(details.get("suspect") or []),
        "{n} track of {total} suspect",
        "{n} tracks of {total} suspect",
    ).replace("{total}", number(details.get("tracks") or 0))
    clue = clue_text(details)
    return f"{count} · {clue}" if clue else count


def row_sub(finding: Dict[str, Any], keep: Dict[str, int]) -> str:
    details = finding["details"]
    kind = finding["kind"]
    if kind == "duplicate":
        kept = kept_of(finding, keep)
        items = details.get("items") or []
        if kept is None:
            return trn("web_library_copies", len(items), "{n} copy", "{n} copies")
        return tr("web_library_keep_sub", "keep {name}, the other to the trash").format(
            name=name(items[kept][0]) if kept < len(items) else ""
        )
    if kind == "formats":
        return " · ".join(details.get("formats") or [])
    if kind == "name_format":
        if finding.get("target"):
            files = finding.get("files") or []
            was = name(files[0]["path"]) if files else finding["title"]
            return tr("web_was", "was {name}").format(name=was)
        return tr("web_library_no_name", "no name to propose")
    if kind == "wrong_season_folder":
        return tr("web_library_season_sub", "in {from}, goes to {to}").format(
            **{
                "from": season_word(details.get("folder_season") or 0),
                "to": season_word(details.get("season") or 0),
            }
        )
    if kind == "missing_episodes":
        missing = details.get("missing") or []
        seasons: List[int] = []
        for item in missing:
            if item["season"] not in seasons:
                seasons.append(item["season"])
        episodes = trn(
            "web_library_episodes_missing",
            len(missing),
            "{n} episode missing",
            "{n} episodes missing",
        )
        return f"{', '.join(season_word(n) for n in seasons)} · {episodes}"
    if kind == "missing_tracks":
        return trn(
            "web_library_tracks_missing",
            len(details.get("missing") or []),
            "{n} track missing",
            "{n} tracks missing",
        )
    if kind == "missing_volumes":
        return trn(
            "web_library_volumes_missing",
            len(details.get("missing") or []),
            "{n} volume missing",
            "{n} volumes missing",
        )
    if kind == "unidentified":
        return reason_text(finding)
    if kind == "not_compared":
        return tr("web_library_not_compared_sub", "numbered otherwise: not compared")
    if kind == "suspect_flac":
        return suspect_sub(finding)
    return finding.get("folder") or ""


def candidate_title(candidate: Dict[str, Any]) -> str:
    title = candidate.get("name") or candidate.get("title") or ""
    return f"{title} ({candidate['year']})" if candidate.get("year") else title


def none_text(finding: Dict[str, Any]) -> str:
    if finding["media_type"] == "music":
        return tr("web_library_none_album", "None of these editions")
    return tr("web_library_none_series", "None of these series")


def left_reason(reason: str) -> str:
    if reason == "changed":
        return tr("web_library_left_changed", "changed since the check")
    if reason == "occupied":
        return tr("web_library_left_occupied", "another file has this name")
    if reason == "not_empty":
        return tr("web_library_left_not_empty", "the folder is no longer empty")
    return tr("web_library_left_failed", "could not be moved")


def joined(parts: List[str]) -> str:
    """ "a, b and c"."""
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return tr("web_library_and", "{list} and {last}").format(
        list=", ".join(parts[:-1]), last=parts[-1]
    )


def lead_counts(counts: Dict[str, int]) -> str:
    """ "5 ready, 1 to identify and 4 for info"."""
    parts = []
    for status, key, one, other in (
        (READY, "web_library_n_ready", "{n} ready", "{n} ready"),
        (PICK, "web_library_n_pick", "{n} to pick", "{n} to pick"),
        (IDENT, "web_library_n_ident", "{n} to identify", "{n} to identify"),
        (INFO, "web_library_n_info", "{n} for info", "{n} for info"),
    ):
        if counts.get(status):
            parts.append(trn(key, counts[status], one, other))
    return joined(parts)


def done_parts(findings: List[Dict[str, Any]]) -> List[str]:
    """What a fix did: "1 renamed", "2 to the trash", "1 folder removed"."""

    def count(*kinds: str) -> int:
        return sum(1 for f in findings if f["kind"] in kinds)

    parts = []
    for n, key, one, other in (
        (
            count("name_format"),
            "web_library_done_renamed",
            "{n} renamed",
            "{n} renamed",
        ),
        (
            count("wrong_season_folder"),
            "web_library_done_moved",
            "{n} moved",
            "{n} moved",
        ),
        (
            count("duplicate", "no_media_folder"),
            "web_library_done_trash",
            "{n} to the trash",
            "{n} to the trash",
        ),
        (
            count("empty_folder"),
            "web_library_done_removed",
            "{n} folder removed",
            "{n} folders removed",
        ),
    ):
        if n:
            parts.append(trn(key, n, one, other))
    return parts


def warnings_of(report: Dict[str, Any], type_names: Dict[str, str]) -> List[str]:
    """Why the check is partial: a folder unplugged or unreadable, a
    service that stopped."""
    found = []
    for root in report.get("roots") or []:
        if not root.get("available"):
            found.append(
                tr(
                    "web_library_root_gone",
                    "The folder {path} is not there: its media are not checked.",
                ).format(path=root["path"])
            )
        elif root.get("unreadable"):
            found.append(
                trn(
                    "library_unreadable",
                    len(root["unreadable"]),
                    "S.O.K cannot read {n} folder of {path}.",
                    "S.O.K cannot read {n} folders of {path}.",
                ).replace("{path}", root["path"])
            )
    texts = {
        "quota": (
            "web_library_online_quota",
            "{type}: the service reached its quota for the day. The next check goes on.",
        ),
        "offline": (
            "web_library_online_offline",
            "{type}: the service did not answer.",
        ),
        "no_key": (
            "web_library_online_no_key",
            "{type}: what is missing is not looked up without a key (Settings).",
        ),
        "error": ("web_library_online_error", "{type}: the service gave an error."),
    }
    for media_type, state in (report.get("online") or {}).items():
        if state in texts:
            key, default = texts[state]
            found.append(
                tr(key, default).format(type=type_names.get(media_type, media_type))
            )
    return found


COUNT_KEYS = ("movies", "series", "episodes", "tracks", "books", "comics", "games")


def count_fields(
    counts: Dict[str, int],
    names: Dict[str, str],
    unavailable: Optional[List[str]] = None,
) -> List[tuple]:
    """What the library holds, line by line: (name, value, unavailable). A
    media type whose folder is not there reads "unavailable", never zero."""
    gone = set(unavailable or [])
    n = {key: number(counts.get(key, 0)) for key in COUNT_KEYS}
    values = {
        "movies": n["movies"],
        "tv": tr(
            "web_library_series_episodes", "{series} · {episodes} episodes"
        ).format(series=n["series"], episodes=n["episodes"]),
        "music": trn(
            "web_library_tracks",
            counts.get("tracks", 0),
            "{n} track",
            "{n} tracks",
            n["tracks"],
        ),
        "books": tr("web_library_books_comics", "{n} · {comics} comics").format(
            n=n["books"], comics=n["comics"]
        )
        if counts.get("comics")
        else n["books"],
        "games": n["games"],
    }
    return [
        (
            names[t],
            tr("web_library_unavailable", "unavailable") if t in gone else values[t],
            t in gone,
        )
        for t in ("movies", "tv", "music", "books", "games")
    ]
