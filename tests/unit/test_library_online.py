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
"""The online part of the check, and the volumes missing from book series."""

import asyncio
from datetime import date
from pathlib import Path

import pytest

from sok.core import name_patterns
from sok.core.exceptions import APIConnectionError, APIRateLimitError
from sok.library import check_library, check_online
from sok.library.choices import LibraryChoices
from sok.library.online import LookupCache, _edition, check_item
from sok.library.report import (
    BOOKS,
    MISSING_EPISODES,
    MISSING_TRACKS,
    MISSING_VOLUMES,
    MOVIES,
    MUSIC,
    NOT_COMPARED,
    ONLINE_DONE,
    ONLINE_NO_KEY,
    ONLINE_OFFLINE,
    ONLINE_QUOTA,
    TV,
    UNIDENTIFIED,
    UNIDENTIFIED_EDITIONS,
    UNIDENTIFIED_OTHER_TRACKS,
    UNIDENTIFIED_SEVERAL,
    UNIDENTIFIED_UNKNOWN,
    LibraryReport,
)

TODAY = date(2026, 12, 2)


@pytest.fixture(autouse=True)
def no_user_patterns(monkeypatch):
    monkeypatch.setattr(name_patterns, "user_patterns", lambda kind: [])


def write(root: Path, relative: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")


def episodes(count, aired=None):
    aired = count if aired is None else aired
    return [
        {
            "episode": n,
            "title": f"Episode {n}",
            "air_date": "2022-01-01" if n <= aired else "2027-01-01",
        }
        for n in range(1, count + 1)
    ]


class Fake:
    """Services that answer from dicts, and count what they were asked."""

    def __init__(self, series=None, info=None, seasons=None, albums=None, tracks=None):
        self.series = series or {}
        self.info = info or {}
        self.seasons = seasons or {}
        self.albums = albums or {}
        self.tracks = tracks or {}
        self.calls = []
        self.fail = {}
        self.missing = set()
        self.tvdb = {}
        self.posters = {}

    def has(self, media_type):
        return media_type not in self.missing

    def has_tvdb(self):
        return bool(self.tvdb)

    async def tvdb_season(self, tvdb_id, season, order):
        return await self._answer(f"tvdb-{order}", self.tvdb.get((order, season), []))

    async def _answer(self, name, value):
        self.calls.append(name)
        error = self.fail.get(name)
        if error:
            raise error
        return value

    async def find_series(self, title):
        return await self._answer("find_series", self.series.get(title, []))

    async def series_info(self, tmdb_id):
        return await self._answer("series_info", self.info[tmdb_id])

    async def season_episodes(self, tmdb_id, season):
        return await self._answer("season", self.seasons[(tmdb_id, season)])

    async def find_albums(self, source, artist, album):
        return await self._answer(source, self.albums.get((source, album), []))

    async def album_tracks(self, source, album_id):
        return await self._answer("tracks", self.tracks[album_id])

    async def movie_poster(self, title, year):
        return await self._answer("movie_poster", self.posters.get((title, year)))

    async def book_cover(self, author, title):
        return await self._answer("book_cover", self.posters.get((author, title)))


def severance_fake():
    return Fake(
        series={
            "Severance": [
                {"id": "95396", "name": "Severance", "original_name": "", "year": 2022}
            ]
        },
        info={"95396": {"status": "Returning Series", "seasons": {"1": 9, "2": 10}}},
        seasons={("95396", 1): episodes(9), ("95396", 2): episodes(10, aired=8)},
    )


def run(report, fake, cache=None, choices=None):
    return asyncio.run(
        check_online(
            report,
            fake,
            cache or LookupCache(None),
            choices or LibraryChoices(None),
            today=TODAY,
        )
    )


def check(tmp_path, *names, media_type=TV):
    for name in names:
        write(tmp_path, name)
    return check_library({media_type: [tmp_path]}, {})


def found(report, kind):
    return [f for f in report.findings if f.kind == kind]


def test_missing_aired_episodes_of_held_seasons(tmp_path):
    report = check(
        tmp_path,
        *[f"Severance (2022)/Season 1/Severance S01E0{n}.mkv" for n in range(1, 10)],
        "Severance (2022)/Season 2/Severance S02E01E02.mkv",
        "Severance (2022)/Season 2/Severance S02E04.mkv",
    )
    run(report, severance_fake())
    (finding,) = found(report, MISSING_EPISODES)
    missing = [(m["season"], m["episode"]) for m in finding.details["missing"]]
    # E01E02 holds two episodes; 9 and 10 have not aired yet.
    assert missing == [(2, 3), (2, 5), (2, 6), (2, 7), (2, 8)]
    assert finding.details["seasons"] == [
        {"season": 2, "source": "tmdb", "aired": 8, "owned": [1, 2, 4]}
    ]
    assert finding.folder == str(tmp_path / "Severance (2022)")
    assert report.online == {TV: ONLINE_DONE}
    assert report.complete


def test_a_season_without_any_episode_is_not_missing(tmp_path):
    report = check(tmp_path, "Severance/Severance S01E01.mkv")
    fake = severance_fake()
    run(report, fake)
    (finding,) = found(report, MISSING_EPISODES)
    assert {m["season"] for m in finding.details["missing"]} == {1}


def test_a_complete_season_asks_no_episode_list(tmp_path):
    report = check(
        tmp_path,
        *[f"Severance/Severance S01E0{n}.mkv" for n in range(1, 10)],
    )
    fake = severance_fake()
    run(report, fake)
    assert found(report, MISSING_EPISODES) == []
    assert "season" not in fake.calls


OFFICE = [
    {"id": "2996", "name": "The Office", "original_name": "", "year": 2005},
    {"id": "2316", "name": "The Office", "original_name": "", "year": 2001},
]


def test_an_uncertain_series_is_asked_once(tmp_path):
    report = check(tmp_path, "The Office/The Office S01E02.mkv")
    fake = Fake(
        series={"The Office": OFFICE},
        info={"2316": {"status": "Ended", "seasons": {"1": 2}}},
        seasons={("2316", 1): episodes(2)},
    )
    run(report, fake)
    (finding,) = report.findings
    assert finding.kind == UNIDENTIFIED
    assert finding.details["reason"] == UNIDENTIFIED_SEVERAL
    assert [c["id"] for c in finding.details["candidates"]] == ["2996", "2316"]
    assert finding.folder == str(tmp_path / "The Office")
    assert fake.calls == ["find_series"]

    # The user picks the 2001 series: it is checked, and not asked again.
    choices = LibraryChoices(tmp_path / "choices.json")
    choices.choose_series("The Office", "2316")
    choices.save()
    report = check_library({TV: [tmp_path]}, {})
    run(report, fake, choices=LibraryChoices(tmp_path / "choices.json"))
    (finding,) = report.findings
    assert finding.kind == MISSING_EPISODES
    assert finding.details["tmdb_id"] == "2316"


def test_none_of_these_is_not_asked_again(tmp_path):
    report = check(tmp_path, "The Office/The Office S01E02.mkv")
    choices = LibraryChoices(None)
    choices.choose_series("The Office", None)
    fake = Fake(series={"The Office": OFFICE})
    run(report, fake, choices=choices)
    assert report.findings == []
    assert fake.calls == []


def test_an_unknown_series_is_asked(tmp_path):
    report = check(tmp_path, "Severence/Severence S01E01.mkv")
    fake = Fake(
        series={
            "Severence": [
                {"id": "95396", "name": "Severance", "original_name": "", "year": 2022}
            ]
        }
    )
    run(report, fake)
    (finding,) = report.findings
    assert finding.kind == UNIDENTIFIED
    assert finding.details["reason"] == UNIDENTIFIED_UNKNOWN
    assert finding.details["query"] == "Severence"
    assert finding.details["candidates"][0]["name"] == "Severance"


def test_the_year_or_the_id_of_the_folder_decides(tmp_path):
    report = check(
        tmp_path,
        "The Office (2005)/The Office S01E01.mkv",
        "Lost {tmdb-4607}/Lost S01E01.mkv",
    )
    fake = Fake(
        series={
            "The Office": [
                {"id": "2996", "name": "The Office", "original_name": "", "year": 2005},
                {"id": "2316", "name": "The Office", "original_name": "", "year": 2001},
            ]
        },
        info={
            "2996": {"status": "Ended", "seasons": {"1": 2}},
            "4607": {"status": "Ended", "seasons": {"1": 2}},
        },
        seasons={("2996", 1): episodes(2), ("4607", 1): episodes(2)},
    )
    run(report, fake)
    titles = sorted(f.details["tmdb_id"] for f in found(report, MISSING_EPISODES))
    assert titles == ["2996", "4607"]
    assert fake.calls.count("find_series") == 1  # Lost has its id


def one_piece(tmp_path, *names):
    report = check(tmp_path, *[f"One Piece/{name}.mkv" for name in names])
    fake = Fake(
        series={
            "One Piece": [
                {"id": "37854", "name": "One Piece", "original_name": "", "year": 1999}
            ]
        },
        info={
            "37854": {
                "status": "Returning Series",
                "tvdb_id": 81797,
                "seasons": {"1": 61, "2": 16},
            }
        },
        seasons={("37854", 1): episodes(61), ("37854", 2): episodes(16)},
    )
    return report, fake


def test_another_numbering_is_not_compared(tmp_path):
    report, fake = one_piece(tmp_path, "One Piece S01E150")
    run(report, fake)
    (finding,) = report.findings
    assert finding.kind == NOT_COMPARED
    assert finding.details["not_compared"] == [1]


def test_tvdb_numbers_the_season_as_the_library(tmp_path):
    report, fake = one_piece(tmp_path, "One Piece S01E150", "One Piece S01E152")
    fake.tvdb = {("absolute", 1): episodes(152)}
    run(report, fake)
    (finding,) = found(report, MISSING_EPISODES)
    assert finding.details["seasons"][0]["source"] == "tvdb-absolute"
    assert len(finding.details["missing"]) == 150  # 1 to 149, and 151
    assert fake.calls == [
        "find_series",
        "series_info",
        "season",
        "tvdb-default",
        "tvdb-absolute",
    ]


def test_the_absolute_order_needs_a_single_season(tmp_path):
    report, fake = one_piece(tmp_path, "One Piece S01E150", "One Piece S02E01")
    fake.tvdb = {("absolute", 1): episodes(152)}
    run(report, fake)
    assert "tvdb-absolute" not in fake.calls
    # Season 2 is compared; season 1 is said not compared, in the same point.
    (finding,) = report.findings
    assert finding.kind == MISSING_EPISODES
    assert finding.details["not_compared"] == [1]


def test_missing_tracks_of_a_sure_album(tmp_path):
    report = check(
        tmp_path,
        "Daft Punk - Discovery (2001)/01 - One More Time.flac",
        "Daft Punk - Discovery (2001)/03 - Digital Love.flac",
        media_type=MUSIC,
    )
    fake = Fake(
        albums={
            ("deezer", "Discovery"): [
                {
                    "id": "302127",
                    "title": "Discovery",
                    "artist": "Daft Punk",
                    "tracks": 3,
                },
                {
                    "id": "9",
                    "title": "Discovery (Remastered)",
                    "artist": "Daft Punk",
                    "tracks": 3,
                },
            ]
        },
        tracks={
            "302127": [
                {"disc": 1, "number": 1, "title": "One More Time"},
                {"disc": 1, "number": 2, "title": "Aerodynamic"},
                {"disc": 1, "number": 3, "title": "Digital Love (Remastered)"},
            ]
        },
    )
    run(report, fake)
    (finding,) = found(report, MISSING_TRACKS)
    assert finding.title == "Daft Punk - Discovery"
    assert [m["title"] for m in finding.details["missing"]] == ["Aerodynamic"]
    assert finding.details["source"] == "deezer"


DISCOVERY = [
    {"id": "1", "title": "Discovery", "artist": "Daft Punk", "tracks": 2},
    {"id": "2", "title": "Discovery (Deluxe)", "artist": "Daft Punk", "tracks": 3},
]
DISCOVERY_TRACKS = {
    "1": [
        {"disc": 1, "number": 1, "title": "One More Time"},
        {"disc": 1, "number": 2, "title": "Aerodynamic"},
    ],
    "2": [
        {"disc": 1, "number": 1, "title": "One More Time"},
        {"disc": 1, "number": 2, "title": "Aerodynamic"},
        {"disc": 1, "number": 3, "title": "Bonus Track"},
    ],
}


def test_editions():
    assert _edition(DISCOVERY, "Daft Punk", "Discovery") == (None, DISCOVERY)
    assert _edition(DISCOVERY, "Justice", "Discovery") == (None, [])
    assert _edition(DISCOVERY[:1], "Daft Punk", "Discovery")[0]["id"] == "1"


def test_editions_that_differ_are_asked(tmp_path):
    report = check(
        tmp_path, "Daft Punk/Discovery/01 - One More Time.flac", media_type=MUSIC
    )
    fake = Fake(albums={("deezer", "Discovery"): DISCOVERY}, tracks=DISCOVERY_TRACKS)
    run(report, fake)
    (finding,) = report.findings
    assert finding.kind == UNIDENTIFIED
    assert finding.details["reason"] == UNIDENTIFIED_EDITIONS
    assert [(c["id"], c["source"]) for c in finding.details["candidates"]] == [
        ("1", "deezer"),
        ("2", "deezer"),
    ]

    choices = LibraryChoices(None)
    choices.choose_album("Daft Punk", "Discovery", "deezer", "2")
    report = check_library({MUSIC: [tmp_path]}, {})
    run(report, fake, choices=choices)
    (finding,) = report.findings
    assert finding.kind == MISSING_TRACKS
    assert [m["title"] for m in finding.details["missing"]] == [
        "Aerodynamic",
        "Bonus Track",
    ]


def test_a_track_the_album_lacks_is_asked(tmp_path):
    report = check(
        tmp_path,
        "Daft Punk/Discovery/01 - One More Time.flac",
        "Daft Punk/Discovery/15 - Bonus Track.flac",
        media_type=MUSIC,
    )
    fake = Fake(
        albums={("deezer", "Discovery"): DISCOVERY[:1]}, tracks=DISCOVERY_TRACKS
    )
    run(report, fake)
    (finding,) = report.findings
    assert finding.kind == UNIDENTIFIED
    assert finding.details["reason"] == UNIDENTIFIED_OTHER_TRACKS

    # The user says it is this edition: the bonus track is left aside.
    choices = LibraryChoices(None)
    choices.choose_album("Daft Punk", "Discovery", "deezer", "1")
    report = check_library({MUSIC: [tmp_path]}, {})
    run(report, fake, choices=choices)
    (finding,) = report.findings
    assert [m["title"] for m in finding.details["missing"]] == ["Aerodynamic"]


def test_an_unknown_album_is_asked_and_none_of_these_is_kept(tmp_path):
    report = check(
        tmp_path, "Daft Punk/Homework/01 - Daftendirekt.flac", media_type=MUSIC
    )
    fake = Fake()
    run(report, fake)
    (finding,) = report.findings
    assert finding.details["reason"] == UNIDENTIFIED_UNKNOWN
    assert fake.calls == ["deezer", "musicbrainz"]

    choices = LibraryChoices(None)
    choices.choose_album("Daft Punk", "Homework", None, None)
    report = check_library({MUSIC: [tmp_path]}, {})
    fake = Fake()
    run(report, fake, choices=choices)
    assert report.findings == [] and fake.calls == []


def test_musicbrainz_when_deezer_does_not_know(tmp_path):
    report = check(
        tmp_path, "Air - Moon Safari/01 - La femme d'argent.mp3", media_type=MUSIC
    )
    fake = Fake(
        albums={
            ("musicbrainz", "Moon Safari"): [
                {"id": "mb1", "title": "Moon Safari", "artist": "Air", "tracks": 2}
            ]
        },
        tracks={
            "mb1": [
                {"disc": 1, "number": 1, "title": "La Femme d'argent"},
                {"disc": 1, "number": 2, "title": "Sexy Boy"},
            ]
        },
    )
    run(report, fake)
    (finding,) = found(report, MISSING_TRACKS)
    assert finding.details["source"] == "musicbrainz"


def test_a_quota_stops_the_media_type_and_keeps_the_rest(tmp_path):
    report = check(tmp_path, "Severance/Severance S02E01.mkv")
    write(tmp_path, "Air - Moon Safari/01 - Sexy Boy.mp3")
    report = check_library({TV: [tmp_path], MUSIC: [tmp_path]}, {})
    fake = severance_fake()
    fake.fail["deezer"] = APIRateLimitError("quota", "deezer")
    run(report, fake)
    assert report.online == {TV: ONLINE_DONE, MUSIC: ONLINE_QUOTA}
    assert found(report, MISSING_EPISODES)
    assert not report.complete
    assert report.to_dict()["online"][MUSIC] == ONLINE_QUOTA


def test_offline_and_without_key(tmp_path):
    report = check(tmp_path, "Severance/Severance S02E01.mkv")
    fake = severance_fake()
    fake.fail["find_series"] = APIConnectionError("down", "tmdb")
    run(report, fake)
    assert report.online == {TV: ONLINE_OFFLINE}

    report = check(tmp_path)
    fake = severance_fake()
    fake.missing.add(TV)
    run(report, fake)
    assert report.online == {TV: ONLINE_NO_KEY}
    assert fake.calls == []


def test_the_cache_spares_the_next_check(tmp_path):
    library = tmp_path / "library"
    report = check(library, "Severance/Severance S02E01.mkv")
    cache_file = tmp_path / "cache.json"
    run(report, severance_fake(), LookupCache(cache_file))
    assert cache_file.exists()

    fake = severance_fake()
    report = check_library({TV: [library]}, {})
    run(report, fake, LookupCache(cache_file))
    assert fake.calls == []
    assert found(report, MISSING_EPISODES)


def test_cache_entries_expire(tmp_path, monkeypatch):
    cache = LookupCache(tmp_path / "cache.json")
    cache.put("a", [1], days=1)
    assert cache.get("a") == (True, [1])
    real = __import__("time").time
    monkeypatch.setattr("sok.library.online.time.time", lambda: real() + 2 * 86400)
    assert cache.get("a") == (False, None)
    cache.save()
    assert LookupCache(tmp_path / "cache.json").get("a") == (False, None)


def test_choices_are_found_by_folder_name(tmp_path):
    choices = LibraryChoices(tmp_path / "choices.json")
    choices.choose_series("The Office (2005)", "2996")
    choices.save()
    again = LibraryChoices(tmp_path / "choices.json")
    assert again.series("the office 2005") == {"id": "2996"}
    assert again.series("The Office") is None
    (tmp_path / "broken.json").write_text("[")
    assert LibraryChoices(tmp_path / "broken.json").series("x") is None


def test_a_broken_cache_file_starts_empty(tmp_path):
    path = tmp_path / "cache.json"
    path.write_text("{broken")
    assert LookupCache(path).get("x") == (False, None)


def test_missing_volumes_between_those_held(tmp_path):
    report = check(
        tmp_path,
        "BD/Astérix/Astérix T01.cbz",
        "BD/Astérix/Astérix T02.cbz",
        "BD/Astérix/Astérix T05.cbz",
        "BD/One Piece/Tome 01.cbz",
        "BD/One Piece/Tome 03.cbz",
        "Romans/Frank Herbert - Dune (1965).epub",
        media_type=BOOKS,
    )
    volumes = {f.title: f.details["missing"] for f in found(report, MISSING_VOLUMES)}
    assert volumes == {"Astérix": [3, 4], "One Piece": [2]}


def test_a_chosen_series_is_looked_up_at_once(tmp_path):
    report = check(tmp_path, "The Office/The Office S01E02.mkv")
    fake = Fake(
        series={"The Office": OFFICE},
        info={"2316": {"status": "Ended", "seasons": {"1": 2}}},
        seasons={("2316", 1): episodes(2)},
    )
    run(report, fake)
    (finding,) = report.findings
    # Saved and read back, as the server keeps it between two requests.
    report = LibraryReport.from_dict(report.to_dict(items=True))
    choices = LibraryChoices(None)
    choices.choose_series("The Office", "2316")

    state = asyncio.run(
        check_item(report, finding.id, fake, LookupCache(None), choices, TODAY)
    )

    assert state == ONLINE_DONE
    (missing,) = report.findings
    assert missing.kind == MISSING_EPISODES
    assert [m["episode"] for m in missing.details["missing"]] == [1]


def test_a_refused_lookup_keeps_the_question(tmp_path):
    report = check(tmp_path, "The Office/The Office S01E02.mkv")
    fake = Fake(
        series={"The Office": OFFICE},
        info={"2316": {"status": "Ended", "seasons": {"1": 2}}},
    )
    run(report, fake)
    (finding,) = report.findings
    choices = LibraryChoices(None)
    choices.choose_series("The Office", "2316")
    fake.fail["series_info"] = APIRateLimitError("quota")

    state = asyncio.run(
        check_item(report, finding.id, fake, LookupCache(None), choices, TODAY)
    )

    assert state == ONLINE_QUOTA
    assert report.findings == [finding]
    with pytest.raises(LookupError):
        asyncio.run(check_item(report, "nope", fake, LookupCache(None), choices))


def test_a_report_reads_back_from_json(tmp_path):
    report = check(
        tmp_path,
        "Severance (2022)/Season 1/Severance S01E01.mkv",
        "Severance (2022)/Season 1/Severance S02E01.mkv",
    )
    report.online[TV] = ONLINE_DONE
    again = LibraryReport.from_dict(report.to_dict(items=True))
    assert again.to_dict(items=True) == report.to_dict(items=True)
    assert again.series == report.series
    assert "series" not in report.to_dict()
    first = report.findings[0]
    assert again.finding(first.id) == first
    assert again.finding("nope") is None


def test_a_finding_left_as_is_is_kept(tmp_path):
    choices = LibraryChoices(tmp_path / "choices.json")
    choices.leave("abc", "Heat (1995)")
    choices.save()
    again = LibraryChoices(tmp_path / "choices.json")
    assert again.is_left("abc")
    assert not again.is_left("def")
    again.show_again("abc")
    assert not again.is_left("abc")


def test_each_finding_gets_its_poster(tmp_path):
    movies, tv, books = tmp_path / "movies", tmp_path / "tv", tmp_path / "books"
    write(movies, "Heat (1995)/Heat (1995).mkv")
    write(movies, "Heat (1995)/heat.1995.1080p.bluray.mkv")
    write(books, "Frank Herbert/Frank Herbert - Dune.epub")
    write(books, "Frank Herbert/Frank Herbert - Dune (1965).epub")
    for n in (1, 2, 4):
        write(tv, f"Severance (2022)/Season 1/Severance S01E0{n}.mkv")
    report = check_library({MOVIES: [movies], TV: [tv], BOOKS: [books]}, {})
    fake = severance_fake()
    fake.info["95396"]["poster"] = "/severance.jpg"
    fake.posters = {
        ("Heat", 1995): "/heat.jpg",
        ("Frank Herbert", "Dune"): "https://covers/dune.jpg",
    }

    run(report, fake)

    posters = {(f.media_type, f.kind): f.details.get("poster") for f in report.findings}
    assert posters[MOVIES, "duplicate"] == "/heat.jpg"
    assert posters[TV, "missing_episodes"] == "/severance.jpg"
    assert posters[BOOKS, "duplicate"] == "https://covers/dune.jpg"
    # One lookup per movie and per book.
    assert fake.calls.count("movie_poster") == 1
    assert fake.calls.count("book_cover") == 1


class _BookSource:
    def __init__(self, answer):
        self.answer = answer

    async def search(self, query, content_type):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_a_failing_book_source_hands_over_to_the_next():
    from sok.library.online import ServiceLookup

    quota = APIRateLimitError("quota", "google_books")
    found = {"results": [{"title": "Dune", "image_url": "https://covers/dune.jpg"}]}
    lookup = ServiceLookup(
        {"google_books": _BookSource(quota), "openlibrary": _BookSource(found)}
    )
    assert asyncio.run(lookup.book_cover("Frank Herbert", "Dune")) == (
        "https://covers/dune.jpg"
    )
    # Every source failed: the error counts.
    alone = ServiceLookup({"google_books": _BookSource(quota)})
    with pytest.raises(APIRateLimitError):
        asyncio.run(alone.book_cover("Frank Herbert", "Dune"))


def test_a_stop_ends_the_other_lookups_before_it_goes_up():
    """The progress raises to stop the check: the lookups still running stop
    with it, so the worker never closes its loop under them."""
    import asyncio

    from sok.library import online

    class Stop(Exception):
        pass

    def progress(media_type, done, total):
        raise Stop()

    stopped = []

    async def look(item):
        if item == "fast":
            return None
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            stopped.append(item)
            raise

    async def run():
        with pytest.raises(Stop):
            await online._run_items(
                online._Run("tv", 2, progress), ["slow", "fast"], look
            )
        return [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]

    assert asyncio.run(run()) == []
    assert stopped == ["slow"]
