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
"""AniList (manga) and Comic Vine (comics): the comic series a batch finds."""

import asyncio
import zipfile
from pathlib import Path

import pytest

from sok.apis.books.anilist_api import AniListApi, anilist_result
from sok.apis.books.comicvine_api import USER_AGENT, ComicVineApi, comicvine_result
from sok.apis.key_check import RATE_LIMITED, WRONG_KEY, check_key
from sok.config.config_manager import SERIES_BOOK_FORMAT
from sok.core.batch import STATUS_AMBIGUOUS, STATUS_READY, BatchMatcher, parse_book
from sok.core.exceptions import (
    APIAuthenticationError,
    APIRateLimitError,
    APIResponseError,
)
from sok.core.interfaces import ContentType
from sok.core.media_manager import UniversalMediaManager
from sok.file_operations import book_operations
from sok.file_operations.book_operations import BookFileOperations
from sok.file_operations.book_series import same_name
from sok.media.factory import create_media_item
from sok.server.search import _candidate


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """The settings the book operations read: books by series."""

    class Config:
        def get(self, key, default=None):
            return {"book_format": SERIES_BOOK_FORMAT}.get(key, default)

    monkeypatch.setattr(book_operations, "get_config_manager", lambda: Config())


def write(path: Path, sheet: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("001.jpg", b"x")
        if sheet:
            archive.writestr("ComicInfo.xml", f"<ComicInfo>{sheet}</ComicInfo>")
    return path


ONE_PIECE = {
    "id": 30013,
    "title": {"romaji": "ONE PIECE", "english": "One Piece", "native": "ONE PIECE"},
    "synonyms": ["Wan Pīsu"],
    "startDate": {"year": 1997},
    "volumes": None,
    "coverImage": {"large": "https://img.anili.st/op.jpg"},
    "staff": {
        "edges": [
            {"role": "Story & Art", "node": {"name": {"full": "Eiichirou Oda"}}},
            {"role": "Translator (English)", "node": {"name": {"full": "X"}}},
        ]
    },
}

ATTACK_ON_TITAN = {
    "id": 53390,
    "title": {
        "romaji": "Shingeki no Kyojin",
        "english": "Attack on Titan",
        "native": "進撃の巨人",
    },
    "synonyms": ["L'Attaque des Titans", "SnK"],
    "startDate": {"year": 2009},
    "volumes": 34,
    "coverImage": {"large": "https://img.anili.st/aot.jpg"},
    "staff": {"edges": []},
}


# ------------------------------------------------------------------ AniList


def test_an_anilist_series_keeps_all_its_titles_and_its_authors():
    found = anilist_result(ONE_PIECE)

    assert found["title"] == "One Piece"
    assert found["titles"] == ["One Piece", "ONE PIECE", "Wan Pīsu"]
    assert found["authors"] == ["Eiichirou Oda"]
    assert (found["published_date"], found["comic_kind"]) == ("1997", "manga")
    assert found["image_url"] == "https://img.anili.st/op.jpg"
    assert found["service"] == "anilist"


def test_anilist_is_asked_with_one_graphql_request(monkeypatch):
    api = AniListApi()
    sent = []

    async def request(endpoint, params=None, headers=None, method="GET", **kw):
        sent.append((method, kw["json_data"]["variables"]))
        return {"data": {"Page": {"media": [ONE_PIECE]}}}

    monkeypatch.setattr(api, "_make_request", request)

    result = asyncio.run(api.search("one piece", ContentType.COMIC))

    assert sent == [("POST", {"search": "one piece"})]
    assert [r["title"] for r in result["results"]] == ["One Piece"]


# --------------------------------------------------------------- Comic Vine


def test_a_comic_vine_volume_is_a_comics_series():
    found = comicvine_result(
        {
            "id": 4050,
            "name": "Watchmen",
            "start_year": "1986",
            "publisher": {"name": "DC Comics"},
            "image": {"medium_url": "https://cv/w.jpg"},
            "count_of_issues": 12,
        }
    )

    assert (found["title"], found["published_date"]) == ("Watchmen", "1986")
    assert (found["publisher"], found["volume_id"]) == ("DC Comics", 4050)
    assert (found["comic_kind"], found["service"]) == ("comics", "comicvine")


def comicvine(monkeypatch, *answers):
    """A Comic Vine client answering these bodies (or raising these errors)
    in turn; it keeps the requests."""
    api = ComicVineApi("the-key")
    sent = []
    queue = list(answers)

    async def request(endpoint, params=None, headers=None, **kw):
        sent.append((endpoint, params, headers))
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(api, "_make_request", request)
    api.sent = sent  # type: ignore[attr-defined]
    return api


def test_comic_vine_names_s_o_k_and_sends_the_key(monkeypatch):
    api = comicvine(monkeypatch, {"status_code": 1, "results": []})

    asyncio.run(api.search("Watchmen", ContentType.COMIC))

    endpoint, params, headers = api.sent[0]
    assert endpoint == "search/"
    assert (params["api_key"], params["resources"]) == ("the-key", "volume")
    assert headers["User-Agent"] == USER_AGENT


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status_code": 100, "error": "Invalid API Key"}, APIAuthenticationError),
        ({"status_code": 107, "error": "Rate limit exceeded"}, APIRateLimitError),
        (APIResponseError("slow down", "ComicVine", status=420), APIRateLimitError),
    ],
)
def test_a_wrong_key_or_the_limit_stops_the_search(monkeypatch, answer, error):
    api = comicvine(monkeypatch, answer)

    with pytest.raises(error):
        asyncio.run(api.search("Watchmen", ContentType.COMIC))


