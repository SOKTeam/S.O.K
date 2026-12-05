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
"""The check of the library in the desktop app (sok.library.store)."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from sok.core import name_patterns
from sok.core.history import HistoryStore
from sok.library.flac_check import CHECKS_FILE
from sok.library.store import (
    FLAC,
    ONLINE,
    PURGE,
    READ,
    LibraryStore,
    Stopped,
    StoreError,
    desktop_roots,
)


class Fake:
    """Services that know two series named The Office."""

    def has(self, media_type):
        return True

    def has_tvdb(self):
        return False

    async def find_series(self, title):
        return [
            {"id": "2996", "name": "The Office", "original_name": "", "year": 2005},
            {"id": "2316", "name": "The Office", "original_name": "", "year": 2001},
        ]

    async def series_info(self, tmdb_id):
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
        return "/dune.jpg" if (title, year) == ("Dune", 2021) else None

    async def book_cover(self, author, title):
        return None


@pytest.fixture(autouse=True)
def no_user_patterns(monkeypatch):
    monkeypatch.setattr(name_patterns, "user_patterns", lambda kind: [])


@pytest.fixture
def folders(tmp_path):
    movies = tmp_path / "Movies"
    tv = tmp_path / "TV"
    movies.mkdir()
    (movies / "dune.2021.1080p.web.mkv").write_text("dune")
    (movies / "Old").mkdir()
    (movies / "Old" / ".DS_Store").write_text("x")
    office = tv / "The Office" / "Season 1"
    office.mkdir(parents=True)
    (office / "The Office S01E02.mkv").write_text("office")
    return {"movies": movies, "tv": tv}


@pytest.fixture
def settings(folders):
    return {
        "language": "en",
        "default_video_path": str(folders["movies"]),
        "default_series_path": str(folders["tv"]),
        "library_trash_days": 30,
        "library_check_at_launch": False,
    }


@pytest.fixture
def store(tmp_path, settings):
    data = tmp_path / "data"
    return LibraryStore(
        data,
        lambda: settings,
        services=Fake,
        history=HistoryStore(data / "history.json"),
    )


def run_check(store, **kwargs):
    phases = []
    asyncio.run(store.check(lambda **v: phases.append(v.get("phase")), **kwargs))
    return phases


def by_kind(summary):
    return {f["kind"]: f for f in summary["report"]["findings"]}


def test_the_roots_come_from_the_desktop_settings(settings, folders):
    roots = desktop_roots(settings)
    assert roots["movies"] == [str(folders["movies"])]
    assert roots["tv"] == [str(folders["tv"])]
    assert roots["music"] == []
    # TV shows go with the movies while their own folder is not set.
    del settings["default_series_path"]
    assert desktop_roots(settings)["tv"] == [str(folders["movies"])]


def test_a_check_keeps_its_report(store):
    assert store.summary() is None
    assert store.never_checked()

    phases = run_check(store)

    assert phases[0] == PURGE and READ in phases and phases[-1] == ONLINE
    summary = store.summary()
    found = by_kind(summary)
    assert set(found) == {"name_format", "empty_folder", "unidentified"}
    assert found["name_format"]["ready"] is True
    assert found["name_format"]["details"]["poster"] == "/dune.jpg"
    assert found["unidentified"]["ready"] is False
    assert summary["auto"] is False
    assert not store.never_checked()


def test_no_check_without_destination_folder(tmp_path):
    store = LibraryStore(tmp_path, lambda: {}, services=Fake)
    with pytest.raises(StoreError) as caught:
        run_check(store)
    assert caught.value.code == "no_destination"


def test_a_stopped_check_keeps_the_report_before(store):
    run_check(store)
    before = store.path.read_text()

    def stop(**values):
        if values.get("phase") == READ:
            raise Stopped()

    with pytest.raises(Stopped):
        asyncio.run(store.check(stop))
    assert store.path.read_text() == before


def test_fix_is_one_operation_of_the_history(store, folders):
    run_check(store)
    found = by_kind(store.summary())
    ids = [found["name_format"]["id"], found["empty_folder"]["id"], "gone"]

    result = store.fix(ids)

    assert sorted(result.fixed) == sorted(ids[:2])
    assert result.left == {"gone": "unknown"}
    assert (folders["movies"] / "Dune (2021).mkv").exists()
    assert not (folders["movies"] / "Old").exists()
    assert set(by_kind(store.summary())) == {"unidentified"}
    (operation,) = store._history.operations()
    assert operation.kind == "library"


def test_a_finding_left_as_is_is_not_fixed(store, folders):
    run_check(store)
    finding = by_kind(store.summary())["name_format"]

    store.leave(finding["id"])

    assert by_kind(store.summary())["name_format"]["left"] is True
    assert store.fix([finding["id"]]).left == {finding["id"]: "unknown"}
    assert (folders["movies"] / "dune.2021.1080p.web.mkv").exists()
    store.leave(finding["id"], left=False)
    assert by_kind(store.summary())["name_format"]["left"] is False
    with pytest.raises(StoreError):
        store.leave("nope")


def test_a_chosen_series_is_compared_at_once(store):
    run_check(store)
    finding = by_kind(store.summary())["unidentified"]

    assert asyncio.run(store.choose(finding["id"], 1)) == "done"

    found = by_kind(store.summary())
    assert "unidentified" not in found
    assert found["missing_episodes"]["details"]["poster"] == "/office.jpg"
    with pytest.raises(StoreError) as caught:
        asyncio.run(store.choose(found["name_format"]["id"], 0))
    assert caught.value.code == "not_unidentified"


def test_the_check_at_launch(store, settings):
    # Off by default.
    assert not store.due_at_launch()
    settings["library_check_at_launch"] = True
    assert store.due_at_launch()  # never checked
    run_check(store)
    assert not store.due_at_launch()
    stored = json.loads(store.path.read_text())
    stored["date"] = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    store.path.write_text(json.dumps(stored))
    assert store.due_at_launch()


def test_an_unreadable_report_counts_as_none(store):
    store.folder.mkdir(parents=True)
    store.path.write_text("{")
    assert store.summary() is None


def test_the_library_is_counted_again_after_a_rename(store, folders):
    assert store.counts() is None
    assert store.counts_due()

    found = store.count()

    assert found["counts"]["movies"] == 1
    assert found["counts"]["episodes"] == 1
    assert found["unavailable"] == []
    assert store.counts() == found
    assert not store.counts_due()
    # A fix is in the history: the counts are due again.
    run_check(store)
    finding = by_kind(store.summary())["name_format"]
    store.fix([finding["id"]])
    assert store.counts_due()


def test_an_unplugged_folder_is_unavailable_not_zero(store, settings, tmp_path):
    settings["default_music_path"] = str(tmp_path / "Unplugged")
    found = store.count()
    assert found["unavailable"] == ["music"]
    assert found["gone"] == [str(tmp_path / "Unplugged")]
    assert found["counts"]["movies"] == 1


def test_a_check_counts_the_library_too(store):
    run_check(store)
    assert store.counts()["counts"]["movies"] == 1
    assert not store.counts_due()


def _write_flac(path, cutoff_hz=None, seconds=4.0):
    """Music-like noise, its highs cut above cutoff_hz like an encoder does."""
    import numpy as np
    import soundfile as sf

    rate = 44100
    count = int(rate * seconds)
    spec = np.fft.rfft(np.random.default_rng(1).standard_normal(count))
    freqs = np.fft.rfftfreq(count, 1 / rate)
    spec /= 1 + freqs / 2000
    if cutoff_hz:
        spec[freqs > cutoff_hz] = 0
    out = np.fft.irfft(spec)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, 0.3 * out / np.abs(out).max(), rate, subtype="PCM_16")


@pytest.fixture
def music(tmp_path, settings):
    album = tmp_path / "Music" / "Air - Moon Safari"
    _write_flac(album / "01 - La femme d'argent.flac", cutoff_hz=16000)
    _write_flac(album / "02 - Sexy Boy.flac")
    settings["default_music_path"] = str(tmp_path / "Music")
    return album


def test_the_check_finds_suspect_flac_and_keeps_the_verdicts(store, music):
    phases = run_check(store)

    assert phases.index(READ) < phases.index(FLAC) < phases.index(ONLINE)
    found = by_kind(store.summary())
    suspect = found["suspect_flac"]
    assert suspect["title"] == "Air - Moon Safari"
    assert suspect["ready"] is False
    assert suspect["details"]["tracks"] == 2
    assert suspect["details"]["clue"] == "cut"
    assert [f["path"] for f in suspect["files"]] == [
        str(music / "01 - La femme d'argent.flac")
    ]
    kept = json.loads((store.folder / CHECKS_FILE).read_text())["files"]
    assert len(kept) == 2


def test_the_fake_flac_check_can_be_turned_off(store, music, settings):
    settings["find_suspect_flac"] = False
    phases = run_check(store)
    assert FLAC not in phases
    assert "suspect_flac" not in by_kind(store.summary())
    assert not (store.folder / CHECKS_FILE).exists()


def test_a_check_stopped_while_reading_flac_keeps_the_verdicts(store, music):
    def stop(**values):
        if values.get("phase") == FLAC and values.get("done"):
            raise Stopped()

    with pytest.raises(Stopped):
        asyncio.run(store.check(stop))
    kept = json.loads((store.folder / CHECKS_FILE).read_text())["files"]
    assert 1 <= len(kept) <= 2
