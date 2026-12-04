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
"""The Movies screen with a movie the library already has."""

import pytest

from sok.core.batch import STATUS_READY, BatchMatch
from sok.library import better_version
from sok.ui import i18n
from sok.ui.components.organize.copies import CompareTable
from sok.ui.pages import batch_page
from sok.ui.pages.movies_page import MoviesPage


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch, rename_history):
    monkeypatch.setattr(i18n._translator_instance, "_translations", {})
    monkeypatch.setattr(i18n._translator_instance, "_loaded", True)
    monkeypatch.setattr(better_version, "mkvmerge_path", lambda: None)
    monkeypatch.setattr(batch_page, "mkvmerge_path", lambda: None)
    src, dest = tmp_path / "src", tmp_path / "dest"
    src.mkdir()
    dest.mkdir()
    # The library has Dune in 1080p, renamed by S.O.K.
    old = dest / "Dune (2021).mkv"
    old.write_bytes(b"x" * 4)
    from sok.core.history import record

    with record("movie", rename_history) as journal:
        journal.moved("/dl/Dune.2021.1080p.BluRay.x264.mkv", str(old), None)
    names = ["Dune.2021.2160p.WEB-DL.DV.x265.mkv", "Heat.1995.1080p.mkv"]
    for name in names:
        (src / name).write_bytes(b"x" * 10)
    widget = MoviesPage()
    qtbot.addWidget(widget)
    widget._dest_drop.set_path(dest)
    files = [src / n for n in names]
    widget._list.add_files(files)
    runs = []
    widget._organize_runner.run = lambda *args, **kwargs: runs.append(args)
    widget._search_runner.run = lambda *args, **kwargs: None
    results = []
    for f in files:
        title, year = f.stem.split(".")[:2]
        cand = [{"id": 1, "title": title, "release_date": f"{year}-01-01"}]
        results.append(BatchMatch([f], title, int(year), cand, 0, STATUS_READY))
    widget._on_batch_search_done(results)
    widget.runs, widget.files, widget.old = runs, files, old
    return widget


def entries(page):
    return {e.files[0].name.split(".")[0]: e for e in page._list.entries()}


def test_a_better_version_waits_and_only_the_rest_is_ready(page):
    dune = entries(page)["Dune"]

    assert dune.copies[0].verdict == better_version.BETTER
    assert page._action_btn._count == 1
    data = page._row_data(dune)
    assert (data.verdict, data.verdict_ink) == ("Better version · ", "1080p → 4K")
    assert data.status == "to replace"


def test_the_scene_compares_and_offers_replace(page):
    dune = entries(page)["Dune"]
    page._list.set_current(dune.key)
    page._show_scene(dune.key)

    assert isinstance(page._scene._extra, CompareTable)
    assert not page._replace_btn.isHidden()
    assert page._replace_btn.text() == "Replace"
    assert "trash" in page._scene._destination_label.text()


def test_replace_makes_it_ready_and_sends_the_old_copy_along(page):
    dune = entries(page)["Dune"]
    page._list.set_current(dune.key)

    page._toggle_replace()

    assert page._action_btn._count == 2
    assert page._replace_btn.text() == "Keep the old one"
    page._start_rename()
    worker = page.runs[0][0]
    assert worker._replacing == {str(dune.key): str(page.old)}


def test_a_new_destination_checks_again(page, tmp_path):
    other = tmp_path / "other"
    other.mkdir()

    page._dest_drop.set_path(other)
    page._refresh_previews_and_action()

    assert entries(page)["Dune"].copies == [None]
    assert page._action_btn._count == 2
