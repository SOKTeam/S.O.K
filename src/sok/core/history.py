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
"""Rename history: what each rename did, and how to undo it.

A rename runs inside record(): the file operations report each move
(move_file), each folder they create (make_folders) and each poster they
save to the active Journal. At the end, the journal becomes an Operation of
the HistoryStore, saved in history.json next to the settings.

Undoing puts the files back where they were, but never replaces a file: a
file moved or deleted since, or an old place taken by another file, is
skipped. A hard link or a copy is deleted when its source is still there. The .backup kept for a replaced file is put back, the posters the
rename saved are deleted once all their files are back, and the folders it
created are removed when they are empty.
"""

import json
import logging
import os
import shutil
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)

# Operations kept; older ones are dropped.
MAX_OPERATIONS = 100

# How a file reached its new place (Move.mode).
MOVE = "move"
# A hard link: the source stays where it was.
LINK = "link"
COPY = "copy"
FILE_MODES = (MOVE, LINK, COPY)

# Why a file was not put back (UndoReport.skipped).
MISSING = "missing"
OCCUPIED = "occupied"
FAILED = "failed"


@dataclass
class Move:
    """One file of a rename: where it was, where it went."""

    source: str
    target: str
    # The file it replaced, kept as "<target>.backup".
    backup: Optional[str] = None
    undone: bool = False
    # New path of the file it goes with (the video of a subtitle).
    follows: Optional[str] = None
    mode: str = MOVE
    # Converted to MKV on the way (remux.py): the target is a new file.
    converted: bool = False
    # The track languages written into the target (track_languages.py), per
    # kind: {"audio": ["fr"]}; and why they could not be, if so. Undoing
    # keeps them.
    languages: Optional[Dict[str, List[str]]] = None
    languages_error: Optional[str] = None
    # The information written into the target (file_metadata.py): the
    # fields, ["title", "year", "cover"]; and why it could not be, if so.
    # Undoing keeps it.
    metadata: Optional[List[str]] = None
    metadata_error: Optional[str] = None
    # The tags written into a music track (music_tags.py): the fields,
    # ["title", "cover"]; what they were before (None: absent), which
    # undoing puts back; and why they could not be written, if so. For a
    # book or a comic (book_sheets.py): the fields of its sheet, and before
    # {"entry", "sheet"}, the sheet it had.
    tags: Optional[List[str]] = None
    tags_before: Optional[Dict[str, Optional[str]]] = None
    tags_error: Optional[str] = None
    # The date the S.O.K trash was emptied of the target (library check): it
    # can no longer be put back.
    purged: Optional[str] = None


@dataclass
class Artwork:
    """A poster or cover saved by a rename, and the files it belongs to."""

    path: str
    files: List[str]
    removed: bool = False


@dataclass
class Operation:
    """One rename: all the files of one click on "Rename all"."""

    id: str
    date: str
    kind: str
    moves: List[Move] = field(default_factory=list)
    folders: List[str] = field(default_factory=list)
    artwork: List[Artwork] = field(default_factory=list)
    # Empty folders the operation removed (library check): undoing makes
    # them again.
    removed_folders: List[str] = field(default_factory=list)

    # True once the removed folders were made again.
    folders_back: bool = False

    @property
    def undone(self) -> bool:
        """True when every file was put back (and every removed folder made)."""
        return all(move.undone for move in self.moves) and (
            self.folders_back or not self.removed_folders
        )

    @property
    def partly_undone(self) -> bool:
        """True when some files, but not all, were put back."""
        return any(move.undone for move in self.moves) and not self.undone

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Operation":
        return cls(
            id=data["id"],
            date=data["date"],
            kind=data.get("kind", ""),
            moves=[Move(**move) for move in data.get("moves", [])],
            folders=list(data.get("folders", [])),
            artwork=[Artwork(**art) for art in data.get("artwork", [])],
            removed_folders=list(data.get("removed_folders", [])),
            folders_back=bool(data.get("folders_back", False)),
        )


@dataclass
class UndoReport:
    """What an undo did: the files put back and the files left in place."""

    restored: List[Move] = field(default_factory=list)
    # (move, MISSING / OCCUPIED / FAILED)
    skipped: List[tuple] = field(default_factory=list)


