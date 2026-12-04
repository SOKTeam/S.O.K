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
"""The series written into the books and comics a sort files.

A reading app (Komga, Kavita, a reader) reads the series of a file from a
sheet inside it. S.O.K writes there what it used to name the file:

- a CBZ gets ComicInfo.xml: Series, Number (never Volume: Komga reads the
  order from Number), Title (of the volume), Writer and Year;
- an EPUB gets its series and its number in its package document, as EPUB 3
  (belongs-to-collection) and as calibre (calibre:series) both.

A CBR, a CB7 or a PDF cannot be written into. The rules are those of the
music tags (music_tags.plan_tags): only the empty fields are filled, unless
"replace"; a field S.O.K does not write is never touched. The sheet a file
had is kept, so that undo puts it back. Never with hard links: the file is
the one of the torrent.
"""

import base64
import logging
import os
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from html import escape
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from sok.core.history import Journal
from sok.file_operations.book_series import epub_series, is_comic
from sok.file_operations.music_tags import plan_tags
from sok.file_operations.tags_summary import Cell, TagRow

logger = logging.getLogger(__name__)

CBZ, EPUB = ".cbz", ".epub"
COMICINFO = "ComicInfo.xml"
# The fields S.O.K writes, and their tag in ComicInfo.xml.
COMIC_TAGS = {
    "series": "Series",
    "number": "Number",
    "title": "Title",
    "writer": "Writer",
    "year": "Year",
}
# The order of the ComicInfo.xml schema, for a field added to a sheet.
_ORDER: Tuple[str, ...] = (
    "Title",
    "Series",
    "Number",
    "Count",
    "Volume",
    "AlternateSeries",
    "AlternateNumber",
    "AlternateCount",
    "Summary",
    "Notes",
    "Year",
    "Month",
    "Day",
    "Writer",
    "Penciller",
)
# A sheet larger than this is not one (a sheet is a few KB).
_MAX_SHEET = 1024 * 1024
# The id of the EPUB 3 collection S.O.K writes.
_COLLECTION_ID = "sok-series"


class SheetError(Exception):
    """A file whose sheet cannot be read or written."""


@dataclass
class BookSheet:
    """The sheet of a book or a comic: its fields (those S.O.K writes), the
    entry of the archive that holds it, and its bytes (None: it has none)."""

    values: Dict[str, str]
    entry: str
    raw: Optional[bytes] = None


def writable(path: Union[str, Path]) -> bool:
    """Whether S.O.K can write the series into this file: a CBZ or an EPUB."""
    return Path(path).suffix.lower() in (CBZ, EPUB)


def number_text(number: Any) -> str:
    """A number of a series as a sheet writes it: 5, 2.5."""
    if number is None or number == "":
        return ""
    value = float(number)
    return str(int(value)) if value.is_integer() else str(value)


# --------------------------------------------------------------------- Read


def _comicinfo_entry(archive: zipfile.ZipFile) -> Optional[zipfile.ZipInfo]:
    entries = [
        info
        for info in archive.infolist()
        if info.filename.rsplit("/", 1)[-1].casefold() == COMICINFO.casefold()
    ]
    # The sheet at the root of the archive, if there are several.
    return min(entries, key=lambda info: info.filename.count("/")) if entries else None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _epub_package(archive: zipfile.ZipFile) -> str:
    """The path of the package document that META-INF/container.xml names."""
    try:
        root = ET.fromstring(archive.read("META-INF/container.xml"))
    except (KeyError, ET.ParseError) as exc:
        raise SheetError(f"No package document: {exc}") from exc
    for element in root.iter():
        if _local(element.tag) == "rootfile" and element.get("full-path"):
            return element.get("full-path") or ""
    raise SheetError("No package document")


