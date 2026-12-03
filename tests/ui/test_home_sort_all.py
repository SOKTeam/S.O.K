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
""" "Sort all" of the home page: the confirm step, then each media page."""

from pathlib import Path

import pytest

from sok.core.batch import STATUS_MISSING, STATUS_READY, BatchMatch
from sok.ui.pages import home_page
from sok.ui.pages.home_page import Disk, HomePage, room_needed
from sok.ui.pages.movies_page import MoviesPage


def media_page(qtbot, folder, names, with_dest=True):
    src, dest = folder / "src", folder / "dest"
    src.mkdir(parents=True)
    dest.mkdir()
    page = MoviesPage()
    qtbot.addWidget(page)
    # Without destination: a folder that is not there (a disk unplugged).
    page._dest_drop.set_path(dest if with_dest else folder / "gone")
    files = [src / n for n in names]
    for f in files:
        f.write_bytes(b"x" * 10)
    page._list.add_files(files)
    results = []
    for f in files:
        if f.name.startswith("DSC"):
            results.append(BatchMatch([f], f.stem, None, [], None, STATUS_MISSING))
        else:
            title, year = f.stem.split(".")
            cand = [{"id": 1, "title": title, "release_date": f"{year}-01-01"}]
            results.append(BatchMatch([f], title, int(year), cand, 0, STATUS_READY))
    page._search_runner.run = lambda *args, **kwargs: None
    page._on_batch_search_done(results)
    page.runs = []
    page._organize_runner.run = lambda *args, **kwargs: page.runs.append(args)
    return page


def finish(page, success, stopped=False):
    """The worker of the page ended: its report."""
    worker, on_done, _on_error = page.runs[-1]
    on_done(
        {
            "total": success,
            "success": success,
            "moved": [],
            "errors": [],
            "skipped": [],
            "stopped": stopped,
        }
    )


@pytest.fixture
def home(qtbot, tmp_path):
    movies = media_page(
        qtbot, tmp_path / "a", ["Dune.2021.mkv", "Heat.1995.mkv", "DSC_1.mp4"]
    )
    others = media_page(qtbot, tmp_path / "b", ["Alien.1979.mkv"])
    widget = HomePage()
    qtbot.addWidget(widget)
    widget.set_pages(
        [(2, lambda: "Movies", movies, False), (5, lambda: "Others", others, False)]
    )
    widget.show()
    widget.movies, widget.others = movies, others
    return widget


def test_sort_all_shows_when_files_are_ready(home):
    assert not home._sort_btn.isHidden()
    assert home._sort_btn._count == 3
    assert not home._choose_btn._primary


def test_nothing_moves_before_sort(home):
    home.ask_sort_all()

    assert home._sort_state == "confirm"
    assert not home.movies.runs and not home.others.runs
    assert "3" in home._title.text()

    home._on_escape()
    assert home._sort_state is None


def test_each_page_sorts_after_the_other(home):
    home.ask_sort_all()
    home._start_sort()

    assert home._sort_state == "sorting"
    assert len(home.movies.runs) == 1 and not home.others.runs
    finish(home.movies, 2)
    assert len(home.others.runs) == 1
    finish(home.others, 1)

    assert home._sort_state == "sorted"
    assert [i.sorted for i in home._sort_items] == [2, 1]
    assert not home._history_btn.isHidden()


def test_stop_ends_after_the_page_in_progress(home):
    home.ask_sort_all()
    home._start_sort()
    home._on_back_key()  # Stop
    finish(home.movies, 1, stopped=True)

    assert home._sort_state == "sorted"
    assert not home.others.runs
    assert home._sort_items[1].state == "skipped"


def test_a_page_without_destination_stays(qtbot, tmp_path):
    movies = media_page(qtbot, tmp_path / "a", ["Dune.2021.mkv"], with_dest=False)
    home = HomePage()
    qtbot.addWidget(home)
    home.set_pages([(2, lambda: "Movies", movies, False)])
    home.show()
    home.ask_sort_all()
    home._start_sort()

    assert not movies.runs
    assert home._sort_state == "sorted"


def test_the_bar_follows_all_the_types(home):
    home.ask_sort_all()
    home._start_sort()
    home._on_sort_progress(home.movies, 1, 2)

    assert not home._sort_bar.isHidden()
    assert home._sort_bar.maximum() == 3
    assert home._sort_bar.value() == 1


def test_what_waits_is_one_key_away_after_sorting(home):
    home.ask_sort_all()
    home._start_sort()
    finish(home.movies, 2)
    finish(home.others, 1)

    # DSC_1.mp4 waits on the movies page (index 2).
    assert not home._waiting_btn.isHidden()
    assert home._waiting_index == 2


class TestRoom:
    def key(self, folder):
        return "A" if str(folder).startswith("/a") else "B"

    def test_a_move_on_one_disk_takes_no_room(self):
        moves = [(Path("/a/in/x.mkv"), 100, Path("/a/out"))]
        assert room_needed(moves, "move", self.key) == {}

    def test_a_move_to_another_disk_takes_the_size(self):
        moves = [
            (Path("/a/in/x.mkv"), 100, Path("/b/out")),
            (Path("/b/in/y.mkv"), 50, Path("/b/out")),
        ]
        assert room_needed(moves, "move", self.key) == {"B": 100}

    def test_a_copy_always_takes_the_size(self):
        moves = [(Path("/a/in/x.mkv"), 100, Path("/a/out"))]
        assert room_needed(moves, "copy", self.key) == {"A": 100}

    def test_a_hard_link_takes_none(self):
        moves = [(Path("/a/in/x.mkv"), 100, Path("/b/out"))]
        assert room_needed(moves, "link", self.key) == {}


def test_the_disks_show_what_sorting_adds(home):
    home._disks = [Disk("Media", 1000, 300, "MEDIA")]
    home.ask_sort_all()
    item = home._sort_items[0]
    item.plan.sizes = [(Path("/x"), 120)]
    home._sort_items = home._sort_items[:1]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(home_page, "room_needed", lambda moves, mode: {"MEDIA": 400})
        disks, line, short = home._room_after(home._sort_items)
    assert disks[0].adding == 400
    assert short
    assert "Media" in line
