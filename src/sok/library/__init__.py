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
The check of the library: duplicates, names, season folders, empty folders.

No Qt: the desktop app and S.O.K Server share it. See checks.check_library.
"""

from sok.library.checks import check_library
from sok.library.online import check_online
from sok.library.report import LibraryReport

__all__ = ["check_library", "check_online", "LibraryReport"]
