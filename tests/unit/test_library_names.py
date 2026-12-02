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
"""Whether a name of the library follows the name format of the settings."""

import pytest

from sok.library.names import FORMATS, follows_format, format_of
from sok.library.report import BOOKS, MOVIES, MUSIC, TV


def follows(media_type, *parts, fmt=None):
    _, default, optional = FORMATS[media_type]
    return follows_format(fmt or default, list(parts), optional)


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Heat (1995)", True),
        ("Heat", True),  # S.O.K leaves the year out when it has none
        ("heat.1995.1080p.BluRay.x264", False),
        ("Heat 1995 1080p", False),
        ("Heat.1995", False),
    ],
)
def test_movie_names(name, expected):
    assert follows(MOVIES, name) is expected


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Severance S01E02 Half Loop", True),
        ("Severance S01E02", True),  # no episode title
        ("The.Office.US.S02E03", False),
        ("Doctor Who 2x05", False),
        ("Severance - S01E02", False),  # a title never ends with a dash
    ],
)
def test_episode_names(name, expected):
    assert follows(TV, name) is expected


def test_track_names_check_the_album_folder_too():
    assert follows(MUSIC, "Daft Punk - Discovery", "01 - One More Time")
    assert follows(MUSIC, "Daft Punk - Discovery", "One More Time")  # no number
    assert not follows(MUSIC, "01 - One More Time")  # no album folder


def test_book_names_need_the_author():
    assert follows(BOOKS, "Frank Herbert - Dune (1965)")
    assert follows(BOOKS, "Frank Herbert - Dune")
    assert not follows(BOOKS, "Dune")


def test_formats_of_the_settings():
    fmt = "{title} - S{season:02}E{episode:02}"
    assert follows(TV, "Lost - S01E02", fmt=fmt)
    assert not follows(TV, "Lost S01E02", fmt=fmt)
    # A format with the quality accepts the release tags it puts.
    fmt = "{title} ({year}) [{quality}]"
    assert follows(MOVIES, "Heat (1995) [1080p]", fmt=fmt)
    assert follows(MOVIES, "Heat (1995)", fmt=fmt)


def test_format_of_falls_back_on_the_default():
    assert format_of(MOVIES, {}) == "{title} ({year})"
    assert format_of(MOVIES, {"movie_format": "  "}) == "{title} ({year})"
    assert format_of(MOVIES, {"movie_format": "{title} [{year}]"}) == "{title} [{year}]"


def test_a_broken_format_matches_nothing():
    assert not follows(MOVIES, "Heat (1995)", fmt="{title")
