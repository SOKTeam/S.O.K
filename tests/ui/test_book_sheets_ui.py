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
"""The series of the books on the desktop: the scene, the settings, the
history."""

import zipfile

import pytest

from sok.core.batch import STATUS_READY, BatchMatch
from sok.core.history import LINK, MOVE, Move
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_sheets import sheet_summary
from sok.ui.components.organize.tags_table import TagsTable, sheet_table
from sok.ui.components.settings.books_section import BooksSection
from sok.ui.pages import books_page
from sok.ui.pages.books_page import BooksPage
from sok.ui.pages.history_page import tags_fields

NAME = "Blacksad - T05 - Alors, tout tombe.cbz"
SHEET = "<ComicInfo><Series>Blacksad (FR)</Series><Year>2021</Year></ComicInfo>"


class FakeConfig:
    def __init__(self, **values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)

    def set(self, key, value):
        self._values[key] = value


class Item:
    title, author, published_date = "Blacksad", "Juan Díaz Canales", "2021"


@pytest.fixture(autouse=True)
def english(monkeypatch):
    from sok.ui import i18n

    monkeypatch.setattr(i18n._translator_instance, "_translations", {})
    monkeypatch.setattr(i18n._translator_instance, "_loaded", True)


def make_cbz(path, sheet=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("001.jpg", b"page")
        if sheet is not None:
            archive.writestr("ComicInfo.xml", sheet)
    return path


def rows_of(table):
    return {label: rest for label, *rest in table.rows()}


# ------------------------------------------------------------------ the table


def test_a_field_kept_repeats_its_value_faint(qtbot, tmp_path):
    cbz = make_cbz(tmp_path / NAME, SHEET)
    summary = sheet_summary(BookFileOperations(), Item(), cbz, replace=False)

    table = sheet_table(summary)

    rows = rows_of(table)
    assert rows["Series"] == ["Blacksad (FR)", "Blacksad (FR)", False]
    assert rows["Number"] == ["—", "5", True]
    assert rows["Volume title"] == ["—", "Alors, tout tombe", True]
    assert rows["Year"] == ["2021", "2021", False]
    assert table._foot == ("In the file", "ComicInfo.xml completed", True)


def test_replace_changes_the_series(qtbot, tmp_path):
    cbz = make_cbz(tmp_path / NAME, SHEET)
    summary = sheet_summary(BookFileOperations(), Item(), cbz, replace=True)

    assert rows_of(sheet_table(summary))["Series"] == [
        "Blacksad (FR)",
        "Blacksad",
        True,
    ]


def test_a_cbz_without_a_sheet_gets_one_added(qtbot, tmp_path):
    cbz = make_cbz(tmp_path / NAME)
    summary = sheet_summary(BookFileOperations(), Item(), cbz, replace=False)

    assert sheet_table(summary)._foot[1] == "ComicInfo.xml added"


def test_a_cbr_has_no_table(tmp_path):
    cbr = tmp_path / "Lastman - T03.cbr"
    cbr.write_bytes(b"Rar!")

    assert sheet_summary(BookFileOperations(), Item(), cbr, replace=False) is None


# ------------------------------------------------------------------ the scene


def comic_page(qtbot, tmp_path, monkeypatch, name=NAME, **settings):
    config = FakeConfig(**{"language": "en", "file_mode": MOVE, **settings})
    monkeypatch.setattr(books_page, "get_config_manager", lambda: config)
    file = tmp_path / "dl" / name
    if file.suffix == ".cbz":
        make_cbz(file, SHEET)
    else:
        file.parent.mkdir(parents=True)
        file.write_bytes(b"Rar!")
    page = BooksPage()
    qtbot.addWidget(page)
    page._search_runner.run = lambda *args, **kwargs: None
    page._list.add_files([file])
    candidate = {
        "id": f"file:{file.name}",
        "from_file": True,
        "title": "Alors, tout tombe",
        "authors": ["Juan Díaz Canales"],
        "published_date": "2021",
        "series": "Blacksad",
        "series_number": 5,
        "series_source": "name",
    }
    page._on_batch_search_done(
        [BatchMatch([file], "Blacksad", 2021, [candidate], 0, STATUS_READY)]
    )
    (entry,) = page._list.entries()
    page._list.set_current(entry.key)
    page._show_scene(entry.key)
    return page


def test_the_scene_shows_what_the_sort_writes(qtbot, tmp_path, monkeypatch):
    page = comic_page(qtbot, tmp_path, monkeypatch, book_write_series=True)

    table = page._scene._extra
    assert isinstance(table, TagsTable)
    assert rows_of(table)["Number"] == ["—", "5", True]


@pytest.mark.parametrize(
    "settings",
    [{}, {"book_write_series": True, "file_mode": LINK}],
)
def test_no_table_when_nothing_is_written(qtbot, tmp_path, monkeypatch, settings):
    page = comic_page(qtbot, tmp_path, monkeypatch, **settings)

    assert page._scene._extra is None


def test_a_cbr_says_it_cannot_be_written(qtbot, tmp_path, monkeypatch):
    page = comic_page(
        qtbot, tmp_path, monkeypatch, "Lastman - T03.cbr", book_write_series=True
    )
    entry = page._list.entries()[0]

    assert page._scene._extra is None
    assert (
        "In the file",
        "nothing written: S.O.K cannot write into a CBR",
    ) in page._sheet_field(entry)


# --------------------------------------------------------------- the settings


def test_the_switches_are_greyed_with_hard_links(qtbot):
    config = FakeConfig(book_write_series=True, file_mode=MOVE)
    section = BooksSection(config)
    qtbot.addWidget(section)
    section.retranslate()

    assert section._replace.box.isEnabled()
    section.follow_mode(LINK)
    assert not section._series.box.isEnabled()
    assert not section._replace.box.isEnabled()
    assert section._hint.text().startswith("Not with hard links")
    section.follow_mode(MOVE)
    assert section._series.box.isEnabled()


def test_replace_needs_the_series(qtbot):
    config = FakeConfig(file_mode=MOVE)
    section = BooksSection(config)
    qtbot.addWidget(section)
    section.retranslate()

    assert not section._replace.box.isEnabled()
    section._series.box.setChecked(True)
    assert config.get("book_write_series") is True
    assert section._replace.box.isEnabled()


# ---------------------------------------------------------------- the history


def test_the_history_counts_the_files_written():
    moves = [
        Move("a.cbz", "b.cbz", None, tags=["number"]),
        Move("c.epub", "d.epub", None, tags=["series"]),
        Move("e.cbr", "f.cbr", None),
    ]

    assert tags_fields(moves)[0] == ("Information written", "2 files")
