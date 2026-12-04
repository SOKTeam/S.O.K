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
"""S.O.K Server writes the tags of the album into the tracks it sorts."""

import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from sok.core.interfaces import ContentType
from sok.file_operations import album_tags
from sok.file_operations.music_tags import Cover, read_tags, write_tags
from sok.server.app import create_app

FIXTURES = Path(__file__).parent.parent / "fixtures" / "audio"

DISCOVERY = {
    "id": "302127",
    "source": "deezer",
    "title": "Discovery",
    "artist": "Daft Punk",
    "release_date": "2001-03-12",
    "genres": ["Electro"],
    "poster_path": "https://cdn/discovery/1000x1000.jpg",
    "tracks": [
        {"disc": 1, "number": 1, "title": "One More Time", "artist": "Daft Punk"},
        {"disc": 1, "number": 2, "title": "Aerodynamic", "artist": "Daft Punk"},
        {"disc": 1, "number": 3, "title": "Digital Love", "artist": "Daft Punk"},
    ],
}


def wait(client, url, key):
    for _ in range(300):
        answer = client.get(url).json()[key]
        if answer and answer["status"] != "running":
            return answer
        time.sleep(0.02)
    raise AssertionError(f"{url} did not end")


@contextmanager
def discovery(
    tmp_path, monkeypatch, media_manager, file_mode="move", tags=True, replace=False
):
    """Three tracks of Discovery arrive, in MP3, FLAC and OGG; the first one
    with a title in lower case in its tags."""
    downloads, library = tmp_path / "downloads", tmp_path / "music"
    album = downloads / "Daft Punk - Discovery (2001)"
    album.mkdir(parents=True)
    shutil.copy(FIXTURES / "track.mp3", album / "01 - One More Time.mp3")
    shutil.copy(FIXTURES / "track.flac", album / "02 - Aerodynamic.flac")
    shutil.copy(FIXTURES / "track.ogg", album / "03 - Digital Love.ogg")
    if replace:
        write_tags(str(album / "01 - One More Time.mp3"), {"title": "one more time"})
    library.mkdir()
    details = media_manager.get_details

    async def get_details(item_id, content_type, **kwargs):
        if content_type == ContentType.ALBUM:
            return DISCOVERY
        return await details(item_id, content_type, **kwargs)

    monkeypatch.setattr(media_manager, "get_details", get_details)
    monkeypatch.setattr(
        album_tags, "download_cover", lambda url: Cover(b"\xff\xd8\xff", "image/jpeg")
    )
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {
                    "language": "en",
                    "file_mode": file_mode,
                    "music_write_tags": tags,
                    "music_replace_tags": replace,
                },
                "folders": {"sources": [str(downloads)], "music": [str(library)]},
            },
        )
        client.post("/api/scans")
        wait(client, "/api/scans/current", "scan")
        client.post("/api/renames", json={"type": "music"})
        yield client, library, wait(client, "/api/renames/current", "rename")


def sorted_tracks(library):
    return sorted(
        p for p in library.rglob("*") if p.suffix in (".mp3", ".flac", ".ogg")
    )


def test_a_rename_writes_the_tags_of_the_album(tmp_path, monkeypatch, media_manager):
    with discovery(tmp_path, monkeypatch, media_manager) as (client, library, done):
        first, second, _ = sorted_tracks(library)

        assert done["status"] == "done"
        assert done["result"]["tags"] == 3
        assert read_tags(str(first)).values == {
            "artist": "Daft Punk",
            "albumartist": "Daft Punk",
            "album": "Discovery",
            "title": "One More Time",
            "tracknumber": "1/3",
            "discnumber": "1/1",
            "date": "2001",
            "genre": "Electro",
        }
        assert read_tags(str(second)).cover
        operation = client.get("/api/history").json()["operations"][0]
        assert operation["files"][0]["tags"]


def test_a_name_follows_the_title_its_tags_get(tmp_path, monkeypatch, media_manager):
    with discovery(tmp_path, monkeypatch, media_manager, replace=True) as (_, lib, _):
        first = sorted_tracks(lib)[0]

        assert first.name.startswith("01 - One More Time")
        assert read_tags(str(first)).values["title"] == "One More Time"