def read_sheet(path: Union[str, Path]) -> BookSheet:
    """The sheet of a CBZ or an EPUB.

    Raises:
        SheetError: Not a CBZ or an EPUB, or not a readable archive.
    """
    extension = Path(path).suffix.lower()
    if extension not in (CBZ, EPUB):
        raise SheetError(f"Cannot write into a {extension or 'file'}: {path}")
    try:
        with zipfile.ZipFile(path) as archive:
            if extension == CBZ:
                info = _comicinfo_entry(archive)
                if info is None:
                    return BookSheet({}, COMICINFO)
                entry = info.filename
            else:
                entry = _epub_package(archive)
                info = archive.getinfo(entry)
            if info.file_size > _MAX_SHEET:
                raise SheetError(f"Sheet too large: {path}")
            raw = archive.read(info)
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError) as exc:
        raise SheetError(f"Cannot read {path}: {exc}") from exc
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        if extension == EPUB:
            raise SheetError(f"Cannot read the package of {path}: {exc}") from exc
        # A broken ComicInfo.xml: S.O.K writes a new one.
        return BookSheet({}, entry, raw)
    if extension == CBZ:
        fields = {_local(el.tag): (el.text or "").strip() for el in root}
        values = {key: fields.get(tag, "") for key, tag in COMIC_TAGS.items()}
    else:
        found = epub_series(root)
        values = {
            "series": found["series"] or "",
            "number": number_text(found["series_number"]),
        }
    return BookSheet({k: v for k, v in values.items() if v}, entry, raw)


# -------------------------------------------------------------------- Plan


def wanted_sheet(ops: Any, item: Any, path: Union[str, Path]) -> Dict[str, str]:
    """What the sheet of a file should say: what S.O.K used to name it.

    Args:
        ops: The BookFileOperations of the sort.
        item: Its media item (the book found online, or read from the file).
        path: The file, before it moves.
    """
    file = Path(path)
    extension = file.suffix.lower()
    if extension not in (CBZ, EPUB):
        return {}
    series = ops.series_info(str(file))
    out: Dict[str, str] = {}
    if series["series"] and series["series_number"] is not None:
        out["number"] = number_text(series["series_number"])
    if extension == EPUB:
        # The series and its number only: the title and the author of an
        # EPUB are those of its publisher.
        if not series["series"]:
            return {}
        out["series"] = series["series"]
        return out
    values = ops._comic_values(item, file) if is_comic(file) else {}
    if series["series"]:
        out["series"] = values.get("series") or series["series"]
        out["title"] = values.get("title", "")
    else:
        # A comic that is its own series: its title only.
        out["title"] = values.get("series", "")
    out["writer"] = str(getattr(item, "author", None) or "")
    out["year"] = values.get("year", "")
    return {k: v for k, v in out.items() if v}


# The fields of the table of a scene, in order.
FIELDS = ("series", "number", "title", "writer", "year")
# What a sort does to the sheet of a file, for the last line of the table.
ADDED, COMPLETED, COMPLETE = "added", "completed", "complete"


@dataclass(frozen=True)
class SheetSummary:
    """What a sort writes into the sheet of a file, as the scene shows it:
    one row per field (tags_summary.TagRow), and what happens to the sheet
    (ADDED, COMPLETED or COMPLETE: nothing to write)."""

    rows: List[TagRow]
    state: str
    kind: str


def sheet_summary(
    ops: Any, item: Any, path: Union[str, Path], replace: bool
) -> Optional[SheetSummary]:
    """What a sort would write into a book or a comic (read only); None for
    a file S.O.K cannot write into (a CBR, a CB7, a PDF, a broken file)."""
    if not writable(path):
        return None
    try:
        current = read_sheet(path)
        wanted = wanted_sheet(ops, item, path)
    except (SheetError, OSError, ValueError):
        return None
    changes = plan_tags(current.values, wanted, replace)
    epub = Path(path).suffix.lower() == EPUB
    rows: List[TagRow] = []
    for key in FIELDS[:2] if epub else FIELDS:
        had = current.values.get(key, "")
        was = Cell("value", had) if had else Cell("none")
        if key in changes:
            rows.append(TagRow(key, was, Cell("value", changes[key]), True))
        else:
            rows.append(TagRow(key, was, was, False))
    if not changes:
        state = COMPLETE
    elif current.raw is None:
        state = ADDED
    else:
        state = COMPLETED
    return SheetSummary(rows, state, EPUB[1:] if epub else CBZ[1:])


def describe_sheet(summary: SheetSummary) -> Dict[str, Any]:
    """The table as JSON, for the web: {"rows", "state", "kind"}."""
    return {
        "rows": [asdict(row) for row in summary.rows],
        "state": summary.state,
        "kind": summary.kind,
    }


# ------------------------------------------------------------------- Write


