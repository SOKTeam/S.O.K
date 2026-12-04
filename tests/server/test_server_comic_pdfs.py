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
"""S.O.K Server: a PDF of images waits for "comic or book"; a PDF said to be
a comic is searched and filed as one."""

import pytest
from fastapi.testclient import TestClient

from sok.server.app import create_app

TEXT = "Il était une fois, dans un royaume lointain, un dragon qui lisait des livres."


@pytest.fixture
def downloads(tmp_path, make_pdf):
    folder = tmp_path / "downloads"
    # Only images, found online as a book: Ready, but it waits for the choice.
    make_pdf(folder / "Frank Herbert - Dune.pdf", pages=8)
    # Only images, no service knows it.
    make_pdf(folder / "Blacksad T01.pdf", pages=8)
    # A book with text: no question.
    make_pdf(folder / "Frank Herbert - Dune Messiah.pdf", text=TEXT)
    return folder


@pytest.fixture
def folders(tmp_path):
    names = ("books", "comics")
    for name in names:
        (tmp_path / name).mkdir()
    return {name: tmp_path / name for name in names}


@pytest.fixture
def client(tmp_path, downloads, folders):
    with TestClient(create_app(tmp_path)) as client:
        client.post(
            "/api/setup", json={"username": "william", "password": "correct horse"}
        )
        client.patch(
            "/api/settings",
            json={
                "settings": {"language": "en", "auto_sort": True},
                "folders": {
                    "sources": [str(downloads)],
                    **{name: [str(path)] for name, path in folders.items()},
                },
            },
        )
        yield client


def check(client):
    """One pass of the watcher of the server, as its task runs it."""
    return client.portal.call(client.app.state.watcher.check)


def books(client):
    return {
        row["files"][0]["name"]: row
        for row in client.get("/api/rows?type=books").json()["rows"]
    }


def test_a_pdf_of_images_waits_for_comic_or_book(client, downloads, folders):
    check(client)
    check(client)

    rows = books(client)
    dune = rows["Frank Herbert - Dune.pdf"]
    assert dune["status"] == "ok"
    assert dune["kind_pending"] is True
    assert dune["pdf"] == {"images_only": True, "choice": None}
    # Not sorted by the automatic sorting.
    assert (downloads / "Frank Herbert - Dune.pdf").exists()
    assert rows["Blacksad T01.pdf"]["kind_pending"] is True
    # A PDF with text asks nothing.
    messiah = rows["Frank Herbert - Dune Messiah.pdf"]
    assert messiah["kind_pending"] is False
    assert messiah["pdf"] == {"images_only": False, "choice": None}
    # The Analysis counts both to pick.
    counts = client.get("/api/scans/current").json()["counts"]["books"]
    assert counts["ok"] == 0
    assert counts["ambiguous"] == 2


def test_a_pdf_said_to_be_a_book_is_sorted_at_the_next_check(
    client, downloads, folders
):
    check(client)
    check(client)
    dune = books(client)["Frank Herbert - Dune.pdf"]

    answer = client.patch(f"/api/rows/{dune['id']}", json={"pdf_kind": "book"})

    assert answer.status_code == 200
    row = answer.json()
    assert row["kind_pending"] is False
    assert row["pdf"]["choice"] == "book"
    assert row["files"][0]["comic"] is False
    check(client)
    # Linked into the books (the server links by default).
    assert [p.name for p in folders["books"].rglob("*.pdf")] == ["Dune.pdf"]


def test_a_pdf_said_to_be_a_comic_is_searched_and_filed_as_one(client, folders):
    check(client)
    check(client)
    blacksad = books(client)["Blacksad T01.pdf"]
    assert blacksad["status"] == "missing"

    row = client.patch(
        f"/api/rows/{blacksad['id']}", json={"pdf_kind": "comic"}
    ).json()

    assert row["kind_pending"] is False
    assert row["files"][0]["comic"] is True
    assert row["series"]["key"] == "comic-blacksad"
    assert row["status"] == "ok"
    assert row["candidates"][0]["from_file"] is True
    assert row["files"][0]["new_name"] == "Blacksad/Blacksad - T01.pdf"
    check(client)
    assert (folders["comics"] / "Blacksad" / "Blacksad - T01.pdf").exists()


def test_picking_a_result_takes_the_pdf_as_a_book(client):
    check(client)
    check(client)
    dune = books(client)["Frank Herbert - Dune.pdf"]

    row = client.patch(f"/api/rows/{dune['id']}", json={"selected": 0}).json()

    assert row["kind_pending"] is False


def test_only_a_pdf_takes_a_kind(client, downloads):
    (downloads / "Frank Herbert - Children of Dune.epub").write_text("x")
    check(client)
    check(client)
    rows = books(client)
    epub = rows["Frank Herbert - Children of Dune.epub"]
    assert epub["pdf"] is None
    wrong = client.patch(f"/api/rows/{epub['id']}", json={"pdf_kind": "comic"})
    assert (wrong.status_code, wrong.json()["detail"]) == (422, "invalid_pdf_kind")
    row_id = rows["Frank Herbert - Dune.pdf"]["id"]
    wrong = client.patch(f"/api/rows/{row_id}", json={"pdf_kind": "magazine"})
    assert wrong.status_code == 422
