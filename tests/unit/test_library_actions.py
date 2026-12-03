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
"""What "Fix" does with the findings of a check, the trash, and the choices."""

import os
from datetime import date
from pathlib import Path

import pytest

from sok.core import name_patterns
from sok.core.history import HistoryStore
from sok.library import check_library
from sok.library.actions import (
    LEFT_CHANGED,
    LEFT_NO_CHOICE,
    LEFT_NOT_EMPTY,
    LEFT_NOT_FIXABLE,
    LEFT_OCCUPIED,
    fix_findings,
    is_ready,
    purge_trash,
    remember_choice,
)
from sok.library.choices import LibraryChoices
from sok.library.quality import best_copy
from sok.library.report import (
    DUPLICATE,
    EMPTY_FOLDER,
    MISSING_VOLUMES,
    MOVIES,
    MUSIC,
    NAME_FORMAT,
    NO_MEDIA_FOLDER,
    TV,
    UNIDENTIFIED,
    WRONG_SEASON_FOLDER,
    Finding,
)

DAY = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def no_user_patterns(monkeypatch):
    monkeypatch.setattr(name_patterns, "user_patterns", lambda kind: [])


@pytest.fixture
def store(tmp_path_factory):
    return HistoryStore(tmp_path_factory.mktemp("history") / "history.json")


def write(root: Path, relative: str, data: str = "x") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)
    return path


def tree(root: Path):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*"))


def check(root: Path, media_type=MOVIES):
    return check_library({media_type: [root]}, {})


def one(report, kind):
    (finding,) = [f for f in report.findings if f.kind == kind]
    return finding


def fix(report, root, store, kinds=None, **kwargs):
    findings = [f for f in report.findings if kinds is None or f.kind in kinds]
    return fix_findings(findings, [root], store=store, today=DAY, **kwargs)


def test_a_name_is_fixed_with_its_subtitles_and_undone(tmp_path, store):
    root = tmp_path / "Movies"
    write(root, "dune.2021.multi.1080p.web.mkv")
    write(root, "dune.2021.multi.1080p.web.fr.srt")
    report = check(root)
    finding = one(report, NAME_FORMAT)
    assert Path(finding.target).name == "Dune (2021).mkv"
    assert is_ready(finding)

    result = fix(report, root, store)
    assert result.fixed == [finding.id]
    assert tree(root) == ["Dune (2021).fr.srt", "Dune (2021).mkv"]

    store.undo(result.operation_id)
    assert tree(root) == [
        "dune.2021.multi.1080p.web.fr.srt",
        "dune.2021.multi.1080p.web.mkv",
    ]


@pytest.mark.parametrize(
    "relative, name",
    [
        (
            "Severance (2022)/Season 1/Severance.S01E02.Half.Loop.1080p.WEB-DL.mkv",
            "Severance S01E02 Half Loop.mkv",
        ),
        ("Lost/Season 1/lost.s01e03.720p.hdtv.x264-grp.mkv", "Lost S01E03.mkv"),
    ],
)
def test_proposed_episode_names(tmp_path, relative, name):
    write(tmp_path, relative)
    finding = one(check(tmp_path, TV), NAME_FORMAT)
    assert Path(finding.target).name == name


def test_proposed_track_and_book_names(tmp_path):
    write(tmp_path, "Music/Daft Punk - Discovery/01_one_more_time.mp3")
    write(tmp_path, "Books/frank_herbert-children_of_dune.epub")
    report = check_library(
        {MUSIC: [tmp_path / "Music"], "books": [tmp_path / "Books"]}, {}
    )
    targets = {f.title: f.target and Path(f.target).name for f in report.findings}
    assert targets == {
        "01_one_more_time.mp3": "01 - One More Time.mp3",
        # Which part is the author is not sure: no name proposed.
        "frank_herbert-children_of_dune.epub": None,
    }


def test_no_name_is_proposed_over_another_file(tmp_path):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "heat.1995.1080p.BluRay.x264.mkv")
    report = check(tmp_path)
    finding = one(report, NAME_FORMAT)
    assert finding.target is None and not is_ready(finding)


def test_best_copy():
    assert (
        best_copy([["Heat.1995.1080p.BluRay.x264.mkv"], ["Heat.1995.2160p.HEVC.mkv"]])
        == 1
    )
    assert best_copy([["a.1080p.HDR.mkv"], ["a.1080p.mkv"]]) == 0
    assert best_copy([["a.1080p.mkv"], ["b.1080p.mkv"]]) is None  # a tie
    assert (
        best_copy([["Heat (1995).mkv"], ["Heat.1995.720p.mkv"]]) is None
    )  # says nothing
    assert best_copy([["01 - Song.mp3"], ["01 - Song.flac"]]) == 1


