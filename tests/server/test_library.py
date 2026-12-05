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
"""The check of the library on the server: /api/library and the night work."""

import asyncio
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sok.core import name_patterns
from sok.server.app import create_app
from sok.server.jobs import LIBRARY


class Fake:
    """Services that know two series named The Office."""

    def __init__(self):
        self.calls = []

    def has(self, media_type):
        return True

    def has_tvdb(self):
        return False

    async def find_series(self, title):
        self.calls.append("find_series")
        return [
            {"id": "2996", "name": "The Office", "original_name": "", "year": 2005},
            {"id": "2316", "name": "The Office", "original_name": "", "year": 2001},
        ]

    async def series_info(self, tmdb_id):
        self.calls.append("series_info")
        return {"status": "Ended", "poster": "/office.jpg", "seasons": {"1": 2}}

    async def season_episodes(self, tmdb_id, season):
        return [
            {"episode": n, "title": f"Episode {n}", "air_date": "2001-07-09"}
            for n in (1, 2)
        ]

    async def find_albums(self, source, artist, album):
        return []

    async def album_tracks(self, source, album_id):
        return []

    async def movie_poster(self, title, year):
        self.calls.append(f"movie_poster {title} {year}")
        return "/dune.jpg" if (title, year) == ("Dune", 2021) else None

    async def book_cover(self, author, title):
        return None


@pytest.fixture(autouse=True)
def no_user_patterns(monkeypatch):
    monkeypatch.setattr(name_patterns, "user_patterns", lambda kind: [])


@pytest.fixture
def folders(tmp_path):
    found = {}
    for name in ("movies", "tv"):
        (tmp_path / name).mkdir()
        found[name] = tmp_path / name
    (found["movies"] / "dune.2021.1080p.web.mkv").write_text("dune")
    (found["movies"] / "Old").mkdir()
    (found["movies"] / "Old" / ".DS_Store").write_text("x")
    office = found["tv"] / "The Office" / "Season 1"
    office.mkdir(parents=True)
    (office / "The Office S01E02.mkv").write_text("office")
    return found


@pytest.fixture
def fake():
    return Fake()


@pytest.fixture
def client(tmp_path, folders, fake):
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {"language": "en"},
                "folders": {name: [str(path)] for name, path in folders.items()},
            },
        )
        client.app.state.library._services = lambda: fake
        yield client


def check(client):
    answer = client.post("/api/library/check")
    assert answer.status_code == 202, answer.json()
    for _ in range(300):
        summary = client.get("/api/library").json()
        if summary["running"] is None:
            return summary
        time.sleep(0.02)
    raise AssertionError("the check did not end")


def by_kind(summary):
    return {f["kind"]: f for f in summary["report"]["findings"]}


def test_a_check_keeps_its_report(client, tmp_path):
    assert client.get("/api/library").json()["report"] is None

    summary = check(client)

    assert summary["error"] is None
    assert summary["last"]["auto"] is False
    found = by_kind(summary)
    assert found["name_format"]["target"].endswith("Dune (2021).mkv")
    assert found["name_format"]["ready"] is True
    assert found["empty_folder"]["ready"] is True
    assert found["unidentified"]["ready"] is False
    assert found["unidentified"]["left"] is False
    assert summary["report"]["online"] == {"tv": "done"}
    # The poster of the movie, looked up once from its proposed name.
    assert found["name_format"]["details"]["poster"] == "/dune.jpg"
    assert "poster" not in found["unidentified"]["details"]
    assert "series" not in summary["report"]


def test_fix_is_one_operation_that_undo_puts_back(client, folders):
    found = by_kind(check(client))
    ids = [found["name_format"]["id"], found["empty_folder"]["id"]]

    answer = client.post("/api/library/fix", json={"ids": ids}).json()

    assert sorted(answer["fixed"]) == sorted(ids)
    assert answer["left"] == {}
    assert (folders["movies"] / "Dune (2021).mkv").exists()
    assert not (folders["movies"] / "Old").exists()
    # The fixed findings leave the report.
    assert set(by_kind(client.get("/api/library").json())) == {"unidentified"}
    (operation,) = client.get("/api/history").json()["operations"]
    assert operation["kind"] == "library"
    assert operation["removed_folders"] == [str(folders["movies"] / "Old")]

    client.post(f"/api/history/{operation['id']}/undo", json={})

    assert (folders["movies"] / "dune.2021.1080p.web.mkv").exists()
    assert (folders["movies"] / "Old").is_dir()


