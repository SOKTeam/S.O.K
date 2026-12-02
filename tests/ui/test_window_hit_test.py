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
"""Windows resize hit test: reading the cursor point from WM_NCHITTEST."""

from PySide6.QtCore import QRect

from sok.ui.controllers.window_chrome import hit_test_resize, lparam_point

HTCLIENT, HTLEFT, HTRIGHT, HTTOPLEFT = 0x1, 0xA, 0xB, 0xD


def pack(x: int, y: int) -> int:
    """Pack a point the way Windows does (MAKELPARAM)."""
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def test_lparam_point_reads_positive_coordinates():
    assert lparam_point(pack(1200, 800)) == (1200, 800)


def test_lparam_point_reads_negative_coordinates():
    # A screen left of or above the main one.
    assert lparam_point(pack(-1500, -20)) == (-1500, -20)


def test_lparam_point_ignores_bits_above_32():
    # On 64-bit Windows a negative LPARAM may come sign-extended.
    assert lparam_point(pack(-3, 40) | (0xFFFFFFFF << 32)) == (-3, 40)


def test_edges_on_a_screen_left_of_the_main_one():
    frame = QRect(-1800, 100, 1000, 700)
    assert hit_test_resize(*lparam_point(pack(-1798, 400)), frame) == HTLEFT
    assert hit_test_resize(*lparam_point(pack(-802, 400)), frame) == HTRIGHT
    assert hit_test_resize(*lparam_point(pack(-1798, 102)), frame) == HTTOPLEFT
    assert hit_test_resize(*lparam_point(pack(-1300, 400)), frame) == HTCLIENT
