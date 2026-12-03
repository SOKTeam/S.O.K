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
""" "Your library" on the home page of the desktop app."""

import pytest
from PySide6.QtCore import QPointF, Qt

from sok.ui.pages import home_page, library_texts
from sok.ui.pages.home_page import HomeScene, LibraryBlock, library_block

COUNTS = {
    "movies": 1240,
    "series": 86,
    "episodes": 3412,
    "tracks": 9800,
    "books": 312,
    "comics": 40,
    "games": 54,
}


@pytest.fixture(autouse=True)
def english(monkeypatch):
    def plural(key, n, one, other, shown=None):
        return (one if n == 1 else other).replace("{n}", shown or str(n))

    for module in (home_page, library_texts):
        monkeypatch.setattr(module, "tr", lambda key, default=None: default)
        monkeypatch.setattr(module, "trn", plural)
    monkeypatch.setattr(library_texts, "number", lambda n: f"{n:,}")


class FakeStore:
    def __init__(self, counts=None, summary=None):
        self._counts, self._summary = counts, summary

    def counts(self):
        return self._counts

    def summary(self):
        return self._summary


def found(unavailable=(), gone=()):
    return {"counts": COUNTS, "unavailable": list(unavailable), "gone": list(gone)}


def summary(*left):
    findings = [{"left": flag} for flag in left]
    return {"date": "2026-12-03T10:00:00+00:00", "report": {"findings": findings}}


def test_nothing_shows_before_the_first_count():
    assert library_block(None) is None
    assert library_block(FakeStore()) is None


def test_the_counts_read_line_by_line():
    block = library_block(FakeStore(found()))
    assert [(name, value) for name, value, _ in block.fields] == [
        ("Movies", "1,240"),
        ("TV Shows", "86 · 3,412 episodes"),
        ("Music", "9,800 tracks"),
        ("Books", "312 · 40 comics"),
        ("Games", "54"),
    ]
    assert block.line == "Not checked yet."
    assert block.key == "Check"
    assert not block.caution


def test_points_to_look_at_are_counted_without_those_left():
    block = library_block(FakeStore(found(), summary(False, False, True)))
    assert block.line == "2 points to look at"
    assert block.caution
    assert block.key == "See"


def test_nothing_to_report():
    block = library_block(FakeStore(found(), summary(True)))
    assert block.line.startswith("Nothing to report · checked ")
    assert not block.caution


def test_an_unplugged_disk_is_unavailable_not_zero():
    block = library_block(
        FakeStore(found(["movies"], ["/Volumes/Media 2/Movies"]), summary(False))
    )
    assert block.fields[0] == ("Movies", "unavailable", True)
    assert block.line == "/Volumes/Media 2/Movies is not there."
    assert block.caution


def test_a_click_on_the_block_opens_the_library(qtbot):
    scene = HomeScene()
    qtbot.addWidget(scene)
    scene.resize(420, 600)
    block = LibraryBlock(
        [("Movies", "12", False)] * 5, "Nothing to report", False, "See"
    )
    scene.set_library(block)
    scene.grab()  # paints, which places the block
    with qtbot.waitSignal(scene.library_clicked):
        qtbot.mouseClick(
            scene, Qt.MouseButton.LeftButton, pos=QPointF(60, 110).toPoint()
        )
