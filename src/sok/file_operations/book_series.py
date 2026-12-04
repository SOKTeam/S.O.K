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
"""
The series of a book or a comic, and its number in the series.

Three places tell it, read in this order (the first that knows wins):

1. The file name: "Herbert - [Dune 02] - Le Messie de Dune.epub",
   "One Piece - T101 - Les stars entrent en scène.cbz", "Saga v01.cbz".
2. The sheet inside the file: in an EPUB, the EPUB 3 collection
   (belongs-to-collection, a W3C standard) or the calibre fields
   (calibre:series, calibre:series_index); in a CBZ, ComicInfo.xml (the
   ComicRack sheet that Komga, Kavita and Jellyfin read).
3. The folder, for a name with only its number ("02 - Le Messie de
   Dune.epub" in a "Dune" folder): the shape S.O.K itself gives a book
   filed by series, so a sorted library sorts again the same way.
4. Nothing: S.O.K does not guess a series. The online services come later
   and only for the book itself.

CBR (RAR) and CB7 (7-Zip) archives are read from their name only: opening
them needs tools S.O.K does not ship. So is a PDF the user said is a comic
(comic_pdfs).
"""

import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

from sok.file_operations.comic_pdfs import is_comic_pdf

# Comic book archives: ZIP, RAR, 7-Zip.
COMIC_EXTENSIONS = frozenset({".cbz", ".cbr", ".cb7"})

# Where the series of a file was read (see series_info).
FROM_NAME = "name"
FROM_EPUB = "epub"
FROM_COMICINFO = "comicinfo"
FROM_FOLDER = "folder"

# A sheet bigger than this is not a ComicInfo.xml: it is not read.
_MAX_SHEET = 1024 * 1024

Number = Union[int, float]

# "T101", "T.38", "Tome 2", "Vol. 05", "Volume 3", "v01", "Book 2",
# "Livre 4", "Band 3", "#12", "n° 4". One-letter keys (T, v) take the number
# right after them, so that a word ending in t or v ("Part 2") is never read
# as a volume.
_VOLUME = re.compile(
    r"(?:^|(?<=[\s\-_.,(\[]))"
    r"(?:(?:tome|vol(?:ume)?|book|livre|band|n[°o]|#)\.?\s*|[tv]\.?)"
    r"(?P<number>\d{1,4}(?:[.,]5)?)"
    r"(?=$|[\s\-_.)\]])",
    re.IGNORECASE,
)
# "Saga 05 - Title", "One Piece 103": a bare number after the series name.
_BARE = re.compile(
    r"^(?P<series>.*?\D)\s+(?P<number>\d{1,4})(?:\s+-\s+(?P<title>.+))?$"
)
# "(2012)", "[Glénat]", "(Digital)": tags of the file name, not its title.
_TAG = re.compile(r"\s*[(\[][^)\]]*[)\]]")
_YEAR = re.compile(r"[(\[]((?:19|20)\d{2})[)\]]")


def is_comic(path: Union[str, Path]) -> bool:
    """Whether a file is a comic: a comic book archive (CBZ, CBR, CB7), or
    a PDF the user said is a comic (comic_pdfs).

    Args:
        path: The file, or its name.

    Returns:
        True for a comic or a manga.
    """
    return Path(path).suffix.lower() in COMIC_EXTENSIONS or is_comic_pdf(path)


def _number(text: str) -> Number:
    """'05' gives 5, '1,5' gives 1.5."""
    value = float(text.replace(",", "."))
    return int(value) if value.is_integer() else value


def _clean(text: str) -> str:
    """Trim the separators left around a part of a file name."""
    return re.sub(r"^[\s\-_.]+|[\s\-_.,]+$", "", text)


def _prepare(stem: str) -> str:
    """A file name without its tags, its words split by spaces."""
    stem = _TAG.sub("", stem).strip()
    if " " not in stem:
        # "asterix-t38-la-fille", "One.Piece.T101.FR": words joined by
        # dots, dashes or underscores.
        stem = re.sub(r"[._\-]+", " ", stem).strip()
    return stem