def test_a_finding_left_as_is_is_not_fixed(client, folders):
    finding = by_kind(check(client))["name_format"]

    summary = client.post("/api/library/leave", json={"id": finding["id"]}).json()
    assert by_kind(summary)["name_format"]["left"] is True
    answer = client.post("/api/library/fix", json={"ids": [finding["id"]]}).json()
    assert answer["fixed"] == []
    assert answer["left"] == {finding["id"]: "unknown"}
    assert (folders["movies"] / "dune.2021.1080p.web.mkv").exists()
    # It stays left after the next check, until shown again.
    assert by_kind(check(client))["name_format"]["left"] is True
    client.post("/api/library/leave", json={"id": finding["id"], "left": False})
    assert by_kind(client.get("/api/library").json())["name_format"]["left"] is False


def test_a_chosen_series_is_compared_at_once(client, fake):
    finding = by_kind(check(client))["unidentified"]
    assert [c["id"] for c in finding["details"]["candidates"]] == ["2996", "2316"]

    answer = client.post(
        "/api/library/choose", json={"id": finding["id"], "candidate": 1}
    ).json()

    assert answer["lookup"] == "done"
    found = by_kind(answer)
    assert found["missing_episodes"]["details"]["poster"] == "/office.jpg"
    assert "unidentified" not in found
    assert [m["episode"] for m in found["missing_episodes"]["details"]["missing"]] == [
        1
    ]
    # Not asked again at the next check.
    assert "unidentified" not in by_kind(check(client))


@pytest.mark.parametrize(
    "url, body, code, detail",
    [
        ("/api/library/choose", {"id": "nope"}, 404, "unknown_finding"),
        ("/api/library/leave", {"id": "nope"}, 404, "unknown_finding"),
        ("/api/library/stop", {}, 409, "not_running"),
    ],
)
def test_wrong_requests(client, url, body, code, detail):
    check(client)
    answer = client.post(url, json=body)
    assert answer.status_code == code
    assert answer.json()["detail"] == detail


def test_a_name_finding_cannot_be_chosen(client):
    finding = by_kind(check(client))["name_format"]
    answer = client.post("/api/library/choose", json={"id": finding["id"]})
    assert (answer.status_code, answer.json()["detail"]) == (422, "not_unidentified")


