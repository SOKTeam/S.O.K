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
"""The tags of the music on the desktop: the scene, the settings, the
history."""

import shutil
from pathlib import Path

import pytest

from sok.core.batch import STATUS_READY, BatchMatch
from sok.core.history import LINK, MOVE, Move
from sok.file_operations.album_tags import TrackPreview
from sok.file_operations.music_tags import TrackTags, write_tags
from sok.ui.components.organize.tags_table import TagsTable, completed, tag_rows
from sok.ui.components.organize.track_list import TrackList
from sok.ui.components.settings.music_section import MusicSection
from sok.ui.pages.history_page import tags_fields
from sok.ui.pages.music_page import MusicPage

FIXTURES = Path(__file__).parent.parent / "fixtures" / "audio"

DETAILS = {
    "id": "302127",
    "source": "deezer",
    "title": "Discovery",
    "artist": "Daft Punk",
    "release_date": "2001-03-12",
    "genres": ["Electro"],
    "poster_path": "https://cdn/discovery.jpg",
    "tracks": [
        {"disc": 1, "number": 1, "title": "One More Time", "artist": "Daft Punk"},
        {"disc": 1, "number": 2, "title": "Aerodynamic", "artist": "Daft Punk"},
        {"disc": 1, "number": 3, "title": "Digital Love", "artist": "Daft Punk"},
    ],
}


class FakeConfig:
    def __init__(self, **values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)

    def set(self, key, value):
        self._values[key] = value


@pytest.fixture(autouse=True)
def english(monkeypatch):
    from sok.ui import i18n

    monkeypatch.setattr(i18n._translator_instance, "_translations", {})
    monkeypatch.setattr(i18n._translator_instance, "_loaded", True)


def preview(values=None, changes=None, cover=False, had_cover=False):
    return TrackPreview(
        "x.flac", TrackTags(values or {}, had_cover), changes or {}, cover
    )


# ------------------------------------------------------------------ the rows


def test_a_field_kept_repeats_its_value_faint():
    rows = tag_rows(
        [preview({"artist": "Daft Punk"}), preview({"artist": "Daft Punk"})]
    )

    assert rows[0] == ("Artist", "Daft Punk", "Daft Punk", False)


def test_a_field_written_is_in_ink():
    rows = dict(
        (label, rest)
        for label, *rest in tag_rows(
            [
                preview({}, {"album": "Discovery"}),
                preview({}, {"album": "Discovery"}),
            ]
        )
    )

    assert rows["Album"] == ["—", "Discovery", True]


def test_the_numbers_show_their_range_and_totals():
    rows = dict(
        (label, rest)
        for label, *rest in tag_rows(
            [
                preview({"tracknumber": "1"}, {"tracknumber": "1/2"}),
                preview({"tracknumber": "2"}, {"tracknumber": "2/2"}),
            ]
        )
    )

    assert rows["Track"] == ["1 to 2, no total", "1/2 to 2/2", True]


def test_titles_replaced_count_the_ones_fixed():
    rows = dict(
        (label, rest)
        for label, *rest in tag_rows(
            [
                preview({"title": "one more time"}, {"title": "One More Time"}),
                preview({"title": "Aerodynamic"}),
                preview({}, {"title": "Digital Love"}),
            ]
        )
    )

    assert rows["Title"] == ["2 of 3", "1 fixed", True]


def test_the_cover_and_the_identifiers():
    rows = dict(
        (label, rest)
        for label, *rest in tag_rows(
            [preview({}, {"musicbrainz_albumid": "x"}, cover=True)]
        )
    )

    assert rows["Cover"] == ["none", "the album's", True]
    assert rows["MusicBrainz"] == ["—", "identifiers", True]


def test_the_tracks_completed():
    previews = [preview({}, {"album": "A"}), preview({}, {}, cover=True), preview()]

    assert completed(previews) == 2


# ------------------------------------------------------------------ the scene


