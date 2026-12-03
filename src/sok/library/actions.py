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
"""What "Fix" does with the findings of a check, and the S.O.K trash.

fix_findings() fixes the findings the user validated, as one operation of
the history: undoing it puts everything back. It never overwrites a file,
and leaves a finding whose files changed since the check:

- duplicate: the copies not kept go to the S.O.K trash;
- name_format: the file takes its proposed name, with its subtitles and
  other files of the same name;
- wrong_season_folder: the episode goes to the folder of its season;
- no_media_folder: the folder goes to the trash, whole;
- empty_folder: the folder is removed (after its .DS_Store, Thumbs.db and
  desktop.ini); undoing makes it again.

Everything is moved, never copied, even when S.O.K hard links: a file
of the library that is also the file of a torrent stays the torrent's.

The trash is `.sok-trash/<date>/` in the destination folder of the file,
so on the same disk: going there is a rename, and the file keeps its
place (relative to the destination folder) inside it. purge_trash()
deletes the days older than the delay of the settings; the history then
says those files can no longer be put back.
"""

import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

from sok.core.history import HistoryStore, Journal, get_history, record
from sok.library.choices import LibraryChoices
from sok.library.inventory import JUNK_FILES, TRASH_FOLDER
from sok.library.report import (
    DUPLICATE,
    EMPTY_FOLDER,
    MUSIC,
    NAME_FORMAT,
    NO_MEDIA_FOLDER,
    TV,
    UNIDENTIFIED,
    WRONG_SEASON_FOLDER,
    FileInfo,
    Finding,
)

logger = logging.getLogger(__name__)

# The kind of the history operation of a fix.
OPERATION_KIND = "library"
# The findings "Fix" can act on; the others are shown, not acted on.
FIXABLE = (DUPLICATE, NAME_FORMAT, WRONG_SEASON_FOLDER, EMPTY_FOLDER, NO_MEDIA_FOLDER)
# Days the trash keeps a file, unless the settings say otherwise.
TRASH_DAYS = 30

# Why a finding was not fixed (FixReport.left).
LEFT_NOT_FIXABLE = "not_fixable"
"""Nothing to do on the files: a missing episode, an unidentified series…"""
LEFT_NO_CHOICE = "no_choice"
"""A duplicate with no copy chosen, or a name with no proposed name."""
LEFT_CHANGED = "changed"
"""A file changed, or is gone, since the check."""
LEFT_OCCUPIED = "occupied"
"""The place it goes to is taken: nothing is overwritten."""
LEFT_NOT_EMPTY = "not_empty"
"""A folder to remove now holds something else."""
LEFT_OUTSIDE = "outside"
"""The file is in no destination folder: no trash to put it in."""
LEFT_FAILED = "failed"
"""The system refused (rights, disk)."""