def test_the_issues_of_a_series_are_read_once(monkeypatch):
    issues = {
        "status_code": 1,
        "results": [
            {"issue_number": "1", "name": "At Midnight", "image": {}},
            {
                "issue_number": "2",
                "name": "Absent Friends",
                "image": {"medium_url": "https://cv/2.jpg"},
            },
        ],
    }
    api = comicvine(monkeypatch, issues)

    second = asyncio.run(api.volume_issue(4050, 2.0))
    first = asyncio.run(api.volume_issue(4050, "01"))
    missing = asyncio.run(api.volume_issue(4050, 7))

    assert second == {
        "name": "Absent Friends",
        "image_url": "https://cv/2.jpg",
        "cover_date": "",
    }
    assert first is not None and first["name"] == "At Midnight"
    assert missing is None
    assert len(api.sent) == 1


@pytest.mark.parametrize(
    ("status", "body", "result"),
    [
        (200, {"status_code": 100, "error": "Invalid API Key"}, WRONG_KEY),
        (200, {"status_code": 107}, RATE_LIMITED),
        (420, None, RATE_LIMITED),
    ],
)
def test_the_comic_vine_key_check_reads_its_status_code(status, body, result):
    async def fetch(method, url, params, headers, data, json):
        assert headers["User-Agent"] == USER_AGENT
        return status, body

    assert asyncio.run(check_key("comicvine", "k", fetch=fetch)).status == result


# ------------------------------------------------------------ The manager


class FakeApi:
    def __init__(self, name, results, calls):
        self.name, self.results, self.calls = name, results, calls

    async def search(self, query, content_type, **kwargs):
        self.calls.append(self.name)
        return {"results": self.results}


def manager_with(anilist=(), comicvine=None):
    """A media manager with fake comic services: AniList always, Comic Vine
    when given (a key saved)."""
    manager = UniversalMediaManager(load_defaults=False)
    calls: list = []
    manager.comic_apis["anilist"] = FakeApi("anilist", list(anilist), calls)
    if comicvine is not None:
        manager.comic_apis["comicvine"] = FakeApi("comicvine", comicvine, calls)
    return manager, calls


def test_a_manga_asks_anilist_first():
    manager, calls = manager_with([], [])

    asyncio.run(manager.search("Naruto", ContentType.COMIC, manga=True))

    assert calls == ["anilist", "comicvine"]


def test_a_comic_asks_comic_vine_first():
    manager, calls = manager_with([], [])

    asyncio.run(manager.search("Saga", ContentType.COMIC))

    assert calls == ["comicvine", "anilist"]


def test_without_a_comic_vine_key_only_anilist_is_asked():
    manager, calls = manager_with([anilist_result(ONE_PIECE)])

    result = asyncio.run(manager.search("One Piece", ContentType.COMIC))

    assert calls == ["anilist"]
    found = result["results"][0]
    # The comic adapter keeps what tells a series apart.
    assert (found["service"], found["comic_kind"]) == ("anilist", "manga")
    assert found["poster_path"] == "https://img.anili.st/op.jpg"
    assert "Wan Pīsu" in found["titles"]


def test_an_anilist_series_has_no_issue_to_read():
    manager, _ = manager_with()

    issue = asyncio.run(manager.comic_issue({"service": "anilist"}, 3))

    assert issue is None


# ------------------------------------------------------------ BatchMatcher


class SeriesManager:
    """A manager answering comic series; it counts the searches."""

    def __init__(self, results, issues=None):
        self.results, self.issues, self.calls = results, issues or {}, []

    async def search(self, query, content_type, **kwargs):
        assert content_type == ContentType.COMIC
        self.calls.append((query, kwargs.get("manga")))
        return {"results": self.results.get(query, [])}

    async def comic_issue(self, candidate, number):
        return self.issues.get(number)


