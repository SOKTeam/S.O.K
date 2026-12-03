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
"""Where a book or a comic goes: by series, by author, the comics folder."""

import zipfile
from pathlib import Path

import pytest

from sok.config.config_manager import (
    BOOK_FORMAT,
    SERIES_BOOK_FORMAT,
    ConfigManager,
)
from sok.file_operations import book_operations
from sok.file_operations.book_operations import (
    BookFileOperations,
    fill_parts,
    volume_text,
)
from sok.file_operations.book_series import FROM_FOLDER
from sok.media.books.book import Book


def book(title, author="", date=None):
    item = Book(title, "fr", None, author)
    item.published_date = date
    return item


@pytest.fixture
def settings(monkeypatch):
    """The settings the book operations read, by series unless changed."""
    values = {"book_format": SERIES_BOOK_FORMAT}

    class Config:
        def get(self, key, default=None):
            return values.get(key, default)

    monkeypatch.setattr(book_operations, "get_config_manager", lambda: Config())
    return values


def target(item, path):
    folders, name = BookFileOperations().batch_target(item, Path(path), True)
    return "/".join([*folders, name])


def write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_by_series_a_book_goes_in_its_series_folder(settings):
    item = book("Les Enfants de Dune", "Frank Herbert", "1976")
    name = "Frank Herbert - [Dune 03] - Les Enfants de Dune.epub"

    assert target(item, name) == "Frank Herbert/Dune/03 - Les Enfants de Dune.epub"


def test_by_series_a_book_without_series_goes_in_its_author_folder(settings):
    item = book("Projet Dernière Chance", "Andy Weir", "2021")

    assert target(item, "project_hail_mary.epub") == (
        "Andy Weir/Projet Dernière Chance.epub"
    )


def test_a_sorted_book_keeps_the_series_of_its_folder(settings, tmp_path):
    file = write(tmp_path / "Frank Herbert" / "Dune" / "02 - Le Messie de Dune.epub")

    info = BookFileOperations().series_info(str(file))

    assert (info["series"], info["series_number"]) == ("Dune", 2)
    assert info["series_source"] == FROM_FOLDER
    item = book("Le Messie de Dune", "Frank Herbert")
    assert target(item, file) == "Frank Herbert/Dune/02 - Le Messie de Dune.epub"


def test_by_author_a_book_keeps_its_own_folder(settings):
    settings["book_format"] = BOOK_FORMAT
    item = book("Les Enfants de Dune", "Frank Herbert", "1976")

    assert target(item, "Frank Herbert - [Dune 03] - Les Enfants de Dune.epub") == (
        "Frank Herbert/Frank Herbert - Les Enfants de Dune (1976)/"
        "Frank Herbert - Les Enfants de Dune (1976).epub"
    )


@pytest.mark.parametrize(
    "name, expected",
    [
        (
            "One Piece - Tome 101 - Les stars entrent en scène.cbz",
            "One Piece/One Piece - T101 - Les stars entrent en scène.cbz",
        ),
        ("one-piece-v103.cbz", "one piece/one piece - T103.cbz"),
        ("Dragon Ball - T1,5.cbr", "Dragon Ball/Dragon Ball - T01.5.cbr"),
        # A comic without a series is its own series.
        ("Watchmen.cbz", "Watchmen/Watchmen.cbz"),
    ],
)
def test_a_comic_follows_the_comic_format(settings, name, expected):
    # What a book service finds for a comic is never its file name.
    assert target(book("Watchmen", "Alan Moore"), name) == expected


def test_a_comic_takes_the_title_of_its_sheet(settings, tmp_path):
    cbz = tmp_path / "One Piece - T103.cbz"
    with zipfile.ZipFile(cbz, "w") as archive:
        archive.writestr(
            "ComicInfo.xml",
            "<ComicInfo><Series>One Piece</Series><Number>103</Number>"
            "<Title>Le Pirate</Title></ComicInfo>",
        )

    assert target(book("x"), cbz) == "One Piece/One Piece - T103 - Le Pirate.cbz"


