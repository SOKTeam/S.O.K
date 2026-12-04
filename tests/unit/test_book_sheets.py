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
"""The series written into the books and comics a sort files (book_sheets)."""

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from sok.core.history import COPY, record
from sok.file_operations import organize
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import epub_series
from sok.file_operations.book_sheets import (
    SheetError,
    SheetWriter,
    read_sheet,
    restore_sheet,
    wanted_sheet,
    writable,
    write_sheet,
)

PAGE = b"\xff\xd8\xff\xe0" + b"page" * 64

COMICINFO = """<?xml version="1.0" encoding="utf-8"?>
<ComicInfo xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <Series>Blacksad (FR)</Series>
  <Volume>5</Volume>
  <Summary>Weekly, Solomon &amp; co.</Summary>
  <Year>2021</Year>
</ComicInfo>
"""

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf"
      media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""


def package(version="3.0", metas=""):
    return f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="id">urn:uuid:1</dc:identifier>
    <dc:title>La Forêt sombre</dc:title>
    <dc:creator>Liu Cixin</dc:creator>
    {metas}
  </metadata>
  <manifest><item id="t" href="text.xhtml" media-type="application/xhtml+xml"/></manifest>
  <spine><itemref idref="t"/></spine>
</package>
"""


def make_cbz(path: Path, sheet=None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("001.jpg", PAGE)
        archive.writestr("002.jpg", PAGE)
        if sheet is not None:
            archive.writestr("ComicInfo.xml", sheet)
    return path


def make_epub(path: Path, version="3.0", metas="") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED
        )
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("OEBPS/content.opf", package(version, metas))
        archive.writestr("OEBPS/text.xhtml", "<html><body>Texte</body></html>")
    return path


def entries(path: Path):
    with zipfile.ZipFile(path) as archive:
        return {i.filename: archive.read(i) for i in archive.infolist()}


def comicinfo(path: Path):
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("ComicInfo.xml"))
    return {el.tag.rsplit("}", 1)[-1]: el.text for el in root}


def opf(path: Path):
    with zipfile.ZipFile(path) as archive:
        return ET.fromstring(archive.read("OEBPS/content.opf"))


# ------------------------------------------------------------------- CBZ


def test_only_a_cbz_and_an_epub_can_be_written_into(tmp_path):
    assert writable("a.cbz") and writable("b.EPUB")
    for name in ("c.cbr", "d.cb7", "e.pdf"):
        assert not writable(name)
        with pytest.raises(SheetError):
            read_sheet(tmp_path / name)


def test_a_cbz_without_a_sheet_gets_one_added(tmp_path):
    cbz = make_cbz(tmp_path / "One Piece - T104.cbz")
    pages = entries(cbz)

    written, before = write_sheet(cbz, {"series": "One Piece", "number": "104"})

    assert written == ["number", "series"]
    assert before == {"entry": "ComicInfo.xml", "sheet": None}
    assert comicinfo(cbz) == {"Series": "One Piece", "Number": "104"}
    after = entries(cbz)
    assert {k: after[k] for k in pages} == pages


def test_undo_takes_out_a_sheet_s_o_k_added(tmp_path):
    cbz = make_cbz(tmp_path / "One Piece - T104.cbz")
    pages = entries(cbz)
    _, before = write_sheet(cbz, {"series": "One Piece"})

    restore_sheet(cbz, before)

    assert entries(cbz) == pages


def test_a_sheet_keeps_the_fields_s_o_k_does_not_write(tmp_path):
    cbz = make_cbz(tmp_path / "Blacksad 5.cbz", COMICINFO)

    write_sheet(cbz, {"number": "5", "title": "Alors, tout tombe", "writer": "Díaz"})

    fields = comicinfo(cbz)
    assert fields["Series"] == "Blacksad (FR)"
    assert fields["Number"] == "5"
    assert fields["Title"] == "Alors, tout tombe"
    assert fields["Writer"] == "Díaz"
    # Never touched: the volume, the summary (with its &), the year.
    assert fields["Volume"] == "5"
    assert fields["Summary"] == "Weekly, Solomon & co."
    assert fields["Year"] == "2021"


def test_undo_puts_back_the_sheet_a_cbz_had(tmp_path):
    cbz = make_cbz(tmp_path / "Blacksad 5.cbz", COMICINFO)
    had = entries(cbz)
    _, before = write_sheet(cbz, {"series": "Blacksad", "number": "5"})

    restore_sheet(cbz, before)

    assert entries(cbz) == had


def test_a_broken_sheet_is_written_anew(tmp_path):
    cbz = make_cbz(tmp_path / "Blacksad 5.cbz", "<ComicInfo><Series>")

    assert read_sheet(cbz).values == {}
    write_sheet(cbz, {"series": "Blacksad"})

    assert comicinfo(cbz) == {"Series": "Blacksad"}


def test_a_file_that_is_not_an_archive_cannot_be_written(tmp_path):
    fake = tmp_path / "Blacksad 5.cbz"
    fake.write_text("not a zip")

    with pytest.raises(SheetError):
        write_sheet(fake, {"series": "Blacksad"})


# ------------------------------------------------------------------- EPUB


def test_an_epub_3_gets_its_series_both_ways(tmp_path):
    epub = make_epub(tmp_path / "La Forêt sombre.epub")

    write_sheet(epub, {"series": "Le Problème à trois corps", "number": "2"})

    root = opf(epub)
    assert epub_series(root) == {
        "series": "Le Problème à trois corps",
        "series_number": 2,
    }
    metas = [el for el in root.iter() if el.tag.endswith("meta")]
    names = {el.get("name"): el.get("content") for el in metas if el.get("name")}
    assert names["calibre:series"] == "Le Problème à trois corps"
    assert names["calibre:series_index"] == "2"
    properties = {el.get("property"): el.text for el in metas if el.get("property")}
    assert properties["belongs-to-collection"] == "Le Problème à trois corps"
    assert properties["group-position"] == "2"
    # The title and the author stay those of the publisher.
    assert read_sheet(epub).values == {
        "series": "Le Problème à trois corps",
        "number": "2",
    }


def test_an_epub_stays_an_epub(tmp_path):
    epub = make_epub(tmp_path / "La Forêt sombre.epub")

    write_sheet(epub, {"series": "Le Problème à trois corps", "number": "2"})

    with zipfile.ZipFile(epub) as archive:
        first = archive.infolist()[0]
        assert first.filename == "mimetype"
        assert first.compress_type == zipfile.ZIP_STORED
        assert archive.read("OEBPS/text.xhtml") == b"<html><body>Texte</body></html>"
        assert archive.testzip() is None


def test_an_epub_2_gets_the_calibre_fields_only(tmp_path):
    epub = make_epub(tmp_path / "Dune.epub", version="2.0")

    write_sheet(epub, {"series": "Dune", "number": "1"})

    metas = [el for el in opf(epub).iter() if el.tag.endswith("meta")]
    assert {el.get("name") for el in metas} == {
        "calibre:series",
        "calibre:series_index",
    }


def test_the_series_an_epub_had_is_replaced_not_doubled(tmp_path):
    old = (
        '<meta name="calibre:series" content="Trois corps"/>\n'
        '    <meta name="calibre:series_index" content="3"/>\n'
        '    <meta property="belongs-to-collection" id="c1">Trois corps</meta>\n'
        '    <meta refines="#c1" property="group-position">3</meta>'
    )
    epub = make_epub(tmp_path / "La Forêt sombre.epub", metas=old)

    write_sheet(epub, {"series": "Le Problème à trois corps", "number": "2"})

    metas = [el for el in opf(epub).iter() if el.tag.endswith("meta")]
    assert sum(el.get("name") == "calibre:series" for el in metas) == 1
    assert sum(el.get("property") == "belongs-to-collection" for el in metas) == 1
    assert read_sheet(epub).values["number"] == "2"


def test_undo_puts_back_the_package_an_epub_had(tmp_path):
    epub = make_epub(tmp_path / "La Forêt sombre.epub")
    had = entries(epub)
    _, before = write_sheet(epub, {"series": "Le Problème à trois corps"})

    restore_sheet(epub, before)

    assert entries(epub) == had


# ------------------------------------------------------------------- Sort


class Item:
    def __init__(self, title="", author="", published_date=""):
        self.title = title
        self.author = author
        self.published_date = published_date


class FakeConfig:
    def __init__(self, **values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)


@pytest.fixture
def mode(monkeypatch):
    """Choose the file mode of the sorts."""

    def choose(file_mode):
        config = FakeConfig(file_mode=file_mode)
        monkeypatch.setattr(organize, "get_config_manager", lambda: config)

    choose("move")
    return choose


def test_what_a_comic_should_say_is_what_named_it(tmp_path):
    cbz = make_cbz(tmp_path / "Blacksad - T05 - Alors, tout tombe.cbz")
    item = Item("Blacksad", "Juan Díaz Canales", "2021-09-24")

    wanted = wanted_sheet(BookFileOperations(), item, cbz)

    assert wanted == {
        "series": "Blacksad",
        "number": "5",
        "title": "Alors, tout tombe",
        "writer": "Juan Díaz Canales",
        "year": "2021",
    }


def test_an_epub_should_say_its_series_only(tmp_path):
    epub = make_epub(tmp_path / "Liu Cixin - [Trois corps 02] - La Forêt sombre.epub")

    wanted = wanted_sheet(BookFileOperations(), Item("La Forêt sombre"), epub)

    assert wanted == {"series": "Trois corps", "number": "2"}


def test_a_book_without_a_series_has_nothing_to_say(tmp_path):
    epub = make_epub(tmp_path / "Frank Herbert - Dune.epub")

    assert wanted_sheet(BookFileOperations(), Item("Dune"), epub) == {}
    assert wanted_sheet(BookFileOperations(), Item(), tmp_path / "Lastman 3.cbr") == {}


def sort_books(tmp_path, files, replace=False):
    """Sort books and comics from tmp/in to tmp/out, writing their series."""
    ops = BookFileOperations()
    mappings = [(f, Item(f.stem.split(" - ")[0], "Juan Díaz Canales")) for f in files]
    sheets = SheetWriter(ops, replace)
    sheets.prepare(mappings)
    with record("book") as journal:
        report = ops.organize_items_batch(
            mappings, str(tmp_path / "out"), comics_path=""
        )
        count = sheets.write(report["moved"], journal)
    return (
        journal,
        sheets,
        count,
        {Path(m["from"]): Path(m["to"]) for m in report["moved"]},
    )


def test_a_sort_writes_the_series_and_keeps_what_was_there(
    tmp_path, rename_history, mode
):
    cbz = make_cbz(
        tmp_path / "in" / "Blacksad - T05 - Alors, tout tombe.cbz", COMICINFO
    )
    journal, sheets, count, moved = sort_books(tmp_path, [cbz])

    fields = comicinfo(moved[cbz])
    # Filled where empty; the series it had is kept.
    assert fields["Series"] == "Blacksad (FR)"
    assert fields["Number"] == "5"
    assert fields["Title"] == "Alors, tout tombe"
    assert count == 1 and sheets.warnings == []
    move = rename_history.get(journal.operation_id).moves[0]
    assert move.tags == ["number", "title", "writer"]
    assert move.tags_before["entry"] == "ComicInfo.xml"


def test_replace_changes_the_series_a_comic_had(tmp_path, rename_history, mode):
    cbz = make_cbz(
        tmp_path / "in" / "Blacksad - T05 - Alors, tout tombe.cbz", COMICINFO
    )

    _, _, _, moved = sort_books(tmp_path, [cbz], replace=True)

    assert comicinfo(moved[cbz])["Series"] == "Blacksad"


def test_undo_of_a_sort_puts_the_sheet_back(tmp_path, rename_history, mode):
    cbz = make_cbz(
        tmp_path / "in" / "Blacksad - T05 - Alors, tout tombe.cbz", COMICINFO
    )
    had = entries(cbz)
    journal, _, _, _ = sort_books(tmp_path, [cbz])

    rename_history.undo(journal.operation_id)

    assert entries(cbz) == had


def test_undo_of_a_copy_with_a_sheet_removes_the_copy(tmp_path, rename_history, mode):
    mode(COPY)
    cbz = make_cbz(tmp_path / "in" / "One Piece - T104.cbz")
    pages = entries(cbz)
    journal, _, count, moved = sort_books(tmp_path, [cbz])
    assert count == 1
    # The original of a copy is never written into.
    assert entries(cbz) == pages

    rename_history.undo(journal.operation_id)

    assert not moved[cbz].exists()
    assert entries(cbz) == pages


def test_a_file_that_cannot_be_written_is_sorted_with_a_warning(
    tmp_path, rename_history, mode
):
    broken = tmp_path / "in" / "One Piece - T104.cbz"
    broken.parent.mkdir(parents=True)
    broken.write_text("not a zip")
    other = make_cbz(tmp_path / "in" / "Blacksad - T05.cbz")

    journal, sheets, count, moved = sort_books(tmp_path, [broken, other])

    assert moved[broken].exists() and count == 1
    assert [w["file"] for w in sheets.warnings] == [str(broken)]
    errors = [m.tags_error for m in rename_history.get(journal.operation_id).moves]
    assert sum(1 for e in errors if e) == 1


def test_nothing_is_written_when_the_file_says_it_already(
    tmp_path, rename_history, mode
):
    cbz = make_cbz(tmp_path / "in" / "One Piece - T104.cbz")
    item = Item("One Piece", "Juan Díaz Canales")
    write_sheet(cbz, wanted_sheet(BookFileOperations(), item, cbz))

    _, _, count, _ = sort_books(tmp_path, [cbz])

    assert count == 0
