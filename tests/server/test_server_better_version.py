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
"""S.O.K Server with a movie or an episode the library already has."""

import time
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from sok.server import search
from sok.server.app import create_app


@pytest.fixture(autouse=True)
def no_mkvmerge(monkeypatch):
    """Qualities from the names only: the machine's MKVToolNix is not used."""
    monkeypatch.setattr(search, "mkvmerge_path", lambda: None)


@pytest.fixture
def folders(tmp_path):
    names = ("downloads", "movies", "tv")
    for name in names:
        (tmp_path / name).mkdir()
    return {name: tmp_path / name for name in names}


def put(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@contextmanager
def start(tmp_path, folders, settings=None):
    """The server, set up and with its sources analyzed."""
    with TestClient(create_app(tmp_path)) as client:
        _set_up(client, folders, settings)
        yield client


def _set_up(client, folders, settings):
    client.post("/api/setup", json={"username": "william", "password": "correct horse"})
    client.patch(
        "/api/settings",
        json={
            "settings": {"language": "en", "file_mode": "move", **(settings or {})},
            "folders": {
                "sources": [str(folders["downloads"])],
                "movies": [str(folders["movies"])],
                "tv": [str(folders["tv"])],
            },
        },
    )
    client.post("/api/scans")
    wait(client, "/api/scans/current", "scan")


def wait(client, url, key):
    for _ in range(200):
        answer = client.get(url).json()[key]
        if answer and answer["status"] != "running":
            return answer
        time.sleep(0.02)
    raise AssertionError(f"{url} did not end")


def rows(client, media_type):
    return client.get(f"/api/rows?type={media_type}").json()["rows"]


def rename(client, media_type):
    return client.post("/api/renames", json={"type": media_type})


def trash(folder):
    return [p.name for p in (folder / ".sok-trash").rglob("*") if p.is_file()]


@pytest.fixture
def better(tmp_path, folders):
    """Dune in 4K arrives; the library has it in 720p."""
    put(folders["downloads"] / "Dune.2021.2160p.WEB-DL.x265.mkv", "new")
    put(folders["movies"] / "Dune.2021.720p.WEB.x264.mkv", "old")
    with start(tmp_path, folders) as client:
        yield client


def test_a_better_version_waits_for_replace(better):
    (row,) = rows(better, "movies")

    assert row["status"] == "ok"
    assert row["copies_pending"] is True
    assert row["copies"]["state"] == "better"
    assert row["copies"]["replace"] is False
    verdict = row["copies"]["files"][0]
    assert verdict["reason"] == "resolution"
    assert (verdict["old"]["resolution"], verdict["new"]["resolution"]) == (3, 5)
    assert rename(better, "movies").status_code == 409
    summary = better.get("/api/scans/current").json()["counts"]["movies"]
    assert summary["ok"] == 0


def test_replace_sorts_it_and_sends_the_old_copy_to_the_trash(better, folders):
    (row,) = rows(better, "movies")

    answer = better.patch(f"/api/rows/{row['id']}", json={"replace": True})

    assert answer.json()["copies_pending"] is False
    assert answer.json()["copies"]["answer"] is True
    assert rename(better, "movies").status_code == 202
    assert wait(better, "/api/renames/current", "rename")["status"] == "done"
    assert (folders["movies"] / "Dune (2021).mkv").read_text() == "new"
    assert not (folders["movies"] / "Dune.2021.720p.WEB.x264.mkv").exists()
    assert trash(folders["movies"]) == ["Dune.2021.720p.WEB.x264.mkv"]


def test_keep_the_old_one_makes_it_wait_again(better):
    (row,) = rows(better, "movies")
    better.patch(f"/api/rows/{row['id']}", json={"replace": True})

    answer = better.patch(f"/api/rows/{row['id']}", json={"replace": False})

    assert answer.json()["copies_pending"] is True
    assert answer.json()["copies"]["answer"] is False


def test_replace_is_refused_for_a_row_the_library_lacks(tmp_path, folders):
    put(folders["downloads"] / "Dune.2021.1080p.mkv")
    with start(tmp_path, folders) as client:
        (row,) = rows(client, "movies")
        assert row["copies"] is None

        answer = client.patch(f"/api/rows/{row['id']}", json={"replace": True})

        assert answer.status_code == 422
        assert answer.json()["detail"] == "invalid_replace"


def test_a_copy_as_good_is_left_unless_replace_anyway(tmp_path, folders):
    put(folders["downloads"] / "Dune.2021.720p.mkv", "new")
    put(folders["movies"] / "Dune.2021.2160p.mkv", "old")
    with start(tmp_path, folders) as client:
        (row,) = rows(client, "movies")
        assert row["copies"]["state"] == "left"
        assert row["copies_pending"] is True

        client.patch(f"/api/rows/{row['id']}", json={"replace": True})

        assert rename(client, "movies").status_code == 202
        assert wait(client, "/api/renames/current", "rename")["status"] == "done"
        assert trash(folders["movies"]) == ["Dune.2021.2160p.mkv"]


def test_auto_replace_takes_a_sure_better_version(tmp_path, folders):
    put(folders["downloads"] / "Dune.2021.2160p.mkv", "new")
    put(folders["movies"] / "Dune.2021.720p.mkv", "old")
    with start(tmp_path, folders, {"auto_replace": True}) as client:
        (row,) = rows(client, "movies")
        assert row["copies"]["replace"] is True
        assert row["copies_pending"] is False

        assert rename(client, "movies").status_code == 202
        assert wait(client, "/api/renames/current", "rename")["status"] == "done"
        assert trash(folders["movies"]) == ["Dune.2021.720p.mkv"]


def test_auto_replace_never_takes_an_unsure_copy(tmp_path, folders):
    # The new name says no resolution: unsure.
    put(folders["downloads"] / "Dune.2021.mkv", "new")
    put(folders["movies"] / "Dune.2021.720p.mkv", "old")
    with start(tmp_path, folders, {"auto_replace": True}) as client:
        (row,) = rows(client, "movies")

        assert row["copies"]["state"] == "unsure"
        assert row["copies_pending"] is True


def test_a_season_pack_sorts_only_what_the_library_lacks(tmp_path, folders):
    pack = folders["downloads"] / "Severance.S01.720p"
    put(pack / "Severance.S01E01.720p.mkv", "new 1")
    put(pack / "Severance.S01E02.720p.mkv", "new 2")
    season = folders["tv"] / "Severance" / "Season 1"
    put(season / "Severance S01E01 Episode 1 1080p.mkv", "old 1")
    with start(tmp_path, folders) as client:
        (row,) = rows(client, "tv")
        assert row["copies"]["state"] == "partial"
        assert row["copies"]["pack"] == {"not_better": 1, "new": 1}
        assert row["copies_pending"] is False

        assert rename(client, "tv").status_code == 202
        assert wait(client, "/api/renames/current", "rename")["status"] == "done"

        assert (season / "Severance S01E02 Episode 2.mkv").read_text() == "new 2"
        assert (season / "Severance S01E01 Episode 1 1080p.mkv").exists()
        # The episode already there, as good, stays in its row, unsorted.
        (left,) = rows(client, "tv")
        assert [f["name"] for f in left["files"]] == ["Severance.S01E01.720p.mkv"]
        assert left["files"][0]["error"] is None
        assert left["copies"]["state"] == "left"
        assert left["copies_pending"] is True


# ----------------------------------------------------------------- music


def _noise(cutoff_hz=None, seconds=4.0):
    """Music-like noise, its highs cut above cutoff_hz like an encoder does."""
    import numpy as np

    rate = 44100
    count = int(rate * seconds)
    spec = np.fft.rfft(np.random.default_rng(1).standard_normal(count))
    freqs = np.fft.rfftfreq(count, 1 / rate)
    spec /= 1 + freqs / 2000
    if cutoff_hz:
        spec[freqs > cutoff_hz] = 0
    out = np.fft.irfft(spec)
    return 0.3 * out / np.abs(out).max()


def _sound(path, cutoff_hz=None):
    import soundfile as sf

    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, _noise(cutoff_hz), 44100, subtype="PCM_16")


