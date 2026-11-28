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
"""The languages of the audio and subtitle tracks inside the videos.

A track without a language ("und") makes Jellyfin, Plex or a TV pick the
wrong sound or subtitles. S.O.K Server reads the tracks of each video it
analyzes (mkvmerge of MKVToolNix, which reads MKV, MP4 and TS alike) and
says how many have no language. When the fill_track_languages setting is
on, a rename writes the language of those it is sure of into the MKV, with
mkvpropedit: only the header changes, the file is not written again.

A track gets a language only when it is sure, in this order:

1. its name says it ("French AC3 5.1", "VFF", "English SDH");
2. a text subtitle (SRT, ASS) is read, with the strict guess of the
   external subtitles (subtitle_language.guess_language); a picture
   subtitle (PGS, VobSub) has only its name;
3. the only audio track of a video gets the language the file name gives
   after the year or the episode (FRENCH, VFF, GERMAN…). With no such word,
   or VOSTFR (original version), it gets the original language of the movie
   or series (TMDB, TVDB). A MULTI file, or one with several audio tracks,
   keeps what its track names say: never a guess.

Never with hard links (the file is the torrent's), and in an MKV only: an
MP4 or a TS gets its languages when it is converted to MKV (remux.py).
"""

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sok.file_operations.remux import MKV, mkvmerge_path
from sok.file_operations.subtitle_language import (
    WORD_LANGUAGES,
    dialogue,
    guess_language,
    read_text,
)

logger = logging.getLogger(__name__)

__all__ = [
    "AUDIO",
    "SUBTITLES",
    "Track",
    "TrackLanguageError",
    "mkvpropedit_path",
    "read_tracks",
    "missing",
    "plan_languages",
    "fill_languages",
]

AUDIO = "audio"
SUBTITLES = "subtitles"
KINDS = (AUDIO, SUBTITLES)

# Languages that are not one.
UNDEFINED = ("", "und", "zxx", "mis")
# The longest a read of the tracks may take (a sleeping disk).
READ_TIMEOUT = 60
# The longest the text of a subtitle track may take to come out: the
# subtitles are spread over the whole video.
EXTRACT_TIMEOUT = 15 * 60
# What is read of a subtitle track for its language.
MAX_TEXT_BYTES = 1024 * 1024

# Words of a release name for the language of its sound, after its year or
# its episode. ORIGINAL: original version; MULTI: several languages.
ORIGINAL = "original"
MULTI = "multi"
_RELEASE_WORDS: Dict[str, str] = {
    **{
        word: code
        for word, code in WORD_LANGUAGES.items()
        # The full names only: "it", "de" or "no" are words of titles too.
        if len(word) >= 5 and word not in ("vostfr",)
    },
    "truefrench": "fr",
    "vff": "fr",
    "vfq": "fr",
    "vfi": "fr",
    "vf": "fr",
    "vf2": "fr",
    "vof": "fr",
    "ita": "it",
    "ger": "de",
    "esp": "es",
    "rus": "ru",
    "pldub": "pl",
    "vostfr": ORIGINAL,
    "vost": ORIGINAL,
    "subfrench": ORIGINAL,
    "vo": ORIGINAL,
    "multi": MULTI,
    "dual": MULTI,
    "dl": MULTI,
}
# A year or an episode: the words of a release name after it are tags.
_MARKER = re.compile(
    r"(?<![a-z0-9])(?:(?:19|20)\d{2}|s\d{1,2}e\d{1,3}|\d{1,2}x\d{2,3})(?![a-z0-9])",
    re.IGNORECASE,
)
_NAME_WORDS = re.compile(r"[^\W_]+")
# A track name this short may say its language with a code: "FR", "ENG".
SHORT_NAME = 3