def test_a_duplicate_keeps_the_best_copy_and_trashes_the_other(tmp_path, store):
    root = tmp_path / "Movies"
    write(root, "Heat.1995.2160p.UHD.BluRay.REMUX.HDR.HEVC.mkv", "big")
    write(root, "Old/heat.1995.1080p.BluRay.x264.mkv")
    write(root, "Old/heat.1995.1080p.BluRay.x264.srt")
    report = check(root)
    finding = one(report, DUPLICATE)
    assert finding.details["keep"] == 0 or finding.details["items"][
        finding.details["keep"]
    ][0].endswith("HEVC.mkv")

    result = fix(report, root, store, kinds=[DUPLICATE])
    assert result.fixed == [finding.id]
    assert tree(root) == [
        ".sok-trash",
        ".sok-trash/2026-12-02",
        ".sok-trash/2026-12-02/Old",
        ".sok-trash/2026-12-02/Old/heat.1995.1080p.BluRay.x264.mkv",
        ".sok-trash/2026-12-02/Old/heat.1995.1080p.BluRay.x264.srt",
        "Heat.1995.2160p.UHD.BluRay.REMUX.HDR.HEVC.mkv",
        "Old",
    ]
    # The trash is not part of the library.
    assert not [f for f in check(root).findings if f.kind == DUPLICATE]

    store.undo(result.operation_id)
    assert "Old/heat.1995.1080p.BluRay.x264.mkv" in tree(root)
    assert ".sok-trash/2026-12-02" not in tree(root)


def test_a_duplicate_with_no_copy_chosen_waits_for_the_user(tmp_path, store):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "Old/Heat (1995).mkv")
    report = check(tmp_path)
    finding = one(report, DUPLICATE)
    assert not is_ready(finding)
    result = fix(report, tmp_path, store, kinds=[DUPLICATE])
    assert result.left == {finding.id: LEFT_NO_CHOICE}

    keep = finding.details["items"].index([str(tmp_path / "Heat (1995).mkv")])
    result = fix(report, tmp_path, store, kinds=[DUPLICATE], keep={finding.id: keep})
    assert result.fixed == [finding.id]
    assert (tmp_path / "Heat (1995).mkv").exists()
    assert (tmp_path / ".sok-trash/2026-12-02/Old/Heat (1995).mkv").exists()


def test_the_subtitles_of_the_kept_copy_stay(tmp_path, store):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "Heat (1995).avi")
    write(tmp_path, "Heat (1995).srt")
    report = check(tmp_path)
    finding = one(report, DUPLICATE)
    keep = finding.details["items"].index([str(tmp_path / "Heat (1995).mkv")])
    fix(report, tmp_path, store, kinds=[DUPLICATE], keep={finding.id: keep})
    assert (tmp_path / "Heat (1995).srt").exists()


def test_a_linked_duplicate_is_moved_not_deleted(tmp_path, store):
    downloads = tmp_path / "downloads"
    library = tmp_path / "library"
    source = write(downloads, "Heat.1995.720p.mkv")
    library.mkdir()
    os.link(source, library / "Heat.1995.720p.mkv")
    write(library, "Heat.1995.2160p.mkv")
    report = check(library)
    assert one(report, DUPLICATE).details["keep"] is not None
    fix(report, library, store, kinds=[DUPLICATE])
    trashed = library / ".sok-trash/2026-12-02/Heat.1995.720p.mkv"
    assert os.path.samefile(trashed, source)  # the torrent keeps its file


def test_a_file_changed_since_the_check_is_left(tmp_path, store):
    path = write(tmp_path, "dune.2021.1080p.web.mkv")
    report = check(tmp_path)
    path.write_text("changed since")
    result = fix(report, tmp_path, store)
    assert list(result.left.values()) == [LEFT_CHANGED]
    assert result.operation_id is None
    assert store.operations() == []


def test_nothing_is_overwritten(tmp_path, store):
    write(tmp_path, "dune.2021.1080p.web.mkv")
    report = check(tmp_path)
    write(tmp_path, "Dune (2021).mkv", "another")
    result = fix(report, tmp_path, store)
    assert list(result.left.values()) == [LEFT_OCCUPIED]
    assert (tmp_path / "Dune (2021).mkv").read_text() == "another"


