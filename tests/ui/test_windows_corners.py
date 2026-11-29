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
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from sok.ui import main_window, platform
from sok.ui.main_window import MainWindow


def test_corners_are_left_alone_off_windows(qtbot, monkeypatch):
    monkeypatch.setattr(platform, "IS_WINDOWS", False)
    widget = QWidget()
    qtbot.addWidget(widget)

    assert platform.round_native_corners(widget) is False


@pytest.mark.parametrize("is_windows", [True, False])
def test_only_the_windows_window_is_opaque(qtbot, monkeypatch, is_windows):
    # See-through, Windows composed the whole window at each frame of an
    # animation; Linux keeps it to draw its rounded corners.
    monkeypatch.setattr(main_window, "IS_MACOS", False)
    monkeypatch.setattr(main_window, "IS_WINDOWS", is_windows)
    monkeypatch.setattr(main_window, "round_native_corners", lambda _w: True)
    # No update check or Discord: they would outlive the window.
    monkeypatch.setattr(MainWindow, "_setup_services", lambda self: None)
    window = MainWindow()
    qtbot.addWidget(window)

    translucent = window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert translucent is not is_windows
    assert window._close_btn.top_right_radius == (0 if is_windows else 12)


def test_the_window_keys_take_the_ink_of_the_theme(qtbot, monkeypatch):
    # Drawn white whatever the theme, they vanished on the light one. And
    # the four corners are rounded, not only the right ones.
    monkeypatch.setattr(main_window, "IS_MACOS", False)
    monkeypatch.setattr(main_window, "IS_WINDOWS", False)
    monkeypatch.setattr(MainWindow, "_setup_services", lambda self: None)
    window = MainWindow()
    qtbot.addWidget(window)
    window._toggle_theme(False)

    assert window._close_btn.icon_color() == window.c["ink"]
    assert window.c["ink"].upper() != "#FFFFFF"
    window._close_btn._hovered = True
    assert window._close_btn.icon_color() == "#FFFFFF"
    assert "border-radius: 12px;" in window.styleSheet()


def test_the_maximize_key_switches_at_once(qtbot, monkeypatch):
    # The geometry was animated over 250 ms: the window laid itself out
    # again at each step and the content jerked on Windows. The switch is
    # now the system's own, and the key follows the state.
    monkeypatch.setattr(main_window, "IS_MACOS", False)
    monkeypatch.setattr(main_window, "IS_WINDOWS", True)
    monkeypatch.setattr(main_window, "IS_LINUX", False)
    monkeypatch.setattr(main_window, "round_native_corners", lambda _w: True)
    monkeypatch.setattr(MainWindow, "_setup_services", lambda self: None)
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()

    window._toggle_maximize()
    qtbot.waitUntil(window.isMaximized, timeout=1000)
    assert window._max_btn._icon_name == "restore"

    window._toggle_maximize()
    qtbot.waitUntil(lambda: not window.isMaximized(), timeout=1000)
    assert window._max_btn._icon_name == "square"


@pytest.mark.parametrize("size", [(2560, 1400), (950, 680)])
def test_the_pages_are_laid_out_before_the_window_is_drawn(qtbot, monkeypatch, size):
    # The home page sizes its right column in its resizeEvent; the layout
    # pass that follows waited for the next turn of the event loop, and
    # Windows drew one frame with the column at its old place, cut by the
    # edge of the page, at each maximize and restore.
    from sok.ui.pages.home_page import HomePage

    monkeypatch.setattr(main_window, "IS_MACOS", False)
    monkeypatch.setattr(main_window, "IS_WINDOWS", True)
    monkeypatch.setattr(main_window, "IS_LINUX", False)
    monkeypatch.setattr(main_window, "round_native_corners", lambda _w: True)
    monkeypatch.setattr(MainWindow, "_setup_services", lambda self: None)
    window = MainWindow()
    qtbot.addWidget(window)
    window.resize(1200, 800)
    window.show()
    qtbot.waitExposed(window)
    home = window.findChild(HomePage)
    qtbot.waitUntil(lambda: home._scene_scroll.geometry().right() < home.width())

    window.resize(*size)

    # No event loop turn in between: as Windows draws it.
    drawn = home._scene_scroll.geometry()
    qtbot.wait(50)
    assert drawn == home._scene_scroll.geometry()
    assert drawn.right() < home.width()
