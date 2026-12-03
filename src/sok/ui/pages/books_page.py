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

from PySide6.QtWidgets import QWidget

from sok.config import get_config_manager
from sok.config.config_manager import BOOK_FORMAT
from sok.core.batch import book_series, parse_book, same_book
from sok.core.interfaces import ContentType, MediaType
from sok.file_operations import BookFileOperations
from sok.file_operations.book_series import (
    FROM_COMICINFO,
    FROM_EPUB,
    FROM_FOLDER,
    FROM_NAME,
    is_comic,
)
from sok.file_operations.book_operations import volume_text
from sok.ui.i18n import tr, trn
from sok.ui.components.scene import SceneItem, Shape
from sok.ui.components.file_row import RowData
from sok.ui.components.organize.book_widgets import (
    VolumeChips,
    VolumeLine,
    VolumeLines,
)
from sok.ui.components.organize.media_list import (
    STATUS_OK,
    STATUS_PENDING,
    Entry,
)
from sok.ui.pages.batch_page import BatchPage, human_size, sized_image_url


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
    # The volumes of a series share one row (series_of).
    groups_series = True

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

    # ----------------------------------------------------------- Series

    def _series_info(self, file: Path) -> Dict[str, Any]:
        """The series of a file (book_series), read once: series,
        series_number and series_source, None without a series."""
        cache: Dict[Path, Dict[str, Any]] = self.__dict__.setdefault(
            "_series_cache", {}
        )
        if file not in cache:
            found = book_series(file) or {}
            cache[file] = {
                "key": found.get("key"),
                "series": found.get("name"),
                "series_number": found.get("number"),
                "series_source": found.get("source"),
            }
        return cache[file]

    def series_of(self, entry: Entry) -> Optional[Tuple[str, float]]:
        """The series of a volume (book_series); its number orders the
        volumes."""
        found = self._series_info(entry.files[0])
        if not found["key"]:
            return None
        number = found["series_number"]
        return found["key"], float(number) if number is not None else 1e9

    def _volume_code(self, entry: Entry) -> str:
        number = self._series_info(entry.files[0])["series_number"]
        return f"T{volume_text(number)}" if number is not None else "—"

    def _volume_title(self, entry: Entry) -> str:
        """The title of a volume; "" when it has none of its own (a comic
        named by its series and number)."""
        candidate = entry.candidate or {}
        if candidate.get("from_file"):
            series = self._series_info(entry.files[0])["series"]
            title = candidate.get("title") or ""
            return "" if title == series else title
        item = self._media_item(entry.candidate, entry.files)
        return item.title if item is not None else entry.query

    def series_row(self, entries: List[Entry]) -> RowData:
        """A series: its name, its author, how many volumes, the format;
        the gauge of its least sure volume."""
        data = self._row_data(entries[0])
        data.title = self._series_info(entries[0].files[0])["series"] or data.title
        data.unknown = False
        data.by = next(
            (
                self.item_author(item)
                for item in (self._media_item(e.candidate, e.files) for e in entries)
                if item is not None and self.item_author(item)
            ),
            "",
        )
        n = len(entries)
        note = trn(
            "batch_series_volumes", n, "Series · {n} volume", "Series · {n} volumes"
        )
        to_pick = sum(1 for e in entries if e.status not in (STATUS_OK, STATUS_PENDING))
        if to_pick:
            note += " · " + trn(
                "batch_volumes_to_pick",
                to_pick,
                "{n} volume to pick",
                "{n} volumes to pick",
            )
        data.note, data.was = note, ""
        data.confidence = min(e.confidence for e in entries)
        data.tags = sorted(
            {f.suffix.lstrip(".").upper() for e in entries for f in e.files if f.suffix}
        )[:1]
        return data

    def series_detail(
        self, entries: List[Entry], current: Optional[Path]
    ) -> Optional[QWidget]:
        """The volumes of the open series: number, title, where the number
        was read, or that the volume waits for a choice."""
        lines = []
        for entry in entries:
            if entry.status not in (STATUS_OK, STATUS_PENDING):
                side, tone = tr("web_status_to_pick", "to pick"), "accent-text"
            else:
                source = self._series_info(entry.files[0])["series_source"]
                side, tone = series_source_text(source or ""), "ink-faint"
            lines.append(
                VolumeLine(
                    entry.key,
                    self._volume_code(entry),
                    self._volume_title(entry),
                    entry.files[0].name,
                    side,
                    tone,
                )
            )
        return VolumeLines(
            lines,
            current,
            tr("batch_was", "was"),
            tr("batch_untitled", "untitled"),
        )

    def series_scene(self, entries: List[Entry]) -> Tuple[SceneItem, Optional[QWidget]]:
        """A series on the scene: its volumes stacked, their numbers, where
        the numbers were read, the services, the format, and where the
        first volume goes."""
        first = entries[0]
        series = self._series_info(first.files[0])["series"] or first.query
        images = []
        for entry in entries[:4]:
            item = self._media_item(entry.candidate, entry.files)
            url = sized_image_url(getattr(item, "poster_url", None), "scene")
            title = self._volume_title(entry) or series
            images.append((self._image(url, entry.key, 456, 684), title))
        author = self.series_row(entries).by
        n = len(entries)
        subtitle = " · ".join(
            x
            for x in (
                author,
                trn(
                    "batch_series_of",
                    n,
                    "series of {n} volume",
                    "series of {n} volumes",
                ),
            )
            if x
        )
        sources = list(
            dict.fromkeys(
                series_source_text(self._series_info(e.files[0])["series_source"] or "")
                for e in entries
            )
        )
        services = list(
            dict.fromkeys(self.found_via(e) for e in entries if e.status == STATUS_OK)
        )
        files = [f for e in entries for f in e.files]
        formats = sorted({f.suffix.lstrip(".").upper() for f in files if f.suffix})
        size = sum(f.stat().st_size for f in files if f.exists())
        format_text = " · ".join(
            x
            for x in (
                ", ".join(formats),
                trn("web_n_files", len(files), "{n} file", "{n} files"),
                human_size(size) if size else "",
            )
            if x
        )
        fields = [(tr("batch_series_read_in", "Series read in"), ", ".join(sources))]
        if services:
            fields.append(
                (tr("batch_found_with", "Recognized via"), ", ".join(services))
            )
        fields.append((tr("batch_format", "Format"), format_text))
        item = SceneItem(
            series,
            subtitle,
            image=images[0][0],
            shape=self.scene_shape,
            fields=fields,
            destination=self.scene_destination(first),
            behind=images[1:],
        )
        return item, VolumeChips([self._volume_code(e) for e in entries])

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
