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
"""The check of the library: /api/library and its actions.

An error gives a code in "detail": already_running, scan_running,
rename_running, no_destination, not_running (409); unknown_finding (404);
not_unidentified, unknown_candidate (422).
"""

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from sok.server.api.auth import require_login
from sok.server.library import Library, LibraryError

router = APIRouter(prefix="/api", dependencies=[Depends(require_login)])

STATUS_OF = {
    "unknown_finding": status.HTTP_404_NOT_FOUND,
    "not_unidentified": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "unknown_candidate": status.HTTP_422_UNPROCESSABLE_CONTENT,
}


class FixRequest(BaseModel):
    # The findings to fix, by id.
    ids: List[str]
    # The copy kept of a duplicate (its index in details["items"]), by id;
    # the best copy S.O.K found otherwise.
    keep: Optional[Dict[str, int]] = None


class LeaveRequest(BaseModel):
    id: str
    # False: show it again.
    left: bool = True


class ChooseRequest(BaseModel):
    id: str
    # The index in details["candidates"]; absent for "none of these".
    candidate: Optional[int] = None


def library(request: Request) -> Library:
    return request.app.state.library


def _error(exc: LibraryError) -> HTTPException:
    return HTTPException(STATUS_OF.get(exc.code, status.HTTP_409_CONFLICT), exc.code)


@router.get("/library")
def last_check(request: Request) -> dict:
    """The running check, the last report with its findings, the next
    automatic check."""
    return library(request).summary()


@router.post("/library/check", status_code=status.HTTP_202_ACCEPTED)
async def start_check(request: Request) -> dict:
    """Check the library; it runs in the background."""
    try:
        library(request).start()
    except LibraryError as exc:
        raise _error(exc)
    return library(request).status()


@router.post("/library/stop")
def stop_check(request: Request) -> dict:
    """Stop the running check; the report before it stays."""
    try:
        library(request).stop()
    except LibraryError as exc:
        raise _error(exc)
    return library(request).status()


@router.post("/library/fix")
async def fix(fix: FixRequest, request: Request) -> dict:
    """Fix findings as one operation of the history: what was fixed, what
    was left and why, the operation."""
    try:
        return await library(request).fix(fix.ids, fix.keep)
    except LibraryError as exc:
        raise _error(exc)


@router.post("/library/leave")
def leave(leave: LeaveRequest, request: Request) -> dict:
    """Leave a finding as it is, or show it again."""
    try:
        library(request).leave(leave.id, leave.left)
    except LibraryError as exc:
        raise _error(exc)
    return library(request).summary()


@router.post("/library/choose")
async def choose(choice: ChooseRequest, request: Request) -> dict:
    """Keep which series or album a finding is, and look it up at once;
    "lookup" says whether it could be (done, no_key, quota, offline,
    error)."""
    try:
        state = await library(request).choose(choice.id, choice.candidate)
    except LibraryError as exc:
        raise _error(exc)
    return {**library(request).summary(), "lookup": state}
