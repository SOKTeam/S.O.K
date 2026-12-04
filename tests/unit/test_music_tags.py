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
"""The tags S.O.K writes into the music tracks it sorts."""

import shutil
from pathlib import Path

import pytest
from mutagen import File

from sok.core.history import COPY, record
from sok.file_operations import album_tags, organize
from sok.file_operations.album_tags import (
    AlbumTagger,
    fetch_details,
    final_tags,
    match_track,
    wanted_fields,
)
from sok.file_operations.music_operations import MusicFileOperations
from sok.file_operations.music_tags import (
    COVER,
    Cover,
    TagsError,
    embed_url,
    plan_tags,
    read_tags,
    restore_tags,
    write_tags,
)
from sok.media.factory import create_media_item
from sok.media.music.album import Album
from sok.media.music.track import Track

FIXTURES = Path(__file__).parent.parent / "fixtures" / "audio"
FORMATS = ("mp3", "flac", "m4a", "ogg", "opus")
JPEG = Cover(b"\xff\xd8\xff\xe0" + b"0" * 64, "image/jpeg")

DETAILS = {
    "id": "5000a285",
    "source": "musicbrainz",
    "title": "Random Access Memories",
    "artist": "Daft Punk",
    "artist_id": "056e4f3e",
    "release_group_id": "aa997ea0",
    "release_date": "2013-05-17",
    "genres": ["Electronic", "Disco"],
    "poster_path": "https://coverartarchive.org/release/5000a285/front-500",
    "tracks": [
        {
            "disc": 1,
            "number": 1,
            "title": "Give Life Back to Music",
            "artist": "Daft Punk",
            "artist_id": "056e4f3e",
            "recording_id": "0c871a4a",
        },
        {
            "disc": 1,
            "number": 2,
            "title": "The Game of Love",
            "artist": "Daft Punk",
            "artist_id": "056e4f3e",
            "recording_id": "1b2c3d4e",
        },
    ],
}


def track(tmp_path, kind="mp3", name="track"):
    path = tmp_path / f"{name}.{kind}"
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / f"track.{kind}", path)
    return path


# ----------------------------------------------------------------- the plan


def test_only_the_empty_fields_are_filled():
    current = {"artist": "daft punk", "genre": "House"}
    wanted = {"artist": "Daft Punk", "album": "RAM", "genre": "Electronic"}

    assert plan_tags(current, wanted, replace=False) == {"album": "RAM"}


def test_replace_changes_the_fields_the_track_has():
    current = {"artist": "daft punk", "album": "RAM"}
    wanted = {"artist": "Daft Punk", "album": "RAM"}

    assert plan_tags(current, wanted, replace=True) == {"artist": "Daft Punk"}


def test_a_number_without_its_total_gets_the_total():
    assert plan_tags({"tracknumber": "5"}, {"tracknumber": "6/13"}, False) == {
        "tracknumber": "5/13"
    }
    assert plan_tags({"tracknumber": "5/13"}, {"tracknumber": "6/13"}, False) == {}
    assert plan_tags({"tracknumber": "5"}, {"tracknumber": "6/13"}, True) == {
        "tracknumber": "6/13"
    }


def test_a_full_date_of_the_same_year_is_kept():
    assert plan_tags({"date": "2013-05-17"}, {"date": "2013"}, True) == {}
    assert plan_tags({"date": "2012"}, {"date": "2013"}, True) == {"date": "2013"}


# ----------------------------------------------------------- the five formats


@pytest.mark.parametrize("kind", FORMATS)
def test_tags_are_written_then_put_back(tmp_path, kind):
    path = track(tmp_path, kind)
    wanted = {
        "artist": "Daft Punk",
        "album": "Random Access Memories",
        "title": "Give Life Back to Music",
        "tracknumber": "1/13",
        "discnumber": "1/1",
        "date": "2013",
        "genre": "Electronic",
        "musicbrainz_albumid": "5000a285",
    }

    written, before = write_tags(str(path), wanted, JPEG)
    after = read_tags(str(path))

    assert after.values == wanted
    assert after.cover
    assert COVER in written
    restore_tags(str(path), before)
    back = read_tags(str(path))
    assert back.values == {}
    assert not back.cover


