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
"""The fake FLAC check: trueflac verdicts, their cache and the stop."""

import json
import os

import numpy as np
import pytest
import soundfile as sf

from sok.library import flac_check
from sok.library.flac_check import (
    CHECKS_FILE,
    FlacChecks,
    check_files,
    is_checked,
)

RATE = 44100


def _noise(cutoff_hz=None, seconds=4.0):
    """Music-like noise, its highs cut above cutoff_hz like an encoder does."""
    count = int(RATE * seconds)
    spec = np.fft.rfft(np.random.default_rng(1).standard_normal(count))
    freqs = np.fft.rfftfreq(count, 1 / RATE)
    spec /= 1 + freqs / 2000
    if cutoff_hz:
        spec[freqs > cutoff_hz] = 0
    out = np.fft.irfft(spec)
    return 0.3 * out / np.abs(out).max()


@pytest.fixture(scope="module")
def tracks(tmp_path_factory):
    folder = tmp_path_factory.mktemp("tracks")
    genuine = folder / "01 - Genuine.flac"
    cut = folder / "02 - From MP3.flac"
    sf.write(genuine, _noise(), RATE, subtype="PCM_16")
    sf.write(cut, _noise(16000), RATE, subtype="PCM_16")
    return genuine, cut


def test_only_lossless_files_are_checked(tmp_path):
    assert is_checked(tmp_path / "a.flac")
    assert is_checked(tmp_path / "a.FLAC")
    assert is_checked(tmp_path / "a.wav")
    assert is_checked(tmp_path / "a.aiff")
    assert not is_checked(tmp_path / "a.mp3")
    assert not is_checked(tmp_path / "a.m4a")


def test_genuine_is_ok_and_cut_is_suspect(tracks, tmp_path):
    genuine, cut = tracks
    verdicts = check_files([genuine, cut], FlacChecks(None))
    assert verdicts[genuine].status == "ok"
    assert verdicts[cut].status == "suspect"
    assert verdicts[cut].clue == "cut"
    assert 15500 < verdicts[cut].cutoff_hz < 16500


def test_other_formats_are_skipped(tracks, tmp_path):
    song = tmp_path / "song.mp3"
    song.write_bytes(b"not read")
    verdicts = check_files([song, tracks[0]], FlacChecks(None))
    assert list(verdicts) == [tracks[0]]


def test_unreadable_file_gives_a_verdict(tmp_path):
    broken = tmp_path / "broken.flac"
    broken.write_bytes(b"fLaC but not really")
    verdict = check_files([broken], FlacChecks(None))[broken]
    assert verdict.status == "unreadable"


def test_known_files_are_not_read_again(tracks, tmp_path, monkeypatch):
    genuine, cut = tracks
    cache = tmp_path / CHECKS_FILE
    checks = FlacChecks(cache)
    first = check_files([genuine, cut], checks)
    checks.save()

    calls = []
    real = flac_check.trueflac.analyze
    monkeypatch.setattr(
        flac_check.trueflac,
        "analyze",
        lambda path, cancel=None: calls.append(path) or real(path, cancel),
    )
    again = check_files([genuine, cut], FlacChecks(cache))
    assert calls == []
    assert again[cut].status == "suspect"
    assert again[cut].cutoff_hz == first[cut].cutoff_hz
    assert again[cut].clue == "cut"


