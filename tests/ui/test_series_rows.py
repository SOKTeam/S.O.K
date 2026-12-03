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
"""The volumes of a series share one row: in the list, and on the books page."""

from pathlib import Path

import pytest

from sok.core.batch import STATUS_AMBIGUOUS, STATUS_READY, BatchMatch
from sok.ui.components.file_row import RowData
from sok.ui.components.organize.media_list import (
    Entry,
    MediaList,
    is_series_key,
)
from sok.ui.i18n import tr, trn
from sok.ui.pages.books_page import BooksPage

# ----------------------------------------------------------- MediaList


def series_of(entry: Entry):
    """ "Dune 2.epub" is volume 2 of Dune; a name without a number is alone."""
    name, _, number = entry.files[0].stem.rpartition(" ")
    return (name, float(number)) if number.isdigit() else None


def make_row(entry: Entry) -> RowData:
    return RowData(entry.files[0].stem, confidence=entry.confidence)


def make_series_row(entries):
    return RowData(f"series of {len(entries)}")


def make_list(qtbot, names, details=None) -> MediaList:
    def detail(entries, current):
        if details is not None:
            details.append(([e.key.name for e in entries], current))
        return None

    media = MediaList(
        make_row,
        [".epub"],
        series_of=series_of,
        make_series_row=make_series_row,
        make_series_detail=detail,
    )
    qtbot.addWidget(media)
    media.add_files([Path("/b") / n for n in names])
    return media


def test_two_volumes_or_more_share_a_row_in_their_order(qtbot):
    media = make_list(qtbot, ["Dune 2.epub", "Heat.epub", "Dune 1.epub"])

    series = media.series_of_item(Path("/b/Dune 1.epub"))

    assert is_series_key(series)
    assert [e.key.name for e in media.series_entries(series)] == [
        "Dune 1.epub",
        "Dune 2.epub",
    ]
    assert media.series_of_item(Path("/b/Heat.epub")) is None
    # Each volume stays an item of its own.
    assert len(media.entries()) == 3
    assert media.item_files(series) == [Path("/b/Dune 1.epub"), Path("/b/Dune 2.epub")]


def test_one_volume_alone_is_a_row_of_its_own(qtbot):
    media = make_list(qtbot, ["Dune 1.epub", "Heat.epub"])

    assert media.series_of_item(Path("/b/Dune 1.epub")) is None


def test_the_first_row_selected_is_the_series(qtbot):
    media = make_list(qtbot, ["Dune 1.epub", "Dune 2.epub"])

    assert media.is_series(media.current())
    assert media.entry(media.current()) is None


def test_the_volumes_of_the_open_series_come_after_it(qtbot):
    media = make_list(qtbot, ["Dune 1.epub", "Dune 2.epub", "Heat.epub"])
    series = media.current()

    media.select_next()
    assert media.current() == Path("/b/Dune 1.epub")
    media.select_next()
    assert media.current() == Path("/b/Dune 2.epub")
    media.select_next()
    assert media.current() == Path("/b/Heat.epub")
    # Closed again: the next row up is the series itself.
    media.select_next(-1)
    assert media.current() == series


def test_the_open_series_lists_its_volumes_and_the_one_selected(qtbot):
    details = []
    media = make_list(qtbot, ["Dune 1.epub", "Dune 2.epub"], details)

    media.set_current(Path("/b/Dune 2.epub"))

    assert details[-1] == (["Dune 1.epub", "Dune 2.epub"], Path("/b/Dune 2.epub"))


def test_leaving_a_series_removes_all_its_volumes(qtbot):
    media = make_list(qtbot, ["Dune 1.epub", "Dune 2.epub", "Heat.epub"])

    media.remove_files(media.item_files(media.current()))

    assert [e.key.name for e in media.entries()] == ["Heat.epub"]
    assert media.current() == Path("/b/Heat.epub")


