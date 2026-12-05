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
"""The check of the library: what it finds, and that it changes nothing."""

import json
import os
import sys
from pathlib import Path

import pytest

from sok.core import name_patterns
from sok.library import check_library
from sok.library.inventory import take_inventory
from sok.library.report import (
    BOOKS,
    DUPLICATE,
    EMPTY_FOLDER,
    FORMATS,
    MISSING_VOLUMES,
    GAMES,
    MOVIES,
    MUSIC,
    NAME_FORMAT,
    NO_MEDIA_FOLDER,
    SUSPECT_FLAC,
    TV,
    WRONG_SEASON_FOLDER,
)


@pytest.fixture(autouse=True)
def no_user_patterns(monkeypatch):
    """The input patterns of the user's settings would change the parsing."""
    monkeypatch.setattr(name_patterns, "user_patterns", lambda kind: [])


def write(root: Path, relative: str, data: str = "x") -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)
    return path


def snapshot(root: Path):
    """Every path under root, with its size and time."""
    return {(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*")}


def findings(report, kind=None, media_type=None):
    return [
        f
        for f in report.findings
        if (kind is None or f.kind == kind)
        and (media_type is None or f.media_type == media_type)
    ]


def names(finding):
    return sorted(Path(f.path).name for f in finding.files)


def test_movie_duplicates_and_names(tmp_path):
    write(tmp_path, "Heat (1995)/Heat (1995).mkv", "a")
    write(tmp_path, "old/heat.1995.1080p.BluRay.x264.mkv", "bb")
    write(tmp_path, "Alien (1979) CD1.avi")
    write(tmp_path, "Alien (1979) CD2.avi")
    write(tmp_path, "Heat (1995)/Heat (1995)-trailer.mkv")

    report = check_library({MOVIES: [tmp_path]}, {})

    [duplicate] = findings(report, DUPLICATE)
    assert duplicate.title == "Heat (1995)"
    assert names(duplicate) == ["Heat (1995).mkv", "heat.1995.1080p.BluRay.x264.mkv"]
    assert duplicate.details["same_data"] is False
    [wrong] = findings(report, NAME_FORMAT)
    assert names(wrong) == ["heat.1995.1080p.BluRay.x264.mkv"]
    assert wrong.details["format"] == "{title} ({year})"
    # The parts of a movie are not copies; a trailer is not counted.
    assert report.counts.movies == 4


def test_hard_links_are_duplicates_that_free_no_space(tmp_path):
    first = write(tmp_path, "Heat (1995).mkv")
    (tmp_path / "copy").mkdir()
    os.link(first, tmp_path / "copy" / "Heat (1995).mkv")

    [duplicate] = findings(check_library({MOVIES: [tmp_path]}, {}), DUPLICATE)

    assert duplicate.details["same_data"] is True


def test_episodes(tmp_path):
    write(tmp_path, "Severance/Season 1/Severance S01E01 Good News About Hell.mkv")
    write(tmp_path, "Severance/Season 1/Severance S02E01 Hello.mkv")
    write(tmp_path, "Severance/Season 2/Severance.S02E01.mkv")
    write(tmp_path, "Lost (2004)/Season 01/Lost S01E01 Pilot.mkv")
    write(tmp_path, "Lost (2004)/Season 01/Lost S02E01 Man of Science.mkv")

    report = check_library({TV: [tmp_path]}, {})

    [duplicate] = findings(report, DUPLICATE)
    assert duplicate.title == "Severance S02E01"
    moves = {
        Path(f.files[0].path).name: f.target
        for f in findings(report, WRONG_SEASON_FOLDER)
    }
    # The season folder that exists, or a new one in the style of the others.
    assert moves == {
        "Severance S02E01 Hello.mkv": str(
            tmp_path / "Severance/Season 2/Severance S02E01 Hello.mkv"
        ),
        "Lost S02E01 Man of Science.mkv": str(
            tmp_path / "Lost (2004)/Season 02/Lost S02E01 Man of Science.mkv"
        ),
    }
    assert [names(f) for f in findings(report, NAME_FORMAT)] == [
        ["Severance.S02E01.mkv"]
    ]
    assert (report.counts.series, report.counts.episodes) == (2, 5)


def test_music(tmp_path):
    write(tmp_path, "Daft Punk - Discovery/01 - One More Time.mp3")
    write(tmp_path, "Daft Punk - Discovery/01 - One More Time.flac")
    write(tmp_path, "Daft Punk - Discovery/02 - Aerodynamic.mp3")
    write(tmp_path, "Pink Floyd - The Wall/CD1/01 - In the Flesh.flac")
    write(tmp_path, "Pink Floyd - The Wall/CD2/01 - Hey You.flac")
    write(tmp_path, "loose.mp3")

    report = check_library({MUSIC: [tmp_path]}, {})

    [duplicate] = findings(report, DUPLICATE)
    assert names(duplicate) == ["01 - One More Time.flac", "01 - One More Time.mp3"]
    # A "CD1" folder is not the album folder.
    assert [names(f) for f in findings(report, NAME_FORMAT)] == [["loose.mp3"]]
    assert report.counts.tracks == 6


def _verdicts(suspect):
    """A fake FLAC check: the tracks named in `suspect` (name -> Verdict
    fields) are suspect, the other lossless ones ok."""
    from trueflac import Status, Verdict

    def check(paths):
        found = {}
        for path in paths:
            if path.suffix != ".flac":
                continue
            fields = suspect.get(path.name)
            found[path] = (
                Verdict(path=str(path), status=Status.SUSPECT, **fields)
                if fields
                else Verdict(path=str(path), status=Status.OK)
            )
        return found

    return check


def test_suspect_flac_is_one_point_per_album(tmp_path):
    from trueflac import Clue

    write(tmp_path, "Massive Attack - Mezzanine/01 - Angel.flac")
    write(tmp_path, "Massive Attack - Mezzanine/04 - Inertia Creeps.flac")
    write(tmp_path, "Massive Attack - Mezzanine/07 - Black Milk.flac")
    write(tmp_path, "Pink Floyd - The Wall/CD1/01 - In the Flesh.flac")
    write(tmp_path, "Pink Floyd - The Wall/CD2/01 - Hey You.flac")
    write(tmp_path, "Air - Talkie Walkie/01 - Venus.flac")
    cut = {"clue": Clue.CUT, "cutoff_hz": 16418.7}
    grid = {"clue": Clue.GRID, "codec": "MP3", "cutoff_hz": 21900.0}
    check = _verdicts(
        {
            "04 - Inertia Creeps.flac": cut,
            "07 - Black Milk.flac": cut,
            "01 - In the Flesh.flac": grid,
            "01 - Hey You.flac": grid,
        }
    )

    report = check_library({MUSIC: [tmp_path]}, {}, flac=check)

    mezzanine, wall = sorted(findings(report, SUSPECT_FLAC), key=lambda f: f.title)
    assert mezzanine.title == "Massive Attack - Mezzanine"
    assert mezzanine.folder == str(tmp_path / "Massive Attack - Mezzanine")
    assert names(mezzanine) == ["04 - Inertia Creeps.flac", "07 - Black Milk.flac"]
    assert mezzanine.details["tracks"] == 3
    assert mezzanine.details["clue"] == "cut"
    assert mezzanine.details["cutoff_hz"] == 16419
    assert [Path(t["path"]).name for t in mezzanine.details["suspect"]] == names(
        mezzanine
    )
    # The discs of an album make one point.
    assert wall.title == "Pink Floyd - The Wall"
    assert wall.details["tracks"] == 2
    assert (wall.details["clue"], wall.details["codec"]) == ("grid", "MP3")
    # Nothing suspect, nothing said; and nothing is ready to fix.
    assert len(findings(report, SUSPECT_FLAC)) == 2


def test_a_suspect_flac_is_not_kept_by_default(tmp_path):
    from trueflac import Clue

    write(tmp_path, "Daft Punk - Discovery/01 - One More Time.mp3")
    write(tmp_path, "Daft Punk - Discovery/01 - One More Time.flac")
    write(tmp_path, "Daft Punk - Discovery/02 - Aerodynamic.mp3")
    write(tmp_path, "Daft Punk - Discovery/02 - Aerodynamic.flac")
    check = _verdicts(
        {"01 - One More Time.flac": {"clue": Clue.CUT, "cutoff_hz": 16000.0}}
    )

    report = check_library({MUSIC: [tmp_path]}, {}, flac=check)

    by_title = {f.title: f for f in findings(report, DUPLICATE)}
    one = by_title["Daft Punk - Discovery · 01 One More Time"]
    two = by_title["Daft Punk - Discovery · 02 Aerodynamic"]
    # The FLAC is the best copy, but a suspect one: the user picks.
    assert one.details["keep"] is None
    [flagged] = one.details["suspect"]
    assert flagged.endswith("01 - One More Time.flac")
    assert one.details["suspect"][flagged]["cutoff_hz"] == 16000
    assert two.details["keep"] is not None and "suspect" not in two.details


def test_without_the_fake_flac_check_nothing_is_suspect(tmp_path):
    write(tmp_path, "Air - Talkie Walkie/01 - Venus.flac")
    report = check_library({MUSIC: [tmp_path]}, {})
    assert findings(report, SUSPECT_FLAC) == []


def test_books(tmp_path):
    write(tmp_path, "Frank Herbert - Dune (1965).epub")
    write(tmp_path, "Frank Herbert - Dune (1965).pdf")
    write(tmp_path, "Herbert/Frank Herbert - Dune Messiah.epub")
    write(tmp_path, "copy/Frank Herbert - Dune Messiah.epub")
    write(tmp_path, "Asterix - Tome 01.cbz")

    report = check_library({BOOKS: [tmp_path]}, {})

    [formats] = findings(report, FORMATS)
    assert formats.details["formats"] == ["EPUB", "PDF"]
    [duplicate] = findings(report, DUPLICATE)
    assert duplicate.title == "Frank Herbert - Dune Messiah"
    # Comics have no name format yet.
    assert findings(report, NAME_FORMAT) == []
    assert (report.counts.books, report.counts.comics) == (5, 1)


def test_missing_volumes_whatever_the_spelling(tmp_path):
    write(tmp_path, "One Piece/One Piece - T01 - Romance Dawn.cbz")
    write(tmp_path, "One Piece/One Piece - Tome 02.cbz")
    write(tmp_path, "One Piece/one-piece-v05.cbz")
    write(tmp_path, "One Piece/One Piece - T1,5 - Hors-série.cbz")
    write(tmp_path, "Harry Potter/Harry Potter Book 1.epub")
    write(tmp_path, "Harry Potter/Harry Potter Book 3.epub")
    write(tmp_path, "Astérix/Tome 01.cbz")
    write(tmp_path, "Astérix/Tome 03.cbz")

    report = check_library({BOOKS: [tmp_path]}, {})

    found = {f.title: f.details["missing"] for f in findings(report, MISSING_VOLUMES)}
    # A special issue (1,5) is not a volume; a name with only the volume
    # takes the series from its folder.
    assert found == {"One Piece": [3, 4], "Harry Potter": [2], "Astérix": [2]}


def test_games(tmp_path):
    write(tmp_path, "SNES/Chrono Trigger (USA).smc")
    write(tmp_path, "SNES/Chrono Trigger (Europe).smc")
    write(tmp_path, "SNES/Chrono Trigger (USA) (Rev 1).smc")
    write(tmp_path, "SNES/backup/Chrono Trigger (USA).smc")
    write(tmp_path, "PS1/Final Fantasy VII (Europe) (Disc 1).bin")
    write(tmp_path, "PS1/Final Fantasy VII (Europe) (Disc 2).bin")

    report = check_library({GAMES: [tmp_path]}, {})

    # Another region or revision is another version; the discs are one game.
    [duplicate] = findings(report, DUPLICATE)
    assert duplicate.title == "Chrono Trigger (SNES)"
    assert len(duplicate.details["items"]) == 2
    assert report.counts.games == 5


def test_empty_folders_and_folders_without_media(tmp_path):
    write(tmp_path, "Heat (1995)/Heat (1995).mkv")
    write(tmp_path, "Gone/Sub/.DS_Store")
    (tmp_path / "Nothing").mkdir()
    write(tmp_path, "Alien (1979)/poster.jpg")
    write(tmp_path, "Alien (1979)/extra/Alien (1979).nfo")
    write(tmp_path, "Saves/game.sav")  # an unknown file: never proposed

    report = check_library({MOVIES: [tmp_path]}, {})

    empty = {f.title: names(f) for f in findings(report, EMPTY_FOLDER)}
    assert empty == {"Gone": [".DS_Store"], "Nothing": []}
    [no_media] = findings(report, NO_MEDIA_FOLDER)
    assert no_media.folder == str(tmp_path / "Alien (1979)")
    assert names(no_media) == ["Alien (1979).nfo", "poster.jpg"]


def test_the_destination_folder_itself_is_never_proposed(tmp_path):
    report = check_library({MOVIES: [tmp_path]}, {})

    assert report.findings == []
    assert report.complete


def test_a_missing_folder_is_unavailable_not_empty(tmp_path):
    report = check_library({TV: [tmp_path / "unplugged"]}, {})

    [root] = report.roots
    assert root.available is False
    assert report.findings == []
    assert report.counts.episodes == 0
    assert not report.complete


def test_one_folder_for_movies_and_series(tmp_path):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "Severance/Season 1/Severance S01E01 Good News About Hell.mkv")
    write(tmp_path, "Severance/Specials/Severance - Behind the Story.mkv")

    report = check_library({MOVIES: [tmp_path], TV: [tmp_path]}, {})

    [root] = report.roots
    assert root.media_types == [MOVIES, TV]
    assert report.counts.movies == 2
    assert report.counts.episodes == 1


def test_a_destination_inside_another_is_checked_once(tmp_path):
    write(tmp_path, "Heat (1995).mkv")
    write(
        tmp_path, "Series/Severance/Season 1/Severance S01E01 Good News About Hell.mkv"
    )

    report = check_library({MOVIES: [tmp_path], TV: [tmp_path / "Series"]}, {})

    assert (report.counts.movies, report.counts.episodes) == (1, 1)
    assert len(report.roots) == 2


def test_hidden_folders_and_links_are_left_out(tmp_path):
    write(tmp_path, ".sok-trash/2026-12-02/Heat (1995).mkv")
    write(tmp_path, "Heat (1995).mkv")
    outside = write(tmp_path.parent / "outside", "Alien (1979).mkv")
    (tmp_path / "link").symlink_to(outside.parent, target_is_directory=True)

    report = check_library({MOVIES: [tmp_path]}, {})

    assert report.counts.movies == 1
    assert report.findings == []


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs folder rights"
)
def test_an_unreadable_folder_is_reported_and_kept(tmp_path):
    locked = tmp_path / "locked"
    write(locked, "Heat (1995).mkv")
    locked.chmod(0)
    try:
        report = check_library({MOVIES: [tmp_path]}, {})
    finally:
        locked.chmod(0o755)

    assert report.roots[0].unreadable == [str(locked)]
    assert not report.complete
    assert report.findings == []  # not proposed as empty


