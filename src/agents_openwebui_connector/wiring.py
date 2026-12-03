"""Assembly: the live objects and the listeners of one process."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from agents_common.orchestrator import OrchestratorClient
from psycopg_pool import AsyncConnectionPool
from starlette.types import ASGIApp

from agents_openwebui_connector.api.app import (
    Listener,
    base_app,
    create_service_app,
    create_web_app,
)
from agents_openwebui_connector.api.artifacts import build_artifacts_router
from agents_openwebui_connector.api.service import build_service_router
from agents_openwebui_connector.api.web import build_web_router
from agents_openwebui_connector.appsocket import AppLink
from agents_openwebui_connector.artifacts import ArtifactStore
from agents_openwebui_connector.bridge import Bridge
from agents_openwebui_connector.inbound import Inbound
from agents_openwebui_connector.owui import WebuiError, WebuiRest
from agents_openwebui_connector.settings import Settings

log = logging.getLogger(__name__)

REGISTER_RETRY_SECONDS = 10


async def register_forever(rest: WebuiRest, stop: asyncio.Event) -> None:
    """Register the App (idempotent) once our app listener is up; retry until it works."""
    await asyncio.sleep(2)
    while not stop.is_set():
        try:
            app_id = await rest.register_app()
        except WebuiError as exc:
            log.warning("app registration failed: %s", exc)
        else:
            log.info("app registered as %s", app_id)
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), REGISTER_RETRY_SECONDS)


@asynccontextmanager
async def build_listeners(
    settings: Settings, pool: AsyncConnectionPool
) -> AsyncIterator[list[Listener]]:
    orchestrator = OrchestratorClient(
        settings.orchestrator_url, settings.orchestrator_token.get_secret_value()
    )
    rest = WebuiRest(settings)
    link = AppLink(settings, pool)
    bridge = Bridge(settings, pool, link, rest)
    inbound = Inbound(settings, pool, link, orchestrator)
    link.on_event(inbound.on_event)
    stop = asyncio.Event()
    tasks = [asyncio.create_task(inbound.poll_forever(stop))]
    if settings.admin_token.get_secret_value():
        tasks.append(asyncio.create_task(register_forever(rest, stop)))
    store = ArtifactStore(pool, settings.max_bundle_bytes)
    service_router = build_service_router(bridge, store, settings.artifacts_base_url, orchestrator)
    artifacts_app = base_app(settings, pool, "agents-openwebui-connector artifacts")
    artifacts_app.include_router(build_artifacts_router(store))
    app_listener = base_app(settings, pool, "agents-openwebui-connector app")
    try:
        yield [
            Listener(
                create_web_app(settings, pool, build_web_router(bridge, orchestrator)),
                settings.http_port,
            ),
            Listener(create_service_app(settings, pool, service_router), settings.service_port),
            Listener(app_asgi(link, app_listener), settings.app_port),
            Listener(artifacts_app, settings.artifacts_port),
        ]
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await rest.aclose()
        await orchestrator.aclose()


def app_asgi(link: AppLink, health_app: ASGIApp | None) -> ASGIApp:
    """Socket.IO on /socket.io, the health probes on every other path."""
    import socketio

    return socketio.ASGIApp(link.sio, other_asgi_app=health_app, socketio_path="socket.io")
