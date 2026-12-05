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
"""The FastAPI application of S.O.K Server, and its entry point (sok-server).

The database is sok.db in data_dir() (SOK_CONFIG_DIR, /config in the
image). The server listens on SOK_HOST (0.0.0.0) and SOK_PORT (8080).
"""

import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import AsyncIterator, Optional

from fastapi import FastAPI

from sok.__version__ import __version__
from sok.config.config_manager import data_dir, get_config_manager, log_dir
from sok.core.history import LINK
from sok.file_operations.comic_pdfs import use_folder as use_comic_pdfs_folder
from sok.server.api import (
    auth,
    events,
    health,
    library,
    renames,
    rows,
    scans,
    settings,
    watch,
    web,
)
from sok.server.auth import Accounts, auth_disabled
from sok.server.db import Database
from sok.server.events import EventBus
from sok.server.flac import FlacReader
from sok.server.history import History
from sok.server.jobs import Jobs
from sok.server.library import Library
from sok.server.notify import Notifier
from sok.server.renames import Renamer
from sok.server.scans import Scans
from sok.server.search import Searcher
from sok.server.settings import Settings
from sok.server.watcher import Watcher

logger = logging.getLogger(__name__)

DEFAULT_PORT = 8080


def create_app(folder: Optional[Path] = None) -> FastAPI:
    """Create the application.

    Args:
        folder: Folder of the database; data_dir() by default.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = Database(Path(folder or data_dir()) / "sok.db")
        app.state.db = db
        # The PDF files the user said are comics, beside the database.
        use_comic_pdfs_folder(db.path.parent)
        app.state.accounts = Accounts(db)
        config = get_config_manager()
        if db.created:
            # The server links by default, so that torrents keep seeding.
            config.set("file_mode", LINK)
        app.state.config = config
        app.state.settings = Settings(db, config)
        app.state.events = EventBus()
        app.state.history = History(db)
        app.state.searcher = Searcher(db, config, app.state.settings, app.state.history)
        app.state.jobs = Jobs()
        app.state.notifier = Notifier(app.state.settings, config)
        app.state.scans = Scans(
            db,
            app.state.settings,
            app.state.events,
            app.state.searcher,
            app.state.jobs,
        )
        app.state.renamer = Renamer(
            db,
            config,
            app.state.events,
            app.state.searcher,
            app.state.history,
            app.state.jobs,
            app.state.notifier,
            app.state.settings,
        )
        app.state.watcher = Watcher(
            db,
            app.state.settings,
            app.state.scans,
            app.state.renamer,
            app.state.jobs,
            app.state.events,
        )
        app.state.library = Library(
            db,
            app.state.settings,
            app.state.events,
            app.state.jobs,
            app.state.history,
        )
        if app.state.accounts.create_from_env():
            logger.info("Account created from SOK_USERNAME")
        app.state.accounts.reset_from_env()
        if auth_disabled():
            logger.warning("SOK_AUTH=none: the login is turned off")
        # The sound of the new FLAC, read after each comparison of copies.
        app.state.flac = FlacReader(db, app.state.searcher, app.state.events)
        app.state.flac.attach()
        tasks = [
            asyncio.create_task(app.state.watcher.run()),
            asyncio.create_task(app.state.library.run()),
        ]
        try:
            yield
        finally:
            await app.state.flac.stop()
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            db.close()

    app = FastAPI(
        title="S.O.K Server",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(settings.router)
    app.include_router(scans.router)
    app.include_router(rows.router)
    app.include_router(renames.router)
    app.include_router(events.router)
    app.include_router(watch.router)
    app.include_router(library.router)
    folder_web = web.web_dir()
    if folder_web is not None:
        # Last: every other path is a page of the interface.
        app.include_router(web.router(folder_web))
    else:
        logger.info("No built interface (web/dist): the API only")
    return app


def configure_logging() -> None:
    """Log to the console and to logs/sok.log of the config folder."""
    folder = log_dir()
    folder.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        folder / "sok.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    logging.basicConfig(
        level=os.getenv("SOK_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[file_handler, logging.StreamHandler()],
    )


def main() -> None:
    """Run the server (the sok-server command, and the Docker image)."""
    import uvicorn

    configure_logging()
    uvicorn.run(
        create_app(),
        host=os.environ.get("SOK_HOST", "0.0.0.0"),
        port=int(os.environ.get("SOK_PORT", DEFAULT_PORT)),
        log_config=None,
    )


if __name__ == "__main__":
    main()
