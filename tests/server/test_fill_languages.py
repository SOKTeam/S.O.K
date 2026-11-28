# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 S.O.K Team
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""S.O.K Server reads the languages of the tracks of the videos it analyzes,
and fills in those it is sure of while renaming, when asked."""

import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from sok.file_operations import track_languages
from sok.server.app import create_app


class FakeMkvToolNix:
    """mkvmerge --identify and mkvpropedit for the files of a test: every
    video has one audio track without a language and an English subtitle
    track named "English"; the languages written are kept per file name."""

    def __init__(self) -> None:
        self.languages = {}
        self.reads = []
        self.fail = False

    def run(self, args, **_kwargs):
        if "--identify" in args:
            path = args[-1]
            self.reads.append(path)
            written = self.languages.get(path.rsplit("/", 1)[-1], {})
            info = {
                "container": {
                    "recognized": True,
                    "supported": True,
                    "type": "Matroska" if path.endswith(".mkv") else "QuickTime/MP4",
                },
                "tracks": [
                    {"id": 0, "type": "video", "properties": {"number": 1}},
                    {
                        "id": 1,
                        "type": "audio",
                        "properties": {"number": 2, "language": written.get(2, "und")},
                    },
                    {
                        "id": 2,
                        "type": "subtitles",
                        "properties": {
                            "number": 3,
                            "language": written.get(3, "und"),
                            "track_name": "English",
                        },
                    },
                ],
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(info), "")
        if self.fail:
            return subprocess.CompletedProcess(args, 2, "Error: read-only.\n", "")
        name = args[2].rsplit("/", 1)[-1]
        for i, arg in enumerate(args):
            if arg == "--edit":
                number = int(args[i + 1].removeprefix("track:@"))
                language = args[i + 3].removeprefix("language=")
                self.languages.setdefault(name, {})[number] = language
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def mkvtoolnix(monkeypatch, tmp_path):
    fake = FakeMkvToolNix()
    for name in ("mkvmerge", "mkvpropedit"):
        (tmp_path / name).write_text("")
    monkeypatch.setenv("SOK_MKVMERGE", str(tmp_path / "mkvmerge"))
    monkeypatch.setenv("SOK_MKVPROPEDIT", str(tmp_path / "mkvpropedit"))
    monkeypatch.setenv("SOK_MKVEXTRACT", str(tmp_path / "none"))
    monkeypatch.setattr(track_languages.subprocess, "run", fake.run)
    return fake


@pytest.fixture
def downloads(tmp_path):
    folder = tmp_path / "downloads"
    folder.mkdir()
    (folder / "Dune.2021.FRENCH.1080p.mkv").write_bytes(b"x" * 1000)
    return folder


def start(tmp_path, downloads, mode="move"):
    (tmp_path / "movies").mkdir(exist_ok=True)
    client = TestClient(create_app(tmp_path))
    client.__enter__()
    client.post("/api/setup", json={"username": "william", "password": "correct horse"})
    client.patch(
        "/api/settings",
        json={
            "settings": {"language": "en", "file_mode": mode},
            "folders": {
                "sources": [str(downloads)],
                "movies": [str(tmp_path / "movies")],
            },
        },
    )
    client.post("/api/scans")
    wait(client, "/api/scans/current", "scan")
    return client


@pytest.fixture
def client(tmp_path, downloads, mkvtoolnix):
    client = start(tmp_path, downloads)
    yield client
    client.__exit__(None, None, None)


def wait(client, url, key):
    for _ in range(200):
        answer = client.get(url).json()[key]
        if answer and answer["status"] != "running":
            return answer
        time.sleep(0.02)
    raise AssertionError(f"{url} did not end")


def fill(client, on=True):
    client.patch("/api/settings", json={"settings": {"fill_track_languages": on}})


def rename(client):
    answer = client.post("/api/renames", json={"type": "movies"})
    assert answer.status_code == 202, answer.json()
    return wait(client, "/api/renames/current", "rename")


def tracks_of(client):
    row = client.get("/api/rows?type=movies").json()["rows"][0]
    return row["files"][0]["tracks"]


def test_the_setting_is_off_and_says_whether_mkvpropedit_is_there(client, monkeypatch):
    answer = client.get("/api/settings").json()
    assert answer["settings"]["fill_track_languages"] is False
    assert answer["mkvpropedit"] is True

    fill(client)
    assert client.get("/api/settings").json()["settings"]["fill_track_languages"]
    wrong = client.patch(
        "/api/settings", json={"settings": {"fill_track_languages": 1}}
    )
    assert wrong.status_code == 422

    monkeypatch.setenv("SOK_MKVPROPEDIT", "/nowhere/mkvpropedit")
    assert client.get("/api/settings").json()["mkvpropedit"] is False


def test_the_analysis_says_the_tracks_without_a_language(client):
    assert tracks_of(client) == {"audio": 1, "subtitles": 1, "filled": []}


def test_with_the_setting_the_row_says_what_a_rename_fills_in(client):
    fill(client)

    # The audio from FRENCH in the name, the subtitles from their name.
    assert tracks_of(client) == {"audio": 1, "subtitles": 1, "filled": ["fr", "en"]}


def test_a_file_unchanged_is_not_read_again(client, mkvtoolnix):
    reads = len(mkvtoolnix.reads)

    client.post("/api/scans")
    wait(client, "/api/scans/current", "scan")

    assert len(mkvtoolnix.reads) == reads


def test_a_rename_writes_the_languages_and_the_history_keeps_them(client, mkvtoolnix):
    fill(client)

    result = rename(client)["result"]

    assert (result["renamed"], result["languages"], result["warnings"]) == (1, 1, [])
    assert mkvtoolnix.languages["Dune (2021).mkv"] == {2: "fr", 3: "en"}
    video = client.get("/api/history").json()["operations"][0]["files"][0]
    assert video["languages"] == {"subtitles": ["en"], "audio": ["fr"]}
    assert video["languages_error"] is None


def test_without_the_setting_nothing_is_written(client, mkvtoolnix):
    rename(client)

    assert mkvtoolnix.languages == {}


def test_a_write_that_fails_leaves_the_video_renamed_with_a_warning(
    client, mkvtoolnix, tmp_path
):
    fill(client)
    mkvtoolnix.fail = True

    result = rename(client)["result"]

    assert result["renamed"] == 1
    assert "read-only" in result["warnings"][0]["warning"]
    assert (tmp_path / "movies" / "Dune (2021).mkv").exists()
    assert client.get("/api/rows?type=movies").json()["rows"] == []
    video = client.get("/api/history").json()["operations"][0]["files"][0]
    assert "read-only" in video["languages_error"]


def test_hard_links_are_never_written(tmp_path, downloads, mkvtoolnix):
    client = start(tmp_path, downloads, mode="link")
    try:
        fill(client)
        assert tracks_of(client)["filled"] == []
        rename(client)
        assert mkvtoolnix.languages == {}
    finally:
        client.__exit__(None, None, None)


def test_undo_deletes_a_copy_whose_languages_were_written(
    tmp_path, downloads, mkvtoolnix
):
    client = start(tmp_path, downloads, mode="copy")
    try:
        fill(client)
        rename(client)
        copy = tmp_path / "movies" / "Dune (2021).mkv"
        # mkvpropedit changed its size.
        copy.write_bytes(b"x" * 1200)
        operation = client.get("/api/history").json()["operations"][0]["id"]

        client.post(f"/api/history/{operation}/undo", json={})

        assert not copy.exists()
        assert (downloads / "Dune.2021.FRENCH.1080p.mkv").exists()
    finally:
        client.__exit__(None, None, None)


def test_an_mp4_is_filled_in_only_when_converted(tmp_path, mkvtoolnix):
    folder = tmp_path / "mp4"
    folder.mkdir()
    (folder / "Dune.2021.FRENCH.1080p.mp4").write_bytes(b"x" * 1000)
    client = start(tmp_path, folder)
    try:
        fill(client)
        assert tracks_of(client)["filled"] == []
        client.patch("/api/settings", json={"settings": {"convert_to_mkv": True}})
        assert tracks_of(client)["filled"] == ["fr", "en"]
    finally:
        client.__exit__(None, None, None)


def test_without_mkvmerge_the_rows_have_no_tracks(tmp_path, downloads, monkeypatch):
    monkeypatch.setenv("SOK_MKVMERGE", str(tmp_path / "missing"))
    client = start(tmp_path, downloads)
    try:
        assert tracks_of(client) is None
    finally:
        client.__exit__(None, None, None)


# ------------------------------------------------------------ Choices


def row_of(client):
    return client.get("/api/rows?type=movies").json()["rows"][0]


def choose(client, kind, position, language):
    row = row_of(client)
    return client.patch(
        f"/api/rows/{row['id']}",
        json={
            "track_language": {"kind": kind, "position": position, "language": language}
        },
    )


def test_the_row_lists_its_tracks_without_a_language_and_why(client):
    fill(client)

    languages = row_of(client)["track_languages"]

    assert (languages["files"], languages["blocked"], languages["auto"]) == (
        1,
        None,
        True,
    )
    assert [
        (t["kind"], t["position"], t["language"], t["reason"], t["choice"])
        for t in languages["tracks"]
    ] == [
        ("audio", 1, "fr", "release", None),
        ("subtitles", 1, "en", "name", None),
    ]


def test_a_choice_is_kept_and_wins_at_the_rename(client, mkvtoolnix):
    answer = choose(client, "audio", 1, "ja")

    assert answer.status_code == 200
    assert answer.json()["track_languages"]["tracks"][0]["choice"] == "ja"
    # Without fill_track_languages, only the choice is written.
    assert tracks_of(client)["filled"] == ["ja"]
    result = rename(client)["result"]
    assert result["languages"] == 1
    assert mkvtoolnix.languages["Dune (2021).mkv"] == {2: "ja"}


def test_automatic_again_forgets_the_choice(client):
    choose(client, "audio", 1, "ja")

    answer = choose(client, "audio", 1, None).json()

    assert answer["track_languages"]["tracks"][0]["choice"] is None
    assert tracks_of(client)["filled"] == []


def test_a_choice_is_forgotten_when_the_file_changes(client, downloads):
    choose(client, "audio", 1, "ja")

    (downloads / "Dune.2021.FRENCH.1080p.mkv").write_bytes(b"y" * 2000)

    assert tracks_of(client)["filled"] == []


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "video", "position": 1, "language": "fr"},
        {"kind": "audio", "position": 0, "language": "fr"},
        {"kind": "audio", "position": 1, "language": "klingon"},
    ],
)
def test_a_wrong_choice_is_refused(client, change):
    row = row_of(client)

    answer = client.patch(f"/api/rows/{row['id']}", json={"track_language": change})

    assert answer.status_code == 422
    assert answer.json()["detail"] == "invalid_track_language"


def test_with_hard_links_the_row_says_nothing_can_be_written(
    tmp_path, downloads, mkvtoolnix
):
    client = start(tmp_path, downloads, mode="link")
    try:
        choose(client, "audio", 1, "ja")
        assert row_of(client)["track_languages"]["blocked"] == "link"
        assert tracks_of(client)["filled"] == []
        rename(client)
        assert mkvtoolnix.languages == {}
    finally:
        client.__exit__(None, None, None)


def test_an_mp4_without_the_conversion_cannot_be_written(tmp_path, mkvtoolnix):
    folder = tmp_path / "mp4"
    folder.mkdir()
    (folder / "Dune.2021.FRENCH.1080p.mp4").write_bytes(b"x" * 1000)
    client = start(tmp_path, folder)
    try:
        assert row_of(client)["track_languages"]["blocked"] == "convert"
        client.patch("/api/settings", json={"settings": {"convert_to_mkv": True}})
        assert row_of(client)["track_languages"]["blocked"] is None
    finally:
        client.__exit__(None, None, None)


# ------------------------------------------------------------ Waiting


def wait_for(client, mode):
    client.patch("/api/settings", json={"settings": {"unsure_languages": mode}})


@pytest.fixture
def multi(tmp_path, mkvtoolnix):
    """A MULTi movie: its audio track (one, without a name) is not sure."""
    folder = tmp_path / "multi"
    folder.mkdir()
    (folder / "Dune.2021.MULTi.1080p.mkv").write_bytes(b"x" * 1000)
    client = start(tmp_path, folder)
    yield client
    client.__exit__(None, None, None)


def test_by_default_a_video_with_an_unsure_track_is_sorted(multi, mkvtoolnix):
    assert row_of(multi)["language_pending"] is False

    assert rename(multi)["result"]["renamed"] == 1


def test_waiting_for_audio_holds_the_row_until_a_choice(multi):
    wait_for(multi, "wait_audio")

    row = row_of(multi)
    assert row["language_pending"] is True
    summary = multi.get("/api/scans/current").json()["counts"]["movies"]
    assert (summary["ok"], summary["ambiguous"]) == (0, 1)
    answer = multi.post("/api/renames", json={"type": "movies"})
    assert answer.status_code != 202 or rename(multi)["result"]["renamed"] == 0

    choose(multi, "audio", 1, "fr")

    assert row_of(multi)["language_pending"] is False


def test_waiting_for_audio_lets_a_subtitle_without_a_language_go(multi):
    # The subtitles of the fake are named "English": settled anyway; the
    # audio choice is enough for "wait_audio".
    wait_for(multi, "wait_audio")
    choose(multi, "audio", 1, "fr")

    assert row_of(multi)["language_pending"] is False


def test_put_away_without_these_languages_lets_the_row_go(multi, mkvtoolnix):
    wait_for(multi, "wait_all")
    row = row_of(multi)

    answer = multi.patch(f"/api/rows/{row['id']}", json={"languages_forced": True})

    assert answer.json()["language_pending"] is False
    assert answer.json()["track_languages"]["forced"] is True
    multi.patch(f"/api/rows/{row['id']}", json={"languages_forced": False})
    assert row_of(multi)["language_pending"] is True


def test_a_wrong_wait_setting_is_refused(multi):
    answer = multi.patch(
        "/api/settings", json={"settings": {"unsure_languages": "never"}}
    )

    assert answer.status_code == 422


def test_hard_links_never_wait(tmp_path, mkvtoolnix):
    folder = tmp_path / "multi"
    folder.mkdir()
    (folder / "Dune.2021.MULTi.1080p.mkv").write_bytes(b"x" * 1000)
    client = start(tmp_path, folder, mode="link")
    try:
        wait_for(client, "wait_all")
        assert row_of(client)["language_pending"] is False
    finally:
        client.__exit__(None, None, None)


def released(client):
    with client.app.state.db.transaction() as conn:
        return [r["released"] for r in conn.execute("SELECT released FROM rows")]


def test_a_row_let_go_is_released_for_the_automatic_sorting(multi):
    wait_for(multi, "wait_audio")
    row = row_of(multi)
    assert released(multi) == [0]

    multi.patch(f"/api/rows/{row['id']}", json={"languages_forced": True})

    assert released(multi) == [1]


def test_sorting_anyway_again_releases_the_rows_that_waited(multi):
    wait_for(multi, "wait_audio")

    wait_for(multi, "sort")

    assert row_of(multi)["language_pending"] is False
    assert released(multi) == [1]