def _comicinfo(raw: Optional[bytes], values: Dict[str, str]) -> bytes:
    """A ComicInfo.xml with values: the sheet it had, changed in place (its
    other fields untouched), or a new one."""
    text = ""
    if raw:
        try:
            text = raw.decode("utf-8-sig")
            ET.fromstring(text)
        except (UnicodeDecodeError, ET.ParseError):
            text = ""
    if not re.search(r"</ComicInfo\s*>", text):
        text = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
            "</ComicInfo>\n"
        )
    for key, value in values.items():
        tag = COMIC_TAGS[key]
        element = re.compile(rf"<{tag}(\s[^>]*)?(/>|>.*?</{tag}\s*>)", re.S)
        new = f"<{tag}>{escape(value, quote=False)}</{tag}>"
        if element.search(text):
            text = element.sub(lambda _m: new, text, count=1)
            continue
        # Before the first field that comes after it in the schema.
        after = _ORDER[_ORDER.index(tag) + 1 :] if tag in _ORDER else []
        spot = None
        for other in after:
            found = re.search(rf"<{other}(\s|>|/>)", text)
            if found and (spot is None or found.start() < spot):
                spot = found.start()
        if spot is None:
            spot = re.search(r"</ComicInfo\s*>", text).start()  # type: ignore[union-attr]
            text = f"{text[:spot]}  {new}\n{text[spot:]}"
        else:
            text = f"{text[:spot]}{new}\n  {text[spot:]}"
    return text.encode("utf-8")


def _epub_metas(prefix: str, version: str, series: str, number: str) -> str:
    """The metas of a series, as calibre and, in an EPUB 3, as EPUB 3."""
    meta = f"{prefix}meta"
    out = [f'<{meta} name="calibre:series" content="{escape(series)}"/>']
    if number:
        out.append(f'<{meta} name="calibre:series_index" content="{number}"/>')
    if version.startswith("3"):
        out.append(
            f'<{meta} property="belongs-to-collection" id="{_COLLECTION_ID}">'
            f"{escape(series, quote=False)}</{meta}>"
        )
        out.append(
            f'<{meta} refines="#{_COLLECTION_ID}" '
            f'property="collection-type">series</{meta}>'
        )
        if number:
            out.append(
                f'<{meta} refines="#{_COLLECTION_ID}" '
                f'property="group-position">{number}</{meta}>'
            )
    return "\n    ".join(out)


def _package(raw: bytes, values: Dict[str, str]) -> bytes:
    """The package document of an EPUB with its series: the metas of the
    series it had are taken out, the new ones go at the end of its
    metadata; the rest of the document is left as it is."""
    text = raw.decode("utf-8-sig")
    root = ET.fromstring(text)
    version = root.get("version", "")
    # The ids of its series collections, with the metas that refine them.
    ids: List[str] = []
    for el in root.iter():
        if _local(el.tag) == "meta" and el.get("property") == "belongs-to-collection":
            one = el.get("id")
            if one:
                ids.append(one)
    kinds = {
        (el.get("refines") or "").lstrip("#"): (el.text or "").strip()
        for el in root.iter()
        if _local(el.tag) == "meta" and el.get("property") == "collection-type"
    }
    series_ids = [i for i in ids if kinds.get(i, "series") == "series"]
    meta = r"<(?:\w+:)?meta\b"
    end = r"(?:/>|>.*?</(?:\w+:)?meta\s*>)"
    patterns = [
        rf"{meta}[^>]*?\bname=[\"']calibre:series(?:_index)?[\"'][^>]*?{end}",
    ]
    for one in series_ids:
        quoted = re.escape(one)
        patterns.append(rf"{meta}[^>]*?\bid=[\"']{quoted}[\"'][^>]*?{end}")
        patterns.append(rf"{meta}[^>]*?\brefines=[\"']#{quoted}[\"'][^>]*?{end}")
    for pattern in patterns:
        text = re.sub(r"[ \t]*" + pattern + r"[ \t]*\n?", "", text, flags=re.S)
    closing = re.search(r"</(\w+:)?metadata\s*>", text)
    if closing is None:
        raise SheetError("No metadata in the package document")
    prefix = closing.group(1) or ""
    block = _epub_metas(prefix, version, values["series"], values.get("number", ""))
    spot = closing.start()
    text = f"{text[:spot]}  {block}\n  {text[spot:]}"
    return text.encode("utf-8")


