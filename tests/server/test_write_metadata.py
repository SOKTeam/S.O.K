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
"""S.O.K Server writes the information of the movies and episodes it
renames into their videos, when asked (write_metadata)."""

import json
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from sok.core.interfaces import ContentType
from sok.file_operations import file_metadata
from sok.server.app import create_app

JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 100


class FakeMkvToolNix:
    """mkvmerge --identify and mkvpropedit: the title and the global tags
    written are kept per file name."""

    def __init__(self) -> None:
        self.titles = {}
        self.tags = {}
        self.covers = {}
        self.fail = False

    def run(self, args, **_kwargs):
        if "--identify" in args:
            name = args[-1].rsplit("/", 1)[-1]
            info = {
                "container": {
                    "recognized": True,
                    "supported": True,
                    "type": "Matroska",
                    "properties": {"title": self.titles.get(name)},
                },
                "tracks": [
                    {"id": 0, "type": "video", "properties": {"number": 1}},
                    {
                        "id": 1,
                        "type": "audio",
                        "properties": {"number": 2, "language": "eng"},
                    },
                ],
                "attachments": [
                    {"file_name": cover} for cover in self.covers.get(name, [])
                ],
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(info), "")
        if self.fail:
            return subprocess.CompletedProcess(args, 2, "Error: read-only.\n", "")
        name = args[2].rsplit("/", 1)[-1]
        for i, arg in enumerate(args):
            if arg == "--set" and args[i + 1].startswith("title="):
                self.titles[name] = args[i + 1].removeprefix("title=")
            elif arg == "--tags":
                with open(args[i + 1].removeprefix("global:"), encoding="utf-8") as f:
                    self.tags[name] = f.read()
            elif arg == "--attachment-name":
                self.covers.setdefault(name, []).append(args[i + 1])
        return subprocess.CompletedProcess(args, 0, "", "")


class Answer:
    content = JPEG

    def raise_for_status(self):
        pass


@pytest.fixture
def mkvtoolnix(monkeypatch, tmp_path):
    fake = FakeMkvToolNix()
    for name in ("mkvmerge", "mkvpropedit"):
        (tmp_path / name).write_text("")
    monkeypatch.setenv("SOK_MKVMERGE", str(tmp_path / "mkvmerge"))
    monkeypatch.setenv("SOK_MKVPROPEDIT", str(tmp_path / "mkvpropedit"))
    monkeypatch.setenv("SOK_MKVEXTRACT", str(tmp_path / "none"))
    monkeypatch.setattr(file_metadata.subprocess, "run", fake.run)
    monkeypatch.setattr(file_metadata.requests, "get", lambda url, timeout: Answer())
    return fake


@pytest.fixture(autouse=True)
def movie_details(media_manager, monkeypatch):
    """The details of Dune, with its credits."""
    asked = []
    series_details = media_manager.get_details

    async def get_details(item_id, content_type, **kwargs):
        if content_type != ContentType.MOVIE:
            return await series_details(item_id, content_type, **kwargs)
        asked.append(kwargs.get("append_to_response"))
        return {
            "id": item_id,
            "title": "Dune",
            "release_date": "2021-09-15",
            "overview": "Paul Atreides goes to Arrakis.",
            "genres": [{"id": 878, "name": "Science Fiction"}],
            "credits": {
                "crew": [
                    {"job": "Director", "name": "Denis Villeneuve"},
                    {"job": "Writer", "name": "Jon Spaihts"},
                ]
            },
        }

    monkeypatch.setattr(media_manager, "get_details", get_details)
    return asked


def start(tmp_path, files, mode="move", media="movies"):
    downloads = tmp_path / "downloads"
    for name in files:
        (downloads / name).parent.mkdir(parents=True, exist_ok=True)
        (downloads / name).write_bytes(b"x" * 1000)
    (tmp_path / media).mkdir(exist_ok=True)
    client = TestClient(create_app(tmp_path))
    client.__enter__()
    client.post("/api/setup", json={"username": "william", "password": "correct horse"})
    client.patch(
        "/api/settings",
        json={
            "settings": {"language": "en", "file_mode": mode},
            "folders": {"sources": [str(downloads)], media: [str(tmp_path / media)]},
        },
    )
    client.post("/api/scans")
    wait(client, "/api/scans/current", "scan")
    return client


@pytest.fixture
def client(tmp_path, mkvtoolnix):
    client = start(tmp_path, ["Dune.2021.1080p-GRP.mkv"])
    yield client
    client.__exit__(None, None, None)