class Journal:
    """What a rename does, reported by the file operations as it goes."""

    def __init__(self) -> None:
        self.moves: List[Move] = []
        self.folders: List[str] = []
        self.artwork: List[Artwork] = []
        self.removed_folders: List[str] = []
        # Id of the Operation saved at the end of record(), if any.
        self.operation_id: Optional[str] = None

    def moved(
        self,
        source: str,
        target: str,
        backup: Optional[str],
        follows: Optional[str] = None,
        mode: str = MOVE,
        converted: bool = False,
    ) -> None:
        self.moves.append(
            Move(
                str(source),
                str(target),
                backup,
                follows=follows and str(follows),
                mode=mode,
                converted=converted,
            )
        )

    def created_folders(self, folders: List[str]) -> None:
        self.folders.extend(str(folder) for folder in folders)

    def saved_artwork(self, path: str, files: List[str]) -> None:
        self.artwork.append(Artwork(str(path), [str(f) for f in files]))

    def removed_folder(self, folder: str) -> None:
        self.removed_folders.append(str(folder))


def content_kind(media_item: Any) -> str:
    """The kind of an operation: the ContentType value of its item."""
    content_type = getattr(media_item, "content_type", None)
    return getattr(content_type, "value", "") or ""


_journal: ContextVar[Optional[Journal]] = ContextVar("rename_journal", default=None)


def current_journal() -> Optional[Journal]:
    """The journal of the rename running in this thread, if any."""
    return _journal.get()


@contextmanager
def record(kind: str, store: Optional["HistoryStore"] = None) -> Iterator[Journal]:
    """Record the rename run in the block as one operation of the history.

    Args:
        kind: What was renamed, a ContentType value such as "movie".
        store: The history to add it to (get_history() by default).

    Yields:
        The journal; its operation_id is set at the end when files moved.
    """
    journal = Journal()
    token = _journal.set(journal)
    try:
        yield journal
    finally:
        _journal.reset(token)
        if journal.moves or journal.removed_folders:
            operation = Operation(
                id=uuid.uuid4().hex,
                date=datetime.now().isoformat(timespec="seconds"),
                kind=kind,
                moves=journal.moves,
                folders=journal.folders,
                artwork=journal.artwork,
                removed_folders=journal.removed_folders,
            )
            (store or get_history()).add(operation)
            journal.operation_id = operation.id