@contextmanager
def music(tmp_path, better_version=True, suspect_flac=False, cutoff_hz=None):
    """Discovery arrives in FLAC; the library has two of its tracks in MP3.

    Without suspect_flac, the FLAC are not real sound and are not read; with
    it, they are (cut at cutoff_hz when given)."""
    downloads, library = tmp_path / "downloads", tmp_path / "music"
    album = downloads / "Daft Punk - Discovery (2001)"
    for name in ("01 - One More Time", "02 - Aerodynamic", "03 - Digital Love"):
        if suspect_flac:
            _sound(album / f"{name}.flac", cutoff_hz)
        else:
            put(album / f"{name}.flac", "new")
    there = library / "Daft Punk - Discovery"
    put(there / "01 - One More Time.mp3", "old")
    put(there / "02 - Aerodynamic.mp3", "old")
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {
                    "language": "en",
                    "file_mode": "move",
                    "music_better_version": better_version,
                    "find_suspect_flac": suspect_flac,
                },
                "folders": {"sources": [str(downloads)], "music": [str(library)]},
            },
        )
        client.post("/api/scans")
        wait(client, "/api/scans/current", "scan")
        yield client, there


def test_an_album_in_flac_waits_to_replace_the_mp3(tmp_path):
    with music(tmp_path) as (client, there):
        (row,) = rows(client, "music")

        assert row["copies"]["state"] == "better"
        assert row["copies"]["pack"] == {"better": 2, "new": 1}
        assert row["copies"]["files"][0]["new"]["format"] == "flac"
        assert row["copies_pending"] is True
        assert rename(client, "music").status_code == 409

        client.patch(f"/api/rows/{row['id']}", json={"replace": True})

        assert rename(client, "music").status_code == 202
        assert wait(client, "/api/renames/current", "rename")["status"] == "done"
        assert sorted(p.name for p in there.iterdir()) == [
            "01 - One More Time.flac",
            "02 - Aerodynamic.flac",
            "03 - Digital Love.flac",
        ]
        assert sorted(trash(tmp_path / "music")) == [
            "01 - One More Time.mp3",
            "02 - Aerodynamic.mp3",
        ]