def test_no_check_without_destination_folder(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        answer = client.post("/api/library/check")
    assert (answer.status_code, answer.json()["detail"]) == (409, "no_destination")


def test_a_check_waits_for_the_other_jobs(client):
    release = asyncio.Event()

    async def hold():
        await release.wait()

    def start():
        client.app.state.jobs.start("rename", hold())

    client.portal.call(start)
    try:
        answer = client.post("/api/library/check")
        assert (answer.status_code, answer.json()["detail"]) == (409, "rename_running")
    finally:
        client.portal.call(release.set)


def test_an_analysis_waits_for_the_check(client):
    release = asyncio.Event()

    async def hold():
        await release.wait()

    client.portal.call(lambda: client.app.state.jobs.start(LIBRARY, hold()))
    try:
        answer = client.post("/api/scans")
        assert (answer.status_code, answer.json()["detail"]) == (409, "library_running")
    finally:
        client.portal.call(release.set)


def night(client, when):
    library = client.app.state.library
    library._now = lambda: when
    client.portal.call(library.tick)
    client.portal.call(client.app.state.jobs.wait)


def test_the_trash_is_emptied_each_night(client, folders):
    old = folders["movies"] / ".sok-trash" / "2026-01-01" / "x.mkv"
    old.parent.mkdir(parents=True)
    old.write_text("x")
    recent = folders["movies"] / ".sok-trash" / "2026-11-30" / "y.mkv"
    recent.parent.mkdir(parents=True)
    recent.write_text("y")

    # Not before 4:00.
    night(client, datetime(2026, 12, 3, 2, 0))
    assert old.exists()
    night(client, datetime(2026, 12, 3, 4, 10))
    assert not old.exists()
    assert recent.exists()


def test_the_weekly_check_runs_a_week_after_the_last(client):
    library = client.app.state.library
    # Never checked: the first night to come, not at once.
    library._now = lambda: datetime(2026, 12, 3, 15, 0)
    assert library.next_check() == "2026-12-04T04:00"

    check(client)
    last = datetime.fromisoformat(client.get("/api/library").json()["last"]["date"])
    week = (last.astimezone() + timedelta(days=7)).date()
    assert library.next_check() == f"{week.isoformat()}T04:00"

    night(client, datetime.combine(week, datetime.min.time()) + timedelta(hours=3))
    assert client.get("/api/library").json()["last"]["date"] == last.isoformat()
    night(client, datetime.combine(week, datetime.min.time()) + timedelta(hours=5))
    assert client.get("/api/library").json()["last"]["auto"] is True

    client.patch("/api/settings", json={"settings": {"library_weekly": False}})
    assert library.next_check() is None


def test_the_report_stays_after_a_restart(tmp_path, client):
    first = check(client)
    client.__exit__(None, None, None)
    with TestClient(create_app(tmp_path)) as again:
        again.post(
            "/api/login", json={"username": "william", "password": "correct horse"}
        )
        summary = again.get("/api/library").json()
    assert summary["report"] == first["report"]


def test_a_stopped_check_keeps_the_report_before(client, monkeypatch):
    first = check(client)
    library = client.app.state.library

    def stopped(roots, settings, progress, flac=None):
        library.stop()
        progress(Path("/somewhere"))

    monkeypatch.setattr("sok.server.library.check_library", stopped)
    second = check(client)

    assert second["error"] is None
    assert (second["last"], second["report"]) == (first["last"], first["report"])


def test_the_home_count_comes_with_the_status(client, folders):
    library = client.app.state.library
    assert library.counts_due()

    asyncio.run(library.count())

    counts = client.get("/api/library").json()["counts"]
    assert counts["counts"]["movies"] == 1
    assert counts["counts"]["episodes"] == 1
    assert counts["unavailable"] == []
    assert not library.counts_due()


def test_a_fix_makes_the_count_due_again(client):
    found = by_kind(check(client))
    library = client.app.state.library
    # The check counted the library.
    assert not library.counts_due()
    client.post("/api/library/fix", json={"ids": [found["name_format"]["id"]]})
    assert library.counts_due()


def test_the_check_flags_suspect_flac_albums(client, tmp_path):
    import numpy as np
    import soundfile as sf

    album = tmp_path / "music" / "Air - Moon Safari"
    album.mkdir(parents=True)
    rate, count = 44100, 44100 * 4
    spec = np.fft.rfft(np.random.default_rng(1).standard_normal(count))
    freqs = np.fft.rfftfreq(count, 1 / rate)
    spec /= 1 + freqs / 2000
    spec[freqs > 16000] = 0
    out = np.fft.irfft(spec)
    sf.write(album / "01 - Sexy Boy.flac", 0.3 * out / np.abs(out).max(), rate)
    client.patch(
        "/api/settings", json={"folders": {"music": [str(tmp_path / "music")]}}
    )

    found = {f["kind"]: f for f in check(client)["report"]["findings"]}

    suspect = found["suspect_flac"]
    assert suspect["title"] == "Air - Moon Safari"
    assert suspect["details"]["clue"] == "cut"
    assert suspect["ready"] is False


def test_the_fake_flac_check_is_a_setting(client):
    settings = client.get("/api/settings").json()["settings"]
    assert settings["find_suspect_flac"] is True
    response = client.patch(
        "/api/settings", json={"settings": {"find_suspect_flac": False}}
    )
    assert response.status_code == 200
    assert client.get("/api/settings").json()["settings"]["find_suspect_flac"] is False