class HistoryStore:
    """The operations of the history, newest first, saved in a JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._operations: List[Operation] = self._load()

    def _load(self) -> List[Operation]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [Operation.from_dict(op) for op in data.get("operations", [])]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Unreadable rename history %s: %s", self.path, exc)
            return []

    def _save(self) -> None:
        data = {"operations": [asdict(op) for op in self._operations]}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            partial = self.path.with_name(self.path.name + ".part")
            partial.write_text(
                json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(partial, self.path)
        except OSError as exc:
            logger.warning("Could not save the rename history: %s", exc)

    def operations(self) -> List[Operation]:
        """The operations, newest first."""
        with self._lock:
            return list(self._operations)

    def get(self, operation_id: str) -> Optional[Operation]:
        with self._lock:
            return next((op for op in self._operations if op.id == operation_id), None)

    def add(self, operation: Operation) -> None:
        """Add an operation, dropping the oldest beyond MAX_OPERATIONS."""
        with self._lock:
            self._operations.insert(0, operation)
            del self._operations[MAX_OPERATIONS:]
            self._save()

    def mark_purged(self, folder: str, date: str) -> None:
        """Note that the files moved into a folder (of the S.O.K trash) were
        deleted for good: they can no longer be put back.
        """
        prefix = os.path.join(folder, "")
        with self._lock:
            changed = False
            for operation in self._operations:
                for move in operation.moves:
                    inside = move.target == folder or move.target.startswith(prefix)
                    if inside and not move.undone and not move.purged:
                        move.purged = date
                        changed = True
            if changed:
                self._save()

    def clear(self) -> None:
        with self._lock:
            self._operations = []
            self._save()

    def undo(self, operation_id: str, index: Optional[int] = None) -> UndoReport:
        """Put the files of an operation back where they were.

        Args:
            operation_id: The operation.
            index: One file of it (its position in moves), or None for all.
                The files that follow it, such as its subtitles, go back too.

        Returns:
            The files put back and the ones left in place, with why.
        """
        report = UndoReport()
        with self._lock:
            operation = self.get(operation_id)
            if operation is None:
                return report
            if index is None:
                moves = operation.moves
            else:
                target = operation.moves[index].target
                moves = [
                    move
                    for i, move in enumerate(operation.moves)
                    if i == index or move.follows == target
                ]
            # Last moved, first put back: a later file may have taken the
            # place of an earlier one.
            for move in reversed(moves):
                if move.undone:
                    continue
                reason = _put_back(move)
                if reason:
                    report.skipped.append((move, reason))
                else:
                    move.undone = True
                    report.restored.append(move)
            if index is None and operation.removed_folders:
                for folder in operation.removed_folders:
                    try:
                        os.makedirs(folder, exist_ok=True)
                    except OSError as exc:
                        logger.warning("Could not make %s again: %s", folder, exc)
                operation.folders_back = True
            _remove_artwork(operation)
            _remove_folders(operation)
            self._save()
        return report


def _is_original(move: Move) -> bool:
    """Whether the file at the source is still the one linked or copied."""
    try:
        if move.mode == LINK:
            return os.path.samefile(move.source, move.target)
        return os.path.getsize(move.source) == os.path.getsize(move.target)
    except OSError:
        return False


def back_path(move: Move) -> str:
    """Where undoing a file puts it: its source, or for a video converted to
    MKV, its source with the .mkv extension (the original is gone)."""
    if move.converted:
        return os.path.splitext(move.source)[0] + os.path.splitext(move.target)[1]
    return move.source


def _put_back(move: Move) -> Optional[str]:
    """Put a file back as it was; return why it could not be, if so.

    A moved file goes back to its source. A link or a copy is deleted when
    the source is still the original; with the source gone, it goes back
    in its place. A video converted to MKV is deleted when its original is
    still there (a copy), else goes back next to where it was, as an MKV.
    """
    if not os.path.exists(move.target):
        return MISSING
    remove = False
    back = back_path(move)
    if move.converted or (
        move.mode == COPY and (move.languages or move.metadata or move.tags)
    ):
        # A copy whose languages, information or tags were written is no
        # longer the same size.
        if os.path.exists(move.source):
            remove = True
        elif os.path.exists(back):
            return OCCUPIED
    elif os.path.exists(move.source):
        if move.mode == MOVE or not _is_original(move):
            return OCCUPIED
        remove = True
    try:
        if remove:
            os.remove(move.target)
        else:
            os.makedirs(os.path.dirname(back) or ".", exist_ok=True)
            try:
                os.replace(move.target, back)
            except OSError:
                shutil.move(move.target, back)
            if move.tags_before:
                _restore_tags(back, move.tags_before)
        if move.backup and os.path.exists(move.backup):
            os.replace(move.backup, move.target)
    except OSError as exc:
        logger.warning("Undo failed for %s: %s", move.target, exc)
        return FAILED
    return None


def _restore_tags(path: str, before: Dict[str, Optional[str]]) -> None:
    """Put back the tags a sort wrote into a music track, or the sheet of a
    book or a comic (book_sheets.py); the file stays back even when they
    cannot be."""
    from sok.file_operations.book_sheets import SheetError, restore_sheet, writable
    from sok.file_operations.music_tags import TagsError, restore_tags

    try:
        if writable(path):
            restore_sheet(path, before)
        else:
            restore_tags(path, before)
    except (TagsError, SheetError) as exc:
        logger.warning("%s", exc)


def _remove_artwork(operation: Operation) -> None:
    """Delete the posters saved by the operation whose files are all back."""
    undone = {move.target for move in operation.moves if move.undone}
    for art in operation.artwork:
        if art.removed or not all(f in undone for f in art.files):
            continue
        try:
            os.remove(art.path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            logger.warning("Could not delete %s: %s", art.path, exc)
            continue
        art.removed = True


# Files the system adds to a folder that was opened: a folder holding only
# these is empty.
SYSTEM_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def _remove_folders(operation: Operation) -> None:
    """Remove the folders the operation created, deepest first, if empty."""
    folders = sorted(set(operation.folders), key=lambda f: len(f), reverse=True)
    for folder in folders:
        try:
            names = os.listdir(folder)
            if any(name not in SYSTEM_FILES for name in names):
                continue
            for name in names:
                os.remove(os.path.join(folder, name))
            os.rmdir(folder)
        except OSError:
            # Already gone, or not allowed: leave it.
            pass


_history: Optional[HistoryStore] = None
_history_lock = threading.Lock()


def get_history() -> HistoryStore:
    """The history of the application, in history.json next to the settings."""
    global _history
    with _history_lock:
        if _history is None:
            from sok.config.config_manager import get_config_manager

            folder = get_config_manager().config_path.parent
            _history = HistoryStore(folder / "history.json")
        return _history
