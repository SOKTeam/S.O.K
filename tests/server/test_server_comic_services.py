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
"""S.O.K Server: a comic series found by AniList or Comic Vine."""

import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from sok.server.app import create_app

ONE_PIECE = {
    "id": "anilist:30013",
    "title": "One Piece",
    "titles": ["One Piece", "ONE PIECE"],
    "authors": ["Eiichirou Oda"],
    "published_date": "1997",
    "image_url": "https://img.anili.st/op.jpg",
    "comic_kind": "manga",
    "service": "anilist",
}


def write(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("001.jpg", b"x")


@pytest.fixture
def client(tmp_path, media_manager, monkeypatch):
    monkeypatch.setitem(media_manager.RESULTS, "one piece", [ONE_PIECE])
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    write(downloads / "one piece - T01.cbz")
    write(downloads / "one piece - T02 - Romance Dawn.cbz")
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {"language": "en"},
                "folders": {"sources": [str(downloads)]},
            },
        )
        yield client


def scan(client):
    client.post("/api/scans")
    for _ in range(200):
        if client.get("/api/scans/current").json()["scan"]["status"] != "running":
            return
        time.sleep(0.02)


def test_a_series_found_by_anilist_is_named_as_anilist_writes_it(client):
    scan(client)

    rows = {
        row["files"][0]["name"]: row
        for row in client.get("/api/rows?type=books").json()["rows"]
    }

    first = rows["one piece - T01.cbz"]
    second = rows["one piece - T02 - Romance Dawn.cbz"]
    assert first["status"] == second["status"] == "ok"
    match = first["candidates"][first["selected"]]
    assert (match["service"], match["comic_kind"]) == ("anilist", "manga")
    # The case of the service, the title of the volume from the file.
    assert first["series"]["name"] == second["series"]["name"] == "One Piece"
    assert (first["series"]["volume_title"], second["series"]["volume_title"]) == (
        "",
        "Romance Dawn",
    )
    assert second["files"][0]["new_name"].startswith("One Piece/")


def test_anilist_is_listed_with_the_comic_services(client):
    settings = client.get("/api/settings").json()

    assert {"id": "anilist", "name": "AniList"} in settings["services"]["comics"]
    keys = {service["service"]: service for service in settings["keys"]}
    assert keys["comicvine"]["media_type"] == "comics"
