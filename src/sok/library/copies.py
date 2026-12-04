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
"""An item the library already has: what a sort does with it.

The desktop (Movies and TV Shows screens) and S.O.K Server check, for each
Ready item, whether the library already has its files (better_version). An
item then holds a Verdict per file (None for a file the library lacks) and
is in one of these states:

- "" : nothing in the library, sorted as usual;
- BETTER: a better version of a copy; it waits for "Replace";
- UNSURE: the quality of a copy is unknown; it waits for "Replace" too;
- LEFT: every file is already there, as good or better: never sorted,
  unless the user taps "Replace anyway";
- PARTIAL: a season pack whose files the library lacks go, the others
  (already there, as good) stay.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sok.library.better_version import (
    BETTER,
    NOT_BETTER,
    UNSURE,
    Quality,
    Verdict,
    find_existing,
    is_audio,
    judge,
    kept_subtitles,
    subtitle_languages,
)

__all__ = [
    "LEFT",
    "PARTIAL",
    "state",
    "waits",
    "files_to_sort",
    "replacing",
    "compare_pairs",
    "needs_file",
    "sure",
    "verdict_to_dict",
    "verdict_from_dict",
]

LEFT = "left"
PARTIAL = "partial"

Copies = Sequence[Optional[Verdict]]


def state(files: Sequence[Path], copies: Optional[Copies]) -> str:
    """BETTER, UNSURE, LEFT, PARTIAL or "" (see the module)."""
    found = [v for v in (copies or []) if v is not None]
    if not found:
        return ""
    kinds = {v.verdict for v in found}
    if BETTER in kinds:
        return BETTER
    if UNSURE in kinds:
        return UNSURE
    if len(found) == len(files):
        return LEFT
    return PARTIAL


def waits(files: Sequence[Path], copies: Optional[Copies], replace: bool) -> bool:
    """Whether the item waits for the user: a better or unsure copy."""
    return not replace and state(files, copies) in (BETTER, UNSURE)


def files_to_sort(
    files: Sequence[Path], copies: Optional[Copies], replace: bool
) -> List[Path]:
    """The files of the item a sort moves now.

    Without "Replace": all of them when the library has none, the ones it
    lacks for a PARTIAL pack, none otherwise. With "Replace": all but the
    ones already there as good, unless every copy is (Replace anyway).
    """
    now = state(files, copies)
    pairs = list(zip(files, copies or [None] * len(files)))
    if not now:
        return list(files)
    if not replace:
        if now == PARTIAL:
            return [file for file, verdict in pairs if verdict is None]
        return []
    if now == LEFT:
        return list(files)
    return [
        file
        for file, verdict in pairs
        if verdict is None or verdict.verdict != NOT_BETTER
    ]


def replacing(
    files: Sequence[Path], copies: Optional[Copies], chosen: Sequence[Path]
) -> Dict[str, str]:
    """Source file -> the copy of the library it replaces, for the files
    chosen."""
    wanted = {str(f) for f in chosen}
    return {
        str(file): verdict.old_path
        for file, verdict in zip(files, copies or [])
        if verdict is not None and str(file) in wanted
    }


def sure(copies: Optional[Copies]) -> bool:
    """Whether a better version is sure: better, and no copy unsure."""
    kinds = {v.verdict for v in (copies or []) if v is not None}
    return BETTER in kinds and UNSURE not in kinds


def compare_pairs(
    pairs: Sequence[Tuple[Path, Path]], history: Any, read_file: bool
) -> List[Optional[Verdict]]:
    """A Verdict per (source file, target): the copy the library has at or
    near the target against the file; None when it has none. With
    read_file, the files are read too (mkvmerge): the qualities and the
    subtitle tracks of the new file."""
    from sok.file_operations.subtitles import plan_subtitles
    from sok.file_operations.track_languages import read_tracks
    from sok.file_operations.video_operations import VideoFileOperations

    extensions = VideoFileOperations().supported_extensions
    verdicts: List[Optional[Verdict]] = []
    for source, target in pairs:
        old = find_existing(target, source)
        if old is None:
            verdicts.append(None)
            continue
        if is_audio(source):
            # A track has no subtitles; its header is read whatever
            # read_file says (quick, no MKVToolNix).
            verdicts.append(judge(source, old, history, True))
            continue
        verdict = judge(source, old, history, read_file)
        languages = subtitle_languages(
            [Path(t) for _, t in plan_subtitles(source, str(target), extensions)],
            (read_tracks(str(source)) or []) if read_file else [],
        )
        verdict.kept_subtitles = [p.name for p in kept_subtitles(old, languages)]
        verdicts.append(verdict)
    return verdicts


def needs_file(verdicts: Copies) -> bool:
    """Whether reading the files could tell more: a resolution unknown (a
    video; a track reads its own header)."""
    return any(
        v is not None
        and not (v.old.format or v.new.format)
        and (not v.old.resolution or not v.new.resolution)
        for v in verdicts
    )


# ----------------------------------------------------------------- stored


def _quality_to_dict(quality: Quality) -> Dict[str, Any]:
    return {
        "resolution": quality.resolution,
        "hdr": quality.hdr,
        "codec": quality.codec,
        "source": quality.source,
        "read_from": quality.read_from,
        "format": quality.format,
        "lossless": quality.lossless,
        "bitrate": quality.bitrate,
        "bits": quality.bits,
        "sample_rate": quality.sample_rate,
    }


def _quality_from_dict(data: Dict[str, Any]) -> Quality:
    return Quality(
        int(data.get("resolution") or 0),
        data.get("hdr"),
        int(data.get("codec") or 0),
        int(data.get("source") or 0),
        str(data.get("read_from") or ""),
        format=str(data.get("format") or ""),
        lossless=data.get("lossless"),
        bitrate=int(data.get("bitrate") or 0),
        bits=int(data.get("bits") or 0),
        sample_rate=int(data.get("sample_rate") or 0),
    )


def verdict_to_dict(verdict: Optional[Verdict]) -> Optional[Dict[str, Any]]:
    """A Verdict as JSON data (S.O.K Server keeps them in the database)."""
    if verdict is None:
        return None
    return {
        "verdict": verdict.verdict,
        "reason": verdict.reason,
        "new": _quality_to_dict(verdict.new),
        "old": _quality_to_dict(verdict.old),
        "old_path": verdict.old_path,
        "new_size": verdict.new_size,
        "old_size": verdict.old_size,
        "kept_subtitles": list(verdict.kept_subtitles),
    }


def verdict_from_dict(data: Optional[Dict[str, Any]]) -> Optional[Verdict]:
    """The Verdict of verdict_to_dict."""
    if not data:
        return None
    return Verdict(
        str(data["verdict"]),
        str(data.get("reason") or ""),
        _quality_from_dict(data.get("new") or {}),
        _quality_from_dict(data.get("old") or {}),
        str(data.get("old_path") or ""),
        new_size=data.get("new_size"),
        old_size=data.get("old_size"),
        kept_subtitles=list(data.get("kept_subtitles") or []),
    )
