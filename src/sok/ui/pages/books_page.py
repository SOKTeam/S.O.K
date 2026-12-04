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

import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtWidgets import QPushButton, QWidget

from sok.config import get_config_manager
from sok.config.config_manager import BOOK_FORMAT
from sok.core.batch import (
    STATUS_AMBIGUOUS,
    STATUS_READY,
    BatchMatch,
    book_series,
    parse_book,
    same_book,
)
from sok.core.history import LINK, MOVE
from sok.core.interfaces import ContentType, MediaType
from sok.file_operations import BookFileOperations
from sok.file_operations.book_series import (
    FROM_COMICINFO,
    FROM_EPUB,
    FROM_FOLDER,
    FROM_NAME,
    is_comic,
    same_name,
)
from sok.file_operations.book_operations import volume_text
from sok.file_operations.book_sheets import sheet_summary, writable
from sok.file_operations.comic_pdfs import (
    BOOK,
    COMIC,
    comic_pdfs,
    images_only,
    is_pdf,
    waits_for_choice,
)
from sok.ui.i18n import tr, trn
from sok.ui.components.scene import SceneItem, Shape
from sok.ui.components.file_row import RowData
from sok.ui.components.organize.tags_table import sheet_table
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
from sok.ui.pages.batch_page import (
    SERVICE_NAMES,
    BatchPage,
    human_size,
    sized_image_url,
)

logger = logging.getLogger(__name__)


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


# The services that find comic series.
COMIC_SERVICES = ("anilist", "comicvine")