def test_a_comic_named_by_its_sheet_alone_takes_the_title_of_its_sheet(
    settings, tmp_path
):
    cbz = tmp_path / "scan.cbz"
    with zipfile.ZipFile(cbz, "w") as archive:
        archive.writestr(
            "ComicInfo.xml",
            "<ComicInfo><Series>Saga</Series><Number>2</Number>"
            "<Title>Chapitre deux</Title></ComicInfo>",
        )

    assert target(book("x"), cbz) == "Saga/Saga - T02 - Chapitre deux.cbz"


def test_a_numbered_comic_of_a_series_folder_keeps_only_its_title(settings, tmp_path):
    cbz = write(tmp_path / "Saga" / "02 - Le titre.cbz")

    assert target(book("x"), cbz) == "Saga/Saga - T02 - Le titre.cbz"


def test_the_comic_format_of_the_settings_is_used(settings):
    settings["comic_format"] = "{series}/{volume} - {title}"

    assert target(book("x"), "Saga - T02 - Titre.cbz") == "Saga/02 - Titre.cbz"


def test_the_name_alone_follows_the_format(settings):
    item = book("Les Enfants de Dune", "Frank Herbert")
    name = "Frank Herbert - [Dune 03] - Les Enfants de Dune.epub"

    assert BookFileOperations().generate_new_filename(item, name) == (
        "03 - Les Enfants de Dune.epub"
    )


def test_comics_go_to_their_own_folder(settings, tmp_path):
    books, comics = tmp_path / "Livres", tmp_path / "BD"
    epub = write(tmp_path / "in" / "Frank Herbert - Dune.epub")
    cbz = write(tmp_path / "in" / "Saga - T01.cbz")
    steps = []

    report = BookFileOperations().organize_items_batch(
        [(epub, book("Dune", "Frank Herbert")), (cbz, book("Saga"))],
        str(books),
        progress_callback=lambda current, total, _: steps.append((current, total)),
        comics_path=str(comics),
    )

    assert sorted(m["to"] for m in report["moved"]) == [
        str(comics / "Saga" / "Saga - T01.cbz"),
        str(books / "Frank Herbert" / "Dune.epub"),
    ]
    assert report["total_moved"] == 2
    assert steps == [(1, 2), (2, 2)]


def test_without_a_comics_folder_comics_go_with_the_books(settings, tmp_path):
    cbz = write(tmp_path / "in" / "Saga - T01.cbz")

    report = BookFileOperations().organize_items_batch(
        [(cbz, book("Saga"))], str(tmp_path / "Livres"), comics_path=""
    )

    assert report["moved"][0]["to"] == str(tmp_path / "Livres/Saga/Saga - T01.cbz")


def test_fill_parts_leaves_out_an_empty_folder_and_volume():
    values = {"author": "Andy Weir", "title": "Projet", "series": ""}

    assert fill_parts(SERIES_BOOK_FORMAT, values, "x") == ["Andy Weir", "Projet"]
    assert fill_parts("{series}/{series} - T{volume}", {"series": "W"}, "x") == [
        "W",
        "W",
    ]


def test_volume_text():
    assert [volume_text(n) for n in (None, 1, 12, 103, 1.5)] == [
        "",
        "01",
        "12",
        "103",
        "01.5",
    ]


def test_a_new_install_files_books_by_series(tmp_path):
    assert ConfigManager(tmp_path / "config.json").get("book_format") == (
        SERIES_BOOK_FORMAT
    )


def test_an_install_with_settings_keeps_its_book_format(tmp_path):
    first = ConfigManager(tmp_path / "config.json")
    first.set("book_format", BOOK_FORMAT)

    assert ConfigManager(tmp_path / "config.json").get("book_format") == BOOK_FORMAT
