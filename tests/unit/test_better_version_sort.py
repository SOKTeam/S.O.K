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
"""A better version replaces the copy of the library when it is sorted, and
what the rows say of an item the library has."""

from pathlib import Path

import pytest

from sok.core.history import record
from sok.core.media_manager import UniversalMediaManager
from sok.file_operations import video_operations
from sok.file_operations.video_operations import VideoFileOperations
from sok.library import better_version
from sok.library.better_version import BETTER, NOT_BETTER, UNSURE, Quality, Verdict
from sok.media.video.movie import Movie
from sok.ui.components.organize import copies
from sok.ui.components.organize.media_list import Entry
from sok.ui.components.settings.tools_section import program_in, shown_path


class FakeConfig:
    def __init__(self, **values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)


@pytest.fixture(autouse=True)
def english(monkeypatch):
    """The texts in English, whatever the language of the settings."""
    from sok.ui import i18n

    monkeypatch.setattr(i18n._translator_instance, "_translations", {})
    monkeypatch.setattr(i18n._translator_instance, "_loaded", True)


@pytest.fixture(autouse=True)
def no_mkvmerge(monkeypatch):
    monkeypatch.setattr(better_version, "mkvmerge_path", lambda: None)
    monkeypatch.setattr(video_operations, "read_tracks", lambda path: None)