def test_an_episode_goes_to_its_season_folder(tmp_path, store):
    write(tmp_path, "Lost/Season 01/Lost S01E01.mkv")
    write(tmp_path, "Lost/Season 01/Lost S02E01.mkv")
    report = check(tmp_path, TV)
    result = fix(report, tmp_path, store, kinds=[WRONG_SEASON_FOLDER])
    assert result.fixed
    assert (tmp_path / "Lost/Season 02/Lost S02E01.mkv").exists()
    store.undo(result.operation_id)
    assert (tmp_path / "Lost/Season 01/Lost S02E01.mkv").exists()
    assert not (tmp_path / "Lost/Season 02").exists()


def test_an_empty_folder_is_removed_and_made_again(tmp_path, store):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "Children of Dune/Extras/.DS_Store")
    report = check(tmp_path)
    finding = one(report, EMPTY_FOLDER)
    result = fix(report, tmp_path, store, kinds=[EMPTY_FOLDER])
    assert result.fixed == [finding.id]
    assert tree(tmp_path) == ["Heat (1995).mkv"]
    store.undo(result.operation_id)
    assert (tmp_path / "Children of Dune/Extras").is_dir()
    assert store.get(result.operation_id).undone


def test_a_folder_filled_since_the_check_is_left(tmp_path, store):
    write(tmp_path, "Heat (1995).mkv")
    (tmp_path / "Empty").mkdir()
    report = check(tmp_path)
    write(tmp_path, "Empty/new.txt")
    result = fix(report, tmp_path, store, kinds=[EMPTY_FOLDER])
    assert list(result.left.values()) == [LEFT_NOT_EMPTY]
    assert (tmp_path / "Empty/new.txt").exists()


def test_a_folder_without_media_goes_to_the_trash_whole(tmp_path, store):
    write(tmp_path, "Lost/Season 1/Lost S01E01.mkv")
    write(tmp_path, "Lost/Season 2/poster.jpg")
    write(tmp_path, "Lost/Season 2/season.nfo")
    report = check(tmp_path, TV)
    result = fix(report, tmp_path, store, kinds=[NO_MEDIA_FOLDER])
    assert result.fixed
    assert (tmp_path / ".sok-trash/2026-12-02/Lost/Season 2/poster.jpg").exists()
    assert not (tmp_path / "Lost/Season 2").exists()
    store.undo(result.operation_id)
    assert (tmp_path / "Lost/Season 2/season.nfo").exists()


def test_what_is_only_shown_is_not_fixed(tmp_path, store):
    finding = Finding(kind=MISSING_VOLUMES, media_type="books", title="Astérix")
    result = fix_findings([finding], [tmp_path], store=store)
    assert result.left == {finding.id: LEFT_NOT_FIXABLE}


def test_the_trash_is_emptied_after_its_delay(tmp_path, store):
    write(tmp_path, "Heat.1995.2160p.mkv")
    write(tmp_path, "Heat.1995.720p.mkv", "12345")
    report = check(tmp_path)
    result = fix_findings(
        report.findings, [tmp_path], store=store, today=date(2026, 10, 1)
    )
    write(tmp_path, ".sok-trash/2026-11-30/kept.mkv")

    purged = purge_trash([tmp_path], days=30, store=store, today=DAY)
    assert purged.files == 1 and purged.size == 5
    assert tree(tmp_path / ".sok-trash") == ["2026-11-30", "2026-11-30/kept.mkv"]
    move = store.get(result.operation_id).moves[0]
    assert move.purged == "2026-12-02"
    assert store.undo(result.operation_id).skipped  # it cannot come back

    purge_trash([tmp_path], days=0, store=store, today=DAY + (date(2026, 12, 3) - DAY))
    assert not (tmp_path / ".sok-trash").exists()


def test_a_choice_is_remembered_at_once(tmp_path):
    path = tmp_path / "choices.json"
    series = Finding(
        kind=UNIDENTIFIED,
        media_type=TV,
        title="The Office",
        details={"candidates": [{"id": "2316"}]},
    )
    album = Finding(
        kind=UNIDENTIFIED,
        media_type=MUSIC,
        title="Daft Punk - Homework",
        details={"artist": "Daft Punk", "album": "Homework", "candidates": []},
    )
    remember_choice(series, {"id": 2316}, LibraryChoices(path))
    remember_choice(album, None, LibraryChoices(path))
    choices = LibraryChoices(path)
    assert choices.series("The Office") == {"id": "2316"}
    assert choices.album("Daft Punk", "Homework") == {
        "source": None,
        "id": None,
        "poster": None,
    }
    with pytest.raises(ValueError):
        remember_choice(
            Finding(kind=DUPLICATE, media_type=TV, title="x"), None, choices
        )