def test_off_the_flac_lands_next_to_the_mp3(tmp_path):
    with music(tmp_path, better_version=False) as (client, there):
        (row,) = rows(client, "music")
        assert row["copies"] is None
        assert row["copies_pending"] is False

        assert rename(client, "music").status_code == 202
        assert wait(client, "/api/renames/current", "rename")["status"] == "done"
        assert len(list(there.iterdir())) == 5


def test_turning_the_setting_off_forgets_the_copies(tmp_path):
    with music(tmp_path) as (client, _there):
        client.patch(
            "/api/settings", json={"settings": {"music_better_version": False}}
        )

        (row,) = rows(client, "music")

        assert row["copies"] is None
        assert row["copies_pending"] is False


def read_sound(client):
    """The music row once the sound of its FLAC is read (server/flac.py)."""
    for _ in range(600):
        (row,) = rows(client, "music")
        flac = row["flac"]
        verdicts = [v for v in (row["copies"] or {}).get("files", []) if v]
        if (
            flac is not None
            and not flac["pending"]
            and all(v["reason"] != "checking" for v in verdicts)
        ):
            return row
        time.sleep(0.05)
    raise AssertionError("the sound was not read")


def test_a_genuine_flac_is_a_better_version_once_read(tmp_path):
    with music(tmp_path, suspect_flac=True) as (client, _there):
        row = read_sound(client)

        assert row["flac"] == {"tracks": 3, "pending": 0, "suspect": []}
        assert row["copies"]["state"] == "better"
        assert row["copies"]["files"][0]["flac"] == {"status": "ok"}


def test_a_suspect_flac_never_replaces_the_mp3_on_its_own(tmp_path):
    with music(tmp_path, suspect_flac=True, cutoff_hz=16000) as (client, there):
        client.patch("/api/settings", json={"settings": {"auto_replace": True}})
        row = read_sound(client)

        assert len(row["flac"]["suspect"]) == 3
        assert row["flac"]["suspect"][0]["clue"] == "cut"
        verdict = row["copies"]["files"][0]
        assert verdict["verdict"] == "unsure"
        assert verdict["reason"] == "suspect"
        assert verdict["flac"]["status"] == "suspect"
        assert row["copies"]["replace"] is False
        assert row["copies_pending"] is True
        assert rename(client, "music").status_code == 409
        assert sorted(p.suffix for p in there.iterdir()) == [".mp3", ".mp3"]


def test_without_the_check_the_flac_is_not_read(tmp_path):
    with music(tmp_path) as (client, _there):
        (row,) = rows(client, "music")

        assert row["flac"] is None
        assert row["copies"]["state"] == "better"
