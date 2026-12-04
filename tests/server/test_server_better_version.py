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