def same_name(a: str, b: str) -> bool:
    """Whether two names are the same but for case, accents, punctuation
    and spaces: "one piece" and "One Piece", "asterix" and "Astérix"."""

    def plain(text: str) -> str:
        text = unicodedata.normalize("NFKD", text or "")
        text = "".join(c for c in text if not unicodedata.combining(c))
        return re.sub(r"[^0-9a-z]+", "", text.casefold().replace("&", "and"))

    return bool(plain(a)) and plain(a) == plain(b)


def find_volume(stem: str) -> Optional[Tuple[str, Number, str]]:
    """The first volume key of a file name and what is around it.

    Used for comics and for the books of a series alike: "Astérix T04",
    "One Piece Vol. 12", "Harry Potter Book 2", "Tome 03".

    Args:
        stem: The file name without its extension.

    Returns:
        (series, number, title): the text before the key (empty for
        "Tome 03"), the number, the text after it; None without a key.
    """
    stem = _prepare(stem)
    match = _VOLUME.search(stem)
    if not match:
        return None
    return (
        _clean(stem[: match.start()]),
        _number(match.group("number")),
        _clean(stem[match.end() :]),
    )


def _strip_extension(filename: str) -> str:
    suffix = Path(filename).suffix
    comic = suffix.lower() in COMIC_EXTENSIONS or suffix.lower() == ".pdf"
    return filename[: -len(suffix)] if comic else filename


def parse_comic_name(filename: str) -> Dict[str, Any]:
    """Read a comic file name: series, volume number, title, year.

    "One Piece - T101 - Les stars entrent en scène.cbz" gives One Piece,
    101 and "Les stars entrent en scène". The number is the first volume
    key of the name (T, Tome, Vol., v, #, n°), else a bare number after the
    series ("Saga 05.cbz"). A bare number is a guess ("scan_0034.cbz" is no
    series): "guessed" says so, and the sheet of the file wins over it. A
    name with neither gives only a title.

    Args:
        filename: The file name, with or without its extension.

    Returns:
        series, series_number, title, year (None when not found) and
        guessed.
    """
    raw = _strip_extension(filename)
    year_match = _YEAR.search(raw)
    stem = _prepare(raw)
    info: Dict[str, Any] = {
        "series": None,
        "series_number": None,
        "title": None,
        "year": int(year_match.group(1)) if year_match else None,
        "guessed": False,
    }
    volume = find_volume(stem)
    if volume and volume[0]:
        info["series"], info["series_number"] = volume[0], volume[1]
        info["title"] = volume[2] or None
        return info
    bare = _BARE.match(stem)
    if bare:
        info["series"] = _clean(bare.group("series"))
        info["series_number"] = _number(bare.group("number"))
        info["title"] = _clean(bare.group("title") or "") or None
        info["guessed"] = True
        return info
    info["title"] = _clean(stem) or None
    return info


# "02 - Le Messie de Dune": a volume number, then the title.
_NUMBERED = re.compile(r"^(?P<number>\d{1,4}(?:[.,]5)?)\s+-\s+(?P<title>.+)$")


def numbered_title(stem: str) -> Optional[Tuple[Number, str]]:
    """The number and the title of a name such as "02 - Le Messie de Dune".

    Args:
        stem: The file name without its extension.

    Returns:
        (number, title), or None for another name.
    """
    match = _NUMBERED.match(stem.strip())
    if not match:
        return None
    return _number(match.group("number")), match.group("title").strip()


def _local(tag: str) -> str:
    """The name of an XML tag without its namespace."""
    return tag.rsplit("}", 1)[-1]


def epub_series(root: ET.Element) -> Dict[str, Any]:
    """The series of an EPUB, read from its package document (content.opf).

    The EPUB 3 collection comes first (it is the standard), then the
    calibre fields that most EPUBs made with calibre carry.

    Args:
        root: The parsed package document.

    Returns:
        series and series_number, None when the EPUB has none.
    """
    metas = [el for el in root.iter() if _local(el.tag) == "meta"]
    refines: Dict[str, Dict[str, str]] = {}
    for el in metas:
        target = (el.get("refines") or "").lstrip("#")
        if target and el.get("property"):
            refines.setdefault(target, {})[el.get("property", "")] = (
                el.text or ""
            ).strip()
    for el in metas:
        if el.get("property") != "belongs-to-collection" or not (el.text or "").strip():
            continue
        extra = refines.get(el.get("id") or "", {})
        if extra.get("collection-type", "series") != "series":
            continue
        position = extra.get("group-position", "")
        return {
            "series": el.text.strip(),  # type: ignore[union-attr]
            "series_number": _safe_number(position),
        }
    named = {
        el.get("name"): (el.get("content") or "").strip()
        for el in metas
        if el.get("name")
    }
    if named.get("calibre:series"):
        return {
            "series": named["calibre:series"],
            "series_number": _safe_number(named.get("calibre:series_index", "")),
        }
    return {"series": None, "series_number": None}