def wait(client, url, key):
    for _ in range(200):
        answer = client.get(url).json()[key]
        if answer and answer["status"] != "running":
            return answer
        time.sleep(0.02)
    raise AssertionError(f"{url} did not end")


def write(client, on=True):
    answer = client.patch("/api/settings", json={"settings": {"write_metadata": on}})
    assert answer.status_code == 200, answer.json()


def rename(client, media="movies"):
    answer = client.post("/api/renames", json={"type": media})
    assert answer.status_code == 202, answer.json()
    return wait(client, "/api/renames/current", "rename")


def test_the_setting_is_off_by_default_and_must_be_a_switch(client):
    assert client.get("/api/settings").json()["settings"]["write_metadata"] is False
    answer = client.patch("/api/settings", json={"settings": {"write_metadata": "yes"}})
    assert answer.status_code == 422


def test_a_rename_writes_the_information_of_the_movie(
    client, mkvtoolnix, movie_details
):
    write(client)

    result = rename(client)["result"]

    assert (result["renamed"], result["metadata"], result["metadata_warnings"]) == (
        1,
        1,
        [],
    )
    assert movie_details == ["credits"]
    name = "Dune (2021).mkv"
    assert mkvtoolnix.titles[name] == "Dune"
    assert (
        "<Name>DIRECTOR</Name><String>Denis Villeneuve</String>"
        in mkvtoolnix.tags[name]
    )
    assert "Jon Spaihts" not in mkvtoolnix.tags[name]
    assert "<Name>GENRE</Name><String>Science Fiction</String>" in mkvtoolnix.tags[name]
    assert "Paul Atreides goes to Arrakis." in mkvtoolnix.tags[name]
    assert mkvtoolnix.covers[name] == ["cover.jpg"]
    video = client.get("/api/history").json()["operations"][0]["files"][0]
    assert video["metadata"] == [
        "title",
        "year",
        "director",
        "genres",
        "summary",
        "cover",
    ]
    assert video["metadata_error"] is None


def test_without_the_setting_nothing_is_written(client, mkvtoolnix, movie_details):
    rename(client)

    assert mkvtoolnix.titles == {}
    assert movie_details == []


def test_a_write_that_fails_leaves_the_video_renamed_with_a_warning(
    client, mkvtoolnix, tmp_path
):
    write(client)
    mkvtoolnix.fail = True

    result = rename(client)["result"]

    assert result["renamed"] == 1
    assert "read-only" in result["metadata_warnings"][0]["warning"]
    assert (tmp_path / "movies" / "Dune (2021).mkv").exists()
    video = client.get("/api/history").json()["operations"][0]["files"][0]
    assert "read-only" in video["metadata_error"]


def test_hard_links_are_never_written(tmp_path, mkvtoolnix, movie_details):
    client = start(tmp_path, ["Dune.2021.1080p-GRP.mkv"], mode="link")
    try:
        write(client)
        rename(client)
        assert mkvtoolnix.titles == {}
        assert movie_details == []
    finally:
        client.__exit__(None, None, None)


def test_undo_deletes_a_copy_whose_information_was_written(tmp_path, mkvtoolnix):
    client = start(tmp_path, ["Dune.2021.1080p-GRP.mkv"], mode="copy")
    try:
        write(client)
        rename(client)
        copy = tmp_path / "movies" / "Dune (2021).mkv"
        # mkvpropedit changed its size.
        copy.write_bytes(b"x" * 1200)
        operation = client.get("/api/history").json()["operations"][0]["id"]

        client.post(f"/api/history/{operation}/undo", json={})

        assert not copy.exists()
        assert (tmp_path / "downloads" / "Dune.2021.1080p-GRP.mkv").exists()
    finally:
        client.__exit__(None, None, None)


def test_an_episode_gets_its_series_season_number_and_title(tmp_path, mkvtoolnix):
    client = start(
        tmp_path,
        ["Severance/Season 1/Severance.S01E02.mkv"],
        media="tv",
    )
    try:
        write(client)
        result = rename(client, "tv")["result"]
        assert result["metadata"] == 1
        name = "Severance S01E02 Episode 2.mkv"
        assert mkvtoolnix.titles[name] == "Severance - S01E02 - Episode 2"
        tags = mkvtoolnix.tags[name]
        assert "<Name>TITLE</Name><String>Severance</String>" in tags
        assert "<Name>TITLE</Name><String>Episode 2</String>" in tags
        assert "<Name>PART_NUMBER</Name><String>2</String>" in tags
    finally:
        client.__exit__(None, None, None)
