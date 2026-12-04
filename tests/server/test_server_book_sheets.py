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
"""S.O.K Server writes the series into the comics it sorts (book_sheets)."""

import time
import xml.etree.ElementTree as ET
import zipfile
from contextlib import contextmanager

from fastapi.testclient import TestClient

from sok.server.app import create_app

NAME = "Blacksad - T05 - Alors, tout tombe.cbz"


def check(client):
    """One pass of the watcher of the server, as its task runs it."""
    return client.portal.call(client.app.state.watcher.check)


@contextmanager
def blacksad(tmp_path, file_mode="copy", write=True):
    """A volume of Blacksad without a sheet arrives and is sorted at once."""
    downloads, books, comics = (tmp_path / n for n in ("downloads", "books", "comics"))
    for folder in (downloads, books, comics):
        folder.mkdir()
    with zipfile.ZipFile(downloads / NAME, "w") as archive:
        archive.writestr("001.jpg", b"\xff\xd8\xff" + b"page" * 64)
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {
                    "language": "en",
                    "auto_sort": True,
                    "file_mode": file_mode,
                    "book_write_series": write,
                },
                "folders": {
                    "sources": [str(downloads)],
                    "books": [str(books)],
                    "comics": [str(comics)],
                },
            },
        )
        check(client)
        check(client)
        yield client, downloads, comics


def sheet(path):
    with zipfile.ZipFile(path) as archive:
        if "ComicInfo.xml" not in archive.namelist():
            return None
        root = ET.fromstring(archive.read("ComicInfo.xml"))
    return {el.tag: el.text for el in root}


def sorted_comic(comics):
    return next(comics.rglob("*.cbz"))


def test_a_sort_writes_the_series_into_a_comic(tmp_path):
    with blacksad(tmp_path) as (client, downloads, comics):
        assert sheet(sorted_comic(comics)) == {
            "Series": "Blacksad",
            "Number": "5",
            "Title": "Alors, tout tombe",
        }
        # The original of a copy is never written into.
        assert sheet(downloads / NAME) is None
        operation = client.get("/api/history").json()["operations"][0]
        assert operation["files"][0]["tags"] == ["number", "series", "title"]


def test_undo_takes_the_copy_back(tmp_path):
    with blacksad(tmp_path) as (client, downloads, comics):
        operation = client.get("/api/history").json()["operations"][0]

        client.post(f"/api/history/{operation['id']}/undo", json={})

        assert not list(comics.rglob("*.cbz"))
        assert sheet(downloads / NAME) is None


def test_off_nothing_is_written(tmp_path):
    with blacksad(tmp_path, write=False) as (_, _, comics):
        assert sheet(sorted_comic(comics)) is None


def test_never_with_hard_links(tmp_path):
    with blacksad(tmp_path, file_mode="link") as (_, downloads, comics):
        assert sheet(sorted_comic(comics)) is None
        assert sheet(downloads / NAME) is None


# ------------------------------------------------------------ the scene


@contextmanager
def scanned(tmp_path, name=NAME, **settings):
    """A comic arrives and is scanned, not sorted; its row is returned."""
    downloads, books = tmp_path / "downloads", tmp_path / "books"
    downloads.mkdir(parents=True)
    books.mkdir()
    if name.endswith(".cbz"):
        with zipfile.ZipFile(downloads / name, "w") as archive:
            archive.writestr("001.jpg", b"page")
            archive.writestr(
                "ComicInfo.xml", "<ComicInfo><Series>Blacksad (FR)</Series></ComicInfo>"
            )
    else:
        (downloads / name).write_bytes(b"Rar!")
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {"language": "en", "file_mode": "copy", **settings},
                "folders": {"sources": [str(downloads)], "books": [str(books)]},
            },
        )
        client.post("/api/scans")
        for _ in range(300):
            scan = client.get("/api/scans/current").json()["scan"]
            if scan and scan["status"] != "running":
                break
            time.sleep(0.02)
        (row,) = client.get("/api/rows?type=books").json()["rows"]
        yield client, row


def test_the_scene_shows_what_a_rename_writes(tmp_path):
    with scanned(tmp_path, book_write_series=True) as (client, row):
        sheet = client.get(f"/api/rows/{row['id']}/sheet").json()["sheet"]

    assert sheet["kind"] == "cbz"
    assert sheet["state"] == "completed"
    rows = {r["field"]: r for r in sheet["rows"]}
    assert rows["series"]["was"]["value"] == "Blacksad (FR)"
    assert rows["series"]["changed"] is False
    assert rows["number"]["written"] == {
        "kind": "value",
        "value": "5",
        "k": 0,
        "n": 0,
        "low": "",
        "high": "",
        "no_total": False,
    }
    assert rows["number"]["changed"] is True


def test_a_cbr_cannot_be_written(tmp_path):
    with scanned(tmp_path, "Lastman - T03.cbr", book_write_series=True) as (
        client,
        row,
    ):
        sheet = client.get(f"/api/rows/{row['id']}/sheet").json()["sheet"]

    assert sheet == {"rows": [], "state": "cannot", "kind": "cbr"}


def test_the_scene_has_no_sheet_when_it_is_not_written(tmp_path):
    with scanned(tmp_path / "off") as (client, row):
        assert client.get(f"/api/rows/{row['id']}/sheet").json() == {"sheet": None}
    with scanned(tmp_path / "link", book_write_series=True, file_mode="link") as (
        client,
        row,
    ):
        assert client.get(f"/api/rows/{row['id']}/sheet").json() == {"sheet": None}
