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
S.O.K - Main Interface
Frameless / Modern Style
"""

import sys
from ctypes.wintypes import MSG
from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QFrame,
    QApplication,
    QSizePolicy,
    QStyle,
    QStyleOption,
)
from PySide6.QtCore import (
    QEvent,
    Qt,
    QTimer,
    QPoint,
    QPointF,
    QRectF,
)
from PySide6.QtGui import (
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QShortcut,
)

from sok.ui.theme import Theme, APP_ICON, palette, tone_stylesheet
from sok.ui.platform import (
    IS_LINUX,
    IS_MACOS,
    IS_WINDOWS,
    MACOS_TITLEBAR_HEIGHT,
    SYSTEM_THEME,
    apply_color_scheme,
    hide_native_title,
    is_dark_theme,
    round_native_corners,
    use_native_title_bar,
    use_srgb_windows,
)
from sok.ui.macos_menu import MacMenuBar
from sok.ui.components.base import parse_color
from sok.ui.components.nav import NavBar
from sok.ui.responsive import MAX_CONTENT_WIDTH, CenteredColumn
from sok.ui.components.window import WindowControlButton
from sok.ui.tokens import SPACE
from sok.ui.controllers.window_chrome import (
    ResizeGrips,
    hit_test_resize,
    lparam_point,
)
from sok.ui.pages.home_page import HomePage
from sok.ui.pages.batch_page import BatchPage
from sok.ui.pages.movies_page import MoviesPage
from sok.ui.pages.series_page import SeriesPage
from sok.ui.pages.books_page import BooksPage
from sok.ui.pages.games_page import GamesPage
from sok.ui.pages.music_page import MusicPage
from sok.ui.pages.settings_page import SettingsPage
from sok.ui.pages.history_page import HistoryPage
from sok.ui.pages.library_page import LibraryPage
from sok.ui.components.integrations.discord import setup_discord_rpc
from sok.ui.components.integrations.updates import check_and_show_updates
from sok.config import get_config_manager
from sok.core.interfaces import ContentType
from sok.file_operations.detection import MediaGroup
from sok.ui.i18n import tr, reload_language

# Page of the stack that organizes each kind of detected file.
# Index of the history page in the stack.
HOME_PAGE = 0
SETTINGS_PAGE = 6
HISTORY_PAGE = 7
LIBRARY_PAGE = 8
# Media pages in the order of the navigation: Movies, TV shows, Music,
# Books, Games.
NAV_PAGES = (2, 1, 3, 4, 5)

PAGE_BY_KIND = {
    ContentType.EPISODE: 1,
    ContentType.MOVIE: 2,
    ContentType.ALBUM: 3,
    ContentType.TRACK: 3,
    ContentType.BOOK: 4,
    ContentType.GAME: 5,
}


# Width of each window key (minimize, maximize, close) on Windows and Linux.
WINDOW_KEY_WIDTH = 46


class LightColumn(QWidget):
    """The column of the navigation and the pages, which paints their
    background (from the stylesheet) and the light of the page open over
    all of it: under the navigation, the list and the margins, so the light
    of a scene fades out instead of stopping at the edge of its column.

    A page gives the widget of its light with light_source(): a widget with
    paint_light_into(p, offset, area), or None. A page whose light can
    crossfade gives instead lights(): (widget, opacity) pairs.
    """

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self._window = window
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def paintEvent(self, e):  # noqa: N802 - Qt API
        option = QStyleOption()
        option.initFrom(self)
        p = QPainter(self)
        self.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, p, self)
        pages = getattr(self._window, "_pages", None)
        page = pages.currentWidget() if pages is not None else None
        get_lights = getattr(page, "lights", None)
        if get_lights is not None:
            lights = get_lights()
        else:
            get_source = getattr(page, "light_source", None)
            source = get_source() if get_source is not None else None
            lights = []
            if source is not None and source.isVisible():
                lights.append((source, 1.0))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Inside the rounded corners of the see-through window (Linux).
        radius = getattr(self._window, "outer_radius", 0)
        if radius:
            corners = QPainterPath()
            corners.addRoundedRect(QRectF(self.rect()), radius, radius)
            p.setClipPath(corners)
        for source, opacity in lights:
            p.setOpacity(opacity)
            offset = QPointF(source.mapTo(self, QPoint(0, 0)))
            source.paint_light_into(p, offset, QRectF(self.rect()))
        p.end()


class MainWindow(QMainWindow):
    """Main application window for S.O.K.

    Frameless window with custom chrome, sidebar navigation,
    and page stack for organizing media files.

    Attributes:
        dark: Whether dark theme is active.
        c: Current color theme dictionary.
        rpc: Discord Rich Presence instance (if enabled).
    """

    def __init__(self):
        """Initialize the main application window.

        Sets up theme, window properties, and builds the UI.
        """
        super().__init__()

        self._config = get_config_manager()
        theme_pref = self._config.get("theme", SYSTEM_THEME)
        apply_color_scheme(theme_pref)

        self.dark = is_dark_theme(theme_pref)
        self.c = self._palette(self.dark)
        self._theme_name = theme_pref

        self._drag_pos = None

        self._setup_window()
        self._build()
        self._mac_menu = MacMenuBar(self) if IS_MACOS else None
        style_hints = QApplication.styleHints()
        if style_hints:
            style_hints.colorSchemeChanged.connect(self._on_system_scheme_changed)
        self._style()
        self._setup_services()

    def _setup_window(self):
        """Configure window properties.

        Sets title, size, flags for frameless window, and icon.
        """
        self.setWindowTitle("S.O.K")
        self.resize(950, 680)
        self.setMinimumSize(850, 550)

        if IS_MACOS:
            use_native_title_bar(self)
        else:
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
            # Windows rounds the corners of an opaque window itself (see
            # round_native_corners); Linux has the see-through one, which
            # draws them.
            if not IS_WINDOWS:
                self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        if APP_ICON.exists():
            self.setWindowIcon(QIcon(str(APP_ICON)))

    def _setup_services(self):
        """Initialize optional services.

        Sets up Discord Rich Presence and update checker if enabled.
        """
        if self._config.get("use_discord_rpc"):
            self.rpc = setup_discord_rpc(
                self._config.get("client_id_discord"), auto_connect=True
            )
        else:
            self.rpc = None

        if self._config.get("check_updates"):
            QTimer.singleShot(2000, lambda: check_and_show_updates(self))

        # The check of the library at launch, when it is on in the settings
        # and the last check is over a week old.
        if self._library.store.due_at_launch():
            QTimer.singleShot(3000, lambda: self._library.start_check(auto=True))

    def _build(self):
        """Build the main window layout.

        Creates central widget with sidebar and content area.
        """
        central = QWidget()
        central.setObjectName("Central")
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        right_col = self._build_right_column()
        main_layout.addWidget(right_col, 1)

        self._go(HOME_PAGE)

        self.setMouseTracking(True)
        central.setMouseTracking(True)
        self._resize_margin = 5
        self._resize_dir = None
        self._drag_pos = None
        # Linux has no native hit test for frameless windows (see nativeEvent).
        self._resize_grips = ResizeGrips(self) if IS_LINUX else None

    def _build_right_column(self) -> QWidget:
        """Build the main content column.

        Returns:
            Widget containing header, pages stack, and status bar.
        """
        right_col = LightColumn(self)
        right_col.setObjectName("RightCol")
        self._right_col = right_col
        right_layout = QVBoxLayout(right_col)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # macOS: a title row for the traffic lights. Windows and Linux: no
        # row, the window keys sit in the top right corner, on the line of
        # the navigation (see _place_window_keys).
        self._window_keys: Optional[QWidget] = None
        if IS_MACOS:
            right_layout.addWidget(self._build_header())

        # The media types in the art direction's order: Movies before TV
        # shows, unlike the page indexes.
        self._navbar = NavBar(
            HOME_PAGE,
            [(i, self._nav_titles()[i]) for i in NAV_PAGES],
            [
                (LIBRARY_PAGE, "library"),
                (HISTORY_PAGE, "history"),
                (SETTINGS_PAGE, "settings"),
            ],
        )
        self._navbar.navigate.connect(self._go)
        self._set_nav_tooltips()

        self._pages = QStackedWidget()
        self._pages.setObjectName("Content")
        self._add_pages()
        # The pages say when their light moves; the window paints it.
        for i in range(self._pages.count()):
            page = self._pages.widget(i)
            signal = getattr(page, "light_changed", None)
            if signal is not None:
                signal.connect(right_col.update)

        # The navigation and the pages stop growing past MAX_CONTENT_WIDTH,
        # centered on a very wide window.
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        content_layout.addWidget(self._navbar)
        content_layout.addWidget(self._pages, 1)
        right_layout.addWidget(CenteredColumn(content), 1)
        if not IS_MACOS:
            self._window_keys = self._build_window_keys(right_col)
            # Placed when the column itself takes its size: at the window's
            # own resize, the column may still have its old one (Windows,
            # at start), which put the keys away from the corner.
            right_col.installEventFilter(self)

        self._status = self.statusBar()
        if self._status:
            self._status.setObjectName("StatusBar")
            self._status.setSizeGripEnabled(False)
            self._status.setFixedHeight(0)
            self._status.hide()

        return right_col

    def _build_window_keys(self, parent: QWidget) -> QWidget:
        """Minimize, maximize and close, in the top right corner of the
        window (Windows and Linux), as high as the navigation row: their
        signs line up with its icons, and the corner closes the window."""
        keys = QWidget(parent)
        keys.setObjectName("WindowKeys")
        layout = QHBoxLayout(keys)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        min_btn = WindowControlButton("minimize")
        min_btn.clicked.connect(self.showMinimized)
        self._max_btn = WindowControlButton("square")
        self._max_btn.clicked.connect(self._toggle_maximize)
        self._close_btn = WindowControlButton("cross", "#FF5555")
        self._close_btn.top_right_radius = 12
        self._close_btn.clicked.connect(self.close)
        for button in (min_btn, self._max_btn, self._close_btn):
            button.setFixedWidth(WINDOW_KEY_WIDTH)
            layout.addWidget(button)
        keys.setFixedSize(3 * WINDOW_KEY_WIDTH, self._navbar.sizeHint().height())
        keys.raise_()
        return keys

    def _place_window_keys(self) -> None:
        """Keep the window keys in the corner, and keep the icons of the
        navigation clear of them when it reaches the right edge."""
        keys = self._window_keys
        if keys is None:
            return
        width = self._right_col.width()
        keys.move(width - keys.width(), 0)
        keys.raise_()
        # The navigation is centered past MAX_CONTENT_WIDTH: its margin
        # beside the keys.
        margin = max(0, (width - MAX_CONTENT_WIDTH) // 2)
        room = max(0, keys.width() + SPACE["4"] - margin)
        nav = self._navbar.layout()
        if nav is not None:
            m = nav.contentsMargins()
            if m.right() != SPACE["6"] + room:
                nav.setContentsMargins(m.left(), m.top(), SPACE["6"] + room, m.bottom())

    def _title_bottom(self) -> int:
        """Bottom of the area that moves the window: the macOS title row,
        or the navigation row elsewhere (outside its words and icons)."""
        if IS_MACOS:
            return self._header_height()
        return self._navbar.mapTo(self, QPoint(0, self._navbar.height())).y()

    def _build_header(self) -> QWidget:
        """Build the macOS title row, under the native traffic lights.

        Returns:
            The empty row, which moves the window.
        """
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(self._header_height())
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(24, 0, 0, 0)
        header_layout.setSpacing(0)

        self._drag_area = QWidget()
        self._drag_area.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._drag_area.setStyleSheet("background: transparent;")
        header_layout.addWidget(self._drag_area)
        return header

    @staticmethod
    def _header_height() -> int:
        """Return the header height.

        On macOS the header is the title bar row, aligned with the
        traffic lights.
        """
        return MACOS_TITLEBAR_HEIGHT if IS_MACOS else 42

    def _add_pages(self):
        """Add all application pages to the stack widget.

        Creates home, organize, and settings pages.
        """
        home_page = HomePage()
        home_page.navigate.connect(self._go)
        home_page.open_group.connect(self._send_group)
        self._pages.addWidget(home_page)
        self._home = home_page

        self._pages.addWidget(SeriesPage())
        self._pages.addWidget(MoviesPage())
        self._pages.addWidget(MusicPage())
        self._pages.addWidget(BooksPage())
        self._pages.addWidget(GamesPage())

        settings_page = SettingsPage(self._toggle_theme)
        settings_page.language_changed.connect(self._on_language_changed)
        self._pages.addWidget(settings_page)

        self._pages.addWidget(HistoryPage())

        library_page = LibraryPage()
        library_page.history_requested.connect(lambda: self._go(HISTORY_PAGE))
        self._pages.addWidget(library_page)
        self._library = library_page
        # "Your library" on the home page, and its click.
        self._home.set_library_store(library_page.store)
        self._home.library_requested.connect(lambda: self._go(LIBRARY_PAGE))
        # "Sort all": from any screen, the home page asks first.
        self._home.history_requested.connect(lambda: self._go(HISTORY_PAGE))
        sort_all = QShortcut(QKeySequence("Ctrl+Shift+R"), self)
        sort_all.activated.connect(self._sort_all)
        # The first destination folder chosen: S.O.K checks the library once.
        settings_page.paths_section.changed.connect(self._first_library_check)

        # The done screen of the batch pages opens the history.
        for page in self._pages.findChildren(BatchPage):
            page.history_requested.connect(lambda: self._go(HISTORY_PAGE))

        # The home page shows what each media page has to sort.
        titles = self._nav_titles
        self._home.set_pages(
            [
                (
                    index,
                    lambda i=index: titles()[i],
                    self._pages.widget(index),
                    index == 3,
                )
                for index in NAV_PAGES
            ]
        )

    def _on_language_changed(self, lang_code):
        """Handle language change from settings.

        Reloads translations and updates all UI text.

        Args:
            lang_code: New language code.
        """
        reload_language()
        self.retranslateUi()
        if self._mac_menu:
            self._mac_menu.retranslate()

        for i in range(self._pages.count()):
            page = self._pages.widget(i)
            if hasattr(page, "retranslateUi"):
                page.retranslateUi()  # type: ignore[union-attr]

    def retranslateUi(self):
        """Update all translatable text in the main window.

        Called after language changes to refresh UI strings.
        """
        titles = self._nav_titles()
        for index, word in self._navbar.words.items():
            word.setText(titles[index])
        self._set_nav_tooltips()

        self._update_title_by_index(self._pages.currentIndex())

    def set_nav_count(self, page: QWidget, count: int) -> None:
        """Write the number of items a page has to sort in the navigation.

        Args:
            page: The page, or a page inside it (the tracks of Music).
            count: Items to sort; 0 hides the number.
        """
        for index in NAV_PAGES:
            widget = self._pages.widget(index)
            if widget is page or widget.isAncestorOf(page):
                self._navbar.set_count(index, count or None)
        home = getattr(self, "_home", None)
        if home is not None and self._pages.currentWidget() is home:
            home.update_summary()

    def _set_nav_tooltips(self):
        """Name the S.O.K mark and the icons of the navigation."""
        titles = self._nav_titles()
        self._navbar.mark.setToolTip(titles[HOME_PAGE])
        for index, icon in self._navbar.icons.items():
            icon.setToolTip(titles[index])

    def changeEvent(self, event):
        """Re-apply styles when the maximized state or the accent changes.

        Window radii must be 0 when maximized (so corners fill the screen)
        and 12 when restored. Reads the state from the windowState bitmask
        directly — ``isMaximized()`` can lag the event during animated
        transitions. On macOS the accent may follow the system setting.
        """
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.WindowStateChange:
            is_max = bool(self.windowState() & Qt.WindowState.WindowMaximized)
            self._style(is_maximized=is_max)
            grips = getattr(self, "_resize_grips", None)
            if grips:
                # Linux: the window manager can also maximize the window
                # (drag to the top, Super+Up), not only the button.
                full = self.windowState() & Qt.WindowState.WindowFullScreen
                grips.set_visible(not (is_max or full))
            max_btn = getattr(self, "_max_btn", None)
            if max_btn is not None:
                max_btn._icon_name = "restore" if is_max else "square"
                max_btn.update()
        elif event.type() == QEvent.Type.ApplicationPaletteChange:
            c = self._palette(self.dark)
            if c["accent"] != self.c["accent"]:
                self.c = c
                self._style()
        super().changeEvent(event)

    def nativeEvent(self, eventType, message):
        """Handle native Windows events for frameless window resize.

        Processes WM_NCHITTEST messages to enable window resizing
        from edges and corners.

        Args:
            eventType: Type of native event.
            message: Native message pointer.

        Returns:
            Tuple of (handled, result) or parent result.
        """
        if eventType == b"windows_generic_MSG":
            msg = MSG.from_address(message.__int__())

            if msg.message == 0x0084:  # WM_NCHITTEST
                x, y = lparam_point(msg.lParam)
                hit = hit_test_resize(x, y, self.frameGeometry())
                if hit is not None:
                    return True, hit
            return False, 0
        return False, 0

    def _toggle_maximize(self):
        """Toggle between maximized and normal window states.

        The switch is the system's own, at once: animating the geometry made
        the window lay itself out again at every step (about 15 times in
        250 ms) and the content jerked on Windows. changeEvent() then updates
        the key and the corners.
        """
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def resizeEvent(self, event):
        """Keep the macOS title across the full window width and the Linux
        resize grips along the edges.

        Args:
            event: Resize event.
        """
        super().resizeEvent(event)
        grips = getattr(self, "_resize_grips", None)
        if grips:
            grips.update_geometry(self.width(), self.height())
        self._navbar.fit(self.width())
        self._place_window_keys()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        """Keep the window keys in the corner of the column."""
        if watched is self._right_col and event.type() == QEvent.Type.Resize:
            self._place_window_keys()
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        """Hide the native macOS title, or round the Windows corners, once
        the window exists.

        Args:
            event: Show event.
        """
        super().showEvent(event)
        hide_native_title(self)
        round_native_corners(self)

    def mouseDoubleClickEvent(self, event):
        """Handle double-click to toggle maximize.

        Args:
            event: Mouse event.
        """
        if event.button() == Qt.MouseButton.LeftButton:
            if event.position().y() < self._title_bottom():
                if IS_MACOS:
                    # Native zoom, like double-clicking a macOS title bar.
                    if self.isMaximized():
                        self.showNormal()
                    else:
                        self.showMaximized()
                else:
                    self._toggle_maximize()

    def mousePressEvent(self, event):
        """Handle mouse press for window dragging.

        Args:
            event: Mouse event.
        """
        if event.button() == Qt.MouseButton.LeftButton:
            if event.position().y() < self._title_bottom():
                if IS_MACOS or IS_LINUX:
                    # Native move: keeps the system snapping (macOS Spaces,
                    # GNOME/KDE tiling); Wayland forbids moving it ourselves.
                    handle = self.windowHandle()
                    if handle:
                        handle.startSystemMove()
                elif not self.isMaximized():
                    self._drag_pos = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event):
        """Handle mouse move for window dragging.

        Args:
            event: Mouse event.
        """
        if self._drag_pos is not None:
            delta = event.globalPosition().toPoint() - self._drag_pos
            self.move(self.pos() + delta)
            self._drag_pos = event.globalPosition().toPoint()

    def mouseReleaseEvent(self, event):
        """Handle mouse release to end dragging.

        Args:
            event: Mouse event.
        """
        self._drag_pos = None

    def closeEvent(self, event):
        """Handle window close.

        Stops all page workers before closing.

        Args:
            event: Close event.
        """
        for page in self._iter_pages():
            if hasattr(page, "stop_workers"):
                page.stop_workers()
        event.accept()

    def _iter_pages(self):
        """Iterate over all pages in the stack.

        Yields:
            Each page widget.
        """
        for i in range(self._pages.count()):
            yield self._pages.widget(i)

    def _sort_all(self) -> None:
        """Open the home page on the confirm step of "Sort all"."""
        self._go(HOME_PAGE)
        self._home.ask_sort_all()

    def _first_library_check(self) -> None:
        """Check the library once, when the destination folders are first
        set (never checked before)."""
        store = self._library.store
        if store.never_checked() and store.all_roots():
            self._library.start_check(auto=True)

    def _go(self, idx: int):
        """Navigate to a page by index.

        Args:
            idx: Page index to navigate to.
        """
        self._pages.setCurrentIndex(idx)
        self._right_col.update()
        self._update_title_by_index(idx)

        self._navbar.set_current(idx)

        # The home page reads the drives again, the history its operations.
        page = self._pages.widget(idx)
        if hasattr(page, "refresh"):
            page.refresh()  # type: ignore[union-attr]

    def _send_group(self, group: MediaGroup, files: list[Path]):
        """Give files sorted on the home page to the page of their type,
        which searches them; the home page stays open.

        Args:
            group: The group of the detection report.
            files: Its files.
        """
        page = self._pages.widget(PAGE_BY_KIND[group.kind])
        if isinstance(page, BatchPage):
            page.load_files(files)

    def current_page(self) -> QWidget:
        """Return the page currently shown."""
        return self._pages.currentWidget()

    def _nav_titles(self):
        """Get translated navigation button titles.

        Returns:
            List of translated title strings for sidebar buttons.
        """
        return [
            tr("home", "Home"),
            tr("tv_shows", "TV Shows"),
            tr("movies", "Movies"),
            tr("music", "Music"),
            tr("books", "Books"),
            tr("games", "Games"),
            tr("settings", "Settings"),
            tr("history", "History"),
            tr("web_library", "Library"),
        ]

    def _update_title_by_index(self, idx: int):
        """Update window title based on current page index.

        Args:
            idx: Current page index.
        """
        titles = self._nav_titles()
        if 0 <= idx < len(titles):
            # Shown by the taskbar, the Window menu and Mission Control; the
            # navigation shows the page in the window.
            self.setWindowTitle(f"S.O.K - {titles[idx]}")

    def _toggle_theme(self, dark: bool):
        """Switch between light and dark themes.

        The preference itself ("dark", "light" or "system") is saved by the
        appearance settings.

        Args:
            dark: True for dark theme, False for light.
        """
        self.dark = dark
        self._theme_name = self._config.get("theme", SYSTEM_THEME)
        self.c = self._palette(dark)

        self._style()
        self.update()

    def _palette(self, dark: bool) -> dict[str, str]:
        """Return the palette for the theme and the accent setting.

        Args:
            dark: True for the dark theme.
        """
        return palette(dark)

    def _on_system_scheme_changed(self, _scheme):
        """Follow the system appearance when the theme is set to "system"."""
        theme = self._config.get("theme", SYSTEM_THEME)
        if is_dark_theme(theme) != self.dark:
            self._toggle_theme(is_dark_theme(theme))

    @staticmethod
    def _theme_palette(c: dict[str, str]) -> QPalette:
        """Return an application palette built from the theme colors (Linux).

        Text without a color in the stylesheets uses the palette, which
        otherwise follows the desktop theme: a light GNOME made it black on
        the dark theme. Dialogs outside the main window use it too.

        Args:
            c: Current color palette.
        """
        role = QPalette.ColorRole
        colors = {
            role.Window: c["bg"],
            role.WindowText: c["text"],
            role.Base: c["dropdown_bg"],
            role.AlternateBase: c["card"],
            role.Text: c["text"],
            role.PlaceholderText: c["secondary"],
            role.Button: c["dropdown_bg"],
            role.ButtonText: c["text"],
            role.Highlight: c["accent"],
            role.HighlightedText: c["accent_text"],
            role.ToolTipBase: c["dropdown_bg"],
            role.ToolTipText: c["text"],
        }
        pal = QPalette()
        for color_role, color in colors.items():
            pal.setColor(color_role, parse_color(color))
        for color_role in (role.WindowText, role.Text, role.ButtonText):
            pal.setColor(
                QPalette.ColorGroup.Disabled,
                color_role,
                parse_color(c["tone_disabled"]),
            )
        return pal

    @staticmethod
    def _scrollbar_rules(c: dict[str, str]) -> str:
        """Return the stylesheet rules of the custom scroll bars.

        Args:
            c: Current color palette.
        """
        return f"""
            /* ScrollBar */
            QScrollBar:vertical {{
                background: transparent;
                width: 14px;
                margin: 0;
            }}

            QScrollBar::handle:vertical {{
                background: {c.get("tertiary", "rgba(255,255,255,0.3)")};
                border-radius: 4px;
                min-height: 40px;
                margin: 2px 3px; /* Handle width = 14 - 6 = 8px. Radius 4px makes it fully round */
            }}

            QScrollBar::handle:vertical:hover {{
                background: {c.get("secondary", "rgba(255,255,255,0.5)")};
            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0;
                background: none;
            }}

            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: none;
            }}
        """

    @staticmethod
    def _mac_rules(c: dict[str, str]) -> str:
        """Return the macOS stylesheet rules.

        They come last, so they override the shared rules. On Windows the
        widgets they style keep their own fixed stylesheets.

        Args:
            c: Current color palette.
        """
        return f"""
            /* Window title, drawn like the native one */

            /* Finder sidebar headings: gray, not capitalized */

            /* Section headings in sentence case, like System Settings */
            #SectionLabel, #CategoryLabel {{
                text-transform: none;
                letter-spacing: 0;
            }}

            #SectionLabel {{
                font-size: 13px;
                color: {c["text"]};
            }}

            #SearchBar, #SettingsInput, #SettingsFormatInput, QComboBox {{
                border-radius: 6px;
            }}

            #MatchCombo {{
                background: {c["input_bg"]};
                border: 1px solid {c["separator"]};
                border-radius: 6px;
                padding: 2px 8px;
                color: {c["text"]};
            }}

            #MatchCombo QAbstractItemView {{
                background: {c["dropdown_bg"]};
                border: 1px solid {c["separator"]};
                border-radius: 6px;
                padding: 4px;
                color: {c["text"]};
                selection-background-color: {c["accent"]};
                selection-color: {c["accent_text"]};
            }}

            #MatchCombo QAbstractItemView::item {{
                min-height: 24px;
                padding-left: 8px;
                color: {c["text"]};
            }}

            #DashedButton {{
                background: transparent;
                color: {c["secondary"]};
                border: 1px dashed {c["tertiary"]};
                border-radius: 6px;
            }}

            #DashedButton:hover {{
                color: {c["text"]};
                border-color: {c["secondary"]};
                background: {c["hover"]};
            }}

            #RemoveFileBtn {{
                background: {c["hover"]};
                border-radius: 10px;
                color: {c["text"]};
                font-weight: bold;
                padding-bottom: 2px;
            }}

            #RemoveFileBtn:hover {{
                background: {c["red"]};
                color: white;
            }}
        """

    def _style(self, is_maximized: bool | None = None):
        """Apply current theme stylesheet to the window.

        Generates and applies CSS based on current color theme.

        Args:
            is_maximized: Optional explicit override. When None, falls back
                to ``self.isMaximized()`` — but during animated transitions
                that flag is not reliable, so callers should pass it.
        """
        c = self.c
        font = Theme.FONT
        if is_maximized is None:
            is_maximized = self.isMaximized()
        # The native macOS and Windows windows draw their own rounded
        # corners.
        outer_radius = 0 if is_maximized or IS_MACOS or IS_WINDOWS else 12
        self.outer_radius = outer_radius
        if hasattr(self, "_close_btn"):
            self._close_btn.top_right_radius = outer_radius
            self._close_btn.update()
        tone_rules = tone_stylesheet(c)
        mac_rules = self._mac_rules(c) if IS_MACOS else ""
        # macOS keeps its native overlay scroll bars, shown while scrolling.
        scrollbar_rules = "" if IS_MACOS else self._scrollbar_rules(c)
        if IS_LINUX:
            QApplication.setPalette(self._theme_palette(c))

        self.setStyleSheet(
            f"""
            * {{
                font-family: '{font}';
                outline: none;
            }}

            QMainWindow, #Central {{
                background: transparent;
            }}

            /* Sidebar */


            /* Right Column (Background + Radius) */
            #RightCol {{
                background: {c["bg"]};
                border-radius: {outer_radius}px;
            }}

            /* Header */
            #Header {{
                background: transparent;
                /* Optional bottom border */
                /* border-bottom: 1px solid {c["separator"]}; */
            }}


            /* Content Area (Transparent to show RightCol background) */
            #Content {{
                background: transparent;
            }}

            #Page {{
                background: transparent;
                border: none;
            }}

            #PageContent {{
                background: transparent;
            }}

            #PageTitle {{
                font-size: 28px;
                font-weight: 700;
                color: {c["text"]};
                margin-bottom: 10px;
            }}

            #SectionLabel, #CategoryLabel {{
                font-size: 11px;
                font-weight: 600;
                color: {c["secondary"]};
                text-transform: uppercase;
                letter-spacing: 0.5px;
                margin-top: 10px;
                margin-bottom: 4px;
            }}

            #EmptyState {{
                color: {c["secondary"]};
                font-size: 13px;
            }}

            /* Without these rules macOS draws the bar with its own accent
               color (blue by default), not the app's. */
            #Progress {{
                background: {c["separator"]};
                border: none;
                border-radius: 3px;
            }}

            #Progress::chunk {{
                background: {c["accent"]};
                border-radius: 3px;
            }}

            #PageSubtitle {{
                color: {c["secondary"]};
            }}

            /* Common Widgets Stylesheet overrides for Card/Input */

            #Card {{
                background: {c.get("card_bg", c["card"])};
                border: 1px solid {c["separator"]};
                border-radius: {Theme.R}px;
            }}

            #Separator {{
                background: {c["separator"]};
                margin-left: 12px;
            }}

            /* Inputs */
            #SearchBar, #SettingsInput, #SettingsFormatInput {{
                background: {c.get("input_bg", c["card"])};
                border: 1px solid {c["separator"]};
                border-radius: 8px;
                padding: 4px 12px;
                color: {c["text"]};
                font-size: 13px;
            }}



            #PatternRemoveBtn {{
                background: {c["hover"]};
                border: none;
                border-radius: 10px;
                color: {c["text"]};
                font-weight: bold;
                padding-bottom: 2px;
            }}

            #PatternRemoveBtn:hover {{
                background: {c["red"]};
                color: white;
            }}

            #SearchBar:focus, #SettingsInput:focus {{
                border-color: {c["accent"]};
            }}

            /* Combos */
            QComboBox {{
                background: {c.get("input_bg", c["card"])};
                border: 1px solid {c["separator"]};
                border-radius: 8px;
                padding: 4px 12px;
                color: {c["text"]};
            }}

            QComboBox:hover {{
                border-color: {c["accent"]};
            }}

            QComboBox::drop-down {{
                border: none;
                width: 24px;
            }}

            QComboBox QAbstractItemView {{
                background: {c.get("dropdown_bg", c["card"])};
                border: 1px solid {c["separator"]};
                border-radius: 12px;
                padding: 4px;
                outline: none;

                /* Force palette colors for Fusion style */
                selection-background-color: {c["accent"]};
                selection-color: {c["accent_text"]};
            }}

            QComboBox QAbstractItemView::item {{
                min-height: 32px;
                padding-left: 10px;
                border-radius: 6px;
                margin: 2px 0;
                color: {c["text"]};
            }}

            QComboBox QAbstractItemView::item:selected,
            QComboBox QAbstractItemView::item:hover {{
                background: {c["accent"]};
                color: {c["accent_text"]};
            }}

            /* Buttons */




            #SmallBtn {{
                background: {c["accent"]};
                border-radius: 6px;
                color: {c["accent_text"]};
                font-weight: 600;
            }}

            #SmallBtn:hover {{
                background: {c["accent"]};
                opacity: 0.9;
            }}

            #SmallBtn:pressed {{
                background: {c["accent"]};
            }}


            {scrollbar_rules}

            {tone_rules}

            {mac_rules}
        """
        )

        self.update()
        for w in self.findChildren(QWidget):
            try:
                w.update()
            except TypeError:
                pass


def main():
    """Application entry point.

    Creates QApplication, applies Fusion style, and shows main window.
    """
    use_srgb_windows()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    win = MainWindow()
    win.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
