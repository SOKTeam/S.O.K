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
"""A PDF of images, and the PDF files the user says are comics."""

import asyncio
import json

import pytest

from sok.config.config_manager import SERIES_BOOK_FORMAT
from sok.core.batch import STATUS_READY, BatchMatcher, book_series, parse_book, same_book
from sok.core.interfaces import ContentType
from sok.file_operations import book_operations, comic_pdfs
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import is_comic, parse_comic_name
from sok.file_operations.comic_pdfs import (
    BOOK,
    COMIC,
    COMIC_PDFS_FILE,
    ComicPdfs,
    images_only,
    waits_for_choice,
)
from sok.media.books.book import Book

TEXT = "Il était une fois, dans un royaume lointain, un dragon qui lisait des livres."


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """The settings the book operations read: books by series."""

    class Config:
        def get(self, key, default=None):
            return {"book_format": SERIES_BOOK_FORMAT}.get(key, default)

    monkeypatch.setattr(book_operations, "get_config_manager", lambda: Config())


# ------------------------------------------------------------- Images only


def test_a_pdf_of_scanned_pages_is_only_images(tmp_path, make_pdf):
    assert images_only(make_pdf(tmp_path / "Blacksad T01.pdf", pages=40))


def test_a_pdf_with_text_is_not(tmp_path, make_pdf):
    assert not images_only(make_pdf(tmp_path / "Dune.pdf", text=TEXT))
    # A scan with an OCR layer has text too.
    assert not images_only(make_pdf(tmp_path / "scan.pdf", text=TEXT, image=True))


def test_a_page_number_is_not_text(tmp_path, make_pdf):
    assert images_only(make_pdf(tmp_path / "a.pdf", text="12"))


def test_a_page_without_image_is_not_only_images(tmp_path, make_pdf):
    assert not images_only(make_pdf(tmp_path / "blank.pdf", image=False))


def test_a_broken_pdf_or_another_file_is_not(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    other = tmp_path / "a.cbz"
    other.write_bytes(b"x")
    assert not images_only(broken)
    assert not images_only(other)
    assert not images_only(tmp_path / "missing.pdf")


def test_reading_the_metadata_of_a_broken_pdf_does_not_fail(tmp_path):
    broken = tmp_path / "Annie Ernaux - Les Années.pdf"
    broken.write_bytes(b"not a pdf")
    assert BookFileOperations()._read_pdf_metadata(str(broken)) == {}


# ------------------------------------------------------------- The choices


def test_a_pdf_is_a_book_until_the_user_says_otherwise(tmp_path, make_pdf):
    pdf = make_pdf(tmp_path / "Blacksad T01.pdf")
    assert not is_comic(pdf)
    comic_pdfs.comic_pdfs().set(pdf, COMIC)
    assert is_comic(pdf)
    # By name alone too: the name of a file a rename builds.
    assert is_comic("Blacksad T01.pdf")
    comic_pdfs.comic_pdfs().set(pdf, BOOK)
    assert not is_comic(pdf)


def test_the_choice_is_kept_by_name_and_size(tmp_path, make_pdf):
    store = ComicPdfs(tmp_path / COMIC_PDFS_FILE)
    pdf = make_pdf(tmp_path / "a" / "Blacksad T01.pdf")
    store.set(pdf, COMIC)
    # Read again from the file, and found in another folder.
    again = ComicPdfs(tmp_path / COMIC_PDFS_FILE)
    moved = tmp_path / "b" / "Blacksad T01.pdf"
    moved.parent.mkdir()
    pdf.rename(moved)
    assert again.choice(moved) == COMIC
    # Another file of that name (another size) is not that one.
    other = make_pdf(tmp_path / "c" / "Blacksad T01.pdf", pages=9)
    assert again.choice(other) is None


def test_a_broken_choices_file_means_no_choice(tmp_path, make_pdf):
    (tmp_path / COMIC_PDFS_FILE).write_text("{oops", encoding="utf-8")
    store = ComicPdfs(tmp_path / COMIC_PDFS_FILE)
    assert store.choice(make_pdf(tmp_path / "a.pdf")) is None


def test_only_a_pdf_takes_a_choice(tmp_path):
    epub = tmp_path / "Dune.epub"
    epub.write_bytes(b"x")
    with pytest.raises(ValueError):
        comic_pdfs.comic_pdfs().set(epub, COMIC)


def test_a_pdf_of_images_waits_for_the_choice(tmp_path, make_pdf):
    pdf = make_pdf(tmp_path / "scan_0042.pdf")
    text = make_pdf(tmp_path / "Dune.pdf", text=TEXT)
    assert waits_for_choice(pdf)
    assert not waits_for_choice(text)
    comic_pdfs.comic_pdfs().set(pdf, BOOK)
    assert not waits_for_choice(pdf)


# ---------------------------------------------------------- As a comic


def test_a_comic_pdf_is_read_and_filed_as_a_comic(tmp_path, make_pdf):
    pdf = make_pdf(tmp_path / "Blacksad - T01 - Quelque part entre les ombres.pdf")
    comic_pdfs.comic_pdfs().set(pdf, COMIC)
    named = parse_comic_name(pdf.name)
    assert named["series"] == "Blacksad"
    assert named["title"] == "Quelque part entre les ombres"
    assert book_series(pdf)["key"] == "comic-blacksad"
    found = BookFileOperations().comic_from_file(pdf)
    assert found["series"] == "Blacksad" and found["series_number"] == 1
    item = Book(found["title"], "fr", None, "")
    folders, name = BookFileOperations().batch_target(item, pdf, True)
    assert folders == ["Blacksad"]
    assert name == "Blacksad - T01 - Quelque part entre les ombres.pdf"


def test_a_comic_pdf_no_service_knows_is_ready_from_its_file(tmp_path, make_pdf):
    class Manager:
        async def search(self, query, content_type, **kwargs):
            return {"results": []}

    pdf = make_pdf(tmp_path / "Blacksad T01.pdf")
    matcher = BatchMatcher(Manager(), ContentType.BOOK, parse_book, same_work=same_book)
    assert asyncio.run(matcher.match([pdf])).status != STATUS_READY
    comic_pdfs.comic_pdfs().set(pdf, COMIC)
    match = asyncio.run(matcher.match([pdf]))
    assert match.status == STATUS_READY
    assert match.candidates[0]["from_file"]


def test_a_sorted_comic_pdf_stays_a_comic(tmp_path, make_pdf):
    pdf = make_pdf(tmp_path / "in" / "Blacksad T01.pdf")
    comic_pdfs.comic_pdfs().set(pdf, COMIC)
    ops = BookFileOperations()
    item = Book(ops.comic_from_file(pdf)["title"], "fr", None, "")
    comics = tmp_path / "BD"
    report = ops.organize_items_batch(
        [(pdf, item)], str(tmp_path / "Livres"), comics_path=str(comics)
    )
    assert report["total_moved"] == 1
    target = comics / "Blacksad" / "Blacksad - T01.pdf"
    assert target.exists()
    assert is_comic(target)
    size = target.stat().st_size
    saved = json.loads(comic_pdfs.comic_pdfs().path.read_text(encoding="utf-8"))
    # The old name stays, for the undo.
    assert sorted(saved) == [f"blacksad - t01.pdf|{size}", f"blacksad t01.pdf|{size}"]