def _rewrite(path: str, entry: str, data: Optional[bytes]) -> None:
    """Write the archive again with entry set to data (None: taken out),
    every other entry copied as it is, in its place."""
    folder = os.path.dirname(os.path.abspath(path))
    handle, temp = tempfile.mkstemp(suffix=".sok", dir=folder)
    os.close(handle)
    try:
        with zipfile.ZipFile(path) as old, zipfile.ZipFile(temp, "w") as new:
            done = False
            for info in old.infolist():
                if info.filename == entry:
                    done = True
                    if data is not None:
                        new.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
                    continue
                with old.open(info) as src, new.open(info, "w") as dst:
                    while chunk := src.read(1024 * 1024):
                        dst.write(chunk)
            if not done and data is not None:
                new.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
        os.replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


def write_sheet(
    path: Union[str, Path], values: Dict[str, str]
) -> Tuple[List[str], Dict[str, Optional[str]]]:
    """Write fields (from plan_tags) into the sheet of a CBZ or an EPUB.

    A CBZ without a sheet gets one added at the end of the archive; any
    other change writes the archive again.

    Returns:
        The fields written, and what undo needs to put the sheet back:
        {"entry", "sheet"}, the sheet in base64, None when there was none.

    Raises:
        SheetError: The file cannot be read or written.
    """
    path = str(path)
    current = read_sheet(path)
    if not values:
        return [], {}
    before = {
        "entry": current.entry,
        "sheet": base64.b64encode(current.raw).decode("ascii")
        if current.raw is not None
        else None,
    }
    try:
        if Path(path).suffix.lower() == CBZ:
            data = _comicinfo(current.raw, values)
            if current.raw is None:
                with zipfile.ZipFile(path, "a") as archive:
                    archive.writestr(COMICINFO, data, zipfile.ZIP_DEFLATED)
            else:
                _rewrite(path, current.entry, data)
        else:
            merged = {**current.values, **values}
            if not merged.get("series"):
                return [], {}
            _rewrite(path, current.entry, _package(current.raw or b"", merged))
    except (OSError, zipfile.BadZipFile, ET.ParseError, UnicodeDecodeError) as exc:
        raise SheetError(f"Cannot write into {path}: {exc}") from exc
    return sorted(values), before


def restore_sheet(path: Union[str, Path], before: Dict[str, Optional[str]]) -> None:
    """Put back the sheet a file had (write_sheet's before).

    Raises:
        SheetError: The file cannot be written.
    """
    entry = before.get("entry")
    if not entry:
        return
    sheet = before.get("sheet")
    data = base64.b64decode(sheet) if sheet is not None else None
    try:
        _rewrite(str(path), entry, data)
    except (OSError, zipfile.BadZipFile) as exc:
        raise SheetError(f"Cannot put back the sheet of {path}: {exc}") from exc


# -------------------------------------------------------------------- Sort


@dataclass
class SheetWriter:
    """Writes the series into the books and comics of one sort.

    Args:
        ops: The BookFileOperations of the sort.
        replace: Whether the fields a file has change too.
    """

    ops: Any
    replace: bool
    # What each file should say, read before the files move.
    wanted: Dict[str, Dict[str, str]] = field(default_factory=dict)
    # The files that could not be written into: {"file", "warning"}.
    warnings: List[Dict[str, str]] = field(default_factory=list)

    def prepare(self, mappings: Iterable[Tuple[Any, Any]]) -> None:
        """Before the files move: what each one should say."""
        for file, item in mappings:
            if writable(file):
                try:
                    self.wanted[str(file)] = wanted_sheet(self.ops, item, file)
                except (OSError, ValueError) as exc:
                    logger.warning("Series of %s: %s", file, exc)

    def write(self, moved: Iterable[Dict[str, Any]], journal: Optional[Journal]) -> int:
        """Write into each file moved; one that fails stays sorted, with its
        warning. Returns the number of files written into."""
        moves = {move.target: move for move in journal.moves} if journal else {}
        count = 0
        for entry in moved:
            source, target = str(entry["from"]), str(entry["to"])
            wanted = self.wanted.get(source)
            if not wanted or not writable(target):
                continue
            move = moves.get(target)
            try:
                current = read_sheet(target)
                values = plan_tags(current.values, wanted, self.replace)
                if not values:
                    continue
                written, before = write_sheet(target, values)
            except SheetError as exc:
                logger.warning("%s", exc)
                self.warnings.append({"file": source, "warning": str(exc)})
                if move is not None:
                    move.tags_error = str(exc)
                continue
            if written:
                count += 1
                if move is not None:
                    move.tags = written
                    move.tags_before = before
        return count
