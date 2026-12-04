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
Books APIs package.

Contains API implementations for book metadata services:
- Google Books
- Open Library
- AniList (manga) and Comic Vine (comics)
"""

from sok.apis.books.anilist_api import AniListApi
from sok.apis.books.comicvine_api import ComicVineApi
from sok.apis.books.google_books_api import GoogleBooksApi
from sok.apis.books.open_library_api import OpenLibraryApi

__all__ = ["AniListApi", "ComicVineApi", "GoogleBooksApi", "OpenLibraryApi"]
