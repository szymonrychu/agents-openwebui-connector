"""Process entry point: every listener of the connector in one asyncio process."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Iterator

import uvicorn
from agents_common.db import open_pool
from agents_common.runtime import run_service

from agents_openwebui_connector.api.app import Listener
from agents_openwebui_connector.settings import Settings
from agents_openwebui_connector.wiring import build_listeners

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


class _Server(uvicorn.Server):
    """uvicorn without its own signal handling: run_service owns SIGTERM and SIGINT."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def _server(settings: Settings, listener: Listener) -> _Server:
    # The artifacts listener carries the capability token in the request path: no access log.
    quiet = listener.port == settings.artifacts_port
    return _Server(
        uvicorn.Config(
            listener.app,
            host=settings.http_host,
            port=listener.port,
            log_level=settings.log_level.lower(),
            timeout_graceful_shutdown=int(settings.shutdown_grace_seconds),
            access_log=not quiet,
            proxy_headers=False,  # the allowlist must see the socket peer, never X-Forwarded-For
        )
    )


async def _serve(settings: Settings, stop: asyncio.Event) -> None:
    pool = await open_pool(settings.database_url.get_secret_value(), min_size=1, max_size=10)
    try:
        async with build_listeners(settings, pool) as listeners:
            servers = [_server(settings, listener) for listener in listeners]
            tasks = [asyncio.create_task(s.serve()) for s in servers]
            stopping = asyncio.create_task(stop.wait())
            await asyncio.wait({*tasks, stopping}, return_when=asyncio.FIRST_COMPLETED)
            for server in servers:
                server.should_exit = True
            stopping.cancel()
            await asyncio.gather(*tasks)
    finally:
        await pool.close()


def main(settings: Settings) -> int:
    logging.basicConfig(level=settings.log_level.upper(), format=LOG_FORMAT, force=True)
    return asyncio.run(
        run_service(
            lambda stop: _serve(settings, stop), grace_seconds=settings.shutdown_grace_seconds
        )
    )
