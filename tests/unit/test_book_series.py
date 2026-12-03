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
"""The series of a book or a comic: file name, EPUB sheet, ComicInfo.xml."""

import zipfile

import pytest

from sok.file_operations import BookFileOperations
from sok.file_operations.book_series import (
    FROM_COMICINFO,
    FROM_EPUB,
    FROM_NAME,
    is_comic,
    merge_series,
    parse_comic_name,
    read_comicinfo,
)
from sok.library.inventory import media_extensions


def make_cbz(path, sheet=None, sheet_name="ComicInfo.xml"):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("001.png", b"page")
        if sheet is not None:
            fields = "".join(f"<{k}>{v}</{k}>" for k, v in sheet.items())
            archive.writestr(
                sheet_name,
                '<?xml version="1.0"?><ComicInfo '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f"{fields}</ComicInfo>",
            )
    return path


def make_epub(path, metadata="", opf_path="OEBPS/content.opf"):
    opf = (
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
        'version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        "<dc:title>Le Messie de Dune</dc:title><dc:creator>Frank Herbert</dc:creator>"
        f"{metadata}</metadata></package>"
    )
    container = (
        '<?xml version="1.0"?><container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        f'<rootfile full-path="{opf_path}" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr(opf_path, opf)
    return path


EPUB3_SERIES = (
    '<meta property="belongs-to-collection" id="c1">Dune</meta>'
    '<meta refines="#c1" property="collection-type">series</meta>'
    '<meta refines="#c1" property="group-position">2</meta>'
)
CALIBRE_SERIES = (
    '<meta name="calibre:series" content="Dune"/>'
    '<meta name="calibre:series_index" content="2.0"/>'
)


@pytest.mark.parametrize(
    "name, series, number, title",
    [
        (
            "One Piece - T101 - Les stars entrent en scène.cbz",
            "One Piece",
            101,
            "Les stars entrent en scène",
        ),
        ("One Piece - T103.cbz", "One Piece", 103, None),
        ("One Piece - Tome 102.cbz", "One Piece", 102, None),
        ("One.Piece.T101.FR.cbz", "One Piece", 101, "FR"),
        (
            "asterix-t38-la-fille-de-vercingetorix.cbr",
            "asterix",
            38,
            "la fille de vercingetorix",
        ),
        ("Saga v01 (2012) (Digital).cbz", "Saga", 1, None),
        ("Essai Vol - Vol. 05 - Un titre.cbz", "Essai Vol", 5, "Un titre"),
        ("Batman #012.cbz", "Batman", 12, None),
        ("Blacksad n°3.cbz", "Blacksad", 3, None),
        ("OP_103_[Glenat].cbz", "OP", 103, None),
        ("one-piece-104.cbz", "one piece", 104, None),
        ("Akira 01 - Tetsuo.cb7", "Akira", 1, "Tetsuo"),
        ("Spider-Man 2099 - T01.cbz", "Spider-Man 2099", 1, None),
        ("100 Bullets T01.cbz", "100 Bullets", 1, None),
        ("Dragon Ball - T1,5.cbz", "Dragon Ball", 1.5, None),
    ],
)
def test_comic_names_give_series_and_volume(name, series, number, title):
    info = parse_comic_name(name)
    assert (info["series"], info["series_number"], info["title"]) == (
        series,
        number,
        title,
    )


@pytest.mark.parametrize(
    "name", ["Watchmen.cbz", "Tintin au Tibet.cbz", "Part One.cbz"]
)
def test_comic_names_without_a_number_give_only_a_title(name):
    info = parse_comic_name(name)
    assert info["series"] is None and info["series_number"] is None
    assert info["title"] == name[:-4]


def test_a_word_ending_in_t_is_not_a_volume():
    # "Part 2": the t of Part is not the key of a volume.
    info = parse_comic_name("Saint-Tropez Part 2.cbz")
    assert info["series"] == "Saint-Tropez Part"
    assert info["series_number"] == 2


def test_year_of_the_name_is_kept():
    assert parse_comic_name("Saga v01 (2012) (Digital).cbz")["year"] == 2012


def test_comic_extensions():
    assert is_comic("a.CBZ") and is_comic("a.cbr") and is_comic("a.cb7")
    assert not is_comic("a.epub") and not is_comic("a.pdf")
    assert ".cb7" in BookFileOperations().supported_extensions
    assert {".cbz", ".cbr", ".cb7"} <= media_extensions()["books"]


def test_comicinfo_gives_series_number_and_people(tmp_path):
    cbz = make_cbz(
        tmp_path / "x.cbz",
        {
            "Series": "One Piece",
            "Number": "101",
            "Volume": "1997",
            "Title": "Les stars entrent en scène",
            "Writer": "Eiichiro Oda",
            "Publisher": "Glénat",
            "Year": "2022",
            "LanguageISO": "fr",
            "Manga": "YesAndRightToLeft",
        },
    )
    sheet = read_comicinfo(cbz)
    assert sheet["series"] == "One Piece"
    # Number, not Volume: Volume is the run of a comic (often a year).
    assert sheet["series_number"] == 101
    assert sheet["title"] == "Les stars entrent en scène"
    assert sheet["author"] == "Eiichiro Oda"
    assert sheet["publisher"] == "Glénat"
    assert sheet["year"] == 2022
    assert sheet["language"] == "fr"
    assert sheet["manga"] is True


def test_comicinfo_volume_when_there_is_no_number(tmp_path):
    cbz = make_cbz(tmp_path / "x.cbz", {"Series": "Essai", "Volume": "5"})
    assert read_comicinfo(cbz)["series_number"] == 5


def test_comicinfo_writer_and_penciller_are_the_authors(tmp_path):
    cbz = make_cbz(
        tmp_path / "x.cbz",
        {
            "Series": "Astérix",
            "Writer": "Jean-Yves Ferri",
            "Penciller": "Didier Conrad",
        },
    )
    assert read_comicinfo(cbz)["authors"] == ["Jean-Yves Ferri", "Didier Conrad"]


def test_comicinfo_in_a_folder_of_the_archive(tmp_path):
    cbz = make_cbz(
        tmp_path / "x.cbz", {"Series": "Saga", "Number": "2"}, "Saga/comicinfo.xml"
    )
    assert read_comicinfo(cbz)["series_number"] == 2


@pytest.mark.parametrize("content", [None, "broken"])
def test_comicinfo_missing_or_unreadable_gives_nothing(tmp_path, content):
    if content is None:
        cbz = make_cbz(tmp_path / "x.cbz")
    else:
        cbz = tmp_path / "x.cbz"
        cbz.write_text(content)
    assert read_comicinfo(cbz) == {}


def test_comicinfo_with_bad_xml_gives_nothing(tmp_path):
    cbz = tmp_path / "x.cbz"
    with zipfile.ZipFile(cbz, "w") as archive:
        archive.writestr("ComicInfo.xml", "<ComicInfo><Series>")
    assert read_comicinfo(cbz) == {}


@pytest.mark.parametrize("metadata", [EPUB3_SERIES, CALIBRE_SERIES])
def test_epub_series_from_epub3_or_calibre(tmp_path, metadata):
    epub = make_epub(tmp_path / "02 - Le Messie de Dune.epub", metadata)
    found = BookFileOperations().read_metadata(str(epub))
    assert (found["series"], found["series_number"]) == ("Dune", 2)
    assert found["title"] == "Le Messie de Dune"


def test_epub3_collection_that_is_not_a_series_is_left_out(tmp_path):
    metadata = (
        '<meta property="belongs-to-collection" id="c1">Prix Hugo</meta>'
        '<meta refines="#c1" property="collection-type">set</meta>'
    )
    epub = make_epub(tmp_path / "x.epub", metadata)
    assert BookFileOperations().read_metadata(str(epub))["series"] is None


def test_epub_package_named_by_the_container(tmp_path):
    epub = make_epub(tmp_path / "x.epub", CALIBRE_SERIES, opf_path="book/package.opf")
    assert BookFileOperations().read_metadata(str(epub))["series"] == "Dune"


def test_series_info_name_comes_first(tmp_path):
    epub = make_epub(
        tmp_path / "Frank Herbert - [Dune 03] - Les Enfants de Dune.epub",
        CALIBRE_SERIES,
    )
    info = BookFileOperations().series_info(str(epub))
    assert info == {"series": "Dune", "series_number": 3, "series_source": FROM_NAME}


def test_series_info_from_the_epub_when_the_name_has_none(tmp_path):
    epub = make_epub(tmp_path / "Dune 2 - Messiah FR.epub", EPUB3_SERIES)
    info = BookFileOperations().series_info(str(epub))
    assert info == {"series": "Dune", "series_number": 2, "series_source": FROM_EPUB}


def test_series_info_from_comicinfo_when_the_name_has_none(tmp_path):
    cbz = make_cbz(tmp_path / "scan_0034.cbz", {"Series": "Blacksad", "Number": "1"})
    info = BookFileOperations().series_info(str(cbz))
    assert info == {
        "series": "Blacksad",
        "series_number": 1,
        "series_source": FROM_COMICINFO,
    }


def test_series_info_name_wins_over_a_different_sheet(tmp_path):
    cbz = make_cbz(
        tmp_path / "One Piece - T101.cbz", {"Series": "Naruto", "Number": "7"}
    )
    info = BookFileOperations().series_info(str(cbz))
    assert info == {
        "series": "One Piece",
        "series_number": 101,
        "series_source": FROM_NAME,
    }


def test_series_info_nothing_is_guessed(tmp_path):
    epub = make_epub(tmp_path / "Andy Weir - Projet Dernière Chance.epub")
    info = BookFileOperations().series_info(str(epub))
    assert info == {"series": None, "series_number": None, "series_source": None}


def test_series_info_of_a_cbr_reads_only_its_name(tmp_path):
    cbr = tmp_path / "Astérix - T38 - La Fille de Vercingétorix.cbr"
    cbr.write_bytes(b"Rar!")
    info = BookFileOperations().series_info(str(cbr))
    assert info == {
        "series": "Astérix",
        "series_number": 38,
        "series_source": FROM_NAME,
    }


def test_a_bare_number_is_a_guess():
    assert parse_comic_name("scan_0034.cbz")["guessed"] is True
    assert parse_comic_name("One Piece - T101.cbz")["guessed"] is False


def test_series_info_bare_number_without_a_sheet_is_kept(tmp_path):
    cbz = make_cbz(tmp_path / "Akira 01.cbz")
    info = BookFileOperations().series_info(str(cbz))
    assert info == {"series": "Akira", "series_number": 1, "series_source": FROM_NAME}


def test_merge_takes_the_number_of_a_sheet_that_agrees():
    merged = merge_series(
        {"series": "one piece", "series_number": None},
        {"series": "One Piece", "series_number": 101},
        FROM_COMICINFO,
    )
    assert merged == {
        "series": "one piece",
        "series_number": 101,
        "series_source": FROM_COMICINFO,
    }


def test_comic_file_name_is_read_by_book_operations():
    info = BookFileOperations().extract_info_from_filename(
        "One Piece - T101 - Titre.cbz"
    )
    assert info["series"] == "One Piece"
    assert info["series_number"] == 101
    assert info["title"] == "Titre"
    assert info["author"] is None
