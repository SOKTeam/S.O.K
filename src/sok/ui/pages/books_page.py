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
"""Page for batch-renaming books, each with its own online book."""

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from sok.config import get_config_manager
from sok.config.config_manager import BOOK_FORMAT
from sok.core.batch import parse_book, same_book
from sok.core.interfaces import ContentType, MediaType
from sok.file_operations import BookFileOperations
from sok.file_operations.book_series import (
    FROM_COMICINFO,
    FROM_EPUB,
    FROM_FOLDER,
    FROM_NAME,
    is_comic,
)
from sok.ui.i18n import tr
from sok.ui.components.scene import Shape
from sok.ui.components.file_row import RowData
from sok.ui.components.organize.media_list import Entry
from sok.ui.pages.batch_page import BatchPage


def volume_number(number: Any) -> str:
    """38 gives "38", 1.5 gives "1.5": the number a volume is called by."""
    return str(int(number)) if float(number).is_integer() else str(number)


def series_source_text(source: str) -> str:
    """Where the series of a comic was read, for the sheet of the scene."""
    texts = {
        FROM_NAME: ("batch_series_from_name", "file name"),
        FROM_COMICINFO: ("batch_series_from_comicinfo", "ComicInfo.xml"),
        FROM_EPUB: ("batch_series_from_epub", "EPUB sheet"),
        FROM_FOLDER: ("batch_series_from_folder", "series folder"),
    }
    key, default = texts.get(source, ("batch_series_from_name", "file name"))
    return tr(key, default)


def describe_book(candidate: Dict[str, Any]) -> str:
    """ "Title — Author (year)", the text of a book in the menu of a row."""
    title = candidate.get("title") or tr("unknown", "Unknown")
    authors = ", ".join(candidate.get("authors") or [])
    year = str(candidate.get("published_date") or "")[:4]
    text = f"{title} — {authors}" if authors else title
    return f"{text} ({year})" if year.isdigit() else text


class BooksPage(BatchPage):
    """Page for batch book renaming.

    Each book goes where the book format says (by series, Author/Series/;
    else its own folder, Author/Author - Title (Year)/), each comic where
    the comic format says. The editions of a book count as one match.
    """

    kind = "books"
    scene_shape = Shape.BOOK
    show_found_in = False
    default_path_type = "book"
    media_type = MediaType.BOOK
    content_type = ContentType.BOOK
    factory_type = "book"
    parse = staticmethod(parse_book)
    same_work = staticmethod(same_book)
    # The language of the app would hide books written in other languages.
    localized = False
    describe = staticmethod(describe_book)

    def make_ops(self) -> BookFileOperations:
        return BookFileOperations()

    def organize_method(self) -> Callable[..., Dict[str, Any]]:
        return self._ops.organize_items_batch

    def preview_name(self, item: Any, file: Path) -> str:
        """Folders and name of a book: by series, the series folder."""
        folders, name = self._ops.batch_target(item, file, True)
        return "/".join([*folders, name])

    def page_title(self) -> str:
        return tr("books", "Books")

    def query_placeholder(self) -> str:
        return tr("book_title_author", "Title (optional author)")

    def lead_prefix(self, entries: List[Entry]) -> List[str]:
        if not entries:
            return []
        model = get_config_manager().get("book_format", "") or BOOK_FORMAT
        if "/" in model:
            # A model with folders is the layout by series (book_layout).
            return [tr("batch_books_by_series", "Filed by series.")]
        return [tr("batch_books_by_author", "Filed by author.")]

    def scene_subtitle(self, item: Any, candidate: Dict[str, Any]) -> str:
        """A comic read from its file: "Astérix · Volume 38", or "Volume
        103" when the title is the series."""
        if not candidate.get("from_file"):
            return super().scene_subtitle(item, candidate)
        volume = tr("batch_volume_n", "Volume {n}").format(
            n=volume_number(candidate["series_number"])
        )
        series = candidate.get("series") or ""
        if series and series != candidate.get("title"):
            return f"{series} · {volume}"
        return volume

    def scene_destination(self, entry: Entry) -> str:
        """A comic goes to the comics folder when one is set."""
        comics = get_config_manager().get("default_comics_path", "") or ""
        if comics and entry.new_name and is_comic(entry.files[0]):
            return str(Path(comics) / entry.new_name)
        return super().scene_destination(entry)

    def comics_destination(self) -> Optional[Path]:
        """The comics folder, when it is set, is not the books destination,
        and the list has comics."""
        comics = get_config_manager().get("default_comics_path", "") or ""
        dest = self._dest_drop.get_path()
        if not comics or (dest and Path(comics) == dest):
            return None
        if not any(is_comic(entry.files[0]) for entry in self._list.entries()):
            return None
        return Path(comics)

    def item_fields(self, entry: Entry) -> List[Tuple[str, str]]:
        """A comic read from its file: where its series was read."""
        candidate = entry.candidate or {}
        if not candidate.get("from_file"):
            return []
        return [
            (
                tr("batch_series_read_in", "Series read in"),
                series_source_text(candidate.get("series_source") or ""),
            )
        ]

    def found_via(self, entry: Entry) -> str:
        if (entry.candidate or {}).get("from_file"):
            return tr("batch_found_none", "no database")
        return super().found_via(entry)

    def scene_note(self, entry: Entry) -> str:
        if not (entry.candidate or {}).get("from_file"):
            return ""
        return tr(
            "batch_comic_from_file",
            "No database knows it. <b>The file is enough to put it away</b>;"
            " check the title first.",
        )

    def _row_data(self, entry: Entry) -> RowData:
        """A book: its spine at the left, the author, the format as a tag."""
        data = super()._row_data(entry)
        data.book = True
        data.by_tone = "ink-muted"
        data.year = ""
        formats = sorted(
            {f.suffix.lstrip(".").upper() for f in entry.files if f.suffix}
        )
        data.tags = formats[:1]
        return data