def comic_kind_text(candidate: Dict[str, Any]) -> str:
    """ "Manga" or "Comics" when a comic service or ComicInfo.xml says so,
    else "" (S.O.K does not guess)."""
    kind = candidate.get("comic_kind")
    if kind == "manga":
        return tr("batch_kind_manga", "Manga")
    if kind == "comics":
        return tr("batch_kind_comics", "Comics")
    return ""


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
        103" when the title is the series. A comic series a service found:
        its own subtitle, then the volume of the file."""
        if candidate.get("service") in COMIC_SERVICES:
            subtitle = super().scene_subtitle(item, candidate)
            number = candidate.get("series_number")
            if number is None:
                return subtitle
            volume = tr("batch_volume_n", "Volume {n}").format(n=volume_number(number))
            return " · ".join(x for x in (subtitle, volume) if x)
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
        """A comic: its type when it is sure (manga, comics), and where its
        series was read when it comes from its file."""
        candidate = entry.candidate or {}
        fields = []
        kind = comic_kind_text(candidate)
        if kind:
            fields.append((tr("batch_comic_type", "Type"), kind))
        if candidate.get("from_file"):
            fields.append(
                (
                    tr("batch_series_read_in", "Series read in"),
                    series_source_text(candidate.get("series_source") or ""),
                )
            )
        return fields

    def found_via(self, entry: Entry) -> str:
        candidate = entry.candidate or {}
        if candidate.get("from_file"):
            return tr("batch_found_none", "no database")
        if candidate.get("service") in COMIC_SERVICES:
            return SERVICE_NAMES[candidate["service"]]
        return super().found_via(entry)

    def scene_note(self, entry: Entry) -> str:
        if not (entry.candidate or {}).get("from_file"):
            return ""
        return tr(
            "batch_comic_from_file",
            "No database knows it. <b>The file is enough to put it away</b>;"
            " check the title first.",
        )

    # ----------------------------------------------------- PDF of comics

    def _pdf_of(self, entry: Optional[Entry]) -> Optional[Path]:
        """The PDF of an item of one PDF file, else None."""
        if entry is None or len(entry.files) != 1 or not is_pdf(entry.files[0]):
            return None
        return entry.files[0]

    def _kind_keys(self) -> Tuple[QPushButton, QPushButton]:
        """The keys "It's a comic" and "It's a book" of the scene of a PDF,
        made the first time."""
        keys = self.__dict__.get("_pdf_keys")
        if keys is None:
            comic = self._scene.add_action(second_row=True)
            comic.clicked.connect(lambda: self._set_pdf_kind(COMIC))
            book = self._scene.add_action(second_row=True)
            book.clicked.connect(lambda: self._set_pdf_kind(BOOK))
            keys = self.__dict__["_pdf_keys"] = (comic, book)
        return keys

    def _show_kind_keys(self, entry: Optional[Entry]) -> None:
        """A PDF: "It's a comic" while it is a book, "It's a book" while it
        is a comic; both while it waits for the choice (a PDF of images)."""
        comic, book = self._kind_keys()
        comic.setText(tr("batch_is_comic", "It's a comic"))
        book.setText(tr("batch_is_book", "It's a book"))
        pdf = self._pdf_of(entry)
        if pdf is None:
            comic.setVisible(False)
            book.setVisible(False)
            return
        waiting = waits_for_choice(pdf)
        comic.setVisible(waiting or not is_comic(pdf))
        book.setVisible(waiting or is_comic(pdf))

    def _set_pdf_kind(self, kind: str) -> None:
        """Keep what the PDF of the scene is, then search it again as what
        it now is: its series, its search and its folder change."""
        entry = self._list.entry(self._scene_key) if self._scene_key else None
        pdf = self._pdf_of(entry)
        if entry is None or pdf is None:
            return
        try:
            comic_pdfs().set(pdf, kind)
        except (OSError, ValueError) as exc:
            logger.warning("Could not keep what %s is: %s", pdf.name, exc)
            return
        self.__dict__.setdefault("_series_cache", {}).pop(pdf, None)
        self._list.regroup()
        self._start_batch_search([list(entry.files)])

    def asks_on_scene(self, entry: Entry) -> bool:
        """A PDF of images waiting for "comic or book" shows its scene and
        its two keys; "This is not it" still opens the results."""
        pdf = self._pdf_of(entry)
        return pdf is not None and waits_for_choice(pdf)

    def _show_scene(self, key: Path) -> None:
        super()._show_scene(key)
        entry = None if self._list.is_series(key) else self._list.entry(key)
        self._show_kind_keys(entry)
        if entry is None:
            return
        table = self._sheet_table(entry)
        self._scene.set_extra(table)
        if table is not None:
            self._fit_after_extra()

    # ------------------------------------------------- Series in the file

    @staticmethod
    def writes_series() -> bool:
        """Whether a sort writes the series into the files: the setting is
        on and the files are not hard links."""
        config = get_config_manager()
        return bool(config.get("book_write_series")) and (
            config.get("file_mode", MOVE) != LINK
        )

    def _sheet_table(self, entry: Entry) -> Optional[QWidget]:
        """What the sort writes into the sheet of a CBZ or an EPUB."""
        if not self.writes_series() or entry.candidate is None or not entry.files:
            return None
        item = self._media_item(entry.candidate, entry.files)
        if item is None:
            return None
        summary = sheet_summary(
            self._ops,
            item,
            sorted(entry.files)[0],
            bool(get_config_manager().get("book_replace_series")),
        )
        return sheet_table(summary) if summary is not None else None

    def _sheet_field(self, entry: Entry) -> List[Tuple[str, str]]:
        """A CBR, a CB7 or a PDF says S.O.K cannot write into it."""
        if not self.writes_series() or not entry.files:
            return []
        file = sorted(entry.files)[0]
        if writable(file):
            return []
        return [
            (
                tr("sheet_in_file", "In the file"),
                tr(
                    "sheet_cannot_write",
                    "nothing written: S.O.K cannot write into a {format}",
                ).format(format=file.suffix[1:].upper()),
            )
        ]

    def _on_batch_search_done(self, results: List[BatchMatch]) -> None:
        """A PDF of images the user did not call a comic or a book yet is
        never Ready by itself: it waits for the choice (waits_for_choice)."""
        for result in results:
            if result.status == STATUS_READY and waits_for_choice(result.file):
                result.status = STATUS_AMBIGUOUS
        super()._on_batch_search_done(results)

    def _fields(self, entry: Entry, item: Any) -> List[Tuple[str, str]]:
        """A PDF of images says so, after its format and its size."""
        fields = super()._fields(entry, item) + self._sheet_field(entry)
        pdf = self._pdf_of(entry)
        if pdf is not None and images_only(pdf):
            content = (
                tr("batch_content", "Content"),
                tr("batch_images_only", "images only"),
            )
            at = next(
                (
                    i + 1
                    for i, (label, _v) in reversed(list(enumerate(fields)))
                    if label in (tr("batch_format", "Format"), tr("batch_size", "Size"))
                ),
                0,
            )
            fields.insert(at, content)
        return fields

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
        if candidate.get("service") in COMIC_SERVICES:
            # A service knows the series, not the title of the volume: the
            # title is the one of the file.
            local = BookFileOperations().comic_from_file(entry.files[0]) or {}
            title = local.get("title") or ""
            return "" if same_name(title, candidate.get("title") or "") else title
        item = self._media_item(entry.candidate, entry.files)
        return item.title if item is not None else entry.query

    def _series_name(self, entries: List[Entry]) -> str:
        """The name of a series, read from its files; written as the service
        that found it writes it when it is the same name ("one piece" gives
        One Piece), never a translation."""
        series = self._series_info(entries[0].files[0])["series"] or ""
        for entry in entries:
            found = str((entry.candidate or {}).get("title") or "")
            if (entry.candidate or {}).get("service") in COMIC_SERVICES and same_name(
                found, series
            ):
                return found
        return series

    def series_row(self, entries: List[Entry]) -> RowData:
        """A series: its name, its author, how many volumes, the format;
        the gauge of its least sure volume."""
        data = self._row_data(entries[0])
        data.title = self._series_name(entries)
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
        kinds = {(e.candidate or {}).get("comic_kind") for e in entries}
        if kinds == {"manga"}:
            note = trn(
                "batch_manga_volumes", n, "Manga · {n} volume", "Manga · {n} volumes"
            )
        elif kinds == {"comics"}:
            note = trn(
                "batch_comics_volumes",
                n,
                "Comics · {n} volume",
                "Comics · {n} volumes",
            )
        else:
            note = trn(
                "batch_series_volumes",
                n,
                "Series · {n} volume",
                "Series · {n} volumes",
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
        series = self._series_name(entries) or first.query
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