def test_undo_puts_the_old_tags_back(tmp_path, monkeypatch, media_manager):
    with discovery(tmp_path, monkeypatch, media_manager) as (client, _, _):
        operation = client.get("/api/history").json()["operations"][0]

        client.post(f"/api/history/{operation['id']}/undo", json={})

        back = (
            tmp_path / "downloads/Daft Punk - Discovery (2001)/01 - One More Time.mp3"
        )
        assert read_tags(str(back)).values == {}


def test_off_nothing_is_written(tmp_path, monkeypatch, media_manager):
    with discovery(tmp_path, monkeypatch, media_manager, tags=False) as (_, lib, done):
        assert done["result"]["tags"] == 0
        assert read_tags(str(sorted_tracks(lib)[0])).values == {}


def test_never_with_hard_links(tmp_path, monkeypatch, media_manager):
    with discovery(tmp_path, monkeypatch, media_manager, "link") as (_, lib, done):
        assert done["status"] == "done"
        assert done["result"]["tags"] == 0
        assert read_tags(str(sorted_tracks(lib)[0])).values == {}


# ------------------------------------------------------------ the scene


@contextmanager
def scanned(tmp_path, monkeypatch, media_manager, **settings):
    """Discovery arrives and is scanned, not renamed."""
    downloads, library = tmp_path / "downloads", tmp_path / "music"
    album = downloads / "Daft Punk - Discovery (2001)"
    album.mkdir(parents=True)
    shutil.copy(FIXTURES / "track.mp3", album / "01 - One More Time.mp3")
    shutil.copy(FIXTURES / "track.flac", album / "02 - Aerodynamic.flac")
    shutil.copy(FIXTURES / "track.ogg", album / "03 - Digital Love.ogg")
    library.mkdir()
    asked = []
    details = media_manager.get_details

    async def get_details(item_id, content_type, **kwargs):
        if content_type == ContentType.ALBUM:
            asked.append(item_id)
            return DISCOVERY
        return await details(item_id, content_type, **kwargs)

    monkeypatch.setattr(media_manager, "get_details", get_details)
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {"language": "en", **settings},
                "folders": {"sources": [str(downloads)], "music": [str(library)]},
            },
        )
        client.post("/api/scans")
        wait(client, "/api/scans/current", "scan")
        (row,) = client.get("/api/rows", params={"type": "music"}).json()["rows"]
        yield client, row, asked


def test_the_scene_shows_what_a_rename_writes(tmp_path, monkeypatch, media_manager):
    with scanned(
        tmp_path, monkeypatch, media_manager, music_write_tags=True, file_mode="move"
    ) as (client, row, asked):
        tags = client.get(f"/api/rows/{row['id']}/tags").json()["tags"]

        rows = {r["field"]: r for r in tags["rows"]}
        assert tags["total"] == 3 and tags["completed"] == 3
        assert rows["title"]["was"] == {
            "kind": "none",
            "value": "",
            "k": 0,
            "n": 0,
            "low": "",
            "high": "",
            "no_total": False,
        }
        assert rows["title"]["written"]["kind"] == "count"
        assert rows["genre"]["written"]["value"] == "Electro"
        assert rows["genre"]["changed"] is True
        assert rows["cover"]["written"]["kind"] == "album_cover"
        # Asked once per album.
        client.get(f"/api/rows/{row['id']}/tags")
        assert asked == ["302127"]


def test_the_scene_has_no_tags_when_they_are_not_written(
    tmp_path, monkeypatch, media_manager
):
    with scanned(
        tmp_path, monkeypatch, media_manager, music_write_tags=True, file_mode="link"
    ) as (client, row, asked):
        assert client.get(f"/api/rows/{row['id']}/tags").json() == {"tags": None}
        assert asked == []
    with scanned(tmp_path / "off", monkeypatch, media_manager) as (client, row, _):
        assert client.get(f"/api/rows/{row['id']}/tags").json() == {"tags": None}
