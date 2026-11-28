# ===----------------------------------------------------------------------=== #
#
# This source file is part of the S.O.K open source project
#
# Copyright (c) 2026 S.O.K Team
# Licensed under the MIT License
#
# See LICENSE for license information
#
# ===----------------------------------------------------------------------=== #
"""The information of a movie or an episode written inside its video."""

import json
import plistlib
import struct
import subprocess

import pytest
import requests
from mutagen.mp4 import MP4

from sok.file_operations import file_metadata
from sok.file_operations.file_metadata import (
    MetadataError,
    VideoInfo,
    download_cover,
    mkv_tags,
    write_metadata,
)

JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 100

MOVIE = VideoInfo(
    title="Dune",
    year=2021,
    date="2021-09-15",
    directors=["Denis Villeneuve"],
    genres=["Science Fiction", "Adventure"],
    summary="Paul Atreides & his family go to Arrakis.",
)
EPISODE = VideoInfo(
    title="Severance",
    series="Severance",
    season=1,
    episode=2,
    episode_title="Half Loop",
)


def _box(kind, payload):
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def small_mp4(path):
    """An MP4 mutagen reads: a file type, a movie header, some data."""
    mvhd = _box(
        b"mvhd",
        struct.pack(">B3xIIII", 0, 0, 0, 1000, 90_000)
        + struct.pack(">IH", 0x00010000, 0x0100)
        + b"\0" * 10
        + struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
        + b"\0" * 24
        + struct.pack(">I", 2),
    )
    path.write_bytes(
        _box(b"ftyp", b"isom" + struct.pack(">I", 512) + b"isomiso2mp41")
        + _box(b"moov", mvhd)
        + _box(b"mdat", b"\0" * 1000)
    )
    return path


def test_the_tags_of_a_movie():
    xml = mkv_tags(MOVIE)

    assert "<TargetTypeValue>50</TargetTypeValue>" in xml
    assert "<Name>TITLE</Name><String>Dune</String>" in xml
    assert "<Name>DATE_RELEASED</Name><String>2021-09-15</String>" in xml
    assert "<Name>DIRECTOR</Name><String>Denis Villeneuve</String>" in xml
    assert xml.count("<Name>GENRE</Name>") == 2
    assert "Paul Atreides &amp; his family" in xml


def test_the_tags_of_an_episode_have_the_series_the_season_and_the_episode():
    xml = mkv_tags(EPISODE)

    assert (
        "<TargetTypeValue>70</TargetTypeValue></Targets>"
        "<Simple><Name>TITLE</Name><String>Severance</String>"
    ) in xml
    assert (
        "<TargetTypeValue>60</TargetTypeValue></Targets>"
        "<Simple><Name>PART_NUMBER</Name><String>1</String>"
    ) in xml
    assert "<Name>TITLE</Name><String>Half Loop</String>" in xml
    assert "<Name>PART_NUMBER</Name><String>2</String>" in xml


def test_the_title_of_the_file():
    assert MOVIE.display_title() == "Dune"
    assert EPISODE.display_title() == "Severance - S01E02 - Half Loop"


def test_an_mp4_movie_gets_its_tags_and_its_poster(tmp_path):
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(JPEG)
    video = small_mp4(tmp_path / "Dune (2021).mp4")
    info = VideoInfo(**{**MOVIE.__dict__, "cover": str(cover)})

    written = write_metadata(str(video), info)

    assert written == ["title", "year", "director", "genres", "summary", "cover"]
    tags = MP4(video).tags
    assert tags["©nam"] == ["Dune"]
    assert tags["©day"] == ["2021-09-15"]
    assert tags["©gen"] == ["Science Fiction", "Adventure"]
    assert tags["ldes"] == [MOVIE.summary]
    assert tags["stik"] == [9]
    assert bytes(tags["covr"][0]) == JPEG
    movi = plistlib.loads(bytes(tags["----:com.apple.iTunes:iTunMOVI"][0]))
    assert movi == {"directors": [{"name": "Denis Villeneuve"}]}


def test_an_mp4_episode_gets_its_series_season_and_number(tmp_path):
    video = small_mp4(tmp_path / "Severance S01E02.m4v")

    assert write_metadata(str(video), EPISODE) == [
        "title",
        "season",
        "episode",
        "episode_title",
    ]
    tags = MP4(video).tags
    assert tags["©nam"] == ["Half Loop"]
    assert (tags["tvsh"], tags["tvsn"], tags["tves"]) == (["Severance"], [1], [2])
    assert tags["stik"] == [10]