def matcher(manager):
    return BatchMatcher(manager, ContentType.BOOK, parse_book, None, None)


def test_the_volumes_of_a_series_ask_the_services_once(tmp_path):
    files = [write(tmp_path / f"One Piece - T{n:02}.cbz") for n in (1, 2, 3)]
    manager = SeriesManager({"One Piece": [anilist_result(ONE_PIECE)]})

    async def run():
        return await matcher(manager).match_all([[f] for f in files])

    matches = asyncio.run(run())

    assert manager.calls == [("One Piece", False)]
    assert [m.status for m in matches] == [STATUS_READY] * 3
    assert [m.candidates[0]["series_number"] for m in matches] == [1, 2, 3]


def test_a_manga_by_its_comicinfo_says_so_to_the_search(tmp_path):
    file = write(
        tmp_path / "Naruto - T01.cbz", "<Series>Naruto</Series><Manga>Yes</Manga>"
    )
    manager = SeriesManager({})

    asyncio.run(matcher(manager).match([file]))

    assert manager.calls == [("Naruto", True)]


def test_a_series_found_by_another_of_its_titles_keeps_the_name_of_the_file(
    tmp_path,
):
    file = write(tmp_path / "L'Attaque des Titans - T05.cbz")
    manager = SeriesManager({"L'Attaque des Titans": [anilist_result(ATTACK_ON_TITAN)]})

    match = asyncio.run(matcher(manager).match([file]))

    assert match.status == STATUS_READY
    # Never the English or Japanese title.
    assert match.candidates[0]["title"] == "L'Attaque des Titans"


def test_a_series_of_another_name_stays_behind_the_file(tmp_path):
    file = write(tmp_path / "Titans - T05.cbz")
    manager = SeriesManager({"Titans": [anilist_result(ATTACK_ON_TITAN)]})

    match = asyncio.run(matcher(manager).match([file]))

    assert match.status == STATUS_READY
    assert [c.get("from_file", False) for c in match.candidates] == [True, False]


def test_a_comic_without_a_volume_and_another_name_is_to_pick(tmp_path):
    file = write(tmp_path / "Titans.cbz")
    manager = SeriesManager({"Titans": [anilist_result(ATTACK_ON_TITAN)]})

    match = asyncio.run(matcher(manager).match([file]))

    assert match.status == STATUS_AMBIGUOUS


def test_a_comic_vine_series_takes_the_cover_of_its_issue(tmp_path):
    file = write(tmp_path / "Saga - T02.cbz")
    series = {
        "id": "comicvine:1",
        "title": "Saga",
        "poster_path": "https://cv/series.jpg",
        "service": "comicvine",
        "volume_id": 1,
    }
    manager = SeriesManager(
        {"Saga": [series]}, {2: {"image_url": "https://cv/issue-2.jpg"}}
    )

    match = asyncio.run(matcher(manager).match([file]))

    assert match.candidates[0]["poster_path"] == "https://cv/issue-2.jpg"


def test_a_series_nobody_knows_is_still_read_from_its_file(tmp_path):
    file = write(tmp_path / "Mon Fanzine - T01.cbz")

    match = asyncio.run(matcher(SeriesManager({})).match([file]))

    assert (match.status, match.candidates[0]["from_file"]) == (STATUS_READY, True)


# ---------------------------------------------------------------- Naming


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("one piece", "One Piece", True),
        ("asterix", "Astérix", True),
        ("Spider-Man", "Spider Man", True),
        ("L'Attaque des Titans", "Attack on Titan", False),
        ("", "", False),
    ],
)
def test_same_name_ignores_case_accents_and_punctuation(a, b, same):
    assert same_name(a, b) is same


def new_name(file: Path, candidate: dict) -> str:
    item = create_media_item(
        candidate, "book", UniversalMediaManager(load_defaults=False)
    )
    ops = BookFileOperations()
    return ops._comic_values(item, file)["series"]


def test_the_name_of_a_series_takes_the_case_and_accents_of_the_service(tmp_path):
    file = write(tmp_path / "asterix - T38.cbz")

    assert new_name(file, {"id": "c", "title": "Astérix"}) == "Astérix"


def test_the_name_of_a_series_is_never_translated(tmp_path):
    file = write(tmp_path / "L'Attaque des Titans - T05.cbz")

    assert (
        new_name(file, {"id": "a", "title": "Attack on Titan"})
        == "L'Attaque des Titans"
    )


def test_the_server_tells_the_service_and_the_kind():
    shown = _candidate(anilist_result(ONE_PIECE))

    assert (shown["service"], shown["comic_kind"]) == ("anilist", "manga")
    assert _candidate({"title": "Dune"})["service"] is None