def touch(path: Path, size: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


# ----------------------------------------------------------------- the sort


@pytest.fixture
def movie_sort(tmp_path, monkeypatch, rename_history):
    monkeypatch.setattr(
        video_operations, "get_config_manager", lambda: FakeConfig(skip_duplicates=True)
    )
    films = tmp_path / "Films"
    old = touch(films / "Dune (2021).mkv", 1)
    touch(films / "Dune (2021).nfo")
    french = touch(films / "Dune (2021).fr.srt")
    new = touch(tmp_path / "dl" / "Dune.2021.2160p.WEB-DL.mkv", 9)
    movie = Movie("Dune", "en", UniversalMediaManager())
    movie.year = 2021
    return films, old, french, new, movie


def test_a_better_version_takes_the_place_of_the_old_one(movie_sort, rename_history):
    films, old, french, new, movie = movie_sort

    with record("movie") as journal:
        report = VideoFileOperations().organize_movies_batch(
            [(new, movie)], str(films), replacing={str(new): str(old)}
        )

    assert report["total_moved"] == 1
    assert old.stat().st_size == 9
    trash = next((films / ".sok-trash").iterdir())
    assert (trash / "Dune (2021).mkv").stat().st_size == 1
    assert (trash / "Dune (2021).nfo").exists()
    # The new copy has no subtitles: the French ones stay.
    assert french.exists()

    rename_history.undo(journal.operation_id)

    assert new.stat().st_size == 9
    assert old.stat().st_size == 1
    assert (films / "Dune (2021).nfo").exists()


def test_without_replacing_the_file_already_there_is_left(movie_sort):
    films, old, _french, new, movie = movie_sort

    with record("movie"):
        report = VideoFileOperations().organize_movies_batch([(new, movie)], str(films))

    assert report["total_moved"] == 0
    assert report["skipped"]
    assert old.stat().st_size == 1 and new.exists()


# ----------------------------------------------------------------- the rows


def verdict(kind, reason="resolution", old=4, new=5, path="/lib/x.mkv"):
    return Verdict(
        kind, reason, Quality(new, False, 1, 5), Quality(old, False, 1, 5), path
    )


def entry(*verdicts, replace=False):
    files = [Path(f"/dl/Show.S01E{n:02d}.mkv") for n in range(1, len(verdicts) + 1)]
    return Entry(files, copies=list(verdicts), replace=replace)


def test_an_item_the_library_lacks_sorts_as_before():
    item = entry(None)

    assert copies.state(item) == ""
    assert copies.files_to_sort(item) == item.files
    assert copies.status_word(item) == ("", "")


def test_a_better_version_waits_for_replace():
    item = entry(verdict(BETTER))

    assert copies.state(item) == BETTER
    assert copies.waits(item)
    assert copies.files_to_sort(item) == []
    assert copies.row_line(item) == ("Better version · ", "1080p → 4K")
    assert copies.status_word(item) == ("to replace", "accent-text")

    item.replace = True

    assert not copies.waits(item)
    assert copies.files_to_sort(item) == item.files
    assert copies.replacing(item, item.files) == {str(item.files[0]): "/lib/x.mkv"}
    assert copies.status_word(item) == ("", "")


def test_an_unsure_copy_waits_too():
    item = entry(verdict(UNSURE, "unknown_resolution", old=0))

    assert copies.waits(item)
    assert copies.row_line(item) == ("Already in your library · quality unknown", "")
    assert copies.status_word(item) == ("to pick", "accent-text")


def test_a_copy_as_good_is_left_unless_replaced_anyway():
    item = entry(verdict(NOT_BETTER, old=5, new=4))

    assert copies.state(item) == copies.LEFT
    assert not copies.waits(item)
    assert copies.files_to_sort(item) == []
    assert copies.row_line(item) == ("Already in your library · ", "in 4K")
    assert copies.status_word(item) == ("left", "ink-faint")

    item.replace = True

    assert copies.files_to_sort(item) == item.files


def test_the_same_quality_says_so():
    item = entry(verdict(NOT_BETTER, "same", old=4, new=4))

    assert copies.row_line(item) == ("Already in your library · same quality", "")


def test_a_season_pack_is_judged_per_episode():
    better, there = verdict(BETTER), verdict(NOT_BETTER, old=5, new=4)
    item = entry(better, better, None, there)

    assert copies.row_line(item) == ("2 better · 1 new · 1 already there", "")
    assert copies.files_to_sort(item) == []

    item.replace = True

    # The better and the new episodes go; the one already there stays.
    assert copies.files_to_sort(item) == item.files[:3]
    assert list(copies.replacing(item, copies.files_to_sort(item))) == [
        str(item.files[0]),
        str(item.files[1]),
    ]


def test_a_pack_with_only_new_episodes_and_some_already_there_sorts_the_new():
    item = entry(None, verdict(NOT_BETTER, old=5, new=4))

    assert copies.state(item) == copies.PARTIAL
    assert not copies.waits(item)
    assert copies.files_to_sort(item) == item.files[:1]


@pytest.mark.parametrize(
    ("hdr_old", "hdr_new", "reason", "expected"),
    [(False, True, "image", "SDR → HDR"), (None, None, "codec", "x264 → x265")],
)
def test_the_change_names_the_criterion_that_decided(
    hdr_old, hdr_new, reason, expected
):
    item = Verdict(
        BETTER,
        reason,
        Quality(4, hdr_new, 2, 5),
        Quality(4, hdr_old, 1, 5),
        "/lib/x.mkv",
    )

    assert copies.change_text(item) == expected


def test_comparing_from_the_names(tmp_path):
    old = touch(tmp_path / "Films" / "Heat.1995.720p.BluRay.mkv")
    touch(tmp_path / "Films" / "Heat.1995.720p.BluRay.de.srt")
    new = touch(tmp_path / "dl" / "Heat.1995.1080p.BluRay.mkv")

    found = copies.compare_pairs(
        [(new, tmp_path / "Films" / "Heat (1995).mkv")], None, False
    )

    assert found[0].verdict == BETTER
    assert found[0].old_path == str(old)
    assert found[0].kept_subtitles == ["Heat.1995.720p.BluRay.de.srt"]
    assert not copies.needs_file(found)


# ----------------------------------------------------------------- Tools


def test_the_mac_app_picked_is_its_mkvmerge(tmp_path):
    app = tmp_path / "MKVToolNix-92.0.app"
    inside = touch(app / "Contents" / "MacOS" / "mkvmerge")

    assert program_in(str(app)) == str(inside)
    assert program_in(str(inside)) == str(inside)


def test_the_path_shown_is_short():
    long = "/Applications/MKVToolNix-92.0.app/Contents/MacOS/mkvmerge"

    assert shown_path(long) == "/Applications/MKVToolNix-92.0.app/…/mkvmerge"
