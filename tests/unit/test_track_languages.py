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
"""The languages of the tracks inside the videos: read, guessed, written."""

import pytest

from sok.file_operations import track_languages
from sok.file_operations.track_languages import (
    AUDIO,
    SUBTITLES,
    Track,
    TrackLanguageError,
    audio_from_release,
    fill_languages,
    language_from_track_name,
    missing,
    original_language,
    plan_languages,
    read_tracks,
    release_words,
)


def audio(track_id, language=None, name=""):
    return Track(
        id=track_id, number=track_id + 1, kind=AUDIO, language=language, name=name
    )


def subtitle(track_id, language=None, name="", text=True):
    return Track(
        id=track_id,
        number=track_id + 1,
        kind=SUBTITLES,
        language=language,
        name=name,
        text=text,
        codec_id="S_TEXT/UTF8" if text else "S_HDMV/PGS",
    )


# ------------------------------------------------------------ Track names


@pytest.mark.parametrize(
    "name, kind, expected",
    [
        ("French AC3 5.1", AUDIO, "fr"),
        ("VFF 5.1", AUDIO, "fr"),
        ("FR AC3 5.1", AUDIO, "fr"),
        ("English SDH", SUBTITLES, "en"),
        ("Français", SUBTITLES, "fr"),
        ("Francais", SUBTITLES, "fr"),
        ("Portuguese (Brazil)", SUBTITLES, "pt-BR"),
        ("VOSTFR", SUBTITLES, "fr"),
        ("Commentary", AUDIO, None),
        ("", AUDIO, None),
        ("French / English", AUDIO, None),
    ],
)
def test_a_track_name_says_its_language_only_when_it_says_one(name, kind, expected):
    assert language_from_track_name(name, kind) == expected


def test_a_code_counts_in_a_short_track_name_only():
    assert language_from_track_name("Commentary: is it true, no doubt", AUDIO) is None
    assert language_from_track_name("ITA", AUDIO) == "it"


def test_an_original_version_track_gets_the_original_language():
    assert language_from_track_name("VO", AUDIO, original="ja") == "ja"
    assert language_from_track_name("Original", AUDIO, original="ja") == "ja"
    assert language_from_track_name("Original", AUDIO) is None


# ------------------------------------------------------------ Release names


def test_the_tags_of_a_release_come_after_its_year_or_episode():
    assert release_words("The.French.Dispatch.2021.1080p.mkv") == ["1080p"]
    assert release_words("Show.S01E02.GERMAN.720p.mkv") == ["german", "720p"]
    # Without a year, the words of the title are not tags.
    assert (
        release_words("The French Dispatch FRENCH.mkv", ["The French Dispatch"]) == []
    )


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("Dune.2021.TRUEFRENCH.1080p.mkv", "fr"),
        ("Dune.2021.VFF.1080p.mkv", "fr"),
        ("Dune.2021.GERMAN.DTS.mkv", "de"),
        ("Dune.2021.1080p.mkv", "en"),
        ("Dune.2021.VOSTFR.1080p.mkv", "en"),
        ("Dune.2021.MULTi.1080p.mkv", None),
        ("Dune.2021.FRENCH.GERMAN.mkv", None),
        ("The.French.Dispatch.2021.mkv", "en"),
    ],
)
def test_the_only_audio_track_gets_the_language_of_the_release(filename, expected):
    assert audio_from_release(filename, ["Dune"], "en") == expected


def test_without_an_original_language_no_tag_gives_nothing():
    assert audio_from_release("Dune.2021.1080p.mkv", ["Dune"], None) is None


@pytest.mark.parametrize(
    "code, expected",
    [
        ("en", "en"),
        ("eng", "en"),
        ("fre", "fr"),
        ("und", None),
        ("", None),
        (None, None),
    ],
)
def test_the_original_language_of_a_result_is_a_short_code(code, expected):
    assert original_language(code) == expected


# ------------------------------------------------------------ The plan


def test_the_plan_fills_only_what_it_is_sure_of():
    tracks = [audio(1, name="VFF"), audio(2), subtitle(3, name="English"), subtitle(4)]
    # Two audio tracks: the second keeps no language, no guess.
    assert plan_languages(tracks, "Dune.2021.MULTi.mkv", ["Dune"], "en") == {
        1: "fr",
        3: "en",
    }


def test_the_tracks_that_have_a_language_keep_it():
    tracks = [audio(1, "ger", name="French"), subtitle(2, "eng")]
    assert plan_languages(tracks, "Dune.2021.FRENCH.mkv", [], "en") == {}
    assert missing(tracks) == {"audio": 0, "subtitles": 0}


def test_an_only_audio_track_without_a_name_gets_the_release_language():
    tracks = [audio(1)]
    assert plan_languages(tracks, "Dune.2021.FRENCH.mkv", ["Dune"], "en") == {1: "fr"}
    assert plan_languages(tracks, "Dune.2021.mkv", ["Dune"], "en") == {1: "en"}


