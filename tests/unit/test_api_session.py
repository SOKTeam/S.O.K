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
import asyncio

from sok.apis.music.deezer_api import DeezerApi


async def _session_and_close(api, close=False):
    session = await api._ensure_session()
    same = session is await api._ensure_session()
    if close:
        await session.close()
    return session, same


def test_session_is_reused_within_one_event_loop():
    api = DeezerApi()
    _, same = asyncio.run(_session_and_close(api, close=True))
    assert same


def test_new_event_loop_gets_a_new_session():
    """Each search worker runs its own loop; the old session is unusable."""
    api = DeezerApi()
    first, _ = asyncio.run(_session_and_close(api))
    second, _ = asyncio.run(_session_and_close(api, close=True))
    assert second is not first


def test_two_loops_at_once_keep_their_own_session():
    """Movies and TV Shows search TMDB at once, each in its own worker
    thread and loop: neither closes the session of the other."""
    import threading

    api = DeezerApi()
    ready = threading.Barrier(2)
    seen = {}

    async def search(name):
        session = await api._ensure_session()
        ready.wait()  # both loops hold a session now
        await asyncio.sleep(0.05)
        again = await api._ensure_session()
        seen[name] = (session, again, session.closed)
        await api.close()

    threads = [
        threading.Thread(target=lambda n=n: asyncio.run(search(n)))
        for n in ("movies", "tv")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    (movies, movies_again, movies_closed) = seen["movies"]
    (tv, tv_again, tv_closed) = seen["tv"]
    assert movies is movies_again and tv is tv_again
    assert movies is not tv
    assert not movies_closed and not tv_closed
    assert movies.closed and tv.closed


def test_close_loop_sessions_closes_the_sessions_of_this_loop():
    from sok.apis.base_api import close_loop_sessions

    first, second = DeezerApi(), DeezerApi()

    async def run():
        a = await first._ensure_session()
        b = await second._ensure_session()
        await close_loop_sessions()
        return a, b

    a, b = asyncio.run(run())
    assert a.closed and b.closed