# Why a track gets a language (explain_languages), or why it does not.
FROM_NAME = "name"
FROM_RELEASE = "release"
FROM_ORIGINAL = "original"
FROM_TEXT = "text"
FROM_CHOICE = "choice"
MULTI_RELEASE = "multi"
SEVERAL_AUDIO = "several"
PICTURE = "picture"
UNKNOWN = "unknown"

# The languages a user can give a track: those S.O.K knows.
LANGUAGE_CODES = tuple(sorted(set(WORD_LANGUAGES.values())))


class TrackLanguageError(OSError):
    """The languages could not be written; the video stays as it was."""


@dataclass(frozen=True)
class Track:
    """An audio or subtitle track of a video, as mkvmerge reads it."""

    # mkvmerge's id, for mkvextract.
    id: int
    # The number of the track in an MKV (mkvpropedit track:@N), else None.
    number: Optional[int]
    kind: str
    # Its language, None when it has none.
    language: Optional[str]
    name: str = ""
    # A text subtitle (SRT, ASS…) that can be read.
    text: bool = False
    codec_id: str = ""
    # Its place among the tracks of its kind, from 1: the second audio track
    # stays the second once converted to MKV, its id may not.
    position: int = 0
    # What the interface shows of it: "AAC", 6 channels.
    codec: str = ""
    channels: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Track":
        number = data.get("number")
        language = data.get("language")
        channels = data.get("channels")
        return cls(
            id=int(data["id"]),
            number=number if isinstance(number, int) else None,
            kind=str(data["kind"]),
            language=language if isinstance(language, str) else None,
            name=str(data.get("name") or ""),
            text=bool(data.get("text")),
            codec_id=str(data.get("codec_id") or ""),
            position=int(data.get("position") or 0),
            codec=str(data.get("codec") or ""),
            channels=channels if isinstance(channels, int) else None,
        )


def _program(variable: str, name: str) -> Optional[str]:
    """A program of MKVToolNix: the environment variable, next to mkvmerge,
    or on the PATH."""
    configured = os.environ.get(variable, "").strip()
    if configured:
        return configured if os.path.isfile(configured) else None
    mkvmerge = mkvmerge_path()
    if mkvmerge:
        folder, base = os.path.split(mkvmerge)
        sibling = os.path.join(folder, base.replace("mkvmerge", name))
        if sibling != mkvmerge and os.path.isfile(sibling):
            return sibling
    return shutil.which(name)


def mkvpropedit_path() -> Optional[str]:
    """mkvpropedit, which writes the languages (SOK_MKVPROPEDIT)."""
    return _program("SOK_MKVPROPEDIT", "mkvpropedit")


def mkvextract_path() -> Optional[str]:
    """mkvextract, which gives the text of a subtitle (SOK_MKVEXTRACT)."""
    return _program("SOK_MKVEXTRACT", "mkvextract")


def _language(properties: Dict[str, Any]) -> Optional[str]:
    """The language of a track: its IETF tag ("pt-BR"), else its ISO 639-2
    code ("fre"), None when it has none."""
    for key in ("language_ietf", "language"):
        value = properties.get(key)
        if isinstance(value, str) and value.strip().lower() not in UNDEFINED:
            return value.strip()
    return None