@pytest.mark.parametrize("kind", ("flac", "opus"))
def test_a_field_s_o_k_does_not_know_is_never_touched(tmp_path, kind):
    path = track(tmp_path, kind)

    written, before = write_tags(str(path), {"title": "A"}, None)
    restore_tags(str(path), before)

    # The fixtures were made by ffmpeg, which wrote its name.
    assert File(str(path))["encoder"]


def test_vorbis_keeps_the_totals_in_their_own_fields(tmp_path):
    path = track(tmp_path, "flac")

    write_tags(str(path), {"tracknumber": "3/13"}, None)

    audio = File(str(path))
    assert audio["tracknumber"] == ["3"]
    assert audio["tracktotal"] == ["13"]
    assert read_tags(str(path)).values["tracknumber"] == "3/13"


def test_a_track_with_a_cover_keeps_it(tmp_path):
    path = track(tmp_path, "mp3")
    write_tags(str(path), {}, JPEG)

    written, _ = write_tags(str(path), {"title": "A"}, Cover(b"\x89PNG", "image/png"))

    assert written == ["title"]


def test_an_m4a_has_no_release_group(tmp_path):
    path = track(tmp_path, "m4a")

    written, _ = write_tags(
        str(path), {"album": "RAM", "musicbrainz_releasegroupid": "aa997ea0"}, None
    )

    assert written == ["album"]


def test_a_file_that_is_not_audio_cannot_be_tagged(tmp_path):
    path = tmp_path / "track.mp3"
    path.write_text("not audio")

    with pytest.raises(TagsError):
        write_tags(str(path), {"title": "A"}, None)


def test_the_cover_art_archive_serves_1200_px():
    assert embed_url("https://coverartarchive.org/release/x/front-500").endswith(
        "/front-1200"
    )
    assert embed_url("https://e-cdns-images.dzcdn.net/1000x1000.jpg").endswith(
        "1000x1000.jpg"
    )


# ------------------------------------------------------------ the album


def test_a_file_is_matched_by_its_title_else_its_number():
    tracks = DETAILS["tracks"]

    assert match_track(tracks, {"title": "the game of love"}, {}) is tracks[1]
    assert match_track(tracks, {"tracknumber": "1"}, {}) is tracks[0]
    assert match_track(tracks, {}, {"track_number": 2}) is tracks[1]
    assert match_track(tracks, {"tracknumber": "1", "discnumber": "2"}, {}) is None
    assert match_track(tracks, {}, {}) is None


def test_the_fields_of_a_track_of_musicbrainz():
    album = Album("Random Access Memories", "Daft Punk", 2013)

    fields = wanted_fields(album, DETAILS, {"tracknumber": "2"}, {})

    assert fields == {
        "albumartist": "Daft Punk",
        "album": "Random Access Memories",
        "date": "2013",
        "genre": "Electronic",
        "musicbrainz_albumid": "5000a285",
        "musicbrainz_albumartistid": "056e4f3e",
        "musicbrainz_releasegroupid": "aa997ea0",
        "title": "The Game of Love",
        "artist": "Daft Punk",
        "tracknumber": "2/2",
        "discnumber": "1/1",
        "musicbrainz_trackid": "1b2c3d4e",
        "musicbrainz_artistid": "056e4f3e",
    }


def test_a_file_matched_to_no_track_gets_the_album_only():
    album = Album("Random Access Memories", "Daft Punk", 2013)
    details = {**DETAILS, "source": "deezer"}

    fields = wanted_fields(album, details, {"title": "Bonus"}, {})

    assert "title" not in fields
    assert "tracknumber" not in fields
    assert "musicbrainz_albumid" not in fields
    assert fields["artist"] == "Daft Punk"


