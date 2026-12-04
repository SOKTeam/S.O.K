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
"""A comic no service knows is Ready on its own file (series and volume)."""

import asyncio
import zipfile
from pathlib import Path

import pytest

from sok.config.config_manager import SERIES_BOOK_FORMAT
from sok.core.batch import (
    STATUS_AMBIGUOUS,
    STATUS_MISSING,
    STATUS_READY,
    BatchMatcher,
    parse_book,
    same_book,
)
from sok.core.interfaces import ContentType
from sok.file_operations import book_operations
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import FROM_COMICINFO, FROM_FOLDER, FROM_NAME
from sok.server.search import _candidate


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """The settings the book operations read: books by series."""

    class Config:
        def get(self, key, default=None):
            return {"book_format": SERIES_BOOK_FORMAT}.get(key, default)

    monkeypatch.setattr(book_operations, "get_config_manager", lambda: Config())


class FakeManager:
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    async def search(self, query, content_type, **kwargs):
        self.calls.append(query)
        return {"results": self.results.get(query, [])}


def write(path: Path, sheet: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".cbz":
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("001.jpg", b"x")
            if sheet:
                archive.writestr("ComicInfo.xml", f"<ComicInfo>{sheet}</ComicInfo>")
    else:
        path.write_bytes(b"x")
    return path


def from_file(path: Path):
    return BookFileOperations().comic_from_file(path)


# ----------------------------------------------------------- comic_from_file


def test_a_volume_key_in_the_name_is_enough(tmp_path):
    file = write(tmp_path / "Astérix - T38 - La Fille de Vercingétorix.cbr")

    found = from_file(file)

    assert found is not None
    assert found["from_file"] is True
    assert (found["series"], found["series_number"], found["title"]) == (
        "Astérix",
        38,
        "La Fille de Vercingétorix",
    )
    assert found["series_source"] == FROM_NAME


def test_a_volume_without_title_is_called_by_its_series(tmp_path):
    found = from_file(write(tmp_path / "One Piece - T103.cbz"))

    assert (found["title"], found["series_number"]) == ("One Piece", 103)


def test_comicinfo_gives_series_number_author_and_year(tmp_path):
    file = write(
        tmp_path / "scan.cbz",
        "<Series>Saga</Series><Number>2</Number><Title>Chapitre deux</Title>"
        "<Writer>Brian K. Vaughan</Writer><Publisher>Image</Publisher>"
        "<Year>2013</Year>",
    )

    found = from_file(file)

    assert (found["series"], found["series_number"]) == ("Saga", 2)
    assert found["series_source"] == FROM_COMICINFO
    assert found["title"] == "Chapitre deux"
    assert found["authors"] == ["Brian K. Vaughan"]
    assert (found["publisher"], found["published_date"]) == ("Image", "2013")


def test_a_numbered_comic_of_a_series_folder_keeps_its_title(tmp_path):
    found = from_file(write(tmp_path / "Saga" / "02 - Le titre.cbz"))

    assert (found["series"], found["series_number"]) == ("Saga", 2)
    assert found["series_source"] == FROM_FOLDER
    assert found["title"] == "Le titre"


@pytest.mark.parametrize(
    "name",
    [
        # A bare number is a guess, not a volume.
        "scan_0034.cbz",
        # No volume number.
        "Watchmen.cbz",
        # A book, not a comic.
        "Herbert - [Dune 02] - Le Messie de Dune.epub",
    ],
)
def test_no_sure_series_and_volume_gives_nothing(tmp_path, name):
    assert from_file(write(tmp_path / name)) is None


def test_a_numbered_comic_of_a_series_folder_is_named_without_its_number(tmp_path):
    file = write(tmp_path / "Saga" / "02 - Le titre.cbz")

    folders, name = BookFileOperations().batch_target(None, file, True)

    assert (folders, name) == (["Saga"], "Saga - T02 - Le titre.cbz")


# ----------------------------------------------------------- BatchMatcher


def matcher(manager):
    return BatchMatcher(manager, ContentType.BOOK, parse_book, None, same_book)


def test_a_comic_no_service_knows_is_ready_on_its_file(tmp_path):
    file = write(tmp_path / "Astérix - T38 - La Fille de Vercingétorix.cbr")

    match = asyncio.run(matcher(FakeManager()).match([file]))

    assert (match.status, match.selected) == (STATUS_READY, 0)
    assert match.candidates[0]["from_file"] is True


def test_the_results_of_the_service_stay_after_the_file(tmp_path):
    file = write(tmp_path / "Astérix - T38 - La Fille de Vercingétorix.cbr")
    other = {"id": "x", "title": "Astérix chez les Pictes", "authors": ["Ferri"]}
    # A comic is searched by its series.
    manager = FakeManager({"Astérix": [other]})

    match = asyncio.run(matcher(manager).match([file]))

    assert match.status == STATUS_READY
    assert [c.get("from_file", False) for c in match.candidates] == [True, False]


def test_a_comic_the_service_knows_keeps_its_result(tmp_path):
    file = write(tmp_path / "Astérix - T38 - La Fille de Vercingétorix.cbr")
    known = {"id": "cv1", "title": "Astérix", "authors": ["Ferri"]}
    manager = FakeManager({"Astérix": [known]})

    match = asyncio.run(matcher(manager).match([file]))

    assert (match.status, match.selected) == (STATUS_READY, 0)
    # The number of the volume, read from the file, goes with the series.
    assert match.candidates == [{**known, "series_number": 38}]
    assert manager.calls == ["Astérix"]


def test_a_typed_search_gives_only_the_results_of_the_service(tmp_path):
    file = write(tmp_path / "One Piece - T103.cbz")

    match = asyncio.run(matcher(FakeManager()).match([file], "One Piece"))

    assert (match.status, match.candidates) == (STATUS_MISSING, [])


def test_a_comic_without_a_volume_is_searched_by_its_title(tmp_path):
    file = write(tmp_path / "Watchmen.cbz")
    results = {"Watchmen": [{"id": "a", "title": "Watchmen", "authors": ["Moore"]}]}
    # Two series of one title (two editions) are one comic series.
    results["Watchmen"].append({"id": "b", "title": "Watchmen", "authors": ["Other"]})

    match = asyncio.run(matcher(FakeManager(results)).match([file]))

    assert (match.status, match.selected) == (STATUS_READY, 0)
    assert not any(c.get("from_file") for c in match.candidates)


def test_a_comic_matching_nothing_is_to_pick(tmp_path):
    file = write(tmp_path / "Watchmen.cbz")
    results = {"Watchmen": [{"id": "a", "title": "Watchmen: Rorschach"}]}

    match = asyncio.run(matcher(FakeManager(results)).match([file]))

    assert match.status == STATUS_AMBIGUOUS


def test_the_server_tells_a_result_read_from_the_file(tmp_path):
    found = from_file(write(tmp_path / "One Piece - T103.cbz"))

    shown = _candidate(found)

    assert shown["from_file"] is True
    assert (shown["series"], shown["series_number"], shown["series_source"]) == (
        "One Piece",
        103,
        FROM_NAME,
    )
    assert _candidate({"title": "Dune"})["from_file"] is False


# ----------------------------------------------------------- Books page


@pytest.mark.parametrize(
    ("model", "lead"),
    [
        (SERIES_BOOK_FORMAT, "Filed by series."),
        ("{author} - {title} ({year})", "Filed by author."),
    ],
)
def test_the_lead_of_the_books_page_follows_the_layout(monkeypatch, model, lead):
    from sok.ui.pages import books_page

    class Config:
        def get(self, key, default=None):
            return {"book_format": model}.get(key, default)

    monkeypatch.setattr(books_page, "get_config_manager", lambda: Config())
    monkeypatch.setattr(books_page, "tr", lambda key, default: default)

    page = books_page.BooksPage.__new__(books_page.BooksPage)

    assert page.lead_prefix([object()]) == [lead]
    assert page.lead_prefix([]) == []