def _safe_number(text: str) -> Optional[Number]:
    """A series position, or None when it is not a number."""
    try:
        return _number(text.strip()) if text.strip() else None
    except ValueError:
        return None


def read_comicinfo(path: Union[str, Path]) -> Dict[str, Any]:
    """Read the ComicInfo.xml sheet of a CBZ.

    Number is the volume number S.O.K uses; Volume only when Number is
    missing. Writer is the author, Penciller the next one.

    Args:
        path: The CBZ file.

    Returns:
        The fields found (series, series_number, title, author, authors,
        publisher, year, language, description, manga); empty when the
        file has no sheet, is not a ZIP, or the sheet cannot be read.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            entries = [
                info
                for info in archive.infolist()
                if info.filename.rsplit("/", 1)[-1].casefold() == "comicinfo.xml"
            ]
            if not entries:
                return {}
            # The sheet at the root of the archive, if there are several.
            entry = min(entries, key=lambda info: info.filename.count("/"))
            if entry.file_size > _MAX_SHEET:
                return {}
            root = ET.fromstring(archive.read(entry))
    except (OSError, zipfile.BadZipFile, ET.ParseError, RuntimeError, ValueError):
        return {}
    fields = {_local(el.tag): (el.text or "").strip() for el in root}
    sheet: Dict[str, Any] = {}
    if fields.get("Series"):
        sheet["series"] = fields["Series"]
        number = _safe_number(fields.get("Number", "")) or _safe_number(
            fields.get("Volume", "")
        )
        sheet["series_number"] = number
    if fields.get("Title"):
        sheet["title"] = fields["Title"]
    authors = [
        name.strip()
        for key in ("Writer", "Penciller")
        for name in fields.get(key, "").split(",")
        if name.strip()
    ]
    if authors:
        sheet["authors"] = list(dict.fromkeys(authors))
        sheet["author"] = sheet["authors"][0]
    if fields.get("Publisher"):
        sheet["publisher"] = fields["Publisher"]
    year = _safe_number(fields.get("Year", ""))
    if isinstance(year, int) and year > 0:
        sheet["year"] = year
    if fields.get("LanguageISO"):
        sheet["language"] = fields["LanguageISO"]
    if fields.get("Summary"):
        sheet["description"] = fields["Summary"]
    if fields.get("Manga", "").casefold().startswith("yes"):
        sheet["manga"] = True
    return sheet


def _same(a: str, b: str) -> bool:
    return re.sub(r"\W+", "", a).casefold() == re.sub(r"\W+", "", b).casefold()


def merge_series(
    from_name: Dict[str, Any], from_sheet: Dict[str, Any], sheet_source: str
) -> Dict[str, Any]:
    """Choose the series and the number of a file from its name and its sheet.

    The name comes first. The sheet fills the number when the name gives
    the series alone and both agree on it, and gives both when the name
    has no series or only a guessed one (a bare number, see
    parse_comic_name).

    Args:
        from_name: series and series_number read from the file name.
        from_sheet: series and series_number read inside the file.
        sheet_source: FROM_EPUB or FROM_COMICINFO.

    Returns:
        series, series_number, and series_source (FROM_NAME, sheet_source,
        or None when no series is known).
    """
    name_series = from_name.get("series")
    sheet_series = from_sheet.get("series")
    if name_series and from_name.get("guessed") and sheet_series:
        name_series = None
    if name_series:
        number = from_name.get("series_number")
        source = FROM_NAME
        if number is None and sheet_series and _same(name_series, sheet_series):
            number = from_sheet.get("series_number")
            source = sheet_source if number is not None else FROM_NAME
        return {"series": name_series, "series_number": number, "series_source": source}
    if sheet_series:
        return {
            "series": sheet_series,
            "series_number": from_sheet.get("series_number"),
            "series_source": sheet_source,
        }
    return {"series": None, "series_number": None, "series_source": None}
