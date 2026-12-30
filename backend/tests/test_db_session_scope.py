"""Every endpoint commits before it answers.

FastAPI ends a dependency with ``yield`` *after* the response is sent unless it is declared
``Depends(..., scope="function")``. ``get_db`` commits after its ``yield``, so with the default
the client got its 200 before the commit: a sign-in a second after an import could still miss the
new accounts (the E2E run on the 22 Dec merge, which kept the Render demo from deploying), and a
commit that failed couldn't reach a client already told it worked.
"""

import asyncio

import httpx
import uvicorn
from fastapi import Depends, FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from fw.core.db import get_db
from fw.main import app


def _db_dependants(dependant: Dependant, path: str) -> list[tuple[str, str | None]]:
    found: list[tuple[str, str | None]] = []
    for sub in dependant.dependencies:
        if sub.call is get_db:
            found.append((path, sub.scope))
        found.extend(_db_dependants(sub, path))
    return found


def _api_routes(routes: list) -> list[APIRoute]:
    """The app's endpoints, through included routers (FastAPI wraps each in a route of its own
    that keeps the router as ``original_router``)."""
    found: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif (inner := getattr(route, "original_router", None)) is not None:
            found.extend(_api_routes(inner.routes))
    return found


def test_every_route_finishes_its_session_before_the_response() -> None:
    uses = [
        use
        for route in _api_routes(app.routes)
        for use in _db_dependants(route.dependant, f"{sorted(route.methods or ())} {route.path}")
    ]
    assert len(uses) > 100  # the walk reaches the routes (and the shared dependencies)
    wrong = sorted({path for path, scope in uses if scope != "function"})
    assert wrong == [], f'use Depends(get_db, scope="function") in: {wrong}'


async def test_function_scope_commits_before_the_client_gets_the_answer() -> None:
    """The FastAPI behaviour the rule relies on, through a real server: with the function scope
    the code after ``yield`` (the commit) has run when the client reads the answer."""
    state = {"committed": False}

    async def session():
        state["committed"] = False
        yield None
        await asyncio.sleep(0.3)  # a slow commit
        state["committed"] = True

    probe = FastAPI()

    @probe.post("/write")
    async def write(_: None = Depends(session, scope="function")) -> dict:
        return {}

    @probe.get("/read")
    async def read() -> dict:
        return state

    server = uvicorn.Server(uvicorn.Config(probe, port=18765, log_level="error"))
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(250):  # up to 5 s for the server to start
            if server.started:
                break
            await asyncio.sleep(0.02)
        async with httpx.AsyncClient(base_url="http://127.0.0.1:18765") as client:
            await client.post("/write")
            assert (await client.get("/read")).json()["committed"] is True
    finally:
        server.should_exit = True
        await task
