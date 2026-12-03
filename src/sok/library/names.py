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
"""Whether a file of the library is named the way the settings say.

The check has no online item to compare with: it only says whether a name
has the shape of the format. "Heat (1995).mkv" follows "{title} ({year})";
"heat.1995.1080p.BluRay.x264.mkv" does not. A value that S.O.K leaves out
when it is unknown (the year, the title of an episode) may be missing, as
in the names S.O.K makes.
"""

import itertools
import re
import string
from functools import lru_cache
from typing import Any, Dict, List, Sequence, Set, Tuple

from sok.core.utils import fill_format, format_name
from sok.library.report import BOOKS, GAMES, MOVIES, MUSIC, TV

# The setting of each media type, its default, and the values a name may lack.
FORMATS: Dict[str, Tuple[str, str, Set[str]]] = {
    MOVIES: ("movie_format", "{title} ({year})", {"year", "quality"}),
    TV: (
        "video_format",
        "{title} S{season}E{episode} {episode_title}",
        {"episode_title", "year"},
    ),
    MUSIC: (
        "music_format",
        "{artist} - {album}/{track} - {title}",
        {"artist", "album", "track", "year"},
    ),
    BOOKS: (
        "book_format",
        "{author} - {title} ({year})",
        {"year", "series", "series_number"},
    ),
    GAMES: ("game_format", "{title} {tags}", {"year", "platform", "tags"}),
}

NUMBERS = {"season", "episode", "season_num", "episode_num", "track", "series_number"}

# What a release name holds and a library name does not: "1080p", "x264",
# "WEB-DL"…
RELEASE_TAG = re.compile(
    r"(?<![a-z0-9])(?:2160p|1080p|1080i|720p|576p|480p|x26[45]|h\.?26[45]|hevc|"
    r"web-?dl|web-?rip|blu-?ray|b[dr]rip|hdtv|dvdrip|remux|10bit|ddp?5\.1|ac3|"
    r"dts(?:-hd)?|aac2?\.0|atmos)(?![a-z0-9])",
    re.IGNORECASE,
)
# "The.Office.S01E01", "heat_1995": words cut by dots or underscores, no space.
DOTTED = re.compile(r"^[^\s]+[._][^\s]+$")

_MARK = "\x00{}\x00"
_MARKED = re.compile("\x00([a-z_]+)\x00")


def format_of(media_type: str, settings: Dict[str, str]) -> str:
    """The name format of a media type: the setting, or its default."""
    key, default, _ = FORMATS[media_type]
    return (settings.get(key) or "").strip() or default


def _fields(fmt: str) -> List[str]:
    """The names of the values of a format, in order."""
    names = []
    for _, name, _, _ in string.Formatter().parse(fmt):
        if name and name not in names:
            names.append(name)
    return names


def _value_regex(name: str) -> str:
    if name == "year":
        return r"(?:18|19|20)\d{2}"
    if name in NUMBERS:
        return r"\d+"
    # Text never starts or ends with a separator: "Severance -" is no title.
    return r"[^\s\-](?:.*?[^\s\-])?"


@lru_cache(maxsize=64)
def _shapes(fmt: str, optional: Tuple[str, ...]) -> Tuple["re.Pattern[str]", ...]:
    """Every shape a name of this format can take: one regex per set of
    values left out, as fill_format leaves them out.
    """
    try:
        names = _fields(fmt)
    except ValueError:
        return ()
    # The format without its format specs: "{season:02}" is "{season}".
    plain = "".join(
        literal.replace("{", "{{").replace("}", "}}")
        + (f"{{{name}}}" if name is not None else "")
        for literal, name, _, _ in string.Formatter().parse(fmt)
    )
    can_lack = [name for name in names if name in optional]
    shapes = []
    for count in range(len(can_lack) + 1):
        for lacking in itertools.combinations(can_lack, count):
            values = {
                name: ("" if name in lacking else _MARK.format(name)) for name in names
            }
            parts = [fill_format(part, values) for part in plain.split("/")]
            regex = "/".join(
                "".join(
                    re.escape(piece) if i % 2 == 0 else _value_regex(piece)
                    for i, piece in enumerate(_MARKED.split(part))
                )
                for part in parts
            )
            shapes.append(re.compile(regex, re.IGNORECASE))
    return tuple(shapes)


def follows_format(fmt: str, parts: Sequence[str], optional: Set[str]) -> bool:
    """Whether a name follows a format.

    Args:
        fmt: The format, such as "{artist} - {album}/{track} - {title}"; each
            "/" is a folder.
        parts: The last folders of the file, then its name without its
            extension, as many as the format has parts.
        optional: The values the name may lack.
    """
    depth = fmt.count("/") + 1
    if len(parts) < depth:
        return False
    name = "/".join(parts[-depth:])
    if RELEASE_TAG.search(name) and "quality" not in _fields(fmt):
        return False
    if DOTTED.match(parts[-1]) and not re.search(r"[._]", fmt.replace("/", " ")):
        return False
    return any(shape.fullmatch(name) for shape in _shapes(fmt, tuple(sorted(optional))))


def optional_values(media_type: str) -> Set[str]:
    """The values a name of this media type may lack."""
    return FORMATS[media_type][2]


def propose_name(
    media_type: str, fmt: str, values: Dict[str, object], extension: str
) -> str:
    """The file name a format gives with these values, or "" when it does
    not follow the format (a value it needs is unknown).

    Only the last part of the format is filled: the name of the file, not
    its folders. Numbers are given as int: "{season:02}" pads them, and
    "{season}" gets them padded to 2 digits, as a rename does.
    """
    last = fmt.split("/")[-1]
    padded = {
        name: (str(value).zfill(2) if name in NUMBERS and value is not None else value)
        for name, value in values.items()
    }
    name = fill_format(
        last, {k: "" if v is None else str(v) for k, v in padded.items()}
    )
    if not name:
        raw: Dict[str, Any] = {k: "" if v is None else v for k, v in values.items()}
        name = fill_format(last, raw)
    name = format_name(name)
    if not name or not follows_format(last, [name], optional_values(media_type)):
        return ""
    return name + extension