def test_a_changed_file_is_read_again(tracks, tmp_path):
    genuine, _ = tracks
    copy = tmp_path / "copy.flac"
    copy.write_bytes(genuine.read_bytes())
    checks = FlacChecks(None)
    check_files([copy], checks)
    assert checks.get(copy) is not None
    stat = copy.stat()
    os.utime(copy, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert checks.get(copy) is None


def test_another_detector_version_reads_again(tracks, tmp_path, monkeypatch):
    cache = tmp_path / CHECKS_FILE
    checks = FlacChecks(cache)
    check_files([tracks[0]], checks)
    checks.save()
    assert FlacChecks(cache).get(tracks[0]) is not None
    monkeypatch.setattr(flac_check.trueflac, "__version__", "9.9.0")
    assert FlacChecks(cache).get(tracks[0]) is None


def test_save_drops_missing_files_and_unreadable(tracks, tmp_path):
    gone = tmp_path / "gone.flac"
    gone.write_bytes(tracks[0].read_bytes())
    broken = tmp_path / "broken.flac"
    broken.write_bytes(b"nope")
    cache = tmp_path / CHECKS_FILE
    checks = FlacChecks(cache)
    check_files([gone, broken, tracks[0]], checks)
    gone.unlink()
    checks.save()
    files = json.loads(cache.read_text())["files"]
    assert list(files) == [str(tracks[0])]


def test_a_broken_cache_starts_empty(tmp_path):
    cache = tmp_path / CHECKS_FILE
    cache.write_text("{not json")
    assert FlacChecks(cache).get(tmp_path / "a.flac") is None


def test_stop_returns_what_was_found(tracks, tmp_path):
    copies = []
    for index in range(6):
        path = tmp_path / f"{index}.flac"
        path.write_bytes(tracks[0].read_bytes())
        copies.append(path)
    seen = []
    verdicts = check_files(
        copies,
        FlacChecks(None),
        cancel=lambda: any(done >= 1 for done, _ in seen),
        progress=lambda done, total: seen.append((done, total)),
        workers=1,
    )
    assert 1 <= len(verdicts) < len(copies)
    assert all(total == len(copies) for _, total in seen)


def test_progress_counts_known_files_first(tracks, tmp_path):
    checks = FlacChecks(None)
    check_files([tracks[0]], checks)
    seen = []
    check_files(
        list(tracks), checks, progress=lambda done, total: seen.append((done, total))
    )
    assert seen[0] == (1, 2)
    assert seen[-1] == (2, 2)


class _Stop(Exception):
    pass


def test_a_progress_that_raises_stops_and_keeps_the_verdicts(tracks, tmp_path):
    copies = []
    for index in range(6):
        path = tmp_path / f"{index}.flac"
        path.write_bytes(tracks[0].read_bytes())
        copies.append(path)
    checks = FlacChecks(None)

    def progress(done, total):
        if done >= 1:
            raise _Stop()

    with pytest.raises(_Stop):
        check_files(copies, checks, progress=progress, workers=2)
    kept = [path for path in copies if checks.get(path) is not None]
    assert 1 <= len(kept) < len(copies)


# ------------------------------------------------- new tracks (copies.py)


def _better(path):
    from sok.library.better_version import BETTER, FORMAT, Quality, Verdict

    return Verdict(
        BETTER,
        FORMAT,
        Quality(format="flac", lossless=True),
        Quality(format="mp3", lossless=False),
        str(path.with_suffix(".mp3")),
    )


def test_a_track_not_read_yet_waits(tracks):
    from sok.library.copies import flac_rule

    verdict = _better(tracks[0])
    flac_rule(verdict, tracks[0], FlacChecks(None))
    assert (verdict.verdict, verdict.reason) == ("unsure", "checking")
    assert verdict.flac is None


def test_a_genuine_track_stays_better_and_a_suspect_one_waits(tracks):
    from sok.library.copies import flac_rule

    genuine, cut = tracks
    checks = FlacChecks(None)
    check_files([genuine, cut], checks)
    good, bad = _better(genuine), _better(cut)
    flac_rule(good, genuine, checks)
    flac_rule(bad, cut, checks)
    assert (good.verdict, good.flac) == ("better", {"status": "ok"})
    assert (bad.verdict, bad.reason) == ("unsure", "suspect")
    assert bad.flac["status"] == "suspect" and bad.flac["clue"] == "cut"


def test_an_unreadable_track_is_kept_in_memory_only(tmp_path):
    broken = tmp_path / "broken.flac"
    broken.write_bytes(b"nope")
    cache = tmp_path / CHECKS_FILE
    checks = FlacChecks(cache)
    check_files([broken], checks)
    assert checks.get(broken).status == "unreadable"
    checks.save()
    assert FlacChecks(cache).get(broken) is None


def test_the_summary_of_an_album(tracks, tmp_path):
    from sok.library.flac_check import summary

    genuine, cut = tracks
    song = tmp_path / "song.mp3"
    checks = FlacChecks(None)
    assert summary([song], checks) is None
    assert summary([genuine, cut, song], checks) == {
        "tracks": 2,
        "pending": 2,
        "suspect": [],
    }
    check_files([genuine, cut], checks)
    found = summary([genuine, cut], checks)
    assert found["pending"] == 0
    assert [s["path"] for s in found["suspect"]] == [str(cut)]


def test_one_shared_cache_per_folder(tmp_path):
    from sok.library.flac_check import shared

    assert shared(tmp_path) is shared(tmp_path)
    assert shared(tmp_path) is not shared(tmp_path / "other")
