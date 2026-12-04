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
"""List of a batch page: one FileRow per item, and the item selected.

Same interface as the table it replaced, so the pages keep their logic:
files are added, searched, given a candidate, renamed and removed by key
(the first file of the item). The query and the choice of a candidate are
no longer edited in the row but on the scene of the page (see BatchPage).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

from sok.core.batch import (
    STATUS_AMBIGUOUS,
    STATUS_MISSING,
    STATUS_READY,
    BatchMatch,
    candidate_year,
)
from sok.ui.components.thin_scroll_bar import thin_scroll_bar
from sok.ui.components.file_row import CoverTile, FileRow, RowData
from sok.ui.i18n import tr

STATUS_OK = STATUS_READY
STATUS_PENDING = "pending"
# Sorted by a rename: shown with its new path, never renamed again.
STATUS_DONE = "done"

# Text of a candidate in the pick list.
Describe = Callable[[Dict[str, Any]], str]
# Splits files into items, the files of each item together.
GroupFiles = Callable[[List[Path]], List[List[Path]]]


def describe_dated(candidate: Dict[str, Any]) -> str:
    """ "Title (year)", the default text of a candidate."""
    title = candidate.get("title") or candidate.get("name") or tr("unknown", "Unknown")
    year = candidate_year(candidate)
    return f"{title} ({year})" if year else title


def one_item_per_file(files: List[Path]) -> List[List[Path]]:
    """Default grouping: every file is an item."""
    return [[f] for f in files]


# Turns an entry into what its row shows.
MakeRow = Callable[["Entry"], RowData]
# What the selected row shows under it (the episodes of a series), or None.
MakeDetail = Callable[["Entry"], Optional[QWidget]]
# The series of an item and its place in it, to gather the volumes of a
# series under one row (books); None for an item of its own.
SeriesOf = Callable[["Entry"], Optional[Tuple[str, float]]]
# What the row of a series shows, from its items in order.
MakeSeriesRow = Callable[[List["Entry"]], RowData]
# What an open series shows under its row: its volumes, the one selected
# (None for the series itself) marked.
MakeSeriesDetail = Callable[[List["Entry"], Optional[Path]], Optional[QWidget]]

# The keys of the series rows live under this folder: never a file.
SERIES_ROOT = Path("/:series:")


def is_series_key(key: Optional[Path]) -> bool:
    """Whether a key of the list is the one of a series row."""
    return key is not None and key.parent == SERIES_ROOT


@dataclass
class Entry:
    """An item of the list and its search.

    Attributes:
        files: Source files; the first one names the item and is its key.
        query: Search text, read from the file name or typed by the user.
        year: Year read from the file name, or None.
        candidates: Search results.
        selected: Index of the chosen candidate, or None.
        status: STATUS_READY, STATUS_AMBIGUOUS, STATUS_MISSING or pending.
        new_name: New name of the first file, or "".
        phase: Where it is in a rename ("", "waiting", "current", "done",
            "stays", "failed"); see RowData.phase.
        moved_to: Where its first file went, once sorted.
        reason: Why it did not move, when it failed.
        copies: The copy the library already has of each file, compared
            (a Verdict of better_version.py, None for a file it lacks); None
            while not checked. See components/organize/copies.py.
        copies_for: The destination and targets the copies were checked
            for: a new destination or match checks them again.
        replace: The user tapped "Replace": the copies go to the trash.
    """

    files: List[Path]
    query: str = ""
    year: Optional[int] = None
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    selected: Optional[int] = None
    status: str = STATUS_PENDING
    new_name: str = ""
    phase: str = ""
    moved_to: str = ""
    reason: str = ""
    copies: Optional[List[Any]] = None
    copies_for: Tuple[Any, ...] = ()
    replace: bool = False

    @property
    def key(self) -> Path:
        return self.files[0]

    @property
    def candidate(self) -> Optional[Dict[str, Any]]:
        """The chosen candidate, if any."""
        if self.selected is None or not self.candidates:
            return None
        return self.candidates[self.selected]

    @property
    def confidence(self) -> int:
        """Filled notches of the gauge, from the status.

        5: Ready, and the name gave the year too; 4: Ready from the title
        only; 3: Ready from its own file alone (a comic no service knows);
        2: several results possible; 0: nothing found yet.
        """
        if self.status == STATUS_READY:
            if (self.candidate or {}).get("from_file"):
                return 3
            return 5 if self.year else 4
        if self.status == STATUS_AMBIGUOUS:
            return 2
        return 0


class _TileGrid(QWidget):
    """Places CoverTiles in columns of equal width, rows of equal height:
    the height of the tallest tile (one with a third line)."""

    COLUMNS = 4
    GAP_X, GAP_Y = 22, 28

    def __init__(self) -> None:
        super().__init__()
        self._tiles: List[CoverTile] = []
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def add(self, tile: CoverTile) -> None:
        tile.setParent(self)
        tile.show()
        self._tiles.append(tile)
        self._place()

    def remove(self, tile: CoverTile) -> None:
        if tile in self._tiles:
            self._tiles.remove(tile)
        self._place()

    def relayout(self) -> None:
        """Place the tiles again: the height of one may have changed."""
        self._place()

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self._place()

    def _place(self) -> None:
        width = max(1, self.width() - 14)
        column = (width - (self.COLUMNS - 1) * self.GAP_X) / self.COLUMNS
        height = 0
        tile_height = max((t.height_for(int(column)) for t in self._tiles), default=0)
        for index, tile in enumerate(self._tiles):
            row, col = divmod(index, self.COLUMNS)
            x = round(col * (column + self.GAP_X))
            y = row * (tile_height + self.GAP_Y)
            tile.setGeometry(x, y, int(column), tile_height)
            height = y + tile_height
        self.setMinimumHeight(height)


class MediaList(QWidget):
    """Scrollable list of FileRows, one per item, with a selected item.

    With series_of, the items of one series (two or more) are gathered
    under a series row: their own rows are hidden, and the open series
    lists them under its row. Each item keeps its own search, status and
    rename; the series row is only a way to show them. A series row has a
    key of its own (is_series_key), which current() can return, and whose
    entry() is None: series_entries() gives its items.

    Signals:
        row_changed: The candidate or the status of an item changed.
        row_rescan_requested(Path, str): An item asks for a new search, with
            its key and the query.
        files_added(list): Items added by a drop, each a list of files.
        current_changed(object): Key of the selected item, or None.
    """

    row_changed = Signal()
    row_action = Signal(object)
    # A row clicked by the user (current_changed also follows the code).
    row_clicked = Signal(object)
    row_rescan_requested = Signal(object, str)
    files_added = Signal(list)
    current_changed = Signal(object)

    def __init__(
        self,
        make_row: MakeRow,
        file_extensions: Optional[List[str]] = None,
        describe: Describe = describe_dated,
        group_files: GroupFiles = one_item_per_file,
        make_detail: Optional[MakeDetail] = None,
        grid: bool = False,
        parent: Optional[QWidget] = None,
        series_of: Optional[SeriesOf] = None,
        make_series_row: Optional[MakeSeriesRow] = None,
        make_series_detail: Optional[MakeSeriesDetail] = None,
    ):
        """Build an empty list.

        Args:
            make_row: Gives the RowData of an entry.
            file_extensions: Accepted extensions (with the dot) for drops.
            describe: Text of a candidate, for the pick list of the scene.
            group_files: Splits added files into items.
            make_detail: What the selected row shows under it, if anything.
            grid: Show the items as cover tiles in a grid (albums).
            parent: Parent widget.
            series_of: The series of an item, to gather the volumes of a
                series under one row (not in a grid).
            make_series_row: What the row of a series shows.
            make_series_detail: What an open series shows under its row.
        """
        super().__init__(parent)
        self._make_row = make_row
        self._file_extensions = [e.lower() for e in (file_extensions or [])]
        self.describe = describe
        self._group_files = group_files
        self._entries: Dict[Path, Entry] = {}
        self._rows: Dict[Path, Any] = {}
        # Every file of the list, with the key of its item.
        self._owner: Dict[Path, Path] = {}
        self._current: Optional[Path] = None
        self._was_label = "was"
        self._make_detail = make_detail
        self._detail: Optional[QWidget] = None
        self._series_of = series_of if not grid else None
        self._make_series_row = make_series_row
        self._make_series_detail = make_series_detail
        # Series key -> keys of its items, in order; item key -> series key.
        self._series: Dict[Path, List[Path]] = {}
        self._series_key: Dict[Path, Path] = {}
        self._series_rows: Dict[Path, FileRow] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea()
        thin_scroll_bar(self._scroll)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Only the viewport: a stylesheet on the scroll area would draw its
        # scroll bar with Qt instead of the system (arrows on macOS).
        self._scroll.viewport().setStyleSheet("background: transparent;")
        self._grid: Optional[_TileGrid] = _TileGrid() if grid else None
        inner = QWidget()
        inner.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._rows_layout = QVBoxLayout(inner)
        # Room at the right for the scroll bar, over no row.
        self._rows_layout.setContentsMargins(0, 0, 14, 0)
        self._rows_layout.setSpacing(2)
        self._rows_layout.addStretch()
        self._scroll.setWidget(self._grid if self._grid is not None else inner)
        layout.addWidget(self._scroll)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------- Texts

    def set_was_label(self, text: str) -> None:
        """Set the translated word written before the original name."""
        self._was_label = text
        for row in [*self._rows.values(), *self._series_rows.values()]:
            row.set_was_label(text)

    def set_texts(self, *_args) -> None:
        """Kept for the pages: the empty state is now a screen of the page."""

    # ------------------------------------------------------------- Items

    def clear(self) -> None:
        """Remove every item."""
        for row in [*self._rows.values(), *self._series_rows.values()]:
            row.deleteLater()
        if self._detail is not None:
            self._detail.deleteLater()
            self._detail = None
        self._entries.clear()
        self._rows.clear()
        self._owner.clear()
        self._series.clear()
        self._series_key.clear()
        self._series_rows.clear()
        self._set_current(None)

    def set_files(self, files: List[Path]) -> None:
        """Replace the items with these files."""
        self.clear()
        self.add_files(files)

    def add_files(self, files: List[Path]) -> List[List[Path]]:
        """Append new files, ignoring those already in the list.

        Returns:
            The items actually appended, each a list of files.
        """
        new = [f for f in files if f not in self._owner]
        if not new:
            return []
        items = self._group_files(new)
        for item in items:
            self._append(item)
        self._regroup()
        if self._current is None and items:
            first = items[0][0]
            self._set_current(self._series_key.get(first, first))
        return items

    def _append(self, files: List[Path]) -> None:
        entry = Entry(list(files), query=files[0].stem)
        key = entry.key
        self._entries[key] = entry
        for f in files:
            self._owner[f] = key
        data = self._make_row(entry)
        row: CoverTile | FileRow
        if self._grid is not None:
            tile = CoverTile(data, self._was_label)
            self._grid.add(tile)
            row = tile
        else:
            row = FileRow(data, self._was_label)
            self._rows_layout.insertWidget(self._rows_layout.count() - 1, row)
        row.clicked.connect(lambda k=key: self._click_row(k))
        if isinstance(row, FileRow):
            row.action_clicked.connect(lambda k=key: self.row_action.emit(k))
        self._rows[key] = row

    def _click_row(self, key: Path) -> None:
        self._set_current(key)
        self.row_clicked.emit(key)

    def files(self) -> List[Path]:
        """Return every file of the list."""
        return list(self._owner)

    def items(self) -> List[List[Path]]:
        """Return the files of every item, in order."""
        return [list(e.files) for e in self._entries.values()]

    def item_files(self, key: Path) -> List[Path]:
        """The files of an item, or of every item of a series."""
        if key in self._series:
            return [f for k in self._series[key] for f in self._entries[k].files]
        entry = self._entries.get(key)
        return list(entry.files) if entry else []

    # ------------------------------------------------------------- Series

    def is_series(self, key: Optional[Path]) -> bool:
        """Whether a key is the one of a series row of the list."""
        return key is not None and key in self._series

    def series_entries(self, key: Optional[Path]) -> List[Entry]:
        """The items of a series row, in order; [] for another key."""
        return [self._entries[k] for k in self._series.get(key, [])] if key else []

    def series_of_item(self, key: Optional[Path]) -> Optional[Path]:
        """The key of the series row an item is shown under, or None."""
        return self._series_key.get(key) if key is not None else None

    def _open_series(self) -> Optional[Path]:
        """The series open now: the one selected, or the one of the item
        selected."""
        if self._current in self._series:
            return self._current
        return self.series_of_item(self._current)

    def regroup(self) -> None:
        """Gather the series again, after the series of an item changed (a
        PDF said to be a comic)."""
        self._regroup()

    def _regroup(self) -> None:
        """Gather again the items of each series of two or more under a row."""
        if self._series_of is None or self._make_series_row is None:
            return
        found: Dict[str, List[Tuple[float, int, Path]]] = {}
        for index, (key, entry) in enumerate(self._entries.items()):
            series = self._series_of(entry)
            if series:
                found.setdefault(series[0], []).append((series[1], index, key))
        self._series = {
            SERIES_ROOT / name: [key for _, _, key in sorted(items)]
            for name, items in found.items()
            if len(items) > 1
        }
        self._series_key = {k: s for s, keys in self._series.items() for k in keys}
        for key in [k for k in self._series_rows if k not in self._series]:
            row = self._series_rows.pop(key)
            self._rows_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        for key in self._series:
            data = self._make_series_row(self.series_entries(key))
            if key in self._series_rows:
                self._series_rows[key].set_data(data)
                continue
            row = FileRow(data, self._was_label)
            row.clicked.connect(lambda k=key: self._click_row(k))
            row.action_clicked.connect(lambda k=key: self.row_action.emit(k))
            self._series_rows[key] = row
        for key, item_row in self._rows.items():
            item_row.setVisible(key not in self._series_key)
        self._place_rows()

    def _top_keys(self) -> List[Path]:
        """The keys of the rows in view, in order: the items of their own,
        the series, and the items of the series open now."""
        keys: List[Path] = []
        opened = self._open_series()
        for key in self._entries:
            series = self._series_key.get(key)
            if series is None:
                keys.append(key)
            elif series not in keys:
                keys.append(series)
                if series == opened:
                    keys.extend(self._series[series])
        return keys

    def _place_rows(self) -> None:
        """Put the rows in the order of the items, each series row before
        the (hidden) rows of its items."""
        if self._grid is not None:
            return
        widgets: List[QWidget] = []
        placed: set[Path] = set()
        for key in self._entries:
            series = self._series_key.get(key)
            if series is None:
                widgets.append(self._rows[key])
            elif series not in placed:
                placed.add(series)
                widgets.append(self._series_rows[series])
                widgets.extend(self._rows[k] for k in self._series[series])
        for index, widget in enumerate(widgets):
            self._rows_layout.removeWidget(widget)
            self._rows_layout.insertWidget(index, widget)
        self._show_detail()

    def entry(self, key: Optional[Path]) -> Optional[Entry]:
        """Return the entry of a key, or None."""
        return self._entries.get(key) if key is not None else None

    def entries(self) -> List[Entry]:
        return list(self._entries.values())

    def has_rows(self) -> bool:
        return bool(self._entries)

    def thumb_rect(self, key: Path, to: QWidget) -> Optional[QRectF]:
        """Rectangle of the thumbnail of an item in the widget to, if its
        row is fully in view."""
        row = self._series_rows.get(key) or self._rows.get(key)
        if row is None or row.isHidden():
            return None
        viewport = self._scroll.viewport()
        top = row.mapTo(viewport, QPoint(0, 0)).y()
        if top < 0 or top + row.height() > viewport.height():
            return None
        return row.thumb_rect().translated(QPointF(row.mapTo(to, QPoint(0, 0))))

    def refresh_row(self, key: Path) -> None:
        """Draw a row again from its entry, and its detail if selected."""
        row = self._rows.get(key)
        entry = self._entries.get(key)
        if row and entry:
            row.set_data(self._make_row(entry))
            if self._grid is not None:
                self._grid.relayout()
            series = self._series_key.get(key)
            if series is not None and self._make_series_row is not None:
                self._series_rows[series].set_data(
                    self._make_series_row(self.series_entries(series))
                )
            if key == self._current or (
                series is not None and series == self._open_series()
            ):
                self._show_detail()

    def _show_detail(self) -> None:
        """Put the detail of the selected row under it."""
        if self._detail is not None:
            self._rows_layout.removeWidget(self._detail)
            # Hidden at once: deleteLater only deletes it back in the loop.
            self._detail.hide()
            self._detail.deleteLater()
            self._detail = None
        if self._grid is not None:
            return
        series = self._open_series()
        if series is not None:
            if self._make_series_detail is None:
                return
            current = None if self._current == series else self._current
            detail = self._make_series_detail(self.series_entries(series), current)
            anchor = self._series_rows[series]
        else:
            entry = self._entries.get(self._current) if self._current else None
            if entry is None or self._make_detail is None:
                return
            detail = self._make_detail(entry)
            anchor = self._rows[entry.key]
        if detail is None:
            return
        index = self._rows_layout.indexOf(anchor)
        self._rows_layout.insertWidget(index + 1, detail)
        self._detail = detail

    def refresh_rows(self) -> None:
        for key in self._entries:
            self.refresh_row(key)
        for key, row in self._series_rows.items():
            if self._make_series_row is not None:
                row.set_data(self._make_series_row(self.series_entries(key)))

    # ------------------------------------------------------------ Selection

    def current(self) -> Optional[Path]:
        """Key of the selected item, or None."""
        return self._current

    def _set_current(self, key: Optional[Path]) -> None:
        if key is not None and key not in self._entries and key not in self._series:
            key = None
        self._current = key
        for k, row in self._rows.items():
            row.set_selected(k == key)
        opened = self._open_series()
        for k, series_row in self._series_rows.items():
            series_row.set_selected(k == opened)
        self._show_detail()
        if opened is not None:
            shown: Optional[QWidget] = self._series_rows.get(opened)
        else:
            shown = self._rows.get(key) if key is not None else None
        if shown is not None:
            self._scroll.ensureWidgetVisible(shown)
        self.current_changed.emit(key)

    def set_current(self, key: Optional[Path]) -> None:
        self._set_current(key)

    def select_next(self, step: int = 1) -> None:
        """Select the next (or, with -1, the previous) row: an item, a
        series, or an item of the series open now."""
        keys = self._top_keys()
        if not keys:
            return
        index = keys.index(self._current) if self._current in keys else -1
        self._set_current(keys[max(0, min(len(keys) - 1, index + step))])

    # --------------------------------------------------------------- Search

    def set_row_loading(self, key: Path) -> None:
        entry = self._entries.get(key)
        if entry:
            entry.candidates, entry.selected = [], None
            entry.status, entry.new_name = STATUS_PENDING, ""
            self.refresh_row(key)

    def fail_pending(self) -> None:
        """Show the items still searching as not found, after a failed search."""
        for entry in self._entries.values():
            if entry.status == STATUS_PENDING:
                entry.status = STATUS_MISSING
                self.refresh_row(entry.key)

    def apply_search_result(self, result: BatchMatch) -> None:
        entry = self._entries.get(result.file)
        if not entry:
            return
        entry.query = (result.query or "").strip()
        entry.year = result.year
        entry.candidates = list(result.candidates)
        if not entry.candidates:
            entry.selected, entry.status = None, STATUS_MISSING
        else:
            entry.selected = result.selected or 0
            entry.status = result.status
        self.refresh_row(entry.key)
        self.row_changed.emit()
        if entry.key == self._current:
            self.current_changed.emit(entry.key)

    def apply_results(self, results: List[BatchMatch]) -> None:
        for result in results:
            self.apply_search_result(result)

    def choose(self, key: Path, index: int) -> None:
        """Confirm a candidate of an item: the item becomes Ready."""
        entry = self._entries.get(key)
        if not entry or not 0 <= index < len(entry.candidates):
            return
        entry.selected, entry.status = index, STATUS_OK
        self.refresh_row(key)
        self.row_changed.emit()
        if key == self._current:
            self.current_changed.emit(key)

    def request_search(self, key: Path, query: str) -> None:
        """Ask the page for a new search of an item."""
        query = query.strip()
        if key in self._entries and query:
            self.row_rescan_requested.emit(key, query)

    def update_new_names(
        self, compute: Callable[[List[Path], Dict[str, Any]], str]
    ) -> None:
        for entry in self._entries.values():
            candidate = entry.candidate
            entry.new_name = compute(entry.files, candidate) if candidate else ""
            self.refresh_row(entry.key)

    def get_mappings(self) -> List[tuple]:
        return [(list(e.files), e.candidate) for e in self._entries.values()]

    def get_ready_mappings(self) -> List[tuple]:
        """[(files, candidate)] of the Ready items."""
        return [
            (list(e.files), e.candidate)
            for e in self._entries.values()
            if e.status == STATUS_OK and e.candidate
        ]

    def remove_files(self, files: List[Path]) -> None:
        """Remove the items that hold any of these files."""
        keys = list(dict.fromkeys(self._owner[f] for f in files if f in self._owner))
        order = self._top_keys()
        for key in keys:
            entry = self._entries.pop(key)
            for f in entry.files:
                self._owner.pop(f, None)
            row = self._rows.pop(key)
            if self._grid is not None:
                self._grid.remove(row)
            else:
                self._rows_layout.removeWidget(row)
            row.deleteLater()
        self._regroup()
        current = self._current
        if (
            current is not None
            and current not in self._entries
            and (current not in self._series)
        ):
            # The next row still there, else the one before.
            def alive(k: Path) -> Optional[Path]:
                if k in self._entries:
                    return self._series_key.get(k, k)
                return k if k in self._series else None

            at = order.index(current) if current in order else -1
            nxt: List[Optional[Path]] = [
                *[alive(k) for k in order[at + 1 :]],
                *[alive(k) for k in reversed(order[: max(at, 0)])],
            ]
            self._set_current(next((k for k in nxt if k is not None), None))
        else:
            self._set_current(current)

    def put_first(self, keys: List[Path]) -> None:
        """Move these items to the top of the list, in this order."""
        keys = [k for k in keys if k in self._entries]
        rest = [k for k in self._entries if k not in keys]
        self._entries = {k: self._entries[k] for k in [*keys, *rest]}
        if self._grid is not None:
            for key in self._entries:
                self._grid.remove(self._rows[key])
            for key in self._entries:
                self._grid.add(self._rows[key])
            return
        self._place_rows()

    def clear_phases(self) -> None:
        """Forget the phases of the last rename, keeping the items."""
        for entry in self._entries.values():
            entry.phase = ""
            entry.reason = ""
        self.refresh_rows()

    def count_by_status(self) -> Dict[str, int]:
        counts: Dict[str, int] = {
            STATUS_OK: 0,
            STATUS_AMBIGUOUS: 0,
            STATUS_MISSING: 0,
            STATUS_PENDING: 0,
        }
        for entry in self._entries.values():
            counts[entry.status] = counts.get(entry.status, 0) + 1
        return counts

    # ---------------------------------------------------------------- Drops

    def filter_supported(self, paths: List[Path]) -> List[Path]:
        """Return the supported files, looking inside folders."""
        files: List[Path] = []
        for p in paths:
            if p.is_dir():
                files.extend(sorted(f for f in p.rglob("*") if f.is_file()))
            elif p.is_file():
                files.append(p)
        if not self._file_extensions:
            return files
        return [f for f in files if f.suffix.lower() in self._file_extensions]

    def add_paths(self, paths: List[Path]) -> None:
        """Add dropped or chosen files and folders, and announce them."""
        appended = self.add_files(self.filter_supported(paths))
        if appended:
            self.files_added.emit(appended)

    def dragEnterEvent(self, event):  # noqa: N802 - Qt API
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802 - Qt API
        self.add_paths([Path(u.toLocalFile()) for u in event.mimeData().urls()])
        event.acceptProposedAction()