def test_a_single_track_gets_its_own_fields():
    single = Track("Get Lucky", "en", None, artist="Daft Punk", album="RAM")
    single.track_number = 8
    single.year = 2013

    assert wanted_fields(single, None, {}, {}) == {
        "title": "Get Lucky",
        "artist": "Daft Punk",
        "album": "RAM",
        "tracknumber": "8",
        "date": "2013",
    }


def test_an_album_keeps_the_id_of_its_service():
    item = create_media_item({"id": 302127, "title": "Discovery"}, "album", None)

    assert item.id == "302127"


def test_details_that_fail_leave_the_album_to_its_search_result():
    album, other = Album("RAM", "Daft Punk"), Album("Discovery", "Daft Punk")
    album.id, other.id = "1", "2"

    async def details(album_id):
        if album_id == "2":
            raise OSError("offline")
        return DETAILS

    import asyncio

    found = asyncio.run(fetch_details(details, [album, album, other]))

    assert found == {id(album): DETAILS}


# -------------------------------------------------------------- the sort


class FakeConfig:
    def __init__(self, **values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)


@pytest.fixture
def mode(monkeypatch):
    """Choose the file mode of the sorts."""

    def choose(file_mode):
        config = FakeConfig(file_mode=file_mode)
        monkeypatch.setattr(organize, "get_config_manager", lambda: config)

    choose("move")
    return choose


def sort_album(tmp_path, replace=False, cover=JPEG):
    """Sort two tracks of an album from tmp/in to tmp/out, writing tags."""
    first = track(tmp_path / "in", "flac", "01 - Give Life Back to Music")
    second = track(tmp_path / "in", "mp3", "02 - The Game of Love")
    album = Album("Random Access Memories", "Daft Punk", 2013)
    mappings = [(first, album), (second, album)]
    tagger = AlbumTagger(
        {id(album): DETAILS},
        replace,
        MusicFileOperations().extract_info_from_filename,
        cover_of=lambda url: cover,
    )
    with record("album") as journal:
        report = MusicFileOperations().organize_items_batch(
            mappings, str(tmp_path / "out")
        )
        tagger.write(report["moved"], {str(f): i for f, i in mappings}, journal)
    return journal, tagger, [Path(m["to"]) for m in report["moved"]]


def test_a_sort_writes_the_tags_and_keeps_what_they_were(
    tmp_path, rename_history, mode
):
    journal, tagger, targets = sort_album(tmp_path)

    values = read_tags(str(targets[1])).values
    assert values["title"] == "The Game of Love"
    assert values["tracknumber"] == "2/2"
    assert values["musicbrainz_trackid"] == "1b2c3d4e"
    move = rename_history.get(journal.operation_id).moves[0]
    assert "cover" in move.tags
    assert move.tags_before["album"] is None
    assert tagger.warnings == []


def test_undo_puts_the_old_tags_back(tmp_path, rename_history, mode):
    journal, _, _ = sort_album(tmp_path)

    rename_history.undo(journal.operation_id)

    back = read_tags(str(tmp_path / "in" / "02 - The Game of Love.mp3"))
    assert back.values == {}
    assert not back.cover


def test_undo_of_a_copy_with_tags_removes_the_copy(tmp_path, rename_history, mode):
    mode(COPY)
    journal, _, targets = sort_album(tmp_path)

    rename_history.undo(journal.operation_id)

    assert not targets[0].exists()
    assert (tmp_path / "in" / "01 - Give Life Back to Music.flac").exists()