# ------------------------------------------------------------ mkvmerge


class FakeMkvToolNix:
    """mkvmerge --identify and mkvpropedit, on tracks kept per file."""

    def __init__(self, tracks, matroska=True):
        self.tracks = tracks
        self.matroska = matroska
        self.edits = []
        self.fail = False
        self.lose = False

    def run(self, args, **_kwargs):
        import json
        import subprocess

        if "--identify" in args:
            info = {
                "container": {
                    "recognized": True,
                    "supported": True,
                    "type": "Matroska" if self.matroska else "QuickTime/MP4",
                },
                "tracks": [{"id": 0, "type": "video", "properties": {"number": 1}}]
                + [
                    {
                        "id": t["id"],
                        "type": t["type"],
                        "properties": {
                            "number": t["id"] + 1,
                            "language": t.get("language", "und"),
                            "track_name": t.get("name"),
                            "text_subtitles": t.get("text", False),
                        },
                    }
                    for t in self.tracks
                ],
            }
            return subprocess.CompletedProcess(args, 0, json.dumps(info), "")
        if self.fail:
            return subprocess.CompletedProcess(args, 2, "Error: cannot write.\n", "")
        self.edits.append(args)
        for i, arg in enumerate(args):
            if arg == "--edit":
                number = int(args[i + 1].removeprefix("track:@"))
                language = args[i + 3].removeprefix("language=")
                for track in self.tracks:
                    if track["id"] + 1 == number and not self.lose:
                        track["language"] = language
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def mkvtoolnix(monkeypatch, tmp_path):
    def install(tracks, matroska=True):
        fake = FakeMkvToolNix(tracks, matroska)
        for name in ("mkvmerge", "mkvpropedit"):
            program = tmp_path / name
            program.write_text("")
        monkeypatch.setenv("SOK_MKVMERGE", str(tmp_path / "mkvmerge"))
        monkeypatch.setenv("SOK_MKVPROPEDIT", str(tmp_path / "mkvpropedit"))
        monkeypatch.setenv("SOK_MKVEXTRACT", str(tmp_path / "none"))
        monkeypatch.setattr(track_languages.subprocess, "run", fake.run)
        return fake

    return install


def test_the_tracks_are_read_with_their_language(mkvtoolnix, tmp_path):
    mkvtoolnix(
        [
            {"id": 1, "type": "audio", "language": "fre", "name": "VFF"},
            {"id": 2, "type": "subtitles", "text": True},
        ]
    )
    tracks = read_tracks(str(tmp_path / "Dune.mkv"))
    assert tracks == [
        Track(1, 2, AUDIO, "fre", "VFF", position=1),
        Track(2, 3, SUBTITLES, None, "", text=True, position=1),
    ]


def test_outside_an_mkv_a_track_has_no_number(mkvtoolnix, tmp_path):
    mkvtoolnix([{"id": 1, "type": "audio"}], matroska=False)
    assert read_tracks(str(tmp_path / "Dune.mp4"))[0].number is None


def test_without_mkvmerge_nothing_is_read(monkeypatch, tmp_path):
    monkeypatch.setenv("SOK_MKVMERGE", str(tmp_path / "missing"))
    assert read_tracks(str(tmp_path / "Dune.mkv")) is None


def test_the_languages_are_written_and_checked(mkvtoolnix, tmp_path):
    fake = mkvtoolnix(
        [
            {"id": 1, "type": "audio"},
            {"id": 2, "type": "subtitles", "name": "English SDH"},
        ]
    )
    video = str(tmp_path / "Dune.2021.FRENCH.mkv")
    assert fill_languages(video, ["Dune"], "en") == {
        "audio": ["fr"],
        "subtitles": ["en"],
    }
    assert fake.edits[0][-8:] == [
        "--edit",
        "track:@2",
        "--set",
        "language=fr",
        "--edit",
        "track:@3",
        "--set",
        "language=en",
    ]


def test_nothing_is_written_when_nothing_is_sure(mkvtoolnix, tmp_path):
    fake = mkvtoolnix([{"id": 1, "type": "audio"}, {"id": 2, "type": "audio"}])
    assert fill_languages(str(tmp_path / "Dune.2021.MULTi.mkv"), [], "en") == {}
    assert fake.edits == []


def test_only_an_mkv_is_written(mkvtoolnix, tmp_path):
    fake = mkvtoolnix([{"id": 1, "type": "audio"}], matroska=False)
    assert fill_languages(str(tmp_path / "Dune.2021.FRENCH.mp4"), [], "en") == {}
    assert fake.edits == []


def test_a_write_that_fails_raises(mkvtoolnix, tmp_path):
    fake = mkvtoolnix([{"id": 1, "type": "audio"}])
    fake.fail = True
    with pytest.raises(TrackLanguageError, match="cannot write"):
        fill_languages(str(tmp_path / "Dune.2021.FRENCH.mkv"), [], "en")