TRASH_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class _Left(Exception):
    """A finding left as it is, and why."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class FixReport:
    """What fix_findings() did.

    Attributes:
        fixed: The ids of the findings fixed.
        left: The ids of the others, with why (LEFT_…).
        operation_id: The history operation, or None when nothing moved.
    """

    fixed: List[str] = field(default_factory=list)
    left: Dict[str, str] = field(default_factory=dict)
    operation_id: Optional[str] = None


@dataclass
class PurgeReport:
    """What purge_trash() deleted: the days of trash, their files and size."""

    days: List[str] = field(default_factory=list)
    files: int = 0
    size: int = 0


def is_ready(finding: Finding) -> bool:
    """Whether "Fix" knows what to do with a finding as it is."""
    if finding.kind == DUPLICATE:
        return finding.details.get("keep") is not None
    if finding.kind in (NAME_FORMAT, WRONG_SEASON_FOLDER):
        return bool(finding.target)
    return finding.kind in (EMPTY_FOLDER, NO_MEDIA_FOLDER)


def _root_of(path: str, roots: Sequence[Path]) -> Optional[Path]:
    """The destination folder a path is in (the deepest one)."""
    found = None
    for root in roots:
        try:
            Path(path).relative_to(root)
        except ValueError:
            continue
        if found is None or len(root.parts) > len(found.parts):
            found = root
    return found


def _unchanged(info: FileInfo) -> bool:
    try:
        stat = os.stat(info.path)
    except OSError:
        return False
    return stat.st_size == info.size and abs(stat.st_mtime - info.mtime) < 0.001


def _free(path: Path) -> Path:
    """The path, or "name (2).ext"… when it is taken."""
    if not os.path.lexists(path):
        return path
    for number in range(2, 1000):
        other = path.with_name(f"{path.stem} ({number}){path.suffix}")
        if not os.path.lexists(other):
            return other
    raise _Left(LEFT_OCCUPIED)


def _side_files(path: Path) -> List[Path]:
    """The files that go with a media file: same name, another ending
    ("Heat (1995).fr.srt", "Heat (1995).nfo"), not another media file.
    """
    try:
        names = sorted(os.listdir(path.parent))
    except OSError:
        return []
    found = []
    for name in names:
        other = path.parent / name
        if other == path or not name.startswith(path.stem + "."):
            continue
        if other.is_file() and other.suffix.lower() != path.suffix.lower():
            found.append(other)
    return found


class _Fixer:
    """One "Fix": moves files, noting each in the journal of the history."""

    def __init__(self, roots: Sequence[Path], journal: Journal, day: date):
        self.roots = roots
        self.journal = journal
        self.day = day.isoformat()

    def move(self, source: Path, target: Path, follows: Optional[Path] = None) -> None:
        """Move a file or folder, making the folders it needs."""
        if os.path.lexists(target):
            raise _Left(LEFT_OCCUPIED)
        created = []
        folder = target.parent
        while not folder.exists():
            created.append(folder)
            folder = folder.parent
        try:
            for new in reversed(created):
                os.mkdir(new)
            os.rename(source, target)
        except OSError as exc:
            logger.warning("Library fix: could not move %s: %s", source, exc)
            raise _Left(LEFT_FAILED) from exc
        finally:
            self.journal.created_folders([str(new) for new in created if new.exists()])
        self.journal.moved(
            str(source), str(target), None, follows=str(follows) if follows else None
        )

    def move_with_side_files(self, source: Path, target: Path) -> None:
        """Move a media file, then the files of the same name with it."""
        sides = _side_files(source)
        self.move(source, target)
        for side in sides:
            ending = side.name[len(source.stem) :]
            other = target.with_name(target.stem + ending)
            if not os.path.lexists(other):
                self.move(side, other, follows=target)

    def trash_path(self, path: Path) -> Path:
        root = _root_of(str(path), self.roots)
        if root is None:
            raise _Left(LEFT_OUTSIDE)
        return _free(root / TRASH_FOLDER / self.day / path.relative_to(root))

    def trash(self, path: Path, with_side_files: bool = True) -> None:
        target = self.trash_path(path)
        if with_side_files:
            self.move_with_side_files(path, target)
        else:
            self.move(path, target)

    def fix(self, finding: Finding, keep: Optional[int]) -> None:
        if finding.kind not in FIXABLE:
            raise _Left(LEFT_NOT_FIXABLE)
        if finding.kind in (DUPLICATE, NAME_FORMAT, WRONG_SEASON_FOLDER):
            if not all(_unchanged(info) for info in finding.files):
                raise _Left(LEFT_CHANGED)
        if finding.kind == DUPLICATE:
            self.duplicate(finding, keep)
        elif finding.kind in (NAME_FORMAT, WRONG_SEASON_FOLDER):
            if not finding.target:
                raise _Left(LEFT_NO_CHOICE)
            source = Path(finding.files[0].path)
            self.move_with_side_files(source, Path(finding.target))
        elif finding.kind == NO_MEDIA_FOLDER:
            self.no_media_folder(finding)
        else:
            self.empty_folder(finding)

    def duplicate(self, finding: Finding, keep: Optional[int]) -> None:
        items: List[List[str]] = finding.details.get("items") or []
        if keep is None:
            keep = finding.details.get("keep")
        if keep is None or not 0 <= keep < len(items):
            raise _Left(LEFT_NO_CHOICE)
        gone = [
            Path(path) for i, item in enumerate(items) if i != keep for path in item
        ]
        kept = {Path(path).with_suffix("") for path in items[keep]}
        for path in gone:
            self.trash_path(path)  # each one in a destination folder
        for path in gone:
            # "Heat (1995).srt" next to the kept "Heat (1995).mkv" stays.
            self.trash(path, with_side_files=path.with_suffix("") not in kept)

    def _folder_content(self, folder: Path) -> Tuple[List[Path], List[Path]]:
        """The files and folders under a folder, deepest folders first."""
        files: List[Path] = []
        folders: List[Path] = []
        for current, names, others in os.walk(folder, onerror=_raise):
            folders.append(Path(current))
            files.extend(Path(current) / name for name in others)
        folders.sort(key=lambda p: len(p.parts), reverse=True)
        return files, folders

    def no_media_folder(self, finding: Finding) -> None:
        folder = Path(finding.folder or "")
        try:
            files, _ = self._folder_content(folder)
        except OSError as exc:
            raise _Left(LEFT_CHANGED) from exc
        known = {info.path for info in finding.files}
        if {str(path) for path in files} - known or not folder.is_dir():
            raise _Left(LEFT_NOT_EMPTY)
        self.move(folder, self.trash_path(folder))

    def empty_folder(self, finding: Finding) -> None:
        folder = Path(finding.folder or "")
        if _root_of(str(folder), self.roots) in (None, folder):
            raise _Left(LEFT_OUTSIDE)
        try:
            files, folders = self._folder_content(folder)
        except OSError as exc:
            raise _Left(LEFT_CHANGED) from exc
        if not folders or any(path.name.lower() not in JUNK_FILES for path in files):
            raise _Left(LEFT_NOT_EMPTY)
        try:
            for path in files:
                os.remove(path)
            for path in folders:
                os.rmdir(path)
                self.journal.removed_folder(str(path))
        except OSError as exc:
            logger.warning("Library fix: could not remove %s: %s", folder, exc)
            raise _Left(LEFT_FAILED) from exc


def _raise(exc: OSError) -> None:
    raise exc


def fix_findings(
    findings: Iterable[Finding],
    roots: Iterable[Union[str, os.PathLike]],
    keep: Optional[Dict[str, int]] = None,
    store: Optional[HistoryStore] = None,
    today: Optional[date] = None,
) -> FixReport:
    """Fix the findings the user validated, as one operation of the history.

    Args:
        findings: The findings to fix, from the last check.
        roots: The destination folders: the trash of a file is in its own.
        keep: The copy the user keeps of a duplicate (its index in
            details["items"]), by finding id; details["keep"] otherwise.
        store: The history (get_history() by default).
        today: The day of the trash folder; today by default.

    Returns:
        What was fixed, what was left and why, and the history operation.
    """
    report = FixReport()
    keep = keep or {}
    folders = [Path(os.path.abspath(root)) for root in roots]
    with record(OPERATION_KIND, store or get_history()) as journal:
        fixer = _Fixer(folders, journal, today or date.today())
        for finding in findings:
            try:
                fixer.fix(finding, keep.get(finding.id))
            except _Left as left:
                report.left[finding.id] = left.reason
            else:
                report.fixed.append(finding.id)
    report.operation_id = journal.operation_id
    return report


def purge_trash(
    roots: Iterable[Union[str, os.PathLike]],
    days: int = TRASH_DAYS,
    store: Optional[HistoryStore] = None,
    today: Optional[date] = None,
) -> PurgeReport:
    """Delete the days of the S.O.K trash older than `days`.

    Each destination folder has its own trash. The history notes that the
    files deleted can no longer be put back.
    """
    today = today or date.today()
    oldest = today - timedelta(days=max(days, 0))
    report = PurgeReport()
    history = store or get_history()
    for root in roots:
        trash = Path(os.path.abspath(root)) / TRASH_FOLDER
        try:
            names = sorted(os.listdir(trash))
        except OSError:
            continue
        for name in names:
            folder = trash / name
            if not TRASH_DAY.match(name) or not folder.is_dir():
                continue
            try:
                if date.fromisoformat(name) >= oldest:
                    continue
            except ValueError:
                continue
            files, size = 0, 0
            for current, _, others in os.walk(folder):
                for other in others:
                    files += 1
                    try:
                        size += os.lstat(os.path.join(current, other)).st_size
                    except OSError:
                        pass
            try:
                shutil.rmtree(folder)
            except OSError as exc:
                logger.warning("Could not empty the trash %s: %s", folder, exc)
                continue
            history.mark_purged(str(folder), today.isoformat())
            report.days.append(str(folder))
            report.files += files
            report.size += size
        try:
            trash.rmdir()  # when nothing is left in it
        except OSError:
            pass
    return report


def remember_choice(
    finding: Finding, candidate: Optional[Dict], choices: LibraryChoices
) -> None:
    """Keep what the user picked for an UNIDENTIFIED finding, at once.

    Args:
        finding: The finding.
        candidate: One of details["candidates"] (or a series or album the
            user searched), or None for "none of these".
        choices: Where the choices are kept; saved here.
    """
    if finding.kind != UNIDENTIFIED:
        raise ValueError(f"Not an unidentified finding: {finding.kind}")
    picked = str(candidate["id"]) if candidate else None
    if finding.media_type == TV:
        choices.choose_series(finding.title, picked)
    elif finding.media_type == MUSIC:
        choices.choose_album(
            finding.details["artist"],
            finding.details["album"],
            str(candidate.get("source")) if candidate else None,
            picked,
            candidate.get("poster") if candidate else None,
        )
    else:
        raise ValueError(f"No choice for {finding.media_type}")
    choices.save()
