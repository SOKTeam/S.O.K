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
"""A new copy of a movie or episode against the one the library has."""

import json
import os
import stat
import sys
from datetime import date
from pathlib import Path

import pytest

from sok.core.history import HistoryStore, record
from sok.file_operations import remux
from sok.file_operations.track_languages import Track
from sok.library import better_version as bv
from sok.library.better_version import (
    BETTER,
    FROM_FILE,
    FROM_HISTORY,
    FROM_NAME,
    NOT_BETTER,
    UNSURE,
    Quality,
    compare,
    find_existing,
    judge,
    quality_of_name,
    read_quality,
    retire,
    subtitle_languages,
)

DAY = date(2026, 12, 4)


@pytest.fixture(autouse=True)
def no_mkvmerge(monkeypatch):
    """No MKVToolNix unless a test gives one."""
    monkeypatch.setattr(bv, "mkvmerge_path", lambda: None)


def touch(path: Path, size: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


# ----------------------------------------------------------------- names


def test_a_release_name_tells_everything():
    found = quality_of_name("Dune.2021.2160p.WEB-DL.DV.HDR.x265-FLUX.mkv")

    assert found == Quality(5, True, 2, 4, FROM_NAME)


def test_a_name_with_a_resolution_and_no_hdr_is_sdr():
    assert quality_of_name("Dune.2021.1080p.BluRay.x264.mkv").hdr is False


def test_a_name_without_resolution_leaves_the_image_unknown():
    found = quality_of_name("Dune.2021.BluRay.mkv")

    assert (found.resolution, found.hdr, found.source) == (0, None, 5)


def test_a_name_s_o_k_made_says_nothing():
    assert quality_of_name("Dune (2021).mkv") is None


# ----------------------------------------------------------------- compare


def q(resolution=4, hdr=False, codec=1, source=5):
    return Quality(resolution, hdr, codec, source)


@pytest.mark.parametrize(
    ("new", "old", "expected"),
    [
        # The resolution decides first, whatever the source.
        (q(5, True, 2, 4), q(4, False, 1, 5), (BETTER, "resolution")),
        (q(3), q(4), (NOT_BETTER, "resolution")),
        (q(hdr=True), q(), (BETTER, "image")),
        (q(codec=2), q(codec=1), (BETTER, "codec")),
        (q(source=6), q(source=5), (BETTER, "source")),
        (q(source=4), q(source=5), (NOT_BETTER, "source")),
        (q(), q(), (NOT_BETTER, "same")),
        # The resolution must be known on both sides.
        (q(5), q(0, None, 0, 0), (UNSURE, "unknown_resolution")),
        (q(0, None, 2, 6), q(), (UNSURE, "unknown_resolution")),
        # A criterion unknown on one side is left out…
        (q(hdr=None, source=0), q(hdr=None, codec=2), (NOT_BETTER, "codec")),
        # …but a tie with such a gap is unsure.
        (q(4, None, 1, 0), q(4, False, 1, 5), (UNSURE, "missing_info")),
    ],
)
def test_compare(new, old, expected):
    assert compare(new, old) == expected


# ----------------------------------------------------------------- reading


def history_with(tmp_path, moves):
    store = HistoryStore(tmp_path / "history.json")
    for source, target in moves:
        with record("movie", store) as journal:
            journal.moved(source, target, None)
    return store


def test_the_quality_of_a_renamed_file_comes_from_the_history(tmp_path):
    old = touch(tmp_path / "Films" / "Dune (2021)" / "Dune (2021).mkv")
    store = history_with(
        tmp_path, [("/dl/Dune.2021.1080p.BluRay.x264-GRP.mkv", str(old))]
    )

    found = read_quality(old, store)

    assert found == Quality(4, False, 1, 5, FROM_HISTORY)


def test_the_history_is_followed_back_through_several_renames(tmp_path):
    old = touch(tmp_path / "Films" / "Dune (2021).mkv")
    store = history_with(
        tmp_path,
        [
            ("/dl/Dune.2021.720p.WEB.mkv", "/lib/Dune 2021.mkv"),
            ("/lib/Dune 2021.mkv", str(old)),
        ],
    )

    assert read_quality(old, store).resolution == 3


def test_an_undone_rename_tells_nothing(tmp_path):
    old = touch(tmp_path / "Dune (2021).mkv")
    store = history_with(tmp_path, [("/dl/Dune.2021.1080p.mkv", str(old))])
    store.operations()[0].moves[0].undone = True

    assert read_quality(old, store) == Quality()


def fake_mkvmerge(tmp_path, dimensions="1920x800", codec="AVC/H.264/MPEG-4p10"):
    """A program that answers like mkvmerge --identify."""
    answer = {
        "tracks": [
            {"type": "audio", "codec": "AAC", "properties": {}},
            {
                "type": "video",
                "codec": codec,
                "properties": {"pixel_dimensions": dimensions},
            },
        ]
    }
    script = tmp_path / "mkvmerge"
    script.write_text(
        f"#!{sys.executable}\nprint({json.dumps(json.dumps(answer))})\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.mark.skipif(os.name == "nt", reason="a script as a program")
def test_the_file_itself_is_read_last(tmp_path, monkeypatch):
    program = fake_mkvmerge(tmp_path, "3840x1600", "HEVC/H.265/MPEG-H")
    monkeypatch.setattr(bv, "mkvmerge_path", lambda: program)
    old = touch(tmp_path / "BR2049.mkv")

    found = read_quality(old, None)

    assert found == Quality(5, None, 2, 0, FROM_FILE)


@pytest.mark.skipif(os.name == "nt", reason="a script as a program")
def test_a_cropped_1080p_is_1080p(tmp_path, monkeypatch):
    program = fake_mkvmerge(tmp_path, "1920x800")
    monkeypatch.setattr(bv, "mkvmerge_path", lambda: program)

    assert read_quality(touch(tmp_path / "x.mkv")).resolution == 4


def test_without_mkvtoolnix_an_unknown_old_copy_is_unsure(tmp_path):
    new = touch(tmp_path / "dl" / "Blade.Runner.2049.2017.2160p.BluRay.mkv", 5)
    old = touch(tmp_path / "Films" / "BR2049.mkv", 3)

    verdict = judge(new, old)

    assert (verdict.verdict, verdict.reason) == (UNSURE, "unknown_resolution")
    assert (verdict.new_size, verdict.old_size) == (5, 3)
    assert verdict.old_path == str(old)


# ----------------------------------------------------------------- finding


def test_the_file_at_the_target_is_the_existing_copy(tmp_path):
    target = touch(tmp_path / "Dune (2021)" / "Dune (2021).mkv")

    assert find_existing(target) == target


def test_the_same_movie_in_its_folder_is_the_existing_copy(tmp_path):
    folder = tmp_path / "Dune (2021)"
    old = touch(folder / "Dune.2021.1080p.BluRay.x264.mkv")
    touch(folder / "Dune (2021).fr.srt")

    assert find_existing(folder / "Dune (2021).mkv") == old


@pytest.mark.parametrize(
    "name",
    [
        "Dune (1984).mkv",  # another movie of the same title
        "Dune (2021) - Part 2.mkv",  # another part
        "Dune Part Two (2024).mkv",
    ],
)
def test_another_movie_of_the_folder_is_not_a_copy(tmp_path, name):
    touch(tmp_path / "Films" / name)

    assert find_existing(tmp_path / "Films" / "Dune (2021).mkv") is None


def test_the_same_episode_in_its_season_folder_is_the_existing_copy(tmp_path):
    season = tmp_path / "Severance (2022)" / "Season 01"
    touch(season / "Severance S01E01 Good News About Hell.mkv")
    old = touch(season / "severance.s01e02.1080p.web.mkv")

    target = season / "Severance S01E02 Half Loop.mkv"

    assert find_existing(target) == old
    assert find_existing(season / "Severance S01E04 The You You Are.mkv") is None


def test_a_hard_link_of_the_source_is_not_a_copy(tmp_path):
    source = touch(tmp_path / "dl" / "Dune.2021.2160p.mkv")
    target = tmp_path / "Films" / "Dune (2021).mkv"
    target.parent.mkdir()
    os.link(source, target)

    assert find_existing(target, source) is None


def test_a_missing_folder_has_no_copy(tmp_path):
    assert find_existing(tmp_path / "Films" / "Dune (2021).mkv") is None


# ----------------------------------------------------------------- replacing


def test_the_old_copy_goes_to_the_trash_and_comes_back(tmp_path):
    films = tmp_path / "Films"
    old = touch(films / "Dune (2021)" / "Dune (2021).mkv")
    nfo = touch(films / "Dune (2021)" / "Dune (2021).nfo")
    english = touch(films / "Dune (2021)" / "Dune (2021).en.srt")
    french = touch(films / "Dune (2021)" / "Dune (2021).fr.srt")
    new = touch(tmp_path / "dl" / "Dune.2021.2160p.mkv", 9)
    store = HistoryStore(tmp_path / "history.json")

    with record("movie", store) as journal:
        # The new copy brings English subtitles, not French ones.
        kept = retire(old, old, [films], journal, {"en"}, DAY)
        os.rename(new, old)
        journal.moved(str(new), str(old), None)

    trash = films / ".sok-trash" / "2026-12-04" / "Dune (2021)"
    assert old.stat().st_size == 9
    assert (trash / "Dune (2021).mkv").exists()
    assert (trash / "Dune (2021).nfo").exists() and not nfo.exists()
    assert (trash / "Dune (2021).en.srt").exists() and not english.exists()
    # Same name: the French subtitles stay where they are.
    assert kept == [french] and french.exists()

    store.undo(journal.operation_id)

    assert new.stat().st_size == 9
    assert old.stat().st_size == 1
    assert nfo.exists() and english.exists() and french.exists()


def test_kept_subtitles_follow_the_new_name(tmp_path):
    films = tmp_path / "Films"
    old = touch(films / "Dune (2021)" / "Dune.2021.1080p.BluRay.mkv")
    touch(films / "Dune (2021)" / "Dune.2021.1080p.BluRay.fr.srt")
    new_target = films / "Dune (2021)" / "Dune (2021).mkv"

    with record("movie", HistoryStore(tmp_path / "h.json")) as journal:
        kept = retire(old, new_target, [films], journal, set(), DAY)

    assert kept == [films / "Dune (2021)" / "Dune (2021).fr.srt"]
    assert kept[0].exists()
    # The kept subtitle follows the new copy in the History.
    assert journal.moves[-1].follows == str(new_target)


def test_a_second_replacement_the_same_day_takes_a_free_name(tmp_path):
    films = tmp_path / "Films"
    touch(films / ".sok-trash" / "2026-12-04" / "Dune (2021).mkv")
    old = touch(films / "Dune (2021).mkv")

    with record("movie", HistoryStore(tmp_path / "h.json")) as journal:
        retire(old, old, [films], journal, (), DAY)

    assert (films / ".sok-trash" / "2026-12-04" / "Dune (2021) (2).mkv").exists()


def test_the_languages_of_a_new_copy():
    tracks = [
        Track(id=2, number=3, kind="subtitles", language="fre"),
        Track(id=3, number=4, kind="subtitles", language="pt-BR"),
        Track(id=1, number=2, kind="audio", language="ger"),
    ]

    found = subtitle_languages([Path("Dune.en.srt"), Path("Dune.srt")], tracks)

    assert found == {"en", "", "fr", "pt-BR"}


# ----------------------------------------------------------------- MKVToolNix


class Config:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)


def use_settings(monkeypatch, **values):
    from sok.config import config_manager

    monkeypatch.delenv("SOK_MKVMERGE", raising=False)
    monkeypatch.setattr(config_manager, "get_config_manager", lambda: Config(**values))


def test_mkvtoolnix_turned_off_is_never_used(monkeypatch, tmp_path):
    use_settings(monkeypatch, use_mkvtoolnix=False)
    monkeypatch.setattr(remux, "find_mkvmerge", lambda: "/usr/bin/mkvmerge")

    assert remux.mkvmerge_path() is None


def test_the_program_the_user_chose_wins(monkeypatch, tmp_path):
    chosen = touch(tmp_path / "tools" / "mkvmerge")
    use_settings(monkeypatch, mkvtoolnix_path=str(chosen))
    monkeypatch.setattr(remux, "find_mkvmerge", lambda: "/usr/bin/mkvmerge")

    assert remux.mkvmerge_path() == str(chosen)


def test_a_chosen_program_that_is_gone_is_not_replaced(monkeypatch, tmp_path):
    use_settings(monkeypatch, mkvtoolnix_path=str(tmp_path / "gone"))
    monkeypatch.setattr(remux, "find_mkvmerge", lambda: "/usr/bin/mkvmerge")

    assert remux.mkvmerge_path() is None


def test_without_a_choice_s_o_k_looks_for_it(monkeypatch):
    use_settings(monkeypatch)
    monkeypatch.setattr(remux, "find_mkvmerge", lambda: "/found/mkvmerge")

    assert remux.mkvmerge_path() == "/found/mkvmerge"


def test_the_environment_variable_wins_over_the_settings(monkeypatch, tmp_path):
    program = touch(tmp_path / "mkvmerge")
    use_settings(monkeypatch, use_mkvtoolnix=False)
    monkeypatch.setenv("SOK_MKVMERGE", str(program))

    assert remux.mkvmerge_path() == str(program)


def test_the_newest_app_is_found_first_on_macos(monkeypatch, tmp_path):
    apps = []
    for version in ("9.0", "92.0", "88.0"):
        apps.append(
            touch(tmp_path / f"MKVToolNix-{version}.app/Contents/MacOS/mkvmerge")
        )
    monkeypatch.setattr(remux.shutil, "which", lambda name: None)
    monkeypatch.setattr(remux.sys, "platform", "darwin")
    monkeypatch.setattr(
        remux.glob,
        "glob",
        lambda pattern: [str(p) for p in apps] if "~" not in pattern else [],
    )
    monkeypatch.setattr(remux.os.path, "expanduser", lambda p: "~" + p)

    assert remux.find_mkvmerge() == str(apps[1])


@pytest.mark.skipif(os.name == "nt", reason="a script as a program")
def test_the_version_of_mkvmerge(tmp_path):
    script = tmp_path / "mkvmerge"
    script.write_text(
        f"#!{sys.executable}\nprint('mkvmerge v92.0 (\\'Everglow\\') 64-bit')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)

    assert remux.mkvmerge_version(str(script)) == "92.0"
    assert remux.mkvmerge_version(str(tmp_path / "gone")) is None