def test_a_series_left_with_one_volume_becomes_a_row_again(qtbot):
    media = make_list(qtbot, ["Dune 1.epub", "Dune 2.epub"])
    series = media.current()

    media.remove_files([Path("/b/Dune 2.epub")])

    assert not media.is_series(series)
    assert media.current() == Path("/b/Dune 1.epub")


# ----------------------------------------------------------- Books page


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    from sok.ui.pages import books_page

    class Config:
        def get(self, key, default=None):
            return {"default_comics_path": ""}.get(key, default)

    monkeypatch.setattr(books_page, "get_config_manager", lambda: Config())
    src = tmp_path / "src"
    names = [
        "Frank Herbert - [Dune 01] - Dune.epub",
        "Frank Herbert - [Dune 02] - Le Messie de Dune.epub",
        "One Piece - T101.cbz",
        "One Piece - T102.cbz",
        "Dune - T01.cbz",
    ]
    src.mkdir()
    files = [src / n for n in names]
    for f in files:
        f.write_bytes(b"x")
    widget = BooksPage()
    qtbot.addWidget(widget)
    widget._dest_drop.set_path(tmp_path)
    widget._search_runner.run = lambda *args, **kwargs: None
    widget.load_files(files)
    dune = {"id": 1, "title": "Dune", "authors": ["Frank Herbert"]}
    messiah = {"id": 2, "title": "Le Messie de Dune", "authors": ["Frank Herbert"]}
    widget._on_batch_search_done(
        [
            BatchMatch([files[0]], "Dune", None, [dune], 0, STATUS_READY),
            BatchMatch(
                [files[1]], "Messie", None, [messiah, dune], 0, STATUS_AMBIGUOUS
            ),
            BatchMatch([files[2]], "x", None, [], None, "missing"),
            BatchMatch([files[3]], "x", None, [], None, "missing"),
            BatchMatch([files[4]], "x", None, [], None, "missing"),
        ]
    )
    widget.files = files
    return widget


def test_books_and_comics_of_one_name_are_apart(page):
    media = page._list
    dune = media.series_of_item(page.files[0])
    one_piece = media.series_of_item(page.files[2])

    assert [e.files[0] for e in media.series_entries(dune)] == page.files[:2]
    assert [e.files[0] for e in media.series_entries(one_piece)] == page.files[2:4]
    # The comic "Dune - T01" is alone: not a volume of the books.
    assert media.series_of_item(page.files[4]) is None


def test_the_series_row_names_it_and_says_what_waits(page):
    media = page._list
    data = page._phased_series_row(
        media.series_entries(media.series_of_item(page.files[0]))
    )

    assert data.title == "Dune"
    assert data.by == "Frank Herbert"
    assert data.note == (
        trn("batch_series_volumes", 2, "Series · {n} volume", "Series · {n} volumes")
        + " · "
        + trn("batch_volumes_to_pick", 1, "{n} volume to pick", "{n} volumes to pick")
    )
    # The gauge of its least sure volume.
    assert data.confidence == 2


def test_the_scene_of_a_series_leaves_all_its_volumes(page):
    media = page._list
    series = media.series_of_item(page.files[0])
    media.set_current(series)

    assert not page._not_it_btn.isVisibleTo(page)
    assert page._leave_btn.text() == tr("batch_leave_series", "Leave this series")
    page._leave_current()

    assert page.files[0] not in media.files()
    assert page.files[1] not in media.files()
    assert page.files[2] in media.files()


def test_a_volume_has_its_own_scene(page):
    page._list.set_current(page.files[0])

    assert page._leave_btn.text() == tr("batch_leave_file", "Leave this file")


def test_the_series_row_follows_its_volumes_in_a_rename(page):
    media = page._list
    volumes = media.series_entries(media.series_of_item(page.files[0]))

    volumes[0].phase, volumes[1].phase = "done", "current"
    assert page._phased_series_row(volumes).phase == "current"

    volumes[1].phase = "failed"
    assert page._phased_series_row(volumes).phase == "failed"

    volumes[1].phase = "done"
    assert page._phased_series_row(volumes).phase == "done"