def test_a_write_that_does_not_hold_raises(mkvtoolnix, tmp_path):
    fake = mkvtoolnix([{"id": 1, "type": "audio"}])
    fake.lose = True
    with pytest.raises(TrackLanguageError, match="does not have them"):
        fill_languages(str(tmp_path / "Dune.2021.FRENCH.mkv"), [], "en")


def test_without_mkvpropedit_the_write_raises(mkvtoolnix, monkeypatch, tmp_path):
    mkvtoolnix([{"id": 1, "type": "audio"}])
    monkeypatch.setenv("SOK_MKVPROPEDIT", str(tmp_path / "missing"))
    with pytest.raises(TrackLanguageError, match="not installed"):
        fill_languages(str(tmp_path / "Dune.2021.FRENCH.mkv"), [], "en")


def test_a_text_subtitle_is_read_for_its_language(mkvtoolnix, monkeypatch, tmp_path):
    fake = mkvtoolnix([{"id": 1, "type": "subtitles", "text": True}])
    lines = [
        "I don't know what you mean by that, but I will try to understand.",
        "We have to leave before night falls over the city.",
        "Where did you put the car keys last night?",
    ]
    srt = "\n".join(
        f"{i + 1}\n00:00:{i % 60:02d},000 --> 00:00:{i % 60:02d},900\n{lines[i % 3]}\n"
        for i in range(60)
    )
    monkeypatch.setattr(
        track_languages,
        "_extract_texts",
        lambda path, tracks, timeout: {track.id: srt for track in tracks},
    )
    assert fill_languages(str(tmp_path / "Dune.2021.mkv"), [], "en") == {
        "subtitles": ["en"]
    }
    assert fake.tracks[0]["language"] == "en"


def test_a_track_kept_in_the_cache_reads_back_the_same():
    track = subtitle(3, "fre", name="Forced")
    assert Track.from_dict(track.to_dict()) == track


# ------------------------------------------------------------ Reasons and choices


def test_each_track_without_a_language_says_why():
    from sok.file_operations.track_languages import explain_languages

    tracks = [
        audio(1, name="VFF"),
        audio(2),
        subtitle(3),
        subtitle(4, text=False),
        subtitle(5, "eng"),
    ]
    assert explain_languages(tracks, "Dune.2021.MULTi.mkv", ["Dune"], "en") == {
        1: ("fr", "name"),
        2: (None, "several"),
        3: (None, "text"),
        4: (None, "picture"),
    }
    one = [audio(1)]
    assert explain_languages(one, "Dune.2021.MULTi.mkv", [], "en") == {
        1: (None, "multi")
    }
    assert explain_languages(one, "Dune.2021.FRENCH.mkv", [], "en") == {
        1: ("fr", "release")
    }
    assert explain_languages(one, "Dune.2021.mkv", [], "en") == {1: ("en", "original")}
    assert explain_languages(one, "Dune.2021.mkv", [], None) == {1: (None, "unknown")}


def test_the_tracks_have_their_place_among_their_kind(mkvtoolnix, tmp_path):
    mkvtoolnix(
        [
            {"id": 1, "type": "audio"},
            {"id": 2, "type": "subtitles"},
            {"id": 3, "type": "audio"},
        ]
    )
    tracks = read_tracks(str(tmp_path / "Dune.mkv"))
    assert [(t.kind, t.position) for t in tracks] == [
        (AUDIO, 1),
        (SUBTITLES, 1),
        (AUDIO, 2),
    ]


def test_a_choice_wins_over_the_guess_and_fills_what_was_unsure(mkvtoolnix, tmp_path):
    fake = mkvtoolnix(
        [
            {"id": 1, "type": "audio", "name": "VFF"},
            {"id": 2, "type": "audio"},
            {"id": 3, "type": "subtitles", "language": "eng"},
        ]
    )
    video = str(tmp_path / "Dune.2021.MULTi.mkv")
    written = fill_languages(video, [], "en", choices={("audio", 2): "ja"})
    assert written == {"audio": ["fr", "ja"]}
    # A track that has a language keeps it, whatever the choice.
    fill_languages(video, [], "en", choices={("subtitles", 1): "fr"})
    assert fake.tracks[2]["language"] == "eng"


def test_without_auto_only_the_choices_are_written(mkvtoolnix, tmp_path):
    mkvtoolnix([{"id": 1, "type": "audio", "name": "VFF"}, {"id": 2, "type": "audio"}])
    video = str(tmp_path / "Dune.2021.MULTi.mkv")
    assert fill_languages(video, choices={("audio", 2): "de"}, auto=False) == {
        "audio": ["de"]
    }
    assert fill_languages(video, auto=False) == {}
