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
"""
Home page: what there is to sort, by media type, and the disks.

The first screen of the app. Files dropped anywhere on it are sorted by
type and sent to their page; a row per media type then says what that page
has to sort, with a key to open it. Files whose type is a guess wait in a
list to check. A band recalls the last rename, with Undo; the scene at the
right shows the covers waiting and the room left on the disks.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QObject, QPointF, QRectF, QStorageInfo, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
    QShortcut,
)
from PySide6.QtWidgets import (
    QBoxLayout,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QFrame,
    QVBoxLayout,
    QWidget,
)

from sok.config import get_config_manager
from sok.core.history import Operation, get_history
from sok.core.interfaces import ContentType
from sok.file_operations.detection import (
    DetectedFile,
    DetectionReport,
    MediaTypeDetector,
)
from sok.ui.components.thin_scroll_bar import thin_scroll_bar
from sok.ui.components.base import KeyButton, parse_color
from sok.ui.components.media_drop import CheckRow
from sok.ui.components.media_visual import (
    draw_fan,
    dominant_color,
    standin_colors,
)
from sok.ui.controllers.undo import undo_operation
from sok.ui.controllers.worker_runner import WorkerRunner
from sok.ui.i18n import tr, trn
from sok.ui.pages.batch_page import (
    PageSummary,
    ReadyPlan,
    display_path,
    human_size,
    shortcut_label,
)
from sok.ui.platform import IS_MACOS
from sok.ui.responsive import fit_display, side_width
from sok.ui.theme import Theme, ui_font
from sok.ui.tokens import RADIUS
from sok.ui.workers import DetectionWorker

logger = logging.getLogger(__name__)


def mac_volumes() -> dict[str, str]:
    """Return the macOS startup disk and mounted volumes.

    Returns:
        Volume names (such as "Macintosh HD") by root path.
    """
    volumes = {}
    for volume in QStorageInfo.mountedVolumes():
        root = volume.rootPath()
        if not (volume.isValid() and volume.isReady()):
            continue
        if root == "/" or root.startswith("/Volumes/"):
            volumes[root] = volume.displayName() or Path(root).name
    return volumes


# Where Linux mounts other disks: udisks (removable and internal drives
# opened from the file manager) and manual mounts.
LINUX_MOUNT_DIRS = ("/media/", "/run/media/", "/mnt/")


def linux_volumes() -> dict[str, str]:
    """Return the Linux system disk, a separate /home and mounted disks.

    Pseudo file systems (/proc, /run, snaps, the AppImage mount...) live
    outside these folders, so they are left out.

    Returns:
        Volume names (the file system label, else the folder name) by root
        path.
    """
    volumes = {}
    for volume in QStorageInfo.mountedVolumes():
        root = volume.rootPath()
        if not (volume.isValid() and volume.isReady()):
            continue
        if root == "/":
            volumes[root] = volume.name() or tr("system_drive", "System")
        elif root == "/home" or root.startswith(LINUX_MOUNT_DIRS):
            volumes[root] = volume.name() or Path(root).name
    return volumes


def windows_volumes() -> dict[str, str]:
    """Return the Windows drives that are mounted, by letter.

    Returns:
        Names such as "Data (D:)", or "D:" for a drive without a label, by
        root path ("D:\\").
    """
    volumes = {}
    for volume in QStorageInfo.mountedVolumes():
        if not (volume.isValid() and volume.isReady()):
            continue
        root = volume.rootPath().replace("/", "\\")
        letter = root.rstrip("\\")
        if len(letter) != 2 or letter[1] != ":":
            continue
        label = volume.name()
        volumes[root] = f"{label} ({letter})" if label else letter
    return volumes


def system_volumes() -> dict[str, str]:
    """Every disk of this computer that files can go to, by root path."""
    if sys.platform == "darwin":
        return mac_volumes()
    if sys.platform.startswith("linux"):
        return linux_volumes()
    if sys.platform == "win32":
        return windows_volumes()
    return {}


# Smaller volumes (recovery partitions, empty card readers) are left out,
# unless files go there.
MIN_DISK_SIZE = 1024**3


def first_name() -> str:
    """First name of the account of the computer, or "" when unknown."""
    try:
        if sys.platform == "win32":
            import ctypes

            size = ctypes.c_ulong(0)
            ctypes.windll.secur32.GetUserNameExW(3, None, ctypes.byref(size))
            buffer = ctypes.create_unicode_buffer(size.value)
            if ctypes.windll.secur32.GetUserNameExW(3, buffer, ctypes.byref(size)):
                name = buffer.value
            else:
                return ""
        else:
            import pwd

            name = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0]
    except (OSError, KeyError, AttributeError, ImportError):
        return ""
    parts = name.split()
    return parts[0] if parts else ""


def renames(operations: List[Operation]) -> List[Operation]:
    """The renames of the history: a fix of the library check is not one."""
    return [op for op in operations if op.moves and op.kind != "library"]


def when_text(moment: datetime, today: Optional[date] = None) -> str:
    """ "today at 21:42", "yesterday at 21:42" or "on 12/11 at 21:42"."""
    today = today or date.today()
    clock = moment.strftime("%H:%M")
    days = (today - moment.date()).days
    if days == 0:
        return tr("home_today_at", "today at {0}").format(clock)
    if days == 1:
        return tr("home_yesterday_at", "yesterday at {0}").format(clock)
    return tr("home_on_at", "on {0} at {1}").format(moment.strftime("%d/%m"), clock)


@dataclass
class Disk:
    """A disk the files go to: its name, size and free room."""

    label: str
    total: int
    free: int
    # Its root ("/", "/Volumes/Media", "D:/"), to find the disk of a folder.
    root: str = ""
    # Bytes "Sort all" would add to it (drawn in the accent color).
    adding: int = 0

    @property
    def used(self) -> int:
        return self.total - self.free


def _volume_of(path: Path) -> Tuple[str, str]:
    """Root and name of the volume holding a path."""
    info = QStorageInfo(str(path))
    root = info.rootPath() if info.isValid() else path.anchor
    name = info.displayName() if info.isValid() else ""
    if root == "/" and sys.platform == "darwin":
        name = mac_volumes().get("/", name)
    return root, name or Path(root).name or root


class DiskWorker(QObject):
    """Reads the size and free room of the disks of some folders.

    Signals:
        finished(list): The disks, one per volume.
        error(str): Message of an unexpected failure.
    """

    finished = Signal(list)
    error = Signal(str)

    def __init__(self, folders: Sequence[Path]):
        super().__init__()
        self._folders = list(folders)

    def stop(self) -> None:
        """Nothing to stop: reading a disk is quick."""

    def run(self) -> None:
        # The disks the files go to first (the first one is the one of the
        # movies, whose free room the home page counts in movies), then
        # every other disk of the computer.
        places: List[Tuple[str, str, bool]] = []
        for folder in self._folders:
            try:
                root, name = _volume_of(folder)
            except OSError as exc:
                logger.debug("Disk read failed for %s: %s", folder, exc)
                continue
            places.append((root, name, True))
        try:
            places += [(r, n, False) for r, n in system_volumes().items()]
        except OSError as exc:
            logger.debug("Disk list failed: %s", exc)
        disks: List[Disk] = []
        seen: set[str] = set()
        for root, name, destination in places:
            key = os.path.normcase(os.path.normpath(root))
            if key in seen:
                continue
            try:
                total, _used, free = shutil.disk_usage(root)
            except OSError as exc:
                logger.debug("Disk read failed for %s: %s", root, exc)
                continue
            if not destination and total < MIN_DISK_SIZE:
                continue
            seen.add(key)
            disks.append(Disk(name, total, free, key))
        self.finished.emit(disks)


def disk_key(path: Path) -> str:
    """The root of the volume of a path, as DiskWorker keys its disks."""
    root, _name = _volume_of(path)
    return os.path.normcase(os.path.normpath(root))


def room_needed(
    moves: Sequence[Tuple[Path, int, Path]],
    mode: str,
    key_of: Callable[[Path], str] = disk_key,
) -> dict[str, int]:
    """Bytes each destination disk receives: (file, size, destination
    folder) of each file. A hard link takes no room; a move within one disk
    neither; a copy, or a move to another disk, takes the size of the file."""
    if mode == "link":
        return {}
    keys: dict[Path, str] = {}

    def key(folder: Path) -> str:
        if folder not in keys:
            try:
                keys[folder] = key_of(folder)
            except OSError:
                keys[folder] = ""
        return keys[folder]

    needed: dict[str, int] = {}
    for file, size, dest in moves:
        target = key(dest)
        if not target:
            continue
        if mode == "copy" or key(file.parent) != target:
            needed[target] = needed.get(target, 0) + size
    return needed


def destination_folders() -> List[Path]:
    """The default folders of the settings that exist, else the home folder."""
    config = get_config_manager()
    folders = []
    for key in (
        "default_video_path",
        "default_series_path",
        "default_music_path",
        "default_books_path",
        "default_games_path",
    ):
        value = config.get(key, "")
        if value and Path(value).is_dir():
            folders.append(Path(value))
    return folders or [Path.home()]


def _palette(widget: QWidget) -> dict[str, str]:
    return getattr(widget.window(), "c", None) or Theme.DARK


class TypeRow(QWidget):
    """A media type on the home page: covers, name, counts, size, "See".

    Signals:
        open_clicked: Open the page of the type.
    """

    open_clicked = Signal()
    HEIGHT = 84

    def __init__(self, square: bool = False):
        super().__init__()
        self._square = square
        self._name = ""
        self._summary = PageSummary()
        self._hovered = False
        # "Sort all": (line, tone, right text) in place of the counts.
        self._override: Optional[Tuple[str, str, str]] = None
        self.setFixedHeight(self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 14, 0)
        layout.addStretch()
        self.open_btn = KeyButton("", small=True)
        self.open_btn.clicked.connect(self.open_clicked.emit)
        layout.addWidget(self.open_btn)

    def set_summary(self, name: str, summary: PageSummary) -> None:
        self.open_btn.setText(tr("home_see", "See"))
        self._name = name
        self._summary = summary
        self.open_btn.setVisible(summary.total > 0 and self._override is None)
        self.update()

    def set_override(self, override: Optional[Tuple[str, str, str]]) -> None:
        """Show (line, tone of the palette, right text) in place of the
        counts, for "Sort all"; None goes back to the counts."""
        self._override = override
        self.open_btn.setVisible(self._summary.total > 0 and override is None)
        self.setCursor(
            Qt.CursorShape.ArrowCursor
            if override is not None
            else Qt.CursorShape.PointingHandCursor
        )
        self.update()

    def enterEvent(self, e):  # noqa: N802 - Qt API
        self._hovered = True
        self.update()

    def leaveEvent(self, e):  # noqa: N802 - Qt API
        self._hovered = False
        self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802 - Qt API
        if (
            e.button() == Qt.MouseButton.LeftButton
            and self._summary.total
            and self._override is None
        ):
            self.open_clicked.emit()

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        s = self._summary
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hovered and s.total and self._override is None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(parse_color(c["surface-raised"]))
            p.drawRoundedRect(QRectF(self.rect()), 14, 14)
        size = (40, 40) if self._square else (34, 51)
        covers = s.covers or []
        if covers:
            draw_fan(
                p,
                covers[:3],
                14,
                (self.HEIGHT - size[1]) / 2,
                size,
                14,
                6,
                self.devicePixelRatioF(),
            )
        left = 14 + 62 + 18
        name_font = ui_font(22, 600)
        name_font.setLetterSpacing(name_font.SpacingType.AbsoluteSpacing, -0.66)
        p.setFont(name_font)
        p.setPen(parse_color(c["ink"] if s.total else c["ink-faint"]))
        p.drawText(left, int(self.HEIGHT / 2 - 2), self._name)

        line_font = ui_font(14)
        p.setFont(line_font)
        y = int(self.HEIGHT / 2 + 20)
        if self._override is not None:
            line, tone, right_text = self._override
            p.setPen(parse_color(c[tone]))
            p.drawText(left, y, line)
            mono = ui_font(13, 400, mono=True, tabular=True)
            p.setFont(mono)
            p.setPen(parse_color(c["ink-faint"]))
            width = QFontMetrics(mono).horizontalAdvance(right_text)
            p.drawText(
                int(self.width() - 14 - width), int(self.HEIGHT / 2 + 5), right_text
            )
        elif not s.total:
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(left, y, tr("home_nothing", "Nothing to sort for now"))
        else:
            recognized = trn(
                "home_recognized", s.ready, "{n} recognized", "{n} recognized"
            )
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(left, y, recognized)
            if s.waiting:
                x = left + QFontMetrics(line_font).horizontalAdvance(recognized + " · ")
                p.drawText(
                    left + QFontMetrics(line_font).horizontalAdvance(recognized),
                    y,
                    " · ",
                )
                p.setPen(parse_color(c["caution"]))
                p.drawText(
                    x,
                    y,
                    trn("home_to_check", s.waiting, "{n} to check", "{n} to check"),
                )
            size_text = human_size(s.size) if s.size else ""
            mono = ui_font(13, 400, mono=True, tabular=True)
            p.setFont(mono)
            p.setPen(parse_color(c["ink-faint"]))
            right = self.open_btn.x() - 18
            width = QFontMetrics(mono).horizontalAdvance(size_text)
            p.drawText(int(right - width), int(self.HEIGHT / 2 + 5), size_text)
        p.end()


def sort_all_label() -> str:
    """The text of the shortcut of "Sort all", as the system writes it."""
    return "⇧⌘R" if IS_MACOS else "Ctrl Shift R"


# What a ready item is called on each media page, for the note of "Sort all".
READY_WORDS = {
    "movies": ("home_sort_part_movies", "{n} movie", "{n} movies"),
    "series": ("home_sort_part_series", "{n} episode", "{n} episodes"),
    "music": ("home_sort_part_music", "{n} track", "{n} tracks"),
    "books": ("home_sort_part_books", "{n} book", "{n} books"),
    "games": ("home_sort_part_games", "{n} game", "{n} games"),
}


@dataclass
class SortItem:
    """A media page in "Sort all".

    Attributes:
        row: Its row on the home page.
        page: The media page.
        plan: What it sorts.
        state: waiting, current, done, failed (an error) or skipped (no
            destination, stopped before it).
        done: Files done of total, while it runs.
        sorted: Files sorted.
        missed: Files not sorted (an error, a name taken).
    """

    row: "TypeRow"
    page: object
    plan: ReadyPlan
    state: str = "waiting"
    done: int = 0
    total: int = 0
    sorted: int = 0
    missed: int = 0


def _local(value: Optional[str]) -> Optional[datetime]:
    """A date of the store (UTC) in local time, naive."""
    try:
        moment = datetime.fromisoformat(value or "")
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment


def library_block(store) -> Optional["LibraryBlock"]:
    """ "Your library" from the store: None before the first count."""
    if store is None:
        return None
    from sok.ui.pages.library_texts import count_fields

    try:
        found = store.counts()
        summary = store.summary() if found else None
    except Exception as exc:  # noqa: BLE001 - the home page must open
        logger.warning("Could not read the library: %s", exc)
        return None
    if not found:
        return None
    names = {
        "movies": tr("movies", "Movies"),
        "tv": tr("tv_shows", "TV Shows"),
        "music": tr("music", "Music"),
        "books": tr("books", "Books"),
        "games": tr("games", "Games"),
    }
    fields = count_fields(found["counts"], names, found.get("unavailable"))
    see = tr("web_see", "See")
    gone = found.get("gone") or []
    if gone:
        line = tr("web_home_library_gone", "{path} is not there.").format(path=gone[0])
        return LibraryBlock(fields, line, True, see)
    if summary is None or summary.get("report") is None:
        return LibraryBlock(
            fields,
            tr("web_home_library_never", "Not checked yet."),
            False,
            tr("web_library_check", "Check"),
        )
    moment = _local(summary.get("date"))
    when = when_text(moment) if moment else ""
    points = sum(not f.get("left") for f in summary["report"]["findings"])
    if not points:
        line = tr("web_home_library_clean", "Nothing to report · checked {when}")
        return LibraryBlock(fields, line.format(when=when), False, see)
    line = trn(
        "web_home_library_points",
        points,
        "{n} point to look at",
        "{n} points to look at",
    )
    return LibraryBlock(fields, line, True, see)


@dataclass
class LibraryBlock:
    """ "Your library" on the home page.

    Attributes:
        fields: (name, value, unavailable) of each media type.
        line: The last check: points to look at, nothing to report, not
            checked yet, a folder gone.
        caution: The line is in the caution color.
        key: The text of the key to the library screen.
    """

    fields: List[tuple]
    line: str
    caution: bool
    key: str


class HomeScene(QWidget):
    """The right of the home page: covers waiting, your library, the disks.

    Signals:
        library_clicked: "Your library" was clicked: open the library screen.
    """

    # The covers or the size moved: the window repaints the light.
    light_changed = Signal()
    library_clicked = Signal()

    LIBRARY_ROW = 23

    def __init__(self):
        super().__init__()
        self.inline_light = True
        self.setMinimumWidth(360)
        self._covers: List[Tuple[Optional[QPixmap], str]] = []
        self._disks: List[Disk] = []
        self._room = ""
        self._room_caution = False
        self._color = QColor(128, 128, 128)
        self._library: Optional[LibraryBlock] = None
        self._library_rect = QRectF()
        # "Sort all": a title, a line and a sheet in place of the library.
        self._sheet: Optional[Tuple[str, str, list]] = None
        self.setMouseTracking(True)

    def set_sheet(self, sheet: Optional[Tuple[str, str, list]]) -> None:
        """(title, line, fields) of "Sort all" in place of the library; None
        brings the library back."""
        self._sheet = sheet
        self._fit_height()
        self.update()

    def set_library(self, block: Optional[LibraryBlock]) -> None:
        self._library = block
        self._fit_height()
        self.update()

    def mouseMoveEvent(self, e):  # noqa: N802 - Qt API
        over = self._library_rect.contains(e.position())
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor
        )
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802 - Qt API
        if e.button() == Qt.MouseButton.LeftButton and self._library_rect.contains(
            e.position()
        ):
            self.library_clicked.emit()
            return
        super().mouseReleaseEvent(e)

    def set_covers(self, covers: List[Tuple[Optional[QPixmap], str]]) -> None:
        self._covers = covers[:4]
        self._fit_height()
        if covers:
            pixmap, title = covers[0]
            self._color = dominant_color(pixmap) if pixmap else standin_colors(title)[0]
        self.update()
        self.light_changed.emit()

    def paint_light_into(self, p: QPainter, offset: QPointF, area: QRectF) -> None:
        """The ambient light of the covers, painted in a widget where this
        one is at offset."""
        if not self._covers:
            return
        center = offset + QPointF(self.width() / 2, self.height() * 0.22)
        light = QRadialGradient(center, 420)
        tint = QColor(self._color)
        tint.setAlphaF(0.12)
        light.setColorAt(0, tint)
        tint.setAlphaF(0)
        light.setColorAt(1, tint)
        p.fillRect(area, light)

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        super().resizeEvent(e)
        self.light_changed.emit()

    def set_disks(
        self, disks: List[Disk], room: str = "", caution: bool = False
    ) -> None:
        self._disks = list(disks)
        self._room = room
        self._room_caution = caution
        self._fit_height()
        self.update()

    def _fit_height(self) -> None:
        """As tall as what paintEvent draws: past the window, the column
        scrolls."""
        height = 60
        if self._covers:
            height += 225 + 70
        if self._sheet:
            height += 64 + self.LIBRARY_ROW * len(self._sheet[2]) + 30
        elif self._library:
            height += 34 + self.LIBRARY_ROW * len(self._library.fields) + 44
        if self._disks:
            height += 34 + 80 * len(self._disks)
            if self._room:
                height += 30
        self.setMinimumHeight(height + 24)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        c = _palette(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        # The window paints the background and the light (see LightColumn).
        p.setPen(QPen(parse_color(c["line"]), 1))
        p.drawLine(QPointF(0.5, 0), QPointF(0.5, rect.height()))

        pad = 44
        y = 60.0
        if self._covers:
            w, h = 150, 225
            step = 56
            span = w + step * (len(self._covers) - 1)
            x = (rect.width() - span) / 2
            draw_fan(
                p,
                self._covers,
                x,
                y,
                (w, h),
                step,
                RADIUS["poster"],
                self.devicePixelRatioF(),
            )
            floor = QRadialGradient(QPointF(rect.width() / 2, y + h + 14), span / 2)
            floor.setColorAt(0, QColor(0, 0, 0, 200))
            floor.setColorAt(1, QColor(0, 0, 0, 0))
            p.save()
            p.translate(rect.width() / 2, y + h + 14)
            p.scale(1, 20 / span)
            p.translate(-rect.width() / 2, -(y + h + 14))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(floor)
            p.drawEllipse(QPointF(rect.width() / 2, y + h + 14), span / 2, span / 2)
            p.restore()
            y += h + 70

        label = ui_font(11, 600)
        label.setLetterSpacing(label.SpacingType.AbsoluteSpacing, 0.88)
        label.setCapitalization(label.Capitalization.AllUppercase)
        width = rect.width() - 2 * pad
        self._library_rect = QRectF()
        if self._sheet:
            title, line, fields = self._sheet
            title_font = ui_font(22, 600)
            title_font.setLetterSpacing(title_font.SpacingType.AbsoluteSpacing, -0.66)
            p.setFont(title_font)
            p.setPen(parse_color(c["ink"]))
            p.drawText(QRectF(pad, y, width, 30), Qt.AlignmentFlag.AlignCenter, title)
            y += 32
            p.setFont(ui_font(13))
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(QRectF(pad, y, width, 18), Qt.AlignmentFlag.AlignCenter, line)
            y += 32
            y = self._paint_fields(p, c, pad, y, width, fields) + 30
        elif self._library:
            top = y
            p.setFont(label)
            p.setPen(parse_color(c["ink-faint"]))
            p.drawText(
                QRectF(pad, y, width, 16),
                Qt.AlignmentFlag.AlignCenter,
                tr("web_library_yours", "Your library"),
            )
            y += 34
            y = self._paint_library(p, c, pad, y, width)
            self._library_rect = QRectF(pad, top, width, y - top)
            y += 30

        if not self._disks:
            p.end()
            return
        p.setFont(label)
        p.setPen(parse_color(c["ink-faint"]))
        p.drawText(
            QRectF(pad, y, rect.width() - 2 * pad, 16),
            Qt.AlignmentFlag.AlignCenter,
            tr("home_disks", "Your disks"),
        )
        y += 34
        for disk in self._disks:
            amount = tr("home_used_of", "{0} of {1}").format(
                human_size(disk.used), human_size(disk.total)
            )
            mono = ui_font(13, 400, mono=True, tabular=True)
            # The name gets what the amount leaves, shortened if need be.
            name_room = width - 14 - QFontMetrics(mono).horizontalAdvance(amount) - 12
            name = QFontMetrics(ui_font(13)).elidedText(
                disk.label, Qt.TextElideMode.ElideRight, max(0, int(name_room))
            )
            p.setFont(ui_font(13))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(parse_color(c["ink"]))
            p.drawEllipse(QPointF(pad + 3, y + 8), 3, 3)
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(
                QRectF(pad + 14, y, width - 14, 18),
                Qt.AlignmentFlag.AlignVCenter,
                name,
            )
            p.setFont(mono)
            p.setPen(parse_color(c["ink"]))
            p.drawText(
                QRectF(pad, y, width, 18),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                amount,
            )
            y += 28
            bar = QRectF(pad, y, width, 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(parse_color(c["line-strong"]))
            p.drawRoundedRect(bar, 2, 2)
            share = disk.used / disk.total if disk.total else 0
            p.setBrush(parse_color(c["ink"]))
            p.drawRoundedRect(QRectF(pad, y, width * share, 4), 2, 2)
            if disk.adding and disk.total:
                # What "Sort all" adds, after what is used.
                # At least a few pixels: a small share must still show.
                extra = max(4.0, width * min(disk.adding, disk.free) / disk.total)
                extra = min(extra, width * (1 - share))
                p.setBrush(parse_color(c["accent"]))
                p.drawRoundedRect(QRectF(pad + width * share, y, extra, 4), 2, 2)
            y += 18
            p.setFont(ui_font(13))
            p.setPen(parse_color(c["ink-faint"]))
            free = tr("home_free", "{0} free.").format(human_size(disk.free))
            p.drawText(QRectF(pad, y, width, 18), Qt.AlignmentFlag.AlignVCenter, free)
            y += 34
        if self._room:
            p.setFont(ui_font(13))
            p.setPen(parse_color(c["caution" if self._room_caution else "ink-faint"]))
            p.drawText(
                QRectF(pad, y - 10, width, 40),
                Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                self._room,
            )
        p.end()

    def _paint_library(
        self, p: QPainter, c: dict, pad: float, y: float, width: float
    ) -> float:
        """The dotted sheet of what the library holds, then the line of the
        last check and its key; returns the bottom."""
        assert self._library is not None
        y = self._paint_fields(p, c, pad, y, width, self._library.fields)
        y += 8
        return self._paint_check_line(p, c, pad, y, width)

    def _paint_fields(
        self, p: QPainter, c: dict, pad: float, y: float, width: float, fields
    ) -> float:
        """Lines "name ........ value"; the third of each is True (faint),
        False, or the role of its color."""
        text = ui_font(13)
        mono = ui_font(13, 400, mono=True, tabular=True)
        for name, value, tone in fields:
            role = "ink-faint" if tone is True else (tone or "ink")
            p.setFont(mono)
            value_width = QFontMetrics(mono).horizontalAdvance(value)
            p.setPen(parse_color(c[role]))
            p.drawText(
                QRectF(pad, y, width, 18),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                value,
            )
            p.setFont(text)
            name_width = QFontMetrics(text).horizontalAdvance(name)
            p.setPen(parse_color(c["ink-muted"]))
            p.drawText(QRectF(pad, y, width, 18), Qt.AlignmentFlag.AlignVCenter, name)
            dots = QPen(parse_color(c["line-strong"]), 1, Qt.PenStyle.DotLine)
            p.setPen(dots)
            left = pad + name_width + 8
            right = pad + width - value_width - 8
            if right > left:
                p.drawLine(QPointF(left, y + 13.5), QPointF(right, y + 13.5))
            y += self.LIBRARY_ROW
        return y

    def _paint_check_line(
        self, p: QPainter, c: dict, pad: float, y: float, width: float
    ) -> float:
        assert self._library is not None
        text = ui_font(13)
        # The line of the last check, and a small key to the library screen.
        key_font = ui_font(12, 600)
        key_width = QFontMetrics(key_font).horizontalAdvance(self._library.key) + 22
        key = QRectF(pad + width - key_width, y, key_width, 26)
        p.setPen(QPen(parse_color(c["line-strong"]), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(key.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.setFont(key_font)
        p.setPen(parse_color(c["ink"]))
        p.drawText(key, Qt.AlignmentFlag.AlignCenter, self._library.key)
        p.setFont(text)
        p.setPen(parse_color(c["caution"] if self._library.caution else c["ink-muted"]))
        line = QFontMetrics(text).elidedText(
            self._library.line,
            Qt.TextElideMode.ElideMiddle,
            int(width - key_width - 12),
        )
        p.drawText(QRectF(pad, y, width, 26), Qt.AlignmentFlag.AlignVCenter, line)
        return y + 26


class HomePage(QWidget):
    """The first screen: what there is to sort, by media type.

    Signals:
        navigate(int): Open the page of this index.
        open_group(MediaGroup, list): Send files of a dropped group to the
            page of their type.
    """

    navigate = Signal(int)
    open_group = Signal(object, list)
    # "Your library" was clicked.
    library_requested = Signal()
    # "See History" after "Sort all".
    history_requested = Signal()
    # The light of the page moved: the window paints it again.
    light_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self._detector = MediaTypeDetector()
        self._detection_runner = WorkerRunner(self)
        self._disk_runner = WorkerRunner(self)
        self._undo_runner = WorkerRunner(self)
        self._count_runner = WorkerRunner(self)
        self._library_store = None
        # "Sort all": None, confirm, sorting or sorted.
        self._sort_state: Optional[str] = None
        self._sort_items: List[SortItem] = []
        self._sort_stop = False
        self._sorted_at = ""
        # Disks with what "Sort all" adds, the line under them, its tone.
        self._sort_room: Tuple[List[Disk], str, bool] = ([], "", False)
        # (page index, name, page, square covers) of each media type.
        self._pages: List[Tuple[int, Callable[[], str], object, bool]] = []
        self._report: Optional[DetectionReport] = None
        self._analyzing = False
        self._nothing_found = False
        self._disks: List[Disk] = []
        self._build()
        self.setAcceptDrops(True)

    # ---------------------------------------------------------------- UI

    def _build(self) -> None:
        columns = QHBoxLayout(self)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)

        scroll = QScrollArea()
        thin_scroll_bar(scroll)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setStyleSheet("background: transparent;")
        content = QWidget()
        content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        left = QVBoxLayout(content)
        left.setContentsMargins(26, 40, 26, 24)
        left.setSpacing(0)
        scroll.setWidget(content)

        head = QVBoxLayout()
        head.setContentsMargins(14, 0, 14, 0)
        head.setSpacing(10)
        self._hello = QLabel()
        hello = ui_font(11, 600)
        hello.setLetterSpacing(hello.SpacingType.AbsoluteSpacing, 0.88)
        hello.setCapitalization(hello.Capitalization.AllUppercase)
        self._hello.setFont(hello)
        head.addWidget(self._hello)
        self._title = QLabel()
        title = ui_font(52, 650)
        title.setLetterSpacing(title.SpacingType.AbsoluteSpacing, -2.08)
        self._title.setFont(title)
        self._title.setWordWrap(True)
        head.addWidget(self._title)
        self._lead = QLabel()
        self._lead.setFont(ui_font(17))
        self._lead.setWordWrap(True)
        head.addWidget(self._lead)
        # The progress of "Sort all", all types together.
        self._sort_bar = QProgressBar()
        self._sort_bar.setObjectName("Progress")
        self._sort_bar.setFixedHeight(4)
        self._sort_bar.setTextVisible(False)
        self._sort_bar.setVisible(False)
        head.addSpacing(8)
        head.addWidget(self._sort_bar)
        left.addLayout(head)
        left.addSpacing(28)

        self._rows_box = QVBoxLayout()
        self._rows_box.setSpacing(2)
        left.addLayout(self._rows_box)
        self._rows: List[TypeRow] = []

        self._check_label = QLabel()
        self._check_label.setFont(hello)
        self._check_label.setContentsMargins(14, 24, 14, 8)
        self._check_label.setVisible(False)
        left.addWidget(self._check_label)
        self._checks = QVBoxLayout()
        self._checks.setSpacing(2)
        left.addLayout(self._checks)

        self._band = QFrame()
        self._band.setObjectName("HomeBand")
        band = QHBoxLayout(self._band)
        band.setContentsMargins(18, 12, 12, 12)
        band.setSpacing(16)
        self._band_text = QLabel()
        self._band_text.setFont(ui_font(14))
        self._band_text.setWordWrap(True)
        self._band_text.setTextFormat(Qt.TextFormat.RichText)
        band.addWidget(self._band_text, 1)
        self._undo_btn = KeyButton("", small=True)
        self._undo_btn.clicked.connect(self._undo_last)
        band.addWidget(self._undo_btn)
        left.addSpacing(20)
        left.addWidget(self._band)
        left.addStretch()

        # The action stays at the bottom, out of the scrolled part.
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 24)
        column.setSpacing(0)
        column.addWidget(scroll, 1)
        # Side by side, or the note under the key in a narrow window.
        actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._actions = actions
        actions.setContentsMargins(40, 16, 40, 0)
        actions.setSpacing(12)
        # "Sort all" when files are ready; "Sort" on its confirm step.
        self._sort_btn = KeyButton("", primary=True)
        self._sort_btn.clicked.connect(self._on_sort_key)
        self._sort_btn.setVisible(False)
        actions.addWidget(self._sort_btn)
        self._history_btn = KeyButton("")
        self._history_btn.clicked.connect(self.history_requested.emit)
        self._history_btn.setVisible(False)
        actions.addWidget(self._history_btn)
        # After "Sort all": the first page with files waiting for an answer.
        self._waiting_btn = KeyButton("")
        self._waiting_btn.clicked.connect(self._open_waiting)
        self._waiting_btn.setVisible(False)
        actions.addWidget(self._waiting_btn)
        self._waiting_index: Optional[int] = None
        self._choose_btn = KeyButton("", primary=True)
        self._choose_btn.set_shortcut(shortcut_label("O"))
        self._choose_btn.clicked.connect(self._browse)
        actions.addWidget(self._choose_btn)
        # Cancel, Stop or Close of "Sort all".
        self._back_btn = KeyButton("")
        self._back_btn.clicked.connect(self._on_back_key)
        self._back_btn.setVisible(False)
        actions.addWidget(self._back_btn)
        self._note = QLabel()
        self._note.setFont(ui_font(13))
        self._note.setWordWrap(True)
        actions.addWidget(self._note, 1)
        column.addLayout(actions)
        columns.addLayout(column, 1)

        self._scene = HomeScene()
        self._scene.inline_light = True
        self._scene.light_changed.connect(self.light_changed.emit)
        self._scene.library_clicked.connect(self.library_requested.emit)
        # In a scroll area: a computer with many disks makes it taller than
        # the window.
        scene_scroll = QScrollArea()
        thin_scroll_bar(scene_scroll)
        scene_scroll.setWidgetResizable(True)
        scene_scroll.setFrameShape(QFrame.Shape.NoFrame)
        scene_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scene_scroll.setFixedWidth(side_width(1440))
        scene_scroll.setWidget(self._scene)
        scene_scroll.viewport().setStyleSheet("background: transparent;")
        scene_scroll.verticalScrollBar().valueChanged.connect(self.light_changed)
        self._scene_scroll = scene_scroll
        columns.addWidget(scene_scroll)

        shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        shortcut.activated.connect(self._browse)
        for keys, slot in (
            ("Ctrl+Return", self._start_sort),
            ("Ctrl+Enter", self._start_sort),
            ("Escape", self._on_escape),
        ):
            QShortcut(QKeySequence(keys), self).activated.connect(slot)
        self.retranslateUi()

    def set_pages(
        self, pages: List[Tuple[int, Callable[[], str], object, bool]]
    ) -> None:
        """The media pages, in the order of the navigation: (index, name,
        page, square covers)."""
        self._pages = pages
        for row in self._rows:
            row.deleteLater()
        self._rows = []
        for index, _name, _page, square in pages:  # noqa: B007
            row = TypeRow(square)
            row.open_clicked.connect(lambda i=index: self.navigate.emit(i))
            self._rows_box.addWidget(row)
            self._rows.append(row)
            if hasattr(_page, "rename_finished"):
                _page.rename_progress.connect(  # type: ignore[attr-defined]
                    lambda done, total, pg=_page: self._on_sort_progress(
                        pg, done, total
                    )
                )
                _page.rename_finished.connect(  # type: ignore[attr-defined]
                    lambda report, pg=_page: self._on_sort_finished(pg, report)
                )
        self.update_summary()

    def _restyle(self) -> None:
        c = _palette(self)
        for label, role in (
            (self._hello, "ink-faint"),
            (self._title, "ink"),
            (self._lead, "ink-muted"),
            (self._check_label, "ink-faint"),
            (self._note, "ink-muted"),
            (self._band_text, "ink-muted"),
        ):
            label.setStyleSheet(f"color: {c[role]}; background: transparent;")
        self._band.setStyleSheet(
            f"#HomeBand {{ background: {c['surface']}; border: 1px solid {c['line']};"
            f" border-radius: 14px; }}"
        )
        # Its sentence holds colors of the theme.
        self._update_band()

    def resizeEvent(self, e):  # noqa: N802 - Qt API
        """The scene, the title and the key follow the size of the page."""
        super().resizeEvent(e)
        self._scene_scroll.setFixedWidth(side_width(self.width()))
        fit_display([self._title], self.width())
        narrow = self.width() - side_width(self.width()) < 560
        self._actions.setDirection(
            QBoxLayout.Direction.TopToBottom
            if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        self._actions.setAlignment(
            self._choose_btn,
            Qt.AlignmentFlag.AlignLeft if narrow else Qt.AlignmentFlag(0),
        )

    def changeEvent(self, e):  # noqa: N802 - Qt API
        super().changeEvent(e)
        if e.type() in (e.Type.StyleChange, e.Type.PaletteChange):
            self._restyle()

    def light_source(self):
        """The widget whose light the window paints, or None (see
        main_window.LightColumn)."""
        return self._scene

    def retranslateUi(self) -> None:
        self._choose_btn.setText(tr("batch_choose_folder", "Choose a folder"))
        self._history_btn.setText(tr("home_sort_see_history", "See History"))
        self._waiting_btn.setText(tr("home_sort_see_waiting", "See what waits"))
        self._undo_btn.setText(tr("home_undo_last", "Undo this rename"))
        self._check_label.setText(tr("drop_to_check", "To check"))
        self._note.setText(
            tr("home_note", "You can also drop files anywhere on the window.")
        )
        self.update_summary()

    # ------------------------------------------------------------ Content

    def set_library_store(self, store) -> None:
        """The store of the library check, for "Your library"."""
        self._library_store = store
        self._update_library()

    def refresh(self) -> None:
        """Read the pages, the last rename, the disks and the counts of the
        library again."""
        self.update_summary()
        self._update_band()
        self._disk_runner.run(
            DiskWorker(destination_folders()), self._on_disks, lambda _e: None
        )
        self._update_library()
        self.count_library()

    def count_library(self) -> None:
        """Count the library in the background when the history changed
        since the last count (the last one shows meanwhile)."""
        store = self._library_store
        if store is None or self._count_runner.is_running():
            return
        try:
            due = store.counts_due()
        except Exception as exc:  # noqa: BLE001 - the home page must open
            logger.warning("Could not read the library counts: %s", exc)
            return
        if not due:
            return
        from sok.ui.workers.library_worker import LibraryTaskWorker

        self._count_runner.run(
            LibraryTaskWorker(store.count),
            lambda _result: self._update_library(),
            lambda _error: None,
        )

    def _update_library(self) -> None:
        self._scene.set_library(library_block(self._library_store))

    def update_summary(self) -> None:
        """Sentence, rows and scene from what the pages have to sort."""
        total = ready = waiting = 0
        covers: List[Tuple[Optional[QPixmap], str]] = []
        movie_sizes: List[int] = []
        summaries = []
        for row, (index, name, page, _square) in zip(self._rows, self._pages):
            summary: PageSummary = page.summary()  # type: ignore[attr-defined]
            row.set_summary(name(), summary)
            summaries.append(summary)
            total += summary.total
            ready += summary.ready
            waiting += summary.waiting
            if summary.covers:
                covers.append(summary.covers[0])
            if index == 2 and summary.total:
                movie_sizes.append(summary.size // summary.total)
        # Nothing to sort: the screen is a sentence and an action.
        for row in self._rows:
            row.setVisible(bool(total))
        self._hello.setText(self._hello_text())
        if self._analyzing:
            self._title.setText(tr("home_sorting", "Sorting the files…"))
            self._lead.setText("")
        elif total:
            self._title.setText(
                trn("home_title", total, "{n} item to sort.", "{n} items to sort.")
            )
            parts = []
            if ready:
                parts.append(
                    trn("batch_recognized", ready, "{n} recognized.", "{n} recognized.")
                )
            if waiting:
                parts.append(
                    trn(
                        "batch_waiting",
                        waiting,
                        "{n} waits for your answer.",
                        "{n} wait for your answer.",
                    )
                )
            self._lead.setText(" ".join(parts))
        else:
            self._title.setText(tr("home_empty_title", "Drop everything here."))
            self._lead.setText(
                tr(
                    "home_empty_text",
                    "Movies, TV shows, music, books, games: S.O.K recognizes each "
                    "file and sends it to the right screen.",
                )
            )
        if self._nothing_found:
            self._lead.setText(
                tr(
                    "drop_nothing_found",
                    "No media file recognized. Accepted files: {extensions}.",
                ).format(extensions=", ".join(self._detector.supported_extensions))
            )
        self._scene.set_covers(covers)
        room = ""
        if movie_sizes and self._disks:
            average = sum(movie_sizes) / len(movie_sizes)
            if average:
                count = int(self._disks[0].free / average)
                room = trn(
                    "home_room_movies",
                    count,
                    "Room left for about {n} movie of this size.",
                    "Room left for about {n} movies of this size.",
                )
        self._scene.set_disks(self._disks, room)
        self._render_sort(summaries, ready, waiting)
        self._restyle()

    def _hello_text(self) -> str:
        name = first_name()
        hello = (
            tr("home_hello_name", "Hello {0}").format(name)
            if name
            else tr("home_hello", "Hello")
        )
        operations = renames(get_history().operations())
        if not operations:
            return hello
        try:
            moment = datetime.fromisoformat(operations[0].date)
        except ValueError:
            return hello
        last = tr("home_last_rename", "last rename {0}").format(when_text(moment))
        return f"{hello} · {last}"

    def _update_band(self) -> None:
        if self._sort_state is not None:
            self._band.setVisible(False)
            return
        operations = renames(get_history().operations())
        op = operations[0] if operations else None
        if op is None or op.undone:
            self._band.setVisible(False)
            return
        try:
            moment = datetime.fromisoformat(op.date)
        except ValueError:
            self._band.setVisible(False)
            return
        c = _palette(self)
        moved = [m for m in op.moves if not m.follows]
        targets = [Path(m.target).parent for m in moved] or [
            Path(op.moves[0].target).parent
        ]
        try:
            folder = Path(os.path.commonpath([str(t) for t in targets]))
        except ValueError:
            folder = targets[0]
        when = when_text(moment)
        sentence = trn(
            "home_band",
            len(moved),
            "{when}, {n} file sorted",
            "{when}, {n} files sorted",
        ).replace("{when}", when[:1].upper() + when[1:])
        path = (
            f"<span style='font-family: \"{Theme.MONO}\"'>{display_path(folder)}</span>"
        )
        to = tr("home_band_to", "to {path}.").format(path=path)
        self._band_text.setText(
            f"<span style='color: {c['ink']}'>{sentence}</span> {to}"
        )
        self._band.setVisible(True)
        self._last_operation = op.id

    def _undo_last(self) -> None:
        op_id = getattr(self, "_last_operation", None)
        if op_id:
            undo_operation(
                self, self._undo_runner, op_id, on_done=lambda _r: self.refresh()
            )

    def _on_disks(self, disks: List[Disk]) -> None:
        self._disks = disks
        self.update_summary()

    # -------------------------------------------------------------- Drops

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, tr("select_folder_dialog", "Add folder")
        )
        if folder:
            self._analyze([Path(folder)])

    def dragEnterEvent(self, event):  # noqa: N802 - Qt API
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802 - Qt API
        self._analyze([Path(u.toLocalFile()) for u in event.mimeData().urls()])
        event.acceptProposedAction()

    def _analyze(self, paths: List[Path]) -> None:
        self._analyzing = True
        self._nothing_found = False
        self.update_summary()
        worker = DetectionWorker(paths, self._detector)
        self._detection_runner.run(worker, self._on_analyzed, self._on_analyze_error)

    def _on_analyzed(self, report: DetectionReport) -> None:
        """Send each group to its page; keep the files to check here."""
        self._analyzing = False
        self._nothing_found = report.total_files == 0
        for group in report.groups:
            self.open_group.emit(group, list(group.files))
        self._report = report
        self._show_checks()
        self.update_summary()

    def _on_analyze_error(self, error: str) -> None:
        self._analyzing = False
        self.update_summary()
        self._lead.setText(
            tr("drop_error", "The files could not be analyzed: {error}").format(
                error=error
            )
        )

    def _show_checks(self) -> None:
        while self._checks.count():
            item = self._checks.takeAt(0)
            widget = item.widget() if item else None
            if widget is not None:
                widget.deleteLater()
        to_check = self._report.to_check if self._report else []
        self._check_label.setVisible(bool(to_check))
        for detected in to_check:
            row = CheckRow(detected)
            row.confirmed.connect(lambda kind, d=detected: self._confirm(d, kind))
            self._checks.addWidget(row)

    def _confirm(self, detected: DetectedFile, kind: ContentType) -> None:
        """Send a file to check to the page of the chosen type."""
        if self._report is None:
            return
        self._detector.confirm(self._report, detected, kind)
        group = next((g for g in self._report.groups if detected.path in g.files), None)
        if group is not None:
            self.open_group.emit(group, [detected.path])
        self._show_checks()
        self.update_summary()

    # ----------------------------------------------------------- Sort all

    def ask_sort_all(self) -> None:
        """Show the confirm step of "Sort all" (⇧⌘R): what is ready on each
        media page, where it goes. Nothing moves before "Sort"."""
        if self._sort_state == "sorting" or self._analyzing:
            return
        items = []
        for row, (_index, _name, page, _square) in zip(self._rows, self._pages):
            plan_of = getattr(page, "ready_plan", None)
            plan = plan_of() if plan_of is not None else None
            if plan is not None and plan.count:
                items.append(SortItem(row, page, plan))
        if not items:
            return
        self._sort_items = items
        self._sort_state = "confirm"
        self._sort_stop = False
        self._sort_room = self._room_after(items)
        self.update_summary()

    def _room_after(self, items: List[SortItem]) -> Tuple[List[Disk], str, bool]:
        """The disks with what "Sort all" adds to each, and the line under
        them: the room left, or what is missing (caution)."""
        mode = get_config_manager().get("file_mode", "move")
        moves = [
            (file, size, item.plan.destination)
            for item in items
            if item.plan.destination is not None
            for file, size in item.plan.sizes
        ]
        try:
            needed = room_needed(moves, mode)
        except Exception as exc:  # noqa: BLE001 - the step must show
            logger.debug("Room after sorting not read: %s", exc)
            needed = {}
        disks = [replace(d, adding=needed.get(d.root, 0)) for d in self._disks]
        lines = []
        short = False
        for disk in disks:
            if not disk.adding:
                continue
            if disk.adding > disk.free:
                short = True
                lines.append(
                    tr(
                        "home_sort_room_short",
                        "Not enough room on {disk}: {size} missing.",
                    ).format(disk=disk.label, size=human_size(disk.adding - disk.free))
                )
            else:
                lines.append(
                    tr(
                        "home_sort_room", "After sorting: {size} free on {disk}."
                    ).format(size=human_size(disk.free - disk.adding), disk=disk.label)
                )
        return disks, " ".join(lines), short

    def _open_waiting(self) -> None:
        if self._waiting_index is not None:
            self.navigate.emit(self._waiting_index)

    def _start_sort(self) -> None:
        if self._sort_state != "confirm" or not self.isVisible():
            return
        for item in self._sort_items:
            if item.plan.destination is None:
                item.state = "skipped"
        self._sort_state = "sorting"
        self._sort_next()

    def _sort_next(self) -> None:
        """Start the next media page; the end after the last one."""
        for item in self._sort_items:
            if item.state != "waiting":
                continue
            if self._sort_stop:
                item.state = "skipped"
                continue
            item.state = "current"
            item.total = item.plan.files
            self.update_summary()
            if item.page.sort_ready():  # type: ignore[attr-defined]
                return
            item.state = "skipped"
        self._sort_state = "sorted"
        self._sorted_at = datetime.now().strftime("%H:%M")
        self.refresh()

    def _current_item(self, page) -> Optional[SortItem]:
        if self._sort_state != "sorting":
            return None
        return next(
            (i for i in self._sort_items if i.page is page and i.state == "current"),
            None,
        )

    def _on_sort_progress(self, page, done: int, total: int) -> None:
        item = self._current_item(page)
        if item is not None:
            item.done, item.total = done, total
            self.update_summary()

    def _on_sort_finished(self, page, report: dict) -> None:
        item = self._current_item(page)
        if item is None:
            return
        if "error" in report:
            item.state = "failed"
            item.missed = item.plan.files
        else:
            item.state = "done"
            item.sorted = int(report.get("success", 0))
            item.missed = len(report.get("errors", [])) + len(report.get("skipped", []))
        if report.get("stopped"):
            self._sort_stop = True
        self._sort_next()

    def _on_sort_key(self) -> None:
        if self._sort_state == "confirm":
            self._start_sort()
        else:
            self.ask_sort_all()

    def _on_back_key(self) -> None:
        if self._sort_state == "sorting":
            self._sort_stop = True
            self._back_btn.setEnabled(False)
            for item in self._sort_items:
                if item.state == "current":
                    item.page.stop_sort()  # type: ignore[attr-defined]
        else:
            self._close_sort()

    def _on_escape(self) -> None:
        if self._sort_state in ("confirm", "sorted"):
            self._close_sort()

    def _close_sort(self) -> None:
        self._sort_state = None
        self._sort_items = []
        self._back_btn.setEnabled(True)
        self.update_summary()
        self._update_band()

    def hideEvent(self, e):  # noqa: N802 - Qt API
        # Back on the home page, the step asked or the result is gone.
        if self._sort_state in ("confirm", "sorted"):
            self._close_sort()
        super().hideEvent(e)

    def _ready_note(
        self, summaries: List[PageSummary], ready: int, waiting: int
    ) -> str:
        parts = []
        for (_index, _name, page, _square), summary in zip(self._pages, summaries):
            words = READY_WORDS.get(getattr(page, "kind", ""))
            if summary.ready and words:
                parts.append(trn(words[0], summary.ready, words[1], words[2]))
        note = trn(
            "home_sort_note", ready, "{n} ready: {parts}.", "{n} ready: {parts}."
        ).replace("{parts}", ", ".join(parts))
        if waiting:
            note += " " + trn(
                "home_sort_stays",
                waiting,
                "The one waiting for your answer stays where it is.",
                "The {n} waiting for your answer stay where they are.",
            )
        return note

    def _mode_word(self) -> str:
        mode = get_config_manager().get("file_mode", "move")
        key, default = {
            "copy": ("file_mode_copy", "Copy"),
            "link": ("file_mode_link", "Hard link"),
        }.get(mode, ("file_mode_move", "Move"))
        return tr(key, default)

    def _render_sort(
        self, summaries: List[PageSummary], ready: int, waiting: int
    ) -> None:
        """Keys, texts, rows and scene of "Sort all" (or of the home page
        without it)."""
        state = self._sort_state
        self._back_btn.setVisible(state is not None)
        self._history_btn.setVisible(state == "sorted")
        self._sort_bar.setVisible(state == "sorting")
        self._waiting_index = None
        if state == "sorted":
            for (index, _name, _page, _square), summary in zip(self._pages, summaries):
                if summary.waiting:
                    self._waiting_index = index
                    break
        self._waiting_btn.setVisible(self._waiting_index is not None)
        self._choose_btn.setVisible(state is None)
        if state is None:
            for row in self._rows:
                row.set_override(None)
            self._scene.set_sheet(None)
            can_sort = bool(ready) and not self._analyzing
            self._sort_btn.setVisible(can_sort)
            self._sort_btn.setText(tr("home_sort_all", "Sort all"))
            self._sort_btn.set_count(ready if can_sort else None)
            self._sort_btn.set_shortcut(sort_all_label())
            self._choose_btn.set_primary(not can_sort)
            self._note.setText(
                self._ready_note(summaries, ready, waiting)
                if can_sort
                else tr("home_note", "You can also drop files anywhere on the window.")
            )
            return

        items = self._sort_items
        shown = {id(i.row): i for i in items}
        for row in self._rows:
            item = shown.get(id(row))
            row.setVisible(item is not None)
            if item is not None:
                row.set_override(self._row_text(item))
        self._band.setVisible(False)
        files = sum(i.plan.files for i in items if i.plan.destination is not None)
        size = sum(i.plan.size for i in items if i.plan.destination is not None)
        sorting = [i for i in items if i.plan.destination is not None]
        self._note.setText(
            trn(
                "home_sort_stays",
                waiting,
                "The one waiting for your answer stays where it is.",
                "The {n} waiting for your answer stay where they are.",
            )
            if waiting and state == "confirm"
            else ""
        )
        if state == "confirm":
            self._hello.setText(tr("home_sort_all", "Sort all"))
            self._title.setText(
                trn("home_sort_title", files, "{n} file to sort.", "{n} files to sort.")
            )
            self._lead.setText(
                tr(
                    "home_sort_lead",
                    "Each goes to the destination folder of its type ({mode}). "
                    "Nothing moves before “Sort”.",
                ).format(mode=self._mode_word().lower())
            )
            self._sort_btn.setVisible(bool(files))
            self._sort_btn.setText(tr("home_sort_go", "Sort"))
            self._sort_btn.set_count(files or None)
            self._sort_btn.set_shortcut("⌘↩" if IS_MACOS else "Ctrl ↩")
            self._back_btn.setText(tr("batch_cancel", "Cancel"))
        elif state == "sorting":
            done = sum(i.sorted for i in items) + sum(
                i.done for i in items if i.state == "current"
            )
            self._hello.setText(tr("home_sort_all", "Sort all"))
            self._title.setText(
                tr("home_sort_running", "Sorting… {done} of {total}.").format(
                    done=done, total=files
                )
            )
            self._lead.setText(
                tr(
                    "home_sort_running_lead",
                    "Type by type. You can go to another page, the sorting goes on.",
                )
            )
            self._sort_btn.setVisible(False)
            self._back_btn.setText(tr("batch_stop", "Stop"))
            self._sort_bar.setMaximum(max(1, files))
            self._sort_bar.setValue(min(done, files))
        else:
            sorted_files = sum(i.sorted for i in items)
            renames = sum(1 for i in items if i.sorted)
            self._hello.setText(
                tr("home_sorted_at", "Sorted at {time}").format(time=self._sorted_at)
            )
            self._title.setText(
                trn(
                    "home_sorted_title",
                    sorted_files,
                    "{n} file sorted.",
                    "{n} files sorted.",
                )
            )
            lead = (
                trn(
                    "home_sorted_lead",
                    renames,
                    "One rename in the History: it can be undone.",
                    "{n} renames in the History, one per type: each can be undone "
                    "on its own.",
                )
                if renames
                else ""
            )
            if self._sort_stop:
                lead = (
                    lead
                    + " "
                    + tr("home_sorted_stopped", "Stopped: what is sorted stays sorted.")
                ).strip()
            self._lead.setText(lead)
            self._sort_btn.setVisible(False)
            self._history_btn.setVisible(bool(renames))
            self._history_btn.set_primary(bool(renames))
            self._back_btn.setText(tr("web_close", "Close"))
        if state == "sorted":
            self._scene.set_sheet(None)
            return
        if state == "confirm":
            disks, room, short = self._sort_room
            self._scene.set_disks(disks or self._disks, room, short)
        stays = [
            (
                tr("home_sort_sheet_stays", "Stays"),
                trn("home_to_check", waiting, "{n} to check", "{n} to check"),
                "caution",
            )
        ]
        self._scene.set_sheet(
            (
                tr("home_sort_all", "Sort all"),
                f"{trn('home_sort_files', files, '{n} file', '{n} files')}"
                f" · {human_size(size)}",
                [
                    (tr("web_mode", "Mode"), self._mode_word().lower(), False),
                    (
                        tr("home_sort_sheet_history", "In the History"),
                        trn(
                            "home_sort_sheet_renames",
                            len(sorting),
                            "{n} rename",
                            "{n} renames, one per type",
                        ),
                        False,
                    ),
                ]
                + (stays if waiting else []),
            )
        )

    def _row_text(self, item: SortItem) -> Tuple[str, str, str]:
        """(line, tone, right text) of a row in "Sort all"."""
        plan = item.plan
        size = human_size(plan.size) if plan.size else ""
        if plan.destination is None:
            return (
                tr("home_sort_no_destination", "No destination folder: it stays."),
                "caution",
                size,
            )
        where = display_path(plan.destination)
        files = trn("home_sort_files", plan.files, "{n} file", "{n} files")
        if item.state == "waiting":
            if self._sort_state == "confirm":
                return (f"{files} → {where}", "ink-muted", size)
            return (tr("home_sort_waiting", "Waiting"), "ink-faint", size)
        if item.state == "current":
            return (
                tr("home_sort_current", "{done} of {total}").format(
                    done=item.done, total=item.total
                ),
                "accent-text",
                size,
            )
        if item.state == "failed" or (item.state == "done" and item.missed):
            missed = trn(
                "home_sort_missed", item.missed, "{n} not sorted", "{n} not sorted"
            )
            if item.sorted:
                done = trn("home_sort_done", item.sorted, "{n} sorted", "{n} sorted")
                missed = f"{done} · {missed}"
            return (missed, "caution", where)
        if item.state == "done":
            done = trn("home_sort_done", item.sorted, "{n} sorted", "{n} sorted")
            return (f"{done} → {where}", "ink-muted", "")
        return (tr("home_sort_not_reached", "Not sorted"), "ink-faint", size)

    def stop_workers(self) -> None:
        self._count_runner.stop()
        self._detection_runner.stop()
        self._disk_runner.stop()
        self._undo_runner.stop()

    def closeEvent(self, event):  # noqa: N802 - Qt API
        self.stop_workers()
        super().closeEvent(event)