def album_page(qtbot, tmp_path, monkeypatch, **settings):
    from sok.ui.pages import music_page

    config = FakeConfig(**{"language": "en", "file_mode": MOVE, **settings})
    monkeypatch.setattr(music_page, "get_config_manager", lambda: config)
    folder = tmp_path / "dl" / "Daft Punk - Discovery (2001)"
    folder.mkdir(parents=True)
    files = []
    for name in ("01 - One More Time", "02 - Aerodynamic", "03 - Digital Love"):
        path = folder / f"{name}.flac"
        shutil.copy(FIXTURES / "track.flac", path)
        files.append(path)
    write_tags(str(files[0]), {"artist": "Daft Punk"}, None)
    page = MusicPage()
    qtbot.addWidget(page)
    page._search_runner.run = lambda *args, **kwargs: None
    asked = []
    page._details_runner.run = lambda worker, done, failed: asked.append(done)
    page._list.add_files(files)
    candidate = {"id": "302127", "title": "Discovery", "artist": "Daft Punk"}
    page._on_batch_search_done(
        [BatchMatch(files, "Discovery", 2001, [candidate], 0, STATUS_READY)]
    )
    (entry,) = page._list.entries()
    page._list.set_current(entry.key)
    return page, entry, asked


def test_the_scene_shows_the_tags_once_the_details_are_there(
    qtbot, tmp_path, monkeypatch
):
    page, entry, asked = album_page(qtbot, tmp_path, monkeypatch, music_write_tags=True)
    page._show_scene(entry.key)
    assert len(asked) == 1

    asked[0](DETAILS)

    table = page._scene._extra
    assert isinstance(table, TagsTable)
    rows = {label: rest for label, *rest in table.rows()}
    assert rows["Title"] == ["—", "3 of 3", True]
    assert rows["Artist"] == ["1 of 3", "Daft Punk", True]
    assert rows["Genre"] == ["—", "Electro", True]
    # Asked once per album.
    page._show_scene(entry.key)
    assert len(asked) == 1


def test_off_the_scene_lists_the_tracks(qtbot, tmp_path, monkeypatch):
    page, entry, asked = album_page(qtbot, tmp_path, monkeypatch)
    page._show_scene(entry.key)

    assert isinstance(page._scene._extra, TrackList)
    assert asked == []


def test_with_hard_links_the_scene_lists_the_tracks(qtbot, tmp_path, monkeypatch):
    page, entry, asked = album_page(
        qtbot, tmp_path, monkeypatch, music_write_tags=True, file_mode=LINK
    )
    page._show_scene(entry.key)

    assert isinstance(page._scene._extra, TrackList)
    assert asked == []


# --------------------------------------------------------------- the settings


def test_the_tag_switches_are_greyed_with_hard_links(qtbot):
    config = FakeConfig(music_write_tags=True, file_mode=MOVE)
    section = MusicSection(config)
    qtbot.addWidget(section)
    section.retranslate()

    assert section._replace.box.isEnabled()
    section.follow_mode(LINK)
    assert not section._tags.box.isEnabled()
    assert not section._replace.box.isEnabled()
    assert section._tags_hint.text().startswith("Not with hard links")
    section.follow_mode(MOVE)
    assert section._tags.box.isEnabled()


def test_replace_needs_the_tags(qtbot):
    config = FakeConfig(file_mode=MOVE)
    section = MusicSection(config)
    qtbot.addWidget(section)
    section.retranslate()

    assert not section._replace.box.isEnabled()
    section._tags.box.setChecked(True)
    assert config.get("music_write_tags") is True
    assert section._replace.box.isEnabled()


# ---------------------------------------------------------------- the history


def test_the_history_counts_the_tracks_written():
    moves = [
        Move("a", "b", None, tags=["title"]),
        Move("c", "d", None, tags=["title", "cover"]),
        Move("e", "f", None, tags_error="read-only"),
    ]

    assert tags_fields(moves) == [
        ("Information written", "2 tracks · 1 without"),
        ("Old information", "put back by Undo"),
    ]
    assert tags_fields([Move("a", "b", None)]) == []
    # A copy leaves its original as it was.
    copies = [Move("a", "b", None, mode="copy", tags=["title"])]
    assert tags_fields(copies) == [("Information written", "1 track")]