def test_a_track_that_cannot_be_tagged_is_sorted_with_a_warning(
    tmp_path, rename_history, mode
):
    broken = tmp_path / "in" / "01 - Give Life Back to Music.mp3"
    broken.parent.mkdir(parents=True)
    broken.write_text("not audio")
    album = Album("Random Access Memories", "Daft Punk", 2013)
    tagger = AlbumTagger(
        {id(album): DETAILS},
        False,
        MusicFileOperations().extract_info_from_filename,
        cover_of=lambda url: None,
    )
    with record("album") as journal:
        report = MusicFileOperations().organize_items_batch(
            [(broken, album)], str(tmp_path / "out")
        )
        tagger.write(report["moved"], {str(broken): album}, journal)

    assert report["total_moved"] == 1
    assert tagger.warnings[0]["file"] == str(broken)
    assert rename_history.get(journal.operation_id).moves[0].tags_error


def test_the_cover_is_downloaded_once_per_album(tmp_path, rename_history, mode):
    asked = []

    def cover(url):
        asked.append(url)
        return JPEG

    first = track(tmp_path / "in", "flac", "01 - Give Life Back to Music")
    second = track(tmp_path / "in", "ogg", "02 - The Game of Love")
    album = Album("Random Access Memories", "Daft Punk", 2013)
    tagger = AlbumTagger({id(album): DETAILS}, False, lambda name: {}, cover_of=cover)
    with record("album") as journal:
        report = MusicFileOperations().organize_items_batch(
            [(first, album), (second, album)], str(tmp_path / "out")
        )
        tagger.write(report["moved"], {str(first): album, str(second): album}, journal)

    assert asked == [DETAILS["poster_path"]]


def test_the_default_cover_download_can_be_replaced(monkeypatch):
    monkeypatch.setattr(album_tags, "download_cover", lambda url: JPEG)
    album = Album("RAM", "Daft Punk")

    tagger = AlbumTagger({}, False, lambda name: {})

    assert tagger._cover(album, {"poster_path": "http://x/cover.jpg"}) is JPEG


# ------------------------------------------------------------------ the names


def sort_named(tmp_path, replace, title="give life back to music"):
    """Sort a track whose tags say title, its name following its tags."""
    source = track(tmp_path / "in", "flac", "01 - Give Life Back to Music")
    write_tags(str(source), {"title": title, "tracknumber": "1"}, None)
    album = Album("Random Access Memories", "Daft Punk", 2013)
    tagger = AlbumTagger(
        {id(album): DETAILS},
        replace,
        MusicFileOperations().extract_info_from_filename,
        cover_of=lambda url: None,
    )
    tagger.name_tracks([(source, album)])
    with record("album"):
        report = MusicFileOperations().organize_items_batch(
            [(source, album)], str(tmp_path / "out")
        )
    return Path(report["moved"][0]["to"])


def test_a_name_follows_the_title_its_tags_get(tmp_path, rename_history, mode):
    target = sort_named(tmp_path, replace=True)

    assert target.name == "01 - Give Life Back to Music.flac"


def test_a_name_keeps_the_title_its_tags_keep(tmp_path, rename_history, mode):
    target = sort_named(tmp_path, replace=False)

    assert target.name == "01 - give life back to music.flac"


def test_a_track_without_a_title_is_named_after_the_service(tmp_path):
    # No title in its tags; its name gives its number only.
    source = track(tmp_path, "flac", "01 - Track 1")
    album = Album("Random Access Memories", "Daft Punk", 2013)

    titles = final_tags(
        [str(source)],
        album,
        DETAILS,
        False,
        MusicFileOperations().extract_info_from_filename,
    )

    assert titles[str(source)] == {
        "title": "Give Life Back to Music",
        "tracknumber": "1/2",
    }
    album.final_tags = titles
    _, name = MusicFileOperations().batch_target(album, source, False)
    assert name == "01 - Give Life Back to Music.flac"


def test_without_final_tags_the_name_comes_from_the_tags(tmp_path):
    source = track(tmp_path, "flac", "01 - Give Life Back to Music")
    write_tags(str(source), {"title": "give life back to music"}, None)
    album = Album("Random Access Memories", "Daft Punk", 2013)

    _, name = MusicFileOperations().batch_target(album, source, False)

    assert name == "01 - give life back to music.flac"