def test_the_check_changes_nothing(tmp_path):
    write(tmp_path, "Movies/Heat (1995).mkv")
    write(tmp_path, "Movies/heat.1995.mkv")
    write(tmp_path, "Movies/Gone/.DS_Store")
    write(tmp_path, "TV/Lost/Season 1/Lost S02E01.mkv")
    before = snapshot(tmp_path)

    check_library({MOVIES: [tmp_path / "Movies"], TV: [tmp_path / "TV"]}, {})

    assert snapshot(tmp_path) == before


def test_progress_can_stop_the_check(tmp_path):
    write(tmp_path, "a/Heat (1995).mkv")

    class Stop(Exception):
        pass

    def progress(folder):
        raise Stop

    with pytest.raises(Stop):
        check_library({MOVIES: [tmp_path]}, {}, progress)


def test_the_report_is_json_with_stable_ids(tmp_path):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "old/Heat (1995).mkv")

    first = check_library({MOVIES: [tmp_path]}, {}).to_dict()
    second = check_library({MOVIES: [tmp_path]}, {}).to_dict()

    json.dumps(first)
    assert first["findings"][0]["id"] == second["findings"][0]["id"]
    assert first["counts"]["movies"] == 2


def test_inventory_sorts_videos_of_a_shared_folder(tmp_path):
    write(tmp_path, "Heat (1995).mkv")
    write(tmp_path, "Lost/Season 1/Pilot.mkv")
    write(tmp_path, "Lost S01E02.mkv")

    inventory = take_inventory(tmp_path, [MOVIES, TV])

    kinds = {f.path.name: f.media_type for f in inventory.files}
    assert kinds == {"Heat (1995).mkv": MOVIES, "Pilot.mkv": TV, "Lost S01E02.mkv": TV}