def read_tracks(path: str, timeout: float = READ_TIMEOUT) -> Optional[List[Track]]:
    """The audio and subtitle tracks of a video, or None when mkvmerge is
    missing or cannot read it."""
    program = mkvmerge_path()
    if program is None:
        return None
    try:
        result = subprocess.run(
            [program, "--identification-format", "json", "--identify", path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        info = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        logger.warning("Cannot read the tracks of %s: %s", path, exc)
        return None
    if not isinstance(info, dict):
        return None
    container = info.get("container") or {}
    if not container.get("recognized") or not container.get("supported"):
        return None
    matroska = container.get("type") == "Matroska"
    tracks: List[Track] = []
    places = {kind: 0 for kind in KINDS}
    for track in info.get("tracks") or []:
        kind = track.get("type")
        if kind not in KINDS:
            continue
        properties = track.get("properties") or {}
        number = properties.get("number")
        channels = properties.get("audio_channels")
        places[kind] += 1
        tracks.append(
            Track(
                id=int(track.get("id", len(tracks))),
                number=number if matroska and isinstance(number, int) else None,
                kind=kind,
                language=_language(properties),
                name=str(properties.get("track_name") or ""),
                text=bool(properties.get("text_subtitles")),
                codec_id=str(properties.get("codec_id") or ""),
                position=places[kind],
                codec=str(track.get("codec") or ""),
                channels=channels if isinstance(channels, int) else None,
            )
        )
    return tracks


def missing(tracks: Iterable[Track]) -> Dict[str, int]:
    """How many audio and subtitle tracks have no language."""
    counts = {kind: 0 for kind in KINDS}
    for track in tracks:
        if track.language is None:
            counts[track.kind] += 1
    return counts


# ------------------------------------------------------------------ Guessing


def _words(text: str) -> List[str]:
    """The words of a name, folded and without accents: "Français" →
    ["francais"]."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    return _NAME_WORDS.findall(
        "".join(c for c in folded if not unicodedata.combining(c))
    )


def language_from_track_name(
    name: str, kind: str = AUDIO, original: Optional[str] = None
) -> Optional[str]:
    """The language a track name says, only when it says one.

    A code ("FR", "ENG") counts in a short name only: "Commentary: is it
    true?" is not Italian. For a sound, "VO" or "Original" is the original
    language; for a subtitle, "VOSTFR" is French.
    """
    words = _words(name)
    letters = [word for word in words if word.isalpha()]
    found = set()
    for word in words:
        code = _RELEASE_WORDS.get(word) if kind == AUDIO else None
        if code is None and (len(word) >= 5 or len(letters) <= SHORT_NAME):
            code = WORD_LANGUAGES.get(word)
        if code == ORIGINAL or (kind == AUDIO and word == "original"):
            code = original
        if code and code != MULTI:
            found.add(code)
    if "pt-BR" in found:
        found.discard("pt")
    return found.pop() if len(found) == 1 else None


def release_words(filename: str, titles: Iterable[str] = ()) -> List[str]:
    """The tags of a release name: its words after the last year or episode,
    or without one, its words that are not those of a title."""
    stem = os.path.splitext(os.path.basename(filename))[0]
    markers = list(_MARKER.finditer(stem))
    if markers:
        return _words(stem[markers[-1].end() :])
    title_words = {word for title in titles if title for word in _words(title)}
    return [word for word in _words(stem) if word not in title_words]


def audio_from_release(
    filename: str, titles: Iterable[str], original: Optional[str]
) -> Optional[str]:
    """The language of the only audio track of a release, or None.

    One language word gives it; none, or VOSTFR, gives the original
    language; MULTI or two languages give nothing.
    """
    return _release_audio(filename, titles, original)[0]


def _release_audio(
    filename: str, titles: Iterable[str], original: Optional[str]
) -> Tuple[Optional[str], str]:
    """(language, reason) of the only audio track of a release: FROM_RELEASE,
    FROM_ORIGINAL, or why none: MULTI_RELEASE, UNKNOWN."""
    tags = {
        _RELEASE_WORDS[w]
        for w in release_words(filename, titles)
        if w in _RELEASE_WORDS
    }
    if MULTI in tags:
        return None, MULTI_RELEASE
    languages = tags - {ORIGINAL}
    if len(languages) == 1 and ORIGINAL not in tags:
        return languages.pop(), FROM_RELEASE
    if not languages:
        return (original, FROM_ORIGINAL) if original else (None, UNKNOWN)
    return None, UNKNOWN


def original_language(code: Any) -> Optional[str]:
    """The original language of a search result as a short code: TMDB gives
    "en", TVDB "eng"."""
    if not isinstance(code, str) or code.strip().lower() in UNDEFINED:
        return None
    code = code.strip()
    if code.lower() in WORD_LANGUAGES:
        return WORD_LANGUAGES[code.lower()]
    return code.lower() if len(code) == 2 and code.isalpha() else None


def explain_languages(
    tracks: List[Track],
    filename: str,
    titles: Iterable[str] = (),
    original: Optional[str] = None,
) -> Dict[int, Tuple[Optional[str], str]]:
    """What S.O.K does with each track that has no language, by its mkvmerge
    id: (language, reason), the language None when it is not sure.

    Reasons: FROM_NAME (the track name), FROM_RELEASE (the file name),
    FROM_ORIGINAL (the original language), FROM_TEXT (a text subtitle, read
    while renaming); without a language: MULTI_RELEASE, SEVERAL_AUDIO,
    PICTURE (a picture subtitle without a name that says it), UNKNOWN.
    """
    found: Dict[int, Tuple[Optional[str], str]] = {}
    audio = [t for t in tracks if t.kind == AUDIO]
    for track in tracks:
        if track.language is not None:
            continue
        code = language_from_track_name(track.name, track.kind, original)
        if code:
            found[track.id] = (code, FROM_NAME)
        elif track.kind == SUBTITLES:
            found[track.id] = (None, FROM_TEXT if track.text else PICTURE)
        elif len(audio) > 1:
            found[track.id] = (None, SEVERAL_AUDIO)
        else:
            found[track.id] = _release_audio(filename, list(titles), original)
    return found


def plan_languages(
    tracks: List[Track],
    filename: str,
    titles: Iterable[str] = (),
    original: Optional[str] = None,
) -> Dict[int, str]:
    """The languages S.O.K is sure of for the tracks that have none, by
    their mkvmerge id; without reading the subtitles (see subtitle_texts).
    """
    return {
        track_id: code
        for track_id, (code, _reason) in explain_languages(
            tracks, filename, titles, original
        ).items()
        if code
    }


def _subtitle_extension(track: Track) -> str:
    """The extension of the file mkvextract writes for a text subtitle."""
    codec = track.codec_id.upper()
    if "ASS" in codec or "SSA" in codec:
        return ".ass"
    if "WEBVTT" in codec:
        return ".vtt"
    return ".srt"


def _extract_texts(
    path: str, tracks: List[Track], timeout: float
) -> Dict[int, Optional[str]]:
    """The start of the text of subtitle tracks, at most MAX_TEXT_BYTES each.

    One mkvextract reads them all, and stops once each has enough text or
    the timeout is over: no need to read the whole video.
    """
    program = mkvextract_path()
    if program is None or not tracks:
        return {}
    with tempfile.TemporaryDirectory(prefix="sok-subtitles-") as folder:
        outs = {
            track.id: os.path.join(folder, f"{track.id}{_subtitle_extension(track)}")
            for track in tracks
        }
        try:
            process = subprocess.Popen(
                [program, "-q", path, "tracks"]
                + [f"{track_id}:{out}" for track_id, out in outs.items()],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            logger.warning("Cannot read the subtitles of %s: %s", path, exc)
            return {}

        def enough() -> bool:
            return all(
                os.path.exists(out) and os.path.getsize(out) >= MAX_TEXT_BYTES
                for out in outs.values()
            )

        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None and not enough():
                if time.monotonic() > deadline:
                    logger.warning("Reading the subtitles of %s took too long", path)
                    break
                time.sleep(0.2)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
        return {
            track_id: read_text(Path(out)) if os.path.exists(out) else None
            for track_id, out in outs.items()
        }


def subtitle_texts(
    path: str,
    tracks: List[Track],
    plan: Dict[int, str],
    timeout: float = EXTRACT_TIMEOUT,
) -> Dict[int, str]:
    """The languages read from the text of the subtitle tracks that have
    none and that the plan has not given one."""
    unread = [
        track
        for track in tracks
        if track.kind == SUBTITLES
        and track.text
        and track.language is None
        and track.id not in plan
    ]
    by_id = {track.id: track for track in unread}
    found: Dict[int, str] = {}
    for track_id, content in _extract_texts(path, unread, timeout).items():
        if content:
            extension = _subtitle_extension(by_id[track_id])
            code = guess_language(dialogue(content, extension))
            if code:
                found[track_id] = code
    return found


# ------------------------------------------------------------------ Writing


def fill_languages(
    path: str,
    titles: Iterable[str] = (),
    original: Optional[str] = None,
    release_name: Optional[str] = None,
    choices: Optional[Dict[Tuple[str, int], str]] = None,
    auto: bool = True,
) -> Dict[str, List[str]]:
    """Write the languages S.O.K is sure of into the tracks of an MKV.

    Args:
        path: The MKV.
        titles: The titles of the movie or series.
        original: Its original language.
        release_name: The name the file had before its rename, whose tags
            (FRENCH, VOSTFR…) the new name no longer has; the name of path
            by default.
        choices: The languages the user gave, by (kind, position): they win
            over what S.O.K guesses, for the tracks without a language.
        auto: Whether to write what S.O.K guesses (fill_track_languages);
            without it, only the choices are written.

    Returns:
        The languages written, per kind: {"audio": ["fr"], "subtitles":
        ["en"]}; empty when there was nothing to write.

    Raises:
        TrackLanguageError: mkvpropedit is missing or failed, or the file
            does not have the languages afterwards.
    """
    if not path.lower().endswith(MKV):
        return {}
    tracks = read_tracks(path)
    if not tracks or not any(t.language is None for t in tracks):
        return {}
    name = release_name or os.path.basename(path)
    picked = {
        track.id: choices[(track.kind, track.position)]
        for track in tracks
        if track.language is None
        and choices
        and (track.kind, track.position) in choices
    }
    plan: Dict[int, str] = {}
    if auto:
        plan = plan_languages(tracks, name, titles, original)
        plan.update(subtitle_texts(path, tracks, {**plan, **picked}))
    plan.update(picked)
    by_id = {track.id: track for track in tracks}
    plan = {i: code for i, code in sorted(plan.items()) if by_id[i].number is not None}
    if not plan:
        return {}
    program = mkvpropedit_path()
    if program is None:
        raise TrackLanguageError(
            "Track languages not written: mkvpropedit (MKVToolNix) is not installed"
        )
    command = [program, "--quiet", path]
    for track_id, code in plan.items():
        command += [
            "--edit",
            f"track:@{by_id[track_id].number}",
            "--set",
            f"language={code}",
        ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=READ_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TrackLanguageError(f"Track languages not written: {exc}") from exc
    # mkvpropedit: 0 done, 1 done with warnings, 2 failed.
    if result.returncode > 1:
        message = (result.stdout or result.stderr).strip().splitlines()
        raise TrackLanguageError(
            "Track languages not written: "
            + (message[-1] if message else f"mkvpropedit stopped ({result.returncode})")
        )
    _check_written(path, tracks, plan)
    written: Dict[str, List[str]] = {}
    for track_id, code in plan.items():
        written.setdefault(by_id[track_id].kind, []).append(code)
    return written


def _check_written(path: str, before: List[Track], plan: Dict[int, str]) -> None:
    """Raises TrackLanguageError when the MKV does not read as planned."""
    after = read_tracks(path)
    if after is None or [(t.id, t.kind) for t in after] != [
        (t.id, t.kind) for t in before
    ]:
        raise TrackLanguageError(
            "Track languages not written: the video does not read the same"
        )
    languages = {track.id: track.language for track in after}
    for track_id, code in plan.items():
        written = (languages.get(track_id) or "").lower()
        if not written or WORD_LANGUAGES.get(written, written) != code.lower():
            raise TrackLanguageError(
                "Track languages not written: the video does not have them"
            )
