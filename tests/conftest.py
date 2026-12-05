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

from sok.core import history


@pytest.fixture
def books_by_author(monkeypatch):
    """Books in a folder of their own (Author/Author - Title (Year)/), the
    format of an install with saved settings; a new install files them by
    series."""
    from sok.config.config_manager import BOOK_FORMAT, get_config_manager

    monkeypatch.setattr(get_config_manager().config, "book_format", BOOK_FORMAT)


@pytest.fixture(autouse=True)
def comic_pdfs_store(tmp_path):
    """The PDF files said to be comics, of each test: never the user's."""
    from sok.file_operations import comic_pdfs

    store = comic_pdfs.use_folder(tmp_path / "comic-pdfs")
    yield store
    comic_pdfs._store = None


@pytest.fixture
def make_pdf():
    """Write a small real PDF: make_pdf(path, pages=3, text=None, image=True)."""
    return _make_pdf


def _make_pdf(path, pages=3, text=None, image=True):
    """A small real PDF: each page draws a grey image and, with text, a line
    of it."""
    objects = []

    def add(body):
        objects.append(body)
        return len(objects)

    catalog = add(None)
    tree = add(None)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    img = add(
        b"<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray"
        b" /BitsPerComponent 8 /Length 1 >>\nstream\n\x80\nendstream"
    )
    kids = []
    for _ in range(pages):
        ops = b""
        if image:
            ops += b"q 500 0 0 700 0 0 cm /Im0 Do Q\n"
        if text:
            ops += b"BT /F1 12 Tf 20 20 Td (" + text.encode() + b") Tj ET\n"
        content = add(b"<< /Length %d >>\nstream\n" % len(ops) + ops + b"\nendstream")
        res = b"<< /Font << /F1 %d 0 R >>" % font
        if image:
            res += b" /XObject << /Im0 %d 0 R >>" % img
        res += b" >>"
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 500 700] /Resources "
                % tree
                + res
                + b" /Contents %d 0 R >>" % content
            )
        )
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % tree
    objects[tree - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % k for k in kids),
        len(kids),
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        catalog,
        xref,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return path


@pytest.fixture(scope="session", autouse=True)
def flac_folder(tmp_path_factory):
    """The fake FLAC verdicts of the Music screen, in a folder of the tests
    for the whole session: a page of an earlier test may still read sound
    after its test ended. Never the user's data folder."""
    from sok.ui.pages import music_page

    folder = tmp_path_factory.mktemp("flac-data")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(music_page, "data_dir", lambda: folder)
        yield folder


@pytest.fixture(autouse=True)
def flac_checks(tmp_path, monkeypatch):
    """The fake FLAC verdicts of each test, in its own folder; the Music
    pages of the test stop reading sound when it ends, as the app does when
    it closes, so that none is destroyed while its thread runs."""
    from sok.library import flac_check
    from sok.ui.pages import music_page

    monkeypatch.setattr(flac_check, "_SHARED", {})
    monkeypatch.setattr(music_page, "data_dir", lambda: tmp_path / "data")
    pages = []
    real_init = music_page.MusicPage.__init__

    def init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        pages.append(self)

    monkeypatch.setattr(music_page.MusicPage, "__init__", init)
    yield
    for page in pages:
        try:
            page.stop_workers()
        except RuntimeError:  # already deleted by Qt
            pass


@pytest.fixture(autouse=True)
def rename_history(tmp_path, monkeypatch):
    """A rename history of its own for each test, never the user's one."""
    store = history.HistoryStore(tmp_path / "history.json")
    monkeypatch.setattr(history, "_history", store)
    return store


class FakeMkvmerge:
    """mkvmerge of MKVToolNix without the program: subprocess.run of
    remux.py answers as it would. The MKV is a copy of the original.

    fail: the conversion stops with an error; tracks / duration: what the
    MKV made has (the original: a video and an audio track, 100 s);
    source_duration: what source_duration() reads of the original.
    """

    SOURCE_TRACKS = ["video", "audio"]
    DURATION = 100_000_000_000

    def __init__(self) -> None:
        self.fail = False
        self.tracks = list(self.SOURCE_TRACKS)
        self.duration = self.DURATION
        self.source_duration = self.DURATION
        self.outputs = set()
        self.conversions = []

    def run(self, args, **_kwargs):
        import shutil
        import subprocess

        if "--identify" in args:
            path = args[-1]
            if path in self.outputs:
                kind, tracks, duration = "Matroska", self.tracks, self.duration
            else:
                kind, tracks, duration = (
                    "QuickTime/MP4",
                    self.SOURCE_TRACKS,
                    self.DURATION,
                )
            info = {
                "container": {
                    "recognized": True,
                    "supported": True,
                    "type": kind,
                    "properties": {"duration": duration},
                },
                "tracks": [{"id": i, "type": t} for i, t in enumerate(tracks)],
            }
            import json

            return subprocess.CompletedProcess(args, 0, json.dumps(info), "")
        output = args[args.index("--output") + 1]
        source = args[-1]
        if self.fail:
            return subprocess.CompletedProcess(
                args, 2, "Error: The file could not be read.\n", ""
            )
        shutil.copyfile(source, output)
        self.outputs.add(output)
        self.conversions.append((source, output))
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def fake_mkvmerge(monkeypatch, tmp_path):
    """mkvmerge installed, answering as FakeMkvmerge."""
    from sok.file_operations import remux

    fake = FakeMkvmerge()
    program = tmp_path / "mkvmerge"
    program.write_text("")
    monkeypatch.setenv("SOK_MKVMERGE", str(program))
    monkeypatch.setattr(remux.subprocess, "run", fake.run)
    monkeypatch.setattr(remux, "source_duration", lambda path: fake.source_duration)
    return fake