def test_an_mp4_that_cannot_be_read_raises(tmp_path):
    video = tmp_path / "broken.mp4"
    video.write_bytes(b"not a video")

    with pytest.raises(MetadataError):
        write_metadata(str(video), MOVIE)
    assert video.read_bytes() == b"not a video"


def test_an_avi_gets_nothing(tmp_path):
    video = tmp_path / "Dune.avi"
    video.write_bytes(b"x")

    assert write_metadata(str(video), MOVIE) == []


class FakeMkvToolNix:
    """mkvmerge --identify and mkvpropedit on one MKV: the title, the global
    tags and the attachments written are kept."""

    def __init__(self) -> None:
        self.title = "Dune.2021.1080p-GRP"
        self.tags = ""
        self.attachments = ["cover.jpg"]
        self.commands = []
        self.ignore_title = False

    def run(self, args, **_kwargs):
        if "--identify" in args:
            info = {
                "container": {"properties": {"title": self.title}},
                "tracks": [{"type": "video"}, {"type": "audio"}],
                "attachments": [{"file_name": name} for name in self.attachments],
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(info), "")
        self.commands.append(args)
        for i, arg in enumerate(args):
            if arg == "--set" and not self.ignore_title:
                self.title = args[i + 1].removeprefix("title=")
            elif arg == "--tags":
                with open(args[i + 1].removeprefix("global:"), encoding="utf-8") as f:
                    self.tags = f.read()
            elif arg == "--delete-attachment":
                self.attachments.remove(args[i + 1].removeprefix("name:"))
            elif arg == "--attachment-name":
                self.attachments.append(args[i + 1])
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def mkvtoolnix(monkeypatch, tmp_path):
    fake = FakeMkvToolNix()
    for name in ("mkvmerge", "mkvpropedit"):
        (tmp_path / name).write_text("")
    monkeypatch.setenv("SOK_MKVMERGE", str(tmp_path / "mkvmerge"))
    monkeypatch.setenv("SOK_MKVPROPEDIT", str(tmp_path / "mkvpropedit"))
    monkeypatch.setattr(file_metadata.subprocess, "run", fake.run)
    return fake


def test_an_mkv_gets_its_title_tags_and_a_new_poster(tmp_path, mkvtoolnix):
    cover = tmp_path / "poster.jpg"
    cover.write_bytes(JPEG)
    video = tmp_path / "Dune (2021).mkv"
    video.write_bytes(b"x")

    written = write_metadata(
        str(video), VideoInfo(**{**MOVIE.__dict__, "cover": str(cover)})
    )

    assert written[-1] == "cover"
    assert mkvtoolnix.title == "Dune"
    assert "<Name>DIRECTOR</Name>" in mkvtoolnix.tags
    # The old poster made room for the new one.
    assert mkvtoolnix.attachments == ["cover.jpg"]
    command = mkvtoolnix.commands[0]
    assert command[command.index("--delete-attachment") + 1] == "name:cover.jpg"
    assert command[command.index("--add-attachment") + 1] == str(cover)


def test_an_mkv_that_does_not_read_as_written_raises(tmp_path, mkvtoolnix):
    mkvtoolnix.ignore_title = True
    video = tmp_path / "Dune (2021).mkv"
    video.write_bytes(b"x")

    with pytest.raises(MetadataError, match="title"):
        write_metadata(str(video), MOVIE)


def test_without_mkvpropedit_an_mkv_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("SOK_MKVPROPEDIT", str(tmp_path / "none"))
    video = tmp_path / "Dune (2021).mkv"
    video.write_bytes(b"x")

    with pytest.raises(MetadataError, match="mkvpropedit"):
        write_metadata(str(video), MOVIE)


class Answer:
    def __init__(self, content, status=200):
        self.content = content
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))


def test_the_poster_is_downloaded_at_the_size_of_a_cover(tmp_path, monkeypatch):
    urls = []

    def get(url, timeout):
        urls.append(url)
        return Answer(JPEG)

    monkeypatch.setattr(file_metadata.requests, "get", get)

    cover = download_cover("/dune.jpg", str(tmp_path))

    assert urls == ["https://image.tmdb.org/t/p/w780/dune.jpg"]
    assert cover is not None and cover.endswith(".jpg")
    assert open(cover, "rb").read() == JPEG


def test_a_poster_that_is_not_an_image_is_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(
        file_metadata.requests, "get", lambda url, timeout: Answer(b"<html>")
    )

    assert download_cover("/dune.jpg", str(tmp_path)) is None
    assert download_cover(None, str(tmp_path)) is None
