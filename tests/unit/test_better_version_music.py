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
"""A track the library already has: lossless over lossy, found by its name
or its number, replaced when the album is sorted."""

import wave
from pathlib import Path

import pytest

from sok.core.history import record
from sok.file_operations.music_operations import MusicFileOperations
from sok.library import copies
from sok.library.better_version import (
    BETTER,
    FORMAT,
    NOT_BETTER,
    SAME,
    find_existing,
    judge,
    quality_of_audio,
)
from sok.media.music.album import Album


def touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def real_wav(path: Path) -> Path:
    """A short WAV mutagen can read: 16 bits, 44.1 kHz, stereo."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(44100)
        out.writeframes(b"\0" * 4 * 4410)
    return path


# ----------------------------------------------------------------- judging


@pytest.mark.parametrize(
    "new, old, verdict, reason",
    [
        ("01 - Intro.flac", "01 - Intro.mp3", BETTER, FORMAT),
        ("01 - Intro.wav", "01 - Intro.m4a", BETTER, FORMAT),
        ("01 - Intro.mp3", "01 - Intro.flac", NOT_BETTER, FORMAT),
        # Within a family nothing is better: the copy is left.
        ("01 - Intro.flac", "01 - Intro.alac", NOT_BETTER, SAME),
        ("01 - Intro.mp3", "01 - Intro.ogg", NOT_BETTER, SAME),
    ],
)
def test_only_the_family_of_the_format_decides(tmp_path, new, old, verdict, reason):
    found = judge(touch(tmp_path / "dl" / new), touch(tmp_path / "lib" / old))

    assert (found.verdict, found.reason) == (verdict, reason)


def test_the_header_of_a_track_is_read_for_the_screens(tmp_path):
    quality = quality_of_audio(real_wav(tmp_path / "01 - Intro.wav"))

    assert (quality.format, quality.lossless) == ("wav", True)
    assert (quality.bits, quality.sample_rate) == (16, 44100)
    assert quality.read_from == "file"


def test_a_track_mutagen_cannot_read_keeps_its_family(tmp_path):
    quality = quality_of_audio(touch(tmp_path / "01 - Intro.mp3"))

    assert (quality.format, quality.lossless, quality.bitrate) == ("mp3", False, 0)
    assert quality.read_from == "name"


# ----------------------------------------------------------------- finding


def test_the_same_track_in_another_format_is_found(tmp_path):
    album = tmp_path / "Daft Punk" / "Discovery (2001)"
    mp3 = touch(album / "01 - One More Time.mp3")
    touch(album / "02 - Aerodynamic.mp3")

    assert find_existing(album / "01 - One More Time.flac") == mp3


def test_else_the_only_track_of_the_same_number(tmp_path):
    album = tmp_path / "Discovery (2001)"
    mp3 = touch(album / "01 One More Time (Radio Edit).mp3")
    touch(album / "02 - Aerodynamic.mp3")

    assert find_existing(album / "01 - One More Time.flac") == mp3


def test_two_tracks_of_one_number_tell_nothing(tmp_path):
    album = tmp_path / "Discovery (2001)"
    touch(album / "01 - One More Time.mp3")
    touch(album / "01 - Intro.mp3")

    assert find_existing(album / "01 - Something Else.flac") is None


def test_the_number_of_the_disc_counts(tmp_path):
    album = tmp_path / "Album"
    touch(album / "1-01 - Intro.mp3")
    second = touch(album / "2-01 - Outro.mp3")

    assert find_existing(album / "2-01 - Encore.flac") == second


def test_a_video_is_never_taken_for_a_track(tmp_path):
    album = tmp_path / "Album"
    touch(album / "01 - Intro.mkv")

    assert find_existing(album / "01 - Intro.flac") is None


# ----------------------------------------------------------------- an album


def test_an_album_is_judged_per_track(tmp_path):
    album = tmp_path / "lib" / "Daft Punk" / "Discovery (2001)"
    touch(album / "01 - One More Time.mp3")
    touch(album / "02 - Aerodynamic.flac")
    sources = [touch(tmp_path / "dl" / f"0{n}.flac") for n in (1, 2, 3)]
    targets = [
        album / "01 - One More Time.flac",
        album / "02 - Aerodynamic.flac",
        album / "03 - Digital Love.flac",
    ]

    found = copies.compare_pairs(list(zip(sources, targets)), None, False)

    assert [v and v.verdict for v in found] == [BETTER, NOT_BETTER, None]
    assert copies.state(sources, found) == BETTER
    # Replace sorts the better track and the new one, leaves the other.
    assert copies.files_to_sort(sources, found, True) == [sources[0], sources[2]]
    assert copies.files_to_sort(sources, found, False) == []


def test_the_verdict_of_a_track_is_kept_whole(tmp_path):
    old = real_wav(tmp_path / "lib" / "01 - Intro.wav")
    verdict = judge(touch(tmp_path / "dl" / "01 - Intro.mp3"), old)

    again = copies.verdict_from_dict(copies.verdict_to_dict(verdict))

    assert again == verdict
    assert again is not None and again.old.sample_rate == 44100


# ----------------------------------------------------------------- the sort


def test_a_better_track_takes_the_place_of_the_old_one(tmp_path, rename_history):
    library = tmp_path / "Musique"
    album_folder = library / "Daft Punk" / "Discovery (2001)"
    old = touch(album_folder / "01 - One More Time.mp3", "old")
    new = touch(tmp_path / "dl" / "01 - One More Time.flac", "new")
    album = Album("Discovery", "Daft Punk", 2001)
    ops = MusicFileOperations()
    folders, name = ops.batch_target(album, new, True)
    target = library.joinpath(*folders, name)

    with record("music") as journal:
        report = ops.organize_items_batch(
            [(new, album)], str(library), replacing={str(new): str(old)}
        )

    assert report["total_moved"] == 1
    assert target.read_text() == "new"
    assert not old.exists()
    trash = next((library / ".sok-trash").iterdir())
    assert (trash / "Daft Punk" / "Discovery (2001)" / old.name).read_text() == "old"

    rename_history.undo(journal.operation_id)

    assert new.read_text() == "new"
    assert old.read_text() == "old"
