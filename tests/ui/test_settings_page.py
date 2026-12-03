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
import pytest

from sok.config import config_manager
from sok.config.config_manager import ConfigManager
from sok.ui.components.settings.formats_section import (
    MODELS,
    FormatsSection,
    allowed_variables,
    model_error,
)
from sok.ui.components.settings.layout import Choice, Switch
from sok.ui.components.settings.paths_section import PathsSection
from sok.ui.components.settings.preview import (
    _CLOSE,
    _OPEN,
    preview_folders,
    preview_parts,
)
from sok.config.config_manager import BOOK_FORMAT, SERIES_BOOK_FORMAT


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("SOK_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(config_manager, "load_dotenv", lambda *a, **k: None)
    return ConfigManager(tmp_path / "config.json")


def plain(parts):
    return [p.replace(_OPEN, "").replace(_CLOSE, "") for p in parts]


class TestModelError:
    def test_known_variables_are_accepted(self):
        movie = MODELS[0]
        assert model_error("{title} ({year}) {quality}", allowed_variables(movie)) == ""

    def test_series_numbers_without_a_key_are_accepted(self):
        series = next(m for m in MODELS if m.config_key == "video_format")
        assert (
            model_error("{title} {season_num}x{episode_num}", allowed_variables(series))
            == ""
        )

    def test_an_unknown_variable_is_refused(self):
        assert "{director}" in model_error("{title} {director}", ["title"])

    def test_an_open_brace_is_refused(self):
        assert model_error("{title", ["title"])

    def test_a_number_is_refused(self):
        assert model_error("{0}", ["title"])

    def test_an_empty_model_is_refused(self):
        assert model_error("  ", ["title"])


class TestPreviewParts:
    def test_movie_name_like_the_renaming(self):
        assert plain(preview_parts("movie_format", "{title} ({year})")) == [
            "Oppenheimer (2023).mkv"
        ]

    def test_filled_values_are_marked(self):
        assert preview_parts("movie_format", "{title}") == [
            f"{_OPEN}Oppenheimer{_CLOSE}.mkv"
        ]

    def test_music_slashes_make_folders(self):
        parts = plain(
            preview_parts("music_format", "{artist} - {album}/{track} - {title}")
        )
        assert parts == ["Daft Punk - Discovery", "01 - One More Time.flac"]

    def test_a_slash_in_a_movie_model_is_removed(self):
        assert plain(preview_parts("movie_format", "{title}/{year}")) == [
            "Oppenheimer2023.mkv"
        ]

    def test_a_model_without_values_gives_no_name(self):
        assert preview_parts("movie_format", "{episode}") == []

    def test_books_by_series_make_their_folders(self):
        parts = plain(preview_parts("book_format", SERIES_BOOK_FORMAT))
        assert parts == ["Frank Herbert", "Dune", "01 - Dune.epub"]
        assert preview_folders("book_format", SERIES_BOOK_FORMAT) == []

    def test_books_by_author_get_their_own_folder(self):
        assert plain(preview_folders("book_format", BOOK_FORMAT)) == [
            "Frank Herbert",
            "Frank Herbert - Dune (1965)",
        ]
        assert plain(preview_parts("book_format", BOOK_FORMAT)) == [
            "Frank Herbert - Dune (1965).epub"
        ]

    def test_a_comic_is_named_with_its_volume(self):
        model = "{series}/{series} - T{volume} - {title}"
        assert plain(preview_parts("comic_format", model)) == [
            "One Piece",
            "One Piece - T101 - Les stars entrent en scène.cbz",
        ]


@pytest.fixture
def formats(qtbot, config):
    section = FormatsSection(config)
    qtbot.addWidget(section)
    section.retranslate()
    return section


class TestFormatsSection:
    def test_every_model_is_a_line_with_its_value(self, formats, config):
        for model in MODELS:
            assert formats._rows[model.config_key].value.text() == config.get(
                model.config_key
            )

    def test_a_click_opens_the_line_and_its_field(self, formats, config):
        formats._toggle("book_format")

        assert formats._rows["book_format"].is_open()
        assert formats._input.text() == config.get("book_format")
        assert formats.current().config_key == "book_format"

    def test_opening_a_line_closes_the_other(self, formats):
        formats._toggle("book_format")
        formats._toggle("game_format")

        assert not formats._rows["book_format"].is_open()
        assert formats._rows["game_format"].is_open()

    def test_a_valid_model_is_saved_and_shown_on_its_line(self, formats, config):
        formats._toggle("movie_format")
        formats._input.setText("{title} [{year}]")
        formats._toggle("movie_format")  # closing saves

        assert config.get("movie_format") == "{title} [{year}]"
        assert formats._rows["movie_format"].value.text() == "{title} [{year}]"

    def test_an_invalid_model_is_not_saved(self, formats, config):
        before = config.get("movie_format")
        formats._toggle("movie_format")

        formats._input.setText("{title} {director}")
        formats._save()

        assert config.get("movie_format") == before
        assert not formats._error.isHidden()

    def test_the_layout_follows_the_book_model(self, formats, config):
        config.set("book_format", BOOK_FORMAT)
        formats.load()
        assert formats._layout.choice.value() == "author"

        formats._toggle("book_format")
        formats._input.setText("{author}/{title}")

        assert formats._layout.choice.value() == "series"

    def test_choosing_a_layout_saves_its_model(self, qtbot, formats, config):
        config.set("book_format", BOOK_FORMAT)
        formats.load()

        with qtbot.waitSignal(formats.model_changed) as signal:
            formats._layout.choice._click("series")

        assert config.get("book_format") == SERIES_BOOK_FORMAT
        assert formats._rows["book_format"].value.text() == SERIES_BOOK_FORMAT
        assert signal.args == ["book_format", SERIES_BOOK_FORMAT]

    def test_the_comic_model_accepts_its_variables(self, formats, config):
        formats._toggle("comic_format")
        formats._input.setText("{series}/{series_number} - {title}")
        formats._toggle("comic_format")

        assert config.get("comic_format") == "{series}/{series_number} - {title}"

    def test_a_variable_is_inserted_at_the_cursor(self, formats, config):
        formats._toggle("movie_format")
        formats._input.setText("{title} ")

        formats._insert("{quality}")

        assert config.get("movie_format") == "{title} {quality}"


class TestPathsSection:
    def test_series_show_they_follow_the_movies(self, qtbot, config, tmp_path):
        config.set("default_video_path", str(tmp_path))
        section = PathsSection(config)
        qtbot.addWidget(section)

        section.load()

        label = section._paths["default_series_path"]
        assert label.property("empty") == "true"
        assert section._paths["default_video_path"].toolTip() == str(tmp_path)

    def test_comics_show_they_follow_the_books(self, qtbot, config, tmp_path):
        config.set("default_books_path", str(tmp_path))
        section = PathsSection(config)
        qtbot.addWidget(section)

        section.load()

        label = section._paths["default_comics_path"]
        assert label.property("empty") == "true"
        assert label.toolTip() == ""


class TestWidgets:
    def test_switch_toggles_and_emits(self, qtbot):
        box = Switch()
        qtbot.addWidget(box)
        seen = []
        box.toggled.connect(seen.append)

        box.toggle()
        box.setChecked(True)

        assert box.isChecked()
        assert seen == [True]

    def test_choice_marks_one_key(self, qtbot):
        choice = Choice(["a", "b"])
        qtbot.addWidget(choice)
        seen = []
        choice.chosen.connect(seen.append)

        choice._click("b")
        choice._click("b")

        assert choice.value() == "b"
        assert seen == ["b"]
