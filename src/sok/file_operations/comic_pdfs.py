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
"""PDF files that are comics.

A PDF is a book by default: a comic in PDF looks like any other PDF from
its name. S.O.K reads whether its pages are only images (images_only), and
the user says "this is a comic" (or "this is a book") once per file: the
choice is kept in `comic-pdfs.json` in the data folder, for the desktop
app and the server alike.

A choice is found again by the name and the size of the file, not its
path: it holds when the file is sorted (the new name is added then, see
renamed) and when the library moves to another disk. Unlike the cache, it
never expires.
"""

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

from PyPDF2 import PdfReader
from PyPDF2.errors import PyPdfError

logger = logging.getLogger(__name__)

COMIC_PDFS_FILE = "comic-pdfs.json"

# The two answers of the user.
COMIC = "comic"
BOOK = "book"

PDF = ".pdf"

# Pages read to tell whether a PDF is only images: spread over the file.
SAMPLED_PAGES = 6
# A page with fewer letters than this has no text: a page number, a
# watermark, a few letters an OCR made up.
MAX_LETTERS = 40

PathLike = Union[str, Path]


def is_pdf(path: PathLike) -> bool:
    return Path(path).suffix.lower() == PDF


def _key(name: str, size: int) -> str:
    return f"{name.casefold()}|{size}"


class ComicPdfs:
    """The PDF files the user said are comics, or books, by name and size."""

    def __init__(self, path: Optional[Path]):
        """Read the choices. A missing or broken file means no choice yet.

        Args:
            path: The choices file, or None to keep them in memory only.
        """
        self.path = path
        self._lock = threading.Lock()
        self._choices: Dict[str, str] = {}
        if path is None:
            return
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                self._choices = {
                    k: v
                    for k, v in data.items()
                    if isinstance(k, str) and v in (COMIC, BOOK)
                }
        except (OSError, ValueError):
            pass

    def choice(self, path: PathLike) -> Optional[str]:
        """COMIC, BOOK, or None when the user said nothing of this file.

        Args:
            path: The file; with only its name (the file is not there), a
                choice made for a file of that name, whatever its size.
        """
        path = Path(path)
        if not is_pdf(path) or not self._choices:
            return None
        try:
            size = path.stat().st_size
        except OSError:
            prefix = path.name.casefold() + "|"
            return next(
                (v for k, v in self._choices.items() if k.startswith(prefix)), None
            )
        return self._choices.get(_key(path.name, size))

    def set(self, path: PathLike, choice: Optional[str]) -> None:
        """Keep what a PDF is: COMIC, BOOK, or None to forget it.

        Raises:
            ValueError: Not a PDF, or another choice.
            OSError: The file is not there.
        """
        path = Path(path)
        if not is_pdf(path) or choice not in (COMIC, BOOK, None):
            raise ValueError(f"not a PDF choice: {path.name}, {choice}")
        key = _key(path.name, path.stat().st_size)
        with self._lock:
            if choice is None:
                self._choices.pop(key, None)
            else:
                self._choices[key] = choice
            self._save()

    def renamed(self, old: PathLike, new: PathLike) -> None:
        """A sorted PDF keeps its choice under its new name; the old name
        stays, for the undo."""
        new = Path(new)
        if not self._choices or not is_pdf(new):
            return
        try:
            # A move, a copy or a link: the same bytes, the same size.
            size = new.stat().st_size
        except OSError:
            return
        choice = self._choices.get(_key(Path(old).name, size))
        if choice is None:
            return
        key = _key(new.name, size)
        with self._lock:
            if self._choices.get(key) != choice:
                self._choices[key] = choice
                self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._choices, handle, ensure_ascii=False, indent=1)
            os.replace(temp, self.path)
        except OSError as exc:
            logger.warning("Could not save %s: %s", self.path, exc)


_store: Optional[ComicPdfs] = None


def use_folder(folder: Optional[Path]) -> ComicPdfs:
    """Keep the choices in this data folder (the server's one); None keeps
    them in memory only. Returns the store."""
    global _store
    _store = ComicPdfs(folder / COMIC_PDFS_FILE if folder is not None else None)
    return _store


def comic_pdfs() -> ComicPdfs:
    """The choices of the data folder (data_dir()), read once."""
    if _store is None:
        from sok.config.config_manager import data_dir

        return use_folder(data_dir())
    return _store


def is_comic_pdf(path: PathLike) -> bool:
    """Whether the user said this PDF is a comic."""
    return is_pdf(path) and comic_pdfs().choice(path) == COMIC


# ------------------------------------------------------------- Images only

_read: Dict[Tuple[str, int, int], bool] = {}


def images_only(path: PathLike) -> bool:
    """Whether a PDF is only images: a scanned comic, most of the time.

    Up to SAMPLED_PAGES pages, spread over the file, are read: each must
    draw an image and have no text. A scan with a text layer (OCR) has
    text: it is not "only images" (the user can still say it is a comic).
    Read once per file and version (size, date).

    Returns:
        False for a PDF with text, without pages, locked or broken, and
        for any other file.
    """
    path = Path(path)
    if not is_pdf(path):
        return False
    try:
        stat = path.stat()
    except OSError:
        return False
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _read:
        _read[key] = _images_only(path)
    return _read[key]


def _images_only(path: Path) -> bool:
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            return False
        count = len(reader.pages)
        if not count:
            return False
        step = max(count / SAMPLED_PAGES, 1)
        indexes = sorted({min(int(i * step), count - 1) for i in range(SAMPLED_PAGES)})
        for index in indexes:
            page = reader.pages[index]
            if not _draws_image(page.get("/Resources")):
                return False
            text = page.extract_text() or ""
            if sum(c.isalpha() for c in text) >= MAX_LETTERS:
                return False
        return True
    except (
        PyPdfError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        logger.debug("Could not read %s: %s", path.name, exc)
        return False


def _draws_image(resources: Any, depth: int = 0) -> bool:
    """Whether page resources hold an image, or a form that holds one."""
    try:
        if resources is None or depth > 2:
            return False
        resources = resources.get_object()
        objects = resources.get("/XObject")
        if objects is None:
            return False
        objects = objects.get_object()
        for ref in objects.values():
            item = ref.get_object()
            subtype = item.get("/Subtype")
            if subtype == "/Image":
                return True
            if subtype == "/Form" and _draws_image(item.get("/Resources"), depth + 1):
                return True
    except (PyPdfError, AttributeError, KeyError, TypeError):
        return False
    return False


def waits_for_choice(path: PathLike) -> bool:
    """Whether a PDF waits for the user to say comic or book: it is only
    images, and they said nothing of it yet. It is not sorted by itself
    until then."""
    return is_pdf(path) and comic_pdfs().choice(path) is None and images_only(path)
