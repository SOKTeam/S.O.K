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
"""The desktop sort writes the series into the comics, as its settings say."""

import zipfile

import pytest

from sok.file_operations import organize
from sok.file_operations.book_operations import BookFileOperations
from sok.media.books.comic import Comic
from sok.ui.workers.batch_worker import BatchOrganizeWorker

NAME = "Blacksad - T05 - Alors, tout tombe.cbz"


class FakeConfig:
    def __init__(self, **values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)


def comic():
    item = Comic.__new__(Comic)
    item.title, item.author, item.published_date = "Blacksad", "", "2021"
    return item


@pytest.mark.parametrize(
    "settings, written",
    [
        ({"book_write_series": True, "file_mode": "copy"}, True),
        ({"book_write_series": True, "file_mode": "link"}, False),
        ({"book_write_series": False, "file_mode": "copy"}, False),
    ],
)
def test_the_sort_writes_the_series_when_asked(
    tmp_path, monkeypatch, rename_history, settings, written
):
    config = FakeConfig(**settings)
    monkeypatch.setattr(organize, "get_config_manager", lambda: config)
    source = tmp_path / "in" / NAME
    source.parent.mkdir()
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("001.jpg", b"page")
    results = []
    worker = BatchOrganizeWorker(
        [(source, comic())],
        str(tmp_path / "out"),
        lambda **kwargs: BookFileOperations().organize_items_batch(
            comics_path="", **kwargs
        ),
        config=config,
    )
    worker.finished.connect(results.append)

    worker.execute()

    target = next((tmp_path / "out").rglob("*.cbz"))
    with zipfile.ZipFile(target) as archive:
        assert ("ComicInfo.xml" in archive.namelist()) is written
    assert results[0]["tags"] == (1 if written else 0)
